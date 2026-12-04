"""Billetera del jugador (/api/v1/wallet). Todo se resuelve con la identidad de la SESIÓN (sin IDOR/BOLA): ninguna
ruta acepta un identificador de usuario, un saldo ni un importe enviados por el cliente. Las operaciones que mueven
créditos exigen sesión completa, token CSRF, cabecera `Idempotency-Key` y respetan los límites de uso.
Los depósitos de PRUEBA (Stripe en modo prueba) exigen sesión completa y CSRF; su idempotencia es el propio depósito."""

import re
import uuid
from datetime import UTC, datetime
from typing import NoReturn

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Auth, current_auth, get_ctx, mutating_auth
from app.api.schemas import (
    BonusStateOut,
    HistoryOut,
    MovementOut,
    NetWorthOut,
    OperationOut,
    RankingOut,
    RankingRowOut,
    RechargeStateOut,
    StatsOut,
    WalletBalancesOut,
    WalletOut,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_session
from app.modules.auth.service import Ctx
from app.modules.payments import gateway
from app.modules.payments import service as payments
from app.modules.security import ratelimit
from app.modules.security.netinfo import is_lan_request
from app.modules.wallet import economy, service
from app.modules.wallet.constants import (
    CREDITS_PER_MXN,
    DAILY_BONUS,
    DEPOSIT_DAILY_MAX_MXN,
    DEPOSIT_MAX_MXN,
    DEPOSIT_MIN_MXN,
    FUNDS_CAP,
    RECOVERY_TOPUP,
)
from app.modules.wallet.errors import (
    BusinessRejection,
    CapExceeded,
    IdempotencyConflict,
    InsufficientFunds,
    InvalidAmount,
    InvalidPosting,
    LedgerRejected,
    NotEligible,
    WalletBusy,
    WalletNotFound,
)
from app.modules.wallet.ledger import LedgerResult

router = APIRouter(prefix="/api/v1/wallet", tags=["wallet"])
_KEY = re.compile(r"^[A-Za-z0-9_.:-]{8,64}$")


def idempotency_key(key: str | None = Header(default=None, alias="Idempotency-Key")) -> str:
    if not key:
        raise AppError(400, "idempotency_key_required", "Falta la cabecera Idempotency-Key.")
    if not _KEY.fullmatch(key):
        raise AppError(400, "idempotency_key_invalid", "La clave de idempotencia no es válida (8 a 64 caracteres).")
    return key


def _raise(exc: Exception) -> NoReturn:
    """Traduce errores del ledger a respuestas uniformes (sin detalles internos)."""
    if isinstance(exc, BusinessRejection):
        extra: dict[str, object] = {"reason": exc.reason}
        if isinstance(exc.available_at, datetime):
            extra["available_at"] = exc.available_at.isoformat()
        raise AppError(409, exc.code, str(exc), extra=extra) from exc
    if isinstance(exc, InsufficientFunds | CapExceeded):
        raise AppError(409, exc.code, "La operación no es posible con tu saldo actual.") from exc
    if isinstance(exc, IdempotencyConflict):
        raise AppError(422, exc.code, "Esa clave de idempotencia ya se usó con otra solicitud.") from exc
    if isinstance(exc, InvalidAmount | InvalidPosting):
        raise AppError(422, "invalid_request", "Solicitud no válida.") from exc
    if isinstance(exc, WalletNotFound):
        raise AppError(404, "wallet_not_found", "No tienes billetera de jugador.") from exc
    if isinstance(exc, NotEligible):
        raise AppError(403, "wallet_not_available", "Esta cuenta no puede usar la billetera.") from exc
    if isinstance(exc, WalletBusy):
        raise AppError(
            503, "wallet_busy", "La billetera está ocupada. Reintenta con la misma clave.", headers={"Retry-After": "1"}
        ) from exc
    if isinstance(exc, LedgerRejected):
        raise AppError(409, "operation_rejected", "La operación fue rechazada por las reglas contables.") from exc
    raise exc


async def _limit(auth: Auth, op: str, limit: int, window: int) -> None:
    await ratelimit.hit(f"wallet:{op}:{auth.user.id}", limit=limit, window_seconds=window)


def _balances(w: service.WalletView) -> WalletBalancesOut:
    return WalletBalancesOut(available=w.available, reserved=w.reserved, surplus=w.surplus, net_worth=w.net_worth)


def _view_out(w: service.WalletView) -> WalletOut:
    return WalletOut(
        available=w.available,
        reserved=w.reserved,
        surplus=w.surplus,
        net_worth=w.net_worth,
        funds_cap=FUNDS_CAP,
        headroom=w.headroom,
        max_release=w.max_release,
        open_reservations=w.open_reservations,
        version=w.version,
        server_time=w.server_time,
        bonus=BonusStateOut(
            amount=DAILY_BONUS, eligible=w.bonus.eligible, reason=w.bonus.reason, available_at=w.bonus.available_at
        ),
        recharge=RechargeStateOut(
            amount=RECOVERY_TOPUP,
            eligible=w.recharge.eligible,
            reason=w.recharge.reason,
            available_at=w.recharge.available_at,
            used_in_window=w.recharge.used_in_window,
            max_in_window=economy.RECHARGE_MAX_IN_WINDOW,
            cooldown_hours=int(economy.RECHARGE_COOLDOWN.total_seconds() // 3600),
        ),
    )


async def _view(db: AsyncSession, auth: Auth) -> service.WalletView:
    try:
        return await service.get_view(db, auth.user.id)
    except WalletNotFound as exc:
        _raise(exc)


async def _operation_out(db: AsyncSession, auth: Auth, result: LedgerResult) -> OperationOut:
    detail = await service.describe_tx(db, auth.user.id, result.tx_id)
    view = await _view(db, auth)
    return OperationOut(
        transaction_id=str(result.tx_id),
        type=result.type,
        replayed=result.replayed,
        amount=int(detail["delta"]["available"]) if detail else 0,
        wallet=_balances(view),
    )


def _meta(auth: Auth, ctx: Ctx) -> service.OpMeta:
    return service.OpMeta(ip=ctx.ip, request_id=ctx.request_id, actor_type="player", actor_id=str(auth.user.id))


# ------------------------------------------------------------------------------------------------ lectura
@router.get("", response_model=WalletOut)
async def get_wallet(auth: Auth = Depends(current_auth), db: AsyncSession = Depends(get_session)) -> WalletOut:
    await _limit(auth, "read", 240, 60)
    return _view_out(await _view(db, auth))


@router.get("/net-worth", response_model=NetWorthOut)
async def get_net_worth(auth: Auth = Depends(current_auth), db: AsyncSession = Depends(get_session)) -> NetWorthOut:
    await _limit(auth, "read", 240, 60)
    w = await _view(db, auth)
    rank = await service.my_rank(db, auth.user.id)
    return NetWorthOut(
        net_worth=w.net_worth,
        available=w.available,
        reserved=w.reserved,
        surplus=w.surplus,
        rank=rank["rank"],
        ranking_visible=bool(rank["visible"]),
    )


@router.get("/transactions", response_model=HistoryOut)
async def get_transactions(
    before: int | None = Query(default=None, ge=1, le=2**62),
    limit: int = Query(default=20, ge=1, le=50),
    auth: Auth = Depends(current_auth),
    db: AsyncSession = Depends(get_session),
) -> HistoryOut:
    await _limit(auth, "read", 240, 60)
    await _view(db, auth)  # 404 uniforme si no hay billetera
    rows = await service.history(db, auth.user.id, before_seq=before, limit=limit)
    items = [MovementOut(**r) for r in rows]
    return HistoryOut(items=items, next_before=items[-1].seq if len(items) == limit and items[-1].seq > 1 else None)


@router.get("/stats", response_model=StatsOut)
async def get_stats(auth: Auth = Depends(current_auth), db: AsyncSession = Depends(get_session)) -> StatsOut:
    await _limit(auth, "read", 120, 60)
    await _view(db, auth)
    return StatsOut(**await service.stats(db, auth.user.id))


@router.get("/leaderboard", response_model=RankingOut)
async def get_leaderboard(
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10_000),
    auth: Auth = Depends(current_auth),
    db: AsyncSession = Depends(get_session),
) -> RankingOut:
    await _limit(auth, "ranking", 120, 60)
    rows = await service.leaderboard(db, limit=limit, offset=offset)
    me = await service.my_rank(db, auth.user.id)
    return RankingOut(items=[RankingRowOut(**r) for r in rows], me=me, server_time=datetime.now(UTC))


# ------------------------------------------------------------------------------------------------ operaciones
@router.post("/bonus", response_model=OperationOut)
async def claim_bonus(
    key: str = Depends(idempotency_key),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    db: AsyncSession = Depends(get_session),
) -> OperationOut:
    await _limit(auth, "bonus", 20, 60)
    try:
        result = await service.claim_bonus(auth.user.id, key, _meta(auth, ctx))
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return await _operation_out(db, auth, result)


@router.post("/recharge", response_model=OperationOut)
async def claim_recharge(
    key: str = Depends(idempotency_key),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    db: AsyncSession = Depends(get_session),
) -> OperationOut:
    await _limit(auth, "recharge", 20, 60)
    try:
        result = await service.claim_recharge(auth.user.id, key, _meta(auth, ctx))
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return await _operation_out(db, auth, result)


@router.post("/release", response_model=OperationOut)
async def release_surplus(
    key: str = Depends(idempotency_key),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    db: AsyncSession = Depends(get_session),
) -> OperationOut:
    """Sin cuerpo: el importe lo calcula el servidor (min(excedente, holgura))."""
    await _limit(auth, "release", 20, 60)
    try:
        result = await service.release_surplus(auth.user.id, key, _meta(auth, ctx))
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return await _operation_out(db, auth, result)


# ------------------------------------------------------------------------------------------------ depósitos de PRUEBA
class DepositIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount_mxn: int = Field(strict=True)


class DepositOut(BaseModel):
    id: str
    amount_mxn: int
    credits: int
    status: str
    created_at: datetime
    paid_at: datetime | None


class DepositsOut(BaseModel):
    test_mode: bool = True
    configured: bool
    min_mxn: int = DEPOSIT_MIN_MXN
    max_mxn: int = DEPOSIT_MAX_MXN
    daily_max_mxn: int = DEPOSIT_DAILY_MAX_MXN
    used_today_mxn: int
    credits_per_mxn: int = CREDITS_PER_MXN
    items: list[DepositOut]


class DepositStartOut(BaseModel):
    deposit_id: str
    checkout_url: str


def _deposit_error(exc: Exception) -> NoReturn:
    if isinstance(exc, payments.DepositError):
        raise AppError(exc.status, exc.code, str(exc)) from exc
    if isinstance(exc, gateway.GatewayError):
        if exc.code in {"not_configured", "live_key_refused"}:
            raise AppError(
                503, "payments_not_configured", "Los depósitos de prueba aún no están configurados."
            ) from exc
        raise AppError(
            503, "payments_unavailable", "No se pudo hablar con Stripe. Intenta de nuevo en un momento."
        ) from exc
    _raise(exc)


def _deposit_out(d: payments.DepositView) -> DepositOut:
    return DepositOut(**d.__dict__)


@router.get("/deposits", response_model=DepositsOut)
async def list_deposits(
    ctx: Ctx = Depends(get_ctx), auth: Auth = Depends(current_auth), db: AsyncSession = Depends(get_session)
) -> DepositsOut:
    await _limit(auth, "read", 240, 60)
    await _view(db, auth)  # 404 uniforme si no hay billetera
    configured = await payments.gateway_ready()
    if configured:
        # Pagos hechos en Stripe sin volver a la página de regreso: se acreditan al abrir la billetera.
        # Con su propio límite (sin error si se supera) para no consultar Stripe en cada recarga.
        try:
            await _limit(auth, "deposit_reconcile", 6, 60)
        except AppError:
            pass
        else:
            await payments.reconcile_open(auth.user.id, _meta(auth, ctx))
    return DepositsOut(
        configured=configured,
        used_today_mxn=await payments.used_today(db, auth.user.id),
        items=[_deposit_out(d) for d in await payments.recent(db, auth.user.id)],
    )


@router.post("/deposits", response_model=DepositStartOut)
async def start_deposit(
    body: DepositIn,
    request: Request,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    db: AsyncSession = Depends(get_session),
) -> DepositStartOut:
    """Crea un depósito de PRUEBA y devuelve la página de pago de Stripe (modo prueba: no se cobra nada)."""
    await _limit(auth, "deposit", 10, 3600)
    await _view(db, auth)
    settings = get_settings()
    origin = settings.lan_origin if is_lan_request(request) and settings.lan_origin else settings.public_origin
    try:
        deposit_id, url = await payments.start_deposit(auth.user.id, body.amount_mxn, origin, _meta(auth, ctx))
    except Exception as exc:  # noqa: BLE001
        _deposit_error(exc)
    return DepositStartOut(deposit_id=deposit_id, checkout_url=url)


@router.post("/deposits/{deposit_id}/confirm", response_model=DepositOut)
async def confirm_deposit(
    deposit_id: uuid.UUID,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
) -> DepositOut:
    """Consulta el pago en Stripe y, si está pagado, acredita (una sola vez)."""
    await _limit(auth, "deposit_confirm", 60, 60)
    try:
        return _deposit_out(await payments.confirm_deposit(auth.user.id, deposit_id, _meta(auth, ctx)))
    except Exception as exc:  # noqa: BLE001
        _deposit_error(exc)
