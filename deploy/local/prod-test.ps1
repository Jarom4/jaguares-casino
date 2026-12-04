# VOGEL CASINO · Fase 3 · Prueba el casino DESPLEGADO en Internet con el mismo spec del ensayo (deploy/e2e/prod).
#   - Crea un administrador de PRUEBA (e2e.prod.admin.*) con contraseña aleatoria generada en el servidor.
#   - Lee el correo de verificación por un túnel SSH a Mailpit (127.0.0.1:8025 del servidor, nunca expuesto).
#   - Al terminar CIERRA todas las cuentas e2e.prod.* (estado closed + sesiones revocadas; el historial y el ledger se
#     conservan) y borra las contraseñas temporales de esta PC.
param([string]$Domain = '')
$ErrorActionPreference = 'Continue'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
$srv = Get-Content deploy/out/servidor.json -Raw | ConvertFrom-Json
if (-not $Domain) { $Domain = $srv.domain }
$kh = Join-Path $HOME '.ssh\vogel_casino_known_hosts'
$sshArgs = @('-i', $srv.ssh_key, '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes', '-o', "UserKnownHostsFile=$kh")
$target = "ubuntu@$($srv.ip)"
$T = Join-Path $env:TEMP 'vc-prodtest'; New-Item -ItemType Directory -Force "$T\out" | Out-Null

$adminEmail = "e2e.prod.admin.$([guid]::NewGuid().ToString('N').Substring(0,10))@example.com"
ssh @sshArgs $target "sudo bash /opt/vogel-casino/server/e2e-admin.sh $adminEmail"
if ($LASTEXITCODE -ne 0) { throw 'no se pudo crear el administrador de prueba' }
ssh @sshArgs $target 'sudo cat /root/e2e_admin_pw' > "$T\admin_pw"
ssh @sshArgs $target 'sudo cat /opt/vogel-casino/secrets/mailpit_ui_password.txt' > "$T\mailpit_pw"

# Túnel SSH en un contenedor auxiliar; Playwright comparte su red y ve Mailpit en 127.0.0.1:8025.
docker rm -f vc-tunnel 2>$null | Out-Null
Copy-Item $srv.ssh_key "$T\key"; Copy-Item $kh "$T\known_hosts"
docker run -d --name vc-tunnel -v "$T\key:/k/key:ro" -v "$T\known_hosts:/k/known_hosts:ro" alpine:3.22 sh -c `
  "apk add --no-cache openssh-client >/dev/null && cp /k/key /tmp/key && chmod 600 /tmp/key && exec ssh -N -i /tmp/key -o IdentitiesOnly=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=/k/known_hosts -L 8025:127.0.0.1:8025 $target" | Out-Null
Start-Sleep 8
$root = (Get-Location).Path
docker run --rm --init --ipc=host --network container:vc-tunnel `
  -e BASE_URL="https://$Domain" -e MAILPIT_URL=http://127.0.0.1:8025 -e ADMIN_EMAIL=$adminEmail `
  -v "$root\deploy\e2e\prod.config.ts:/e2e/prod.config.ts:ro" -v "$root\deploy\e2e\prod:/e2e/prod:ro" `
  -v "$T\mailpit_pw:/run/secrets/mailpit_pw:ro" -v "$T\admin_pw:/run/secrets/admin_pw:ro" -v "$T\out:/results" `
  vogel-casino/e2e:f2 npx playwright test -c prod.config.ts
$code = $LASTEXITCODE
docker rm -f vc-tunnel 2>$null | Out-Null
Remove-Item "$T\admin_pw", "$T\mailpit_pw", "$T\key", "$T\known_hosts" -Force -ErrorAction SilentlyContinue

Write-Host '== cierre de las cuentas de prueba e integridad después de jugar'
ssh @sshArgs $target 'sudo bash /opt/vogel-casino/server/e2e-close.sh'
Write-Host "capturas: $T\out\capturas"
exit $code
