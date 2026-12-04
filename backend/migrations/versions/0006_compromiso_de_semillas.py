"""H3 (cierre): D-06 · compromiso criptográfico (commit-reveal) con semilla generada SOLO por el servidor.

Revision ID: 0006_compromiso_semillas
Revises: 0005_motor_juegos

- `fairness_seeds`: una semilla ACTIVA por jugador (parcial único). Guarda el COMPROMISO SHA-256 (público), la semilla
  CIFRADA con AES-256-GCM mientras está activa (la clave no está en la base de datos) y, al revelarla, la semilla en claro.
  PostgreSQL exige: el compromiso y la identidad no cambian; solo existe la transición ACTIVE -> REVEALED (una vez);
  SHA-256(semilla revelada) = compromiso; no se revela una semilla con rondas abiertas; el contador `next_nonce` solo sube;
  una semilla revelada no se modifica; no se borra ni se vacía.
- `game_rounds` gana `fairness_seed_id`, `nonce` (inmutables) y `rng_trace` (extracciones del RNG, escritas UNA vez junto al
  resultado). La ronda solo puede pasar a RUNNING si su semilla sigue ACTIVA.
"""

import re
from importlib import util
from pathlib import Path

from alembic import op

revision = "0006_compromiso_semillas"
down_revision = "0005_motor_juegos"
branch_labels = None
depends_on = None

TABLES = """
CREATE TABLE fairness_seeds (
    id uuid NOT NULL,
    user_id uuid NOT NULL,
    seed_index integer NOT NULL,
    state text NOT NULL DEFAULT 'ACTIVE',
    commitment bytea NOT NULL,
    seed_sealed bytea,
    revealed_seed bytea,
    next_nonce bigint NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    revealed_at timestamptz,
    CONSTRAINT pk_fairness_seeds PRIMARY KEY (id),
    CONSTRAINT fk_fairness_seeds_user_id_users FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE RESTRICT,
    CONSTRAINT uq_fairness_seeds_indice UNIQUE (user_id, seed_index),
    CONSTRAINT uq_fairness_seeds_compromiso UNIQUE (commitment),
    CONSTRAINT ck_fairness_seeds_indice CHECK (seed_index >= 1),
    CONSTRAINT ck_fairness_seeds_nonce CHECK (next_nonce >= 0),
    CONSTRAINT ck_fairness_seeds_compromiso CHECK (octet_length(commitment) = 32),
    CONSTRAINT ck_fairness_seeds_estado CHECK (
        (state = 'ACTIVE' AND seed_sealed IS NOT NULL AND revealed_seed IS NULL AND revealed_at IS NULL)
        OR (state = 'REVEALED' AND seed_sealed IS NULL AND revealed_at IS NOT NULL
            AND octet_length(revealed_seed) = 32 AND sha256(revealed_seed) = commitment))
);
CREATE UNIQUE INDEX uq_fairness_seeds_una_activa ON fairness_seeds (user_id) WHERE state = 'ACTIVE';

ALTER TABLE game_rounds ADD COLUMN fairness_seed_id uuid;
ALTER TABLE game_rounds ADD COLUMN nonce bigint;
ALTER TABLE game_rounds ADD COLUMN rng_trace jsonb;
ALTER TABLE game_rounds ADD CONSTRAINT fk_game_rounds_fairness_seed_id_fairness_seeds
    FOREIGN KEY (fairness_seed_id) REFERENCES fairness_seeds (id);
ALTER TABLE game_rounds ADD CONSTRAINT uq_game_rounds_semilla_nonce UNIQUE (fairness_seed_id, nonce);
ALTER TABLE game_rounds ADD CONSTRAINT ck_game_rounds_equidad CHECK ((fairness_seed_id IS NULL) = (nonce IS NULL) AND (nonce IS NULL OR nonce >= 0));
ALTER TABLE game_rounds ADD CONSTRAINT ck_game_rounds_traza CHECK (rng_trace IS NULL OR (result IS NOT NULL AND fairness_seed_id IS NOT NULL));
"""

GRANTS = """
GRANT SELECT, INSERT ON fairness_seeds TO vc_app;
GRANT UPDATE (state, seed_sealed, revealed_seed, next_nonce, revealed_at) ON fairness_seeds TO vc_app;
REVOKE ALL ON fairness_seeds FROM vc_readonly;
GRANT SELECT (id, user_id, seed_index, state, commitment, revealed_seed, next_nonce, created_at, revealed_at)
    ON fairness_seeds TO vc_readonly;
GRANT UPDATE (rng_trace) ON game_rounds TO vc_app;
"""

SEEDS_GUARD = """
CREATE FUNCTION public.fairness_seeds_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP <> 'UPDATE' THEN
        RAISE EXCEPTION 'fairness_seeds: las semillas no se borran ni se vacian (%)', TG_OP USING ERRCODE = '42501';
    END IF;
    IF OLD.state = 'REVEALED' THEN
        RAISE EXCEPTION 'fairness_seeds: una semilla revelada no se modifica' USING ERRCODE = '42501';
    END IF;
    IF NEW.id <> OLD.id OR NEW.user_id <> OLD.user_id OR NEW.seed_index <> OLD.seed_index
       OR NEW.commitment <> OLD.commitment OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'fairness_seeds: el compromiso y la identidad de la semilla son inmutables' USING ERRCODE = '42501';
    END IF;
    IF NEW.state = 'ACTIVE' THEN
        IF NEW.next_nonce < OLD.next_nonce OR NEW.seed_sealed IS DISTINCT FROM OLD.seed_sealed THEN
            RAISE EXCEPTION 'fairness_seeds: el contador solo avanza y la semilla cifrada no cambia' USING ERRCODE = '42501';
        END IF;
    ELSIF NEW.state = 'REVEALED' THEN
        IF NEW.next_nonce <> OLD.next_nonce THEN
            RAISE EXCEPTION 'fairness_seeds: al revelar no cambia el contador' USING ERRCODE = '23514';
        END IF;
        IF EXISTS (SELECT 1 FROM public.game_rounds g WHERE g.fairness_seed_id = OLD.id
                    AND g.state NOT IN ('SETTLED','REFUNDED','FAILED')) THEN
            RAISE EXCEPTION 'fairness_seeds: no se revela una semilla con rondas abiertas' USING ERRCODE = '23514';
        END IF;
    ELSE
        RAISE EXCEPTION 'fairness_seeds: estado invalido' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER fairness_seeds_guard BEFORE UPDATE OR DELETE ON fairness_seeds
    FOR EACH ROW EXECUTE FUNCTION public.fairness_seeds_guard();
CREATE TRIGGER fairness_seeds_sin_truncate BEFORE TRUNCATE ON fairness_seeds
    FOR EACH STATEMENT EXECUTE FUNCTION public.fairness_seeds_guard();
REVOKE EXECUTE ON FUNCTION public.fairness_seeds_guard() FROM PUBLIC;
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
           OR NEW.result_digest IS DISTINCT FROM OLD.result_digest OR NEW.rng_trace IS DISTINCT FROM OLD.rng_trace THEN
            RAISE EXCEPTION 'game_rounds: el resultado de una ronda no se modifica' USING ERRCODE = '42501';
        END IF;
    ELSIF NEW.result IS NOT NULL AND NOT (OLD.state = 'RESERVED' AND NEW.state = 'RUNNING') THEN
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
    for block in (TABLES, GRANTS, SEEDS_GUARD, ROUNDS_GUARD):
        for statement in _statements(block):
            op.execute(statement)


def _guard_of_0005() -> str:
    path = Path(__file__).with_name("0005_motor_de_juegos.py")
    spec = util.spec_from_file_location("m0005", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("no se pudo cargar la migracion 0005")
    module = util.module_from_spec(spec)
    spec.loader.exec_module(module)
    match = re.search(r"CREATE FUNCTION public\.game_rounds_guard\(\).*?\n\$\$;", module.FUNCTIONS, re.S)
    if match is None:
        raise RuntimeError("no se encontro game_rounds_guard en 0005")
    return match.group(0).replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)


def downgrade() -> None:
    from sqlalchemy import text

    conn = op.get_bind()
    used = conn.execute(text("SELECT count(*) FROM fairness_seeds")).scalar() or 0
    db = str(conn.execute(text("SELECT current_database()")).scalar())
    if used and not db.endswith("_test"):
        raise RuntimeError(
            f"Hay {used} semillas comprometidas: no se puede revertir la migracion 0006 (historial inmutable)."
        )
    op.execute("ALTER TABLE game_rounds DISABLE TRIGGER USER")
    op.execute("ALTER TABLE game_rounds DROP CONSTRAINT IF EXISTS ck_game_rounds_traza")
    op.execute("ALTER TABLE game_rounds DROP CONSTRAINT IF EXISTS ck_game_rounds_equidad")
    op.execute("ALTER TABLE game_rounds DROP CONSTRAINT IF EXISTS uq_game_rounds_semilla_nonce")
    op.execute("ALTER TABLE game_rounds DROP CONSTRAINT IF EXISTS fk_game_rounds_fairness_seed_id_fairness_seeds")
    op.execute("ALTER TABLE game_rounds DROP COLUMN IF EXISTS rng_trace")
    op.execute("ALTER TABLE game_rounds DROP COLUMN IF EXISTS nonce")
    op.execute("ALTER TABLE game_rounds DROP COLUMN IF EXISTS fairness_seed_id")
    op.execute("ALTER TABLE game_rounds ENABLE TRIGGER USER")
    op.execute("DROP TABLE IF EXISTS fairness_seeds CASCADE")
    op.execute("DROP FUNCTION IF EXISTS public.fairness_seeds_guard()")
    op.execute(_guard_of_0005())
