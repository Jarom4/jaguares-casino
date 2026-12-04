"""Fase 2: apuestas deportivas (fútbol 1X2 con datos reales) y administración ampliada.

Revision ID: 0014_deportes_admin
Revises: 0013_seis_juegos

Apuestas deportivas
* Los partidos, las cuotas y los resultados los escribe SOLO el rol `vc_sports` (servicio `sports-sync`, el único con
  salida a Internet y con la clave del proveedor). La aplicación (`vc_app`) solo los lee: aunque el backend se vea
  comprometido, no puede inventar un partido, una cuota ni un resultado.
* Un boleto es una ronda del motor (`futbol_1x2`) más una fila en `sports_tickets`. La BASE exige, al crearlo, que la
  cuota sea la ÚLTIMA publicada para ese partido, que no tenga más de 12 horas, que el partido no haya empezado (con
  2 minutos de margen, reloj de PostgreSQL), que la liga esté activa y que el partido no esté anulado.
* Al liquidar, la BASE recalcula el pago con el resultado guardado por `vc_sports` (apuesta × cuota, redondeo hacia
  abajo, o 0). Un boleto solo se reembolsa si el partido se anuló o si pasaron 72 horas sin resultado.
* Cuotas, boletos y anulaciones no se modifican ni se borran; un partido con resultado ya no cambia.

Administración: permisos para suspender cuentas, controlar juegos, ver reportes y gestionar el módulo deportivo.

No modifica ninguna fila existente.
"""

import re

from alembic import op

revision = "0014_deportes_admin"
down_revision = "0013_seis_juegos"
branch_labels = None
depends_on = None

PRECHECK = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'vc_sports') THEN
        RAISE EXCEPTION 'Falta el rol vc_sports: ejecuta ops/scripts/provision-sports-role.ps1 antes de migrar';
    END IF;
END $$;
"""

SQL = r"""
-- ------------------------------------------------------------------------------------------ permisos de administración
INSERT INTO permissions (name, description) VALUES
    ('admin.users.suspend', 'Suspender y reactivar cuentas de jugador'),
    ('admin.games.manage', 'Pausar o reanudar juegos'),
    ('admin.reports.read', 'Consultar reportes y monitoreo'),
    ('admin.sports.manage', 'Gestionar ligas, anulaciones y sincronización del módulo deportivo');
INSERT INTO role_permissions (role, permission) VALUES
    ('admin', 'admin.users.suspend'), ('admin', 'admin.games.manage'),
    ('admin', 'admin.reports.read'), ('admin', 'admin.sports.manage');

-- ------------------------------------------------------------------------------------------ datos del proveedor
CREATE TABLE sports_leagues (
    sport_key text PRIMARY KEY CHECK (sport_key ~ '^soccer_[a-z0-9_]{2,60}$'),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 120),
    enabled boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE sports_events (
    id text PRIMARY KEY CHECK (id ~ '^[A-Za-z0-9_-]{8,64}$'),
    sport_key text NOT NULL REFERENCES sports_leagues (sport_key),
    home_team text NOT NULL CHECK (char_length(home_team) BETWEEN 1 AND 120),
    away_team text NOT NULL CHECK (char_length(away_team) BETWEEN 1 AND 120),
    commence_time timestamptz NOT NULL,
    status text NOT NULL DEFAULT 'scheduled' CHECK (status IN ('scheduled', 'completed')),
    home_score integer CHECK (home_score BETWEEN 0 AND 99),
    away_score integer CHECK (away_score BETWEEN 0 AND 99),
    result text CHECK (result IN ('home', 'draw', 'away')),
    completed_at timestamptz,
    first_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CONSTRAINT ck_sports_events_resultado CHECK (
        (status = 'completed') = (result IS NOT NULL AND home_score IS NOT NULL AND away_score IS NOT NULL
                                  AND completed_at IS NOT NULL)
        AND (result IS NULL OR result = CASE WHEN home_score > away_score THEN 'home'
                                             WHEN home_score < away_score THEN 'away' ELSE 'draw' END)),
    CONSTRAINT ck_sports_events_equipos CHECK (home_team <> away_team)
);
CREATE INDEX ix_sports_events_inicio ON sports_events (commence_time);

CREATE TABLE sports_odds (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    event_id text NOT NULL REFERENCES sports_events (id),
    fetched_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    home_x100 integer NOT NULL CHECK (home_x100 BETWEEN 101 AND 5000),
    draw_x100 integer NOT NULL CHECK (draw_x100 BETWEEN 101 AND 5000),
    away_x100 integer NOT NULL CHECK (away_x100 BETWEEN 101 AND 5000),
    bookmakers integer NOT NULL CHECK (bookmakers BETWEEN 1 AND 200),
    source jsonb NOT NULL,              -- precio de cada casa (la mediana se puede recalcular)
    source_digest bytea NOT NULL CHECK (length(source_digest) = 32)
);
CREATE INDEX ix_sports_odds_evento ON sports_odds (event_id, fetched_at DESC);

CREATE TABLE sports_event_voids (
    event_id text PRIMARY KEY REFERENCES sports_events (id),
    admin_id uuid NOT NULL REFERENCES users (id),
    reason text NOT NULL CHECK (char_length(reason) BETWEEN 3 AND 300),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE sports_tickets (
    round_id uuid PRIMARY KEY REFERENCES game_rounds (id),
    event_id text NOT NULL REFERENCES sports_events (id),
    odds_id uuid NOT NULL REFERENCES sports_odds (id),
    selection text NOT NULL CHECK (selection IN ('home', 'draw', 'away')),
    odds_x100 integer NOT NULL CHECK (odds_x100 BETWEEN 101 AND 5000),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX ix_sports_tickets_evento ON sports_tickets (event_id);

CREATE TABLE sports_sync_log (
    id bigserial PRIMARY KEY,
    at timestamptz NOT NULL DEFAULT clock_timestamp(),
    kind text NOT NULL CHECK (kind IN ('sports', 'events', 'odds', 'scores', 'config')),
    sport_key text,
    ok boolean NOT NULL,
    http_status integer,
    credits_last integer,
    credits_used integer,
    credits_remaining integer,
    items integer NOT NULL DEFAULT 0,
    detail text NOT NULL DEFAULT '' CHECK (char_length(detail) <= 500)
);
CREATE INDEX ix_sports_sync_log_at ON sports_sync_log (at DESC);

CREATE TABLE sports_sync_requests (
    id bigserial PRIMARY KEY,
    requested_by uuid NOT NULL REFERENCES users (id),
    kind text NOT NULL CHECK (kind IN ('events', 'odds', 'scores')),
    requested_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    handled_at timestamptz
);

-- Ligas iniciales (activas). Sus nombres y partidos llegan del proveedor; sin clave no aparece ningún partido.
INSERT INTO sports_leagues (sport_key, title, enabled) VALUES
    ('soccer_mexico_ligamx', 'Liga MX', true),
    ('soccer_epl', 'Premier League', true),
    ('soccer_spain_la_liga', 'La Liga', true);

-- Tope del juego: apuesta máxima 5 000 y pago máximo 50 veces la apuesta (la cuota más alta que se acepta).
INSERT INTO game_payout_limits (game_id, max_bet, max_wagered_factor, max_return_x100) VALUES ('futbol_1x2', 5000, 1, 5000);

-- ------------------------------------------------------------------------------------------ disparadores de integridad
CREATE FUNCTION sports_events_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP IN ('DELETE', 'TRUNCATE') THEN
        RAISE EXCEPTION 'sports_events: los partidos no se borran' USING ERRCODE = '42501';
    END IF;
    IF TG_OP = 'INSERT' THEN
        IF NEW.status = 'completed' AND NEW.commence_time > clock_timestamp() THEN
            RAISE EXCEPTION 'sports_events: un partido no tiene resultado antes de empezar' USING ERRCODE = '23514';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.id <> OLD.id OR NEW.sport_key <> OLD.sport_key THEN
        RAISE EXCEPTION 'sports_events: la identidad del partido es inmutable' USING ERRCODE = '42501';
    END IF;
    IF OLD.status = 'completed' AND (NEW.status, NEW.home_score, NEW.away_score, NEW.result, NEW.home_team,
            NEW.away_team, NEW.commence_time, NEW.completed_at) IS DISTINCT FROM (OLD.status, OLD.home_score,
            OLD.away_score, OLD.result, OLD.home_team, OLD.away_team, OLD.commence_time, OLD.completed_at) THEN
        RAISE EXCEPTION 'sports_events: un partido con resultado ya no cambia' USING ERRCODE = '42501';
    END IF;
    IF NEW.status = 'completed' AND OLD.status <> 'completed' THEN
        IF NEW.commence_time > clock_timestamp() THEN
            RAISE EXCEPTION 'sports_events: un partido no tiene resultado antes de empezar' USING ERRCODE = '23514';
        END IF;
        IF EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = OLD.id) THEN
            RAISE EXCEPTION 'sports_events: el partido fue anulado' USING ERRCODE = '23514';
        END IF;
    END IF;
    IF (NEW.home_team, NEW.away_team) IS DISTINCT FROM (OLD.home_team, OLD.away_team)
       AND EXISTS (SELECT 1 FROM sports_tickets t WHERE t.event_id = OLD.id) THEN
        RAISE EXCEPTION 'sports_events: un partido con boletos no cambia de equipos' USING ERRCODE = '42501';
    END IF;
    NEW.updated_at := clock_timestamp();
    RETURN NEW;
END
$$;
CREATE TRIGGER sports_events_guard BEFORE INSERT OR UPDATE OR DELETE ON sports_events
    FOR EACH ROW EXECUTE FUNCTION sports_events_guard();
CREATE TRIGGER sports_events_sin_vaciar BEFORE TRUNCATE ON sports_events
    FOR EACH STATEMENT EXECUTE FUNCTION sports_events_guard();

CREATE FUNCTION sports_append_only() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '%: los registros no se modifican ni se borran (%)', TG_TABLE_NAME, TG_OP USING ERRCODE = '42501';
END
$$;
CREATE TRIGGER sports_odds_inmutable BEFORE UPDATE OR DELETE ON sports_odds
    FOR EACH ROW EXECUTE FUNCTION sports_append_only();
CREATE TRIGGER sports_odds_sin_vaciar BEFORE TRUNCATE ON sports_odds
    FOR EACH STATEMENT EXECUTE FUNCTION sports_append_only();
CREATE TRIGGER sports_tickets_inmutable BEFORE UPDATE OR DELETE ON sports_tickets
    FOR EACH ROW EXECUTE FUNCTION sports_append_only();
CREATE TRIGGER sports_tickets_sin_vaciar BEFORE TRUNCATE ON sports_tickets
    FOR EACH STATEMENT EXECUTE FUNCTION sports_append_only();
CREATE TRIGGER sports_event_voids_inmutable BEFORE UPDATE OR DELETE ON sports_event_voids
    FOR EACH ROW EXECUTE FUNCTION sports_append_only();
CREATE TRIGGER sports_event_voids_sin_vaciar BEFORE TRUNCATE ON sports_event_voids
    FOR EACH STATEMENT EXECUTE FUNCTION sports_append_only();

CREATE FUNCTION sports_event_voids_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM sports_events e WHERE e.id = NEW.event_id AND e.status = 'completed') THEN
        RAISE EXCEPTION 'sports_event_voids: un partido con resultado no se anula' USING ERRCODE = '23514';
    END IF;
    NEW.created_at := clock_timestamp();
    RETURN NEW;
END
$$;
CREATE TRIGGER sports_event_voids_guard BEFORE INSERT ON sports_event_voids
    FOR EACH ROW EXECUTE FUNCTION sports_event_voids_guard();

-- Alta de un boleto: la ronda, la cuota y el partido deben cuadrar AHORA (reloj de la base).
CREATE FUNCTION sports_ticket_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r game_rounds%ROWTYPE;
    o sports_odds%ROWTYPE;
    e sports_events%ROWTYPE;
    latest uuid;
BEGIN
    SELECT * INTO r FROM game_rounds WHERE id = NEW.round_id;
    IF NOT FOUND OR r.game_id <> 'futbol_1x2' OR r.state <> 'CREATED' THEN
        RAISE EXCEPTION 'sports_tickets: el boleto exige una ronda nueva de futbol_1x2' USING ERRCODE = '23514';
    END IF;
    IF r.params->>'event_id' IS DISTINCT FROM NEW.event_id OR r.params->>'selection' IS DISTINCT FROM NEW.selection
       OR r.params->>'odds_id' IS DISTINCT FROM NEW.odds_id::text
       OR (r.params->>'odds_x100')::integer IS DISTINCT FROM NEW.odds_x100 THEN
        RAISE EXCEPTION 'sports_tickets: el boleto no coincide con la ronda' USING ERRCODE = '23514';
    END IF;
    -- Sin bloqueo de fila (vc_app no puede escribir partidos): el resultado no puede llegar antes del inicio y el
    -- boleto se cierra 2 minutos antes, así que el partido no cambia de estado entre esta lectura y la confirmación.
    SELECT * INTO e FROM sports_events WHERE id = NEW.event_id;
    IF NOT FOUND OR e.status <> 'scheduled' OR e.commence_time <= clock_timestamp() + interval '2 minutes' THEN
        RAISE EXCEPTION 'sports_tickets: el partido ya no admite apuestas' USING ERRCODE = '23514';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM sports_leagues l WHERE l.sport_key = e.sport_key AND l.enabled)
       OR EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id) THEN
        RAISE EXCEPTION 'sports_tickets: el partido no esta disponible' USING ERRCODE = '23514';
    END IF;
    SELECT id INTO latest FROM sports_odds WHERE event_id = e.id ORDER BY fetched_at DESC, id DESC LIMIT 1;
    SELECT * INTO o FROM sports_odds WHERE id = NEW.odds_id;
    IF NOT FOUND OR o.event_id <> e.id OR o.id <> latest THEN
        RAISE EXCEPTION 'sports_tickets: la cuota ya no es la vigente' USING ERRCODE = '23514';
    END IF;
    IF o.fetched_at < clock_timestamp() - interval '12 hours' THEN
        RAISE EXCEPTION 'sports_tickets: la cuota es demasiado antigua' USING ERRCODE = '23514';
    END IF;
    IF NEW.odds_x100 <> (CASE NEW.selection WHEN 'home' THEN o.home_x100 WHEN 'draw' THEN o.draw_x100 ELSE o.away_x100 END) THEN
        RAISE EXCEPTION 'sports_tickets: la cuota del boleto no es la publicada' USING ERRCODE = '23514';
    END IF;
    NEW.created_at := clock_timestamp();
    RETURN NEW;
END
$$;
CREATE TRIGGER sports_ticket_guard BEFORE INSERT ON sports_tickets FOR EACH ROW EXECUTE FUNCTION sports_ticket_guard();

-- Liquidación y reembolso de un boleto: el pago es exactamente el que da el resultado guardado por vc_sports.
CREATE FUNCTION sports_round_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    r game_rounds%ROWTYPE;
    t sports_tickets%ROWTYPE;
    e sports_events%ROWTYPE;
    expected bigint;
BEGIN
    SELECT * INTO r FROM game_rounds WHERE id = NEW.id;
    IF r.game_id <> 'futbol_1x2' THEN
        RETURN NULL;
    END IF;
    SELECT * INTO t FROM sports_tickets WHERE round_id = r.id;
    IF NOT FOUND THEN
        IF r.state = 'FAILED' THEN
            RETURN NULL;  -- falló antes de crear el boleto: nunca hubo créditos comprometidos
        END IF;
        RAISE EXCEPTION 'game_rounds: una ronda de futbol_1x2 exige su boleto' USING ERRCODE = '23514';
    END IF;
    SELECT * INTO e FROM sports_events WHERE id = t.event_id;
    IF r.state IN ('RUNNING', 'SETTLED') THEN
        IF e.status <> 'completed' THEN
            RAISE EXCEPTION 'game_rounds: el boleto se liquida solo con el resultado del partido' USING ERRCODE = '23514';
        END IF;
        IF r.result IS DISTINCT FROM jsonb_build_object('event_id', e.id, 'home_score', e.home_score,
                                                        'away_score', e.away_score) THEN
            RAISE EXCEPTION 'game_rounds: el resultado del boleto no es el del partido' USING ERRCODE = '23514';
        END IF;
        expected := CASE WHEN t.selection = e.result THEN (r.bet * t.odds_x100) / 100 ELSE 0 END;
        IF r.payout IS DISTINCT FROM expected THEN
            RAISE EXCEPTION 'game_rounds: el pago del boleto (%) no es el que da el resultado (%)', r.payout, expected
                USING ERRCODE = '23514';
        END IF;
    ELSIF r.state = 'REFUNDED' THEN
        IF e.status = 'completed' THEN
            RAISE EXCEPTION 'game_rounds: un boleto con resultado se liquida, no se reembolsa' USING ERRCODE = '23514';
        END IF;
        IF NOT EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id)
           AND e.commence_time > clock_timestamp() - interval '72 hours' THEN
            RAISE EXCEPTION 'game_rounds: el boleto solo se reembolsa si el partido se anula o vence' USING ERRCODE = '23514';
        END IF;
    END IF;
    RETURN NULL;
END
$$;
CREATE CONSTRAINT TRIGGER game_rounds_sports AFTER INSERT OR UPDATE ON game_rounds
    DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION sports_round_guard();

-- ------------------------------------------------------------------------------------------ privilegios
REVOKE ALL ON sports_leagues, sports_events, sports_odds, sports_event_voids, sports_tickets, sports_sync_log,
    sports_sync_requests FROM PUBLIC, vc_app, vc_readonly;
REVOKE ALL ON SEQUENCE sports_sync_log_id_seq, sports_sync_requests_id_seq FROM PUBLIC, vc_app, vc_readonly;

GRANT USAGE ON SCHEMA public TO vc_sports;
GRANT SELECT, INSERT ON sports_leagues TO vc_sports;
GRANT UPDATE (title, updated_at) ON sports_leagues TO vc_sports;
GRANT SELECT, INSERT ON sports_events TO vc_sports;
GRANT UPDATE (home_team, away_team, commence_time, status, home_score, away_score, result, completed_at, updated_at)
    ON sports_events TO vc_sports;
GRANT SELECT, INSERT ON sports_odds TO vc_sports;
GRANT SELECT ON sports_event_voids, sports_tickets TO vc_sports;
GRANT SELECT, INSERT ON sports_sync_log TO vc_sports;
GRANT USAGE ON SEQUENCE sports_sync_log_id_seq TO vc_sports;
GRANT SELECT ON sports_sync_requests TO vc_sports;
GRANT UPDATE (handled_at) ON sports_sync_requests TO vc_sports;

GRANT SELECT ON sports_leagues, sports_events, sports_odds, sports_event_voids, sports_tickets, sports_sync_log,
    sports_sync_requests TO vc_app;
GRANT UPDATE (enabled, updated_at) ON sports_leagues TO vc_app;
GRANT INSERT ON sports_tickets, sports_event_voids, sports_sync_requests TO vc_app;
GRANT USAGE ON SEQUENCE sports_sync_requests_id_seq TO vc_app;

GRANT SELECT ON sports_leagues, sports_events, sports_odds, sports_event_voids, sports_tickets, sports_sync_log,
    sports_sync_requests TO vc_readonly;

REVOKE EXECUTE ON FUNCTION sports_events_guard(), sports_append_only(), sports_event_voids_guard(),
    sports_ticket_guard(), sports_round_guard() FROM PUBLIC;
"""

DOWNGRADE = r"""
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM sports_tickets) AND current_database() NOT LIKE '%\_test' THEN
        RAISE EXCEPTION 'Hay boletos deportivos: la 0014 no se revierte (se perderia su historial)';
    END IF;
END $$;
DROP TRIGGER IF EXISTS game_rounds_sports ON game_rounds;
DROP TABLE sports_sync_requests, sports_sync_log, sports_tickets, sports_event_voids, sports_odds, sports_events,
    sports_leagues;
DROP FUNCTION sports_events_guard(), sports_append_only(), sports_event_voids_guard(), sports_ticket_guard(),
    sports_round_guard();
DELETE FROM game_payout_limits WHERE game_id = 'futbol_1x2';
DELETE FROM role_permissions WHERE permission IN
    ('admin.users.suspend', 'admin.games.manage', 'admin.reports.read', 'admin.sports.manage');
DELETE FROM permissions WHERE name IN
    ('admin.users.suspend', 'admin.games.manage', 'admin.reports.read', 'admin.sports.manage');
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
    for statement in (*_statements(PRECHECK), *_statements(SQL)):
        op.execute(statement)


def downgrade() -> None:
    for statement in _statements(DOWNGRADE):
        op.execute(statement)
