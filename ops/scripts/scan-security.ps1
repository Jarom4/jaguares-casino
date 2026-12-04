# Escaneos de seguridad de H0: Trivy (imagenes y configuracion), pip-audit, npm audit y gitleaks.
# Guarda la evidencia en docs/evidencia/h0/. No oculta hallazgos: imprime los totales reales.
# Uso:  powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/scan-security.ps1
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
$ev = Join-Path $root 'docs/evidencia/h0'
New-Item -ItemType Directory -Force $ev | Out-Null
$trivy = 'aquasec/trivy:0.76.2@sha256:8f6bb947dbc528902e11f2f5be52f7b519f6a39d5d148f41166f2040499768fb'
$node  = 'node:24.22.3-alpine@sha256:116b800c3754b440ee0aa3ed2f20f5bf3d99a554bfd9adeea09ea8017f6e85f5'
$summary = New-Object System.Collections.Generic.List[string]

# --- Trivy: vulnerabilidades en imagenes (todas propias: las oficiales llevan solo `apk upgrade` encima)
$images = @('vogel-casino/backend:h0','vogel-casino/frontend:h0','vogel-casino/postgres:h0',
  'vogel-casino/redis:h0',
  'vogel-casino/caddy:h0',
  'vogel-casino/mailpit:h0')
foreach ($i in $images) {
  $json = docker run --rm -v //var/run/docker.sock:/var/run/docker.sock -v vogel-trivy-cache:/root/.cache $trivy image --quiet --severity HIGH,CRITICAL --scanners vuln --format json $i 2>$null | Out-String
  $o = $json | ConvertFrom-Json
  $all = @($o.Results | ForEach-Object { $_.Vulnerabilities } | Where-Object { $_ })
  $fix = @($all | Where-Object { $_.FixedVersion })
  $crit = @($all | Where-Object { $_.Severity -eq 'CRITICAL' })
  $line = "TRIVY imagen $($i.Split('@')[0]) :: HIGH+CRITICAL=$($all.Count) (CRITICAL=$($crit.Count)) con correccion disponible=$($fix.Count) sin correccion=$($all.Count - $fix.Count)"
  Write-Host $line; $summary.Add($line)
  $fix | Select-Object VulnerabilityID,PkgName,InstalledVersion,FixedVersion,Severity | Format-Table -AutoSize | Out-String -Width 250 | Add-Content (Join-Path $ev 'trivy-detalle-con-correccion.txt') -Encoding utf8
}

# --- Trivy: configuracion (Dockerfile, compose, Caddyfile no aplica) con severidad HIGH/CRITICAL
$cfg = docker run --rm -v "${root}:/repo:ro" -v vogel-trivy-cache:/root/.cache $trivy config --quiet --severity HIGH,CRITICAL --skip-dirs /repo/secrets --skip-dirs /repo/docs --format table /repo 2>&1 | Out-String
Set-Content (Join-Path $ev 'trivy-config.txt') $cfg -Encoding utf8
$line = "TRIVY config :: " + $(if ($cfg -match 'Failures:\s*(\d+)') { "fallos HIGH/CRITICAL=$($Matches[1])" } else { 'sin fallos HIGH/CRITICAL reportados' })
Write-Host $line; $summary.Add($line)

# --- pip-audit sobre los tres bloqueos de Python
foreach ($f in 'requirements.txt','requirements-dev.txt','requirements-compat.txt') {
  $r = docker run --rm -v "${root}/backend:/b:ro" -w /b vogel-casino/backend:dev pip-audit --require-hashes -r $f --disable-pip 2>&1 | Out-String
  Set-Content (Join-Path $ev "pip-audit-$f") $r -Encoding utf8
  $line = "PIP-AUDIT $f :: " + ($r -split "`n" | Where-Object { $_ -match 'No known|Found|vulnerab' } | Select-Object -First 1)
  Write-Host $line; $summary.Add($line)
}

# --- npm audit
$r = docker run --rm -v "${root}/frontend:/app" -w /app $node npm audit --audit-level=low 2>&1 | Out-String
Set-Content (Join-Path $ev 'npm-audit.txt') $r -Encoding utf8
$line = "NPM-AUDIT frontend :: " + ($r -split "`n" | Where-Object { $_ -match 'vulnerabilit' } | Select-Object -First 1)
Write-Host $line; $summary.Add($line)

# --- Semgrep (análisis estático de código propio). Solo DESCARGA reglas del registro: el código no sale del equipo
#     (--metrics=off). --no-git-ignore para incluir también los archivos aún sin confirmar.
$semgrep = 'semgrep/semgrep@sha256:6e1b04340e60e910fbb4ddbf3c857ab0918f064417ad5ac530014ccb3cf8c8f1'
$sg = docker run --rm -v "${root}:/src:ro" -w /src $semgrep semgrep scan --metrics=off --disable-version-check --no-git-ignore `
  --config p/python --config p/owasp-top-ten --config p/typescript --config p/react --config p/secrets `
  --exclude node_modules --exclude docs --exclude tests --exclude e2e --exclude secrets backend/app backend/migrations frontend/src 2>&1 | Out-String
Set-Content (Join-Path $ev 'semgrep.txt') $sg -Encoding utf8
$line = "SEMGREP código propio :: " + ($sg -split "`n" | Where-Object { $_ -match 'Ran \d+ rules' } | Select-Object -First 1)
Write-Host $line; $summary.Add($line)

# --- gitleaks sobre el historial de Git (si ya hay commits)
$hasCommits = (git rev-parse --verify HEAD 2>$null)
if ($hasCommits) {
  $g = docker run --rm -v "${root}:/repo" -w /repo -e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0=/repo 'zricethezav/gitleaks:v8.30.1@sha256:c00b6bd0aeb3071cbcb79009cb16a60dd9e0a7c60e2be9ab65d25e6bc8abbb7f' git --redact --no-banner /repo 2>&1 | Out-String
  Set-Content (Join-Path $ev 'gitleaks-historial.txt') $g -Encoding utf8
  $line = "GITLEAKS historial :: " + ($g -split "`n" | Where-Object { $_ -match 'no leaks|leaks found' } | Select-Object -First 1)
  Write-Host $line; $summary.Add($line)
}
$summary | Set-Content (Join-Path $ev 'scan-resumen.txt') -Encoding utf8
