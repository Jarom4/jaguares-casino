"""Boleto de fútbol 1.1.0: ganador Y goles del MISMO partido (mercado `combo`).

Revision ID: 0018_ganador_y_goles
Revises: 0017_depositos_de_prueba

* `sports_slip_legs` admite `market = 'combo'` con selecciones `home_over`, `draw_under`, etc. Lleva la cuota 1X2
  (`h2h_odds_id`) Y la línea de goles (`totals_id`). Sigue habiendo UNA selección por partido en cada boleto.
* La BASE exige, al crear una combinación, que la ronda sea de la versión 1.1.0 o posterior, que ambas cuotas sean las
  vigentes y que su precio no supere el producto de las dos cuotas sueltas (ni 50,00). El precio exacto (probabilidad
  conjunta, modelo de Poisson) lo calcula el servidor; la base pone el techo: aun con el servidor comprometido, una
  combinación nunca paga más que dos selecciones independientes.
* Al liquidar, la BASE da por acertada una combinación solo si aciertan el resultado Y los goles.

No modifica ninguna fila existente.
"""

import importlib.util
import re
from pathlib import Path
from types import ModuleType

from alembic import op
from sqlalchemy import text

revision = "0018_ganador_y_goles"
down_revision = "0017_depositos_de_prueba"
branch_labels = None
depends_on = None

COMBOS = "'home_over','home_under','draw_over','draw_under','away_over','away_under'"

CONSTRAINTS = f"""
ALTER TABLE sports_slip_legs DROP CONSTRAINT sports_slip_legs_market_check;
ALTER TABLE sports_slip_legs ADD CONSTRAINT sports_slip_legs_market_check CHECK (market IN ('h2h', 'totals', 'combo'));
ALTER TABLE sports_slip_legs DROP CONSTRAINT sports_slip_legs_selection_check;
ALTER TABLE sports_slip_legs ADD CONSTRAINT sports_slip_legs_selection_check
    CHECK (selection IN ('home', 'draw', 'away', 'over', 'under', {COMBOS}));
ALTER TABLE sports_slip_legs DROP CONSTRAINT ck_sports_slip_legs_mercado;
ALTER TABLE sports_slip_legs ADD CONSTRAINT ck_sports_slip_legs_mercado CHECK (
    (market = 'h2h' AND selection IN ('home', 'draw', 'away') AND h2h_odds_id IS NOT NULL AND totals_id IS NULL
     AND point_x100 IS NULL)
    OR (market = 'totals' AND selection IN ('over', 'under') AND totals_id IS NOT NULL AND h2h_odds_id IS NULL
        AND point_x100 IS NOT NULL)
    OR (market = 'combo' AND selection IN ({COMBOS}) AND h2h_odds_id IS NOT NULL AND totals_id IS NOT NULL
        AND point_x100 IS NOT NULL));
"""

LEG_GUARD = r"""
CREATE OR REPLACE FUNCTION sports_slip_leg_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r game_rounds%ROWTYPE;
    e sports_events%ROWTYPE;
    leg jsonb;
    latest uuid;
    price integer;
    fetched timestamptz;
    point integer;
    res text;
    side text;
    h2h_price integer;
    h2h_fetched timestamptz;
BEGIN
    SELECT * INTO r FROM game_rounds WHERE id = NEW.round_id;
    IF NOT FOUND OR r.game_id <> 'futbol_boleto' OR r.state <> 'CREATED' THEN
        RAISE EXCEPTION 'sports_slip_legs: la seleccion exige una ronda nueva de futbol_boleto' USING ERRCODE = '23514';
    END IF;
    leg := r.params->'legs'->(NEW.leg_no - 1);
    IF leg IS NULL OR leg->>'event_id' IS DISTINCT FROM NEW.event_id OR leg->>'market' IS DISTINCT FROM NEW.market
       OR leg->>'selection' IS DISTINCT FROM NEW.selection
       OR leg->>'odds_id' IS DISTINCT FROM coalesce(NEW.h2h_odds_id, NEW.totals_id)::text
       OR leg->>'totals_id' IS DISTINCT FROM (CASE WHEN NEW.market = 'combo' THEN NEW.totals_id::text END)
       OR (leg->>'odds_x100')::integer IS DISTINCT FROM NEW.odds_x100
       OR (leg->>'point_x100')::integer IS DISTINCT FROM NEW.point_x100 THEN
        RAISE EXCEPTION 'sports_slip_legs: la seleccion no coincide con la ronda' USING ERRCODE = '23514';
    END IF;
    IF NEW.market = 'combo' AND string_to_array(r.rules_version, '.')::integer[] < ARRAY[1, 1, 0] THEN
        RAISE EXCEPTION 'sports_slip_legs: esta version del boleto no admite ganador + goles' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO e FROM sports_events WHERE id = NEW.event_id;
    IF NOT FOUND OR e.status <> 'scheduled' OR e.commence_time <= clock_timestamp() + interval '2 minutes' THEN
        RAISE EXCEPTION 'sports_slip_legs: el partido ya no admite apuestas' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM sports_leagues l WHERE l.sport_key = e.sport_key AND l.enabled)
       OR EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id) THEN
        RAISE EXCEPTION 'sports_slip_legs: el partido no esta disponible' USING ERRCODE = '23514';
    END IF;
    res := CASE NEW.market WHEN 'h2h' THEN NEW.selection WHEN 'combo' THEN split_part(NEW.selection, '_', 1) END;
    side := CASE NEW.market WHEN 'totals' THEN NEW.selection WHEN 'combo' THEN split_part(NEW.selection, '_', 2) END;
    point := NULL;
    IF res IS NOT NULL THEN
        SELECT id INTO latest FROM sports_odds WHERE event_id = e.id ORDER BY fetched_at DESC, id DESC LIMIT 1;
        SELECT CASE res WHEN 'home' THEN home_x100 WHEN 'draw' THEN draw_x100 ELSE away_x100 END, fetched_at
            INTO h2h_price, h2h_fetched FROM sports_odds WHERE id = NEW.h2h_odds_id AND event_id = e.id;
        IF NOT FOUND OR NEW.h2h_odds_id IS DISTINCT FROM latest THEN
            RAISE EXCEPTION 'sports_slip_legs: la cuota ya no es la vigente' USING ERRCODE = '23514';
        END IF;
        price := h2h_price;
        fetched := h2h_fetched;
    END IF;
    IF side IS NOT NULL THEN
        -- Varias lineas por partido: vale cualquiera del ULTIMO lote publicado (misma hora fetched_at).
        SELECT max(fetched_at) INTO fetched FROM sports_totals WHERE event_id = e.id;
        SELECT CASE side WHEN 'over' THEN over_x100 ELSE under_x100 END, point_x100
            INTO price, point FROM sports_totals
            WHERE id = NEW.totals_id AND event_id = e.id AND fetched_at = fetched;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'sports_slip_legs: la cuota ya no es la vigente' USING ERRCODE = '23514';
        END IF;
    END IF;
    IF NEW.market = 'combo' THEN
        fetched := least(fetched, h2h_fetched);
        -- Techo: nunca más que las dos cuotas sueltas multiplicadas (el precio exacto lo pone el servidor).
        price := least(5000, (h2h_price::bigint * price::bigint / 100)::integer);
        IF NEW.odds_x100 > price OR NEW.point_x100 IS DISTINCT FROM point THEN
            RAISE EXCEPTION 'sports_slip_legs: la cuota de la combinacion supera la permitida' USING ERRCODE = '23514';
        END IF;
    ELSIF NEW.odds_x100 <> price OR NEW.point_x100 IS DISTINCT FROM point THEN
        RAISE EXCEPTION 'sports_slip_legs: la cuota de la seleccion no es la publicada' USING ERRCODE = '23514';
    END IF;
    IF fetched < clock_timestamp() - interval '12 hours' THEN
        RAISE EXCEPTION 'sports_slip_legs: la cuota es demasiado antigua' USING ERRCODE = '23514';
    END IF;
    NEW.created_at := clock_timestamp();
    RETURN NEW;
END
$$;
"""

OUTCOME_OLD = """            IF l.market = 'h2h' THEN
                won := l.selection = CASE WHEN l.home_score > l.away_score THEN 'home'
                                          WHEN l.home_score < l.away_score THEN 'away' ELSE 'draw' END;
            ELSE
                goals := (l.home_score + l.away_score) * 100;
                won := (goals > l.point_x100) = (l.selection = 'over');
            END IF;"""

OUTCOME_NEW = """            goals := (l.home_score + l.away_score) * 100;
            IF l.market = 'h2h' THEN
                won := l.selection = CASE WHEN l.home_score > l.away_score THEN 'home'
                                          WHEN l.home_score < l.away_score THEN 'away' ELSE 'draw' END;
            ELSIF l.market = 'combo' THEN
                won := split_part(l.selection, '_', 1) = CASE WHEN l.home_score > l.away_score THEN 'home'
                                                              WHEN l.home_score < l.away_score THEN 'away' ELSE 'draw' END
                       AND (goals > l.point_x100) = (split_part(l.selection, '_', 2) = 'over');
            ELSE
                won := (goals > l.point_x100) = (l.selection = 'over');
            END IF;"""


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"mig_{name}_0018", Path(__file__).with_name(name))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"no se pudo cargar la migracion {name}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _round_guard(new: bool) -> str:
    sql = str(_load("0015_boletos_parlay.py").SQL)
    m = re.search(r"CREATE FUNCTION sports_slip_round_guard\(\).*?\n\$\$;", sql, re.S)
    if m is None or sql.count(OUTCOME_OLD) != 1:
        raise RuntimeError("no se encontro sports_slip_round_guard en 0015")
    body = m.group(0).replace("CREATE FUNCTION", "CREATE OR REPLACE FUNCTION", 1)
    return body.replace(OUTCOME_OLD, OUTCOME_NEW, 1) if new else body


def _leg_guard_v0016() -> str:
    sql = str(_load("0016_lineas_de_goles.py").SQL)
    m = re.search(r"CREATE OR REPLACE FUNCTION sports_slip_leg_guard\(\).*?\n\$\$;", sql, re.S)
    if m is None:
        raise RuntimeError("no se encontro sports_slip_leg_guard en 0016")
    return m.group(0)


def _run(script: str) -> None:
    for statement in _load("0016_lineas_de_goles.py")._statements(script):
        op.execute(statement)


def upgrade() -> None:
    _run(CONSTRAINTS)
    _run(LEG_GUARD)
    _run(_round_guard(new=True))


def downgrade() -> None:
    """Con combinaciones vendidas solo se permite en la base de PRUEBAS (las selecciones son inmutables)."""
    conn = op.get_bind()
    used = conn.execute(text("SELECT count(*) FROM sports_slip_legs WHERE market = 'combo'")).scalar() or 0
    db = str(conn.execute(text("SELECT current_database()")).scalar())
    if used and not db.endswith("_test"):
        raise RuntimeError(
            f"Hay {used} combinaciones ganador + goles vendidas: no se puede revertir la migracion 0018."
        )
    _run(_round_guard(new=False))
    _run(_leg_guard_v0016())
    not_valid = " NOT VALID" if used else ""
    _run(
        "ALTER TABLE sports_slip_legs DROP CONSTRAINT ck_sports_slip_legs_mercado;\n"
        "ALTER TABLE sports_slip_legs ADD CONSTRAINT ck_sports_slip_legs_mercado CHECK (\n"
        "    (market = 'h2h' AND selection IN ('home', 'draw', 'away') AND h2h_odds_id IS NOT NULL AND totals_id IS NULL\n"
        "     AND point_x100 IS NULL)\n"
        "    OR (market = 'totals' AND selection IN ('over', 'under') AND totals_id IS NOT NULL AND h2h_odds_id IS NULL\n"
        f"        AND point_x100 IS NOT NULL)){not_valid};\n"
        "ALTER TABLE sports_slip_legs DROP CONSTRAINT sports_slip_legs_market_check;\n"
        "ALTER TABLE sports_slip_legs ADD CONSTRAINT sports_slip_legs_market_check CHECK (market IN ('h2h', 'totals'))"
        f"{not_valid};\n"
        "ALTER TABLE sports_slip_legs DROP CONSTRAINT sports_slip_legs_selection_check;\n"
        "ALTER TABLE sports_slip_legs ADD CONSTRAINT sports_slip_legs_selection_check\n"
        f"    CHECK (selection IN ('home', 'draw', 'away', 'over', 'under')){not_valid};\n"
    )
