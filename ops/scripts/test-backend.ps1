# Ejecuta TODAS las pruebas del backend contra servicios REALES: PostgreSQL (base vogel_casino_test), Redis (DB 15)
# y Mailpit, dentro de la red interna de Docker. Guarda la salida en docs/evidencia/h2/ (la de H1 queda intacta en h1/).
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/test-backend.ps1 [-Args '-k mfa']
param([string]$ExtraArgs = '')
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
$ev = Join-Path $root 'docs/evidencia/h2'
New-Item -ItemType Directory -Force $ev | Out-Null

# --wait: en un volumen nuevo PostgreSQL tarda en estar listo y los guiones de roles fallaban (R-07)
docker compose up -d --wait postgres redis mailpit 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'FALLO: los servicios no quedaron sanos'; exit 1 }
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-maintenance-role.ps1
if ($LASTEXITCODE -ne 0) { exit 1 }
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-ledger-role.ps1
if ($LASTEXITCODE -ne 0) { exit 1 }
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/prepare-test-db.ps1
if ($LASTEXITCODE -ne 0) { exit 1 }
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-treasurer-role.ps1
if ($LASTEXITCODE -ne 0) { exit 1 }
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-sports-role.ps1
if ($LASTEXITCODE -ne 0) { exit 1 }
docker compose --profile tools build tests 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'FALLO: no se pudo construir la imagen de pruebas'; exit 1 }

$cmd = @('pytest', '-p', 'no:cacheprovider', '-q', '--junitxml=/tmp/junit.xml') + @($ExtraArgs -split ' ' | Where-Object { $_ })
$out = docker compose --profile tools run --rm tests @cmd 2>&1 | Out-String
$code = $LASTEXITCODE
Set-Content -Path (Join-Path $ev 'pytest-backend.txt') -Value ($out + "`n[exit=$code]") -Encoding utf8
$out
exit $code
