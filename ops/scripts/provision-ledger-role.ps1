# Crea (de forma idempotente) el rol de BD `vc_ledger_definer`: sin inicio de sesion, dueno de las funciones
# SECURITY DEFINER del ledger (unico con UPDATE sobre los saldos de `wallets`, y solo a traves de esas funciones).
# El migrador recibe permiso de SET ROLE (sin heredar privilegios) para poder crear/soltar esas funciones.
# Se ejecuta con el superusuario por el socket local del contenedor de PostgreSQL. No usa contrasenas.
# Debe ejecutarse ANTES de `alembic upgrade` (la migracion 0003 lo exige).
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/provision-ledger-role.ps1
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))

$sql = @'
SELECT 'CREATE ROLE vc_ledger_definer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vc_ledger_definer')\gexec
SELECT 'GRANT vc_ledger_definer TO vc_migrator WITH INHERIT FALSE, SET TRUE'
WHERE NOT EXISTS (SELECT 1 FROM pg_auth_members m
                  JOIN pg_roles r ON r.oid = m.roleid AND r.rolname = 'vc_ledger_definer'
                  JOIN pg_roles g ON g.oid = m.member AND g.rolname = 'vc_migrator')\gexec
'@

$sql | docker compose exec -T postgres psql -U postgres -d postgres -v ON_ERROR_STOP=1 -q
if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el rol vc_ledger_definer' }
Write-Host 'Rol vc_ledger_definer listo (NOLOGIN; privilegios minimos que concede la migracion 0003).'
