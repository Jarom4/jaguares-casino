# VOGEL CASINO · Fase 3 · Despliega (o actualiza) el casino en el servidor creado por lightsail.ps1.
# Sube las imágenes y la configuración, prepara el servidor la primera vez (bootstrap.sh) y ejecuta install.sh, que
# hace un respaldo verificado antes de cualquier actualización. Nunca sube secretos: se generan en el servidor.
# Uso: deploy.ps1 [-Domain otro.dominio] [-SkipBuild]
param([string]$Domain = '', [switch]$SkipBuild, [switch]$AdminFromInternet = $true)
$ErrorActionPreference = 'Continue'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
$srv = Get-Content deploy/out/servidor.json -Raw | ConvertFrom-Json
if (-not $Domain) { $Domain = $srv.domain }
$kh = Join-Path $HOME '.ssh\vogel_casino_known_hosts'
$sshArgs = @('-i', $srv.ssh_key, '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=accept-new', '-o', "UserKnownHostsFile=$kh", '-o', 'ConnectTimeout=15')
$target = "ubuntu@$($srv.ip)"
function Remote([string]$cmd) { ssh @sshArgs $target $cmd; if ($LASTEXITCODE -ne 0) { throw "falló en el servidor: $cmd" } }

if (-not $SkipBuild) {
  powershell -NoProfile -ExecutionPolicy Bypass -File deploy/local/build-images.ps1
  if ($LASTEXITCODE -ne 0) { throw 'construcción de imágenes' }
}
powershell -NoProfile -ExecutionPolicy Bypass -File deploy/local/stage.ps1 | Out-Null

Write-Host "== conexión con $target"
for ($i = 0; $i -lt 30; $i++) { ssh @sshArgs $target 'true' 2>$null; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep 5 }

Write-Host '== subiendo configuración e imágenes (283 MB aprox.)'
scp @sshArgs deploy/out/bundle.tgz deploy/out/images.tar deploy/out/images.tar.sha256 "${target}:/home/ubuntu/"
if ($LASTEXITCODE -ne 0) { throw 'scp falló' }
Remote 'cd /home/ubuntu && sha256sum -c images.tar.sha256'

Write-Host '== preparación del servidor (solo hace cambios la primera vez)'
Remote 'sudo mkdir -p /opt/vogel-casino && sudo tar -xzf /home/ubuntu/bundle.tgz -C /opt/vogel-casino --no-same-owner && sudo bash /opt/vogel-casino/server/bootstrap.sh'
Remote 'sudo docker load -i /home/ubuntu/images.tar | tail -n 4 && rm -f /home/ubuntu/images.tar /home/ubuntu/bundle.tgz'

# .env: se crea una vez; después solo se ajusta DOMAIN (el propietario añade SMTP_* allí mismo).
$adm = if ($AdminFromInternet) { 'true' } else { 'false' }
Remote "cd /opt/vogel-casino && sudo touch .env && sudo chmod 600 .env && sudo sed -i '/^DOMAIN=/d;/^ADMIN_FROM_INTERNET=/d' .env && echo 'DOMAIN=$Domain' | sudo tee -a .env >/dev/null && echo 'ADMIN_FROM_INTERNET=$adm' | sudo tee -a .env >/dev/null"

Write-Host '== instalación / actualización'
Remote 'sudo bash /opt/vogel-casino/server/install.sh'
Write-Host "LISTO: https://$Domain"
