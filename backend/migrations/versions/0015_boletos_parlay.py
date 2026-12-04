"""Boletos de fútbol: sencilla o parlay (1 a 8 partidos) con mercados 1X2 y más/menos goles.

Revision ID: 0015_boletos_parlay
Revises: 0014_deportes_admin

* `sports_totals`: cuotas de más/menos goles (línea terminada en ,5). Las escribe SOLO `vc_sports`; no se modifican.
* `sports_slip_legs`: una fila por selección de un boleto (`futbol_boleto`). La BASE exige, al crearla, que coincida con
  la ronda, que la cuota sea la ÚLTIMA publicada de ese mercado, que no tenga más de 12 horas, que el partido no haya
  empezado (2 minutos de margen) y que no esté anulado. Una selección por partido.
* Al liquidar, la BASE recalcula el pago: apuesta × producto de las cuotas acertadas (selección anulada = 1,00),
  redondeado hacia abajo; 0 si falla una. Solo se liquida con TODAS las selecciones resueltas, y solo se reembolsa si
  TODAS están anuladas (partido anulado o sin resultado 72 horas después de su inicio).
* Tope del juego: apuesta máxima 5 000 y pago máximo 1 000 veces la apuesta (momio combinado máximo 1 000,00).

No modifica ninguna fila existente. Los boletos 1X2 anteriores (`futbol_1x2`) siguen igual.
"""

import re

from alembic import op

revision = "0015_boletos_parlay"
down_revision = "0014_deportes_admin"
branch_labels = None
depends_on = None

SQL = r"""
CREATE TABLE sports_totals (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id text NOT NULL REFERENCES sports_events (id),
    fetched_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    point_x100 integer NOT NULL CHECK (point_x100 BETWEEN 50 AND 1050 AND point_x100 % 100 = 50),
    over_x100 integer NOT NULL CHECK (over_x100 BETWEEN 101 AND 5000),
    under_x100 integer NOT NULL CHECK (under_x100 BETWEEN 101 AND 5000),
    bookmakers integer NOT NULL CHECK (bookmakers BETWEEN 1 AND 200),
    source jsonb NOT NULL,
    source_digest bytea NOT NULL CHECK (length(source_digest) = 32)
);
CREATE INDEX ix_sports_totals_evento ON sports_totals (event_id, fetched_at DESC);

CREATE TABLE sports_slip_legs (
    round_id uuid NOT NULL REFERENCES game_rounds (id),
    leg_no smallint NOT NULL CHECK (leg_no BETWEEN 1 AND 8),
    event_id text NOT NULL REFERENCES sports_events (id),
    market text NOT NULL CHECK (market IN ('h2h', 'totals')),
    selection text NOT NULL CHECK (selection IN ('home', 'draw', 'away', 'over', 'under')),
    h2h_odds_id uuid REFERENCES sports_odds (id),
    totals_id uuid REFERENCES sports_totals (id),
    point_x100 integer,
    odds_x100 integer NOT NULL CHECK (odds_x100 BETWEEN 101 AND 5000),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT pk_sports_slip_legs PRIMARY KEY (round_id, leg_no),
    CONSTRAINT uq_sports_slip_legs_partido UNIQUE (round_id, event_id),
    CONSTRAINT ck_sports_slip_legs_mercado CHECK (
        (market = 'h2h' AND selection IN ('home', 'draw', 'away') AND h2h_odds_id IS NOT NULL AND totals_id IS NULL
         AND point_x100 IS NULL)
        OR (market = 'totals' AND selection IN ('over', 'under') AND totals_id IS NOT NULL AND h2h_odds_id IS NULL
            AND point_x100 IS NOT NULL))
);
CREATE INDEX ix_sports_slip_legs_evento ON sports_slip_legs (event_id);

INSERT INTO game_payout_limits (game_id, max_bet, max_wagered_factor, max_return_x100) VALUES ('futbol_boleto', 5000, 1, 100000);

CREATE TRIGGER sports_totals_inmutable BEFORE UPDATE OR DELETE ON sports_totals
    FOR EACH ROW EXECUTE FUNCTION sports_append_only();
CREATE TRIGGER sports_totals_sin_vaciar BEFORE TRUNCATE ON sports_totals
    FOR EACH STATEMENT EXECUTE FUNCTION sports_append_only();
CREATE TRIGGER sports_slip_legs_inmutable BEFORE UPDATE OR DELETE ON sports_slip_legs
    FOR EACH ROW EXECUTE FUNCTION sports_append_only();
CREATE TRIGGER sports_slip_legs_sin_vaciar BEFORE TRUNCATE ON sports_slip_legs
    FOR EACH STATEMENT EXECUTE FUNCTION sports_append_only();

-- Un partido con selecciones en boletos tampoco cambia de equipos (antes solo se miraban los boletos 1X2).
CREATE FUNCTION sports_events_slip_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.home_team, NEW.away_team) IS DISTINCT FROM (OLD.home_team, OLD.away_team)
       AND EXISTS (SELECT 1 FROM sports_slip_legs l WHERE l.event_id = OLD.id) THEN
        RAISE EXCEPTION 'sports_events: un partido con boletos no cambia de equipos' USING ERRCODE = '42501';
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER sports_events_slip_guard BEFORE UPDATE ON sports_events
    FOR EACH ROW EXECUTE FUNCTION sports_events_slip_guard();

-- Alta de una selección: la ronda, la cuota y el partido deben cuadrar AHORA (reloj de la base).
CREATE FUNCTION sports_slip_leg_guard() RETURNS trigger LANGUAGE plpgsql AS $$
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
CREATE TRIGGER sports_slip_leg_guard BEFORE INSERT ON sports_slip_legs
    FOR EACH ROW EXECUTE FUNCTION sports_slip_leg_guard();

-- Liquidación y reembolso de un boleto: resultado y pago exactamente los que dan los partidos guardados por vc_sports.
CREATE FUNCTION sports_slip_round_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r game_rounds%ROWTYPE;
    l record;
    n integer;
    arr jsonb := '[]'::jsonb;
    resolved boolean := true;
    lost boolean := false;
    voids integer := 0;
    num numeric := 1;
    den numeric := 1;
    goals integer;
    won boolean;
    expected bigint;
BEGIN
    SELECT * INTO r FROM game_rounds WHERE id = NEW.id;
    IF r.game_id <> 'futbol_boleto' THEN
        RETURN NULL;
    END IF;
    SELECT count(*) INTO n FROM sports_slip_legs WHERE round_id = r.id;
    IF n = 0 THEN
        IF r.state = 'FAILED' THEN
            RETURN NULL;  -- falló antes de crear las selecciones: nunca hubo créditos comprometidos
        END IF;
        RAISE EXCEPTION 'game_rounds: un boleto de futbol_boleto exige sus selecciones' USING ERRCODE = '23514';
    END IF;
    IF n <> jsonb_array_length(r.params->'legs') THEN
        RAISE EXCEPTION 'game_rounds: el boleto no tiene todas sus selecciones' USING ERRCODE = '23514';
    END IF;
    IF r.state NOT IN ('RUNNING', 'SETTLED', 'REFUNDED') THEN
        RETURN NULL;
    END IF;
    FOR l IN
        SELECT s.leg_no, s.market, s.selection, s.point_x100, s.odds_x100, e.id, e.status, e.home_score, e.away_score,
               (EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id)
                OR e.commence_time < clock_timestamp() - interval '72 hours') AS void
        FROM sports_slip_legs s JOIN sports_events e ON e.id = s.event_id
        WHERE s.round_id = r.id ORDER BY s.leg_no
    LOOP
        IF l.status = 'completed' THEN
            arr := arr || jsonb_build_array(jsonb_build_object('event_id', l.id, 'void', false,
                                                               'home_score', l.home_score, 'away_score', l.away_score));
            IF l.market = 'h2h' THEN
                won := l.selection = CASE WHEN l.home_score > l.away_score THEN 'home'
                                          WHEN l.home_score < l.away_score THEN 'away' ELSE 'draw' END;
            ELSE
                goals := (l.home_score + l.away_score) * 100;
                won := (goals > l.point_x100) = (l.selection = 'over');
            END IF;
            IF won THEN
                num := num * l.odds_x100;
                den := den * 100;
            ELSE
                lost := true;
            END IF;
        ELSIF l.void THEN
            arr := arr || jsonb_build_array(jsonb_build_object('event_id', l.id, 'void', true,
                                                               'home_score', NULL, 'away_score', NULL));
            voids := voids + 1;
        ELSE
            resolved := false;
        END IF;
    END LOOP;
    IF r.state IN ('RUNNING', 'SETTLED') THEN
        IF NOT resolved THEN
            RAISE EXCEPTION 'game_rounds: el boleto se liquida solo con todas sus selecciones resueltas' USING ERRCODE = '23514';
        END IF;
        IF voids = n THEN
            RAISE EXCEPTION 'game_rounds: un boleto con todas sus selecciones anuladas se reembolsa' USING ERRCODE = '23514';
        END IF;
        IF r.result IS DISTINCT FROM jsonb_build_object('legs', arr) THEN
            RAISE EXCEPTION 'game_rounds: el resultado del boleto no es el de los partidos' USING ERRCODE = '23514';
        END IF;
        expected := CASE WHEN lost THEN 0 ELSE floor(r.bet::numeric * num / den)::bigint END;
        IF r.payout IS DISTINCT FROM expected THEN
            RAISE EXCEPTION 'game_rounds: el pago del boleto (%) no es el que dan los resultados (%)', r.payout, expected
                USING ERRCODE = '23514';
        END IF;
    ELSIF r.state = 'REFUNDED' THEN
        IF NOT resolved OR voids <> n THEN
            RAISE EXCEPTION 'game_rounds: el boleto solo se reembolsa si se anulan todas sus selecciones' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NULL;
END
$$;
CREATE CONSTRAINT TRIGGER game_rounds_slips AFTER INSERT OR UPDATE ON game_rounds
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sports_slip_round_guard();

REVOKE ALL ON sports_totals, sports_slip_legs FROM PUBLIC, vc_app, vc_readonly;
GRANT SELECT, INSERT ON sports_totals TO vc_sports;
GRANT SELECT ON sports_slip_legs TO vc_sports;
GRANT SELECT ON sports_totals TO vc_app;
GRANT SELECT, INSERT ON sports_slip_legs TO vc_app;
GRANT SELECT ON sports_totals, sports_slip_legs TO vc_readonly;
REVOKE EXECUTE ON FUNCTION sports_events_slip_guard(), sports_slip_leg_guard(), sports_slip_round_guard() FROM PUBLIC;
"""

DOWNGRADE = r"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM sports_slip_legs) AND current_database() NOT LIKE '%\_test' THEN
        RAISE EXCEPTION 'Hay boletos de futbol_boleto: la 0015 no se revierte (se perderia su historial)';
    END IF;
END $$;
DROP TRIGGER IF EXISTS game_rounds_slips ON game_rounds;
DROP TRIGGER IF EXISTS sports_events_slip_guard ON sports_events;
DROP TABLE sports_slip_legs, sports_totals;
DROP FUNCTION sports_events_slip_guard(), sports_slip_leg_guard(), sports_slip_round_guard();
DELETE FROM game_payout_limits WHERE game_id = 'futbol_boleto';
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
