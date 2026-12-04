"""H11: mesas de póker MULTIJUGADOR entre personas.

Cada asiento es una ronda del motor H3 (`poker_mesas`): UNA reserva al sentarse y UNA liquidación al levantarse, con pago
igual a las fichas del asiento. Las fichas cambian de dueño solo dentro de la mesa.

Revision ID: 0011_multijugador
Revises: 0010_mines_y_crash

Garantías que exige PostgreSQL (no solo Python):
- un jugador ocupa como máximo UN asiento a la vez y un asiento tiene como máximo UN ocupante;
- un asiento solo nace de una ronda `poker_mesas` EN CURSO del mismo jugador, con fichas = compra;
- CONSERVACIÓN: en cada mesa, la suma de fichas de todos sus asientos (también los ya cerrados) es igual a la suma de lo
  comprado: jugar no puede crear ni destruir créditos;
- un asiento solo se cierra si su ronda quedó LIQUIDADA con pago = sus fichas, y una ronda de mesa nunca se reembolsa ni
  falla una vez sentado el jugador;
- manos consecutivas, una abierta por mesa, que conservan las fichas y no cambian una vez terminadas;
- decisiones contiguas, solo en la mano abierta y atribuidas al jugador de ese asiento; solo inserción.
"""

import re

from alembic import op

revision = "0011_multijugador"
down_revision = "0010_mines_y_crash"
branch_labels = None
depends_on = None

SQL = """
CREATE TABLE mp_tables (
    id uuid NOT NULL,
    level text NOT NULL,
    seats smallint NOT NULL,
    state text NOT NULL DEFAULT 'open',
    button smallint,
    hand_no integer NOT NULL DEFAULT 0,
    version bigint NOT NULL DEFAULT 1,
    ready_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    activity_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    closed_at timestamptz,
    CONSTRAINT pk_mp_tables PRIMARY KEY (id),
    CONSTRAINT ck_mp_tables_nivel CHECK (level IN ('10_20','25_50','50_100')),
    CONSTRAINT ck_mp_tables_asientos CHECK (seats BETWEEN 2 AND 6),
    CONSTRAINT ck_mp_tables_estado CHECK (state IN ('open','recovery','closed') AND (state = 'closed') = (closed_at IS NOT NULL))
);
CREATE INDEX ix_mp_tables_vivas ON mp_tables (level, created_at) WHERE state <> 'closed';

CREATE TABLE mp_seats (
    id uuid NOT NULL,
    table_id uuid NOT NULL,
    seat_no smallint NOT NULL,
    user_id uuid NOT NULL,
    round_id uuid NOT NULL,
    buy_in bigint NOT NULL,
    stack bigint NOT NULL,
    joined_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    leaving text,
    left_at timestamptz,
    connected boolean NOT NULL DEFAULT true,
    last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    timeouts smallint NOT NULL DEFAULT 0,
    CONSTRAINT pk_mp_seats PRIMARY KEY (id),
    CONSTRAINT uq_mp_seats_ronda UNIQUE (round_id),
    CONSTRAINT fk_mp_seats_table_id_mp_tables FOREIGN KEY (table_id) REFERENCES mp_tables (id),
    CONSTRAINT fk_mp_seats_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT fk_mp_seats_round_id_game_rounds FOREIGN KEY (round_id) REFERENCES game_rounds (id),
    CONSTRAINT ck_mp_seats_valores CHECK (seat_no BETWEEN 0 AND 5 AND buy_in > 0 AND stack >= 0 AND timeouts >= 0),
    CONSTRAINT ck_mp_seats_salida CHECK (leaving IS NULL OR leaving IN ('player','timeouts','disconnected','busted','recovery','abandoned'))
);
CREATE UNIQUE INDEX uq_mp_seats_asiento_ocupado ON mp_seats (table_id, seat_no) WHERE left_at IS NULL;
CREATE UNIQUE INDEX uq_mp_seats_un_asiento_por_jugador ON mp_seats (user_id) WHERE left_at IS NULL;
CREATE INDEX ix_mp_seats_mesa ON mp_seats (table_id);
CREATE INDEX ix_mp_seats_jugador ON mp_seats (user_id, joined_at);

CREATE TABLE mp_hands (
    table_id uuid NOT NULL,
    hand_no integer NOT NULL,
    button smallint NOT NULL,
    players jsonb NOT NULL,
    commitment bytea NOT NULL,
    seed_sealed bytea NOT NULL,
    rng_trace jsonb,
    result jsonb,
    deadline_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CONSTRAINT pk_mp_hands PRIMARY KEY (table_id, hand_no),
    CONSTRAINT fk_mp_hands_table_id_mp_tables FOREIGN KEY (table_id) REFERENCES mp_tables (id),
    CONSTRAINT ck_mp_hands_valores CHECK (hand_no >= 1 AND button BETWEEN 0 AND 5 AND octet_length(commitment) = 32),
    CONSTRAINT ck_mp_hands_cierre CHECK ((result IS NULL) = (completed_at IS NULL))
);
CREATE UNIQUE INDEX uq_mp_hands_una_abierta ON mp_hands (table_id) WHERE completed_at IS NULL;

CREATE TABLE mp_actions (
    table_id uuid NOT NULL,
    hand_no integer NOT NULL,
    seq integer NOT NULL,
    seat_no smallint NOT NULL,
    user_id uuid NOT NULL,
    action text NOT NULL,
    to_amount bigint,
    auto boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_mp_actions PRIMARY KEY (table_id, hand_no, seq),
    CONSTRAINT fk_mp_actions_mano FOREIGN KEY (table_id, hand_no) REFERENCES mp_hands (table_id, hand_no),
    CONSTRAINT ck_mp_actions_tipo CHECK (action IN ('fold','check','call','bet','raise','allin')),
    CONSTRAINT ck_mp_actions_valores CHECK (seq >= 0 AND seat_no BETWEEN 0 AND 5
        AND (to_amount IS NULL) = (action NOT IN ('bet','raise')) AND (to_amount IS NULL OR to_amount > 0))
);

CREATE FUNCTION mp_tables_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.state = 'closed' THEN
        RAISE EXCEPTION 'mesas: una mesa cerrada no se modifica' USING ERRCODE = '23514';
    END IF;
    IF NEW.id <> OLD.id OR NEW.level <> OLD.level OR NEW.seats <> OLD.seats OR NEW.created_at <> OLD.created_at
       OR NEW.version < OLD.version OR NEW.hand_no < OLD.hand_no OR (OLD.state = 'recovery' AND NEW.state = 'open') THEN
        RAISE EXCEPTION 'mesas: cambio no permitido en la mesa' USING ERRCODE = '23514';
    END IF;
    IF NEW.state = 'closed' AND EXISTS (SELECT 1 FROM mp_seats WHERE table_id = OLD.id AND left_at IS NULL) THEN
        RAISE EXCEPTION 'mesas: no se cierra una mesa con asientos ocupados' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION mp_seats_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r game_rounds%ROWTYPE; t mp_tables%ROWTYPE;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT * INTO r FROM game_rounds WHERE id = NEW.round_id;
        SELECT * INTO t FROM mp_tables WHERE id = NEW.table_id;
        IF r.game_id <> 'poker_mesas' OR r.state <> 'RESERVED' OR r.user_id <> NEW.user_id OR r.bet <> NEW.buy_in
           OR NEW.stack <> NEW.buy_in OR NEW.left_at IS NOT NULL OR NEW.leaving IS NOT NULL THEN
            RAISE EXCEPTION 'mesas: el asiento exige una ronda de mesa en curso del mismo jugador y fichas iguales a la compra' USING ERRCODE = '23514';
        END IF;
        IF t.state <> 'open' OR NEW.seat_no >= t.seats THEN
            RAISE EXCEPTION 'mesas: la mesa no admite ese asiento' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.left_at IS NOT NULL THEN
        RAISE EXCEPTION 'mesas: un asiento cerrado no se modifica' USING ERRCODE = '23514';
    END IF;
    IF NEW.id <> OLD.id OR NEW.table_id <> OLD.table_id OR NEW.seat_no <> OLD.seat_no OR NEW.user_id <> OLD.user_id
       OR NEW.round_id <> OLD.round_id OR NEW.buy_in <> OLD.buy_in OR NEW.joined_at <> OLD.joined_at
       OR (OLD.leaving IS NOT NULL AND NEW.leaving IS DISTINCT FROM OLD.leaving) THEN
        RAISE EXCEPTION 'mesas: la identidad del asiento y su salida solicitada no cambian' USING ERRCODE = '23514';
    END IF;
    IF NEW.left_at IS NOT NULL AND NEW.stack <> OLD.stack THEN
        RAISE EXCEPTION 'mesas: las fichas no cambian al cerrar el asiento' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;

-- estado FINAL de la transacción: conservación de fichas de la mesa y coherencia asiento <-> ronda
CREATE FUNCTION mp_seats_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE chips numeric; bought numeric; s mp_seats%ROWTYPE; r game_rounds%ROWTYPE;
BEGIN
    SELECT COALESCE(sum(stack), 0), COALESCE(sum(buy_in), 0) INTO chips, bought FROM mp_seats WHERE table_id = NEW.table_id;
    IF chips <> bought THEN
        RAISE EXCEPTION 'mesas: las fichas de la mesa (%) no coinciden con lo comprado (%)', chips, bought USING ERRCODE = '23514';
    END IF;
    SELECT * INTO s FROM mp_seats WHERE id = NEW.id;
    SELECT * INTO r FROM game_rounds WHERE id = s.round_id;
    IF s.left_at IS NULL THEN
        IF r.state <> 'RESERVED' THEN
            RAISE EXCEPTION 'mesas: un asiento ocupado exige su ronda en curso' USING ERRCODE = '23514';
        END IF;
    ELSIF r.state <> 'SETTLED' OR r.payout IS DISTINCT FROM s.stack THEN
        RAISE EXCEPTION 'mesas: el asiento solo se cierra con su ronda liquidada por sus fichas' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END $$;

CREATE FUNCTION mp_rounds_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r game_rounds%ROWTYPE; s mp_seats%ROWTYPE;
BEGIN
    SELECT * INTO r FROM game_rounds WHERE id = NEW.id;
    IF r.game_id <> 'poker_mesas' OR r.state IN ('CREATED','VALIDATED') THEN
        RETURN NULL;
    END IF;
    SELECT * INTO s FROM mp_seats WHERE round_id = r.id;
    IF NOT FOUND THEN
        IF r.state = 'FAILED' THEN
            RETURN NULL;
        END IF;
        RAISE EXCEPTION 'mesas: una ronda de mesa exige su asiento' USING ERRCODE = '23514';
    END IF;
    IF r.state IN ('REFUNDED','FAILED') THEN
        RAISE EXCEPTION 'mesas: una ronda con asiento no se reembolsa: se liquida' USING ERRCODE = '23514';
    END IF;
    IF r.state = 'SETTLED' AND (s.left_at IS NULL OR r.payout IS DISTINCT FROM s.stack) THEN
        RAISE EXCEPTION 'mesas: la liquidacion debe pagar las fichas del asiento y cerrarlo' USING ERRCODE = '23514';
    END IF;
    RETURN NULL;
END $$;

CREATE FUNCTION mp_hands_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE st text; last_no integer; before numeric; after numeric;
BEGIN
    IF TG_OP = 'INSERT' THEN
        SELECT state INTO st FROM mp_tables WHERE id = NEW.table_id;
        IF st <> 'open' OR NEW.result IS NOT NULL THEN
            RAISE EXCEPTION 'mesas: solo se abren manos vacias en una mesa abierta' USING ERRCODE = '23514';
        END IF;
        SELECT COALESCE(max(hand_no), 0) INTO last_no FROM mp_hands WHERE table_id = NEW.table_id;
        IF NEW.hand_no <> last_no + 1 THEN
            RAISE EXCEPTION 'mesas: las manos son consecutivas' USING ERRCODE = '23514';
        END IF;
        IF jsonb_array_length(NEW.players) < 2 OR EXISTS (
            SELECT 1 FROM jsonb_array_elements(NEW.players) p
            WHERE NOT EXISTS (SELECT 1 FROM mp_seats s WHERE s.id = (p->>'seat_id')::uuid AND s.table_id = NEW.table_id
                AND s.left_at IS NULL AND s.seat_no = (p->>'seat')::int AND s.user_id = (p->>'user_id')::uuid
                AND s.stack = (p->>'stack')::bigint)) THEN
            RAISE EXCEPTION 'mesas: los participantes de la mano deben ser asientos ocupados con sus fichas' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.completed_at IS NOT NULL THEN
        RAISE EXCEPTION 'mesas: una mano terminada no se modifica' USING ERRCODE = '23514';
    END IF;
    IF NEW.table_id <> OLD.table_id OR NEW.hand_no <> OLD.hand_no OR NEW.button <> OLD.button OR NEW.players <> OLD.players
       OR NEW.commitment <> OLD.commitment OR NEW.seed_sealed <> OLD.seed_sealed OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'mesas: los datos de la mano son inmutables' USING ERRCODE = '23514';
    END IF;
    IF NEW.completed_at IS NOT NULL AND NOT COALESCE((NEW.result->>'aborted')::boolean, false) THEN
        SELECT sum((p->>'stack')::numeric) INTO before FROM jsonb_array_elements(NEW.players) p;
        SELECT sum(v::numeric) INTO after FROM jsonb_array_elements_text(NEW.result->'final_stacks') v;
        IF before IS DISTINCT FROM after OR NEW.rng_trace IS NULL THEN
            RAISE EXCEPTION 'mesas: la mano no conserva las fichas o no guarda la traza' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION mp_actions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE h mp_hands%ROWTYPE; n integer;
BEGIN
    SELECT * INTO h FROM mp_hands WHERE table_id = NEW.table_id AND hand_no = NEW.hand_no FOR UPDATE;
    IF h.completed_at IS NOT NULL THEN
        RAISE EXCEPTION 'mesas: no se admiten decisiones en una mano terminada' USING ERRCODE = '23514';
    END IF;
    SELECT count(*) INTO n FROM mp_actions WHERE table_id = NEW.table_id AND hand_no = NEW.hand_no;
    IF NEW.seq <> n THEN
        RAISE EXCEPTION 'mesas: las decisiones son contiguas' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM jsonb_array_elements(h.players) p
                   WHERE (p->>'seat')::int = NEW.seat_no AND (p->>'user_id')::uuid = NEW.user_id) THEN
        RAISE EXCEPTION 'mesas: la decision no corresponde al jugador de ese asiento' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER mp_tables_guard BEFORE UPDATE ON mp_tables FOR EACH ROW EXECUTE FUNCTION mp_tables_guard();
CREATE TRIGGER mp_seats_guard BEFORE INSERT OR UPDATE ON mp_seats FOR EACH ROW EXECUTE FUNCTION mp_seats_guard();
CREATE CONSTRAINT TRIGGER mp_seats_check AFTER INSERT OR UPDATE ON mp_seats DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION mp_seats_check();
CREATE CONSTRAINT TRIGGER mp_rounds_check AFTER INSERT OR UPDATE ON game_rounds DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION mp_rounds_check();
CREATE TRIGGER mp_hands_guard BEFORE INSERT OR UPDATE ON mp_hands FOR EACH ROW EXECUTE FUNCTION mp_hands_guard();
CREATE TRIGGER mp_actions_guard BEFORE INSERT ON mp_actions FOR EACH ROW EXECUTE FUNCTION mp_actions_guard();
CREATE TRIGGER mp_tables_sin_borrar BEFORE DELETE ON mp_tables FOR EACH ROW EXECUTE FUNCTION ledger_inmutable();
CREATE TRIGGER mp_seats_sin_borrar BEFORE DELETE ON mp_seats FOR EACH ROW EXECUTE FUNCTION ledger_inmutable();
CREATE TRIGGER mp_hands_sin_borrar BEFORE DELETE ON mp_hands FOR EACH ROW EXECUTE FUNCTION ledger_inmutable();
CREATE TRIGGER mp_actions_inmutable BEFORE UPDATE OR DELETE ON mp_actions FOR EACH ROW EXECUTE FUNCTION ledger_inmutable();

REVOKE ALL ON mp_tables, mp_seats, mp_hands, mp_actions FROM PUBLIC;
REVOKE ALL ON mp_hands FROM vc_readonly;
REVOKE EXECUTE ON FUNCTION mp_tables_guard(), mp_seats_guard(), mp_seats_check(), mp_rounds_check(), mp_hands_guard(), mp_actions_guard() FROM PUBLIC;
GRANT SELECT, INSERT ON mp_tables, mp_seats, mp_hands, mp_actions TO vc_app;
GRANT UPDATE (state, button, hand_no, version, ready_at, activity_at, closed_at) ON mp_tables TO vc_app;
GRANT UPDATE (stack, leaving, left_at, connected, last_seen_at, timeouts) ON mp_seats TO vc_app;
GRANT UPDATE (result, rng_trace, completed_at, deadline_at) ON mp_hands TO vc_app;
GRANT SELECT ON mp_tables, mp_seats, mp_actions TO vc_readonly
"""
# vc_readonly NO lee mp_hands: contiene las semillas cifradas de las barajas.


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
    for statement in _statements(SQL):
        op.execute(statement)


def downgrade() -> None:
    from sqlalchemy import text

    conn = op.get_bind()
    used = conn.execute(text("SELECT count(*) FROM mp_seats")).scalar() or 0
    if used and not str(conn.execute(text("SELECT current_database()")).scalar()).endswith("_test"):
        raise RuntimeError(f"Hay {used} asientos de mesas registrados: no se puede revertir la migracion 0011.")
    op.execute("DROP TRIGGER IF EXISTS mp_rounds_check ON game_rounds")
    op.execute("DROP TABLE IF EXISTS mp_actions, mp_hands, mp_seats, mp_tables CASCADE")
    for fn in (
        "mp_tables_guard",
        "mp_seats_guard",
        "mp_seats_check",
        "mp_rounds_check",
        "mp_hands_guard",
        "mp_actions_guard",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}() CASCADE")
