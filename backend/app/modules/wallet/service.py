"""Servicio económico de la billetera (H2): bono, recarga, reservas, liquidaciones, reembolsos, liberación,
historial, estadísticas y clasificación. TODO movimiento de créditos pasa por `ledger.execute` (único camino al ledger).

Cada decisión se toma con el monedero BLOQUEADO (planificadores) y nunca con datos del cliente. Los rechazos por reglas
económicas no crean transacción (por eso no consumen enfriamientos ni límites) y se registran en la auditoría.
Las reservas, liquidaciones y reembolsos son la interfaz interna para los juegos de H3+: ningún juego toca el núcleo.
"""

import logging
import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.wallet import economy
from app.modules.wallet.constants import DAILY_BONUS, FUNDS_CAP, INT64_MAX, RECOVERY_TOPUP
from app.modules.wallet.errors import (
    BonusCooldown,
    BonusNoHeadroom,
    BusinessRejection,
    InsufficientFunds,
    InvalidAmount,
    InvalidPosting,
    NothingToRelease,
    RechargeNotEligible,
    ReservationClosed,
    ReservationNotFound,
    WalletNotFound,
)
from app.modules.wallet.ledger import LedgerRequest, LedgerResult, Plan, PlanContext, Posting, execute
from app.modules.wallet.models import Wallet

log = logging.getLogger("vogel.wallet")


@dataclass(frozen=True)
class OpMeta:
    """Contexto de la petición (para la auditoría); nunca contiene secretos."""

    ip: str | None = None
    request_id: str | None = None
    actor_type: str = "player"
    actor_id: str | None = None


# ------------------------------------------------------------------------------------------------ rechazos
async def _audit_rejection(user_id: uuid.UUID, action: str, exc: BusinessRejection, meta: OpMeta) -> None:
    """Deja constancia del rechazo (sin movimiento de créditos) en una transacción propia. Nunca oculta el error."""
    try:
        async with get_sessionmaker()() as db:
            await audit.append(
                db,
                stream_id=f"wallet:{user_id}",
                actor_type=meta.actor_type,
                actor_id=meta.actor_id,
                action=f"wallet.{action}_rejected",
                entity_type="wallet",
                entity_id=str(user_id),
                ip=meta.ip,
                request_id=meta.request_id,
                data={"rejected_by": exc.code, "reason": exc.reason},
            )
            await db.commit()
    except Exception:  # noqa: BLE001 - la auditoría del rechazo no debe convertir un rechazo en un fallo
        log.exception("wallet_auditoria_de_rechazo_fallida")


def _make_request(
    user_id: uuid.UUID,
    *,
    tx_type: str,
    key: str,
    planner: Any,
    params: dict[str, Any],
    meta: OpMeta,
    reservation_id: uuid.UUID | None = None,
) -> LedgerRequest:
    return LedgerRequest(
        user_id=user_id,
        type=tx_type,
        idempotency_key=key,
        actor_type=meta.actor_type,
        actor_id=meta.actor_id,
        ip=meta.ip,
        request_id=meta.request_id,
        reservation_id=reservation_id,
        params=params,
        planner=planner,
    )


async def _run_request(
    user_id: uuid.UUID,
    action: str,
    req: LedgerRequest,
    meta: OpMeta,
    maker: async_sessionmaker[AsyncSession] | None = None,
) -> LedgerResult:
    try:
        return await execute(req, maker=maker)
    except BusinessRejection as exc:
        await _audit_rejection(user_id, action, exc, meta)
        raise


async def _run(
    user_id: uuid.UUID,
    *,
    tx_type: str,
    action: str,
    key: str,
    planner: Any,
    params: dict[str, Any],
    meta: OpMeta,
    maker: async_sessionmaker[AsyncSession] | None = None,
    reservation_id: uuid.UUID | None = None,
) -> LedgerResult:
    req = _make_request(
        user_id, tx_type=tx_type, key=key, planner=planner, params=params, meta=meta, reservation_id=reservation_id
    )
    return await _run_request(user_id, action, req, meta, maker)


# ------------------------------------------------------------------------------------------------ consultas auxiliares
async def _last_time(db: AsyncSession, user_id: uuid.UUID, tx_type: str) -> datetime | None:
    row = (
        await db.execute(
            text("SELECT max(created_at) FROM ledger_transactions WHERE stream_id = :u AND type = :t"),
            {"u": user_id, "t": tx_type},
        )
    ).scalar_one()
    return row  # type: ignore[no-any-return]


async def _recent_topups(db: AsyncSession, user_id: uuid.UUID, now: datetime) -> list[datetime]:
    rows = (
        await db.execute(
            text(
                "SELECT created_at FROM ledger_transactions WHERE stream_id = :u AND type = 'recovery_topup' "
                "AND created_at > :since"
            ),
            {"u": user_id, "since": now - economy.RECHARGE_WINDOW},
        )
    ).all()
    return [r[0] for r in rows]


async def _open_reservations(db: AsyncSession, user_id: uuid.UUID) -> int:
    return int(
        (
            await db.execute(
                text(
                    "SELECT count(*) FROM ledger_transactions p WHERE p.stream_id = :u AND p.type = 'bet_place' "
                    "AND NOT EXISTS (SELECT 1 FROM ledger_transactions c WHERE c.reservation_id = p.reservation_id "
                    "AND c.type IN ('bet_settle','refund'))"
                ),
                {"u": user_id},
            )
        ).scalar_one()
    )


async def _reservation_state(db: AsyncSession, user_id: uuid.UUID, reservation_id: uuid.UUID) -> tuple[int, str | None]:
    """(importe reservado, tipo de cierre o None). Lanza ReservationNotFound si no existe en este monedero."""
    stake = (
        await db.execute(
            text(
                "SELECT COALESCE(sum(e.amount), 0) FROM ledger_transactions t "
                "JOIN ledger_entries e ON e.tx_id = t.id JOIN ledger_accounts a ON a.id = e.account_id "
                "WHERE t.type = 'bet_place' AND t.reservation_id = :r AND t.stream_id = :u AND a.kind = 'player_reserved'"
            ),
            {"r": reservation_id, "u": user_id},
        )
    ).scalar_one()
    if int(stake) <= 0:
        raise ReservationNotFound("la reserva no existe")
    closed = (
        await db.execute(
            text("SELECT type FROM ledger_transactions WHERE reservation_id = :r AND type IN ('bet_settle','refund')"),
            {"r": reservation_id},
        )
    ).scalar_one_or_none()
    return int(stake), closed


# ------------------------------------------------------------------------------------------------ vista del monedero
@dataclass(frozen=True)
class WalletView:
    available: int
    reserved: int
    surplus: int
    net_worth: int
    headroom: int
    max_release: int
    open_reservations: int
    version: int
    server_time: datetime
    bonus: economy.BonusStatus
    recharge: economy.RechargeStatus


async def get_view(db: AsyncSession, user_id: uuid.UUID) -> WalletView:
    w = (await db.execute(select(Wallet).where(Wallet.user_id == user_id))).scalar_one_or_none()
    if w is None:
        raise WalletNotFound("no tienes billetera de jugador")
    now = (await db.execute(text("SELECT clock_timestamp()"))).scalar_one()
    last_bonus = await _last_time(db, user_id, "daily_bonus")
    open_res = await _open_reservations(db, user_id)
    topups = await _recent_topups(db, user_id, now)
    return WalletView(
        available=w.available,
        reserved=w.reserved,
        surplus=w.surplus,
        net_worth=economy.net_worth(w.available, w.reserved, w.surplus),
        headroom=economy.headroom(w.available, w.reserved),
        max_release=economy.max_release(w.surplus, w.available, w.reserved),
        open_reservations=open_res,
        version=w.version,
        server_time=now,
        bonus=economy.bonus_status(last_bonus, now, w.available, w.reserved),
        recharge=economy.recharge_status(w.available, w.reserved, w.surplus, open_res, topups, now),
    )


# ------------------------------------------------------------------------------------------------ operaciones del jugador
def _client_key(prefix: str, key: str) -> str:
    return f"{prefix}:{key}"


async def claim_bonus(
    user_id: uuid.UUID,
    idempotency_key: str,
    meta: OpMeta | None = None,
    maker: async_sessionmaker[AsyncSession] | None = None,
) -> LedgerResult:
    meta = meta or OpMeta()

    async def planner(ctx: PlanContext) -> Plan:
        last = await _last_time(ctx.db, user_id, "daily_bonus")
        st = economy.bonus_status(last, ctx.now, ctx.wallet.available, ctx.wallet.reserved)
        if st.reason == "cooldown":
            raise BonusCooldown(
                "Aún no pasan 24 horas desde tu último bono.", reason="cooldown", available_at=st.available_at
            )
        if st.reason == "no_headroom":
            raise BonusNoHeadroom("No hay espacio bajo el límite de 1,000,000 para el bono.", reason="no_headroom")
        return Plan(
            (Posting("issuance", -DAILY_BONUS), Posting("player_available", DAILY_BONUS)),
            audit={"headroom_before": economy.headroom(ctx.wallet.available, ctx.wallet.reserved)},
        )

    return await _run(
        user_id, tx_type="daily_bonus", action="bonus", key=_client_key("bonus", idempotency_key), planner=planner,
        params={"op": "daily_bonus"}, meta=meta, maker=maker,
    )  # fmt: skip


async def claim_recharge(
    user_id: uuid.UUID,
    idempotency_key: str,
    meta: OpMeta | None = None,
    maker: async_sessionmaker[AsyncSession] | None = None,
) -> LedgerResult:
    meta = meta or OpMeta()

    async def planner(ctx: PlanContext) -> Plan:
        w = ctx.wallet
        st = economy.recharge_status(
            w.available, w.reserved, w.surplus,
            await _open_reservations(ctx.db, user_id), await _recent_topups(ctx.db, user_id, ctx.now), ctx.now,
        )  # fmt: skip
        if not st.eligible:
            raise RechargeNotEligible("La recarga no está disponible.", reason=st.reason, available_at=st.available_at)
        return Plan(
            (Posting("issuance", -RECOVERY_TOPUP), Posting("player_available", RECOVERY_TOPUP)),
            audit={"used_in_window": st.used_in_window},
        )

    return await _run(
        user_id, tx_type="recovery_topup", action="recharge", key=_client_key("recharge", idempotency_key),
        planner=planner, params={"op": "recovery_topup"}, meta=meta, maker=maker,
    )  # fmt: skip


async def release_surplus(
    user_id: uuid.UUID,
    idempotency_key: str,
    meta: OpMeta | None = None,
    maker: async_sessionmaker[AsyncSession] | None = None,
) -> LedgerResult:
    """Libera min(excedente, holgura). Sin parámetro de importe: lo calcula el servidor con el monedero bloqueado."""
    meta = meta or OpMeta()

    async def planner(ctx: PlanContext) -> Plan:
        w = ctx.wallet
        x = economy.max_release(w.surplus, w.available, w.reserved)
        if x <= 0:
            reason = "no_surplus" if w.surplus == 0 else "no_headroom"
            raise NothingToRelease("No hay nada que liberar.", reason=reason)
        return Plan(
            (Posting("player_surplus", -x), Posting("player_available", x)),
            audit={
                "released": x,
                "surplus_before": w.surplus,
                "headroom_before": economy.headroom(w.available, w.reserved),
            },
        )

    return await _run(
        user_id, tx_type="surplus_release", action="release", key=_client_key("release", idempotency_key),
        planner=planner, params={"op": "surplus_release"}, meta=meta, maker=maker,
    )  # fmt: skip


# ------------------------------------------------------------------------------------------------ interfaz interna para los juegos
def build_reserve(
    user_id: uuid.UUID,
    amount: int,
    reservation_id: uuid.UUID,
    *,
    key: str | None = None,
    meta: OpMeta | None = None,
) -> LedgerRequest:
    """Solicitud de reserva (A -> R) para ejecutarla en la transacción del llamador (`ledger.post`) o por sí sola."""
    meta = meta or OpMeta(actor_type="system")
    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0 or amount > INT64_MAX:
        raise InvalidAmount("el importe debe ser un entero positivo")

    async def planner(ctx: PlanContext) -> Plan:
        if ctx.wallet.available < amount:
            raise InsufficientFunds("el saldo disponible no cubre la apuesta")
        existing = (
            await ctx.db.execute(
                text("SELECT 1 FROM ledger_transactions WHERE type = 'bet_place' AND reservation_id = :r"),
                {"r": reservation_id},
            )
        ).first()
        if existing:
            raise ReservationClosed("la reserva ya existe", code="reservation_exists", reason="exists")
        return Plan(
            (Posting("player_available", -amount), Posting("player_reserved", amount)), reservation_id=reservation_id
        )

    return _make_request(
        user_id, tx_type="bet_place", key=key or f"reserve:{reservation_id}", planner=planner,
        params={"amount": amount, "reservation": str(reservation_id)}, meta=meta, reservation_id=reservation_id,
    )  # fmt: skip


async def reserve(
    user_id: uuid.UUID,
    amount: int,
    reservation_id: uuid.UUID,
    *,
    key: str | None = None,
    meta: OpMeta | None = None,
    maker: async_sessionmaker[AsyncSession] | None = None,
) -> LedgerResult:
    """Reserva `amount` (A -> R) para una apuesta futura. Solo desde el disponible: el excedente jamás se apuesta."""
    meta = meta or OpMeta(actor_type="system")
    req = build_reserve(user_id, amount, reservation_id, key=key, meta=meta)
    return await _run_request(user_id, "reserve", req, meta, maker)


async def _owner_of(reservation_id: uuid.UUID) -> uuid.UUID:
    async with get_sessionmaker()() as db:
        row = (
            await db.execute(
                text("SELECT stream_id FROM ledger_transactions WHERE type = 'bet_place' AND reservation_id = :r"),
                {"r": reservation_id},
            )
        ).scalar_one_or_none()
    if row is None:
        raise ReservationNotFound("la reserva no existe")
    return row  # type: ignore[no-any-return]


def build_settle(
    user_id: uuid.UUID,
    reservation_id: uuid.UUID,
    payout: int,
    *,
    key: str | None = None,
    meta: OpMeta | None = None,
) -> LedgerRequest:
    """Solicitud de liquidación: la apuesta se consume y `payout` (>= 0, premio TOTAL calculado por el servidor del
    juego) se acredita ÍNTEGRO: primero al disponible hasta la holgura y el resto al excedente."""
    meta = meta or OpMeta(actor_type="system")
    if isinstance(payout, bool) or not isinstance(payout, int) or payout < 0 or payout > INT64_MAX // 4:
        raise InvalidAmount("el premio debe ser un entero no negativo")

    async def planner(ctx: PlanContext) -> Plan:
        stake, closed = await _reservation_state(ctx.db, user_id, reservation_id)
        if closed:
            raise ReservationClosed("la reserva ya está cerrada", reason=closed)
        w = ctx.wallet
        to_a, to_s = economy.split_prize(payout, economy.headroom(w.available, w.reserved - stake))
        postings = [Posting("player_reserved", -stake), Posting("house", stake)]
        if payout:
            postings.append(Posting("house", -payout))
        if to_a:
            postings.append(Posting("player_available", to_a))
        if to_s:
            postings.append(Posting("player_surplus", to_s))
        return Plan(
            tuple(postings),
            reservation_id=reservation_id,
            audit={"stake": stake, "payout": payout, "to_available": to_a, "to_surplus": to_s},
        )

    return _make_request(
        user_id, tx_type="bet_settle", key=key or f"settle:{reservation_id}", planner=planner,
        params={"reservation": str(reservation_id), "payout": payout}, meta=meta, reservation_id=reservation_id,
    )  # fmt: skip


async def settle(
    reservation_id: uuid.UUID,
    payout: int,
    *,
    key: str | None = None,
    meta: OpMeta | None = None,
    maker: async_sessionmaker[AsyncSession] | None = None,
) -> LedgerResult:
    meta = meta or OpMeta(actor_type="system")
    if isinstance(payout, bool) or not isinstance(payout, int) or payout < 0 or payout > INT64_MAX // 4:
        raise InvalidAmount("el premio debe ser un entero no negativo")
    user_id = await _owner_of(reservation_id)
    req = build_settle(user_id, reservation_id, payout, key=key, meta=meta)
    return await _run_request(user_id, "settle", req, meta, maker)


def build_refund(
    user_id: uuid.UUID,
    reservation_id: uuid.UUID,
    *,
    key: str | None = None,
    meta: OpMeta | None = None,
) -> LedgerRequest:
    """Solicitud de reembolso (R -> A). W no cambia, así que nunca puede desbordar el límite."""
    meta = meta or OpMeta(actor_type="system")

    async def planner(ctx: PlanContext) -> Plan:
        stake, closed = await _reservation_state(ctx.db, user_id, reservation_id)
        if closed:
            raise ReservationClosed("la reserva ya está cerrada", reason=closed)
        return Plan(
            (Posting("player_reserved", -stake), Posting("player_available", stake)),
            reservation_id=reservation_id,
            audit={"stake": stake},
        )

    return _make_request(
        user_id, tx_type="refund", key=key or f"refund:{reservation_id}", planner=planner,
        params={"reservation": str(reservation_id)}, meta=meta, reservation_id=reservation_id,
    )  # fmt: skip


async def refund(
    reservation_id: uuid.UUID,
    *,
    key: str | None = None,
    meta: OpMeta | None = None,
    maker: async_sessionmaker[AsyncSession] | None = None,
) -> LedgerResult:
    meta = meta or OpMeta(actor_type="system")
    user_id = await _owner_of(reservation_id)
    req = build_refund(user_id, reservation_id, key=key, meta=meta)
    return await _run_request(user_id, "refund", req, meta, maker)


# ------------------------------------------------------------------------------------------------ historial y estadísticas


async def history(
    db: AsyncSession, user_id: uuid.UUID, *, before_seq: int | None = None, limit: int = 20
) -> list[dict[str, Any]]:
    """Movimientos del propio jugador, del más reciente al más antiguo (paginación por `stream_seq`)."""
    limit = max(1, min(limit, 50))
    rows = (
        await db.execute(
            text(
                "SELECT t.id, t.stream_seq, t.type, t.created_at, t.reservation_id, t.after_available, t.after_reserved, "
                "t.after_surplus, COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_available'), 0) AS da, COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_reserved'), 0) AS dr, COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_surplus'), 0) AS ds FROM ledger_transactions t JOIN ledger_entries e ON e.tx_id = t.id "
                "JOIN ledger_accounts a ON a.id = e.account_id WHERE t.stream_id = :u "
                "AND (CAST(:before AS bigint) IS NULL OR t.stream_seq < CAST(:before AS bigint)) "
                "GROUP BY t.id ORDER BY t.stream_seq DESC LIMIT :lim"
            ),
            {"u": user_id, "before": before_seq, "lim": limit},
        )
    ).all()
    return [
        {
            "id": str(r[0]),
            "seq": r[1],
            "type": r[2],
            "created_at": r[3],
            "reservation_id": str(r[4]) if r[4] else None,
            "delta": {"available": r[8], "reserved": r[9], "surplus": r[10]},
            "after": {"available": r[5], "reserved": r[6], "surplus": r[7]},
        }
        for r in rows
    ]


async def stats(db: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    row = (
        await db.execute(
            text(
                "WITH x AS (SELECT t.type, COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_available'), 0) AS da, COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_reserved'), 0) AS dr, COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_surplus'), 0) AS ds FROM ledger_transactions t JOIN ledger_entries e ON e.tx_id = t.id "
                "JOIN ledger_accounts a ON a.id = e.account_id WHERE t.stream_id = :u GROUP BY t.id) "
                "SELECT count(*), "
                "count(*) FILTER (WHERE type = 'daily_bonus'), count(*) FILTER (WHERE type = 'recovery_topup'), "
                "count(*) FILTER (WHERE type = 'surplus_release'), count(*) FILTER (WHERE type = 'refund'), "
                "COALESCE(sum(dr) FILTER (WHERE type = 'bet_place'), 0), "
                "COALESCE(sum(da + ds) FILTER (WHERE type = 'bet_settle'), 0), "
                "COALESCE(sum(-dr) FILTER (WHERE type = 'bet_settle'), 0), "
                "count(*) FILTER (WHERE type = 'bet_settle' AND da + ds > 0), "
                "count(*) FILTER (WHERE type = 'bet_settle' AND da + ds = 0), "
                "COALESCE(sum(ds) FILTER (WHERE type = 'bet_settle'), 0), "
                "COALESCE(sum(ds) FILTER (WHERE type = 'surplus_release'), 0) FROM x"
            ),
            {"u": user_id},
        )
    ).one()
    settled_stake, paid = int(row[7]), int(row[6])
    return {
        "transactions": int(row[0]),
        "bonuses_claimed": int(row[1]),
        "recharges_used": int(row[2]),
        "surplus_releases": int(row[3]),
        "refunds": int(row[4]),
        "total_reserved": int(row[5]),
        "bets_settled_won": int(row[8]),
        "bets_settled_lost": int(row[9]),
        "total_staked_settled": settled_stake,
        "total_paid_out": paid,
        "net_result": paid - settled_stake,
        "surplus_from_prizes": int(row[10]),
        "surplus_released": -int(row[11]),
    }


# ------------------------------------------------------------------------------------------------ clasificación


async def leaderboard(db: AsyncSession, *, limit: int = 20, offset: int = 0) -> list[dict[str, Any]]:
    """Por PATRIMONIO TOTAL (A+R+S). Sin bots, sin cuentas suspendidas o cerradas, solo perfiles públicos."""
    limit = max(1, min(limit, 50))
    rows = (
        await db.execute(
            text(
                "SELECT p.alias, p.avatar_key, w.net_worth FROM wallets w JOIN users u ON u.id = w.user_id JOIN profiles p ON p.user_id = u.id WHERE w.kind = 'player' AND u.status = 'active' AND NOT u.is_bot AND p.stats_visibility = 'public' "
                "ORDER BY w.net_worth DESC, w.created_at ASC, w.user_id ASC LIMIT :lim OFFSET :off"
            ),
            {"lim": limit, "off": max(0, offset)},
        )
    ).all()
    return [{"rank": offset + i + 1, "alias": r[0], "avatar": r[1], "net_worth": int(r[2])} for i, r in enumerate(rows)]


async def my_rank(db: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
    me = (
        await db.execute(
            text(
                "SELECT w.net_worth, p.stats_visibility FROM wallets w JOIN users u ON u.id = w.user_id JOIN profiles p ON p.user_id = u.id WHERE w.kind = 'player' AND u.status = 'active' AND NOT u.is_bot AND w.user_id = :u"
            ),
            {"u": user_id},
        )
    ).one_or_none()
    if me is None:
        return {"rank": None, "net_worth": None, "visible": False}
    if me[1] != "public":
        return {"rank": None, "net_worth": int(me[0]), "visible": False}
    ahead = (
        await db.execute(
            text(
                "SELECT count(*) FROM wallets w JOIN users u ON u.id = w.user_id JOIN profiles p ON p.user_id = u.id WHERE w.kind = 'player' AND u.status = 'active' AND NOT u.is_bot AND p.stats_visibility = 'public' AND w.net_worth > :n"
            ),
            {"n": me[0]},
        )
    ).scalar_one()
    return {"rank": int(ahead) + 1, "net_worth": int(me[0]), "visible": True}


__all__ = [
    "FUNDS_CAP",
    "OpMeta",
    "WalletView",
    "claim_bonus",
    "claim_recharge",
    "get_view",
    "history",
    "leaderboard",
    "my_rank",
    "refund",
    "release_surplus",
    "reserve",
    "settle",
    "stats",
]


async def describe_tx(db: AsyncSession, user_id: uuid.UUID, tx_id: uuid.UUID) -> dict[str, Any] | None:
    """Detalle (movimientos por cuenta) de UNA transacción del propio jugador. None si no es suya."""
    row = (
        await db.execute(
            text(
                "SELECT t.type, COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_available'), 0) AS da, COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_reserved'), 0) AS dr, COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_surplus'), 0) AS ds FROM ledger_transactions t JOIN ledger_entries e ON e.tx_id = t.id "
                "JOIN ledger_accounts a ON a.id = e.account_id WHERE t.id = :t AND t.stream_id = :u GROUP BY t.id"
            ),
            {"t": tx_id, "u": user_id},
        )
    ).one_or_none()
    if row is None:
        return None
    return {"type": row[0], "delta": {"available": row[1], "reserved": row[2], "surplus": row[3]}}


async def reverse_transaction(
    user_id: uuid.UUID,
    tx_id: uuid.UUID,
    *,
    key: str,
    reason: str,
    meta: OpMeta,
) -> LedgerResult:
    """Reversión por asiento compensatorio. Si el jugador YA gastó los créditos, se RECHAZA (sin deuda ni saldos
    negativos) y el rechazo queda en la auditoría. Uso interno/administrativo: no hay endpoint público."""
    from app.modules.wallet import ledger

    try:
        async with get_sessionmaker()() as db:
            result = await ledger.reverse(
                db,
                user_id=user_id,
                tx_id=tx_id,
                idempotency_key=key,
                actor_type=meta.actor_type,
                actor_id=meta.actor_id,
                reason=reason,
            )
            await db.commit()
            return result
    except InsufficientFunds as exc:
        rejection = BusinessRejection(str(exc), code="reversal_funds_spent", reason="funds_spent")
        await _audit_rejection(user_id, "reversal", rejection, meta)
        raise


# ------------------------------------------------------------------------------------------------ depósitos de prueba
async def credit_deposit(
    user_id: uuid.UUID,
    deposit_id: uuid.UUID,
    meta: OpMeta | None = None,
    maker: async_sessionmaker[AsyncSession] | None = None,
) -> LedgerResult:
    """Acredita un depósito de PRUEBA ya confirmado por Stripe (modo prueba). Lo llama solo `payments.service`
    después de verificar la sesión de pago. En la MISMA transacción del asiento marca el depósito como pagado; la base
    exige (ledger_grammar) que el asiento corresponda a un depósito pagado de este jugador y por su importe exacto.
    El importe lo pone la fila del depósito, nunca el cliente. Lo que no quepa bajo el límite va al excedente."""
    meta = meta or OpMeta()

    async def planner(ctx: PlanContext) -> Plan:
        row = (
            await ctx.db.execute(
                text(
                    "UPDATE payment_deposits SET status = 'paid', paid_at = clock_timestamp() "
                    "WHERE id = :i AND user_id = :u AND status = 'open' RETURNING credits"
                ),
                {"i": deposit_id, "u": user_id},
            )
        ).first()
        if row is None:
            raise InvalidPosting("el depósito no está pendiente de acreditar")
        amount = int(row[0])
        hol = economy.headroom(ctx.wallet.available, ctx.wallet.reserved)
        to_available, to_surplus = economy.split_prize(amount, max(0, hol))
        postings = [Posting("issuance", -amount)]
        if to_available:
            postings.append(Posting("player_available", to_available))
        if to_surplus:
            postings.append(Posting("player_surplus", to_surplus))
        return Plan(tuple(postings), audit={"deposit_id": str(deposit_id), "test_mode": True, "to_surplus": to_surplus})

    return await _run(
        user_id, tx_type="deposit", action="deposit", key=f"deposit:{deposit_id}", planner=planner,
        params={"op": "deposit", "deposit_id": str(deposit_id)}, meta=meta, maker=maker,
    )  # fmt: skip


# ------------------------------------------------------------------------------------------------ compras de fichas
async def credit_purchase(user_id: uuid.UUID, purchase_id: uuid.UUID, mp_payment_id: str, meta: OpMeta) -> LedgerResult:
    """Acredita una compra de fichas YA verificada en la API de Mercado Pago (lo llama solo `payments.mercadopago`).
    En la MISMA transacción marca la compra como acreditada con el id del pago (único). La base exige que el asiento
    corresponda a una compra acreditada de este jugador por sus fichas exactas. Idempotente por compra."""

    async def planner(ctx: PlanContext) -> Plan:
        row = (
            await ctx.db.execute(
                text(
                    "UPDATE chip_purchases SET status = 'acreditada', mp_payment_id = :p, credited_at = clock_timestamp() "
                    "WHERE id = :i AND user_id = :u AND status IN ('pendiente', 'rechazada') RETURNING chips"
                ),
                {"i": purchase_id, "u": user_id, "p": mp_payment_id},
            )
        ).first()
        if row is None:
            raise InvalidPosting("la compra no está pendiente de acreditar")
        amount = int(row[0])
        to_available, to_surplus = economy.split_prize(
            amount, max(0, economy.headroom(ctx.wallet.available, ctx.wallet.reserved))
        )
        postings = [Posting("issuance", -amount)]
        if to_available:
            postings.append(Posting("player_available", to_available))
        if to_surplus:
            postings.append(Posting("player_surplus", to_surplus))
        return Plan(tuple(postings), audit={"purchase_id": str(purchase_id), "mp_payment_id": mp_payment_id})

    return await _run(
        user_id, tx_type="chip_purchase", action="chip_purchase", key=f"purchase:{purchase_id}", planner=planner,
        params={"op": "chip_purchase", "purchase_id": str(purchase_id)}, meta=meta,
    )  # fmt: skip


class _NothingToRemove(Exception):
    pass


async def remove_purchase_chips(user_id: uuid.UUID, purchase_id: uuid.UUID, meta: OpMeta) -> int:
    """Devolución o contracargo: retira las fichas de esa compra (del disponible y luego del excedente). Si el jugador
    ya las gastó, retira lo que quede: nunca deja saldos negativos ni crea deuda. Devuelve las fichas retiradas."""
    removed = 0

    async def planner(ctx: PlanContext) -> Plan:
        nonlocal removed
        chips = (
            await ctx.db.execute(
                text("SELECT chips FROM chip_purchases WHERE id = :i AND user_id = :u AND status = 'acreditada'"),
                {"i": purchase_id, "u": user_id},
            )
        ).scalar_one_or_none()
        if chips is None:
            raise InvalidPosting("la compra no está acreditada")
        from_available = min(int(chips), ctx.wallet.available)
        from_surplus = min(int(chips) - from_available, ctx.wallet.surplus)
        removed = from_available + from_surplus
        if removed == 0:
            raise _NothingToRemove
        await ctx.db.execute(
            text("UPDATE chip_purchases SET status = 'devuelta', chips_removed = :r WHERE id = :i"),
            {"i": purchase_id, "r": removed},
        )
        postings = [Posting("issuance", removed)]
        if from_available:
            postings.append(Posting("player_available", -from_available))
        if from_surplus:
            postings.append(Posting("player_surplus", -from_surplus))
        return Plan(tuple(postings), audit={"purchase_id": str(purchase_id), "chips_removed": removed})

    try:
        await _run(
            user_id, tx_type="chip_purchase_refund", action="chip_purchase_refund",
            key=f"refund:purchase:{purchase_id}", planner=planner,
            params={"op": "chip_purchase_refund", "purchase_id": str(purchase_id)}, meta=meta,
        )  # fmt: skip
    except _NothingToRemove:
        # shortcut: sin fichas que retirar solo se marca devuelta, fuera del bloqueo del monedero (no hay asiento).
        async with get_sessionmaker()() as db:
            await db.execute(
                text("UPDATE chip_purchases SET status = 'devuelta' WHERE id = :i AND status = 'acreditada'"),
                {"i": purchase_id},
            )
            await db.commit()
    return removed
