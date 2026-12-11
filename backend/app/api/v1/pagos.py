"""Compra de fichas con Mercado Pago (/api/pagos). Solo entra dinero: no hay ninguna ruta de retiro (ADR-0014).

El jugador solo elige un paquete y pide revisar SUS compras (identidad de la sesión, sin IDOR). El webhook es público,
no lleva sesión ni CSRF, valida la firma si hay MP_WEBHOOK_SECRET y nunca confía en el contenido del aviso."""

import uuid
from datetime import datetime
from typing import Any, NoReturn

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Auth, current_auth, get_ctx, mutating_auth
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_session
from app.modules.auth.service import Ctx
from app.modules.payments import gateway
from app.modules.payments import mercadopago as mp
from app.modules.security import ratelimit
from app.modules.wallet.errors import WalletNotFound
from app.modules.wallet.service import OpMeta

router = APIRouter(prefix="/api/pagos", tags=["pagos"])
WEBHOOK_PATH = "/api/pagos/webhook"


class PurchaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    amount_mxn: int
    accept_terms: bool  # la casilla obligatoria (fichas sin valor en dinero, compra final, mayor de 18)

    @field_validator("accept_terms")
    @classmethod
    def _accepted(cls, v: bool) -> bool:
        if v is not True:
            raise ValueError("Debes aceptar las condiciones de la compra.")
        return v


class PurchaseOut(BaseModel):
    id: str
    amount_mxn: int
    chips: int
    status: str
    chips_removed: int
    created_at: datetime
    credited_at: datetime | None


class PackageOut(BaseModel):
    amount_mxn: int
    chips: int


class PurchasesOut(BaseModel):
    enabled: bool
    test_mode: bool
    chips_per_mxn: int
    packages: list[PackageOut]
    daily_max_mxn: int
    used_today_mxn: int
    items: list[PurchaseOut]


class PurchaseStartOut(BaseModel):
    purchase_id: str
    checkout_url: str


def _meta(auth: Auth, ctx: Ctx) -> OpMeta:
    return OpMeta(ip=ctx.ip, request_id=ctx.request_id, actor_type="player", actor_id=str(auth.user.id))


def _error(exc: Exception) -> NoReturn:
    if isinstance(exc, mp.PurchaseError):
        raise AppError(exc.status, exc.code, str(exc)) from exc
    if isinstance(exc, gateway.GatewayError):
        if exc.code == "not_configured":
            raise AppError(503, "purchases_disabled", "La compra de fichas no está activada.") from exc
        raise AppError(
            503, "payments_unavailable", "No se pudo hablar con Mercado Pago. Intenta en un momento."
        ) from exc
    if isinstance(exc, WalletNotFound):
        raise AppError(404, "wallet_not_found", "No encontramos tu billetera.") from exc
    raise exc


def _out(v: mp.PurchaseView) -> PurchaseOut:
    return PurchaseOut(**v.__dict__)


@router.get("/compras", response_model=PurchasesOut)
async def list_purchases(auth: Auth = Depends(current_auth), db: AsyncSession = Depends(get_session)) -> PurchasesOut:
    await ratelimit.hit(f"pagos:read:{auth.user.id}", limit=240, window_seconds=60)
    s = get_settings()
    return PurchasesOut(
        enabled=await mp.enabled(),
        test_mode=mp.test_mode(),
        chips_per_mxn=s.fichas_por_peso,
        packages=[PackageOut(amount_mxn=a, chips=c) for a, c in mp.packages()],
        daily_max_mxn=s.max_diario_mxn,
        used_today_mxn=await mp.used_today(db, auth.user.id),
        items=[_out(v) for v in await mp.recent(db, auth.user.id)],
    )


@router.post("/compras", response_model=PurchaseStartOut)
async def start_purchase(
    body: PurchaseIn, ctx: Ctx = Depends(get_ctx), auth: Auth = Depends(mutating_auth)
) -> PurchaseStartOut:
    """Crea la compra y devuelve la página de pago de Mercado Pago. El monto sale del paquete, no del cliente."""
    await ratelimit.hit(f"pagos:compra:{auth.user.id}", limit=10, window_seconds=3600)
    try:
        pid, url = await mp.start_purchase(auth.user.id, body.amount_mxn, _meta(auth, ctx))
    except Exception as exc:  # noqa: BLE001
        _error(exc)
    return PurchaseStartOut(purchase_id=pid, checkout_url=url)


@router.post("/compras/{purchase_id}/revisar", response_model=PurchaseOut)
async def check_purchase(
    purchase_id: uuid.UUID, ctx: Ctx = Depends(get_ctx), auth: Auth = Depends(mutating_auth)
) -> PurchaseOut:
    """«Revisa mi compra X»: el servidor consulta Mercado Pago y acredita una sola vez si todo coincide."""
    await ratelimit.hit(f"pagos:revisar:{auth.user.id}", limit=30, window_seconds=60)
    try:
        return _out(await mp.check_purchase(auth.user.id, purchase_id, _meta(auth, ctx)))
    except Exception as exc:  # noqa: BLE001
        _error(exc)


@router.post("/compras/{purchase_id}/devolver", response_model=PurchaseOut)
async def refund_purchase(
    purchase_id: uuid.UUID, ctx: Ctx = Depends(get_ctx), auth: Auth = Depends(mutating_auth)
) -> PurchaseOut:
    """Devuelve el pago completo en Mercado Pago y retira las fichas de esa compra."""
    await ratelimit.hit(f"pagos:devolver:{auth.user.id}", limit=10, window_seconds=3600)
    try:
        return _out(await mp.refund_purchase(auth.user.id, purchase_id, _meta(auth, ctx)))
    except Exception as exc:  # noqa: BLE001
        _error(exc)


@router.post(WEBHOOK_PATH.removeprefix("/api/pagos"))
async def webhook(request: Request, ctx: Ctx = Depends(get_ctx)) -> dict[str, Any]:
    await ratelimit.hit(f"pagos:webhook:{ctx.ip}", limit=120, window_seconds=60)
    q = request.query_params
    try:
        body = await request.json()
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    raw_data = body.get("data")
    data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else {}
    kind = q.get("type") or q.get("topic") or str(body.get("type") or body.get("topic") or "")
    data_id = q.get("data.id") or q.get("id") or str(data.get("id") or "")

    secret = get_settings().mp_webhook_secret
    if secret and not mp.valid_signature(
        secret, request.headers.get("x-signature", ""), request.headers.get("x-request-id", ""), data_id
    ):
        raise AppError(401, "invalid_signature", "Firma inválida.")
    if kind != "payment":
        return {"ok": True, "result": "ignored"}
    meta = OpMeta(ip=ctx.ip, request_id=ctx.request_id, actor_type="system", actor_id="mercadopago-webhook")
    try:
        return {"ok": True, "result": await mp.handle_webhook(data_id, meta)}
    except gateway.GatewayError as exc:  # Mercado Pago reintenta el aviso si respondemos con error
        raise AppError(503, "payments_unavailable", "Mercado Pago no respondió.") from exc
