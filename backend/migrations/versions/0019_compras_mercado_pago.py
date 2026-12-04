"""Compra de fichas con Mercado Pago (Checkout Pro). SOLO entra dinero: no hay retiros ni canje por dinero (ADR-0014).

Revision ID: 0019_compras_mercado_pago
Revises: 0018_ganador_y_goles

* Tabla `chip_purchases`: cada compra (pesos, fichas, estado pendiente/acreditada/rechazada/devuelta, id del pago de
  Mercado Pago ÚNICO). Un disparador impide cambiar importe, fichas, jugador o clave y limita las transiciones.
* Dos tipos nuevos del ledger:
    - `chip_purchase`: solo existe si la compra está ACREDITADA, es del mismo jugador y por sus fichas exactas
      (issuance -> disponible/excedente, igual que `deposit`).
    - `chip_purchase_refund`: devolución o contracargo. Solo si la compra está DEVUELTA; retira exactamente
      `chips_removed` (disponible/excedente -> issuance). Nunca deja saldos negativos.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

from alembic import op
from sqlalchemy import text

revision = "0019_compras_mercado_pago"
down_revision = "0018_ganador_y_goles"
branch_labels = None
depends_on = None

TYPES_OLD = (
    "'signup_grant','daily_bonus','recovery_topup','bet_place','bet_settle','refund','surplus_release','admin_adjust',"
    "'reversal','deposit'"
)
TYPES_NEW = TYPES_OLD + ",'chip_purchase','chip_purchase_refund'"

BRANCH = """
    ELSIF h.type = 'chip_purchase' THEN
        SELECT c.chips INTO x FROM public.chip_purchases c
         WHERE c.ledger_key = h.idempotency_key AND c.user_id = h.stream_id AND c.status = 'acreditada';
        IF x IS NULL THEN
            RAISE EXCEPTION 'ledger: compra de fichas sin pago acreditado para esta clave' USING ERRCODE = '23514';
        END IF;
        IF NOT (n BETWEEN 2 AND 3 AND di = -x AND da >= 0 AND ds >= 0 AND da + ds = x AND dr = 0 AND dh = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para chip_purchase' USING ERRCODE = '23514';
        END IF;
        hol := 1000000 - (h.after_available - da + h.after_reserved);
        IF da <> LEAST(x, GREATEST(hol, 0)) THEN
            RAISE EXCEPTION 'ledger: la compra debe llenar primero el disponible hasta la holgura' USING ERRCODE = '23514';
        END IF;
    ELSIF h.type = 'chip_purchase_refund' THEN
        SELECT c.chips_removed INTO x FROM public.chip_purchases c
         WHERE 'refund:' || c.ledger_key = h.idempotency_key AND c.user_id = h.stream_id AND c.status = 'devuelta';
        IF x IS NULL OR x <= 0 THEN
            RAISE EXCEPTION 'ledger: retiro de fichas sin compra devuelta para esta clave' USING ERRCODE = '23514';
        END IF;
        IF NOT (n BETWEEN 2 AND 3 AND di = x AND da <= 0 AND ds <= 0 AND da + ds = -x AND dr = 0 AND dh = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para chip_purchase_refund' USING ERRCODE = '23514';
        END IF;
"""

TABLE = """
CREATE TABLE chip_purchases (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users (id),
    amount_mxn integer NOT NULL,
    chips bigint NOT NULL,
    status text NOT NULL DEFAULT 'pendiente',
    test_mode boolean NOT NULL,
    mp_payment_id text,
    chips_removed bigint NOT NULL DEFAULT 0,
    ledger_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    credited_at timestamptz,
    CONSTRAINT ck_chip_purchases_importe CHECK (amount_mxn BETWEEN 1 AND 100000),
    CONSTRAINT ck_chip_purchases_fichas CHECK (chips > 0),
    CONSTRAINT ck_chip_purchases_estado CHECK (status IN ('pendiente','acreditada','rechazada','devuelta')),
    CONSTRAINT ck_chip_purchases_pago CHECK ((status IN ('acreditada','devuelta')) = (mp_payment_id IS NOT NULL)),
    CONSTRAINT ck_chip_purchases_pago_formato CHECK (mp_payment_id IS NULL OR mp_payment_id ~ '^[0-9]{1,30}$'),
    CONSTRAINT ck_chip_purchases_acreditada CHECK ((status IN ('acreditada','devuelta')) = (credited_at IS NOT NULL)),
    CONSTRAINT ck_chip_purchases_retiro CHECK (chips_removed BETWEEN 0 AND chips AND (status = 'devuelta' OR chips_removed = 0)),
    CONSTRAINT ck_chip_purchases_clave CHECK (ledger_key = 'purchase:' || id::text),
    CONSTRAINT uq_chip_purchases_pago UNIQUE (mp_payment_id),
    CONSTRAINT uq_chip_purchases_clave UNIQUE (ledger_key)
);
CREATE INDEX ix_chip_purchases_usuario ON chip_purchases (user_id, created_at DESC);

CREATE FUNCTION chip_purchases_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.id <> OLD.id OR NEW.user_id <> OLD.user_id OR NEW.amount_mxn <> OLD.amount_mxn OR NEW.chips <> OLD.chips
       OR NEW.ledger_key <> OLD.ledger_key OR NEW.created_at <> OLD.created_at OR NEW.test_mode <> OLD.test_mode THEN
        RAISE EXCEPTION 'chip_purchases: importe, fichas, jugador y clave son inmutables' USING ERRCODE = '23514';
    END IF;
    IF OLD.mp_payment_id IS NOT NULL AND NEW.mp_payment_id IS DISTINCT FROM OLD.mp_payment_id THEN
        RAISE EXCEPTION 'chip_purchases: el pago acreditado no se cambia' USING ERRCODE = '23514';
    END IF;
    -- pendiente -> acreditada | rechazada; rechazada -> acreditada (otro intento de pago aprobado); acreditada -> devuelta
    IF NEW.status <> OLD.status AND NOT (
           (OLD.status = 'pendiente' AND NEW.status IN ('acreditada','rechazada'))
        OR (OLD.status = 'rechazada' AND NEW.status = 'acreditada')
        OR (OLD.status = 'acreditada' AND NEW.status = 'devuelta')) THEN
        RAISE EXCEPTION 'chip_purchases: transicion % -> % no permitida', OLD.status, NEW.status USING ERRCODE = '23514';
    END IF;
    IF OLD.status = 'devuelta' AND NEW.chips_removed <> OLD.chips_removed THEN
        RAISE EXCEPTION 'chip_purchases: una compra devuelta ya no cambia' USING ERRCODE = '23514';
    END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END
$$;
CREATE TRIGGER chip_purchases_guard BEFORE UPDATE ON chip_purchases FOR EACH ROW EXECUTE FUNCTION chip_purchases_guard();

CREATE FUNCTION chip_purchases_guard_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'chip_purchases: las compras no se borran (historial)' USING ERRCODE = '23514';
END
$$;
CREATE TRIGGER chip_purchases_no_delete BEFORE DELETE ON chip_purchases FOR EACH ROW EXECUTE FUNCTION chip_purchases_guard_delete();

REVOKE ALL ON chip_purchases FROM PUBLIC;
GRANT SELECT, INSERT ON chip_purchases TO vc_app;
GRANT UPDATE (status, mp_payment_id, chips_removed, credited_at, updated_at) ON chip_purchases TO vc_app;
GRANT SELECT ON chip_purchases TO vc_readonly;
"""


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"mig_{name}_0019", Path(__file__).with_name(name))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"no se pudo cargar la migracion {name}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _grammar_v3() -> str:
    return str(_load("0017_depositos_de_prueba.py")._grammar_v3())


def _grammar_v4() -> str:
    v3 = _grammar_v3()
    anchor = "\n    ELSIF h.type = 'bet_place' THEN"
    if v3.count(anchor) != 1:
        raise RuntimeError("no se encontro el punto de insercion en ledger_grammar")
    return v3.replace(anchor, BRANCH.rstrip("\n") + anchor, 1)


def _statements(sql: str) -> list[str]:
    return list(_load("0004_reglas_economicas.py")._statements(sql))


def upgrade() -> None:
    op.execute("ALTER TABLE ledger_transactions DROP CONSTRAINT ck_ledger_transactions_tipo")
    op.execute(
        f"ALTER TABLE ledger_transactions ADD CONSTRAINT ck_ledger_transactions_tipo CHECK (type IN ({TYPES_NEW}))"
    )
    for statement in _statements(TABLE):
        op.execute(statement)
    for statement in _statements(_grammar_v4()):
        op.execute(statement)


def downgrade() -> None:
    """Con asientos de compras solo se permite en la base de PRUEBAS (el ledger es inmutable; como en 0017)."""
    conn = op.get_bind()
    used = (
        conn.execute(
            text("SELECT count(*) FROM ledger_transactions WHERE type IN ('chip_purchase','chip_purchase_refund')")
        ).scalar()
        or 0
    )
    db = str(conn.execute(text("SELECT current_database()")).scalar())
    if used and not db.endswith("_test"):
        raise RuntimeError(
            f"El ledger contiene {used} asientos de compras: no se puede revertir la migracion 0019. "
            "Restaura desde un respaldo si de verdad lo necesitas."
        )
    for statement in _statements(_grammar_v3()):
        op.execute(statement)
    op.execute("ALTER TABLE ledger_transactions DROP CONSTRAINT ck_ledger_transactions_tipo")
    op.execute(
        f"ALTER TABLE ledger_transactions ADD CONSTRAINT ck_ledger_transactions_tipo CHECK (type IN ({TYPES_OLD}))"
        + (" NOT VALID" if used else "")
    )
    op.execute("DROP TABLE chip_purchases")
    op.execute("DROP FUNCTION chip_purchases_guard()")
    op.execute("DROP FUNCTION chip_purchases_guard_delete()")
