"""H8 (cierra H2-10): DOBLE APROBACIÓN de las operaciones administrativas que mueven créditos (`admin_adjust` y
`reversal`).

Revision ID: 0009_doble_aprobacion
Revises: 0008_poker

La regla no vive solo en Python: PostgreSQL RECHAZA al confirmar cualquier asiento `admin_adjust` o `reversal` que no
tenga una solicitud EJECUTADA que lo respalde, creada por un administrador y decidida por OTRO administrador, y cuyos
datos (destinatario, importe, transacción revertida) coincidan exactamente con el asiento. La solicitud no se puede
modificar (solo avanza de `pending` a un estado final, una vez) ni borrar.
"""

import re

from alembic import op

revision = "0009_doble_aprobacion"
down_revision = "0008_poker"
branch_labels = None
depends_on = None

SQL = """
INSERT INTO permissions (name, description) VALUES
    ('admin.adjustments.read', 'Consultar solicitudes de ajuste'),
    ('admin.adjustments.create', 'Crear solicitudes de ajuste'),
    ('admin.adjustments.approve', 'Aprobar o rechazar solicitudes de ajuste de otro administrador');
INSERT INTO role_permissions (role, permission) VALUES
    ('admin', 'admin.adjustments.read'), ('admin', 'admin.adjustments.create'), ('admin', 'admin.adjustments.approve');

CREATE TABLE admin_requests (
    id uuid NOT NULL,
    kind text NOT NULL,
    target_user uuid NOT NULL,
    amount bigint NOT NULL,
    target_tx uuid,
    reason text NOT NULL,
    requested_by uuid NOT NULL,
    request_key text NOT NULL,
    payload_hash bytea NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    status text NOT NULL DEFAULT 'pending',
    decided_by uuid,
    decided_at timestamptz,
    decision_note text,
    executed_tx_id uuid,
    failure_reason text,
    CONSTRAINT pk_admin_requests PRIMARY KEY (id),
    CONSTRAINT fk_admin_requests_target_user_users FOREIGN KEY (target_user) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT fk_admin_requests_requested_by_users FOREIGN KEY (requested_by) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT fk_admin_requests_decided_by_users FOREIGN KEY (decided_by) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT uq_admin_requests_clave UNIQUE (requested_by, request_key),
    CONSTRAINT uq_admin_requests_tx UNIQUE (executed_tx_id),
    CONSTRAINT ck_admin_requests_tipo CHECK (kind IN ('adjust','reversal')),
    CONSTRAINT ck_admin_requests_destino CHECK ((kind = 'reversal') = (target_tx IS NOT NULL) AND target_user <> requested_by),
    CONSTRAINT ck_admin_requests_importe CHECK (kind = 'reversal' OR (amount <> 0 AND abs(amount) <= 1000000)),
    CONSTRAINT ck_admin_requests_motivo CHECK (char_length(btrim(reason)) BETWEEN 10 AND 500),
    CONSTRAINT ck_admin_requests_huella CHECK (octet_length(payload_hash) = 32),
    CONSTRAINT ck_admin_requests_estado CHECK (status IN ('pending','executed','rejected','failed','cancelled')),
    CONSTRAINT ck_admin_requests_decision CHECK ((status = 'pending') = (decided_by IS NULL) AND (decided_by IS NULL) = (decided_at IS NULL)),
    CONSTRAINT ck_admin_requests_dos_personas CHECK (decided_by IS NULL OR (status = 'cancelled') = (decided_by = requested_by)),
    CONSTRAINT ck_admin_requests_ejecucion CHECK ((status = 'executed') = (executed_tx_id IS NOT NULL) AND (status = 'failed') = (failure_reason IS NOT NULL))
);
CREATE INDEX ix_admin_requests_estado_fecha ON admin_requests (status, created_at DESC);
CREATE UNIQUE INDEX uq_admin_requests_reversion_pendiente ON admin_requests (target_tx) WHERE status = 'pending' AND kind = 'reversal';

CREATE FUNCTION is_active_admin(who uuid) RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (SELECT 1 FROM user_roles r JOIN users u ON u.id = r.user_id
                   WHERE r.user_id = who AND r.role = 'admin' AND u.status = 'active' AND NOT u.is_bot)
$$;

CREATE FUNCTION admin_requests_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status <> 'pending' OR NEW.decided_by IS NOT NULL OR NEW.executed_tx_id IS NOT NULL THEN
            RAISE EXCEPTION 'admin: una solicitud nace pendiente y sin decision' USING ERRCODE = '23514';
        END IF;
        IF NOT is_active_admin(NEW.requested_by) THEN
            RAISE EXCEPTION 'admin: solo un administrador activo puede solicitar' USING ERRCODE = '42501';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status <> 'pending' THEN
        RAISE EXCEPTION 'admin: la solicitud ya esta cerrada y no se puede reutilizar' USING ERRCODE = '23514';
    END IF;
    IF ROW(NEW.id, NEW.kind, NEW.target_user, NEW.amount, NEW.target_tx, NEW.reason, NEW.requested_by, NEW.request_key,
           NEW.payload_hash, NEW.created_at)
       IS DISTINCT FROM
       ROW(OLD.id, OLD.kind, OLD.target_user, OLD.amount, OLD.target_tx, OLD.reason, OLD.requested_by, OLD.request_key,
           OLD.payload_hash, OLD.created_at) THEN
        RAISE EXCEPTION 'admin: los datos revisados de la solicitud son inmutables' USING ERRCODE = '23514';
    END IF;
    IF NEW.status IN ('executed','rejected','failed') THEN
        IF NEW.decided_by = OLD.requested_by THEN
            RAISE EXCEPTION 'admin: quien crea una solicitud no puede decidirla' USING ERRCODE = '42501';
        END IF;
        IF NOT is_active_admin(NEW.decided_by) THEN
            RAISE EXCEPTION 'admin: solo otro administrador activo puede decidir' USING ERRCODE = '42501';
        END IF;
    END IF;
    IF NEW.status = 'executed' AND NOT is_active_admin(OLD.requested_by) THEN
        RAISE EXCEPTION 'admin: quien solicito ya no es administrador' USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION ledger_admin_requires_approval() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE q admin_requests%ROWTYPE; moved bigint;
BEGIN
    IF NEW.type NOT IN ('admin_adjust','reversal') THEN
        RETURN NULL;
    END IF;
    SELECT * INTO q FROM admin_requests WHERE executed_tx_id = NEW.id;
    IF NOT FOUND OR q.status <> 'executed' OR q.decided_by IS NULL OR q.decided_by = q.requested_by THEN
        RAISE EXCEPTION 'admin: % exige una solicitud aprobada por un segundo administrador', NEW.type USING ERRCODE = '42501';
    END IF;
    IF q.target_user <> NEW.stream_id THEN
        RAISE EXCEPTION 'admin: el destinatario no es el aprobado' USING ERRCODE = '23514';
    END IF;
    IF NEW.type = 'admin_adjust' THEN
        SELECT COALESCE(sum(e.amount), 0) INTO moved FROM ledger_entries e JOIN ledger_accounts a ON a.id = e.account_id
            WHERE e.tx_id = NEW.id AND a.kind = 'player_available';
        IF q.kind <> 'adjust' OR moved <> q.amount THEN
            RAISE EXCEPTION 'admin: el asiento no coincide con el importe aprobado' USING ERRCODE = '23514';
        END IF;
    ELSIF q.kind <> 'reversal' OR q.target_tx IS DISTINCT FROM NEW.reverses_tx_id THEN
        RAISE EXCEPTION 'admin: la reversion no es la aprobada' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END $$;

CREATE TRIGGER admin_requests_guard BEFORE INSERT OR UPDATE ON admin_requests FOR EACH ROW EXECUTE FUNCTION admin_requests_guard();
CREATE TRIGGER admin_requests_inmutable BEFORE DELETE ON admin_requests FOR EACH ROW EXECUTE FUNCTION ledger_inmutable();
CREATE CONSTRAINT TRIGGER zz_ledger_admin_requires_approval AFTER INSERT ON ledger_transactions
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger_admin_requires_approval();

REVOKE ALL ON admin_requests FROM PUBLIC;
GRANT SELECT, INSERT ON admin_requests TO vc_app;
GRANT UPDATE (status, decided_by, decided_at, decision_note, executed_tx_id, failure_reason) ON admin_requests TO vc_app;
GRANT SELECT ON admin_requests TO vc_readonly
"""


def _statements(script: str) -> list[str]:
    parts: list[str] = []
    buffer: list[str] = []
    in_dollar = False
    for line in script.splitlines():
        buffer.append(line)
        if len(re.findall(r"\$\$", line)) % 2:
            in_dollar = not in_dollar
        if not in_dollar and line.rstrip().endswith(";"):
            parts.append("\n".join(buffer).strip().rstrip(";"))
            buffer = []
    tail = "\n".join(buffer).strip()
    if tail:
        parts.append(tail.rstrip(";"))
    return [p for p in parts if p]


def upgrade() -> None:
    for statement in _statements(SQL):
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS zz_ledger_admin_requires_approval ON ledger_transactions")
    op.execute("DROP FUNCTION IF EXISTS ledger_admin_requires_approval() CASCADE")
    op.execute("DROP TABLE IF EXISTS admin_requests CASCADE")
    op.execute("DROP FUNCTION IF EXISTS admin_requests_guard() CASCADE")
    op.execute("DROP FUNCTION IF EXISTS is_active_admin(uuid) CASCADE")
    op.execute("DELETE FROM role_permissions WHERE permission LIKE 'admin.adjustments.%'")
    op.execute("DELETE FROM permissions WHERE name LIKE 'admin.adjustments.%'")
