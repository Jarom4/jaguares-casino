"""H8: mesas de póker. Una SESIÓN en la mesa es una ronda del motor (una reserva = el buy-in; un cierre = lo que te llevas).
Las manos y las decisiones (tuyas y de los bots) son append-only y se reconstruyen desde la semilla comprometida (D-06).

Revision ID: 0008_poker
Revises: 0007_rondas_interactivas

Garantías en PostgreSQL:
- una sesión solo existe para una ronda de póker EN CURSO del mismo usuario;
- manos consecutivas, y solo una abierta; su resultado y su traza se escriben UNA vez al terminar (antes no existen);
- decisiones contiguas, solo en la mano abierta; nada se borra ni se reescribe.
"""

import re

from alembic import op

revision = "0008_poker"
down_revision = "0007_rondas_interactivas"
branch_labels = None
depends_on = None

SQL = """
CREATE TABLE poker_sessions (
    round_id uuid NOT NULL,
    user_id uuid NOT NULL,
    config jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_poker_sessions PRIMARY KEY (round_id),
    CONSTRAINT fk_poker_sessions_round_id_game_rounds FOREIGN KEY (round_id) REFERENCES game_rounds (id),
    CONSTRAINT fk_poker_sessions_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT
);

CREATE TABLE poker_hands (
    round_id uuid NOT NULL,
    hand_no integer NOT NULL,
    button smallint NOT NULL,
    start_stacks jsonb NOT NULL,
    rng_trace jsonb,
    result jsonb,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    last_action_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CONSTRAINT pk_poker_hands PRIMARY KEY (round_id, hand_no),
    CONSTRAINT fk_poker_hands_round_id_poker_sessions FOREIGN KEY (round_id) REFERENCES poker_sessions (round_id),
    CONSTRAINT ck_poker_hands_numero CHECK (hand_no >= 1 AND button BETWEEN 0 AND 5),
    CONSTRAINT ck_poker_hands_cierre CHECK ((result IS NULL) = (completed_at IS NULL) AND (result IS NULL) = (rng_trace IS NULL))
);
CREATE UNIQUE INDEX uq_poker_hands_una_abierta ON poker_hands (round_id) WHERE completed_at IS NULL;

CREATE TABLE poker_actions (
    round_id uuid NOT NULL,
    hand_no integer NOT NULL,
    seq integer NOT NULL,
    seat smallint NOT NULL,
    action text NOT NULL,
    to_amount bigint,
    auto boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_poker_actions PRIMARY KEY (round_id, hand_no, seq),
    CONSTRAINT fk_poker_actions_hand FOREIGN KEY (round_id, hand_no) REFERENCES poker_hands (round_id, hand_no),
    CONSTRAINT ck_poker_actions_tipo CHECK (action IN ('fold','check','call','bet','raise','allin')),
    CONSTRAINT ck_poker_actions_valores CHECK (seq >= 0 AND seat BETWEEN 0 AND 5
        AND (to_amount IS NULL) = (action NOT IN ('bet','raise')) AND (to_amount IS NULL OR to_amount > 0))
);

CREATE FUNCTION poker_sessions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE r game_rounds%ROWTYPE;
BEGIN
    SELECT * INTO r FROM game_rounds WHERE id = NEW.round_id;
    IF r.game_id <> 'poker' OR r.state <> 'RESERVED' OR r.user_id <> NEW.user_id THEN
        RAISE EXCEPTION 'poker: la sesion exige una ronda de poker en curso del mismo usuario' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION poker_hands_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE st text; last_no integer;
BEGIN
    SELECT state INTO st FROM game_rounds WHERE id = NEW.round_id;
    IF TG_OP = 'INSERT' THEN
        IF st <> 'RESERVED' OR NEW.result IS NOT NULL THEN
            RAISE EXCEPTION 'poker: solo se abren manos vacias en una mesa en curso' USING ERRCODE = '23514';
        END IF;
        SELECT COALESCE(max(hand_no), 0) INTO last_no FROM poker_hands WHERE round_id = NEW.round_id;
        IF NEW.hand_no <> last_no + 1 THEN
            RAISE EXCEPTION 'poker: las manos son consecutivas' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.completed_at IS NOT NULL THEN
        RAISE EXCEPTION 'poker: una mano terminada no se modifica' USING ERRCODE = '23514';
    END IF;
    IF NEW.round_id <> OLD.round_id OR NEW.hand_no <> OLD.hand_no OR NEW.button <> OLD.button
       OR NEW.start_stacks <> OLD.start_stacks OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'poker: los datos de la mano son inmutables' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;

CREATE FUNCTION poker_actions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE st text; done timestamptz; n integer;
BEGIN
    SELECT state INTO st FROM game_rounds WHERE id = NEW.round_id;
    SELECT completed_at INTO done FROM poker_hands WHERE round_id = NEW.round_id AND hand_no = NEW.hand_no FOR UPDATE;
    IF st <> 'RESERVED' OR done IS NOT NULL THEN
        RAISE EXCEPTION 'poker: no se admiten decisiones en una mano o mesa cerrada' USING ERRCODE = '23514';
    END IF;
    SELECT count(*) INTO n FROM poker_actions WHERE round_id = NEW.round_id AND hand_no = NEW.hand_no;
    IF NEW.seq <> n THEN
        RAISE EXCEPTION 'poker: las decisiones son contiguas' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END $$;

CREATE TRIGGER poker_sessions_guard BEFORE INSERT ON poker_sessions FOR EACH ROW EXECUTE FUNCTION poker_sessions_guard();
CREATE TRIGGER poker_hands_guard BEFORE INSERT OR UPDATE ON poker_hands FOR EACH ROW EXECUTE FUNCTION poker_hands_guard();
CREATE TRIGGER poker_actions_guard BEFORE INSERT ON poker_actions FOR EACH ROW EXECUTE FUNCTION poker_actions_guard();
CREATE TRIGGER poker_sessions_inmutable BEFORE UPDATE OR DELETE ON poker_sessions FOR EACH ROW EXECUTE FUNCTION ledger_inmutable();
CREATE TRIGGER poker_actions_inmutable BEFORE UPDATE OR DELETE ON poker_actions FOR EACH ROW EXECUTE FUNCTION ledger_inmutable();
CREATE TRIGGER poker_hands_inmutable BEFORE DELETE ON poker_hands FOR EACH ROW EXECUTE FUNCTION ledger_inmutable();

REVOKE ALL ON poker_sessions, poker_hands, poker_actions FROM PUBLIC;
GRANT SELECT, INSERT ON poker_sessions, poker_hands, poker_actions TO vc_app;
GRANT UPDATE (result, rng_trace, completed_at, last_action_at) ON poker_hands TO vc_app;
GRANT SELECT ON poker_sessions, poker_hands, poker_actions TO vc_readonly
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
    op.execute("DROP TABLE IF EXISTS poker_actions, poker_hands, poker_sessions CASCADE")
    for fn in ("poker_sessions_guard", "poker_hands_guard", "poker_actions_guard"):
        op.execute(f"DROP FUNCTION IF EXISTS {fn}() CASCADE")
