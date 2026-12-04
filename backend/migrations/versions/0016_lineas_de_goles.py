"""Más/menos goles con VARIAS líneas por partido (0,5 a 6,5).

Revision ID: 0016_lineas_de_goles
Revises: 0015_boletos_parlay

* `vc_sports` publica todas las líneas de un partido en un mismo LOTE (misma `fetched_at`); la línea que publican las
  casas lleva su cuota real y las demás se calculan a partir de ella (modelo de Poisson con el mismo margen; el origen
  queda en `source`).
* La BASE exige al crear una selección de goles que su cuota pertenezca al ÚLTIMO lote del partido (antes: la última
  fila). Un índice único impide dos filas de la misma línea en un lote.

No modifica ninguna fila existente.
"""

import re

from alembic import op

revision = "0016_lineas_de_goles"
down_revision = "0015_boletos_parlay"
branch_labels = None
depends_on = None

SQL = r"""
CREATE UNIQUE INDEX ux_sports_totals_lote ON sports_totals (event_id, fetched_at, point_x100);

CREATE OR REPLACE FUNCTION sports_slip_leg_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r game_rounds%ROWTYPE;
    e sports_events%ROWTYPE;
    leg jsonb;
    latest uuid;
    price integer;
    fetched timestamptz;
    point integer;
BEGIN
    SELECT * INTO r FROM game_rounds WHERE id = NEW.round_id;
    IF NOT FOUND OR r.game_id <> 'futbol_boleto' OR r.state <> 'CREATED' THEN
        RAISE EXCEPTION 'sports_slip_legs: la seleccion exige una ronda nueva de futbol_boleto' USING ERRCODE = '23514';
    END IF;
    leg := r.params->'legs'->(NEW.leg_no - 1);
    IF leg IS NULL OR leg->>'event_id' IS DISTINCT FROM NEW.event_id OR leg->>'market' IS DISTINCT FROM NEW.market
       OR leg->>'selection' IS DISTINCT FROM NEW.selection
       OR leg->>'odds_id' IS DISTINCT FROM coalesce(NEW.h2h_odds_id, NEW.totals_id)::text
       OR (leg->>'odds_x100')::integer IS DISTINCT FROM NEW.odds_x100
       OR (leg->>'point_x100')::integer IS DISTINCT FROM NEW.point_x100 THEN
        RAISE EXCEPTION 'sports_slip_legs: la seleccion no coincide con la ronda' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO e FROM sports_events WHERE id = NEW.event_id;
    IF NOT FOUND OR e.status <> 'scheduled' OR e.commence_time <= clock_timestamp() + interval '2 minutes' THEN
        RAISE EXCEPTION 'sports_slip_legs: el partido ya no admite apuestas' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM sports_leagues l WHERE l.sport_key = e.sport_key AND l.enabled)
       OR EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id) THEN
        RAISE EXCEPTION 'sports_slip_legs: el partido no esta disponible' USING ERRCODE = '23514';
    END IF;
    IF NEW.market = 'h2h' THEN
        point := NULL;
        SELECT id INTO latest FROM sports_odds WHERE event_id = e.id ORDER BY fetched_at DESC, id DESC LIMIT 1;
        SELECT CASE NEW.selection WHEN 'home' THEN home_x100 WHEN 'draw' THEN draw_x100 ELSE away_x100 END, fetched_at
            INTO price, fetched FROM sports_odds WHERE id = NEW.h2h_odds_id AND event_id = e.id;
        IF NOT FOUND OR NEW.h2h_odds_id IS DISTINCT FROM latest THEN
            RAISE EXCEPTION 'sports_slip_legs: la cuota ya no es la vigente' USING ERRCODE = '23514';
        END IF;
    ELSE
        -- Varias lineas por partido: vale cualquiera del ULTIMO lote publicado (misma hora fetched_at).
        SELECT max(fetched_at) INTO fetched FROM sports_totals WHERE event_id = e.id;
        SELECT CASE NEW.selection WHEN 'over' THEN over_x100 ELSE under_x100 END, point_x100
            INTO price, point FROM sports_totals
            WHERE id = NEW.totals_id AND event_id = e.id AND fetched_at = fetched;
        IF NOT FOUND THEN
            RAISE EXCEPTION 'sports_slip_legs: la cuota ya no es la vigente' USING ERRCODE = '23514';
        END IF;
    END IF;
    IF fetched < clock_timestamp() - interval '12 hours' THEN
        RAISE EXCEPTION 'sports_slip_legs: la cuota es demasiado antigua' USING ERRCODE = '23514';
    END IF;
    IF NEW.odds_x100 <> price OR NEW.point_x100 IS DISTINCT FROM point THEN
        RAISE EXCEPTION 'sports_slip_legs: la cuota de la seleccion no es la publicada' USING ERRCODE = '23514';
    END IF;
    NEW.created_at := clock_timestamp();
    RETURN NEW;
END
$$;
"""

DOWNGRADE = r"""
DROP INDEX IF EXISTS ux_sports_totals_lote;

CREATE OR REPLACE FUNCTION sports_slip_leg_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r game_rounds%ROWTYPE;
    e sports_events%ROWTYPE;
    leg jsonb;
    latest uuid;
    price integer;
    fetched timestamptz;
    point integer;
BEGIN
    SELECT * INTO r FROM game_rounds WHERE id = NEW.round_id;
    IF NOT FOUND OR r.game_id <> 'futbol_boleto' OR r.state <> 'CREATED' THEN
        RAISE EXCEPTION 'sports_slip_legs: la seleccion exige una ronda nueva de futbol_boleto' USING ERRCODE = '23514';
    END IF;
    leg := r.params->'legs'->(NEW.leg_no - 1);
    IF leg IS NULL OR leg->>'event_id' IS DISTINCT FROM NEW.event_id OR leg->>'market' IS DISTINCT FROM NEW.market
       OR leg->>'selection' IS DISTINCT FROM NEW.selection
       OR leg->>'odds_id' IS DISTINCT FROM coalesce(NEW.h2h_odds_id, NEW.totals_id)::text
       OR (leg->>'odds_x100')::integer IS DISTINCT FROM NEW.odds_x100
       OR (leg->>'point_x100')::integer IS DISTINCT FROM NEW.point_x100 THEN
        RAISE EXCEPTION 'sports_slip_legs: la seleccion no coincide con la ronda' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO e FROM sports_events WHERE id = NEW.event_id;
    IF NOT FOUND OR e.status <> 'scheduled' OR e.commence_time <= clock_timestamp() + interval '2 minutes' THEN
        RAISE EXCEPTION 'sports_slip_legs: el partido ya no admite apuestas' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM sports_leagues l WHERE l.sport_key = e.sport_key AND l.enabled)
       OR EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id) THEN
        RAISE EXCEPTION 'sports_slip_legs: el partido no esta disponible' USING ERRCODE = '23514';
    END IF;
    IF NEW.market = 'h2h' THEN
        point := NULL;
        SELECT id INTO latest FROM sports_odds WHERE event_id = e.id ORDER BY fetched_at DESC, id DESC LIMIT 1;
        SELECT CASE NEW.selection WHEN 'home' THEN home_x100 WHEN 'draw' THEN draw_x100 ELSE away_x100 END, fetched_at
            INTO price, fetched FROM sports_odds WHERE id = NEW.h2h_odds_id AND event_id = e.id;
        IF NOT FOUND OR NEW.h2h_odds_id IS DISTINCT FROM latest THEN
            RAISE EXCEPTION 'sports_slip_legs: la cuota ya no es la vigente' USING ERRCODE = '23514';
        END IF;
    ELSE
        SELECT id INTO latest FROM sports_totals WHERE event_id = e.id ORDER BY fetched_at DESC, id DESC LIMIT 1;
        SELECT CASE NEW.selection WHEN 'over' THEN over_x100 ELSE under_x100 END, fetched_at, point_x100
            INTO price, fetched, point FROM sports_totals WHERE id = NEW.totals_id AND event_id = e.id;
        IF NOT FOUND OR NEW.totals_id IS DISTINCT FROM latest THEN
            RAISE EXCEPTION 'sports_slip_legs: la cuota ya no es la vigente' USING ERRCODE = '23514';
        END IF;
    END IF;
    IF fetched < clock_timestamp() - interval '12 hours' THEN
        RAISE EXCEPTION 'sports_slip_legs: la cuota es demasiado antigua' USING ERRCODE = '23514';
    END IF;
    IF NEW.odds_x100 <> price OR NEW.point_x100 IS DISTINCT FROM point THEN
        RAISE EXCEPTION 'sports_slip_legs: la cuota de la seleccion no es la publicada' USING ERRCODE = '23514';
    END IF;
    NEW.created_at := clock_timestamp();
    RETURN NEW;
END
$$;
"""


def _statements(script: str) -> list[str]:
    """Separa el guion en sentencias (asyncpg no admite varias por llamada); respeta los cuerpos $$ ... $$."""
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
    rest = "\n".join(buffer).strip()
    if rest:
        parts.append(rest)
    return [x for x in parts if x]


def upgrade() -> None:
    for statement in _statements(SQL):
        op.execute(statement)


def downgrade() -> None:
    for statement in _statements(DOWNGRADE):
        op.execute(statement)
