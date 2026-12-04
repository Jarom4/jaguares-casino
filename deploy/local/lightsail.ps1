# VOGEL CASINO · Fase 3 · Crea la infraestructura en AWS Lightsail (región us-east-2, Ohio). GENERA COSTO:
#   instancia Linux de 2 GB / 2 vCPU / 60 GB SSD / 3 TB de transferencia con IPv4 = 12 USD al mes (precio publicado),
#   más las instantáneas automáticas (≈ 0.05 USD por GB-mes de lo que cambie). La IP fija es gratis mientras esté unida.
# Solo se ejecuta con la autorización del propietario y después de `aws login`. Es idempotente: si algo ya existe, lo usa.
# Hace: llave SSH propia del proyecto, instancia Ubuntu 24.04, IP fija, cortafuegos (22 solo desde tu IP actual,
# 80 y 443 abiertos), instantáneas automáticas diarias. Escribe deploy/out/servidor.json (IP y dominio).
param(
  [string]$Region = 'us-east-2',
  [string]$Zone = 'us-east-2a',
  [string]$Name = 'vogel-casino',
  [switch]$IUnderstandItCosts
)
$ErrorActionPreference = 'Continue'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
if (-not $IUnderstandItCosts) { throw 'Este script crea recursos con costo mensual. Ejecútalo con -IUnderstandItCosts después de autorizarlo.' }
function Aws { $o = aws --region $Region @args --output json 2>&1; if ($LASTEXITCODE -ne 0) { throw "aws $($args -join ' '): $o" }; if ($o) { ($o | Out-String) | ConvertFrom-Json } }

aws sts get-caller-identity --output json 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'La sesión de AWS no está activa: ejecuta `aws login` primero.' }

# 1) Llave SSH exclusiva del casino (nunca sale de esta PC; Lightsail solo recibe la parte pública).
$key = Join-Path $HOME '.ssh\vogel_casino_ed25519'
if (-not (Test-Path $key)) {
  ssh-keygen -q -t ed25519 -N '""' -C 'vogel-casino-deploy' -f $key
  icacls $key /inheritance:r /grant:r "$([System.Security.Principal.WindowsIdentity]::GetCurrent().Name):(R,W)" | Out-Null
}
$pairs = (Aws lightsail get-key-pairs).keyPairs.name
if ($pairs -notcontains "$Name-key") { Aws lightsail import-key-pair --key-pair-name "$Name-key" --public-key-base64 (Get-Content "$key.pub" -Raw).Trim() | Out-Null; 'llave pública registrada' }

# 2) Plan: el de 2 GB con IPv4 (se busca por memoria y plataforma, no por un nombre fijo que AWS podría cambiar).
$bundle = (Aws lightsail get-bundles --include-inactive false).bundles |
  Where-Object { $_.ramSizeInGb -eq 2 -and $_.supportedPlatforms -contains 'LINUX_UNIX' -and $_.isActive -and $_.publicIpv4AddressCount -ne 0 -and $_.bundleId -notmatch 'ipv6' } |
  Sort-Object price | Select-Object -First 1
if (-not $bundle) { throw 'no se encontró el plan de 2 GB con IPv4' }
"plan: $($bundle.bundleId) · $($bundle.price) USD/mes · $($bundle.cpuCount) vCPU · $($bundle.ramSizeInGb) GB · $($bundle.diskSizeInGb) GB"

# 3) Instancia
$exists = $true
try { Aws lightsail get-instance --instance-name $Name | Out-Null } catch { $exists = $false }
if (-not $exists) {
  Aws lightsail create-instances --instance-names $Name --availability-zone $Zone --blueprint-id ubuntu_24_04 `
    --bundle-id $bundle.bundleId --key-pair-name "$Name-key" --ip-address-type ipv4 `
    --tags key=proyecto,value=vogel-casino | Out-Null
  'instancia creada; esperando a que arranque…'
}
for ($i = 0; $i -lt 60; $i++) { $st = (Aws lightsail get-instance --instance-name $Name).instance.state.name; if ($st -eq 'running') { break }; Start-Sleep 5 }
"estado: $st"

# 4) IP fija
$ips = (Aws lightsail get-static-ips).staticIps
if (-not ($ips | Where-Object name -eq "$Name-ip")) { Aws lightsail allocate-static-ip --static-ip-name "$Name-ip" | Out-Null }
$sip = (Aws lightsail get-static-ip --static-ip-name "$Name-ip").staticIp
if (-not $sip.isAttached) { Aws lightsail attach-static-ip --static-ip-name "$Name-ip" --instance-name $Name | Out-Null; $sip = (Aws lightsail get-static-ip --static-ip-name "$Name-ip").staticIp }
$ip = $sip.ipAddress
"IP fija: $ip"

# 5) Cortafuegos: SSH solo desde la IP pública actual de esta PC; web abierta. (Reemplaza todas las reglas.)
$my = (Invoke-RestMethod -Uri 'https://checkip.amazonaws.com' -TimeoutSec 10).Trim()
$ports = @(
  @{ fromPort = 22; toPort = 22; protocol = 'tcp'; cidrs = @("$my/32"); ipv6Cidrs = @() },
  @{ fromPort = 80; toPort = 80; protocol = 'tcp'; cidrs = @('0.0.0.0/0'); ipv6Cidrs = @('::/0') },
  @{ fromPort = 443; toPort = 443; protocol = 'tcp'; cidrs = @('0.0.0.0/0'); ipv6Cidrs = @('::/0') }
) | ConvertTo-Json -Compress
$tmp = New-TemporaryFile; Set-Content $tmp $ports -Encoding ascii
Aws lightsail put-instance-public-ports --instance-name $Name --port-infos "file://$tmp" | Out-Null; Remove-Item $tmp
"cortafuegos: 22 solo desde $my, 80 y 443 abiertos"

# 6) Instantáneas automáticas diarias (Lightsail conserva las 7 más recientes)
try { Aws lightsail enable-add-on --resource-name $Name --add-on-request 'addOnType=AutoSnapshot,autoSnapshotAddOnRequest={snapshotTimeOfDay=09:00}' | Out-Null; 'instantáneas automáticas diarias: activadas (09:00 UTC)' } catch { "aviso instantáneas: $_" }

$domain = "vogel-casino.$($ip -replace '\.', '-').sslip.io"
New-Item -ItemType Directory -Force deploy/out | Out-Null
@{ ip = $ip; domain = $domain; region = $Region; instance = $Name; ssh_key = $key; ssh_from = $my } | ConvertTo-Json | Set-Content deploy/out/servidor.json -Encoding utf8
"dominio provisional (sin compra, certificado real): https://$domain"
