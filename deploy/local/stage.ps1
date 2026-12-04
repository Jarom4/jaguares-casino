# VOGEL CASINO · Fase 3 · Arma la carpeta que se copia al servidor (/opt/vogel-casino) a partir del repositorio.
# Solo configuración y scripts: nunca secretos, respaldos ni datos. Finales de línea LF (se ejecutan en Linux).
param([string]$Dest = 'deploy/out/bundle')
$ErrorActionPreference = 'Continue'  # los avisos de docker van por stderr; se decide por el código de salida
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
if (Test-Path $Dest) { Remove-Item $Dest -Recurse -Force }
$map = [ordered]@{
  'deploy/docker-compose.prod.yml'          = 'docker-compose.yml'
  'deploy/docker-compose.smtp.yml'          = 'docker-compose.smtp.yml'
  'deploy/caddy/Caddyfile'                  = 'caddy/Caddyfile'
  'deploy/caddy/tls.caddy'                  = 'caddy/tls.caddy'
  'deploy/caddy/tls-internal.caddy'         = 'caddy/tls-internal.caddy'
  'ops/postgres/init/10-roles.sh'           = 'postgres/init/10-roles.sh'
  'ops/postgres/pg_hba.conf'                = 'postgres/pg_hba.conf'
  'deploy/server/bootstrap.sh'              = 'server/bootstrap.sh'
  'deploy/server/gen-secrets.sh'            = 'server/gen-secrets.sh'
  'deploy/server/install.sh'                = 'server/install.sh'
  'deploy/server/backup.sh'                 = 'server/backup.sh'
  'deploy/server/restore-verify.sh'         = 'server/restore-verify.sh'
  'deploy/server/verify.sh'                 = 'server/verify.sh'
  'deploy/server/e2e-admin.sh'              = 'server/e2e-admin.sh'
  'deploy/server/e2e-close.sh'              = 'server/e2e-close.sh'
  'deploy/server/sql/provision-roles.sql'   = 'server/sql/provision-roles.sql'
}
foreach ($src in $map.Keys) {
  $dst = Join-Path $Dest $map[$src]
  New-Item -ItemType Directory -Force (Split-Path -Parent $dst) | Out-Null
  $text = [System.IO.File]::ReadAllText((Resolve-Path $src)) -replace "`r`n", "`n"
  [System.IO.File]::WriteAllText($dst, $text, (New-Object System.Text.UTF8Encoding($false)))
}
New-Item -ItemType Directory -Force (Join-Path $Dest 'server/systemd') | Out-Null
Get-ChildItem deploy/server/systemd | ForEach-Object {
  $text = [System.IO.File]::ReadAllText($_.FullName) -replace "`r`n", "`n"
  [System.IO.File]::WriteAllText((Join-Path $Dest "server/systemd/$($_.Name)"), $text, (New-Object System.Text.UTF8Encoding($false)))
}
# Paquete .tar.gz (tar de Windows) para subirlo en una sola copia.
$tgz = 'deploy/out/bundle.tgz'
if (Test-Path $tgz) { Remove-Item $tgz -Force }
tar -czf $tgz -C $Dest .
if ($LASTEXITCODE -ne 0) { throw 'tar falló' }
Write-Host "paquete listo: $tgz"
