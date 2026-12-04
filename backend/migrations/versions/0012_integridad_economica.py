"""R1: integridad económica. Lo que el rol de la APLICACIÓN (`vc_app`) ya no puede hacer, aunque el backend se vea
comprometido.

Revision ID: 0012_integridad
Revises: 0011_multijugador

1. Un premio (`bet_settle`) exige una partida: la reserva debe ser de una ronda de juego o de una apuesta adicional suya.
2. Cada juego tiene un tope de apuesta y de pago (derivado de sus propias tablas; NO cambia ningún pago). En el póker
   contra bots, además, cada mano conserva las fichas, las pilas encadenan y se cobra la pila de la última mano.
3. `vc_app` no puede crear administradores ni ampliar roles o permisos.
4. Un ajuste o una reversión solo los ejecuta el rol `vc_treasurer`, y exige DOS firmas Ed25519 (solicitante y
   aprobador) hechas con claves privadas que la aplicación no tiene. Las claves públicas las registra el migrador.

No modifica ninguna fila existente. Los ajustes y reversiones ANTERIORES se anotan en `integrity_legacy_tx` (lista
cerrada que escribe solo esta migración) para que el verificador no los confunda con asientos nuevos sin firma.
"""

import re

from alembic import op
from sqlalchemy import text

revision = "0012_integridad"
down_revision = "0011_multijugador"
branch_labels = None
depends_on = None

PRECHECK = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vc_treasurer') THEN
        RAISE EXCEPTION 'Falta el rol vc_treasurer: ejecuta ops/scripts/provision-treasurer-role.ps1 antes de migrar';
    END IF;
END $$;
"""

SQL = r"""
-- ------------------------------------------------------------------------------------------ topes por juego
CREATE TABLE game_payout_limits (
    game_id text NOT NULL,
    max_bet bigint NOT NULL,
    max_wagered_factor smallint NOT NULL,
    max_return_x100 bigint,  -- NULL: lo limita la conservación de fichas (póker)
    CONSTRAINT pk_game_payout_limits PRIMARY KEY (game_id),
    CONSTRAINT ck_game_payout_limits_valores CHECK (max_bet > 0 AND max_wagered_factor >= 1
        AND (max_return_x100 IS NULL OR max_return_x100 > 0))
);
INSERT INTO game_payout_limits (game_id, max_bet, max_wagered_factor, max_return_x100) VALUES
    ('dados', 5000, 1, 3492),
    ('ruleta', 1000000, 1, 3600),
    ('baccarat', 15000, 1, 900),
    ('blackjack', 5000, 8, 250),
    ('poker', 5000, 1, NULL),
    ('poker_mesas', 5000, 1, NULL),
    ('crash', 5000, 1, 100000),
    ('mines', 5000, 1, 1252350),
    ('plinko', 5000, 1, 89490),
    ('slots', 5000, 1, 3880000);

CREATE FUNCTION game_round_limits() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    rid uuid;
    r game_rounds%ROWTYPE;
    lim game_payout_limits%ROWTYPE;
    wagered numeric;
    last record;
    expected bigint;
BEGIN
    IF TG_TABLE_NAME = 'game_round_wagers' THEN
        rid := NEW.round_id;
    ELSE
        rid := NEW.id;
    END IF;
    SELECT * INTO r FROM game_rounds WHERE id = rid;
    IF r.state IN ('CREATED','VALIDATED','FAILED','REFUNDED') THEN
        RETURN NULL;  -- sin premio posible
    END IF;
    SELECT * INTO lim FROM game_payout_limits WHERE game_id = r.game_id;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'integridad: el juego % no tiene topes registrados', r.game_id USING ERRCODE = '23514';
    END IF;
    IF r.bet > lim.max_bet THEN
        RAISE EXCEPTION 'integridad: la apuesta % supera el tope del juego %', r.bet, r.game_id USING ERRCODE = '23514';
    END IF;
    SELECT r.bet + COALESCE(sum(amount), 0) INTO wagered FROM game_round_wagers WHERE round_id = r.id;
    IF wagered > r.bet::numeric * lim.max_wagered_factor THEN
        RAISE EXCEPTION 'integridad: lo apostado en la ronda supera lo que permite el juego %', r.game_id USING ERRCODE = '23514';
    END IF;
    IF r.payout IS NOT NULL AND lim.max_return_x100 IS NOT NULL
       AND r.payout > floor(wagered * lim.max_return_x100 / 100) THEN
        RAISE EXCEPTION 'integridad: el pago % supera el tope del juego % para lo apostado', r.payout, r.game_id
            USING ERRCODE = '23514';
    END IF;
    IF r.game_id = 'poker' AND r.payout IS NOT NULL THEN
        SELECT result, completed_at INTO last FROM poker_hands WHERE round_id = r.id ORDER BY hand_no DESC LIMIT 1;
        IF FOUND AND last.completed_at IS NULL THEN
            RAISE EXCEPTION 'integridad: no se cobra una mesa con una mano sin terminar' USING ERRCODE = '23514';
        END IF;
        expected := COALESCE((last.result -> 'final_stacks' ->> 0)::bigint, r.bet);
        IF r.payout <> expected THEN
            RAISE EXCEPTION 'integridad: el cobro de la mesa (%) no es tu pila de la ultima mano (%)', r.payout, expected
                USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER game_rounds_limits AFTER INSERT OR UPDATE ON game_rounds
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION game_round_limits();
CREATE CONSTRAINT TRIGGER game_round_wagers_limits AFTER INSERT ON game_round_wagers
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION game_round_limits();

CREATE FUNCTION poker_hand_chips() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    h poker_hands%ROWTYPE;
    prev record;
    buy_in bigint;
    n integer;
    i integer;
    starts bigint;
    finals bigint;
    s bigint;
BEGIN
    SELECT * INTO h FROM poker_hands WHERE round_id = NEW.round_id AND hand_no = NEW.hand_no;
    SELECT bet INTO buy_in FROM game_rounds WHERE id = h.round_id;
    n := jsonb_array_length(h.start_stacks);
    IF n < 2 OR n > 6 THEN
        RAISE EXCEPTION 'integridad: una mesa tiene de 2 a 6 asientos' USING ERRCODE = '23514';
    END IF;
    SELECT result INTO prev FROM poker_hands WHERE round_id = h.round_id AND hand_no = h.hand_no - 1;
    IF h.hand_no > 1 AND (NOT FOUND OR prev.result IS NULL) THEN
        RAISE EXCEPTION 'integridad: la mano anterior no esta terminada' USING ERRCODE = '23514';
    END IF;
    FOR i IN 0 .. n - 1 LOOP
        s := (h.start_stacks ->> i)::bigint;
        IF h.hand_no = 1 THEN
            IF s <> buy_in THEN
                RAISE EXCEPTION 'integridad: la primera mano empieza con la compra en cada asiento' USING ERRCODE = '23514';
            END IF;
        ELSIF s <> (prev.result -> 'final_stacks' ->> i)::bigint AND (i = 0 OR s <> buy_in) THEN
            RAISE EXCEPTION 'integridad: las pilas no encadenan con la mano anterior (asiento %)', i USING ERRCODE = '23514';
        END IF;
    END LOOP;
    IF h.result IS NOT NULL THEN
        IF jsonb_array_length(h.result -> 'final_stacks') IS DISTINCT FROM n THEN
            RAISE EXCEPTION 'integridad: faltan pilas finales' USING ERRCODE = '23514';
        END IF;
        SELECT sum(v::bigint) INTO starts FROM jsonb_array_elements_text(h.start_stacks) v;
        SELECT sum(v::bigint) INTO finals FROM jsonb_array_elements_text(h.result -> 'final_stacks') v;
        IF starts <> finals OR EXISTS (SELECT 1 FROM jsonb_array_elements_text(h.result -> 'final_stacks') v WHERE v::bigint < 0) THEN
            RAISE EXCEPTION 'integridad: la mano no conserva las fichas (% -> %)', starts, finals USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER poker_hands_chips AFTER INSERT OR UPDATE OF start_stacks, result ON poker_hands
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION poker_hand_chips();

-- ------------------------------------------------------------------------------------------ premio = partida
CREATE FUNCTION ledger_settlement_requires_game() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.type <> 'bet_settle' THEN
        RETURN NULL;
    END IF;
    IF EXISTS (SELECT 1 FROM game_rounds r WHERE r.id = NEW.reservation_id AND r.user_id = NEW.stream_id) THEN
        RETURN NULL;
    END IF;
    IF EXISTS (SELECT 1 FROM game_round_wagers w JOIN game_rounds r ON r.id = w.round_id
               WHERE w.reservation_id = NEW.reservation_id AND r.user_id = NEW.stream_id) THEN
        RETURN NULL;
    END IF;
    RAISE EXCEPTION 'integridad: un premio exige una partida (la reserva no pertenece a ninguna ronda)' USING ERRCODE = '23514';
END $$;
CREATE CONSTRAINT TRIGGER ledger_settlement_requires_game AFTER INSERT ON ledger_transactions
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger_settlement_requires_game();

-- ------------------------------------------------------------------------------------------ administradores
CREATE FUNCTION user_roles_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.role <> 'player' AND NOT pg_has_role(current_user, 'vc_migrator', 'USAGE') THEN
        RAISE EXCEPTION 'integridad: el rol de administrador solo se asigna fuera de la aplicacion' USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER user_roles_guard BEFORE INSERT OR UPDATE ON user_roles FOR EACH ROW EXECUTE FUNCTION user_roles_guard();
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON roles, permissions, role_permissions FROM vc_app;

-- ------------------------------------------------------------------------------------------ firmas
CREATE TABLE admin_signing_keys (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    public_key bytea NOT NULL,
    label text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    revoked_at timestamptz,
    CONSTRAINT pk_admin_signing_keys PRIMARY KEY (id),
    CONSTRAINT fk_admin_signing_keys_user FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT uq_admin_signing_keys_clave UNIQUE (public_key),
    CONSTRAINT ck_admin_signing_keys_longitud CHECK (octet_length(public_key) = 32)
);
CREATE FUNCTION admin_signing_keys_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NOT is_active_admin(NEW.user_id) OR NEW.revoked_at IS NOT NULL THEN
            RAISE EXCEPTION 'integridad: una clave de firma es de un administrador activo' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.revoked_at IS NOT NULL OR NEW.revoked_at IS NULL
       OR ROW(NEW.id, NEW.user_id, NEW.public_key, NEW.label, NEW.created_at)
          IS DISTINCT FROM ROW(OLD.id, OLD.user_id, OLD.public_key, OLD.label, OLD.created_at) THEN
        RAISE EXCEPTION 'integridad: una clave solo se puede revocar una vez' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER admin_signing_keys_guard BEFORE INSERT OR UPDATE ON admin_signing_keys
    FOR EACH ROW EXECUTE FUNCTION admin_signing_keys_guard();
CREATE TRIGGER admin_signing_keys_sin_borrar BEFORE DELETE ON admin_signing_keys
    FOR EACH ROW EXECUTE FUNCTION ledger_inmutable();

CREATE TABLE admin_signatures (
    request_id uuid NOT NULL,
    purpose text NOT NULL,
    signer uuid NOT NULL,
    key_id uuid NOT NULL,
    signature bytea NOT NULL,
    signed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_admin_signatures PRIMARY KEY (request_id, purpose),
    CONSTRAINT fk_admin_signatures_request FOREIGN KEY (request_id) REFERENCES admin_requests (id),
    CONSTRAINT fk_admin_signatures_key FOREIGN KEY (key_id) REFERENCES admin_signing_keys (id),
    CONSTRAINT ck_admin_signatures_proposito CHECK (purpose IN ('request','approval')),
    CONSTRAINT ck_admin_signatures_longitud CHECK (octet_length(signature) = 64)
);
CREATE FUNCTION admin_signatures_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE q admin_requests%ROWTYPE; k admin_signing_keys%ROWTYPE;
BEGIN
    SELECT * INTO q FROM admin_requests WHERE id = NEW.request_id;
    SELECT * INTO k FROM admin_signing_keys WHERE id = NEW.key_id;
    IF q.status <> 'pending' OR k.user_id IS DISTINCT FROM NEW.signer OR k.revoked_at IS NOT NULL
       OR NOT is_active_admin(NEW.signer)
       OR (NEW.purpose = 'request') <> (NEW.signer = q.requested_by) THEN
        RAISE EXCEPTION 'integridad: firma no admitida para esta solicitud' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER admin_signatures_guard BEFORE INSERT ON admin_signatures
    FOR EACH ROW EXECUTE FUNCTION admin_signatures_guard();
CREATE TRIGGER admin_signatures_inmutable BEFORE UPDATE OR DELETE ON admin_signatures
    FOR EACH ROW EXECUTE FUNCTION ledger_inmutable();

CREATE FUNCTION admin_requests_requires_signatures() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = 'executed' AND OLD.status IS DISTINCT FROM 'executed' THEN
        IF current_user <> 'vc_treasurer' THEN
            RAISE EXCEPTION 'integridad: solo la tesoreria ejecuta una solicitud' USING ERRCODE = '42501';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM admin_signatures s WHERE s.request_id = NEW.id AND s.purpose = 'request' AND s.signer = OLD.requested_by)
           OR NOT EXISTS (SELECT 1 FROM admin_signatures s WHERE s.request_id = NEW.id AND s.purpose = 'approval' AND s.signer = NEW.decided_by) THEN
            RAISE EXCEPTION 'integridad: faltan las firmas del solicitante y del aprobador' USING ERRCODE = '42501';
        END IF;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER admin_requests_requires_signatures BEFORE UPDATE ON admin_requests
    FOR EACH ROW EXECUTE FUNCTION admin_requests_requires_signatures();

CREATE FUNCTION ledger_admin_requires_treasurer() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.type IN ('admin_adjust','reversal') AND current_user <> 'vc_treasurer' THEN
        RAISE EXCEPTION 'integridad: % solo lo asienta la tesoreria, con doble firma', NEW.type USING ERRCODE = '42501';
    END IF;
    RETURN NULL;
END $$;
CREATE CONSTRAINT TRIGGER ledger_admin_requires_treasurer AFTER INSERT ON ledger_transactions
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION ledger_admin_requires_treasurer();

-- ------------------------------------------------------------------------------------------ asientos anteriores
CREATE TABLE integrity_legacy_tx (
    tx_id uuid NOT NULL,
    reason text NOT NULL,
    CONSTRAINT pk_integrity_legacy_tx PRIMARY KEY (tx_id)
);
INSERT INTO integrity_legacy_tx (tx_id, reason)
    SELECT id, 'ajuste o reversion anterior a R1 (sin firmas)' FROM ledger_transactions
     WHERE type IN ('admin_adjust','reversal');

-- ------------------------------------------------------------------------------------------ privilegios
REVOKE UPDATE (executed_tx_id) ON admin_requests FROM vc_app;
REVOKE ALL ON game_payout_limits, admin_signing_keys, admin_signatures, integrity_legacy_tx FROM PUBLIC, vc_app, vc_readonly, vc_treasurer;
GRANT SELECT ON game_payout_limits, admin_signing_keys, admin_signatures, integrity_legacy_tx TO vc_app, vc_readonly, vc_treasurer;
GRANT INSERT ON admin_signatures TO vc_treasurer;

GRANT USAGE ON SCHEMA public TO vc_treasurer;
GRANT SELECT ON users, profiles, user_roles, roles, admin_requests, wallets, ledger_accounts, ledger_transactions,
    ledger_entries, audit_log, audit_checkpoints, game_rounds, game_round_wagers, poker_hands TO vc_treasurer;
GRANT INSERT ON ledger_transactions, ledger_entries, audit_log TO vc_treasurer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO vc_treasurer;
GRANT UPDATE (updated_at) ON wallets TO vc_treasurer;
GRANT UPDATE (status, decided_by, decided_at, decision_note, executed_tx_id, failure_reason) ON admin_requests TO vc_treasurer;
GRANT EXECUTE ON FUNCTION ledger_grammar(uuid) TO vc_treasurer;
REVOKE EXECUTE ON FUNCTION game_round_limits(), poker_hand_chips(), ledger_settlement_requires_game(), user_roles_guard(),
    admin_signing_keys_guard(), admin_signatures_guard(), admin_requests_requires_signatures(),
    ledger_admin_requires_treasurer() FROM PUBLIC
"""


def _statements(script: str) -> list[str]:
    parts: list[str] = []
    buffer: list[str] = []
    in_dollar = False
    for line in script.splitlines():
        if not in_dollar and line.strip().startswith("--"):
            continue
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
    for statement in (*_statements(PRECHECK), *_statements(SQL)):
        op.execute(statement)


def downgrade() -> None:
    conn = op.get_bind()
    used = conn.execute(text("SELECT count(*) FROM admin_signatures")).scalar() or 0
    db = str(conn.execute(text("SELECT current_database()")).scalar())
    if used and not db.endswith("_test"):
        raise RuntimeError("Hay aprobaciones firmadas: no se puede revertir la migracion 0012. Restaura un respaldo.")
    for statement in (
        "DROP TRIGGER IF EXISTS game_rounds_limits ON game_rounds",
        "DROP TRIGGER IF EXISTS game_round_wagers_limits ON game_round_wagers",
        "DROP TRIGGER IF EXISTS poker_hands_chips ON poker_hands",
        "DROP TRIGGER IF EXISTS ledger_settlement_requires_game ON ledger_transactions",
        "DROP TRIGGER IF EXISTS ledger_admin_requires_treasurer ON ledger_transactions",
        "DROP TRIGGER IF EXISTS user_roles_guard ON user_roles",
        "DROP TRIGGER IF EXISTS admin_requests_requires_signatures ON admin_requests",
        "DROP TABLE IF EXISTS admin_signatures",
        "DROP TABLE IF EXISTS admin_signing_keys",
        "DROP TABLE IF EXISTS integrity_legacy_tx",
        "DROP TABLE IF EXISTS game_payout_limits",
        "DROP FUNCTION IF EXISTS game_round_limits()",
        "DROP FUNCTION IF EXISTS poker_hand_chips()",
        "DROP FUNCTION IF EXISTS ledger_settlement_requires_game()",
        "DROP FUNCTION IF EXISTS ledger_admin_requires_treasurer()",
        "DROP FUNCTION IF EXISTS user_roles_guard()",
        "DROP FUNCTION IF EXISTS admin_requests_requires_signatures()",
        "DROP FUNCTION IF EXISTS admin_signatures_guard()",
        "DROP FUNCTION IF EXISTS admin_signing_keys_guard()",
        "GRANT UPDATE (executed_tx_id) ON admin_requests TO vc_app",
        "GRANT INSERT ON roles, permissions, role_permissions TO vc_app",
        "REVOKE ALL ON users, profiles, user_roles, roles, admin_requests, wallets, ledger_accounts, ledger_transactions, "
        "ledger_entries, audit_log, audit_checkpoints, game_rounds, game_round_wagers, poker_hands FROM vc_treasurer",
        "REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM vc_treasurer",
        "REVOKE EXECUTE ON FUNCTION ledger_grammar(uuid) FROM vc_treasurer",
        "REVOKE USAGE ON SCHEMA public FROM vc_treasurer",
    ):
        op.execute(statement)
