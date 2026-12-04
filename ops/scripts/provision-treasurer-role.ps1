# R1: crea (de forma idempotente) el rol de BD `vc_treasurer`, el UNICO que puede asentar ajustes y reversiones, y solo con
# dos firmas. El backend web NO recibe su contrasena (solo el servicio `treasury`).
# Se ejecuta con el superusuario por el socket local del contenedor; la contrasena viene de
# secrets/vc_treasurer_password.txt (montada en el contenedor) y nunca se imprime. Debe ejecutarse ANTES de la
# migracion 0012. No cambia ningun dato.
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-treasurer-role.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

$sql = @'
\set pw `cat /run/secrets/vc_treasurer_password`
SET log_statement = 'none';
SET password_encryption = 'scram-sha-256';
SELECT 'CREATE ROLE vc_treasurer LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 10'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vc_treasurer')\gexec
ALTER ROLE vc_treasurer CONNECTION LIMIT 10 PASSWORD :'pw';
ALTER ROLE vc_treasurer SET statement_timeout = '60s';
ALTER ROLE vc_treasurer SET lock_timeout = '10s';
ALTER ROLE vc_treasurer SET idle_in_transaction_session_timeout = '60s';
GRANT CONNECT ON DATABASE vogel_casino TO vc_treasurer;
SELECT 'GRANT CONNECT ON DATABASE vogel_casino_test TO vc_treasurer'
WHERE EXISTS (SELECT 1 FROM pg_database WHERE datname = 'vogel_casino_test')\gexec
'@

$sql | docker compose exec -T postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q
if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el rol vc_treasurer' }
Write-Host 'Rol vc_treasurer listo (privilegios minimos; los concede la migracion 0012).'
