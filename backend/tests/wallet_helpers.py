"""Ayudas para las pruebas del ledger. `raw_post` replica la mecánica del servicio pero permite fabricar asientos
HOSTILES o defectuosos (descuadrados, con saldos declarados falsos, sin auditoría, en varias sentencias…) para
comprobar que PostgreSQL —y no solo el código Python— los rechaza."""

import contextlib
import hashlib
import uuid
from collections.abc import AsyncIterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import insert, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.security.models import UserRole
from app.modules.users.models import Profile, User
from app.modules.wallet import hashing
from app.modules.wallet.ledger import LedgerRequest, Posting, execute, open_wallet
from app.modules.wallet.models import LedgerAccount, LedgerEntry, LedgerTransaction, Wallet
from tests.conftest import role_engine, unique_alias, unique_email

PLAYER = ("player_available", "player_reserved", "player_surplus")


async def make_user(
    *, verified: bool = True, admin: bool = False, bot: str | None = None, status: str = "active", wallet: bool = True
) -> uuid.UUID:
    async with get_sessionmaker()() as db:
        now = datetime.now(UTC)
        user = User(
            email=unique_email("w"),
            password_hash="x",
            status=status,
            email_verified_at=now if verified else None,
            age_confirmed_at=now,
            is_bot=bool(bot),
            bot_kind=bot,
        )
        db.add(user)
        await db.flush()
        db.add(Profile(user_id=user.id, alias=unique_alias()))
        if wallet:
            await open_wallet(db, user.id)
        await db.commit()
        uid = user.id
    if admin:  # R1: el rol de la aplicación ya no puede asignarlo
        eng = owner_engine()
        async with eng.begin() as conn:
            await conn.execute(insert(UserRole).values(user_id=uid, role="admin"))
        await eng.dispose()
    return uid


async def fund(user_id: uuid.UUID, amount: int) -> None:
    """Acredita `amount` por la vía contable normal (ajuste con la cuenta de emisión)."""
    await execute(
        LedgerRequest(
            user_id=user_id,
            type="admin_adjust",
            idempotency_key=f"fund-{uuid.uuid4().hex}",
            postings=(Posting("issuance", -amount), Posting("player_available", amount)),
            actor_type="admin",
            actor_id="test",
        )
    )


async def balances(user_id: uuid.UUID) -> tuple[int, int, int, int]:
    async with get_sessionmaker()() as db:
        row = (
            await db.execute(
                select(Wallet.available, Wallet.reserved, Wallet.surplus, Wallet.version).where(
                    Wallet.user_id == user_id
                )
            )
        ).one()
        return (row[0], row[1], row[2], row[3])


async def count(sql: str, **params: Any) -> int:
    async with get_sessionmaker()() as db:
        return int((await db.execute(text(sql), params)).scalar_one())


async def tx_count(user_id: uuid.UUID | None = None) -> int:
    if user_id is None:
        return await count("SELECT count(*) FROM ledger_transactions")
    return await count("SELECT count(*) FROM ledger_transactions WHERE stream_id = :u", u=user_id)


async def raw_post(
    db: AsyncSession,
    user_id: uuid.UUID,
    tx_type: str,
    postings: Sequence[tuple[str | uuid.UUID, int]],
    *,
    key: str | None = None,
    declared: tuple[int, int, int] | None = None,
    with_audit: bool = True,
    extra_pair: bool = False,
    reservation_id: uuid.UUID | None = None,
    reverses_tx_id: uuid.UUID | None = None,
    seq: int | None = None,
    actor_type: str = "system",
    created_offset_hours: float = 0,
) -> uuid.UUID:
    """Inserta cabecera + entradas + auditoría SIN comprobaciones de negocio. No confirma."""
    wallet = (
        await db.execute(
            select(Wallet)
            .where(Wallet.user_id == user_id)
            .with_for_update(key_share=True)
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    accounts = (
        await db.execute(
            select(LedgerAccount.id, LedgerAccount.kind).where(
                (LedgerAccount.user_id == user_id) | (LedgerAccount.user_id.is_(None))
            )
        )
    ).all()
    by_kind = {k: i for i, k in accounts}
    kind_of = {i: k for i, k in accounts}
    delta = dict.fromkeys(PLAYER, 0)
    entries: list[tuple[int, uuid.UUID, int]] = []
    for n, (acct, amount) in enumerate(postings, start=1):
        account_id = acct if isinstance(acct, uuid.UUID) else by_kind[acct]
        entries.append((n, account_id, amount))
        kind = kind_of.get(account_id)
        if kind in delta:
            delta[kind] += amount
    after = declared or (
        wallet.available + delta["player_available"],
        wallet.reserved + delta["player_reserved"],
        wallet.surplus + delta["player_surplus"],
    )
    now = (await db.execute(text("SELECT clock_timestamp()"))).scalar_one() + timedelta(hours=created_offset_hours)
    prev = (
        await db.execute(
            select(LedgerTransaction.hash)
            .where(LedgerTransaction.stream_id == user_id)
            .order_by(LedgerTransaction.stream_seq.desc())
            .limit(1)
        )
    ).scalar_one_or_none() or hashing.GENESIS
    tx_id = hashing.new_tx_id()
    key = key or f"raw-{uuid.uuid4().hex}"
    fp = hashlib.sha256(key.encode()).digest()
    seq_no = seq if seq is not None else wallet.version + 1
    result = {"after": {"available": after[0], "reserved": after[1], "surplus": after[2]}}
    payload = hashing.header_payload(
        tx_id=tx_id, stream_id=user_id, stream_seq=seq_no, tx_type=tx_type, idempotency_key=key, fingerprint=fp,
        reservation_id=reservation_id, reverses_tx_id=reverses_tx_id, actor_type=actor_type, actor_id=None,
        after=after, created_at=now, result=result, entries=entries,
    )  # fmt: skip
    await db.execute(
        insert(LedgerTransaction).values(
            id=tx_id, stream_id=user_id, stream_seq=seq_no, type=tx_type, idempotency_key=key, request_fingerprint=fp,
            reservation_id=reservation_id, reverses_tx_id=reverses_tx_id, actor_type=actor_type, actor_id=None,
            after_available=after[0], after_reserved=after[1], after_surplus=after[2], result=result,
            created_at=now, prev_hash=prev, hash=hashing.tx_hash(prev, payload),
        )
    )  # fmt: skip
    await db.execute(
        insert(LedgerEntry).values([{"tx_id": tx_id, "seq": s, "account_id": a, "amount": m} for s, a, m in entries])
    )
    if extra_pair:  # segunda sentencia de entradas en la misma transacción (prohibido por diseño)
        await db.execute(
            insert(LedgerEntry).values(
                [
                    {"tx_id": tx_id, "seq": 90, "account_id": by_kind["issuance"], "amount": -1},
                    {"tx_id": tx_id, "seq": 91, "account_id": by_kind["player_available"], "amount": 1},
                ]
            )
        )
    if with_audit:
        await audit.append(
            db, stream_id=f"wallet:{user_id}", actor_type=actor_type, action=f"wallet.{tx_type}",
            entity_type="ledger_tx", entity_id=str(tx_id), data={"ledger_tx_id": str(tx_id)},
        )  # fmt: skip
    return tx_id


async def attempt(
    user_id: uuid.UUID, tx_type: str, postings: Sequence[tuple[str | uuid.UUID, int]], **kw: Any
) -> str | None:
    """Intenta un asiento crudo y lo confirma. Devuelve el mensaje de error de PostgreSQL, o None si se aceptó."""
    async with get_sessionmaker()() as db:
        try:
            await raw_post(db, user_id, tx_type, postings, **kw)
            await db.commit()
            return None
        except DBAPIError as exc:
            await db.rollback()
            return str(exc.orig) + " " + str(getattr(exc.orig, "__cause__", ""))


@contextlib.asynccontextmanager
async def production_guards() -> AsyncIterator[None]:
    """Deja la base de PRUEBAS como la de producción: sin atajos y con las protecciones de la tesorería encendidas."""
    await _switch(
        "ALTER TABLE ledger_transactions DISABLE TRIGGER aaa_test_autoapprove",
        "ALTER TABLE ledger_transactions DISABLE TRIGGER aaa_test_unlinked",
        "ALTER TABLE ledger_transactions ENABLE TRIGGER ledger_settlement_requires_game",
        "ALTER TABLE ledger_transactions ENABLE TRIGGER ledger_admin_requires_treasurer",
        "ALTER TABLE admin_requests ENABLE TRIGGER admin_requests_requires_signatures",
    )
    try:
        yield
    finally:
        await _switch(
            "ALTER TABLE ledger_transactions ENABLE TRIGGER aaa_test_autoapprove",
            "ALTER TABLE ledger_transactions DISABLE TRIGGER ledger_admin_requires_treasurer",
            "ALTER TABLE admin_requests DISABLE TRIGGER admin_requests_requires_signatures",
        )


async def _switch(*statements: str) -> None:
    eng = owner_engine()
    async with eng.begin() as conn:
        for statement in statements:
            await conn.exec_driver_sql(statement)
    await eng.dispose()


@contextlib.asynccontextmanager
async def unlinked_settlements_allowed() -> AsyncIterator[None]:
    """SOLO para las pruebas contables que liquidan reservas sin juego: apaga esa protección y anota cada asiento."""
    await _switch(
        "ALTER TABLE ledger_transactions DISABLE TRIGGER ledger_settlement_requires_game",
        "ALTER TABLE ledger_transactions ENABLE TRIGGER aaa_test_unlinked",
    )
    try:
        yield
    finally:
        await _switch(
            "ALTER TABLE ledger_transactions ENABLE TRIGGER ledger_settlement_requires_game",
            "ALTER TABLE ledger_transactions DISABLE TRIGGER aaa_test_unlinked",
        )


def owner_engine():  # type: ignore[no-untyped-def]
    return role_engine("vc_migrator", "/run/secrets/vc_migrator_password")


def readonly_engine():  # type: ignore[no-untyped-def]
    return role_engine("vc_readonly", "/run/secrets/vc_readonly_password")


def maintenance_engine():  # type: ignore[no-untyped-def]
    return role_engine("vc_maintenance", "/run/secrets/vc_maintenance_password")


async def run_sql(engine, sql: str, **params: Any) -> str | None:  # type: ignore[no-untyped-def]
    """Ejecuta una sentencia con otro rol; devuelve el mensaje de error o None."""
    try:
        async with engine.begin() as conn:
            await conn.execute(text(sql), params)
        return None
    except DBAPIError as exc:
        return str(exc.orig) + " " + str(getattr(exc.orig, "__cause__", ""))
    finally:
        await engine.dispose()


@contextlib.asynccontextmanager
async def triggers_off(conn: Any, *tables: str) -> AsyncIterator[None]:
    """Apaga TODOS los disparadores de esas tablas y, al terminar, deja encendidos SOLO los que lo estaban (así no se
    reactivan por accidente los atajos de pruebas ni las protecciones que estén apagadas en ese momento)."""
    enabled: list[tuple[str, str]] = []
    for table in tables:
        rows = await conn.execute(
            text(
                "SELECT tgname FROM pg_trigger WHERE tgrelid = CAST(:t AS regclass) AND NOT tgisinternal AND tgenabled = 'O'"
            ),
            {"t": table},
        )
        enabled += [(table, r[0]) for r in rows.all()]
        await conn.execute(text(f"ALTER TABLE {table} DISABLE TRIGGER USER"))
    yield
    for table, name in enabled:
        await conn.execute(text(f"ALTER TABLE {table} ENABLE TRIGGER {name}"))


async def backdate(user_id: uuid.UUID, tx_type: str, *, hours: float) -> None:
    """Viaja en el tiempo SOLO en pruebas: retrasa la fecha de las transacciones de un tipo (dueño del esquema,
    disparadores suspendidos en la base de PRUEBAS). Rompe a propósito la cadena de hashes de ese monedero."""
    eng = owner_engine()
    try:
        async with eng.begin() as conn, triggers_off(conn, "ledger_transactions"):
            await conn.execute(
                text(
                    "UPDATE ledger_transactions SET created_at = created_at - make_interval(secs => :s) "
                    "WHERE stream_id = :u AND type = :t"
                ),
                {"s": hours * 3600, "u": user_id, "t": tx_type},
            )
    finally:
        await eng.dispose()


async def user_id_of(email: str) -> uuid.UUID:
    async with get_sessionmaker()() as db:
        return (await db.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email})).scalar_one()  # type: ignore[no-any-return]


async def spend(user_id: uuid.UUID, amount: int) -> None:
    """Gasta `amount` del disponible por la vía contable (ajuste negativo de prueba)."""
    await execute(
        LedgerRequest(
            user_id=user_id,
            type="admin_adjust",
            idempotency_key=f"spend-{uuid.uuid4().hex}",
            postings=(Posting("issuance", amount), Posting("player_available", -amount)),
            actor_type="admin",
            actor_id="test",
        )
    )
