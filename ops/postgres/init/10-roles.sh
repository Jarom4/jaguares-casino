#!/bin/sh
# Se ejecuta UNA sola vez, al inicializar el volumen de datos (como superusuario, por socket local).
# Crea la base `vogel_casino` y tres roles de mínimo privilegio. Las contraseñas vienen de
# /run/secrets (nunca de variables de entorno ni del repositorio).
set -eu

pw() { cat "/run/secrets/$1"; }

# (El rol vc_maintenance se crea con ops/scripts/provision-maintenance-role.ps1, también en volúmenes nuevos.)
MIG_PW="$(pw vc_migrator_password)"
APP_PW="$(pw vc_app_password)"
RO_PW="$(pw vc_readonly_password)"

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname postgres \
  -v mig_pw="$MIG_PW" -v app_pw="$APP_PW" -v ro_pw="$RO_PW" <<'EOSQL'
-- Que las contraseñas en texto claro de estas sentencias no queden en los registros.
SET log_statement = 'none';
SET log_min_duration_statement = -1;
SET password_encryption = 'scram-sha-256';

-- Roles (ninguno es superusuario ni puede crear roles o bases de datos).
CREATE ROLE vc_migrator LOGIN PASSWORD :'mig_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE vc_app      LOGIN PASSWORD :'app_pw' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
CREATE ROLE vc_readonly LOGIN PASSWORD :'ro_pw'  NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;

CREATE DATABASE vogel_casino OWNER vc_migrator ENCODING 'UTF8' TEMPLATE template0;
REVOKE ALL ON DATABASE vogel_casino FROM PUBLIC;
GRANT CONNECT ON DATABASE vogel_casino TO vc_app, vc_readonly;

-- Limites defensivos para la aplicación (K-14: esperas largas por bloqueos).
ALTER ROLE vc_app SET lock_timeout = '5s';
ALTER ROLE vc_app SET idle_in_transaction_session_timeout = '30s';
ALTER ROLE vc_app SET statement_timeout = '15s';
ALTER ROLE vc_readonly SET statement_timeout = '30s';
ALTER ROLE vc_readonly SET default_transaction_read_only = on;

\connect vogel_casino

-- El esquema public deja de ser de todos: solo el dueño crea objetos.
REVOKE ALL ON SCHEMA public FROM PUBLIC;
ALTER SCHEMA public OWNER TO vc_migrator;
GRANT USAGE ON SCHEMA public TO vc_app, vc_readonly;

-- Privilegios por defecto sobre lo que cree el migrador. A propósito la aplicación solo recibe
-- SELECT e INSERT: UPDATE/DELETE se conceden tabla por tabla en cada migración (y NUNCA sobre ledger_*).
ALTER DEFAULT PRIVILEGES FOR ROLE vc_migrator IN SCHEMA public GRANT SELECT, INSERT ON TABLES TO vc_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vc_migrator IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO vc_app;
ALTER DEFAULT PRIVILEGES FOR ROLE vc_migrator IN SCHEMA public GRANT SELECT ON TABLES TO vc_readonly;
ALTER DEFAULT PRIVILEGES FOR ROLE vc_migrator IN SCHEMA public GRANT SELECT ON SEQUENCES TO vc_readonly;
EOSQL

echo "Roles y base de datos vogel_casino creados."
