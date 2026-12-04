"""H2: reglas económicas con tiempo (bono diario, recarga) también en la base de datos (defensa en profundidad).

Revision ID: 0004_reglas_econ
Revises: 0003_ledger_base

La aplicación decide con los saldos bloqueados; PostgreSQL vuelve a exigir, al confirmar, que:
- la fecha de la transacción es la del servidor (no se puede falsear para saltarse un enfriamiento),
- el bono diario respeta las 24 h desde el último cobro,
- la recarga solo ocurre con A+R+S = 0 (y por tanto sin reservas abiertas), respeta las 12 h y tres por 7 días móviles.
Solo sustituye la función de validación `ledger_grammar` (misma firma y permisos). No cambia tablas ni datos.
"""

import importlib.util
from pathlib import Path

from alembic import op

revision = "0004_reglas_econ"
down_revision = "0003_ledger_base"
branch_labels = None
depends_on = None

GRAMMAR_V2 = """
CREATE OR REPLACE FUNCTION public.ledger_grammar(p_tx uuid) RETURNS void LANGUAGE plpgsql AS $$
DECLARE
    h record;
    da bigint; dr bigint; ds bigint; dh bigint; di bigint; n integer; neg_as integer;
    x bigint; p bigint; hol bigint; s_before bigint; h_before bigint;
    ot text; os uuid;
BEGIN
    SELECT * INTO h FROM public.ledger_transactions WHERE id = p_tx;
    -- La hora de la transaccion es la del servidor: ni del futuro ni muy antigua (no se falsean enfriamientos).
    IF h.created_at > clock_timestamp() + interval '5 seconds' OR h.created_at < clock_timestamp() - interval '10 minutes' THEN
        RAISE EXCEPTION 'ledger: la fecha de la transaccion no corresponde a la del servidor' USING ERRCODE = '23514';
    END IF;
    SELECT COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_available'), 0),
           COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_reserved'), 0),
           COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_surplus'), 0),
           COALESCE(sum(e.amount) FILTER (WHERE a.kind IN ('house','bot_house')), 0),
           COALESCE(sum(e.amount) FILTER (WHERE a.kind IN ('issuance','bot_issuance')), 0),
           count(*),
           count(*) FILTER (WHERE a.kind IN ('player_available','player_surplus') AND e.amount < 0)
      INTO da, dr, ds, dh, di, n, neg_as
      FROM public.ledger_entries e JOIN public.ledger_accounts a ON a.id = e.account_id
     WHERE e.tx_id = p_tx;

    IF h.type IN ('signup_grant','daily_bonus','recovery_topup') THEN
        x := CASE h.type WHEN 'signup_grant' THEN 10000 WHEN 'daily_bonus' THEN 1000 ELSE 5000 END;
        IF NOT (n = 2 AND da = x AND di = -x AND dr = 0 AND ds = 0 AND dh = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para % (debe ser issuance -% / disponible +%)', h.type, x, x USING ERRCODE = '23514';
        END IF;
        IF h.type = 'daily_bonus' AND EXISTS (
               SELECT 1 FROM public.ledger_transactions t
                WHERE t.stream_id = h.stream_id AND t.type = 'daily_bonus' AND t.id <> h.id
                  AND t.created_at > h.created_at - interval '24 hours') THEN
            RAISE EXCEPTION 'ledger: bono diario: no han pasado 24 h desde el ultimo cobro' USING ERRCODE = '23514';
        END IF;
        IF h.type = 'recovery_topup' THEN
            IF NOT (h.after_available = 5000 AND h.after_reserved = 0 AND h.after_surplus = 0) THEN
                RAISE EXCEPTION 'ledger: la recarga solo procede con disponible + reservado + excedente = 0' USING ERRCODE = '23514';
            END IF;
            IF EXISTS (SELECT 1 FROM public.ledger_transactions t
                        WHERE t.stream_id = h.stream_id AND t.type = 'recovery_topup' AND t.id <> h.id
                          AND t.created_at > h.created_at - interval '12 hours') THEN
                RAISE EXCEPTION 'ledger: recarga: no han pasado 12 h desde la ultima' USING ERRCODE = '23514';
            END IF;
            IF (SELECT count(*) FROM public.ledger_transactions t
                 WHERE t.stream_id = h.stream_id AND t.type = 'recovery_topup' AND t.id <> h.id
                   AND t.created_at > h.created_at - interval '7 days') >= 3 THEN
                RAISE EXCEPTION 'ledger: recarga: ya hay tres en los ultimos siete dias' USING ERRCODE = '23514';
            END IF;
        END IF;

    ELSIF h.type = 'bet_place' THEN
        IF NOT (n = 2 AND dr > 0 AND da = -dr AND ds = 0 AND dh = 0 AND di = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para bet_place (solo disponible -> reservado)' USING ERRCODE = '23514';
        END IF;

    ELSIF h.type IN ('refund','bet_settle') THEN
        SELECT COALESCE(sum(e.amount), 0) INTO x
          FROM public.ledger_transactions t
          JOIN public.ledger_entries e ON e.tx_id = t.id
          JOIN public.ledger_accounts a ON a.id = e.account_id AND a.kind = 'player_reserved'
         WHERE t.type = 'bet_place' AND t.reservation_id = h.reservation_id AND t.stream_id = h.stream_id;
        IF x <= 0 THEN
            RAISE EXCEPTION 'ledger: la reserva % no existe en este monedero', h.reservation_id USING ERRCODE = '23514';
        END IF;
        IF h.type = 'refund' THEN
            IF NOT (n = 2 AND dr = -x AND da = x AND ds = 0 AND dh = 0 AND di = 0) THEN
                RAISE EXCEPTION 'ledger: asiento invalido para refund (reservado -> disponible por el importe reservado)' USING ERRCODE = '23514';
            END IF;
        ELSE
            IF NOT (dr = -x AND da >= 0 AND ds >= 0 AND di = 0 AND neg_as = 0) THEN
                RAISE EXCEPTION 'ledger: asiento invalido para bet_settle' USING ERRCODE = '23514';
            END IF;
            p := da + ds;
            hol := 1000000 - (h.after_available - da + h.after_reserved);
            IF da <> LEAST(p, hol) THEN
                RAISE EXCEPTION 'ledger: el premio debe llenar primero el disponible hasta la holgura (%/%)', da, LEAST(p, hol) USING ERRCODE = '23514';
            END IF;
        END IF;

    ELSIF h.type = 'surplus_release' THEN
        x := da;
        IF NOT (n = 2 AND x > 0 AND ds = -x AND dr = 0 AND dh = 0 AND di = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para surplus_release (excedente -> disponible)' USING ERRCODE = '23514';
        END IF;
        s_before := h.after_surplus + x;
        h_before := 1000000 - (h.after_available - x + h.after_reserved);
        IF x <> LEAST(s_before, h_before) THEN
            RAISE EXCEPTION 'ledger: la liberacion debe ser min(excedente, holgura) = %, no %', LEAST(s_before, h_before), x USING ERRCODE = '23514';
        END IF;

    ELSIF h.type = 'admin_adjust' THEN
        IF NOT (n = 2 AND da <> 0 AND di = -da AND dr = 0 AND ds = 0 AND dh = 0) THEN
            RAISE EXCEPTION 'ledger: asiento invalido para admin_adjust (solo disponible contra issuance)' USING ERRCODE = '23514';
        END IF;

    ELSIF h.type = 'reversal' THEN
        SELECT t.type, t.stream_id INTO ot, os FROM public.ledger_transactions t WHERE t.id = h.reverses_tx_id;
        IF os IS DISTINCT FROM h.stream_id
           OR ot NOT IN ('signup_grant','daily_bonus','recovery_topup','surplus_release','admin_adjust') THEN
            RAISE EXCEPTION 'ledger: la transaccion % no se puede revertir (tipo % o monedero distinto)', h.reverses_tx_id, ot USING ERRCODE = '23514';
        END IF;
        IF EXISTS (SELECT e.account_id, -e.amount FROM public.ledger_entries e WHERE e.tx_id = h.reverses_tx_id
                   EXCEPT ALL SELECT e2.account_id, e2.amount FROM public.ledger_entries e2 WHERE e2.tx_id = p_tx)
           OR EXISTS (SELECT e2.account_id, e2.amount FROM public.ledger_entries e2 WHERE e2.tx_id = p_tx
                   EXCEPT ALL SELECT e.account_id, -e.amount FROM public.ledger_entries e WHERE e.tx_id = h.reverses_tx_id) THEN
            RAISE EXCEPTION 'ledger: la reversion debe ser el asiento exactamente inverso' USING ERRCODE = '23514';
        END IF;
    END IF;
END
$$;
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
    for statement in _statements(GRAMMAR_V2):
        op.execute(statement)


def downgrade() -> None:
    """Restaura la versión de 0003 (sin reglas de tiempo), tomada del propio archivo de esa migración."""
    spec = importlib.util.spec_from_file_location(
        "mig0003_for_downgrade", Path(__file__).with_name("0003_ledger_base.py")
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("no se pudo cargar la migracion 0003")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    for statement in mod._statements(mod.INVOKER_FUNCTIONS):
        if "FUNCTION public.ledger_grammar" in statement:
            op.execute(statement.replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1))
