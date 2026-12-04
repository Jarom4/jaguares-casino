# VOGEL CASINO · Fase 3 · ENSAYO de producción en un "servidor simulado" (Docker dentro de Docker, contenedor
# vc-ensayo). Ejecuta los MISMOS scripts del servidor (install.sh, backup.sh, restore-verify.sh, verify.sh) con las
# MISMAS imágenes, pero con DOMAIN=localhost y la CA interna de Caddy. No toca el casino local (proyecto vogel-casino
# del Docker de esta PC): todo vive dentro de vc-ensayo y se borra con -Down.
# Uso: ensayo.ps1 [-Down] [-SkipInstall]
param([switch]$Down, [switch]$SkipInstall)
$ErrorActionPreference = 'Continue'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
$N = 'vc-ensayo'
function X([string]$cmd) { docker exec $N bash -lc $cmd; if ($LASTEXITCODE -ne 0) { throw "falló en el ensayo: $cmd" } }

if ($Down) { docker rm -f $N 2>$null | Out-Null; docker volume rm vc-ensayo-docker 2>$null | Out-Null; 'ensayo eliminado'; exit 0 }

if (-not $SkipInstall) {
  powershell -NoProfile -ExecutionPolicy Bypass -File deploy/local/stage.ps1 | Out-Null
  if (-not (docker ps -q --filter "name=^$N$")) {
    docker run -d --privileged --name $N -v vc-ensayo-docker:/var/lib/docker --memory 3g docker:29-dind | Out-Null
    for ($i = 0; $i -lt 60; $i++) { docker exec $N docker info 2>$null | Out-Null; if ($LASTEXITCODE -eq 0) { break }; Start-Sleep 2 }
    docker exec $N sh -c 'apk add --no-cache bash jq openssl coreutils findutils >/dev/null'
  }
  Write-Host '== copiando imágenes y configuración al servidor simulado'
  docker cp deploy/out/images.tar "${N}:/root/images.tar"
  X 'docker load -i /root/images.tar | tail -n 4 && rm -f /root/images.tar'
  docker cp deploy/out/bundle.tgz "${N}:/root/bundle.tgz"
  X 'mkdir -p /opt/vogel-casino && tar -xzf /root/bundle.tgz -C /opt/vogel-casino && rm /root/bundle.tgz'
  # Diferencias del ensayo: dominio localhost y certificado de la CA interna.
  X 'cd /opt/vogel-casino && cp caddy/tls-internal.caddy caddy/tls.caddy && echo DOMAIN=localhost > .env && echo ADMIN_FROM_INTERNET=true >> .env'
  Write-Host '== install.sh'
  docker exec $N bash /opt/vogel-casino/server/install.sh
  if ($LASTEXITCODE -ne 0) { throw 'install.sh falló en el ensayo' }
}

# ---------------------------------------------------------------- pruebas del casino desplegado (mismo spec que en la nube)
$S = Join-Path $env:TEMP 'vc-ensayo'
New-Item -ItemType Directory -Force "$S\out" | Out-Null
$adminEmail = "e2e.prod.admin.$([guid]::NewGuid().ToString('N').Substring(0,10))@example.com"
Write-Host "== administrador de PRUEBA del ensayo: $adminEmail"
X "bash /opt/vogel-casino/server/e2e-admin.sh $adminEmail"
if ($LASTEXITCODE -ne 0) { throw 'no se pudo crear el administrador de prueba' }
docker cp "${N}:/root/e2e_admin_pw" "$S\admin_pw" | Out-Null
docker cp "${N}:/opt/vogel-casino/secrets/mailpit_ui_password.txt" "$S\mailpit_pw" | Out-Null
Write-Host '== pruebas de producción (Playwright) contra https://localhost del servidor simulado'
$root = (Get-Location).Path
docker run --rm --init --ipc=host --network "container:$N" `
  -e BASE_URL=https://localhost -e IGNORE_TLS=1 -e MAILPIT_URL=http://127.0.0.1:8025 -e ADMIN_EMAIL=$adminEmail `
  -v "$root\deploy\e2e\prod.config.ts:/e2e/prod.config.ts:ro" -v "$root\deploy\e2e\prod:/e2e/prod:ro" `
  -v "$S\mailpit_pw:/run/secrets/mailpit_pw:ro" -v "$S\admin_pw:/run/secrets/admin_pw:ro" -v "$S\out:/results" `
  vogel-casino/e2e:f2 npx playwright test -c prod.config.ts
$e2e = $LASTEXITCODE
Remove-Item "$S\admin_pw", "$S\mailpit_pw" -Force -ErrorAction SilentlyContinue
Write-Host "== respaldo, ensayo de restauración e integridad DESPUÉS de jugar"
X 'bash /opt/vogel-casino/server/backup.sh'
X 'bash /opt/vogel-casino/server/restore-verify.sh'
X 'bash /opt/vogel-casino/server/e2e-close.sh'
Write-Host "capturas en $S\out\capturas"
if ($e2e -ne 0) { throw "pruebas de producción: fallaron (código $e2e)" }
'ENSAYO COMPLETO: instalación, pruebas, respaldo, restauración e integridad OK'
