# H12: simulaciones LOCALES en un contenedor aislado: SIN red, SIN secretos y sin base de datos (no puede tocar el casino
# ni las partidas). El codigo se monta en solo lectura y los resultados quedan en la carpeta indicada.
# Uso:  powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/simulate.ps1 [-Game all] [-Rounds 0] [-Seed vogel-h12]
#       [-Out docs/evidencia/h12/simulaciones] [-MaxSeconds 900] [-Extra '--profiles estrategico,agresivo']
param(
  [string]$Game = 'all',
  [int]$Rounds = 0,
  [string]$Seed = 'vogel-h12',
  [string]$Out = 'docs/evidencia/h12/simulaciones',
  [int]$MaxSeconds = 900,
  [string]$Extra = ''
)
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
docker build -q --target dev -t vogel-casino/backend:dev backend | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'FALLO: build de la imagen de herramientas'; exit 1 }
$salida = Join-Path $root $Out
New-Item -ItemType Directory -Force $salida | Out-Null
$args = @('--game', $Game, '--seed', $Seed, '--max-seconds', "$MaxSeconds", '--out', '/salida')
if ($Rounds -gt 0) { $args += @('--rounds', "$Rounds") }
if ($Extra) { $args += @($Extra -split ' ' | Where-Object { $_ }) }
docker run --rm --network none --cpus 2 --memory 1g --pids-limit 100 --read-only --tmpfs /tmp `
  -v "${root}\backend:/srv:ro" -v "${salida}:/salida" -w /srv -e PYTHONPATH=/srv -e APP_ENV=simulation `
  --user 0:0 --cap-drop ALL --security-opt no-new-privileges vogel-casino/backend:dev python -m tools.sim @args
exit $LASTEXITCODE
