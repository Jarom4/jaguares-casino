# SIMULACRO DE CAIDA DE POSTGRESQL (criterio 15 de H3) contra la infraestructura REAL de desarrollo.
# - Usa SOLO la base de PRUEBAS `vogel_casino_test` (limpia y migrada) del PostgreSQL de este proyecto. No toca `vogel_casino`,
#   ni volumenes, ni nada de otros proyectos.
# - Arranca el programa de simulacro en el contenedor de pruebas (apuestas autenticadas por la API real) y, cuando este lo
#   pide por archivos de senal, DETIENE y REINICIA el contenedor postgres de ESTE proyecto (parada ordenada, sin borrar datos).
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/drill-postgres.ps1
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
$sync = Join-Path $root 'backups\drill-sync'
$ev = Join-Path $root 'docs\evidencia\h3'
New-Item -ItemType Directory -Force $sync, $ev | Out-Null
Get-ChildItem $sync -ErrorAction SilentlyContinue | Remove-Item -Force

docker compose up -d postgres redis mailpit 2>&1 | Out-Null
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-maintenance-role.ps1 | Out-Null
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-ledger-role.ps1 | Out-Null

# pg_hba.conf solo admite las bases vogel_casino y vogel_casino_test: el simulacro usa la de PRUEBAS (sin datos de
# usuarios reales), que se deja limpia y migrada antes de empezar. La base de desarrollo `vogel_casino` NO se toca.
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/prepare-test-db.ps1 | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'FALLO: no se pudo preparar la base de pruebas'; exit 1 }

docker compose --profile tools build tests 2>&1 | Out-Null
$mig = docker compose --profile tools run --rm tests sh -c 'alembic downgrade base && alembic upgrade head' 2>&1 | Out-String
if ($LASTEXITCODE -ne 0) { Write-Host $mig; Write-Host 'FALLO: migraciones'; exit 1 }
Write-Host 'Base de pruebas limpia y migrada (0001..0006).'

$log = Join-Path $ev 'simulacro-postgres-caido.txt'
Set-Content -Path $log -Value "Simulacro de caida de PostgreSQL - $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')`n" -Encoding utf8
$out = Join-Path $sync 'driver.log'
$errf = Join-Path $sync 'driver.err'
$proc = Start-Process -FilePath 'docker' -ArgumentList @('compose','--profile','tools','run','--rm','-v',"${sync}:/drill",'-e','DRILL_SYNC_DIR=/drill','tests','python','-m','drill.postgres_outage') -RedirectStandardOutput $out -RedirectStandardError $errf -PassThru -WindowStyle Hidden -WorkingDirectory $root

function Wait-PostgresHealthy {
  for ($i = 0; $i -lt 90; $i++) {
    $h = docker compose ps postgres --format '{{.Health}}' 2>$null
    if ($h -eq 'healthy') { return $true }
    Start-Sleep -Seconds 2
  }
  return $false
}

$printed = 0
while (-not $proc.HasExited) {
  if (Test-Path (Join-Path $sync 'stop.req')) {
    Remove-Item (Join-Path $sync 'stop.req') -Force
    Write-Host '>> Deteniendo PostgreSQL (parada ordenada)...'
    docker compose stop -t 5 postgres 2>&1 | Out-Null
    Add-Content $log "[orquestador] PostgreSQL DETENIDO $(Get-Date -Format 'HH:mm:ss')" -Encoding utf8
    Set-Content (Join-Path $sync 'stop.ack') 'ok'
  }
  if (Test-Path (Join-Path $sync 'start.req')) {
    Remove-Item (Join-Path $sync 'start.req') -Force
    Write-Host '>> Reiniciando PostgreSQL...'
    docker compose start postgres 2>&1 | Out-Null
    $ok = Wait-PostgresHealthy
    Add-Content $log "[orquestador] PostgreSQL REINICIADO healthy=$ok $(Get-Date -Format 'HH:mm:ss')" -Encoding utf8
    Set-Content (Join-Path $sync 'start.ack') 'ok'
  }
  Start-Sleep -Milliseconds 400
}
$proc.WaitForExit()
$code = $proc.ExitCode
# Seguridad: PostgreSQL debe quedar encendido y sano pase lo que pase
if ((docker compose ps postgres --format '{{.Health}}' 2>$null) -ne 'healthy') { docker compose start postgres | Out-Null; Wait-PostgresHealthy | Out-Null }

Get-Content $out -Encoding utf8 | Tee-Object -FilePath $log -Append
if (Test-Path $errf) { $e = Get-Content $errf -Raw -Encoding utf8; if ($e) { Add-Content $log "`n--- stderr ---`n$e" -Encoding utf8 } }
Add-Content $log "`n[exit=$code]" -Encoding utf8

Write-Host "`nEstado final de los servicios:"
docker compose ps --format '{{.Service}} {{.Status}}'
Write-Host "Base de desarrollo intacta:"
docker compose exec -T postgres psql -U postgres -d vogel_casino -Atc "select 'alembic', version_num from alembic_version" 2>&1
Write-Host "Simulacro terminado (exit=$code). Registro: docs/evidencia/h3/simulacro-postgres-caido.txt"
exit $code
