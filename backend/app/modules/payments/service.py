"""Depósitos de PRUEBA con Stripe (modo prueba): no se mueve dinero real (ADR-0012).

Flujo:
  1. `start_deposit`: valida el importe y los límites, crea la fila `payment_deposits` (estado `created`), pide a la
     pasarela una sesión de Stripe Checkout y la deja en `open` con su identificador. Devuelve la URL de pago.
  2. La persona paga en la página de Stripe (tarjeta de prueba) y vuelve a /billetera?deposito=<id>.
  3. `confirm_deposit`: consulta la sesión EN STRIPE (no se fía de la URL de regreso), comprueba que es de este
     jugador, de este depósito, por el importe exacto, en pesos, pagada y en modo prueba, y acredita con
     `wallet.service.credit_deposit` (mismo asiento que marca la fila como pagada; idempotente por depósito).

El cliente solo elige el importe al empezar; nunca decide el saldo, el estado del pago ni a quién se acredita.
"""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.payments import gateway
from app.modules.wallet import service as wallet
from app.modules.wallet.constants import CREDITS_PER_MXN, DEPOSIT_DAILY_MAX_MXN, DEPOSIT_MAX_MXN, DEPOSIT_MIN_MXN
from app.modules.wallet.errors import LedgerError, WalletNotFound


class DepositError(Exception):
    """Rechazo de negocio con código estable y mensaje para la persona."""

    def __init__(self, status: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code


@dataclass(frozen=True)
class DepositView:
    id: str
    amount_mxn: int
    credits: int
    status: str
    created_at: datetime
    paid_at: datetime | None


_SELECT = "SELECT id, amount_mxn, credits, status, created_at, paid_at, checkout_session_id FROM payment_deposits "
_RECENT = text(_SELECT + "WHERE user_id = :u ORDER BY created_at DESC LIMIT :n")
_MINE = text(_SELECT + "WHERE id = :i AND user_id = :u")
_ONE = text(_SELECT + "WHERE id = :i")
_OPEN = text("SELECT id FROM payment_deposits WHERE user_id = :u AND status = 'open' ORDER BY created_at DESC LIMIT :n")


def _view(row: Any) -> DepositView:
    return DepositView(str(row.id), int(row.amount_mxn), int(row.credits), str(row.status), row.created_at, row.paid_at)


async def _audit(
    user_id: uuid.UUID, action: str, deposit_id: uuid.UUID, meta: wallet.OpMeta, data: dict[str, Any]
) -> None:
    async with get_sessionmaker()() as db:
        await audit.append(
            db,
            stream_id=f"wallet:{user_id}",
            actor_type=meta.actor_type,
            actor_id=meta.actor_id,
            action=f"payments.{action}",
            entity_type="payment_deposit",
            entity_id=str(deposit_id),
            ip=meta.ip,
            request_id=meta.request_id,
            data={"test_mode": True, **data},
        )
        await db.commit()


async def used_today(db: AsyncSession, user_id: uuid.UUID) -> int:
    return int(
        (
            await db.execute(
                text(
                    "SELECT COALESCE(sum(amount_mxn), 0) FROM payment_deposits WHERE user_id = :u "
                    "AND status IN ('created', 'open', 'paid') AND created_at > clock_timestamp() - interval '24 hours'"
                ),
                {"u": user_id},
            )
        ).scalar_one()
    )


async def recent(db: AsyncSession, user_id: uuid.UUID, limit: int = 10) -> list[DepositView]:
    rows = (
        await db.execute(
            _RECENT,
            {"u": user_id, "n": limit},
        )
    ).all()
    return [_view(r) for r in rows]


async def gateway_ready() -> bool:
    try:
        return bool((await asyncio.to_thread(gateway.health)).get("configured"))
    except gateway.GatewayError:
        return False


async def start_deposit(user_id: uuid.UUID, amount_mxn: int, origin: str, meta: wallet.OpMeta) -> tuple[str, str]:
    """Crea el depósito y la sesión de Stripe Checkout. Devuelve (id del depósito, URL de pago de Stripe)."""
    if not DEPOSIT_MIN_MXN <= amount_mxn <= DEPOSIT_MAX_MXN:
        raise DepositError(
            422, "deposit_amount_invalid", f"El depósito debe ser de ${DEPOSIT_MIN_MXN} a ${DEPOSIT_MAX_MXN:,} MXN."
        )
    deposit_id = uuid.uuid4()
    async with get_sessionmaker()() as db:
        # Un depósito a la vez por jugador (se serializa sobre su monedero) para que el límite diario no se rebase.
        locked = (
            await db.execute(text("SELECT 1 FROM wallets WHERE user_id = :u FOR NO KEY UPDATE"), {"u": user_id})
        ).first()
        if locked is None:
            raise WalletNotFound("sin billetera de jugador")
        if await used_today(db, user_id) + amount_mxn > DEPOSIT_DAILY_MAX_MXN:
            raise DepositError(
                409,
                "deposit_daily_limit",
                f"Llegaste al límite de ${DEPOSIT_DAILY_MAX_MXN:,} MXN en depósitos de 24 horas.",
            )
        await db.execute(
            text(
                "INSERT INTO payment_deposits (id, user_id, amount_mxn, credits, status, ledger_key) "
                "VALUES (:i, :u, :a, :c, 'created', :k)"
            ),
            {
                "i": deposit_id,
                "u": user_id,
                "a": amount_mxn,
                "c": amount_mxn * CREDITS_PER_MXN,
                "k": f"deposit:{deposit_id}",
            },
        )
        await db.commit()

    try:
        session = await asyncio.to_thread(
            gateway.create_checkout,
            deposit_id=str(deposit_id), user_id=str(user_id), amount_mxn=amount_mxn, origin=origin,
        )  # fmt: skip
    except gateway.GatewayError as exc:
        async with get_sessionmaker()() as db:
            await db.execute(
                text("UPDATE payment_deposits SET status = 'failed' WHERE id = :i AND status = 'created'"),
                {"i": deposit_id},
            )
            await db.commit()
        await _audit(user_id, "deposit_failed", deposit_id, meta, {"amount_mxn": amount_mxn, "reason": exc.code})
        raise

    async with get_sessionmaker()() as db:
        await db.execute(
            text(
                "UPDATE payment_deposits SET status = 'open', checkout_session_id = :s "
                "WHERE id = :i AND status = 'created'"
            ),
            {"i": deposit_id, "s": session["session_id"]},
        )
        await db.commit()
    await _audit(user_id, "deposit_started", deposit_id, meta, {"amount_mxn": amount_mxn})
    return str(deposit_id), str(session["url"])


async def confirm_deposit(user_id: uuid.UUID, deposit_id: uuid.UUID, meta: wallet.OpMeta) -> DepositView:
    """Comprueba en Stripe y, si está pagado, acredita. Idempotente: llamarla varias veces acredita una sola vez."""
    async with get_sessionmaker()() as db:
        row = (
            await db.execute(
                _MINE,
                {"i": deposit_id, "u": user_id},
            )
        ).first()
    if row is None:  # de otro jugador o inexistente: misma respuesta (sin enumeración)
        raise DepositError(404, "deposit_not_found", "No encontramos ese depósito.")
    if row.status != "open" or not row.checkout_session_id:
        return _view(row)

    s = await asyncio.to_thread(gateway.get_checkout, str(row.checkout_session_id))
    matches = (
        s.get("id") == row.checkout_session_id
        and s.get("deposit_id") == str(deposit_id)
        and s.get("client_reference_id") == str(user_id)
        and s.get("amount_total") == int(row.amount_mxn) * 100
        and s.get("currency") == "mxn"
        and s.get("livemode") is False
    )
    if not matches:
        await _audit(user_id, "deposit_mismatch", deposit_id, meta, {"session_status": s.get("status")})
        raise DepositError(409, "deposit_mismatch", "El pago no coincide con el depósito; no se acreditó nada.")

    if s.get("payment_status") != "paid":
        if s.get("status") == "expired":
            async with get_sessionmaker()() as db:
                await db.execute(
                    text("UPDATE payment_deposits SET status = 'expired' WHERE id = :i AND status = 'open'"),
                    {"i": deposit_id},
                )
                await db.commit()
        async with get_sessionmaker()() as db:
            fresh = (await db.execute(_ONE, {"i": deposit_id})).one()
        return _view(fresh)

    await wallet.credit_deposit(user_id, deposit_id, meta)
    async with get_sessionmaker()() as db:
        fresh = (await db.execute(_ONE, {"i": deposit_id})).one()
    return _view(fresh)


async def reconcile_open(user_id: uuid.UUID, meta: wallet.OpMeta, limit: int = 3) -> None:
    """Revisa en Stripe los depósitos abiertos más recientes del jugador. Acredita los que se pagaron aunque la persona
    cerrara la página antes de volver al casino, y marca vencidos los abandonados (así dejan de contar en el límite
    diario). Mismas comprobaciones que `confirm_deposit`; un fallo con uno no impide revisar los demás."""
    async with get_sessionmaker()() as db:
        ids = [r.id for r in (await db.execute(_OPEN, {"u": user_id, "n": limit})).all()]
    for deposit_id in ids:
        try:
            await confirm_deposit(user_id, deposit_id, meta)
        except (gateway.GatewayError, DepositError, LedgerError):
            continue
