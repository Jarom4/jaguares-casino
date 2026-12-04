# Prepara (de forma idempotente) la base de datos de PRUEBAS `vogel_casino_test`, aislada de la de desarrollo.
# Se crea con el superusuario por el socket local del contenedor; los privilegios replican a vogel_casino.
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/prepare-test-db.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

$sql = @'
SELECT 'CREATE DATABASE vogel_casino_test OWNER vc_migrator ENCODING ''UTF8'' TEMPLATE template0'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'vogel_casino_test')\gexec
REVOKE ALL ON DATABASE vogel_casino_test FROM PUBLIC;
GRANT CONNECT ON DATABASE vogel_casino_test TO vc_app, vc_readonly;
SELECT 'GRANT CONNECT ON DATABASE vogel_casino_test TO vc_maintenance'
WHERE EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vc_maintenance')\gexec
\connect vogel_casino_test
REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO vc_migrator;
GRANT USAGE ON SCHEMA public TO vc_app, vc_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE vc_migrator IN SCHEMA public GRANT SELECT, INSERT ON TABLES TO vc_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vc_migrator IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO vc_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vc_migrator IN SCHEMA public GRANT SELECT ON TABLES TO vc_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE vc_migrator IN SCHEMA public GRANT SELECT ON SEQUENCES TO vc_readonly;
'@

$sql | docker compose exec -T postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q
if ($LASTEXITCODE -ne 0) { throw 'No se pudo preparar la base de pruebas' }
Write-Host 'Base de pruebas vogel_casino_test lista.'
