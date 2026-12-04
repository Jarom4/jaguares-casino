-- VOGEL CASINO · Fase 3 · roles de privilegio mínimo que la instalación base (10-roles.sh) no crea.
-- Copia literal del SQL de ops/scripts/provision-*-role.ps1 (idempotente). Se ejecuta como superusuario por el
-- socket local del contenedor de PostgreSQL ANTES de las migraciones. Las contraseñas se leen de /run/secrets.
\set ON_ERROR_STOP on

-- ===== provision-maintenance-role =====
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

-- ===== provision-ledger-role =====
SELECT 'CREATE ROLE vc_ledger_definer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vc_ledger_definer')\gexec
SELECT 'GRANT vc_ledger_definer TO vc_migrator WITH INHERIT FALSE, SET TRUE'
WHERE NOT EXISTS (SELECT 1 FROM pg_auth_members m
                  JOIN pg_roles r ON r.oid = m.roleid AND r.rolname = 'vc_ledger_definer'
                  JOIN pg_roles g ON g.oid = m.member AND g.rolname = 'vc_migrator')\gexec

-- ===== provision-treasurer-role =====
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

-- ===== provision-sports-role =====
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
