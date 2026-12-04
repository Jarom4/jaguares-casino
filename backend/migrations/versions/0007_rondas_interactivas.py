"""H5: rondas INTERACTIVAS (Blackjack): apuestas adicionales (doblar/dividir) con su propia reserva, lista de acciones
append-only y total apostado de la ronda.

Revision ID: 0007_rondas_interactivas
Revises: 0006_compromiso_semillas

Garantías que exige PostgreSQL (no solo Python):
- El ledger admite UN asiento por transacción de PostgreSQL: cada reserva y cada liquidación va en su propia transacción; la
  liquidación de una ronda con apuestas adicionales avanza por pasos idempotentes y reanudables (estado RUNNING).
- Cada apuesta ADICIONAL (`game_round_wagers`) tiene su propia reserva en el ledger (una reserva = una apuesta) y solo puede
  crearse mientras la ronda está EN CURSO (`RESERVED`). El ledger y la ronda deben coincidir al confirmar: el importe
  reservado en TODAS las reservas = apuesta inicial + adicionales; una ronda liquidada exige la liquidación de TODAS sus
  reservas y el premio exacto; una reembolsada, el reembolso de TODAS.
- `game_round_actions` (decisiones del jugador): append-only, contiguas (0,1,2…), solo con la ronda en curso. La partida se
  reconstruye de la baraja comprometida (D-06) y de estas acciones; no se modifican ni se borran.
- `game_rounds.wagered` (total apostado) se escribe UNA vez junto con el resultado; `net = pago − total apostado`.
"""

import re
from importlib import util
from pathlib import Path

from alembic import op

revision = "0007_rondas_interactivas"
down_revision = "0006_compromiso_semillas"
branch_labels = None
depends_on = None

TABLES = """
ALTER TABLE game_rounds ADD COLUMN wagered bigint;
ALTER TABLE game_rounds DROP CONSTRAINT ck_game_rounds_neto;
ALTER TABLE game_rounds ADD CONSTRAINT ck_game_rounds_neto
    CHECK ((payout IS NULL) = (net IS NULL) AND (net IS NULL OR net = payout - COALESCE(wagered, bet)));
ALTER TABLE game_rounds ADD CONSTRAINT ck_game_rounds_apostado CHECK (wagered IS NULL OR (wagered >= bet AND result IS NOT NULL));

CREATE TABLE game_round_wagers (
    reservation_id uuid NOT NULL,
    round_id uuid NOT NULL,
    seq integer NOT NULL,
    kind text NOT NULL,
    hand integer NOT NULL,
    amount bigint NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_game_round_wagers PRIMARY KEY (reservation_id),
    CONSTRAINT fk_game_round_wagers_round_id_game_rounds FOREIGN KEY (round_id) REFERENCES game_rounds (id),
    CONSTRAINT uq_game_round_wagers_seq UNIQUE (round_id, seq),
    CONSTRAINT ck_game_round_wagers_tipo CHECK (kind IN ('double','split')),
    CONSTRAINT ck_game_round_wagers_importe CHECK (amount > 0 AND seq >= 1 AND hand >= 0)
);

CREATE TABLE game_round_actions (
    round_id uuid NOT NULL,
    seq integer NOT NULL,
    action text NOT NULL,
    auto boolean NOT NULL DEFAULT false,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_game_round_actions PRIMARY KEY (round_id, seq),
    CONSTRAINT fk_game_round_actions_round_id_game_rounds FOREIGN KEY (round_id) REFERENCES game_rounds (id),
    CONSTRAINT ck_game_round_actions_accion CHECK (action IN ('HIT','STAND','DOUBLE','SPLIT')),
    CONSTRAINT ck_game_round_actions_seq CHECK (seq >= 0)
);
"""

GRANTS = """
GRANT SELECT, INSERT ON game_round_wagers, game_round_actions TO vc_app;
GRANT UPDATE (wagered) ON game_rounds TO vc_app;
GRANT SELECT ON game_round_wagers, game_round_actions TO vc_readonly;
"""

FUNCTIONS = """
CREATE FUNCTION public.game_round_actions_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    st text;
    n bigint;
BEGIN
    SELECT state INTO st FROM public.game_rounds WHERE id = NEW.round_id;
    IF st IS DISTINCT FROM 'RESERVED' THEN
        RAISE EXCEPTION 'game_round_actions: solo se registran decisiones en una ronda en curso (%)', st USING ERRCODE = '23514';
    END IF;
    SELECT count(*) INTO n FROM public.game_round_actions WHERE round_id = NEW.round_id;
    IF NEW.seq <> n THEN
        RAISE EXCEPTION 'game_round_actions: las decisiones deben ser contiguas (esperada %, recibida %)', n, NEW.seq USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION public.game_round_wagers_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    st text;
BEGIN
    SELECT state INTO st FROM public.game_rounds WHERE id = NEW.round_id;
    IF st IS DISTINCT FROM 'RESERVED' THEN
        RAISE EXCEPTION 'game_round_wagers: solo se agrega una apuesta con la ronda en curso (%)', st USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE OR REPLACE FUNCTION public.game_round_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r record;
    rid uuid;
    placed bigint;
    placed_n integer;
    extra bigint;
    n_res integer;
    n_settle integer;
    n_refund integer;
    paid bigint;
BEGIN
    IF TG_TABLE_NAME = 'game_round_wagers' THEN
        rid := NEW.round_id;
    ELSE
        rid := NEW.id;
    END IF;
    SELECT * INTO r FROM public.game_rounds WHERE id = rid;   -- estado FINAL de la transaccion, no la imagen del evento
    IF r.state IN ('CREATED','VALIDATED') THEN
        RETURN NULL;
    END IF;
    SELECT COALESCE(sum(w.amount), 0), count(*) + 1 INTO extra, n_res FROM public.game_round_wagers w WHERE w.round_id = r.id;
    SELECT COALESCE(sum(e.amount), 0), count(DISTINCT t.id) INTO placed, placed_n
      FROM public.ledger_transactions t
      JOIN public.ledger_entries e ON e.tx_id = t.id
      JOIN public.ledger_accounts a ON a.id = e.account_id AND a.kind = 'player_reserved'
     WHERE t.type = 'bet_place' AND t.stream_id = r.user_id
       AND (t.reservation_id = r.id OR t.reservation_id IN (SELECT w.reservation_id FROM public.game_round_wagers w WHERE w.round_id = r.id));
    SELECT count(*) FILTER (WHERE t.type = 'bet_settle'), count(*) FILTER (WHERE t.type = 'refund') INTO n_settle, n_refund
      FROM public.ledger_transactions t
     WHERE t.type IN ('bet_settle','refund')
       AND (t.reservation_id = r.id OR t.reservation_id IN (SELECT w.reservation_id FROM public.game_round_wagers w WHERE w.round_id = r.id));
    IF placed_n = 0 THEN
        IF r.state = 'FAILED' AND n_settle + n_refund = 0 THEN
            RETURN NULL;  -- fallo ANTES de reservar: nunca hubo créditos comprometidos
        END IF;
        RAISE EXCEPTION 'game_rounds: la ronda % no tiene reserva en el ledger', r.id USING ERRCODE = '23514';
    END IF;
    IF placed_n <> n_res THEN
        RAISE EXCEPTION 'game_rounds: cada apuesta (inicial y adicionales) debe tener su reserva en el ledger' USING ERRCODE = '23514';
    END IF;
    IF placed <> r.bet + extra THEN
        RAISE EXCEPTION 'game_rounds: el importe reservado (%) no coincide con la apuesta total (%)', placed, r.bet + extra USING ERRCODE = '23514';
    END IF;
    IF r.state = 'RESERVED' THEN
        IF n_settle + n_refund > 0 THEN
            RAISE EXCEPTION 'game_rounds: una reserva ya esta cerrada en el ledger pero la ronda sigue abierta' USING ERRCODE = '23514';
        END IF;
    ELSIF r.state = 'RUNNING' THEN
        -- liquidacion en curso (una reserva por transaccion de PostgreSQL): solo pueden estar cerradas las apuestas ADICIONALES
        IF n_refund > 0 OR n_settle >= n_res THEN
            RAISE EXCEPTION 'game_rounds: una ronda en liquidacion no puede tener cerrada la reserva inicial ni reembolsos' USING ERRCODE = '23514';
        END IF;
        IF EXISTS (SELECT 1 FROM public.ledger_transactions t WHERE t.reservation_id = r.id AND t.type IN ('bet_settle','refund')) THEN
            RAISE EXCEPTION 'game_rounds: la reserva inicial solo se liquida al terminar la ronda' USING ERRCODE = '23514';
        END IF;
    ELSIF r.state = 'SETTLED' THEN
        IF n_settle <> n_res OR n_refund <> 0 THEN
            RAISE EXCEPTION 'game_rounds: una ronda liquidada exige la liquidacion de TODAS sus reservas' USING ERRCODE = '23514';
        END IF;
        IF COALESCE(r.wagered, r.bet) <> r.bet + extra THEN
            RAISE EXCEPTION 'game_rounds: el total apostado de la ronda no coincide con sus reservas' USING ERRCODE = '23514';
        END IF;
        SELECT COALESCE(sum(e.amount) FILTER (WHERE a.kind IN ('player_available','player_surplus')), 0) INTO paid
          FROM public.ledger_entries e
          JOIN public.ledger_accounts a ON a.id = e.account_id
          JOIN public.ledger_transactions t ON t.id = e.tx_id
         WHERE t.type = 'bet_settle'
           AND (t.reservation_id = r.id OR t.reservation_id IN (SELECT w.reservation_id FROM public.game_round_wagers w WHERE w.round_id = r.id));
        IF paid <> r.payout THEN
            RAISE EXCEPTION 'game_rounds: el premio acreditado (%) no coincide con el pago de la ronda (%)', paid, r.payout USING ERRCODE = '23514';
        END IF;
    ELSE
        IF n_refund <> n_res OR n_settle <> 0 THEN
            RAISE EXCEPTION 'game_rounds: una ronda reembolsada o fallida exige el reembolso de TODAS sus reservas' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NULL;
END
$$;

CREATE OR REPLACE FUNCTION public.ledger_game_link() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r record;
    is_wager boolean := false;
BEGIN
    SELECT * INTO r FROM public.game_rounds WHERE id = NEW.reservation_id;
    IF NOT FOUND THEN
        SELECT g.* INTO r FROM public.game_rounds g JOIN public.game_round_wagers w ON w.round_id = g.id
         WHERE w.reservation_id = NEW.reservation_id;
        IF NOT FOUND THEN
            RETURN NULL;  -- una reserva que no es de un juego (p. ej. pruebas de la billetera)
        END IF;
        is_wager := true;
    END IF;
    IF r.user_id <> NEW.stream_id THEN
        RAISE EXCEPTION 'game_rounds: la reserva pertenece a otro jugador' USING ERRCODE = '23514';
    END IF;
    IF NEW.type = 'bet_place' THEN
        IF r.state IN ('CREATED','VALIDATED') THEN
            RAISE EXCEPTION 'game_rounds: la ronda debe reflejar la reserva' USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.type = 'bet_settle' THEN
        IF r.state <> 'SETTLED' AND NOT (is_wager AND r.state = 'RUNNING') THEN
            RAISE EXCEPTION 'game_rounds: una reserva de juego solo se liquida a traves del motor' USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.type = 'refund' THEN
        IF r.state NOT IN ('REFUNDED','FAILED') THEN
            RAISE EXCEPTION 'game_rounds: una reserva de juego solo se reembolsa a traves del motor' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NULL;
END
$$;
"""

ROUNDS_GUARD = """
CREATE OR REPLACE FUNCTION public.game_rounds_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    allowed boolean;
BEGIN
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION 'game_rounds: las rondas no se borran ni se vacian (%)', TG_OP USING ERRCODE = '42501';
    END IF;
    IF OLD.state IN ('SETTLED','REFUNDED','FAILED') THEN
        RAISE EXCEPTION 'game_rounds: una ronda en estado final (%) no se modifica', OLD.state USING ERRCODE = '42501';
    END IF;
    IF NEW.id <> OLD.id OR NEW.user_id <> OLD.user_id OR NEW.game_version_id <> OLD.game_version_id
       OR NEW.game_id <> OLD.game_id OR NEW.variant_id <> OLD.variant_id OR NEW.rules_version <> OLD.rules_version
       OR NEW.paytable_version <> OLD.paytable_version OR NEW.bet <> OLD.bet OR NEW.params <> OLD.params
       OR NEW.idempotency_key <> OLD.idempotency_key OR NEW.request_fingerprint <> OLD.request_fingerprint
       OR NEW.created_at <> OLD.created_at
       OR NEW.fairness_seed_id IS DISTINCT FROM OLD.fairness_seed_id OR NEW.nonce IS DISTINCT FROM OLD.nonce THEN
        RAISE EXCEPTION 'game_rounds: la apuesta, la version del juego, la semilla y la identidad de la ronda son inmutables' USING ERRCODE = '42501';
    END IF;
    allowed := (OLD.state, NEW.state) IN (
        ('CREATED','VALIDATED'), ('CREATED','FAILED'),
        ('VALIDATED','RESERVED'), ('VALIDATED','FAILED'),
        ('RESERVED','RUNNING'), ('RESERVED','REFUNDED'), ('RESERVED','FAILED'),
        ('RUNNING','SETTLED'), ('RUNNING','REFUNDED'), ('RUNNING','FAILED'));
    IF NOT allowed THEN
        RAISE EXCEPTION 'game_rounds: transicion invalida % -> %', OLD.state, NEW.state USING ERRCODE = '23514';
    END IF;
    IF OLD.result IS NOT NULL THEN  -- el resultado se escribe UNA vez y no vuelve a cambiar
        IF NEW.result IS DISTINCT FROM OLD.result OR NEW.evaluation IS DISTINCT FROM OLD.evaluation
           OR NEW.payout IS DISTINCT FROM OLD.payout OR NEW.net IS DISTINCT FROM OLD.net
           OR NEW.result_digest IS DISTINCT FROM OLD.result_digest OR NEW.rng_trace IS DISTINCT FROM OLD.rng_trace
           OR NEW.wagered IS DISTINCT FROM OLD.wagered THEN
            RAISE EXCEPTION 'game_rounds: el resultado de una ronda no se modifica' USING ERRCODE = '42501';
        END IF;
    ELSIF (NEW.result IS NOT NULL OR NEW.wagered IS NOT NULL) AND NOT (OLD.state = 'RESERVED' AND NEW.state = 'RUNNING') THEN
        RAISE EXCEPTION 'game_rounds: el resultado solo se registra al pasar de RESERVED a RUNNING' USING ERRCODE = '23514';
    END IF;
    IF NEW.state = 'RUNNING' AND NEW.result IS NULL THEN
        RAISE EXCEPTION 'game_rounds: RUNNING exige resultado, evaluacion y pago' USING ERRCODE = '23514';
    END IF;
    IF OLD.state = 'RESERVED' AND NEW.state = 'RUNNING' AND NEW.fairness_seed_id IS NOT NULL THEN
        IF NEW.rng_trace IS NULL THEN
            RAISE EXCEPTION 'game_rounds: el resultado con compromiso exige la traza del RNG' USING ERRCODE = '23514';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM public.fairness_seeds s WHERE s.id = NEW.fairness_seed_id AND s.state = 'ACTIVE') THEN
            RAISE EXCEPTION 'game_rounds: el resultado debe generarse con la semilla comprometida y aun sin revelar' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NEW;
END
$$;
"""

TRIGGERS = """
CREATE TRIGGER game_round_actions_guard BEFORE INSERT ON game_round_actions
    FOR EACH ROW EXECUTE FUNCTION public.game_round_actions_guard();
CREATE TRIGGER game_round_actions_inmutable BEFORE UPDATE OR DELETE ON game_round_actions
    FOR EACH ROW EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER game_round_actions_sin_truncate BEFORE TRUNCATE ON game_round_actions
    FOR EACH STATEMENT EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER game_round_wagers_guard BEFORE INSERT ON game_round_wagers
    FOR EACH ROW EXECUTE FUNCTION public.game_round_wagers_guard();
CREATE TRIGGER game_round_wagers_inmutable BEFORE UPDATE OR DELETE ON game_round_wagers
    FOR EACH ROW EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER game_round_wagers_sin_truncate BEFORE TRUNCATE ON game_round_wagers
    FOR EACH STATEMENT EXECUTE FUNCTION public.ledger_inmutable();
CREATE CONSTRAINT TRIGGER game_round_wagers_check AFTER INSERT ON game_round_wagers
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.game_round_check();
REVOKE EXECUTE ON FUNCTION public.game_round_actions_guard(), public.game_round_wagers_guard() FROM PUBLIC;
"""


def _statements(sql: str) -> list[str]:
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
    for block in (TABLES, GRANTS, FUNCTIONS, ROUNDS_GUARD, TRIGGERS):
        for statement in _statements(block):
            op.execute(statement)


def _load(name: str):  # type: ignore[no-untyped-def]
    path = Path(__file__).with_name(name)
    spec = util.spec_from_file_location(name[:-3], path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"no se pudo cargar {name}")
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def downgrade() -> None:
    from sqlalchemy import text

    conn = op.get_bind()
    used = conn.execute(text("SELECT count(*) FROM game_round_wagers")).scalar() or 0
    used += conn.execute(text("SELECT count(*) FROM game_round_actions")).scalar() or 0
    db = str(conn.execute(text("SELECT current_database()")).scalar())
    if used and not db.endswith("_test"):
        raise RuntimeError(f"Hay {used} registros de rondas interactivas: no se puede revertir la migracion 0007.")
    op.execute("DROP TABLE IF EXISTS game_round_actions CASCADE")
    op.execute("DROP TABLE IF EXISTS game_round_wagers CASCADE")
    op.execute("ALTER TABLE game_rounds DROP CONSTRAINT IF EXISTS ck_game_rounds_apostado")
    op.execute("ALTER TABLE game_rounds DROP CONSTRAINT IF EXISTS ck_game_rounds_neto")
    op.execute("ALTER TABLE game_rounds DROP COLUMN IF EXISTS wagered")
    op.execute(
        "ALTER TABLE game_rounds ADD CONSTRAINT ck_game_rounds_neto "
        "CHECK ((payout IS NULL) = (net IS NULL) AND (net IS NULL OR net = payout - bet)) NOT VALID"  # NOT VALID: en la base de pruebas pueden quedar rondas por pasos
    )
    m5 = _load("0005_motor_de_juegos.py")
    for fn in ("game_round_check", "ledger_game_link"):
        match = re.search(rf"CREATE FUNCTION public\.{fn}\(\).*?\n\$\$;", m5.FUNCTIONS, re.S)
        if match is None:
            raise RuntimeError(f"no se encontro {fn} en 0005")
        op.execute(match.group(0).replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
    op.execute("DROP FUNCTION IF EXISTS public.game_round_actions_guard()")
    op.execute("DROP FUNCTION IF EXISTS public.game_round_wagers_guard()")
    m6 = _load("0006_compromiso_de_semillas.py")
    for statement in _statements(m6.ROUNDS_GUARD):
        op.execute(statement)
