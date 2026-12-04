"""Depósitos de PRUEBA con Stripe en modo prueba (no se mueve dinero real; ADR-0012).

Revision ID: 0017_depositos_de_prueba
Revises: 0016_lineas_de_goles

* Tabla `payment_deposits`: cada intento de depósito (importe en pesos, créditos = pesos, sesión de Stripe, estado).
  La base exige los límites (10 a 5,000 MXN), que los créditos sean 1:1, que `paid_at` exista solo si está pagado y
  que un depósito pagado ya no cambie (disparador). `vc_app` solo puede actualizar estado, sesión y fecha de pago.
* Nuevo tipo de transacción del ledger `deposit`. `ledger_grammar` exige que su asiento corresponda a un depósito
  PAGADO del mismo jugador (por `ledger_key` = clave de idempotencia), por su importe exacto, solo contra `issuance`,
  y que llene primero el disponible hasta la holgura (lo demás al excedente). Sin depósito pagado no hay asiento.
* No modifica ninguna fila existente.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

from alembic import op
from sqlalchemy import text

revision = "0017_depositos_de_prueba"
down_revision = "0016_lineas_de_goles"
branch_labels = None
depends_on = None

TYPES_OLD = (
    "'signup_grant','daily_bonus','recovery_topup','bet_place','bet_settle','refund','surplus_release','admin_adjust',"
    "'reversal'"
)
TYPES_NEW = TYPES_OLD + ",'deposit'"

DEPOSIT_BRANCH = """
    ELSIF h.type = 'deposit' THEN
        SELECT d.credits INTO x FROM public.payment_deposits d
         WHERE d.ledger_key = h.idempotency_key AND d.user_id = h.stream_id AND d.status = 'paid';
        IF x IS NULL THEN
            RAISE EXCEPTION 'ledger: deposito sin pago confirmado para esta clave' USING ERRCODE = '23514';
        END IF;
        IF NOT (n BETWEEN 2 AND 3 AND di = -x AND da >= 0 AND ds >= 0 AND da + ds = x AND dr = 0 AND dh = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para deposit (issuance -% / disponible + excedente +%)', x, x USING ERRCODE = '23514';
        END IF;
        hol := 1000000 - (h.after_available - da + h.after_reserved);
        IF da <> LEAST(x, GREATEST(hol, 0)) THEN
            RAISE EXCEPTION 'ledger: el deposito debe llenar primero el disponible hasta la holgura' USING ERRCODE = '23514';
        END IF;
"""

TABLE = """
CREATE TABLE payment_deposits (
    id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES users (id),
    amount_mxn integer NOT NULL,
    credits bigint NOT NULL,
    status text NOT NULL,
    checkout_session_id text,
    ledger_key text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    paid_at timestamptz,
    CONSTRAINT ck_payment_deposits_importe CHECK (amount_mxn BETWEEN 10 AND 5000),
    CONSTRAINT ck_payment_deposits_creditos CHECK (credits = amount_mxn),
    CONSTRAINT ck_payment_deposits_estado CHECK (status IN ('created','open','paid','expired','failed')),
    CONSTRAINT ck_payment_deposits_pagado CHECK ((status = 'paid') = (paid_at IS NOT NULL)),
    CONSTRAINT ck_payment_deposits_sesion CHECK (checkout_session_id IS NULL OR checkout_session_id ~ '^cs_test_[A-Za-z0-9]{10,200}$'),
    CONSTRAINT ck_payment_deposits_abierto CHECK (status IN ('created','failed') OR checkout_session_id IS NOT NULL),
    CONSTRAINT ck_payment_deposits_clave CHECK (ledger_key = 'deposit:' || id::text),
    CONSTRAINT uq_payment_deposits_sesion UNIQUE (checkout_session_id),
    CONSTRAINT uq_payment_deposits_clave UNIQUE (ledger_key)
);
CREATE INDEX ix_payment_deposits_usuario ON payment_deposits (user_id, created_at DESC);

CREATE FUNCTION payment_deposits_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status IN ('paid','expired','failed') THEN
        RAISE EXCEPTION 'payment_deposits: un deposito % ya no cambia', OLD.status USING ERRCODE = '23514';
    END IF;
    IF NEW.id <> OLD.id OR NEW.user_id <> OLD.user_id OR NEW.amount_mxn <> OLD.amount_mxn
       OR NEW.credits <> OLD.credits OR NEW.ledger_key <> OLD.ledger_key OR NEW.created_at <> OLD.created_at THEN
        RAISE EXCEPTION 'payment_deposits: importe, jugador y clave son inmutables' USING ERRCODE = '23514';
    END IF;
    IF OLD.checkout_session_id IS NOT NULL AND NEW.checkout_session_id IS DISTINCT FROM OLD.checkout_session_id THEN
        RAISE EXCEPTION 'payment_deposits: la sesion de pago no se cambia' USING ERRCODE = '23514';
    END IF;
    IF NEW.status = 'paid' AND OLD.status <> 'open' THEN
        RAISE EXCEPTION 'payment_deposits: solo un deposito abierto se puede pagar' USING ERRCODE = '23514';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER payment_deposits_guard BEFORE UPDATE ON payment_deposits FOR EACH ROW EXECUTE FUNCTION payment_deposits_guard();
CREATE TRIGGER payment_deposits_no_delete BEFORE DELETE ON payment_deposits FOR EACH ROW EXECUTE FUNCTION payment_deposits_guard_delete();

REVOKE ALL ON payment_deposits FROM PUBLIC;
GRANT SELECT, INSERT ON payment_deposits TO vc_app;
GRANT UPDATE (status, checkout_session_id, paid_at) ON payment_deposits TO vc_app;
GRANT SELECT ON payment_deposits TO vc_readonly;
"""

DELETE_GUARD = """
CREATE FUNCTION payment_deposits_guard_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'payment_deposits: los depositos no se borran (historial)' USING ERRCODE = '23514';
END
$$;
"""


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"mig_{name}_0017", Path(__file__).with_name(name))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"no se pudo cargar la migracion {name}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _grammar_v2() -> str:
    return str(_load("0004_reglas_economicas.py").GRAMMAR_V2)


def _grammar_v3() -> str:
    v2 = _grammar_v2()
    anchor = "\n    ELSIF h.type = 'bet_place' THEN"
    if v2.count(anchor) != 1:
        raise RuntimeError("no se encontro el punto de insercion en ledger_grammar")
    return v2.replace(anchor, DEPOSIT_BRANCH.rstrip("\n") + anchor, 1)


def _statements(sql: str) -> list[str]:
    return list(_load("0004_reglas_economicas.py")._statements(sql))


def upgrade() -> None:
    op.execute("ALTER TABLE ledger_transactions DROP CONSTRAINT ck_ledger_transactions_tipo")
    op.execute(
        f"ALTER TABLE ledger_transactions ADD CONSTRAINT ck_ledger_transactions_tipo CHECK (type IN ({TYPES_NEW}))"
    )
    for statement in _statements(DELETE_GUARD + TABLE):
        op.execute(statement)
    for statement in _statements(_grammar_v3()):
        op.execute(statement)


def downgrade() -> None:
    """Con asientos `deposit` solo se permite en la base de PRUEBAS (el ledger es inmutable; como en 0003)."""
    conn = op.get_bind()
    used = conn.execute(text("SELECT count(*) FROM ledger_transactions WHERE type = 'deposit'")).scalar() or 0
    db = str(conn.execute(text("SELECT current_database()")).scalar())
    if used and not db.endswith("_test"):
        raise RuntimeError(
            f"El ledger contiene {used} depositos: no se puede revertir la migracion 0017 (los movimientos son "
            "inmutables). Restaura desde un respaldo si de verdad lo necesitas."
        )
    for statement in _statements(_grammar_v2()):
        op.execute(statement)
    op.execute("ALTER TABLE ledger_transactions DROP CONSTRAINT ck_ledger_transactions_tipo")
    op.execute(
        f"ALTER TABLE ledger_transactions ADD CONSTRAINT ck_ledger_transactions_tipo CHECK (type IN ({TYPES_OLD}))"
        + (" NOT VALID" if used else "")  # solo en pruebas: 0003 borra luego todo el ledger
    )
    op.execute("DROP TABLE payment_deposits")
    op.execute("DROP FUNCTION payment_deposits_guard()")
    op.execute("DROP FUNCTION payment_deposits_guard_delete()")
