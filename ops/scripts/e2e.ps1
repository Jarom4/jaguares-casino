# Pruebas extremo a extremo (Playwright + Chromium) contra https://localhost:8443 a través de Caddy.
# - Crea un administrador de prueba en la base de DESARROLLO (contraseña aleatoria, nunca se imprime).
# - Ejecuta el navegador dentro de un contenedor que comparte la red de Caddy (localhost:8443 = el proxy real).
# - Al terminar borra a todos los usuarios e2e.* (con el rol migrador; la auditoría se conserva, es inmutable).
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/e2e.ps1
$ErrorActionPreference = 'Continue'
# Opcional: -Spec h6.spec.ts ejecuta solo ese archivo.
$e2eArgs = @(); if ($args.Count -gt 0) { $e2eArgs = @('npx', 'playwright', 'test') + $args }
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
$out = Join-Path $root 'docs/evidencia/h1/e2e'
New-Item -ItemType Directory -Force $out | Out-Null
Get-ChildItem $out -Recurse -File -ErrorAction SilentlyContinue | Remove-Item -Force

docker compose up -d 2>&1 | Out-Null
$caddy = (docker compose ps -q caddy)
if (-not $caddy) { Write-Host 'FALLO: Caddy no está en marcha'; exit 1 }

# Los límites de intentos viven en Redis (datos desechables): se vacían para que una ejecución anterior de pruebas
# (misma IP de origen) no bloquee a la siguiente. Esto NO desactiva el límite: la propia prueba lo ejercita.
docker compose exec -T redis sh -c 'REDISCLI_AUTH=$(cat /run/secrets/redis_password) redis-cli FLUSHDB' | Out-Null

# Administradores de prueba (las contraseñas viajan por variable de entorno, no por la línea de comandos):
# el 1.º configura TOTP (con QR local) y el 2.º configura una llave de seguridad (autenticador virtual de Chromium).
function New-E2EAdmin([string]$tag) {
  $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
  $b = New-Object byte[] 18; $rng.GetBytes($b)
  $pw = ([Convert]::ToBase64String($b) -replace '[^A-Za-z0-9]', '') + ' sin-simbolos-pero-larga'
  $mail = "e2e.$tag.$([guid]::NewGuid().ToString('N').Substring(0,8))@example.com"
  $env:E2E_NEW_EMAIL = $mail; $env:E2E_NEW_PW = $pw
  $py = "import asyncio, os; from app.cli import create_admin; m = os.environ['E2E_NEW_EMAIL']; print(asyncio.run(create_admin(m, 'e2e_' + m.split('.')[1] + '_' + m.split('.')[2][:6], os.environ['E2E_NEW_PW'])))"
  # R1: los administradores solo se crean fuera de la aplicación (servicio admin-cli, rol migrador)
  docker compose --profile tools run --rm -T -e E2E_NEW_EMAIL -e E2E_NEW_PW --entrypoint python admin-cli -c $py 2>$null | Out-Null
  $ok = ($LASTEXITCODE -eq 0)
  Remove-Item Env:\E2E_NEW_EMAIL, Env:\E2E_NEW_PW -ErrorAction SilentlyContinue
  if (-not $ok) { Write-Host 'FALLO: no se pudo crear el administrador de prueba'; exit 1 }
  return @($mail, $pw)
}
$a1 = New-E2EAdmin 'admin'; $env:E2E_ADMIN_EMAIL = $a1[0]; $env:E2E_ADMIN_PW = $a1[1]
$a2 = New-E2EAdmin 'adminkey'; $env:E2E_ADMIN2_EMAIL = $a2[0]; $env:E2E_ADMIN2_PW = $a2[1]
$a3 = New-E2EAdmin 'apra'; $env:E2E_ADMIN3_EMAIL = $a3[0]; $env:E2E_ADMIN3_PW = $a3[1]
$a4 = New-E2EAdmin 'aprb'; $env:E2E_ADMIN4_EMAIL = $a4[0]; $env:E2E_ADMIN4_PW = $a4[1]

# Jugadores de prueba de Dados (creados por la vía contable normal; el registro por la interfaz tiene límite por IP y no se debilita).
$env:E2E_PLAYER_COUNT = '76'; $lowIndex = 5
$env:E2E_PLAYERS = (Get-Content (Join-Path $root 'ops/scripts/e2e_make_players.py') -Raw -Encoding utf8 | docker compose exec -T -e E2E_PLAYER_COUNT backend python -) -join ''
if ($LASTEXITCODE -ne 0 -or -not $env:E2E_PLAYERS.StartsWith('[')) { Write-Host 'FALLO: no se pudieron crear los jugadores de prueba'; exit 1 }

# Jugador con saldo insuficiente: ajuste REAL con dos administradores de prueba y sus dos firmas en la tesorería (R1)
$env:E2E_LOW_EMAIL = ($env:E2E_PLAYERS | ConvertFrom-Json)[$lowIndex].email
docker compose --profile tools build -q tests 2>$null | Out-Null
$lowOut = (Get-Content (Join-Path $root 'ops/scripts/e2e_low_balance.py') -Raw -Encoding utf8 | docker compose --profile tools run --rm -T -e E2E_LOW_EMAIL -e DB_NAME=vogel_casino -e APP_ENV=development tests python - 2>$null) -join "`n"
if ($lowOut -notmatch 'OK') { Write-Host 'FALLO: no se pudo preparar el jugador con saldo insuficiente'; exit 1 }
Remove-Item Env:\E2E_LOW_EMAIL -ErrorAction SilentlyContinue

docker build -q -t vogel-casino/e2e:h1 frontend/e2e | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'FALLO: build de la imagen E2E'; exit 1 }

$pwFile = Join-Path $root 'secrets/mailpit_ui_password.txt'
docker run --rm --init --ipc=host --network "container:$caddy" `
  -e E2E_ADMIN_EMAIL -e E2E_ADMIN_PW -e E2E_ADMIN2_EMAIL -e E2E_ADMIN2_PW -e E2E_ADMIN3_EMAIL -e E2E_ADMIN3_PW -e E2E_ADMIN4_EMAIL -e E2E_ADMIN4_PW -e E2E_PLAYERS `
  -v "${pwFile}:/run/secrets/mailpit_pw:ro" `
  -v "${out}:/results" `
  vogel-casino/e2e:h1 @e2eArgs 2>&1 | Tee-Object -FilePath (Join-Path $root 'docs/evidencia/h1/playwright.txt')
$code = $LASTEXITCODE

# Limpieza de los datos de prueba (solo usuarios e2e.*)
# Desde H2 los usuarios con billetera NO se borran (el ledger es inmutable y sus claves foraneas lo impiden a proposito):
# se CIERRAN (no pueden iniciar sesion ni aparecen en clasificaciones) y se revocan sus sesiones. Solo se borran los e2e.* sin billetera.
$sql = "UPDATE users SET status = 'closed' WHERE email LIKE 'e2e.%' AND (id IN (SELECT user_id FROM wallets) OR id IN (SELECT requested_by FROM admin_requests) OR id IN (SELECT decided_by FROM admin_requests WHERE decided_by IS NOT NULL)); UPDATE sessions SET revoked_at = now(), revoke_reason = 'e2e' WHERE revoked_at IS NULL AND user_id IN (SELECT id FROM users WHERE email LIKE 'e2e.%'); DELETE FROM users WHERE email LIKE 'e2e.%' AND status <> 'closed' AND id NOT IN (SELECT user_id FROM wallets);"
$sh = 'PGPASSWORD=$(cat /run/secrets/vc_migrator_password) psql -h 127.0.0.1 -U vc_migrator -d vogel_casino -q'
$sql | docker compose exec -T postgres sh -c $sh | Out-Null
Remove-Item Env:\E2E_ADMIN3_PW, Env:\E2E_ADMIN3_EMAIL, Env:\E2E_ADMIN4_PW, Env:\E2E_ADMIN4_EMAIL -ErrorAction SilentlyContinue
Remove-Item Env:\E2E_ADMIN_PW, Env:\E2E_ADMIN_EMAIL, Env:\E2E_ADMIN2_PW, Env:\E2E_ADMIN2_EMAIL, Env:\E2E_PLAYERS, Env:\E2E_PLAYER_COUNT -ErrorAction SilentlyContinue
"[exit=$code]" | Add-Content (Join-Path $root 'docs/evidencia/h1/playwright.txt')
exit $code
