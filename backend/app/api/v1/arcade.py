"""Crash. El cliente solo envía INTENCIONES: apostar y cobrar. Nunca envía puntos de caída, multiplicadores, pagos ni
horas. El jugador sale de la sesión; las rondas ajenas se tratan como inexistentes."""

from collections.abc import AsyncIterator
from datetime import datetime

from fastapi import APIRouter, Depends, Header
from pydantic import BaseModel, ConfigDict, Field

from app.api.deps import Auth, current_auth, get_ctx, mutating_auth, parse_uuid
from app.api.v1.games import RoundFairness, _key, _meta, _raise
from app.core.errors import AppError
from app.modules.auth.service import Ctx
from app.modules.crash.service import CrashService, CrashView, cashout_in_flight
from app.modules.game_engine.engine import Engine, get_engine
from app.modules.security import ratelimit

router = APIRouter(prefix="/api/v1", tags=["arcade"])

_TIMING = {
    "too_early": "Todavía no se puede cobrar.",
    "too_late": "Tu cobro llegó después de la caída.",
}


def _fail(exc: Exception) -> None:
    code = getattr(exc, "code", "")
    if code in _TIMING:
        raise AppError(409, code, _TIMING[code]) from exc
    _raise(exc)


async def _limit(auth: Auth, op: str, limit: int, window: int = 60) -> None:
    await ratelimit.hit(f"arcade:{op}:{auth.user.id}", limit=limit, window_seconds=window)


# ------------------------------------------------------------------------------------------------ Crash
class CrashStartIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    bet: int = Field(ge=1, le=2**53)
    auto_cashout_x100: int | None = Field(default=None, ge=101, le=100_000)


class CrashOut(BaseModel):
    id: str
    state: str
    phase: str
    bet: int
    auto_cashout_x100: int | None
    elapsed_ms: int
    multiplier_x100: int | None
    crash_x100: int | None
    cashed_x100: int | None
    close: str | None
    payout: int | None
    net: int | None
    created_at: datetime
    replayed: bool
    fairness: RoundFairness | None = None


class CrashActiveOut(BaseModel):
    round: CrashOut | None


def _crash_out(v: CrashView) -> CrashOut:
    return CrashOut(
        id=str(v.id), state=v.state, phase=v.phase, bet=v.bet, auto_cashout_x100=v.auto_cashout_x100,
        elapsed_ms=v.elapsed_ms, multiplier_x100=v.multiplier_x100, crash_x100=v.crash_x100,
        cashed_x100=v.cashed_x100, close=v.close, payout=v.payout, net=v.net, created_at=v.created_at,
        replayed=v.replayed,
        fairness=RoundFairness(commitment=v.fairness_commitment, nonce=v.nonce, seed_revealed=v.seed_revealed)
        if v.fairness_commitment is not None and v.nonce is not None else None,
    )  # fmt: skip


@router.post("/crash/rounds", response_model=CrashOut)
async def crash_start(
    body: CrashStartIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    engine: Engine = Depends(get_engine),
) -> CrashOut:
    await _limit(auth, "bet", 60)
    key = _key(idempotency_key)
    try:
        view = await CrashService(engine).start(auth.user.id, body.bet, body.auto_cashout_x100, key, _meta(ctx, auth))
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return _crash_out(view)


@router.get("/crash/rounds/{round_id}", response_model=CrashOut)
async def crash_state(
    round_id: str, auth: Auth = Depends(current_auth), engine: Engine = Depends(get_engine)
) -> CrashOut:
    """Estado según el reloj del servidor. La interfaz lo consulta varias veces por segundo mientras vuela."""
    await _limit(auth, "poll", 900)
    try:
        view = await CrashService(engine).state(auth.user.id, parse_uuid(round_id))
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return _crash_out(view)


async def _arrival(round_id: str) -> AsyncIterator[float]:
    """Se declara PRIMERO en la ruta de cobro: anota la llegada antes de autenticar o de cualquier otra espera."""
    with cashout_in_flight(parse_uuid(round_id)) as arrived:
        yield arrived


@router.post("/crash/rounds/{round_id}/cashout", response_model=CrashOut)
async def crash_cashout(
    round_id: str,
    arrived: float = Depends(_arrival),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    engine: Engine = Depends(get_engine),
) -> CrashOut:
    """Cobrar AHORA. Sin cuerpo: el multiplicador y la hora los pone el servidor."""
    await _limit(auth, "act", 240)
    try:
        view = await CrashService(engine).cashout(auth.user.id, parse_uuid(round_id), _meta(ctx, auth), arrived)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return _crash_out(view)


@router.get("/crash/active", response_model=CrashActiveOut)
async def crash_active(auth: Auth = Depends(current_auth), engine: Engine = Depends(get_engine)) -> CrashActiveOut:
    await _limit(auth, "read", 240)
    try:
        view = await CrashService(engine).active(auth.user.id)
    except Exception as exc:  # noqa: BLE001
        _fail(exc)
    return CrashActiveOut(round=_crash_out(view) if view is not None else None)
