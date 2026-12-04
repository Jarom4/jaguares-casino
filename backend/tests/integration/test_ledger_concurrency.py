"""Concurrencia REAL contra PostgreSQL. Cada escenario: (a) arranca las tareas a la vez desde conexiones distintas,
(b) se REPITE, (c) comprueba invariantes y el conjunto de resultados válidos (no un único valor) y (d) incluye
«coreografías deterministas» y pruebas con DIENTES (quitar una protección debe romper la prueba).

Las pruebas con dientes desactivan una protección SOLO dentro de la prueba (monkeypatch o ALTER TABLE ... DISABLE TRIGGER
con el dueño del esquema, restaurado en `finally`); el código de producción no tiene ningún modo inseguro.
"""

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.session import build_url, get_sessionmaker
from app.modules.wallet import ledger
from app.modules.wallet.errors import CapExceeded, InsufficientFunds, LedgerRejected
from app.modules.wallet.ledger import LedgerRequest, LedgerResult, Posting, execute
from app.modules.wallet.models import Wallet
from app.modules.wallet.verify import verify_ledger
from tests.wallet_helpers import attempt, balances, count, fund, make_user, owner_engine, run_sql, tx_count

# R1: pruebas CONTABLES que liquidan reservas sin partida (atajo explícito, ver conftest `unlinked_settlements`).
pytestmark = pytest.mark.usefixtures("unlinked_settlements")

CAP = 1_000_000


@pytest_asyncio.fixture
async def maker() -> Any:
    # PostgreSQL admite 50 conexiones EN TOTAL (otras partes de la batería usan algunas): el grupo no puede pedir más de
    # las que existen. Con 30, los 40 monederos siguen compitiendo a la vez; quien no tiene conexión espera su turno.
    eng = create_async_engine(build_url(), pool_size=30, max_overflow=0, pool_timeout=60)
    yield async_sessionmaker(eng, expire_on_commit=False)
    await eng.dispose()


def adjust(user: uuid.UUID, amount: int, key: str | None = None) -> LedgerRequest:
    return LedgerRequest(
        user, "admin_adjust", key or f"adj-{uuid.uuid4().hex}",
        (Posting("issuance", -amount), Posting("player_available", amount)), "admin", "test",
    )  # fmt: skip


def place(user: uuid.UUID, amount: int, res: uuid.UUID | None = None) -> LedgerRequest:
    return LedgerRequest(
        user, "bet_place", f"place-{uuid.uuid4().hex}",
        (Posting("player_available", -amount), Posting("player_reserved", amount)), "system", reservation_id=res or uuid.uuid4(),
    )  # fmt: skip


async def together(factories: list[Callable[[], Awaitable[Any]]]) -> list[Any]:
    """Lanza todas a la vez (barrera) y devuelve resultados o excepciones, sin abortar al primer fallo."""
    barrier = asyncio.Barrier(len(factories))

    async def run(f: Callable[[], Awaitable[Any]]) -> Any:
        await barrier.wait()
        try:
            return await f()
        except Exception as exc:  # noqa: BLE001
            return exc

    return list(await asyncio.gather(*(run(f) for f in factories)))


async def consistent(user: uuid.UUID | None = None) -> None:
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db, user_id=user)
    assert report.ok, report.findings


# ------------------------------------------------------------------------------------------------ C-1
async def test_dos_apuestas_simultaneas_con_el_mismo_saldo(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(25):
        u = await make_user()
        await fund(u, 1_000)
        results = await together(
            [lambda: execute(place(u, 700), maker=maker), lambda: execute(place(u, 700), maker=maker)]
        )
        ok = [r for r in results if isinstance(r, LedgerResult)]
        bad = [r for r in results if isinstance(r, InsufficientFunds)]
        assert len(ok) == 1 and len(bad) == 1, results  # exactamente una apuesta cubierta por el saldo
        assert await balances(u) == (300, 700, 0, 2)
        await consistent(u)


# ------------------------------------------------------------------------------------------------ C-2
async def test_misma_clave_de_idempotencia_en_paralelo(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(15):
        u = await make_user()
        key = f"clave-paralela-{uuid.uuid4().hex[:12]}"
        results = await together([lambda: execute(adjust(u, 250, key), maker=maker) for _ in range(8)])
        assert all(isinstance(r, LedgerResult) for r in results), results
        assert len({r.tx_id for r in results}) == 1  # todas ven LA MISMA transacción
        assert sum(1 for r in results if not r.replayed) == 1  # una sola ejecución real
        assert await balances(u) == (250, 0, 0, 1) and await tx_count(u) == 1
        await consistent(u)


# ------------------------------------------------------------------------------------------------ C-3 (saldo inicial)
async def test_saldo_inicial_solicitado_dos_veces_a_la_vez(maker: async_sessionmaker[AsyncSession]) -> None:
    async def grant(u: uuid.UUID) -> LedgerResult:
        async with maker() as db:
            r = await ledger.grant_signup(db, u)
            await db.commit()
            return r

    for _ in range(15):
        u = await make_user(wallet=False)
        results = await together([lambda: grant(u), lambda: grant(u), lambda: grant(u)])
        assert all(isinstance(r, LedgerResult) for r in results), results
        assert len({r.tx_id for r in results}) == 1 and sum(1 for r in results if not r.replayed) == 1
        assert await balances(u) == (10_000, 0, 0, 1)
        assert (
            await count("SELECT count(*) FROM audit_log WHERE action = 'wallet.opened' AND entity_id = :u", u=str(u))
            == 1
        )
        await consistent(u)


# ------------------------------------------------------------------------------------------------ C-6 (tope) y C-4 (liberación)
async def test_dos_operaciones_que_intentan_superar_el_tope(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(20):
        u = await make_user()
        await fund(u, CAP - 1_000)
        results = await together(
            [lambda: execute(adjust(u, 1_000), maker=maker), lambda: execute(adjust(u, 1_000), maker=maker)]
        )
        assert (
            sum(isinstance(r, LedgerResult) for r in results) == 1
            and sum(isinstance(r, CapExceeded) for r in results) == 1
        ), results
        assert await balances(u) == (CAP, 0, 0, 2)
        await consistent(u)


async def _overflow_state(u: uuid.UUID) -> None:
    """A = 999,000, R = 0, S = 200,000 (docs/08 §4 + una apuesta perdida de 1,000)."""
    await fund(u, 900_000)
    await fund(u, 100_000)
    r1, r2 = uuid.uuid4(), uuid.uuid4()
    await execute(place(u, 100_000, r1))
    await execute(
        LedgerRequest(
            u, "bet_settle", f"settle-{uuid.uuid4().hex}",
            (Posting("player_reserved", -100_000), Posting("house", 100_000), Posting("house", -300_000),
             Posting("player_available", 100_000), Posting("player_surplus", 200_000)),
            "system", reservation_id=r1,
        )
    )  # fmt: skip
    await execute(place(u, 1_000, r2))
    await execute(
        LedgerRequest(
            u,
            "bet_settle",
            f"settle-{uuid.uuid4().hex}",
            (Posting("player_reserved", -1_000), Posting("house", 1_000)),
            "system",
            reservation_id=r2,
        )
    )
    assert await balances(u) == (999_000, 0, 200_000, 6)


async def test_liberacion_simultanea_de_excedente(maker: async_sessionmaker[AsyncSession]) -> None:
    def release() -> LedgerRequest:
        return LedgerRequest(
            u, "surplus_release", f"release-{uuid.uuid4().hex}",
            (Posting("player_surplus", -1_000), Posting("player_available", 1_000)), "player",
        )  # fmt: skip

    for _ in range(8):
        u = await make_user()
        await _overflow_state(u)
        results = await together([lambda: execute(release(), maker=maker) for _ in range(4)])
        assert sum(isinstance(r, LedgerResult) for r in results) == 1, results  # solo cabe una (holgura = 1,000)
        assert all(isinstance(r, (LedgerResult, CapExceeded)) for r in results), results
        assert await balances(u) == (CAP, 0, 199_000, 7)  # nunca se supera el tope ni el excedente
        await consistent(u)


# ------------------------------------------------------------------------------------------------ C-5
async def test_premio_y_apuesta_concurrentes(maker: async_sessionmaker[AsyncSession]) -> None:
    outcomes = set()
    for _ in range(30):
        u = await make_user()
        await fund(u, 1_000)
        r1 = uuid.uuid4()
        await execute(place(u, 500, r1))  # A=500 R=500
        settle = LedgerRequest(
            u, "bet_settle", f"settle-{uuid.uuid4().hex}",
            (Posting("player_reserved", -500), Posting("house", 500), Posting("house", -1_000), Posting("player_available", 1_000)),
            "system", reservation_id=r1,
        )  # fmt: skip
        results = await together([lambda: execute(settle, maker=maker), lambda: execute(place(u, 1_500), maker=maker)])
        assert isinstance(results[0], LedgerResult), results  # el premio SIEMPRE se acredita
        bet_ok = isinstance(results[1], LedgerResult)
        final = await balances(u)
        # Únicos resultados válidos (los dos órdenes serializados posibles):
        #   premio y luego apuesta  -> A=0    R=1,500 (v3)   |   apuesta rechazada y luego premio -> A=1,500 R=0 (v3 / v2)
        if bet_ok:
            assert final == (0, 1_500, 0, 4), final
        else:
            assert isinstance(results[1], InsufficientFunds) and final == (1_500, 0, 0, 3), (final, results[1])
        outcomes.add(bet_ok)
        await consistent(u)
    assert outcomes, "sin resultados"


# ------------------------------------------------------------------------------------------------ campañas
async def test_cientos_de_operaciones_sobre_un_monedero(maker: async_sessionmaker[AsyncSession]) -> None:
    u = await make_user()
    await fund(u, 10_000)

    async def worker() -> list[Any]:
        out = []
        for i in range(10):
            amount = 7 if i % 2 == 0 else -3
            out.append(await execute(adjust(u, amount), maker=maker))
        return out

    results = await together([worker for _ in range(20)])  # 20 tareas x 10 operaciones = 200 concurrentes
    assert not [r for r in results if isinstance(r, Exception)], [r for r in results if isinstance(r, Exception)][:3]
    assert await balances(u) == (10_000 + 20 * (5 * 7 - 5 * 3), 0, 0, 201)
    assert await tx_count(u) == 201
    await consistent(u)


async def test_muchos_monederos_en_paralelo_sin_esperas_cruzadas(maker: async_sessionmaker[AsyncSession]) -> None:
    users = [await make_user() for _ in range(40)]

    async def worker(u: uuid.UUID) -> None:
        for _ in range(5):
            await execute(adjust(u, 10), maker=maker)

    results = await together([lambda u=u: worker(u) for u in users])  # type: ignore[misc]
    assert not [r for r in results if isinstance(r, Exception)], results[:3]
    for u in users:
        assert await balances(u) == (50, 0, 0, 5)
    await consistent()


# ------------------------------------------------------------------------------------------------ coreografías deterministas
async def _waiting_backends(maker: async_sessionmaker[AsyncSession]) -> int:
    async with maker() as db:
        return int(
            (
                await db.execute(
                    text(
                        "SELECT count(*) FROM pg_stat_activity WHERE datname = current_database() "
                        "AND wait_event_type = 'Lock' AND pid <> pg_backend_pid()"
                    )
                )
            ).scalar_one()
        )


async def _wait_until(cond: Callable[[], Awaitable[bool]], timeout: float = 4.0) -> None:
    for _ in range(int(timeout / 0.02)):
        if await cond():
            return
        await asyncio.sleep(0.02)
    raise AssertionError("la condicion no se cumplio a tiempo")


async def test_coreografia_la_segunda_operacion_espera_el_bloqueo_del_monedero(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    u = await make_user()
    holder = maker()
    await holder.execute(
        select(Wallet).where(Wallet.user_id == u).with_for_update(key_share=True)
    )  # retiene el bloqueo
    task = asyncio.create_task(execute(adjust(u, 100), maker=maker))
    await _wait_until(lambda: _is_waiting(maker))
    assert not task.done()  # DE VERDAD está esperando, no corriendo en paralelo
    await holder.rollback()
    await holder.close()
    result = await asyncio.wait_for(task, 5)
    assert result.available == 100 and await balances(u) == (100, 0, 0, 1)


async def _is_waiting(maker: async_sessionmaker[AsyncSession]) -> bool:
    return await _waiting_backends(maker) >= 1


async def test_coreografia_dos_solicitudes_con_la_misma_clave_esperan_y_solo_una_se_ejecuta(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    u = await make_user()
    holder = maker()
    await holder.execute(select(Wallet).where(Wallet.user_id == u).with_for_update(key_share=True))
    key = f"coreografia-{uuid.uuid4().hex[:10]}"
    tasks = [asyncio.create_task(execute(adjust(u, 100, key), maker=maker)) for _ in range(2)]
    await _wait_until(lambda: _two_waiting(maker))
    assert not any(t.done() for t in tasks)
    await holder.rollback()
    await holder.close()
    results = await asyncio.wait_for(asyncio.gather(*tasks), 5)
    assert sorted(r.replayed for r in results) == [False, True] and results[0].tx_id == results[1].tx_id
    assert await balances(u) == (100, 0, 0, 1)


async def _two_waiting(maker: async_sessionmaker[AsyncSession]) -> bool:
    return await _waiting_backends(maker) >= 2


# ------------------------------------------------------------------------------------------------ pruebas con DIENTES
async def test_dientes_sin_bloqueo_la_base_de_datos_rechaza_la_carrera(
    maker: async_sessionmaker[AsyncSession], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Quitando el FOR NO KEY UPDATE y forzando que ambas lean el MISMO estado, el servicio ya no es seguro por sí
    solo; la base de datos (secuencia única + saldos declarados) impide el asiento duplicado. La prueba normal (sin
    mutar) hace que ambas tengan éxito: si esta prueba pasara también con el bloqueo, no tendría dientes."""
    barrier = asyncio.Barrier(2)

    async def unlocked(db: AsyncSession, user_id: uuid.UUID) -> Wallet:
        row = (
            await db.execute(select(Wallet).where(Wallet.user_id == user_id).execution_options(populate_existing=True))
        ).scalar_one()
        snapshot = Wallet(
            user_id=row.user_id,
            kind=row.kind,
            available=row.available,
            reserved=row.reserved,
            surplus=row.surplus,
            version=row.version,
        )
        await barrier.wait()  # ambas han leído la misma versión
        return snapshot

    u = await make_user()
    monkeypatch.setattr(ledger, "_locked_wallet", unlocked)
    results = await together(
        [
            lambda: execute(adjust(u, 100), maker=maker, retries=0),
            lambda: execute(adjust(u, 100), maker=maker, retries=0),
        ]
    )
    monkeypatch.undo()
    assert sum(isinstance(r, LedgerResult) for r in results) == 1, results
    assert sum(isinstance(r, LedgerRejected) for r in results) == 1, results
    assert await balances(u) == (100, 0, 0, 1)  # solo una se aplicó; el saldo no se corrompió
    await consistent(u)


async def test_con_bloqueo_ambas_tienen_exito_y_se_serializan(maker: async_sessionmaker[AsyncSession]) -> None:
    u = await make_user()
    results = await together(
        [lambda: execute(adjust(u, 100), maker=maker), lambda: execute(adjust(u, 100), maker=maker)]
    )
    assert all(isinstance(r, LedgerResult) for r in results), results
    assert await balances(u) == (200, 0, 0, 2)


async def test_dientes_sin_el_disparador_de_derivacion_el_commit_falla() -> None:
    u = await make_user()
    assert await run_sql(owner_engine(), "ALTER TABLE ledger_entries DISABLE TRIGGER ledger_entries_apply") is None
    try:
        with pytest.raises(LedgerRejected, match="declarados distintos de los derivados"):
            await execute(adjust(u, 100))
    finally:
        assert await run_sql(owner_engine(), "ALTER TABLE ledger_entries ENABLE TRIGGER ledger_entries_apply") is None
    assert await balances(u) == (0, 0, 0, 0) and await tx_count(u) == 0
    await execute(adjust(u, 100))  # restaurado: vuelve a funcionar
    assert await balances(u) == (100, 0, 0, 1)


async def test_dientes_sin_la_restriccion_diferida_el_verificador_detecta_el_asiento_descuadrado() -> None:
    """Defensa en profundidad: aun si alguien desactivara la restricción, verify-ledger lo delata."""
    u = await make_user()
    assert (
        await run_sql(owner_engine(), "ALTER TABLE ledger_transactions DISABLE TRIGGER ledger_transactions_check")
        is None
    )
    try:
        assert await attempt(u, "admin_adjust", [("issuance", -500), ("player_available", 400)]) is None  # ahora entra
    finally:
        assert (
            await run_sql(owner_engine(), "ALTER TABLE ledger_transactions ENABLE TRIGGER ledger_transactions_check")
            is None
        )
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db)
    assert not report.ok
    assert {f.check for f in report.findings} >= {"doble_entrada", "identidad_global"}
