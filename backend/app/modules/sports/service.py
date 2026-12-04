"""Apuestas deportivas en el backend (rol `vc_app`): consulta de partidos, compra de boletos, liquidación y anulación.

El backend NO escribe partidos, cuotas ni resultados (solo `vc_sports` puede). Un boleto es una ronda del motor
(`futbol_1x2`): la reserva, la liquidación y el reembolso pasan por el ledger con las mismas reglas que los juegos, y la
base de datos comprueba la cuota al comprar y el pago al liquidar (migración 0014).
"""

import functools
import json
import logging
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit import service as audit
from app.modules.game_engine.engine import Engine, canonical, request_fingerprint, round_digest, round_id_for
from app.modules.game_engine.errors import GameEngineError, GameUnavailable, InvalidBet, RoundNotFound
from app.modules.game_engine.models import GameRound, GameVersion
from app.modules.games.futbol import boleto as slipgame
from app.modules.games.futbol.boleto import FootballSlipGame, SlipParams, leg_outcome
from app.modules.games.futbol.game import GAME_ID, MAX_STAKE, MIN_STAKE, VARIANT_ID, FootballGame, TicketParams
from app.modules.sports import odds as odds_model
from app.modules.wallet import ledger, service
from app.modules.wallet.service import OpMeta

log = logging.getLogger("vogel.sports")

CLOSE_BEFORE_SECONDS = 120
MAX_ODDS_AGE_HOURS = 12
VOID_AFTER_HOURS = 72
MAX_OPEN_TICKETS = 30


class OddsChanged(GameEngineError):
    code = "odds_changed"
    status = 409

    def __init__(self, current: dict[str, Any] | None) -> None:
        super().__init__("la cuota cambio")
        self.current = current


class EventClosed(GameEngineError):
    code = "event_closed"
    status = 409


class TooManyOpenTickets(GameEngineError):
    code = "too_many_open_tickets"
    status = 409


@dataclass(frozen=True)
class TicketRequest:
    event_id: str
    selection: str
    odds_id: str
    odds_x100: int
    stake: int


@dataclass(frozen=True)
class SlipLegRequest:
    event_id: str
    market: str
    selection: str
    odds_id: str
    odds_x100: int
    point_x100: int | None
    totals_id: str | None = None  # solo combo (ganador + goles del mismo partido)


@dataclass(frozen=True)
class SlipRequest:
    legs: list[SlipLegRequest]
    stake: int


_EVENTS_SQL = """
SELECT e.id, e.sport_key, l.title, e.home_team, e.away_team, e.commence_time,
       o.id AS odds_id, o.home_x100, o.draw_x100, o.away_x100, o.bookmakers, o.fetched_at,
       tl.lines AS totals_lines
FROM sports_events e
JOIN sports_leagues l ON l.sport_key = e.sport_key AND l.enabled
JOIN LATERAL (SELECT * FROM sports_odds so WHERE so.event_id = e.id ORDER BY so.fetched_at DESC, so.id DESC LIMIT 1) o ON true
LEFT JOIN LATERAL (
    SELECT jsonb_agg(jsonb_build_object('id', st.id::text, 'point_x100', st.point_x100, 'over', st.over_x100,
                                        'under', st.under_x100, 'bookmakers', st.bookmakers,
                                        'modeled', (st.source -> 0 ->> 'model') IS NOT NULL) ORDER BY st.point_x100) AS lines
    FROM sports_totals st
    WHERE st.event_id = e.id
      AND st.fetched_at = (SELECT max(s2.fetched_at) FROM sports_totals s2 WHERE s2.event_id = e.id)
      AND st.fetched_at > clock_timestamp() - make_interval(hours => :age)
) tl ON true
WHERE e.status = 'scheduled'
  AND e.commence_time > clock_timestamp() + make_interval(secs => :close)
  AND o.fetched_at > clock_timestamp() - make_interval(hours => :age)
  AND NOT EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id)
  {extra}
ORDER BY e.commence_time, e.id
LIMIT :limit
"""


def _with_combos(r: Any) -> list[dict[str, Any]]:
    """Líneas de goles con la cuota de cada combinación ganador + goles del mismo partido (ver odds.combo_prices)."""
    out = []
    for t in r.totals_lines or []:
        line = dict(t)
        line["combo"] = odds_model.combo_prices(
            r.home_x100, r.draw_x100, r.away_x100, int(t["point_x100"]), int(t["over"]), int(t["under"])
        )
        out.append(line)
    return out


def _event_row(r: Any) -> dict[str, Any]:
    return {
        "id": r.id, "sport_key": r.sport_key, "league": r.title, "home_team": r.home_team, "away_team": r.away_team,
        "commence_time": r.commence_time,
        "odds": {"id": str(r.odds_id), "home": r.home_x100, "draw": r.draw_x100, "away": r.away_x100,
                 "bookmakers": r.bookmakers, "fetched_at": r.fetched_at},
        "totals": _with_combos(r),  # una entrada por línea de goles (0,5 a 6,5), de menor a mayor
    }  # fmt: skip


async def open_events(db: AsyncSession, *, limit: int = 120, event_id: str | None = None) -> list[dict[str, Any]]:
    extra = "AND e.id = :eid" if event_id else ""
    params: dict[str, Any] = {"close": CLOSE_BEFORE_SECONDS, "age": MAX_ODDS_AGE_HOURS, "limit": limit}
    if event_id:
        params["eid"] = event_id
    rows = (await db.execute(text(_EVENTS_SQL.format(extra=extra)), params)).all()
    return [_event_row(r) for r in rows]


async def recent_results(db: AsyncSession, *, limit: int = 20) -> list[dict[str, Any]]:
    rows = (
        await db.execute(
            text(
                "SELECT e.id, l.title, e.home_team, e.away_team, e.commence_time, e.home_score, e.away_score, e.result "
                "FROM sports_events e JOIN sports_leagues l ON l.sport_key = e.sport_key "
                "WHERE e.status = 'completed' ORDER BY e.commence_time DESC LIMIT :n"
            ),
            {"n": limit},
        )
    ).all()
    return [
        {"id": r.id, "league": r.title, "home_team": r.home_team, "away_team": r.away_team,
         "commence_time": r.commence_time, "home_score": r.home_score, "away_score": r.away_score, "result": r.result}
        for r in rows
    ]  # fmt: skip


async def provider_status(db: AsyncSession) -> dict[str, Any]:
    last = (
        await db.execute(
            text(
                "SELECT kind, ok, detail, at, credits_remaining FROM sports_sync_log ORDER BY at DESC, id DESC LIMIT 1"
            )
        )
    ).first()
    last_data = (
        await db.execute(text("SELECT max(at) FROM sports_sync_log WHERE ok AND kind IN ('odds','events','scores')"))
    ).scalar_one()
    configured = last is not None and not (last.kind == "config" and "sin clave" in last.detail)
    return {
        "provider": "The Odds API",
        "provider_url": "https://the-odds-api.com",
        "configured": configured and last_data is not None,
        "last_update": last_data,
        "last_message": None if last is None else last.detail,
    }


# ---------------------------------------------------------------------------------------------- boletos
def _ticket_view(r: Any) -> dict[str, Any]:
    status = {"RESERVED": "open", "SETTLED": "won" if (r.payout or 0) > 0 else "lost", "REFUNDED": "void"}.get(
        r.state, r.state.lower()
    )
    return {
        "id": str(r.id), "status": status, "state": r.state, "stake": r.bet, "selection": r.selection,
        "odds_x100": r.odds_x100, "potential_payout": r.bet * r.odds_x100 // 100, "payout": r.payout,
        "created_at": r.created_at, "resolved_at": r.resolved_at,
        "event": {"id": r.event_id, "league": r.title, "home_team": r.home_team, "away_team": r.away_team,
                  "commence_time": r.commence_time, "home_score": r.home_score, "away_score": r.away_score,
                  "result": r.result, "voided": r.voided},
    }  # fmt: skip


_TICKETS_SQL = """
SELECT g.id, g.state, g.bet, g.payout, g.created_at, g.resolved_at, t.selection, t.odds_x100, t.event_id, l.title,
       e.home_team, e.away_team, e.commence_time, e.home_score, e.away_score, e.result,
       EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id) AS voided
FROM sports_tickets t
JOIN game_rounds g ON g.id = t.round_id
JOIN sports_events e ON e.id = t.event_id
JOIN sports_leagues l ON l.sport_key = e.sport_key
WHERE {where}
ORDER BY g.created_at DESC, g.id DESC
LIMIT :limit
"""


async def my_tickets(db: AsyncSession, user_id: uuid.UUID, *, limit: int = 50) -> list[dict[str, Any]]:
    rows = (await db.execute(text(_TICKETS_SQL.format(where="g.user_id = :u")), {"u": user_id, "limit": limit})).all()
    return [_ticket_view(r) for r in rows]


async def _ticket(db: AsyncSession, round_id: uuid.UUID) -> dict[str, Any]:
    r = (await db.execute(text(_TICKETS_SQL.format(where="g.id = :r")), {"r": round_id, "limit": 1})).one()
    return _ticket_view(r)


class SportsBook:
    def __init__(self, engine: Engine) -> None:
        self._engine = engine

    def _game(self) -> FootballGame:
        game = self._engine.registry.latest(GAME_ID, VARIANT_ID)
        if not isinstance(game, FootballGame):
            raise GameUnavailable("el modulo deportivo no esta disponible")
        return game

    async def place(
        self, user_id: uuid.UUID, req: TicketRequest, key: str, meta: OpMeta
    ) -> tuple[dict[str, Any], bool]:
        from app.modules.game_engine.engine import KEY_RE  # noqa: PLC0415

        if not KEY_RE.fullmatch(key):
            raise InvalidBet("clave de idempotencia no valida", code="idempotency_key_invalid")
        try:
            return await self._engine._transact(lambda db: self._place_tx(db, user_id, req, key, meta))  # noqa: SLF001
        except GameEngineError as exc:
            await self._engine._audit_rejection(user_id, exc.code, meta, GAME_ID)  # noqa: SLF001
            raise

    async def _place_tx(
        self, db: AsyncSession, user_id: uuid.UUID, req: TicketRequest, key: str, meta: OpMeta
    ) -> tuple[dict[str, Any], bool]:
        await ledger.lock_wallet(db, user_id)
        game = self._game()
        try:
            params: TicketParams = game.parse_params(
                {
                    "event_id": req.event_id,
                    "selection": req.selection,
                    "odds_id": req.odds_id,
                    "odds_x100": req.odds_x100,
                }
            )
        except ValueError as exc:
            raise InvalidBet("parametros de apuesta no validos") from exc
        normalized = params.model_dump(mode="json")
        fingerprint = request_fingerprint(GAME_ID, VARIANT_ID, req.stake, normalized)
        existing = (
            await db.execute(select(GameRound).where(GameRound.user_id == user_id, GameRound.idempotency_key == key))
        ).scalar_one_or_none()
        if existing is not None:
            if bytes(existing.request_fingerprint) != fingerprint or existing.game_id != GAME_ID:
                from app.modules.wallet.errors import IdempotencyConflict  # noqa: PLC0415

                raise IdempotencyConflict("la clave ya se uso con otra apuesta")
            return await _ticket(db, existing.id), True
        gv, _cat = await self._engine._published(db, game)  # noqa: SLF001 - misma comprobación de catálogo y huella
        if not MIN_STAKE <= req.stake <= MAX_STAKE:
            raise InvalidBet(f"la apuesta debe estar entre {MIN_STAKE} y {MAX_STAKE}", code="bet_out_of_range")
        current = await open_events(db, limit=1, event_id=req.event_id)
        if not current:
            raise EventClosed("el partido ya no admite apuestas")
        odds = current[0]["odds"]
        if odds["id"] != req.odds_id or odds[req.selection] != req.odds_x100:
            raise OddsChanged(current[0])
        open_n = (
            await db.execute(
                text(
                    "SELECT count(*) FROM game_rounds WHERE user_id = :u AND state = 'RESERVED' "
                    "AND game_id IN ('futbol_1x2', 'futbol_boleto')"
                ),
                {"u": user_id},
            )
        ).scalar_one()
        if open_n >= MAX_OPEN_TICKETS:
            raise TooManyOpenTickets("demasiados boletos abiertos")
        rid = round_id_for(user_id, key)
        await db.execute(
            insert(GameRound).values(
                id=rid, user_id=user_id, game_version_id=gv.id, game_id=gv.game_id, variant_id=gv.variant_id,
                rules_version=gv.rules_version, paytable_version=gv.paytable_version, state="CREATED", bet=req.stake,
                params=normalized, idempotency_key=key, request_fingerprint=fingerprint,
            )
        )  # fmt: skip
        await db.execute(
            text(
                "INSERT INTO sports_tickets (round_id, event_id, odds_id, selection, odds_x100) "
                "VALUES (:r, :e, CAST(:o AS uuid), :s, :x)"
            ),
            {"r": rid, "e": req.event_id, "o": req.odds_id, "s": req.selection, "x": req.odds_x100},
        )
        await self._engine._set_state(db, rid, "VALIDATED")  # noqa: SLF001
        await ledger.post(db, service.build_reserve(user_id, req.stake, rid, key=f"reserve:{rid}", meta=meta))
        await self._engine._set_state(db, rid, "RESERVED")  # noqa: SLF001
        await self._engine._audit(  # noqa: SLF001
            db, user_id, "game.round_reserved", rid, meta,
            {"round_id": str(rid), "game_id": gv.game_id, "variant_id": gv.variant_id, "game_version": gv.game_version,
             "rules_version": gv.rules_version, "paytable_version": gv.paytable_version, "bet": req.stake,
             "event_id": req.event_id, "selection": req.selection, "odds_x100": req.odds_x100},
        )  # fmt: skip
        return await _ticket(db, rid), False

    # ------------------------------------------------------------------------------------------ liquidación
    async def settle_due(self) -> dict[str, int]:
        """Liquida los boletos de partidos con resultado y reembolsa los de partidos anulados o vencidos. Idempotente."""
        async with self._engine._sessions()() as db:  # noqa: SLF001
            rows = (
                await db.execute(
                    text(
                        "SELECT g.id, e.status, (EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id) "
                        "OR e.commence_time < clock_timestamp() - make_interval(hours => :h)) AS void "
                        "FROM game_rounds g JOIN sports_tickets t ON t.round_id = g.id JOIN sports_events e ON e.id = t.event_id "
                        "WHERE g.state = 'RESERVED' AND (e.status = 'completed' OR EXISTS (SELECT 1 FROM sports_event_voids v "
                        "WHERE v.event_id = e.id) OR e.commence_time < clock_timestamp() - make_interval(hours => :h)) "
                        "ORDER BY g.created_at LIMIT 500"
                    ),
                    {"h": VOID_AFTER_HOURS},
                )
            ).all()
        done = {"settled": 0, "refunded": 0, "errors": 0}
        for rid, status, void in rows:
            try:
                if status == "completed":
                    await self._engine._transact(functools.partial(self._settle_tx, rid=rid))  # noqa: SLF001
                    done["settled"] += 1
                elif void:
                    await self._engine.refund(rid, reason="sports_void")
                    done["refunded"] += 1
            except Exception:  # noqa: BLE001 - un boleto con problema se registra; los demás siguen
                done["errors"] += 1
                log.exception("boleto_no_liquidado", extra={"event": "sports_settle_failed", "round": str(rid)})
        slips = await self.settle_slips()
        return {k: done[k] + slips[k] for k in done}

    async def _settle_tx(self, db: AsyncSession, rid: uuid.UUID) -> None:
        owner = (await db.execute(select(GameRound.user_id).where(GameRound.id == rid))).scalar_one_or_none()
        if owner is None:
            raise RoundNotFound("la ronda no existe")
        await ledger.lock_wallet(db, owner)
        row = (
            await db.execute(
                select(GameRound).where(GameRound.id == rid).with_for_update().execution_options(populate_existing=True)
            )
        ).scalar_one()
        if row.state != "RESERVED":
            return  # ya liquidado o reembolsado por otra ejecución
        ev = (
            await db.execute(
                text(
                    "SELECT e.id, e.home_score, e.away_score, e.status FROM sports_tickets t "
                    "JOIN sports_events e ON e.id = t.event_id WHERE t.round_id = :r"
                ),
                {"r": rid},
            )
        ).one()
        if ev.status != "completed":
            return
        gv = (await db.execute(select(GameVersion).where(GameVersion.id == row.game_version_id))).scalar_one()
        game = self._engine.registry.get_exact(
            (gv.game_id, gv.variant_id, gv.game_version, gv.rules_version, gv.paytable_version)
        )
        if not isinstance(game, FootballGame) or game.spec.spec_hash() != bytes(gv.spec_hash):
            raise GameUnavailable("la version exacta de esta ronda no esta disponible")
        params = game.parse_params(dict(row.params))
        raw = {"event_id": ev.id, "home_score": ev.home_score, "away_score": ev.away_score}
        evaluation = game.evaluate(params, raw)
        gross = game.payout(row.bet, params, evaluation)
        eval_json = json.loads(canonical(evaluation.model_dump(mode="json")))
        digest = round_digest(rid, bytes(gv.spec_hash), row.bet, dict(row.params), raw, eval_json, gross)
        meta = OpMeta(actor_type="system", actor_id="sportsbook")
        await self._engine._set_state(  # noqa: SLF001
            db,
            rid,
            "RUNNING",
            result=raw,
            evaluation=eval_json,
            payout=gross,
            net=gross - row.bet,
            result_digest=digest,
        )
        await ledger.post(db, service.build_settle(owner, rid, gross, key=f"settle:{rid}", meta=meta))
        await self._engine._set_state(db, rid, "SETTLED", resolved_at=func.clock_timestamp())  # noqa: SLF001
        await self._engine._audit(  # noqa: SLF001
            db, owner, "game.round_settled", rid, meta,
            {"round_id": str(rid), "game_id": gv.game_id, "game_version": gv.game_version, "bet": row.bet,
             "payout": gross, "net": gross - row.bet, "outcome": evaluation.outcome, "result_digest": digest.hex()},
        )  # fmt: skip

    # ------------------------------------------------------------------------------------------ boletos (parlay)
    def _slip_game(self) -> FootballSlipGame:
        game = self._engine.registry.latest(slipgame.GAME_ID, slipgame.VARIANT_ID)
        if not isinstance(game, FootballSlipGame):
            raise GameUnavailable("el modulo deportivo no esta disponible")
        return game

    async def place_slip(
        self, user_id: uuid.UUID, req: SlipRequest, key: str, meta: OpMeta
    ) -> tuple[dict[str, Any], bool]:
        from app.modules.game_engine.engine import KEY_RE  # noqa: PLC0415

        if not KEY_RE.fullmatch(key):
            raise InvalidBet("clave de idempotencia no valida", code="idempotency_key_invalid")
        try:
            return await self._engine._transact(lambda db: self._place_slip_tx(db, user_id, req, key, meta))  # noqa: SLF001
        except GameEngineError as exc:
            await self._engine._audit_rejection(user_id, exc.code, meta, slipgame.GAME_ID)  # noqa: SLF001
            raise

    async def _place_slip_tx(
        self, db: AsyncSession, user_id: uuid.UUID, req: SlipRequest, key: str, meta: OpMeta
    ) -> tuple[dict[str, Any], bool]:
        await ledger.lock_wallet(db, user_id)
        game = self._slip_game()
        legs = [
            {"event_id": leg.event_id, "market": leg.market, "selection": leg.selection, "odds_id": leg.odds_id,
             "odds_x100": leg.odds_x100, "point_x100": leg.point_x100,
             **({"totals_id": leg.totals_id} if leg.market == "combo" else {})}  # 1X2 y goles: igual que en 1.0.0
            for leg in req.legs
        ]  # fmt: skip
        try:
            total = slipgame.total_odds_x100([leg.odds_x100 for leg in req.legs])
            params: SlipParams = game.parse_params({"legs": legs, "total_odds_x100": total})
        except (ValueError, TypeError) as exc:
            raise InvalidBet("selecciones no validas", code="invalid_slip") from exc
        normalized = params.model_dump(mode="json")
        fingerprint = request_fingerprint(slipgame.GAME_ID, slipgame.VARIANT_ID, req.stake, normalized)
        existing = (
            await db.execute(select(GameRound).where(GameRound.user_id == user_id, GameRound.idempotency_key == key))
        ).scalar_one_or_none()
        if existing is not None:
            if bytes(existing.request_fingerprint) != fingerprint or existing.game_id != slipgame.GAME_ID:
                from app.modules.wallet.errors import IdempotencyConflict  # noqa: PLC0415

                raise IdempotencyConflict("la clave ya se uso con otra apuesta")
            return await _slip(db, existing.id), True
        gv, _cat = await self._engine._published(db, game)  # noqa: SLF001
        if not slipgame.MIN_STAKE <= req.stake <= slipgame.MAX_STAKE:
            raise InvalidBet(
                f"la apuesta debe estar entre {slipgame.MIN_STAKE} y {slipgame.MAX_STAKE}", code="bet_out_of_range"
            )
        for leg in params.legs:
            current = await open_events(db, limit=1, event_id=leg.event_id)
            if not current:
                raise EventClosed("el partido ya no admite apuestas")
            ev = current[0]
            if leg.market == "h2h":
                ok = ev["odds"]["id"] == leg.odds_id and ev["odds"][leg.selection] == leg.odds_x100
            elif leg.market == "combo":  # el precio lo calcula el servidor con las cuotas vigentes, nunca el cliente
                ok = ev["odds"]["id"] == leg.odds_id and any(
                    (t["id"], t["point_x100"], t["combo"].get(leg.selection))
                    == (leg.totals_id, leg.point_x100, leg.odds_x100)
                    for t in ev["totals"]
                )
            else:
                ok = any(
                    (t["id"], t["point_x100"], t[leg.selection]) == (leg.odds_id, leg.point_x100, leg.odds_x100)
                    for t in ev["totals"]
                )
            if not ok:
                raise OddsChanged(ev)
        open_n = (
            await db.execute(
                text(
                    "SELECT count(*) FROM game_rounds WHERE user_id = :u AND state = 'RESERVED' "
                    "AND game_id IN ('futbol_1x2', 'futbol_boleto')"
                ),
                {"u": user_id},
            )
        ).scalar_one()
        if open_n >= MAX_OPEN_TICKETS:
            raise TooManyOpenTickets("demasiados boletos abiertos")
        rid = round_id_for(user_id, key)
        await db.execute(
            insert(GameRound).values(
                id=rid, user_id=user_id, game_version_id=gv.id, game_id=gv.game_id, variant_id=gv.variant_id,
                rules_version=gv.rules_version, paytable_version=gv.paytable_version, state="CREATED", bet=req.stake,
                params=normalized, idempotency_key=key, request_fingerprint=fingerprint,
            )
        )  # fmt: skip
        for i, leg in enumerate(params.legs, start=1):
            await db.execute(
                text(
                    "INSERT INTO sports_slip_legs (round_id, leg_no, event_id, market, selection, h2h_odds_id, totals_id, "
                    "point_x100, odds_x100) VALUES (:r, :n, :e, :m, :s, CAST(:h AS uuid), CAST(:t AS uuid), :p, :x)"
                ),
                {"r": rid, "n": i, "e": leg.event_id, "m": leg.market, "s": leg.selection,
                 "h": leg.odds_id if leg.market in ("h2h", "combo") else None,
                 "t": leg.odds_id if leg.market == "totals" else leg.totals_id,
                 "p": leg.point_x100, "x": leg.odds_x100},
            )  # fmt: skip
        await self._engine._set_state(db, rid, "VALIDATED")  # noqa: SLF001
        await ledger.post(db, service.build_reserve(user_id, req.stake, rid, key=f"reserve:{rid}", meta=meta))
        await self._engine._set_state(db, rid, "RESERVED")  # noqa: SLF001
        await self._engine._audit(  # noqa: SLF001
            db, user_id, "game.round_reserved", rid, meta,
            {"round_id": str(rid), "game_id": gv.game_id, "variant_id": gv.variant_id, "game_version": gv.game_version,
             "rules_version": gv.rules_version, "paytable_version": gv.paytable_version, "bet": req.stake,
             "legs": [leg.model_dump(mode="json") for leg in params.legs], "total_odds_x100": params.total_odds_x100},
        )  # fmt: skip
        return await _slip(db, rid), False

    async def settle_slips(self) -> dict[str, int]:
        """Liquida los boletos con TODAS sus selecciones resueltas; reembolsa los que tienen todas anuladas."""
        async with self._engine._sessions()() as db:  # noqa: SLF001
            rows = (
                await db.execute(
                    text(
                        "SELECT g.id, bool_and(e.status <> 'completed') AS all_void FROM game_rounds g "
                        "JOIN sports_slip_legs s ON s.round_id = g.id JOIN sports_events e ON e.id = s.event_id "
                        "WHERE g.state = 'RESERVED' AND g.game_id = 'futbol_boleto' GROUP BY g.id, g.created_at "
                        "HAVING bool_and(e.status = 'completed' OR EXISTS (SELECT 1 FROM sports_event_voids v "
                        "WHERE v.event_id = e.id) OR e.commence_time < clock_timestamp() - make_interval(hours => :h)) "
                        "ORDER BY g.created_at LIMIT 500"
                    ),
                    {"h": VOID_AFTER_HOURS},
                )
            ).all()
        done = {"settled": 0, "refunded": 0, "errors": 0}
        for rid, all_void in rows:
            try:
                if all_void:
                    await self._engine.refund(rid, reason="sports_void")
                    done["refunded"] += 1
                else:
                    await self._engine._transact(functools.partial(self._settle_slip_tx, rid=rid))  # noqa: SLF001
                    done["settled"] += 1
            except Exception:  # noqa: BLE001 - un boleto con problema se registra; los demás siguen
                done["errors"] += 1
                log.exception("boleto_no_liquidado", extra={"event": "sports_settle_failed", "round": str(rid)})
        return done

    async def _settle_slip_tx(self, db: AsyncSession, rid: uuid.UUID) -> None:
        owner = (await db.execute(select(GameRound.user_id).where(GameRound.id == rid))).scalar_one_or_none()
        if owner is None:
            raise RoundNotFound("la ronda no existe")
        await ledger.lock_wallet(db, owner)
        row = (
            await db.execute(
                select(GameRound).where(GameRound.id == rid).with_for_update().execution_options(populate_existing=True)
            )
        ).scalar_one()
        if row.state != "RESERVED":
            return
        legs = (
            await db.execute(
                text(
                    "SELECT e.id, e.status, e.home_score, e.away_score, "
                    "(EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id) "
                    "OR e.commence_time < clock_timestamp() - make_interval(hours => :h)) AS void "
                    "FROM sports_slip_legs s JOIN sports_events e ON e.id = s.event_id "
                    "WHERE s.round_id = :r ORDER BY s.leg_no"
                ),
                {"r": rid, "h": VOID_AFTER_HOURS},
            )
        ).all()
        raw_legs: list[dict[str, Any]] = []
        for leg in legs:
            if leg.status == "completed":
                raw_legs.append(
                    {"event_id": leg.id, "void": False, "home_score": leg.home_score, "away_score": leg.away_score}
                )
            elif leg.void:
                raw_legs.append({"event_id": leg.id, "void": True, "home_score": None, "away_score": None})
            else:
                return  # aún falta un partido
        gv = (await db.execute(select(GameVersion).where(GameVersion.id == row.game_version_id))).scalar_one()
        game = self._engine.registry.get_exact(
            (gv.game_id, gv.variant_id, gv.game_version, gv.rules_version, gv.paytable_version)
        )
        if not isinstance(game, FootballSlipGame) or game.spec.spec_hash() != bytes(gv.spec_hash):
            raise GameUnavailable("la version exacta de esta ronda no esta disponible")
        params = game.parse_params(dict(row.params))
        raw = {"legs": raw_legs}
        evaluation = game.evaluate(params, raw)
        gross = game.payout(row.bet, params, evaluation)
        eval_json = json.loads(canonical(evaluation.model_dump(mode="json")))
        digest = round_digest(rid, bytes(gv.spec_hash), row.bet, dict(row.params), raw, eval_json, gross)
        meta = OpMeta(actor_type="system", actor_id="sportsbook")
        await self._engine._set_state(  # noqa: SLF001
            db,
            rid,
            "RUNNING",
            result=raw,
            evaluation=eval_json,
            payout=gross,
            net=gross - row.bet,
            result_digest=digest,
        )
        await ledger.post(db, service.build_settle(owner, rid, gross, key=f"settle:{rid}", meta=meta))
        await self._engine._set_state(db, rid, "SETTLED", resolved_at=func.clock_timestamp())  # noqa: SLF001
        await self._engine._audit(  # noqa: SLF001
            db, owner, "game.round_settled", rid, meta,
            {"round_id": str(rid), "game_id": gv.game_id, "game_version": gv.game_version, "bet": row.bet,
             "payout": gross, "net": gross - row.bet, "outcome": evaluation.outcome, "result_digest": digest.hex()},
        )  # fmt: skip


# ---------------------------------------------------------------------------------------------- vista de boletos (parlay)
_SLIPS_SQL = """
SELECT g.id, g.state, g.bet, g.payout, g.created_at, g.resolved_at, g.params->>'total_odds_x100' AS total
FROM game_rounds g WHERE g.game_id = 'futbol_boleto' AND g.state IN ('RESERVED', 'SETTLED', 'REFUNDED') AND {where}
ORDER BY g.created_at DESC, g.id DESC LIMIT :limit
"""

_LEGS_SQL = """
SELECT s.round_id, s.leg_no, s.market, s.selection, s.point_x100, s.odds_x100, e.id AS event_id, l.title, e.home_team,
       e.away_team, e.commence_time, e.status, e.home_score, e.away_score,
       (EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id)
        OR e.commence_time < clock_timestamp() - make_interval(hours => :h)) AS void
FROM sports_slip_legs s JOIN sports_events e ON e.id = s.event_id JOIN sports_leagues l ON l.sport_key = e.sport_key
WHERE s.round_id = ANY(:ids) ORDER BY s.round_id, s.leg_no
"""

_ZERO_UUID = "00000000-0000-0000-0000-000000000000"


def _leg_view(r: Any) -> dict[str, Any]:
    if r.status == "completed":
        leg = slipgame.Leg(
            event_id=r.event_id, market=r.market, selection=r.selection, odds_id=_ZERO_UUID, odds_x100=r.odds_x100,
            point_x100=r.point_x100, totals_id=_ZERO_UUID if r.market == "combo" else None,
        )  # fmt: skip
        status = leg_outcome(leg, r.home_score, r.away_score)
    else:
        status = "void" if r.void else "pending"
    return {
        "market": r.market, "selection": r.selection, "point_x100": r.point_x100, "odds_x100": r.odds_x100,
        "status": status,
        "event": {"id": r.event_id, "league": r.title, "home_team": r.home_team, "away_team": r.away_team,
                  "commence_time": r.commence_time, "home_score": r.home_score, "away_score": r.away_score},
    }  # fmt: skip


def _potential(stake: int, legs: list[dict[str, Any]]) -> int:
    num, den = slipgame.product_x100([leg["odds_x100"] for leg in legs])
    return stake * num // den


async def _slips(db: AsyncSession, where: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    rows = (await db.execute(text(_SLIPS_SQL.format(where=where)), params)).all()
    if not rows:
        return []
    legs = (await db.execute(text(_LEGS_SQL), {"ids": [r.id for r in rows], "h": VOID_AFTER_HOURS})).all()
    by_round: dict[Any, list[dict[str, Any]]] = {}
    for leg in legs:
        by_round.setdefault(leg.round_id, []).append(_leg_view(leg))
    out = []
    for r in rows:
        status = {"RESERVED": "open", "SETTLED": "won" if (r.payout or 0) > 0 else "lost", "REFUNDED": "void"}[r.state]
        total = int(r.total)
        out.append(
            {"id": str(r.id), "status": status, "stake": r.bet, "payout": r.payout, "total_odds_x100": total,
             "potential_payout": _potential(r.bet, by_round.get(r.id, [])), "created_at": r.created_at, "resolved_at": r.resolved_at,
             "legs": by_round.get(r.id, [])}
        )  # fmt: skip
    return out


async def my_slips(db: AsyncSession, user_id: uuid.UUID, *, limit: int = 50) -> list[dict[str, Any]]:
    return await _slips(db, "g.user_id = :u", {"u": user_id, "limit": limit})


async def _slip(db: AsyncSession, round_id: uuid.UUID) -> dict[str, Any]:
    return (await _slips(db, "g.id = :r", {"r": round_id, "limit": 1}))[0]


# ---------------------------------------------------------------------------------------------- administración
async def admin_overview(db: AsyncSession) -> dict[str, Any]:
    leagues = (
        await db.execute(
            text(
                "SELECT l.sport_key, l.title, l.enabled, "
                "(SELECT count(*) FROM sports_events e WHERE e.sport_key = l.sport_key AND e.status = 'scheduled' "
                " AND e.commence_time > clock_timestamp()) AS upcoming "
                "FROM sports_leagues l ORDER BY l.enabled DESC, l.title"
            )
        )
    ).all()
    exposure = (
        await db.execute(
            text(
                "SELECT e.id, l.title, e.home_team, e.away_team, e.commence_time, e.status, "
                "EXISTS (SELECT 1 FROM sports_event_voids v WHERE v.event_id = e.id) AS voided, "
                "count(*) AS tickets, sum(g.bet) AS staked, "
                "sum(CASE WHEN t.selection = 'home' THEN g.bet * t.odds_x100 / 100 ELSE 0 END) AS pay_home, "
                "sum(CASE WHEN t.selection = 'draw' THEN g.bet * t.odds_x100 / 100 ELSE 0 END) AS pay_draw, "
                "sum(CASE WHEN t.selection = 'away' THEN g.bet * t.odds_x100 / 100 ELSE 0 END) AS pay_away "
                "FROM sports_tickets t JOIN game_rounds g ON g.id = t.round_id AND g.state = 'RESERVED' "
                "JOIN sports_events e ON e.id = t.event_id JOIN sports_leagues l ON l.sport_key = e.sport_key "
                "GROUP BY e.id, l.title ORDER BY e.commence_time LIMIT 100"
            )
        )
    ).all()
    log_rows = (
        await db.execute(
            text(
                "SELECT at, kind, sport_key, ok, http_status, credits_last, credits_remaining, items, detail "
                "FROM sports_sync_log ORDER BY at DESC, id DESC LIMIT 25"
            )
        )
    ).all()
    remaining = (
        await db.execute(
            text(
                "SELECT credits_remaining FROM sports_sync_log WHERE credits_remaining IS NOT NULL ORDER BY at DESC, id DESC LIMIT 1"
            )
        )
    ).scalar_one_or_none()
    pending = (
        await db.execute(text("SELECT count(*) FROM sports_sync_requests WHERE handled_at IS NULL"))
    ).scalar_one()
    totals = (
        await db.execute(
            text(
                "SELECT count(*) FILTER (WHERE state = 'RESERVED') AS open_n, "
                "COALESCE(sum(bet) FILTER (WHERE state = 'RESERVED'), 0) AS open_stake, "
                "count(*) FILTER (WHERE state = 'SETTLED') AS settled_n, "
                "COALESCE(sum(bet) FILTER (WHERE state = 'SETTLED'), 0) AS settled_stake, "
                "COALESCE(sum(payout) FILTER (WHERE state = 'SETTLED'), 0) AS settled_paid, "
                "count(*) FILTER (WHERE state = 'REFUNDED') AS void_n "
                "FROM game_rounds WHERE game_id = :g"
            ),
            {"g": GAME_ID},
        )
    ).one()
    return {
        "status": await provider_status(db),
        "credits_remaining": remaining,
        "pending_requests": pending,
        "totals": dict(totals._mapping),
        "leagues": [dict(r._mapping) for r in leagues],
        "exposure": [dict(r._mapping) for r in exposure],
        "log": [dict(r._mapping) for r in log_rows],
    }


async def void_event(db: AsyncSession, event_id: str, admin_id: uuid.UUID, reason: str) -> None:
    await db.execute(
        text("INSERT INTO sports_event_voids (event_id, admin_id, reason) VALUES (:e, :a, :r)"),
        {"e": event_id, "a": admin_id, "r": reason},
    )


async def set_league(db: AsyncSession, sport_key: str, enabled: bool) -> int:
    res = await db.execute(
        text("UPDATE sports_leagues SET enabled = :en, updated_at = clock_timestamp() WHERE sport_key = :k"),
        {"en": enabled, "k": sport_key},
    )
    return res.rowcount or 0  # type: ignore[attr-defined]


async def request_sync(db: AsyncSession, admin_id: uuid.UUID, kind: str) -> None:
    await db.execute(
        text("INSERT INTO sports_sync_requests (requested_by, kind) VALUES (:a, :k)"), {"a": admin_id, "k": kind}
    )


async def audit_admin(db: AsyncSession, admin_id: uuid.UUID, action: str, entity: str, ip: str | None,
                      request_id: str | None, data: dict[str, Any]) -> None:  # fmt: skip
    await audit.append(
        db, stream_id="admin", actor_type="admin", actor_id=str(admin_id), action=action,
        entity_type="sports", entity_id=entity, ip=ip, request_id=request_id, data=data,
    )  # fmt: skip
