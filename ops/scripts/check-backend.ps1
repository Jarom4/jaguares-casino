# Ejecuta TODAS las comprobaciones del backend dentro de la imagen de verificación y guarda
# la evidencia en docs/evidencia/h0/. Devuelve código distinto de 0 si algo falla.
# Uso:  powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/check-backend.ps1
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
$ev = Join-Path $root 'docs/evidencia/h0'
New-Item -ItemType Directory -Force $ev | Out-Null

docker build -q --target dev -t vogel-casino/backend:dev backend | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'FALLO: build de la imagen dev'; exit 1 }

$checks = [ordered]@{
  'ruff-check'   = 'ruff check .'
  'ruff-format'  = 'ruff format --check .'
  'mypy'         = 'mypy'
  'import-linter'= 'lint-imports'
  'bandit'       = 'bandit -r app -c pyproject.toml'
  'pip-audit'    = 'pip-audit --require-hashes -r requirements.txt --disable-pip'
}
$failed = @()
foreach ($name in $checks.Keys) {
  $cmd = $checks[$name]
  $out = & docker run --rm vogel-casino/backend:dev sh -c "$cmd" 2>&1 | Out-String
  $code = $LASTEXITCODE
  Set-Content -Path (Join-Path $ev "backend-$name.txt") -Value ("`$ $cmd`n" + $out + "`n[exit=$code]") -Encoding utf8
  if ($code -eq 0) { Write-Host "OK     $name" } else { Write-Host "FALLO  $name (exit=$code)"; $failed += $name }
}
if ($failed.Count -gt 0) { Write-Host ("Fallaron: " + ($failed -join ', ')); exit 1 }
Write-Host 'Todas las comprobaciones del backend pasaron.'
