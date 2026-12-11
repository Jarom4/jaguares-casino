"""Compra de fichas con Mercado Pago (Checkout Pro). SOLO ENTRA dinero: no existe retiro ni canje (ADR-0014).

Reglas de seguridad:
  * El navegador solo elige un paquete y luego pide «revisa mi compra X». Nunca dice cuánto pagó ni si se aprobó.
  * Para acreditar, el servidor consulta el pago EN la API de Mercado Pago (con el token, vía la pasarela) y acredita
    solo si: status = approved, currency_id = MXN, monto EXACTO del paquete y external_reference = esa compra.
  * Cada compra se acredita una vez: el asiento del ledger tiene clave única por compra y el id de pago es único.
  * El webhook no confía en el aviso: solo usa `data.id` para volver a consultar el pago.
  * refunded / charged_back retira las fichas de esa compra (sin saldos negativos).
"""

import asyncio
import contextlib
import hashlib
import hmac
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlsplit

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.payments import gateway
from app.modules.wallet import service as wallet
from app.modules.wallet.errors import InvalidPosting, LedgerRejected, WalletNotFound

PENDING_MINUTES = 35  # la preferencia vence a los 30 min; después una compra pendiente deja de contar en el límite
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
_PAYMENT_ID = re.compile(r"^[0-9]{1,30}$")


class PurchaseError(Exception):
    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class PurchaseView:
    id: str
    amount_mxn: int
    chips: int
    status: str
    chips_removed: int
    created_at: datetime
    credited_at: datetime | None


_SELECT = (
    "SELECT id, user_id, amount_mxn, chips, status, chips_removed, mp_payment_id, created_at, credited_at "
    "FROM chip_purchases "
)
_MINE = text(_SELECT + "WHERE id = :i AND user_id = :u")
_ONE = text(_SELECT + "WHERE id = :i")


def _view(r: Any) -> PurchaseView:
    return PurchaseView(
        str(r.id), int(r.amount_mxn), int(r.chips), str(r.status), int(r.chips_removed), r.created_at, r.credited_at
    )


def test_mode() -> bool:
    return get_settings().mp_modo == "prueba"


def packages() -> list[tuple[int, int]]:
    s = get_settings()
    return [(p, p * s.fichas_por_peso) for p in s.paquetes]


async def enabled() -> bool:
    try:
        return bool((await asyncio.to_thread(gateway.health)).get("mp_configured"))
    except gateway.GatewayError:
        return False


async def used_today(db: AsyncSession, user_id: uuid.UUID) -> int:
    return int(
        (
            await db.execute(
                text(
                    "SELECT COALESCE(sum(amount_mxn), 0) FROM chip_purchases WHERE user_id = :u "
                    "AND created_at > clock_timestamp() - interval '24 hours' AND (status = 'acreditada' "
                    "OR (status = 'pendiente' AND created_at > clock_timestamp() - make_interval(mins => :m)))"
                ),
                {"u": user_id, "m": PENDING_MINUTES},
            )
        ).scalar_one()
    )


async def recent(db: AsyncSession, user_id: uuid.UUID, limit: int = 10) -> list[PurchaseView]:
    rows = (
        await db.execute(
            text(_SELECT + "WHERE user_id = :u ORDER BY created_at DESC LIMIT :n"), {"u": user_id, "n": limit}
        )
    ).all()
    return [_view(r) for r in rows]


async def _audit(user_id: uuid.UUID, action: str, purchase_id: Any, meta: wallet.OpMeta, data: dict[str, Any]) -> None:
    async with get_sessionmaker()() as db:
        await audit.append(
            db, stream_id=f"wallet:{user_id}", actor_type=meta.actor_type, actor_id=meta.actor_id,
            action=f"payments.mp_{action}", entity_type="chip_purchase", entity_id=str(purchase_id),
            ip=meta.ip, request_id=meta.request_id, data={"test_mode": test_mode(), **data},
        )  # fmt: skip
        await db.commit()


def _urls(purchase_id: uuid.UUID) -> tuple[str, str | None, bool]:
    s = get_settings()
    base = (s.sitio_url_publica or s.public_origin).rstrip("/")
    https = base.startswith("https://")
    # Mercado Pago no puede avisar a localhost (y rechaza esa notification_url): ahí basta el botón «Revisar».
    local = (urlsplit(base).hostname or "") in ("localhost", "127.0.0.1")
    notify = f"{base}/api/pagos/webhook" if https and not local else None
    return f"{base}/billetera?compra={purchase_id}", notify, https


async def start_purchase(user_id: uuid.UUID, amount_mxn: int, meta: wallet.OpMeta) -> tuple[str, str]:
    """Crea la compra (pendiente) y la preferencia de Checkout Pro. Devuelve (id de la compra, URL de pago)."""
    s = get_settings()
    if amount_mxn not in s.paquetes:
        raise PurchaseError(422, "purchase_package_invalid", "Elige uno de los paquetes disponibles.")
    if not await enabled():
        raise PurchaseError(503, "purchases_disabled", "La compra de fichas no está activada.")
    purchase_id = uuid.uuid4()
    chips = amount_mxn * s.fichas_por_peso
    async with get_sessionmaker()() as db:
        # Una compra a la vez por jugador (bloqueo de su monedero) para que el máximo diario no se rebase.
        if (
            await db.execute(text("SELECT 1 FROM wallets WHERE user_id = :u FOR NO KEY UPDATE"), {"u": user_id})
        ).first() is None:
            raise WalletNotFound("sin billetera de jugador")
        if await used_today(db, user_id) + amount_mxn > s.max_diario_mxn:
            raise PurchaseError(
                409, "purchase_daily_limit", f"Llegaste al máximo de ${s.max_diario_mxn:,} MXN en compras de 24 horas."
            )
        await db.execute(
            text(
                "INSERT INTO chip_purchases (id, user_id, amount_mxn, chips, test_mode, ledger_key) "
                "VALUES (:i, :u, :a, :c, :t, :k)"
            ),
            {
                "i": purchase_id,
                "u": user_id,
                "a": amount_mxn,
                "c": chips,
                "t": test_mode(),
                "k": f"purchase:{purchase_id}",
            },
        )
        await db.commit()

    back, notify, https = _urls(purchase_id)
    try:
        pref = await asyncio.to_thread(
            gateway.mp_create_preference, purchase_id=str(purchase_id), amount_mxn=amount_mxn, chips=chips,
            back_url=back, notification_url=notify, auto_return=https,
        )  # fmt: skip
        # Con credenciales de un usuario vendedor de PRUEBA, Mercado Pago pide el init_point normal (y pagar con el
        # comprador de prueba); el sandbox_init_point da «algo anduvo mal». Los pagos siguen siendo de prueba.
        url = str(pref.get("init_point") or "")
        if not url:
            raise gateway.GatewayError("mp_bad_response")
    except gateway.GatewayError:
        async with get_sessionmaker()() as db:
            await db.execute(text("UPDATE chip_purchases SET status = 'rechazada' WHERE id = :i"), {"i": purchase_id})
            await db.commit()
        raise
    await _audit(user_id, "purchase_started", purchase_id, meta, {"amount_mxn": amount_mxn, "chips": chips})
    return str(purchase_id), url


def _same_amount(value: Any, amount_mxn: int) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return False
    try:
        return Decimal(str(value)) == Decimal(amount_mxn)
    except InvalidOperation:
        return False


async def _apply(row: Any, p: dict[str, Any], meta: wallet.OpMeta) -> None:
    """Aplica UN pago consultado en la API de Mercado Pago a la compra `row`. Nunca usa datos del navegador."""
    matches = (
        p.get("external_reference") == str(row.id)
        and p.get("currency_id") == "MXN"
        and _same_amount(p.get("transaction_amount"), int(row.amount_mxn))
        and _PAYMENT_ID.fullmatch(str(p.get("id") or "")) is not None
    )
    if not matches:
        await _audit(
            row.user_id, "payment_mismatch", row.id, meta, {"payment_id": str(p.get("id")), "status": p.get("status")}
        )
        return
    status, pid = p.get("status"), str(p["id"])
    if status == "approved" and row.status in ("pendiente", "rechazada"):
        # otro aviso la acreditó al mismo tiempo, o ese pago ya acreditó otra compra: nada que hacer
        with contextlib.suppress(InvalidPosting, LedgerRejected):
            await wallet.credit_purchase(row.user_id, row.id, pid, meta)
    elif status in ("refunded", "charged_back") and row.status == "acreditada" and row.mp_payment_id == pid:
        removed = await wallet.remove_purchase_chips(row.user_id, row.id, meta)
        await _audit(
            row.user_id,
            "purchase_reversed",
            row.id,
            meta,
            {"payment_id": pid, "status": status, "chips_removed": removed},
        )
    elif status in ("rejected", "cancelled", "refunded", "charged_back") and row.status == "pendiente":
        async with get_sessionmaker()() as db:
            await db.execute(
                text("UPDATE chip_purchases SET status = 'rechazada' WHERE id = :i AND status = 'pendiente'"),
                {"i": row.id},
            )
            await db.commit()


async def _reload(purchase_id: Any) -> Any:
    async with get_sessionmaker()() as db:
        return (await db.execute(_ONE, {"i": purchase_id})).one()


async def check_purchase(user_id: uuid.UUID, purchase_id: uuid.UUID, meta: wallet.OpMeta) -> PurchaseView:
    """«Revisa mi compra X»: busca en Mercado Pago los pagos de esa compra y aplica cada uno. Idempotente."""
    async with get_sessionmaker()() as db:
        row = (await db.execute(_MINE, {"i": purchase_id, "u": user_id})).first()
    if row is None:  # de otro jugador o inexistente: misma respuesta (sin enumeración)
        raise PurchaseError(404, "purchase_not_found", "No encontramos esa compra.")
    if row.status == "devuelta":
        return _view(row)
    payments = await asyncio.to_thread(gateway.mp_search, str(purchase_id))
    # Primero los aprobados: un intento rechazado no debe tapar uno aprobado de la misma compra.
    for p in sorted(payments, key=lambda x: x.get("status") != "approved"):
        await _apply(await _reload(purchase_id), p, meta)
    return _view(await _reload(purchase_id))


async def refund_purchase(user_id: uuid.UUID, purchase_id: uuid.UUID, meta: wallet.OpMeta) -> PurchaseView:
    """«Devolver mi depósito»: pide a Mercado Pago la devolución TOTAL del pago (el mismo monto, a la misma tarjeta) y
    vuelve a consultar el pago; al verlo `refunded`, `_apply` retira las fichas de esa compra. Idempotente."""
    async with get_sessionmaker()() as db:
        row = (await db.execute(_MINE, {"i": purchase_id, "u": user_id})).first()
    if row is None:
        raise PurchaseError(404, "purchase_not_found", "No encontramos esa compra.")
    if row.status == "devuelta":
        return _view(row)
    if row.status != "acreditada":
        raise PurchaseError(409, "purchase_not_refundable", "Solo se puede devolver una compra acreditada.")
    await asyncio.to_thread(gateway.mp_refund, payment_id=str(row.mp_payment_id), purchase_id=str(purchase_id))
    await _audit(user_id, "refund_requested", purchase_id, meta, {"payment_id": str(row.mp_payment_id)})
    # Nunca se confía en la respuesta de la devolución: se consulta el pago otra vez.
    await _apply(row, await asyncio.to_thread(gateway.mp_get_payment, str(row.mp_payment_id)), meta)
    return _view(await _reload(purchase_id))


def valid_signature(secret: str, x_signature: str, x_request_id: str, data_id: str) -> bool:
    """x-signature = "ts=<ts>,v1=<hex>"; v1 = HMAC-SHA256(secret, "id:{data.id};request-id:{x-request-id};ts:{ts};")."""
    parts = dict(kv.split("=", 1) for kv in x_signature.replace(" ", "").split(",") if "=" in kv)
    ts, v1 = parts.get("ts", ""), parts.get("v1", "")
    if not ts or not v1:
        return False
    manifest = ""
    if data_id:
        manifest += f"id:{data_id.lower() if data_id.isalnum() else data_id};"
    if x_request_id:
        manifest += f"request-id:{x_request_id};"
    manifest += f"ts:{ts};"
    expected = hmac.new(secret.encode(), manifest.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, v1.lower())


async def handle_webhook(data_id: str, meta: wallet.OpMeta) -> str:
    """Aviso de Mercado Pago (firma ya validada). Solo usa el id para volver a consultar el pago en la API."""
    if not _PAYMENT_ID.fullmatch(data_id):
        return "ignored"
    try:
        p = await asyncio.to_thread(gateway.mp_get_payment, data_id)
    except gateway.GatewayError as exc:
        if exc.code == "mp_not_found":
            return "ignored"  # aviso falso: ese pago no existe en Mercado Pago
        raise
    ref = str(p.get("external_reference") or "")
    if not _UUID.fullmatch(ref):
        return "ignored"
    async with get_sessionmaker()() as db:
        row = (await db.execute(_ONE, {"i": ref})).first()
    if row is None:
        return "ignored"
    await _apply(row, p, meta)
    return "processed"
