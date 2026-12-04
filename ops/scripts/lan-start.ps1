# VOGEL CASINO · activa el acceso desde la RED LOCAL (para el telefono). Es opcional y se apaga con lan-stop.ps1.
# Uso:  powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/lan-start.ps1 [-ConfiarEnEstaRed] [-Ip 192.168.x.y]
#  - Detecta la IP privada real de la computadora (no se inventa ninguna).
#  - La PRIMERA vez en una red pide -ConfiarEnEstaRed: guarda la MAC del router y despues solo arranca en ESA red
#    (asi no queda abierto por accidente en la Wi-Fi de una cafeteria o de la escuela).
#  - No toca el firewall, el router, el perfil de red ni ningun ajuste del sistema. No usa UPnP, tuneles ni terceros.
param(
  [switch]$ConfiarEnEstaRed,
  [string]$Ip = ''
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root

function Stop-Con([string]$msg) { Write-Host "NO SE ACTIVO LA RED LOCAL: $msg" -ForegroundColor Yellow; exit 1 }
function Test-Privada([string]$a) { return ($a -match '^10\.') -or ($a -match '^192\.168\.') -or ($a -match '^172\.(1[6-9]|2[0-9]|3[01])\.') }

# 1) IP privada de un adaptador fisico CON puerta de enlace (se excluyen los virtuales de WSL/Hyper-V/VPN)
$candidatas = @(Get-NetIPConfiguration | Where-Object {
    $_.NetAdapter.Status -eq 'Up' -and $_.IPv4DefaultGateway -and -not $_.NetAdapter.Virtual -and $_.IPv4Address
  } | ForEach-Object {
    [pscustomobject]@{ Alias = $_.InterfaceAlias; Ip = $_.IPv4Address[0].IPAddress; Gateway = $_.IPv4DefaultGateway[0].NextHop; Index = $_.InterfaceIndex }
  } | Where-Object { Test-Privada $_.Ip })
if ($Ip) { $candidatas = @($candidatas | Where-Object { $_.Ip -eq $Ip }) }
if ($candidatas.Count -eq 0) { Stop-Con 'no hay ninguna conexion Wi-Fi o por cable con IP privada. Conecta la computadora a tu red.' }
if ($candidatas.Count -gt 1) {
  $candidatas | Format-Table Alias, Ip, Gateway | Out-String | Write-Host
  Stop-Con 'hay varias conexiones; indica cual con -Ip <direccion>.'
}
$red = $candidatas[0]

# 2) Huella de la red: direccion fisica (MAC) del router
Test-Connection -ComputerName $red.Gateway -Count 1 -Quiet | Out-Null
$vecino = Get-NetNeighbor -InterfaceIndex $red.Index -IPAddress $red.Gateway -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $vecino -or $vecino.LinkLayerAddress -match '^(00-){5}00$') { Stop-Con 'no se pudo identificar el router de esta red.' }
$mac = $vecino.LinkLayerAddress
$lanDir = Join-Path $root 'secrets/lan'
New-Item -ItemType Directory -Force $lanDir | Out-Null
$confianza = Join-Path $lanDir 'red-de-confianza.txt'
$guardada = if (Test-Path $confianza) { (Get-Content $confianza -TotalCount 1).Trim() } else { '' }
if ($guardada -ne $mac) {
  if (-not $ConfiarEnEstaRed) {
    Write-Host "Red detectada: $($red.Alias)  IP $($red.Ip)  router $($red.Gateway)"
    Stop-Con 'esta red todavia no esta marcada como de confianza. Si es TU red de casa (nunca una publica), repite con -ConfiarEnEstaRed'
  }
  Set-Content -Path $confianza -Value $mac -Encoding ascii
}

$perfil = (Get-NetConnectionProfile -InterfaceIndex $red.Index -ErrorAction SilentlyContinue).NetworkCategory
Write-Host "Red de confianza: $($red.Alias)  IP $($red.Ip)  (perfil de Windows: $perfil)"
$apagados = @(Get-NetFirewallProfile | Where-Object { -not $_.Enabled } | ForEach-Object { $_.Name })
if ($apagados.Count -gt 0) { Write-Host "AVISO: el Firewall de Windows esta desactivado en el/los perfil(es): $($apagados -join ', '). No cambies esta Wi-Fi a uno de esos perfiles." -ForegroundColor Yellow }

docker info *> $null
if ($LASTEXITCODE -ne 0) { Stop-Con 'Docker Desktop no esta en marcha.' }

# 3) Certificados (la CA se reutiliza; el certificado del servidor se reemite si cambio la IP o esta por caducar)
# Caddy se detiene antes: si tiene montado el certificado, Docker Desktop no deja reemplazarlo.
$ErrorActionPreference = 'Continue'
docker compose rm -sf caddy 2>&1 | Out-Null
$ErrorActionPreference = 'Stop'
docker image inspect vogel-casino/backend:dev *> $null
if ($LASTEXITCODE -ne 0) { docker compose build tests | Out-Null }
docker run --rm --network none -v "${root}\backend\tools:/tools:ro" -v "${lanDir}:/salida" vogel-casino/backend:dev python /tools/lan_certs.py --ip $red.Ip --out /salida
if ($LASTEXITCODE -ne 0) { $ErrorActionPreference = 'Continue'; docker compose up -d caddy 2>&1 | Out-Null; Stop-Con 'no se pudieron preparar los certificados (el casino queda solo en localhost).' }
icacls $lanDir /inheritance:r /grant:r "$([Security.Principal.WindowsIdentity]::GetCurrent().Name):(OI)(CI)F" 'SYSTEM:(OI)(CI)F' *> $null

# 4) Arranque: solo cambian Caddy (publica LAN_IP:8443) y el backend (acepta el origen de la LAN)
$env:LAN_IP = $red.Ip
$ErrorActionPreference = 'Continue'
docker compose -f docker-compose.yml -f docker-compose.lan.yml up -d --wait --force-recreate caddy backend 2>&1 | Out-Null
$codigo = $LASTEXITCODE
if ($codigo -ne 0) { docker compose up -d --force-recreate caddy backend 2>&1 | Out-Null; Stop-Con 'Docker no pudo publicar el puerto en esa IP; se dejo solo en localhost.' }

# 5) Comprobacion: el puerto 8443 escucha SOLO en la IP de la LAN y en 127.0.0.1, y solo Caddy publica puertos
$escucha = @(Get-NetTCPConnection -State Listen -LocalPort 8443 -ErrorAction SilentlyContinue | ForEach-Object { $_.LocalAddress } | Sort-Object -Unique)
$extra = @($escucha | Where-Object { $_ -ne $red.Ip -and $_ -ne '127.0.0.1' })
$otros = @(docker ps --filter 'label=com.docker.compose.project=vogel-casino' --format '{{.Names}} {{.Ports}}' | Where-Object { $_ -match '->' -and $_ -notmatch 'caddy' })
if ($extra.Count -gt 0 -or $otros.Count -gt 0) {
  docker compose up -d --force-recreate caddy backend 2>&1 | Out-Null
  Stop-Con "se detecto una exposicion no prevista ($($extra -join ',') $($otros -join ','))."
}
Write-Host ''
Write-Host 'RED LOCAL ACTIVADA' -ForegroundColor Green
Write-Host "  En la computadora:  https://localhost:8443"
Write-Host "  En el telefono:     https://$($red.Ip):8443     (misma Wi-Fi; no uses la red de invitados)"
Write-Host "  Certificado para el telefono (una sola vez): $lanDir\vogel-casino-ca.crt"
Write-Host '  Apagar la red local: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/lan-stop.ps1'
