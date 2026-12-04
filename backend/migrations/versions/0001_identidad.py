"""H1: identidad (usuarios, perfiles, RBAC, sesiones, tokens de correo, MFA) y auditoría encadenada.

Revision ID: 0001_identidad
Revises:
"""

from alembic import op

revision = "0001_identidad"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = """
CREATE EXTENSION IF NOT EXISTS citext;

CREATE TABLE users (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    email citext NOT NULL,
    password_hash text NOT NULL,
    status text NOT NULL DEFAULT 'pending',
    email_verified_at timestamptz,
    age_confirmed_at timestamptz NOT NULL,
    failed_login_count integer NOT NULL DEFAULT 0,
    locked_until timestamptz,
    password_changed_at timestamptz NOT NULL DEFAULT now(),
    last_login_at timestamptz,
    is_bot boolean NOT NULL DEFAULT false,
    bot_kind text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_users PRIMARY KEY (id),
    CONSTRAINT uq_users_email UNIQUE (email),
    CONSTRAINT ck_users_status_valido CHECK (status IN ('pending','active','locked','suspended','closed')),
    CONSTRAINT ck_users_intentos_no_negativos CHECK (failed_login_count >= 0)
);

CREATE TABLE profiles (
    user_id uuid NOT NULL,
    alias citext NOT NULL,
    avatar_key text NOT NULL DEFAULT 'grafito',
    stats_visibility text NOT NULL DEFAULT 'public',
    created_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_profiles PRIMARY KEY (user_id),
    CONSTRAINT uq_profiles_alias UNIQUE (alias),
    CONSTRAINT fk_profiles_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT ck_profiles_alias_longitud CHECK (char_length(alias) BETWEEN 3 AND 24),
    CONSTRAINT ck_profiles_visibilidad_valida CHECK (stats_visibility IN ('public','private'))
);

CREATE TABLE roles (
    name text NOT NULL,
    description text NOT NULL DEFAULT '',
    CONSTRAINT pk_roles PRIMARY KEY (name)
);
CREATE TABLE permissions (
    name text NOT NULL,
    description text NOT NULL DEFAULT '',
    CONSTRAINT pk_permissions PRIMARY KEY (name)
);
CREATE TABLE role_permissions (
    role text NOT NULL,
    permission text NOT NULL,
    CONSTRAINT pk_role_permissions PRIMARY KEY (role, permission),
    CONSTRAINT fk_role_permissions_role_roles FOREIGN KEY (role) REFERENCES roles (name) ON DELETE CASCADE,
    CONSTRAINT fk_role_permissions_permission_permissions FOREIGN KEY (permission) REFERENCES permissions (name) ON DELETE CASCADE
);
CREATE TABLE user_roles (
    user_id uuid NOT NULL,
    role text NOT NULL,
    granted_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_user_roles PRIMARY KEY (user_id, role),
    CONSTRAINT fk_user_roles_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT fk_user_roles_role_roles FOREIGN KEY (role) REFERENCES roles (name)
);

CREATE TABLE sessions (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL,
    token_hash bytea NOT NULL,
    auth_level text NOT NULL,
    mfa_verified_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    idle_expires_at timestamptz NOT NULL,
    expires_at timestamptz NOT NULL,
    ip text,
    user_agent text,
    revoked_at timestamptz,
    revoke_reason text,
    CONSTRAINT pk_sessions PRIMARY KEY (id),
    CONSTRAINT uq_sessions_token_hash UNIQUE (token_hash),
    CONSTRAINT fk_sessions_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT ck_sessions_nivel_valido CHECK (auth_level IN ('full','mfa_pending','mfa_enroll_required'))
);
CREATE INDEX ix_sessions_user_id ON sessions (user_id);

CREATE TABLE email_tokens (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL,
    purpose text NOT NULL,
    token_hash bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL,
    used_at timestamptz,
    CONSTRAINT pk_email_tokens PRIMARY KEY (id),
    CONSTRAINT uq_email_tokens_token_hash UNIQUE (token_hash),
    CONSTRAINT fk_email_tokens_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT ck_email_tokens_proposito_valido CHECK (purpose IN ('verify_email','reset_password'))
);
CREATE INDEX ix_email_tokens_user_id ON email_tokens (user_id);

CREATE TABLE mfa_credentials (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL,
    type text NOT NULL,
    secret_enc bytea NOT NULL,
    last_counter bigint,
    confirmed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz,
    CONSTRAINT pk_mfa_credentials PRIMARY KEY (id),
    CONSTRAINT uq_mfa_credentials_user_id UNIQUE (user_id, type),
    CONSTRAINT fk_mfa_credentials_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT ck_mfa_credentials_tipo_valido CHECK (type IN ('totp'))
);

CREATE TABLE recovery_codes (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL,
    code_hash bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    used_at timestamptz,
    CONSTRAINT pk_recovery_codes PRIMARY KEY (id),
    CONSTRAINT uq_recovery_codes_code_hash UNIQUE (code_hash),
    CONSTRAINT fk_recovery_codes_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);
CREATE INDEX ix_recovery_codes_user_id ON recovery_codes (user_id);

CREATE TABLE audit_log (
    id bigint GENERATED ALWAYS AS IDENTITY,
    ts timestamptz NOT NULL DEFAULT now(),
    stream_id text NOT NULL,
    stream_seq bigint NOT NULL,
    actor_type text NOT NULL,
    actor_id text,
    action text NOT NULL,
    entity_type text,
    entity_id text,
    ip text,
    request_id text,
    data jsonb NOT NULL DEFAULT '{}',
    prev_hash bytea NOT NULL,
    hash bytea NOT NULL,
    CONSTRAINT pk_audit_log PRIMARY KEY (id),
    CONSTRAINT uq_audit_log_stream_id UNIQUE (stream_id, stream_seq)
);

CREATE TABLE audit_checkpoints (
    id bigint GENERATED ALWAYS AS IDENTITY,
    ts timestamptz NOT NULL DEFAULT now(),
    heads jsonb NOT NULL,
    prev_hash bytea NOT NULL,
    hash bytea NOT NULL,
    CONSTRAINT pk_audit_checkpoints PRIMARY KEY (id)
);

-- La auditoría es inmutable: ni UPDATE, ni DELETE, ni TRUNCATE (ni siquiera para el dueño).
CREATE FUNCTION audit_inmutable() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'La tabla % es de solo anexado (append-only)', TG_TABLE_NAME USING ERRCODE = 'insufficient_privilege';
END;
$$;
CREATE TRIGGER audit_log_inmutable BEFORE UPDATE OR DELETE ON audit_log
    FOR EACH ROW EXECUTE FUNCTION audit_inmutable();
CREATE TRIGGER audit_log_sin_truncate BEFORE TRUNCATE ON audit_log
    FOR EACH STATEMENT EXECUTE FUNCTION audit_inmutable();
CREATE TRIGGER audit_checkpoints_inmutable BEFORE UPDATE OR DELETE ON audit_checkpoints
    FOR EACH ROW EXECUTE FUNCTION audit_inmutable();
CREATE TRIGGER audit_checkpoints_sin_truncate BEFORE TRUNCATE ON audit_checkpoints
    FOR EACH STATEMENT EXECUTE FUNCTION audit_inmutable();

-- Roles y permisos iniciales (deny-by-default: lo que no está aquí no se permite).
INSERT INTO roles (name, description) VALUES
    ('player', 'Jugador'),
    ('admin', 'Administrador (MFA obligatorio)');
INSERT INTO permissions (name, description) VALUES
    ('self.profile', 'Gestionar su propio perfil'),
    ('self.sessions', 'Ver y cerrar sus propias sesiones'),
    ('self.mfa', 'Gestionar su propio segundo factor'),
    ('admin.users.read', 'Listar usuarios'),
    ('admin.sessions.revoke', 'Revocar las sesiones de un usuario'),
    ('admin.audit.read', 'Consultar y verificar la auditoría');
INSERT INTO role_permissions (role, permission) VALUES
    ('player', 'self.profile'), ('player', 'self.sessions'), ('player', 'self.mfa'),
    ('admin', 'self.profile'), ('admin', 'self.sessions'), ('admin', 'self.mfa'),
    ('admin', 'admin.users.read'), ('admin', 'admin.sessions.revoke'), ('admin', 'admin.audit.read');

-- Mínimo privilegio. Por defecto vc_app solo recibe SELECT/INSERT (ver ops/postgres/init/10-roles.sh);
-- aquí se concede UPDATE solo donde el caso de uso lo exige. NUNCA DELETE ni UPDATE sobre auditoría.
GRANT UPDATE ON users, profiles, sessions, email_tokens, mfa_credentials, recovery_codes TO vc_app;
-- El rol de solo lectura no debe ver secretos: se le quitan las tablas sensibles y la columna password_hash.
REVOKE ALL ON sessions, email_tokens, mfa_credentials, recovery_codes FROM vc_readonly;
REVOKE ALL ON users FROM vc_readonly;
GRANT SELECT (id, email, status, email_verified_at, age_confirmed_at, failed_login_count, locked_until,
              password_changed_at, last_login_at, is_bot, bot_kind, created_at, updated_at) ON users TO vc_readonly;
"""


def _statements(sql: str) -> list[str]:
    """Divide el script en sentencias (asyncpg no admite varias por llamada). Respeta los bloques $$ ... $$."""
    out: list[str] = []
    buf: list[str] = []
    in_dollar = False
    for line in sql.splitlines():
        stripped = line.strip()
        if not in_dollar and stripped.startswith("--"):
            continue
        buf.append(line)
        if line.count("$$") % 2 == 1:
            in_dollar = not in_dollar
        if not in_dollar and stripped.endswith(";"):
            out.append("\n".join(buf))
            buf = []
    return [s for s in out if s.strip()]


def upgrade() -> None:
    for statement in _statements(SCHEMA):
        op.execute(statement)


def downgrade() -> None:
    # Solo para entornos de desarrollo: elimina todo el esquema de identidad.
    op.execute(
        "DROP TABLE IF EXISTS audit_checkpoints, audit_log, recovery_codes, mfa_credentials, email_tokens, "
        "sessions, user_roles, role_permissions, permissions, roles, profiles, users CASCADE"
    )
    op.execute("DROP FUNCTION IF EXISTS audit_inmutable()")
