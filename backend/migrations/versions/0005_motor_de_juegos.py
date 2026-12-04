"""H3: motor central de juegos: versiones de juego INMUTABLES, catálogo, rondas con máquina de estados protegida por la
base de datos y vínculo obligatorio con el ledger.

Revision ID: 0005_motor_juegos
Revises: 0004_reglas_econ

Garantías que exige PostgreSQL (no solo Python):
- `game_versions` es inmutable (reglas y tabla de pagos publicadas no cambian: se publica una versión nueva).
- `game_rounds`: solo transiciones válidas; los datos de la apuesta y la versión usada no cambian nunca; el resultado,
  la evaluación y el pago se escriben UNA vez (al pasar a RUNNING) y jamás se modifican (ni por el dueño del esquema);
  los estados finales no cambian; no se borra ni se vacía.
- Cada ronda debe corresponder a movimientos REALES del ledger (reserva, liquidación con el premio exacto, reembolso) y,
  al revés, una reserva de juego solo puede cerrarse a través del motor (restricciones diferidas en ambos sentidos).
- `game_round_events` (append-only) lo escribe un disparador: la aplicación no puede omitir ni falsificar el historial.
"""

from alembic import op

revision = "0005_motor_juegos"
down_revision = "0004_reglas_econ"
branch_labels = None
depends_on = None

TABLES = """
CREATE TABLE game_versions (
    id uuid NOT NULL DEFAULT uuidv7(),
    game_id text NOT NULL,
    variant_id text NOT NULL,
    game_version text NOT NULL,
    rules_version text NOT NULL,
    paytable_version text NOT NULL,
    name text NOT NULL,
    min_bet bigint NOT NULL,
    max_bet bigint NOT NULL,
    instant boolean NOT NULL,
    spec jsonb NOT NULL,
    spec_hash bytea NOT NULL,
    published_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_game_versions PRIMARY KEY (id),
    CONSTRAINT uq_game_versions_version UNIQUE (game_id, variant_id, game_version, rules_version, paytable_version),
    CONSTRAINT uq_game_versions_spec_hash UNIQUE (spec_hash),
    CONSTRAINT ck_game_versions_limites CHECK (min_bet >= 1 AND max_bet >= min_bet),
    CONSTRAINT ck_game_versions_hash CHECK (octet_length(spec_hash) = 32)
);

CREATE TABLE game_catalog (
    game_id text NOT NULL,
    variant_id text NOT NULL,
    enabled boolean NOT NULL DEFAULT false,
    test_only boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_game_catalog PRIMARY KEY (game_id, variant_id)
);

CREATE TABLE game_rounds (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    game_version_id uuid NOT NULL,
    game_id text NOT NULL,
    variant_id text NOT NULL,
    rules_version text NOT NULL,
    paytable_version text NOT NULL,
    state text NOT NULL,
    bet bigint NOT NULL,
    params jsonb NOT NULL,
    idempotency_key text NOT NULL,
    request_fingerprint bytea NOT NULL,
    result jsonb,
    evaluation jsonb,
    payout bigint,
    net bigint,
    result_digest bytea,
    failure_reason text,
    created_at timestamptz NOT NULL DEFAULT now(),
    resolved_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    CONSTRAINT pk_game_rounds PRIMARY KEY (id),
    CONSTRAINT fk_game_rounds_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT fk_game_rounds_game_version_id_game_versions FOREIGN KEY (game_version_id) REFERENCES game_versions (id),
    CONSTRAINT uq_game_rounds_idempotencia UNIQUE (user_id, idempotency_key),
    CONSTRAINT ck_game_rounds_estado CHECK (state IN ('CREATED','VALIDATED','RESERVED','RUNNING','SETTLED','REFUNDED','FAILED')),
    CONSTRAINT ck_game_rounds_apuesta CHECK (bet > 0),
    CONSTRAINT ck_game_rounds_pago CHECK (payout IS NULL OR payout >= 0),
    CONSTRAINT ck_game_rounds_neto CHECK ((payout IS NULL) = (net IS NULL) AND (net IS NULL OR net = payout - bet)),
    CONSTRAINT ck_game_rounds_resultado CHECK ((result IS NULL) = (evaluation IS NULL) AND (result IS NULL) = (payout IS NULL)
        AND (result IS NULL) = (result_digest IS NULL)),
    CONSTRAINT ck_game_rounds_clave CHECK (char_length(idempotency_key) BETWEEN 8 AND 80),
    CONSTRAINT ck_game_rounds_fallo CHECK ((state = 'FAILED') = (failure_reason IS NOT NULL)),
    CONSTRAINT ck_game_rounds_cierre CHECK ((state IN ('SETTLED','REFUNDED','FAILED')) = (resolved_at IS NOT NULL)),
    CONSTRAINT ck_game_rounds_liquidada CHECK (state <> 'SETTLED' OR result IS NOT NULL)
);
CREATE INDEX ix_game_rounds_usuario_fecha ON game_rounds (user_id, created_at DESC, id DESC);
CREATE INDEX ix_game_rounds_abiertas ON game_rounds (created_at) WHERE state NOT IN ('SETTLED','REFUNDED','FAILED');

CREATE TABLE game_round_events (
    id bigint GENERATED ALWAYS AS IDENTITY,
    round_id uuid NOT NULL,
    from_state text,
    to_state text NOT NULL,
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_game_round_events PRIMARY KEY (id),
    CONSTRAINT fk_game_round_events_round_id_game_rounds FOREIGN KEY (round_id) REFERENCES game_rounds (id)
);
CREATE INDEX ix_game_round_events_ronda ON game_round_events (round_id, id);
"""

GRANTS = """
REVOKE ALL ON game_versions, game_catalog, game_rounds, game_round_events FROM PUBLIC, vc_app, vc_readonly;
GRANT SELECT, INSERT ON game_versions TO vc_app;
GRANT SELECT, INSERT ON game_catalog TO vc_app;
GRANT UPDATE (enabled, updated_at) ON game_catalog TO vc_app;
GRANT SELECT, INSERT ON game_rounds TO vc_app;
-- Solo lo que cambia durante la vida de una ronda; el resto es inmutable (y además lo exige el disparador).
GRANT UPDATE (state, result, evaluation, payout, net, result_digest, failure_reason, resolved_at, updated_at)
    ON game_rounds TO vc_app;
GRANT SELECT ON game_round_events TO vc_app;
GRANT SELECT ON game_versions, game_catalog, game_rounds, game_round_events TO vc_readonly;
GRANT INSERT ON game_round_events TO vc_ledger_definer;
"""

DEFINER_FUNCTIONS = """
GRANT CREATE ON SCHEMA public TO vc_ledger_definer;
SET LOCAL ROLE vc_ledger_definer;

CREATE FUNCTION public.game_round_log() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = ''
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO public.game_round_events (round_id, from_state, to_state) VALUES (NEW.id, NULL, NEW.state);
    ELSIF NEW.state IS DISTINCT FROM OLD.state THEN
        INSERT INTO public.game_round_events (round_id, from_state, to_state) VALUES (NEW.id, OLD.state, NEW.state);
    END IF;
    RETURN NULL;
END
$$;

REVOKE EXECUTE ON FUNCTION public.game_round_log() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION public.game_round_log() TO vc_migrator;
RESET ROLE;
REVOKE CREATE ON SCHEMA public FROM vc_ledger_definer;
"""

FUNCTIONS = """
CREATE FUNCTION public.game_rounds_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
       OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'game_rounds: la apuesta, la version del juego y la identidad de la ronda son inmutables' USING ERRCODE = '42501';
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
           OR NEW.result_digest IS DISTINCT FROM OLD.result_digest THEN
            RAISE EXCEPTION 'game_rounds: el resultado de una ronda no se modifica' USING ERRCODE = '42501';
        END IF;
    ELSIF NEW.result IS NOT NULL AND NOT (OLD.state = 'RESERVED' AND NEW.state = 'RUNNING') THEN
        RAISE EXCEPTION 'game_rounds: el resultado solo se registra al pasar de RESERVED a RUNNING' USING ERRCODE = '23514';
    END IF;
    IF NEW.state = 'RUNNING' AND NEW.result IS NULL THEN
        RAISE EXCEPTION 'game_rounds: RUNNING exige resultado, evaluacion y pago' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE FUNCTION public.game_round_check() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r record;
    placed bigint;
    placed_n integer;
    closing_type text;
    closing_id uuid;
    paid bigint;
BEGIN
    SELECT * INTO r FROM public.game_rounds WHERE id = NEW.id;   -- estado FINAL de la transaccion, no la imagen del evento
    IF r.state IN ('CREATED','VALIDATED') THEN
        RETURN NULL;
    END IF;
    SELECT COALESCE(sum(e.amount), 0), count(DISTINCT t.id) INTO placed, placed_n
      FROM public.ledger_transactions t
      JOIN public.ledger_entries e ON e.tx_id = t.id
      JOIN public.ledger_accounts a ON a.id = e.account_id AND a.kind = 'player_reserved'
     WHERE t.type = 'bet_place' AND t.reservation_id = r.id AND t.stream_id = r.user_id;
    SELECT t.type, t.id INTO closing_type, closing_id
      FROM public.ledger_transactions t WHERE t.reservation_id = r.id AND t.type IN ('bet_settle','refund');
    IF placed_n = 0 THEN
        IF r.state = 'FAILED' AND closing_id IS NULL THEN
            RETURN NULL;  -- fallo ANTES de reservar: nunca hubo créditos comprometidos
        END IF;
        RAISE EXCEPTION 'game_rounds: la ronda % no tiene reserva en el ledger', r.id USING ERRCODE = '23514';
    END IF;
    IF placed <> r.bet THEN
        RAISE EXCEPTION 'game_rounds: el importe reservado (%) no coincide con la apuesta (%)', placed, r.bet USING ERRCODE = '23514';
    END IF;
    IF r.state IN ('RESERVED','RUNNING') THEN
        IF closing_id IS NOT NULL THEN
            RAISE EXCEPTION 'game_rounds: la reserva ya esta cerrada en el ledger pero la ronda sigue abierta' USING ERRCODE = '23514';
        END IF;
    ELSIF r.state = 'SETTLED' THEN
        IF closing_type IS DISTINCT FROM 'bet_settle' THEN
            RAISE EXCEPTION 'game_rounds: una ronda liquidada exige su liquidacion en el ledger' USING ERRCODE = '23514';
        END IF;
        SELECT COALESCE(sum(e.amount) FILTER (WHERE a.kind IN ('player_available','player_surplus')), 0) INTO paid
          FROM public.ledger_entries e JOIN public.ledger_accounts a ON a.id = e.account_id WHERE e.tx_id = closing_id;
        IF paid <> r.payout THEN
            RAISE EXCEPTION 'game_rounds: el premio acreditado (%) no coincide con el pago de la ronda (%)', paid, r.payout USING ERRCODE = '23514';
        END IF;
    ELSE
        IF closing_type IS DISTINCT FROM 'refund' THEN
            RAISE EXCEPTION 'game_rounds: una ronda reembolsada o fallida exige su reembolso en el ledger' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NULL;
END
$$;

CREATE FUNCTION public.ledger_game_link() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r record;
BEGIN
    SELECT * INTO r FROM public.game_rounds WHERE id = NEW.reservation_id;
    IF NOT FOUND THEN
        RETURN NULL;  -- una reserva que no es de un juego (p. ej. pruebas de la billetera)
    END IF;
    IF r.user_id <> NEW.stream_id THEN
        RAISE EXCEPTION 'game_rounds: la reserva pertenece a otro jugador' USING ERRCODE = '23514';
    END IF;
    IF NEW.type = 'bet_place' THEN
        IF r.state IN ('CREATED','VALIDATED') THEN
            RAISE EXCEPTION 'game_rounds: la ronda debe reflejar la reserva' USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.type = 'bet_settle' THEN
        IF r.state <> 'SETTLED' THEN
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

TRIGGERS = """
CREATE TRIGGER game_versions_inmutable BEFORE UPDATE OR DELETE ON game_versions
    FOR EACH ROW EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER game_versions_sin_truncate BEFORE TRUNCATE ON game_versions
    FOR EACH STATEMENT EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER game_round_events_inmutable BEFORE UPDATE OR DELETE ON game_round_events
    FOR EACH ROW EXECUTE FUNCTION public.ledger_inmutable();
CREATE TRIGGER game_round_events_sin_truncate BEFORE TRUNCATE ON game_round_events
    FOR EACH STATEMENT EXECUTE FUNCTION public.ledger_inmutable();

CREATE TRIGGER game_rounds_guard BEFORE UPDATE OR DELETE ON game_rounds
    FOR EACH ROW EXECUTE FUNCTION public.game_rounds_guard();
CREATE TRIGGER game_rounds_sin_truncate BEFORE TRUNCATE ON game_rounds
    FOR EACH STATEMENT EXECUTE FUNCTION public.game_rounds_guard();
CREATE TRIGGER game_rounds_log AFTER INSERT OR UPDATE ON game_rounds
    FOR EACH ROW EXECUTE FUNCTION public.game_round_log();
CREATE CONSTRAINT TRIGGER game_rounds_ledger_check AFTER INSERT OR UPDATE ON game_rounds
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION public.game_round_check();
CREATE CONSTRAINT TRIGGER ledger_game_link AFTER INSERT ON ledger_transactions
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
    WHEN (NEW.type IN ('bet_place','bet_settle','refund'))
    EXECUTE FUNCTION public.ledger_game_link();

REVOKE EXECUTE ON FUNCTION public.game_rounds_guard(), public.game_round_check(), public.ledger_game_link() FROM PUBLIC;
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
    for block in (TABLES, GRANTS, DEFINER_FUNCTIONS, FUNCTIONS, TRIGGERS):
        for statement in _statements(block):
            op.execute(statement)


def downgrade() -> None:
    from sqlalchemy import text

    conn = op.get_bind()
    used = conn.execute(text("SELECT count(*) FROM game_rounds")).scalar() or 0
    db = str(conn.execute(text("SELECT current_database()")).scalar())
    if used and not db.endswith("_test"):
        raise RuntimeError(
            f"Hay {used} rondas de juego registradas: no se puede revertir la migracion 0005 (historial inmutable)."
        )
    op.execute("DROP TRIGGER IF EXISTS ledger_game_link ON ledger_transactions")
    op.execute("DROP TABLE IF EXISTS game_round_events CASCADE")
    op.execute("DROP TABLE IF EXISTS game_rounds CASCADE")
    op.execute("DROP TABLE IF EXISTS game_catalog CASCADE")
    op.execute("DROP TABLE IF EXISTS game_versions CASCADE")
    op.execute("SET LOCAL ROLE vc_ledger_definer")
    op.execute("DROP FUNCTION IF EXISTS public.game_round_log()")
    op.execute("RESET ROLE")
    for fn in ("game_rounds_guard()", "game_round_check()", "ledger_game_link()"):
        op.execute(f"DROP FUNCTION IF EXISTS public.{fn}")
