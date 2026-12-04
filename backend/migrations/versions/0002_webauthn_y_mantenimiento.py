"""WebAuthn (credenciales de llaves de seguridad / passkeys) y privilegios mínimos del rol de mantenimiento.

Revision ID: 0002_webauthn_mant
Revises: 0001_identidad
"""

from alembic import op

revision = "0002_webauthn_mant"
down_revision = "0001_identidad"
branch_labels = None
depends_on = None

SCHEMA = """
CREATE TABLE webauthn_credentials (
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    user_id uuid NOT NULL,
    credential_id bytea NOT NULL,
    public_key bytea NOT NULL,
    sign_count bigint NOT NULL DEFAULT 0,
    transports jsonb NOT NULL DEFAULT '[]',
    name text NOT NULL,
    aaguid text,
    user_verified boolean NOT NULL DEFAULT false,
    device_type text,
    backed_up boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT now(),
    last_used_at timestamptz,
    revoked_at timestamptz,
    CONSTRAINT pk_webauthn_credentials PRIMARY KEY (id),
    CONSTRAINT uq_webauthn_credentials_credential_id UNIQUE (credential_id),
    CONSTRAINT fk_webauthn_credentials_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    CONSTRAINT ck_webauthn_credentials_nombre_longitud CHECK (char_length(name) BETWEEN 1 AND 40),
    CONSTRAINT ck_webauthn_credentials_contador_no_negativo CHECK (sign_count >= 0)
);
CREATE INDEX ix_webauthn_credentials_user_id ON webauthn_credentials (user_id);

-- La aplicación inserta, lee y actualiza (contador, último uso, revocación); nunca borra.
GRANT UPDATE ON webauthn_credentials TO vc_app;
-- El rol de solo lectura no ve claves públicas ni identificadores de credenciales.
REVOKE ALL ON webauthn_credentials FROM vc_readonly;

-- El rol de mantenimiento (creado por ops/scripts/provision-maintenance-role.ps1) solo puede purgar sesiones y
-- tokens de correo caducados y anotar su ejecución en la auditoría. NO puede borrar ni modificar nada más.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vc_maintenance') THEN
        RAISE EXCEPTION 'Falta el rol vc_maintenance: ejecuta ops/scripts/provision-maintenance-role.ps1 antes de migrar';
    END IF;
END
$$;
GRANT USAGE ON SCHEMA public TO vc_maintenance;
GRANT SELECT, DELETE ON sessions, email_tokens TO vc_maintenance;
GRANT SELECT, INSERT ON audit_log TO vc_maintenance;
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
    op.execute("REVOKE ALL ON sessions, email_tokens, audit_log FROM vc_maintenance")
    op.execute("REVOKE USAGE ON SCHEMA public FROM vc_maintenance")
    op.execute("DROP TABLE IF EXISTS webauthn_credentials CASCADE")
