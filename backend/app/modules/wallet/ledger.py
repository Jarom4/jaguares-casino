"""Servicio interno del ledger (H2-B). NO es una API pública: ningún endpoint lo usa todavía.

Contrato: la aplicación decide y declara; PostgreSQL deriva y verifica (ADR-0001, alternativa B').
Cada operación es UNA transacción de PostgreSQL que:
  1. bloquea la fila del monedero (FOR NO KEY UPDATE) -> serializa las operaciones del mismo jugador,
  2. busca la clave de idempotencia (después del bloqueo) y, si existe, devuelve el resultado original,
  3. calcula los saldos resultantes y los DECLARA en la cabecera,
  4. inserta cabecera y TODAS las entradas (una sola sentencia: el disparador deriva los saldos),
  5. registra el evento de auditoría (misma transacción),
  6. confirma: las restricciones diferidas de la base comprueban cuadre, saldos, cuentas, auditoría y gramática.
Si algo falla, nada queda (ni asiento, ni saldo, ni auditoría).
"""

import logging
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import insert, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.security.models import UserRole
from app.modules.security.rbac import ROLE_ADMIN
from app.modules.users.models import User
from app.modules.wallet import hashing
from app.modules.wallet.constants import (
    ACTOR_TYPES,
    BOT_SYSTEM_ACCOUNTS,
    FUNDS_CAP,
    INT64_MAX,
    PLAYER_ACCOUNTS,
    REVERSIBLE_TYPES,
    SIGNUP_GRANT,
    SYSTEM_ACCOUNTS,
    TX_TYPES,
)
from app.modules.wallet.errors import (
    CapExceeded,
    IdempotencyConflict,
    InsufficientFunds,
    InvalidPosting,
    LedgerRejected,
    NotEligible,
    WalletBusy,
    WalletNotFound,
)
from app.modules.wallet.models import LedgerAccount, LedgerEntry, LedgerTransaction, Wallet

log = logging.getLogger("vogel.wallet")

ACCOUNT_KINDS = (*PLAYER_ACCOUNTS, *SYSTEM_ACCOUNTS)
_RETRYABLE = {"40P01", "55P03", "57014", "40001"}  # interbloqueo, espera de bloqueo, tiempo agotado, serialización
_REJECTION = {"23514", "23503", "23505", "42501", "22003", "23502"}


@dataclass(frozen=True)
class Posting:
    """Un movimiento: `account` es un tipo de cuenta del monedero (o 'house'/'issuance'), `amount` con signo."""

    account: str
    amount: int


@dataclass(frozen=True)
class LedgerRequest:
    user_id: uuid.UUID
    type: str
    idempotency_key: str
    postings: tuple[Posting, ...] = ()
    actor_type: str = "system"
    actor_id: str | None = None
    reservation_id: uuid.UUID | None = None
    reverses_tx_id: uuid.UUID | None = None
    ip: str | None = None
    request_id: str | None = None
    note: str | None = None  # motivo legible; solo va a la auditoría
    # Operaciones DECIDIDAS BAJO EL BLOQUEO: `params` identifica la solicitud (huella de idempotencia) y `planner`
    # calcula los movimientos con el monedero ya bloqueado (nunca con datos leídos antes ni enviados por el cliente).
    params: dict[str, Any] | None = None
    planner: "Planner | None" = None


@dataclass(frozen=True)
class PlanContext:
    db: AsyncSession
    wallet: "Wallet"
    now: datetime  # clock_timestamp() de la base de datos, leído con el monedero bloqueado


@dataclass(frozen=True)
class Plan:
    postings: tuple[Posting, ...]
    reservation_id: uuid.UUID | None = None
    audit: dict[str, Any] = field(default_factory=dict)  # datos adicionales (sin secretos) para el evento de auditoría


Planner = Callable[[PlanContext], Awaitable[Plan]]


@dataclass(frozen=True)
class LedgerResult:
    tx_id: uuid.UUID
    stream_seq: int
    type: str
    available: int
    reserved: int
    surplus: int
    replayed: bool


def _sqlstate(exc: BaseException) -> str | None:
    for candidate in (getattr(exc, "orig", None), getattr(getattr(exc, "orig", None), "__cause__", None)):
        for attr in ("sqlstate", "pgcode"):
            value = getattr(candidate, attr, None)
            if value:
                return str(value)
    return None


def _precheck(req: LedgerRequest) -> None:
    if req.type not in TX_TYPES:
        raise InvalidPosting(f"tipo de transaccion desconocido: {req.type}")
    if req.actor_type not in ACTOR_TYPES:
        raise InvalidPosting("actor invalido")
    if not 8 <= len(req.idempotency_key) <= 80:
        raise InvalidPosting("la clave de idempotencia debe tener entre 8 y 80 caracteres")
    if req.planner is None:
        _validate_postings(req.postings)


def _validate_postings(postings: tuple[Posting, ...]) -> None:
    if len(postings) < 2:
        raise InvalidPosting("una transaccion necesita al menos dos movimientos")
    total = 0
    for p in postings:
        if p.account not in ACCOUNT_KINDS:
            raise InvalidPosting(f"cuenta desconocida: {p.account}")
        if isinstance(p.amount, bool) or not isinstance(p.amount, int) or p.amount == 0:
            raise InvalidPosting("los importes son enteros distintos de cero")
        if abs(p.amount) > INT64_MAX:
            raise InvalidPosting("importe fuera de rango")
        total += p.amount
    if total != 0:
        raise InvalidPosting(f"asiento descuadrado: la suma es {total}")


async def _locked_wallet(db: AsyncSession, user_id: uuid.UUID) -> Wallet:
    row = (
        await db.execute(
            select(Wallet)
            .where(Wallet.user_id == user_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if row is None:
        raise WalletNotFound("el monedero no existe")
    return row


def _result_from_header(h: LedgerTransaction) -> LedgerResult:
    return LedgerResult(h.id, h.stream_seq, h.type, h.after_available, h.after_reserved, h.after_surplus, True)


async def post(db: AsyncSession, req: LedgerRequest) -> LedgerResult:
    """Registra una transacción DENTRO de la transacción de `db` (no confirma; ver `execute`)."""
    _precheck(req)
    wallet = await _locked_wallet(db, req.user_id)  # 1) único bloqueo de saldo
    status = (await db.execute(select(User.status).where(User.id == req.user_id))).scalar_one()
    # Abrir operaciones exige cuenta activa; CERRAR una reserva (liquidar o reembolsar) nunca debe dejar créditos
    # atrapados porque la cuenta se suspendió con una apuesta abierta (H3).
    if status != "active" and req.type not in ("bet_settle", "refund"):
        raise NotEligible("la cuenta no esta activa")

    now = (await db.execute(text("SELECT clock_timestamp()"))).scalar_one()
    fingerprint = hashing.request_fingerprint(
        user_id=req.user_id,
        tx_type=req.type,
        postings=[(p.account, p.amount) for p in req.postings],
        reservation_id=req.reservation_id,
        reverses_tx_id=req.reverses_tx_id,
        params=req.params,
    )

    # 2) idempotencia: se busca DESPUÉS del bloqueo; el índice único es la barrera final
    existing = (
        await db.execute(
            select(LedgerTransaction).where(
                LedgerTransaction.stream_id == req.user_id, LedgerTransaction.idempotency_key == req.idempotency_key
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        if existing.request_fingerprint != fingerprint:
            raise IdempotencyConflict("la clave ya se uso con otra solicitud")
        return _result_from_header(existing)

    reservation_id = req.reservation_id
    plan_audit: dict[str, Any] = {}
    plan_postings = req.postings
    if req.planner is not None:  # la decisión de negocio se toma AQUÍ, con el monedero bloqueado
        plan = await req.planner(PlanContext(db, wallet, now))
        plan_postings = plan.postings
        reservation_id = plan.reservation_id or reservation_id
        plan_audit = plan.audit
        _validate_postings(plan_postings)
    postings = [(p.account, p.amount) for p in plan_postings]

    # 3) saldos resultantes (declarados). La base volverá a derivarlos y exigirá que coincidan.
    delta = {"player_available": 0, "player_reserved": 0, "player_surplus": 0}
    for account, amount in postings:
        if account in delta:
            delta[account] += amount
    after = (
        wallet.available + delta["player_available"],
        wallet.reserved + delta["player_reserved"],
        wallet.surplus + delta["player_surplus"],
    )
    if min(after) < 0:
        raise InsufficientFunds("el movimiento dejaria un saldo negativo")
    if after[0] + after[1] > FUNDS_CAP:
        raise CapExceeded("el movimiento superaria el tope de fondos jugables")
    if max(after) > INT64_MAX:
        raise InvalidPosting("saldo fuera de rango")

    accounts = (
        await db.execute(
            select(LedgerAccount.id, LedgerAccount.kind).where(
                (LedgerAccount.user_id == req.user_id) | (LedgerAccount.user_id.is_(None))
            )
        )
    ).all()
    by_kind = {k: i for i, k in accounts}
    mapping = BOT_SYSTEM_ACCOUNTS if wallet.kind == "sim_bot" else {}
    entries: list[tuple[int, uuid.UUID, int]] = []
    for seq, (account, amount) in enumerate(postings, start=1):
        kind = mapping.get(account, account)
        if kind not in by_kind:
            raise InvalidPosting(f"cuenta inexistente: {kind}")
        entries.append((seq, by_kind[kind], amount))

    prev = (
        await db.execute(
            select(LedgerTransaction.hash)
            .where(LedgerTransaction.stream_id == req.user_id)
            .order_by(LedgerTransaction.stream_seq.desc())
            .limit(1)
        )
    ).scalar_one_or_none() or hashing.GENESIS

    tx_id = hashing.new_tx_id()
    seq_no = wallet.version + 1
    result = {"after": {"available": after[0], "reserved": after[1], "surplus": after[2]}}
    payload = hashing.header_payload(
        tx_id=tx_id,
        stream_id=req.user_id,
        stream_seq=seq_no,
        tx_type=req.type,
        idempotency_key=req.idempotency_key,
        fingerprint=fingerprint,
        reservation_id=reservation_id,
        reverses_tx_id=req.reverses_tx_id,
        actor_type=req.actor_type,
        actor_id=req.actor_id,
        after=after,
        created_at=now,
        result=result,
        entries=entries,
    )
    # 4) cabecera + TODAS las entradas en una sola sentencia (el disparador deriva los saldos una vez)
    await db.execute(
        insert(LedgerTransaction).values(
            id=tx_id,
            stream_id=req.user_id,
            stream_seq=seq_no,
            type=req.type,
            idempotency_key=req.idempotency_key,
            request_fingerprint=fingerprint,
            reservation_id=reservation_id,
            reverses_tx_id=req.reverses_tx_id,
            actor_type=req.actor_type,
            actor_id=req.actor_id,
            after_available=after[0],
            after_reserved=after[1],
            after_surplus=after[2],
            result=result,
            created_at=now,
            prev_hash=prev,
            hash=hashing.tx_hash(prev, payload),
        )
    )
    await db.execute(
        insert(LedgerEntry).values([{"tx_id": tx_id, "seq": s, "account_id": a, "amount": m} for s, a, m in entries])
    )
    # 5) auditoría en la misma transacción (flujo propio del monedero)
    await audit.append(
        db,
        stream_id=f"wallet:{req.user_id}",
        actor_type=req.actor_type,
        actor_id=req.actor_id,
        action=f"wallet.{req.type}",
        entity_type="ledger_tx",
        entity_id=str(tx_id),
        ip=req.ip,
        request_id=req.request_id,
        data=_audit_data(req, tx_id, wallet, after, postings, reservation_id, plan_audit),
    )
    return LedgerResult(tx_id, seq_no, req.type, after[0], after[1], after[2], False)


def _audit_data(
    req: LedgerRequest,
    tx_id: uuid.UUID,
    wallet: Wallet,
    after: tuple[int, int, int],
    postings: list[tuple[str, int]],
    reservation_id: uuid.UUID | None,
    extra: dict[str, Any],
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "ledger_tx_id": str(tx_id),
        "type": req.type,
        "idempotency_key": req.idempotency_key,
        "postings": [{"account": a, "amount": n} for a, n in postings],
        "before": {"available": wallet.available, "reserved": wallet.reserved, "surplus": wallet.surplus},
        "after": {"available": after[0], "reserved": after[1], "surplus": after[2]},
    }
    if reservation_id:
        data["reservation_id"] = str(reservation_id)
    if req.reverses_tx_id:
        data["reverses_tx_id"] = str(req.reverses_tx_id)
    if req.note:
        data["note"] = req.note[:200]
    data.update(extra)
    return data


async def execute(
    req: LedgerRequest, *, maker: async_sessionmaker[AsyncSession] | None = None, retries: int = 3
) -> LedgerResult:
    """Ejecuta `post` en su propia transacción y la confirma. Reintenta (misma clave) los fallos recuperables."""
    maker = maker or get_sessionmaker()
    last: Exception | None = None
    for attempt in range(retries + 1):
        async with maker() as db:
            try:
                result = await post(db, req)
                await db.commit()  # aquí se comprueban las restricciones diferidas
                return result
            except DBAPIError as exc:
                await db.rollback()
                state = _sqlstate(exc)
                if state in _RETRYABLE:
                    last = exc
                    log.warning("wallet_reintento", extra={"event": state, "attempt": attempt})
                    continue
                if state in _REJECTION:
                    constraint = _constraint_of(exc)
                    if constraint == "uq_ledger_transactions_idempotencia" and attempt < retries:
                        continue  # carrera improbable: el reintento encontrará la transacción ya confirmada
                    raise LedgerRejected(_message_of(exc), code=f"db_{state}") from exc
                raise
            except Exception:
                await db.rollback()
                raise
    raise WalletBusy("el monedero esta ocupado; reintenta con la misma clave") from last


def _message_of(exc: DBAPIError) -> str:
    cause = getattr(exc, "orig", None)
    text_ = str(getattr(cause, "__cause__", None) or cause or exc)
    return text_.splitlines()[0][:300]


def _constraint_of(exc: DBAPIError) -> str | None:
    cause = getattr(getattr(exc, "orig", None), "__cause__", None)
    return getattr(cause, "constraint_name", None)


# --------------------------------------------------------------------------------------------- operaciones
async def open_wallet(
    db: AsyncSession, user_id: uuid.UUID, *, actor_type: str = "system", actor_id: str | None = None
) -> str:
    """Abre (idempotente) el monedero y sus tres cuentas. Los bots adversarios no pueden tener monedero."""
    kind = str((await db.execute(text("SELECT public.wallet_open(:u)"), {"u": user_id})).scalar_one())
    already = (
        await db.execute(
            text("SELECT 1 FROM audit_log WHERE stream_id = :s AND action = 'wallet.opened' LIMIT 1"),
            {"s": f"wallet:{user_id}"},
        )
    ).first()
    if not already:
        await audit.append(
            db,
            stream_id=f"wallet:{user_id}",
            actor_type=actor_type,
            actor_id=actor_id,
            action="wallet.opened",
            entity_type="wallet",
            entity_id=str(user_id),
            data={"wallet_kind": kind},
        )
    return kind


async def grant_signup(
    db: AsyncSession,
    user_id: uuid.UUID,
    *,
    request_id: str | None = None,
    ip: str | None = None,
    require_verified_email: bool = True,
) -> LedgerResult:
    """Saldo inicial (una sola vez: clave de idempotencia por usuario). Se entrega al verificar el correo o, si el casino
    no exige verificación, al registrarse. Los administradores y los bots NO lo reciben."""
    user = (await db.execute(select(User).where(User.id == user_id))).scalar_one_or_none()
    if user is None:
        raise WalletNotFound("el usuario no existe")
    if user.status != "active" or (require_verified_email and user.email_verified_at is None):
        raise NotEligible("la cuenta debe estar activa (y con el correo verificado si se exige)")
    if user.is_bot:
        raise NotEligible("los bots no reciben saldo inicial")
    is_admin = (
        await db.execute(select(UserRole.role).where(UserRole.user_id == user_id, UserRole.role == ROLE_ADMIN))
    ).first()
    if is_admin:
        raise NotEligible("los administradores no reciben billetera de jugador automaticamente")
    await open_wallet(db, user_id)
    return await post(
        db,
        LedgerRequest(
            user_id=user_id,
            type="signup_grant",
            idempotency_key=f"signup:{user_id}",
            postings=(Posting("issuance", -SIGNUP_GRANT), Posting("player_available", SIGNUP_GRANT)),
            actor_type="system",
            request_id=request_id,
            ip=ip,
        ),
    )


async def reverse(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    tx_id: uuid.UUID,
    idempotency_key: str,
    actor_type: str,
    actor_id: str | None,
    reason: str,
) -> LedgerResult:
    """Asiento compensatorio EXACTAMENTE inverso. Nunca crea deuda ni saldos negativos: si el jugador ya gastó los
    créditos, `post` lanza InsufficientFunds y no se hace nada (decisión pendiente del propietario, ver docs/17)."""
    original = (
        await db.execute(
            select(LedgerTransaction).where(LedgerTransaction.id == tx_id, LedgerTransaction.stream_id == user_id)
        )
    ).scalar_one_or_none()
    if original is None:
        raise WalletNotFound("la transaccion no existe en este monedero")
    if original.type not in REVERSIBLE_TYPES:
        raise NotEligible(f"las transacciones de tipo {original.type} no se revierten")
    rows = (
        await db.execute(
            select(LedgerEntry.seq, LedgerAccount.kind, LedgerEntry.amount)
            .join(LedgerAccount, LedgerAccount.id == LedgerEntry.account_id)
            .where(LedgerEntry.tx_id == tx_id)
            .order_by(LedgerEntry.seq)
        )
    ).all()
    inverse = tuple(
        Posting({"bot_house": "house", "bot_issuance": "issuance"}.get(kind, kind), -amount) for _, kind, amount in rows
    )
    return await post(
        db,
        LedgerRequest(
            user_id=user_id,
            type="reversal",
            idempotency_key=idempotency_key,
            postings=inverse,
            actor_type=actor_type,
            actor_id=actor_id,
            reverses_tx_id=tx_id,
            note=reason,
        ),
    )


def ts_iso(ts: datetime) -> str:
    return hashing.iso(ts)


# Interfaz pública para quienes componen operaciones en SU PROPIA transacción (el motor de juegos, H3).
lock_wallet = _locked_wallet
sqlstate = _sqlstate
message_of = _message_of
RETRYABLE_STATES = frozenset(_RETRYABLE)
REJECTION_STATES = frozenset(_REJECTION)
