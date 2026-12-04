# Prueba del acceso por RED LOCAL (exige haber activado antes ops/scripts/lan-start.ps1). Un contenedor SEPARADO, con
# Chromium en perfil de telefono y la CA local instalada de verdad, entra por la IP de la computadora.
# NO sustituye a probar con un telefono fisico. Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/e2e-lan.ps1
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
$lan = Get-NetTCPConnection -State Listen -LocalPort 8443 -ErrorAction SilentlyContinue | Where-Object { $_.LocalAddress -ne '127.0.0.1' } | Select-Object -First 1
if (-not $lan) { Write-Host 'FALLO: la red local no esta activada (ejecuta lan-start.ps1)'; exit 1 }
$base = "https://$($lan.LocalAddress):8443"
$out = Join-Path $root 'docs/evidencia/h6/lan'
New-Item -ItemType Directory -Force $out | Out-Null
docker compose exec -T redis sh -c 'REDISCLI_AUTH=$(cat /run/secrets/redis_password) redis-cli FLUSHDB' | Out-Null
$env:E2E_PLAYER_COUNT = '1'; $env:E2E_LOW_INDEX = '-1'
$env:E2E_PLAYERS = (Get-Content (Join-Path $root 'ops/scripts/e2e_make_players.py') -Raw -Encoding utf8 | docker compose exec -T -e E2E_PLAYER_COUNT -e E2E_LOW_INDEX backend python -) -join ''
if (-not $env:E2E_PLAYERS.StartsWith('[')) { Write-Host 'FALLO: no se pudo crear el jugador de prueba'; exit 1 }
docker build -q -t vogel-casino/e2e:h1 frontend/e2e | Out-Null
docker build -q -t vogel-casino/e2e-lan:h6 -f frontend/e2e/lan/Dockerfile frontend/e2e | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'FALLO: build de la imagen de prueba'; exit 1 }
docker run --rm --init --ipc=host -e "LAN_BASE=$base" -e E2E_PLAYERS `
  -v "$root\secrets\lan\vogel-casino-ca.crt:/ca.crt:ro" -v "${out}:/results" `
  vogel-casino/e2e-lan:h6 2>&1 | Tee-Object -FilePath (Join-Path $out 'playwright-lan.txt')
$code = $LASTEXITCODE
$sql = "UPDATE users SET status = 'closed' WHERE email LIKE 'e2e.%' AND id IN (SELECT user_id FROM wallets); UPDATE sessions SET revoked_at = now(), revoke_reason = 'e2e' WHERE revoked_at IS NULL AND user_id IN (SELECT id FROM users WHERE email LIKE 'e2e.%');"
$sql | docker compose exec -T postgres sh -c 'PGPASSWORD=$(cat /run/secrets/vc_migrator_password) psql -h 127.0.0.1 -U vc_migrator -d vogel_casino -q' | Out-Null
Remove-Item Env:\E2E_PLAYERS, Env:\E2E_PLAYER_COUNT, Env:\E2E_LOW_INDEX -ErrorAction SilentlyContinue
exit $code
