# Crea (de forma idempotente) el rol de BD `vc_maintenance`: privilegios mínimos para purgar sesiones y tokens de
# correo caducados. Se ejecuta con el superusuario por el socket local del contenedor de PostgreSQL.
# La contraseña viene de secrets/vc_maintenance_password.txt (montada en el contenedor); nunca se imprime.
# Debe ejecutarse ANTES de `alembic upgrade` (la migración 0002 concede los privilegios a este rol).
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-maintenance-role.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

$sql = @'
\set pw `cat /run/secrets/vc_maintenance_password`
SET log_statement = 'none';
SET password_encryption = 'scram-sha-256';
SELECT 'CREATE ROLE vc_maintenance LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 2'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vc_maintenance')\gexec
ALTER ROLE vc_maintenance PASSWORD :'pw';
ALTER ROLE vc_maintenance SET statement_timeout = '60s';
ALTER ROLE vc_maintenance SET lock_timeout = '5s';
GRANT CONNECT ON DATABASE vogel_casino TO vc_maintenance;
SELECT 'GRANT CONNECT ON DATABASE vogel_casino_test TO vc_maintenance'
WHERE EXISTS (SELECT 1 FROM pg_database WHERE datname = 'vogel_casino_test')\gexec
'@

$sql | docker compose exec -T postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q
if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el rol de mantenimiento' }
Write-Host 'Rol vc_maintenance listo (privilegios mínimos; los concede la migración 0002).'
