# Fase 2: crea (de forma idempotente) el rol de BD `vc_sports`, el UNICO que escribe partidos, cuotas y resultados
# deportivos. El backend web NO recibe su contrasena (solo el servicio `sports-sync`).
# Se ejecuta con el superusuario por el socket local del contenedor; la contrasena viene de
# secrets/vc_sports_password.txt (montada en el contenedor) y nunca se imprime. Debe ejecutarse ANTES de la
# migracion 0014. No cambia ningun dato.
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-sports-role.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

$sql = @'
\set pw `cat /run/secrets/vc_sports_password`
SET log_statement = 'none';
SET password_encryption = 'scram-sha-256';
SELECT 'CREATE ROLE vc_sports LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 5'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vc_sports')\gexec
ALTER ROLE vc_sports CONNECTION LIMIT 5 PASSWORD :'pw';
ALTER ROLE vc_sports SET statement_timeout = '30s';
ALTER ROLE vc_sports SET lock_timeout = '10s';
ALTER ROLE vc_sports SET idle_in_transaction_session_timeout = '60s';
GRANT CONNECT ON DATABASE vogel_casino TO vc_sports;
SELECT 'GRANT CONNECT ON DATABASE vogel_casino_test TO vc_sports'
WHERE EXISTS (SELECT 1 FROM pg_database WHERE datname = 'vogel_casino_test')\gexec
'@

$sql | docker compose exec -T postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q
if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el rol vc_sports' }
Write-Host 'Rol vc_sports listo (privilegios minimos; los concede la migracion 0014).'
