"""Apuestas deportivas (/api/v1/sports): partidos reales con cuota, compra de boletos y consulta de los propios.
El cliente solo envía INTENCIONES (partido, selección, cuota vista e importe); la cuota la valida el servidor y la base."""

from datetime import datetime
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Auth, current_auth, get_ctx, mutating_auth
from app.api.v1.games import _key, _raise
from app.core.errors import AppError
from app.db.session import get_session
from app.modules.auth.service import Ctx
from app.modules.game_engine.engine import Engine, get_engine
from app.modules.games.futbol import boleto as slipgame
from app.modules.games.futbol.game import EVENT_ID_PATTERN, MAX_STAKE, MIN_STAKE
from app.modules.security import ratelimit
from app.modules.sports import service as sports
from app.modules.sports.service import (
    EventClosed,
    OddsChanged,
    SlipLegRequest,
    SlipRequest,
    SportsBook,
    TicketRequest,
    TooManyOpenTickets,
)
from app.modules.wallet.service import OpMeta

router = APIRouter(prefix="/api/v1/sports", tags=["sports"])


class TicketIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(pattern=EVENT_ID_PATTERN)
    selection: Literal["home", "draw", "away"]
    odds_id: str = Field(min_length=36, max_length=36)
    odds_x100: int = Field(ge=101, le=5000)
    stake: int = Field(ge=MIN_STAKE, le=MAX_STAKE)


class SlipLegIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str = Field(pattern=EVENT_ID_PATTERN)
    market: Literal["h2h", "totals", "combo"]
    selection: Literal[
        "home", "draw", "away", "over", "under",
        "home_over", "home_under", "draw_over", "draw_under", "away_over", "away_under",
    ]  # fmt: skip
    odds_id: str = Field(min_length=36, max_length=36)
    odds_x100: int = Field(ge=101, le=5000)
    point_x100: int | None = Field(default=None, ge=50, le=1050)
    totals_id: str | None = Field(default=None, min_length=36, max_length=36)  # solo combo


class SlipIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    legs: list[SlipLegIn] = Field(min_length=1, max_length=slipgame.MAX_LEGS)
    stake: int = Field(ge=slipgame.MIN_STAKE, le=slipgame.MAX_STAKE)


class EventsOut(BaseModel):
    status: dict[str, Any]
    rules: dict[str, Any]
    events: list[dict[str, Any]]
    results: list[dict[str, Any]]
    server_time: datetime


async def _limit(auth: Auth, op: str, limit: int, window: int) -> None:
    await ratelimit.hit(f"sports:{op}:{auth.user.id}", limit=limit, window_seconds=window)


@router.get("/events", response_model=EventsOut)
async def events(auth: Auth = Depends(current_auth), db: AsyncSession = Depends(get_session)) -> EventsOut:
    await _limit(auth, "read", 240, 60)
    from sqlalchemy import text  # noqa: PLC0415

    now = (await db.execute(text("SELECT clock_timestamp()"))).scalar_one()
    return EventsOut(
        status=await sports.provider_status(db),
        rules={"min_stake": MIN_STAKE, "max_stake": MAX_STAKE, "close_before_kickoff_seconds": sports.CLOSE_BEFORE_SECONDS,
               "void_after_hours": sports.VOID_AFTER_HOURS, "max_open_tickets": sports.MAX_OPEN_TICKETS,
               "max_legs": slipgame.MAX_LEGS, "max_total_odds_x100": slipgame.MAX_TOTAL_ODDS_X100},
        events=await sports.open_events(db),
        results=await sports.recent_results(db),
        server_time=now,
    )  # fmt: skip


@router.post("/tickets")
async def place_ticket(
    body: TicketIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    await _limit(auth, "bet", 30, 60)
    key = _key(idempotency_key)
    meta = OpMeta(ip=ctx.ip, request_id=ctx.request_id, actor_type="player", actor_id=str(auth.user.id))
    try:
        ticket, replayed = await SportsBook(engine).place(
            auth.user.id,
            TicketRequest(body.event_id, body.selection, body.odds_id, body.odds_x100, body.stake),
            key,
            meta,
        )
    except OddsChanged as exc:
        raise AppError(
            409, "odds_changed", "La cuota cambió. Revisa la nueva cuota antes de confirmar.",
            extra={"event": jsonable(exc.current)},
        ) from exc  # fmt: skip
    except EventClosed as exc:
        raise AppError(409, "event_closed", "Ese partido ya no admite apuestas.") from exc
    except TooManyOpenTickets as exc:
        raise AppError(
            409,
            "too_many_open_tickets",
            f"Tienes {sports.MAX_OPEN_TICKETS} boletos abiertos; espera a que se liquiden.",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return {"ticket": jsonable(ticket), "replayed": replayed}


@router.post("/slips")
async def place_slip(
    body: SlipIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    engine: Engine = Depends(get_engine),
) -> dict[str, Any]:
    await _limit(auth, "bet", 30, 60)
    key = _key(idempotency_key)
    meta = OpMeta(ip=ctx.ip, request_id=ctx.request_id, actor_type="player", actor_id=str(auth.user.id))
    req = SlipRequest(
        [
            SlipLegRequest(x.event_id, x.market, x.selection, x.odds_id, x.odds_x100, x.point_x100, x.totals_id)
            for x in body.legs
        ],
        body.stake,
    )
    try:
        slip, replayed = await SportsBook(engine).place_slip(auth.user.id, req, key, meta)
    except OddsChanged as exc:
        raise AppError(
            409, "odds_changed", "Una cuota cambió. Revisa tu boleto antes de confirmar.",
            extra={"event": jsonable(exc.current)},
        ) from exc  # fmt: skip
    except EventClosed as exc:
        raise AppError(409, "event_closed", "Un partido de tu boleto ya no admite apuestas.") from exc
    except TooManyOpenTickets as exc:
        raise AppError(
            409,
            "too_many_open_tickets",
            f"Tienes {sports.MAX_OPEN_TICKETS} boletos abiertos; espera a que se liquiden.",
        ) from exc
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return {"slip": jsonable(slip), "replayed": replayed}


@router.get("/slips")
async def my_slips(auth: Auth = Depends(current_auth), db: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _limit(auth, "read", 240, 60)
    return {"items": jsonable(await sports.my_slips(db, auth.user.id))}


@router.get("/tickets")
async def my_tickets(auth: Auth = Depends(current_auth), db: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    await _limit(auth, "read", 240, 60)
    return {"items": jsonable(await sports.my_tickets(db, auth.user.id))}


def jsonable(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: jsonable(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [jsonable(v) for v in obj]
    if isinstance(obj, datetime):
        return obj.isoformat()
    return obj
