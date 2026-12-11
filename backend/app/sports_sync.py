"""Fase 2 · SINCRONIZADOR DEPORTIVO: el ÚNICO proceso con salida a Internet y con la clave de The Odds API.

Se ejecuta en su propio contenedor (`sports-sync`) con el rol de base de datos `vc_sports`: puede escribir ligas,
partidos, cuotas y resultados, y NADA más (ni billetera, ni rondas, ni usuarios). La aplicación web no importa este
módulo (lo exige import-linter).

Presupuesto del plan gratuito (500 créditos al mes):
  * /sports y /events no consumen créditos: ligas cada día y calendario cada hora.
  * /odds cuesta 2 créditos por liga (mercados h2h y totals, una región): cada 10 horas por liga activa.
  * /scores con daysFrom=3 cuesta 2 créditos por liga: cada 3 horas y SOLO si hay boletos esperando resultado.
  * Si quedan menos de `sports_reserve_credits` créditos, solo se piden resultados (para liquidar lo ya apostado).
La clave viaja en la cabecera `x-api-key`, nunca en la URL ni en los registros.
"""

import asyncio
import http.client
import json
import logging
import ssl
import sys
import urllib.parse
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.logging import configure_logging
from app.db.session import get_sessionmaker
from app.modules.games.futbol.game import outcome_of
from app.modules.sports import odds as op

log = logging.getLogger("vogel.sports_sync")
MAX_BODY = 8 * 1024 * 1024
TICK_SECONDS = 60
SPORTS_INTERVAL = timedelta(hours=24)


@dataclass
class Reply:
    status: int
    body: Any
    credits_last: int | None
    credits_used: int | None
    credits_remaining: int | None
    error: str = ""


def _int(v: str | None) -> int | None:
    try:
        return int(float(v)) if v is not None else None
    except ValueError:
        return None


def read_key() -> str:
    try:
        key = Path(get_settings().odds_api_key_file).read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return key if 8 <= len(key) <= 128 and key.isalnum() else ""


def _meta(h: Any) -> tuple[int | None, int | None, int | None]:
    return _int(h.get("x-requests-last")), _int(h.get("x-requests-used")), _int(h.get("x-requests-remaining"))


def http_get(path: str, params: dict[str, str], key: str) -> Reply:
    """GET a The Odds API. Solo HTTPS (verificación TLS estándar) al anfitrión configurado; tamaño acotado."""
    base = urllib.parse.urlsplit(get_settings().odds_api_base)
    if base.scheme != "https" or not base.hostname or not path.startswith("/v4/"):
        return Reply(0, None, None, None, None, "base del proveedor no valida")
    conn = http.client.HTTPSConnection(
        base.hostname, base.port or 443, timeout=20, context=ssl.create_default_context()
    )
    try:
        conn.request(
            "GET",
            f"{path}?{urllib.parse.urlencode(params)}",
            headers={"x-api-key": key, "Accept": "application/json", "User-Agent": "vogel-casino-local/1.0"},
        )
        resp = conn.getresponse()
        raw = resp.read(MAX_BODY + 1)
        meta = _meta(resp.headers)
        if resp.status != 200:  # noqa: PLR2004
            return Reply(resp.status, None, *meta, f"HTTP {resp.status}")
        if len(raw) > MAX_BODY:
            return Reply(resp.status, None, *meta, "respuesta demasiado grande")
        return Reply(resp.status, json.loads(raw.decode("utf-8")), *meta)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        return Reply(0, None, None, None, None, type(exc).__name__)
    finally:
        conn.close()


async def _log(
    db: AsyncSession, kind: str, sport: str | None, rep: Reply | None, ok: bool, items: int, detail: str
) -> None:
    await db.execute(
        text(
            "INSERT INTO sports_sync_log (kind, sport_key, ok, http_status, credits_last, credits_used, credits_remaining, items, detail) "
            "VALUES (:k, :s, :ok, :h, :cl, :cu, :cr, :n, :d)"
        ),
        {
            "k": kind, "s": sport, "ok": ok, "h": rep.status if rep else None,
            "cl": rep.credits_last if rep else None, "cu": rep.credits_used if rep else None,
            "cr": rep.credits_remaining if rep else None, "n": items, "d": detail[:500],
        },
    )  # fmt: skip


async def _last_ok(db: AsyncSession, kind: str, sport: str | None) -> datetime | None:
    value: datetime | None = (
        await db.execute(
            text("SELECT max(at) FROM sports_sync_log WHERE kind = :k AND ok AND sport_key IS NOT DISTINCT FROM :s"),
            {"k": kind, "s": sport},
        )
    ).scalar_one()
    return value


async def _last_try(db: AsyncSession, kind: str, sport: str | None) -> datetime | None:
    """Último intento, bueno o fallido: tras un error (clave, créditos, red) se espera el intervalo normal, para no
    gastar créditos reintentando cada minuto."""
    value: datetime | None = (
        await db.execute(
            text("SELECT max(at) FROM sports_sync_log WHERE kind = :k AND sport_key IS NOT DISTINCT FROM :s"),
            {"k": kind, "s": sport},
        )
    ).scalar_one()
    return value


async def credits_remaining(db: AsyncSession) -> int | None:
    return (
        await db.execute(
            text(
                "SELECT credits_remaining FROM sports_sync_log WHERE credits_remaining IS NOT NULL ORDER BY at DESC, id DESC LIMIT 1"
            )
        )
    ).scalar_one_or_none()


# ---------------------------------------------------------------------------------------------- escritura de datos
async def upsert_event(db: AsyncSession, ev: op.OddsEvent | op.ScoreEvent) -> bool:
    """Alta o actualización de un partido aún sin resultado. Devuelve False si la base lo rechaza (p. ej. cambio de
    equipos con boletos): ese partido se deja como estaba y se registra."""
    try:
        async with db.begin_nested():
            await db.execute(
                text(
                    "INSERT INTO sports_events (id, sport_key, home_team, away_team, commence_time) VALUES (:i, :s, :h, :a, :c) "
                    "ON CONFLICT (id) DO UPDATE SET home_team = EXCLUDED.home_team, away_team = EXCLUDED.away_team, "
                    "commence_time = EXCLUDED.commence_time "
                    "WHERE sports_events.status = 'scheduled' AND (sports_events.home_team, sports_events.away_team, "
                    "sports_events.commence_time) IS DISTINCT FROM (EXCLUDED.home_team, EXCLUDED.away_team, EXCLUDED.commence_time)"
                ),
                {"i": ev.id, "s": ev.sport_key, "h": ev.home_team, "a": ev.away_team, "c": op.as_utc(ev.commence_time)},
            )
    except Exception:  # noqa: BLE001 - una fila rechazada por las reglas de la base no detiene la sincronización
        log.warning("partido_rechazado", extra={"event": "sports_event_rejected", "id": ev.id})
        return False
    return True


async def store_odds(db: AsyncSession, ev: op.OddsEvent) -> bool:
    c = op.consensus(ev)
    if c is None or not await upsert_event(db, ev):
        return False
    try:
        async with db.begin_nested():
            await db.execute(
                text(
                    "INSERT INTO sports_odds (event_id, home_x100, draw_x100, away_x100, bookmakers, source, source_digest) "
                    "SELECT :e, :h, :d, :a, :n, CAST(:src AS jsonb), :dg FROM sports_events "
                    "WHERE id = :e AND status = 'scheduled' AND commence_time > clock_timestamp()"
                ),
                {"e": ev.id, "h": c.home_x100, "d": c.draw_x100, "a": c.away_x100, "n": c.bookmakers,
                 "src": op.canonical(c.source).decode(), "dg": c.digest},
            )  # fmt: skip
    except Exception:  # noqa: BLE001
        log.warning("cuota_rechazada", extra={"event": "sports_odds_rejected", "id": ev.id})
        return False
    return True


async def store_totals(db: AsyncSession, ev: op.OddsEvent) -> bool:
    """Cuotas de más/menos goles: TODAS las líneas de un partido en un mismo lote (misma hora `fetched_at`). La vigente
    de cada línea es la del último lote. El partido ya quedó dado de alta por `store_odds` (o se da de alta aquí)."""
    lines = op.totals_lines(ev)
    if not lines or not await upsert_event(db, ev):
        return False
    rows = [
        {"p": c.point_x100, "o": c.over_x100, "u": c.under_x100, "n": c.bookmakers, "src": c.source,
         "dg": c.digest.hex()}
        for c in lines
    ]  # fmt: skip
    try:
        async with db.begin_nested():
            await db.execute(
                text(
                    "INSERT INTO sports_totals (event_id, fetched_at, point_x100, over_x100, under_x100, bookmakers, "
                    "source, source_digest) "
                    "SELECT :e, ts.t, x.p, x.o, x.u, x.n, x.src, decode(x.dg, 'hex') "
                    "FROM (SELECT clock_timestamp() AS t) ts, "
                    "jsonb_to_recordset(CAST(:rows AS jsonb)) AS x(p integer, o integer, u integer, n integer, "
                    "src jsonb, dg text) "
                    "WHERE EXISTS (SELECT 1 FROM sports_events WHERE id = :e AND status = 'scheduled' "
                    "AND commence_time > clock_timestamp())"
                ),
                {"e": ev.id, "rows": op.canonical(rows).decode()},
            )
    except Exception:  # noqa: BLE001
        log.warning("cuota_goles_rechazada", extra={"event": "sports_totals_rejected", "id": ev.id})
        return False
    return True


async def store_score(db: AsyncSession, ev: op.ScoreEvent) -> bool:
    score = op.final_score(ev)
    if score is None:
        return False
    try:
        async with db.begin_nested():
            res = await db.execute(
                text(
                    "UPDATE sports_events SET status = 'completed', home_score = :h, away_score = :a, "
                    "result = :r, "
                    "completed_at = clock_timestamp() "
                    "WHERE id = :i AND status = 'scheduled' AND home_team = :ht AND away_team = :at"
                ),
                {
                    "i": ev.id,
                    "h": score[0],
                    "a": score[1],
                    "r": outcome_of(*score),
                    "ht": ev.home_team,
                    "at": ev.away_team,
                },
            )
    except Exception:  # noqa: BLE001 - p. ej. partido anulado por un administrador: se queda anulado
        log.warning("resultado_rechazado", extra={"event": "sports_score_rejected", "id": ev.id})
        return False
    return (res.rowcount or 0) > 0  # type: ignore[attr-defined]


# ---------------------------------------------------------------------------------------------- tareas
async def sync_sports(db: AsyncSession, key: str) -> None:
    rep = await asyncio.to_thread(http_get, "/v4/sports", {}, key)
    if rep.body is None:
        await _log(db, "sports", None, rep, False, 0, rep.error or "sin datos")
        return
    n = 0
    for sp in op.parse_list(op.Sport, rep.body):
        if not sp.key.startswith("soccer_") or sp.has_outrights or not sp.title:
            continue
        await db.execute(
            text(
                "INSERT INTO sports_leagues (sport_key, title) VALUES (:k, :t) ON CONFLICT (sport_key) "
                "DO UPDATE SET title = EXCLUDED.title, updated_at = clock_timestamp() WHERE sports_leagues.title <> EXCLUDED.title"
            ),
            {"k": sp.key, "t": sp.title[:120]},
        )
        n += 1
    await _log(db, "sports", None, rep, True, n, "ligas de futbol")


async def sync_events(db: AsyncSession, key: str, sport: str) -> None:
    rep = await asyncio.to_thread(http_get, f"/v4/sports/{sport}/events", {"dateFormat": "iso"}, key)
    if rep.body is None:
        await _log(db, "events", sport, rep, False, 0, rep.error or "sin datos")
        return
    n = 0
    for ev in op.parse_list(op.OddsEvent, rep.body):
        if ev.sport_key == sport and await upsert_event(db, ev):
            n += 1
    await _log(db, "events", sport, rep, True, n, "calendario")


async def sync_odds(db: AsyncSession, key: str, sport: str) -> None:
    params = {
        "regions": get_settings().odds_api_region,
        "markets": "h2h,totals",
        "oddsFormat": "decimal",
        "dateFormat": "iso",
    }
    rep = await asyncio.to_thread(http_get, f"/v4/sports/{sport}/odds", params, key)
    if rep.body is None:
        await _log(db, "odds", sport, rep, False, 0, rep.error or "sin datos")
        return
    n = goals = 0
    for ev in op.parse_list(op.OddsEvent, rep.body):
        if ev.sport_key != sport:
            continue
        if await store_odds(db, ev):
            n += 1
        if await store_totals(db, ev):
            goals += 1
    await _log(db, "odds", sport, rep, True, n, f"cuotas 1X2 y {goals} de goles")


async def sync_scores(db: AsyncSession, key: str, sport: str) -> None:
    rep = await asyncio.to_thread(http_get, f"/v4/sports/{sport}/scores", {"daysFrom": "3", "dateFormat": "iso"}, key)
    if rep.body is None:
        await _log(db, "scores", sport, rep, False, 0, rep.error or "sin datos")
        return
    n = 0
    for ev in op.parse_list(op.ScoreEvent, rep.body):
        if ev.sport_key == sport and await store_score(db, ev):
            n += 1
    await _log(db, "scores", sport, rep, True, n, "resultados")


async def leagues_waiting_scores(db: AsyncSession) -> list[str]:
    """Ligas con boletos en partidos que ya debieron terminar (1 h 50 min tras el inicio) y aún sin resultado."""
    rows = await db.execute(
        text(
            "SELECT DISTINCT e.sport_key FROM sports_events e "
            "JOIN sports_leagues l ON l.sport_key = e.sport_key "
            "WHERE e.status = 'scheduled' AND e.commence_time < clock_timestamp() - interval '110 minutes' "
            "AND e.commence_time > clock_timestamp() - interval '72 hours' "
            "AND NOT EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id) "
            "AND (EXISTS (SELECT 1 FROM sports_tickets t WHERE t.event_id = e.id) "
            "OR EXISTS (SELECT 1 FROM sports_slip_legs s WHERE s.event_id = e.id)) ORDER BY 1"
        )
    )
    return [r[0] for r in rows.all()]


async def tick(now: datetime | None = None) -> None:
    s = get_settings()
    now = now or datetime.now(UTC)
    key = read_key()
    async with get_sessionmaker()() as db:
        pending = (
            await db.execute(
                text("SELECT id, kind FROM sports_sync_requests WHERE handled_at IS NULL ORDER BY id LIMIT 10")
            )
        ).all()
        if not key:
            last = await _last_ok(db, "config", None)
            if last is None or now - last > timedelta(hours=6):
                await _log(db, "config", None, None, True, 0, "sin clave del proveedor: modulo deportivo en espera")
            for rid, _ in pending:
                await db.execute(
                    text("UPDATE sports_sync_requests SET handled_at = clock_timestamp() WHERE id = :i"), {"i": rid}
                )
            await db.commit()
            return
        forced = {k for _, k in pending}
        leagues = [
            r[0]
            for r in (await db.execute(text("SELECT sport_key FROM sports_leagues WHERE enabled ORDER BY 1"))).all()
        ]
        remaining = await credits_remaining(db)
        low = remaining is not None and remaining < s.sports_reserve_credits
        empty = remaining is not None and remaining < 3

        last = await _last_ok(db, "sports", None)
        if last is None or now - last > SPORTS_INTERVAL:
            await sync_sports(db, key)
            await db.commit()
        for sport in leagues:
            last = await _last_try(db, "events", sport)
            if "events" in forced or last is None or now - last > timedelta(minutes=s.sports_events_interval_minutes):
                await sync_events(db, key, sport)
                await db.commit()
            last = await _last_try(db, "odds", sport)
            due = last is None or now - last > timedelta(minutes=s.sports_odds_interval_minutes)
            if ("odds" in forced or due) and not low:
                await sync_odds(db, key, sport)
                await db.commit()
        for sport in await leagues_waiting_scores(db):
            last = await _last_try(db, "scores", sport)
            due = last is None or now - last > timedelta(minutes=s.sports_scores_interval_minutes)
            if ("scores" in forced or due) and not empty:
                await sync_scores(db, key, sport)
                await db.commit()
        for rid, _ in pending:
            await db.execute(
                text("UPDATE sports_sync_requests SET handled_at = clock_timestamp() WHERE id = :i"), {"i": rid}
            )
        await db.commit()


async def main() -> None:
    configure_logging()
    log.info("sincronizador_deportivo_iniciado", extra={"event": "sports_sync_started"})
    while True:
        try:
            await tick()
        except Exception:  # noqa: BLE001 - un fallo (red, base) se registra y se reintenta en el siguiente ciclo
            log.exception("sincronizacion_fallida")
        await asyncio.sleep(TICK_SECONDS)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        sys.exit(0)
