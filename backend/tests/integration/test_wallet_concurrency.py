"""Concurrencia REAL de las operaciones económicas (conexiones independientes, arranque simultáneo por barrera,
repeticiones) y fallos/caídas reales del proceso alrededor del saldo inicial y las operaciones con tiempo."""

import asyncio
import os
import subprocess
import sys
import textwrap
import uuid
from collections.abc import Awaitable, Callable
from typing import Any

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.session import build_url, get_sessionmaker
from app.modules.wallet import ledger, service
from app.modules.wallet.errors import (
    BonusCooldown,
    InsufficientFunds,
    NothingToRelease,
    RechargeNotEligible,
    ReservationClosed,
)
from app.modules.wallet.ledger import LedgerRequest, LedgerResult, Posting, execute
from app.modules.wallet.verify import verify_ledger
from tests.wallet_helpers import balances, fund, make_user, spend, tx_count

# R1: pruebas CONTABLES que liquidan reservas sin partida (atajo explícito, ver conftest `unlinked_settlements`).
pytestmark = pytest.mark.usefixtures("unlinked_settlements")

CAP = 1_000_000


@pytest_asyncio.fixture
async def maker() -> Any:
    eng = create_async_engine(build_url(), pool_size=60, max_overflow=0, pool_timeout=30)
    yield async_sessionmaker(eng, expire_on_commit=False)
    await eng.dispose()


async def together(factories: list[Callable[[], Awaitable[Any]]]) -> list[Any]:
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


async def surplus_state(u: uuid.UUID) -> None:
    """A=999,000, R=0, S=200,000."""
    await fund(u, CAP)
    r1, r2 = uuid.uuid4(), uuid.uuid4()
    await service.reserve(u, 100_000, r1)
    await service.settle(r1, 300_000)
    await service.reserve(u, 1_000, r2)
    await service.settle(r2, 0)


# ================================================================================================ bonos
async def test_dos_bonos_simultaneos_solo_se_concede_uno(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(25):
        u = await make_user()
        results = await together(
            [lambda: service.claim_bonus(u, f"bono-{uuid.uuid4().hex[:12]}", maker=maker) for _ in range(2)]
        )
        assert sum(isinstance(r, LedgerResult) for r in results) == 1, results
        assert sum(isinstance(r, BonusCooldown) for r in results) == 1, results
        assert await balances(u) == (1_000, 0, 0, 1)
        await consistent(u)


async def test_ocho_bonos_con_la_misma_clave_son_una_sola_concesion(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(12):
        u = await make_user()
        key = f"bono-igual-{uuid.uuid4().hex[:10]}"
        results = await together([lambda: service.claim_bonus(u, key, maker=maker) for _ in range(8)])
        assert all(isinstance(r, LedgerResult) for r in results), results
        assert len({r.tx_id for r in results}) == 1 and sum(not r.replayed for r in results) == 1
        assert await balances(u) == (1_000, 0, 0, 1)


async def test_bonos_de_muchos_jugadores_a_la_vez(maker: async_sessionmaker[AsyncSession]) -> None:
    users = [await make_user() for _ in range(30)]
    results = await together(
        [lambda u=u: service.claim_bonus(u, f"bono-m-{uuid.uuid4().hex[:12]}", maker=maker) for u in users]
    )  # type: ignore[misc]
    assert all(isinstance(r, LedgerResult) for r in results), [r for r in results if isinstance(r, Exception)][:2]
    for u in users:
        assert await balances(u) == (1_000, 0, 0, 1)
    await consistent()


# ================================================================================================ recargas
async def test_recargas_simultaneas_solo_una(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(20):
        u = await make_user()
        results = await together(
            [lambda: service.claim_recharge(u, f"rec-{uuid.uuid4().hex[:12]}", maker=maker) for _ in range(5)]
        )
        assert sum(isinstance(r, LedgerResult) for r in results) == 1, results
        assert all(isinstance(r, LedgerResult | RechargeNotEligible) for r in results), results
        assert await balances(u) == (5_000, 0, 0, 1)
        await consistent(u)


async def test_rechazos_simultaneos_de_recarga_no_consumen_el_limite(maker: async_sessionmaker[AsyncSession]) -> None:
    u = await make_user()
    await fund(u, 100)  # con saldo no procede
    results = await together(
        [lambda: service.claim_recharge(u, f"rec-{uuid.uuid4().hex[:12]}", maker=maker) for _ in range(6)]
    )
    assert all(isinstance(r, RechargeNotEligible) for r in results)
    await spend(u, 100)
    ok = await service.claim_recharge(u, "rec-despues-0001")  # nada se consumió: procede de inmediato
    assert ok.available == 5_000


# ================================================================================================ reservas, liquidaciones
async def test_reservas_simultaneas_no_gastan_dos_veces_el_mismo_saldo(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(25):
        u = await make_user()
        await fund(u, 1_000)
        results = await together([lambda: service.reserve(u, 700, uuid.uuid4(), maker=maker) for _ in range(2)])
        assert (
            sum(isinstance(r, LedgerResult) for r in results) == 1
            and sum(isinstance(r, InsufficientFunds) for r in results) == 1
        )
        assert await balances(u) == (300, 700, 0, 2)
        await consistent(u)


async def test_liquidacion_duplicada_en_paralelo(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(15):
        u = await make_user()
        await fund(u, 1_000)
        res = uuid.uuid4()
        await service.reserve(u, 300, res)
        same_key = await together(
            [lambda: service.settle(res, 600, maker=maker) for _ in range(6)]
        )  # misma clave derivada
        assert all(isinstance(r, LedgerResult) for r in same_key), same_key
        assert len({r.tx_id for r in same_key}) == 1 and sum(not r.replayed for r in same_key) == 1
        assert await balances(u) == (1_300, 0, 0, 3)  # el premio entró UNA vez


async def test_liquidaciones_con_claves_distintas_solo_una_cierra_la_reserva(
    maker: async_sessionmaker[AsyncSession],
) -> None:
    for _ in range(15):
        u = await make_user()
        await fund(u, 1_000)
        res = uuid.uuid4()
        await service.reserve(u, 300, res)
        results = await together(
            [
                lambda n=n: service.settle(res, 600, key=f"liquida-{n}-{uuid.uuid4().hex[:8]}", maker=maker)
                for n in range(4)
            ]
        )  # type: ignore[misc]
        assert sum(isinstance(r, LedgerResult) for r in results) == 1, results
        assert all(isinstance(r, LedgerResult | ReservationClosed) for r in results), results
        assert (await balances(u))[:3] == (1_300, 0, 0)
        await consistent(u)


async def test_liquidar_y_reembolsar_a_la_vez_solo_un_cierre(maker: async_sessionmaker[AsyncSession]) -> None:
    outcomes = set()
    for _ in range(25):
        u = await make_user()
        await fund(u, 1_000)
        res = uuid.uuid4()
        await service.reserve(u, 300, res)
        results = await together(
            [lambda: service.settle(res, 500, maker=maker), lambda: service.refund(res, maker=maker)]
        )
        assert (
            sum(isinstance(r, LedgerResult) for r in results) == 1
            and sum(isinstance(r, ReservationClosed) for r in results) == 1
        )
        final = (await balances(u))[:3]
        assert final in {(1_200, 0, 0), (1_000, 0, 0)}  # liquidada con premio 500 o reembolsada
        outcomes.add(final)
        await consistent(u)
    assert outcomes <= {(1_200, 0, 0), (1_000, 0, 0)}


async def test_premio_y_apuesta_concurrentes_con_servicios_reales(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(25):
        u = await make_user()
        await fund(u, 1_000)
        r1 = uuid.uuid4()
        await service.reserve(u, 500, r1)  # A=500 R=500
        results = await together(
            [
                lambda: service.settle(r1, 1_000, maker=maker),
                lambda: service.reserve(u, 1_500, uuid.uuid4(), maker=maker),
            ]
        )
        assert isinstance(results[0], LedgerResult)  # el premio siempre se acredita
        bet_ok = isinstance(results[1], LedgerResult)
        final = (await balances(u))[:3]
        assert final == ((0, 1_500, 0) if bet_ok else (1_500, 0, 0)), (final, results[1])
        await consistent(u)


# ================================================================================================ liberación y tope
async def test_liberaciones_simultaneas_nunca_superan_el_tope(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(8):
        u = await make_user()
        await surplus_state(u)
        results = await together(
            [lambda: service.release_surplus(u, f"lib-{uuid.uuid4().hex[:12]}", maker=maker) for _ in range(5)]
        )
        assert sum(isinstance(r, LedgerResult) for r in results) == 1, results
        assert all(isinstance(r, LedgerResult | NothingToRelease) for r in results), results
        assert (await balances(u))[:3] == (CAP, 0, 199_000)
        await consistent(u)


async def test_liberacion_con_la_misma_clave_en_paralelo(maker: async_sessionmaker[AsyncSession]) -> None:
    u = await make_user()
    await surplus_state(u)
    key = f"lib-igual-{uuid.uuid4().hex[:10]}"
    results = await together([lambda: service.release_surplus(u, key, maker=maker) for _ in range(6)])
    assert all(isinstance(r, LedgerResult) for r in results) and len({r.tx_id for r in results}) == 1
    assert (await balances(u))[:3] == (CAP, 0, 199_000)


async def test_bono_y_liberacion_y_premio_a_la_vez_mantienen_el_tope(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(10):
        u = await make_user()
        await surplus_state(u)  # holgura 1,000: cabe UNA sola de las dos (bono o liberación)
        results = await together(
            [
                lambda: service.claim_bonus(u, f"bono-t-{uuid.uuid4().hex[:10]}", maker=maker),
                lambda: service.release_surplus(u, f"lib-t-{uuid.uuid4().hex[:10]}", maker=maker),
            ]
        )
        a, r, s, _ = await balances(u)
        assert a + r <= CAP and sum(isinstance(x, LedgerResult) for x in results) == 1, (results, (a, r, s))
        await consistent(u)


# ================================================================================================ caídas y fallos reales
CRASH = textwrap.dedent(
    """
    import asyncio, os, sys, uuid
    from app.db.session import get_sessionmaker
    from app.modules.wallet import ledger, service

    async def main():
        user, when, what = uuid.UUID(sys.argv[1]), sys.argv[2], sys.argv[3]
        if what == "signup":
            async with get_sessionmaker()() as db:
                await ledger.grant_signup(db, user)
                if when == "antes":
                    os._exit(137)                     # muere ANTES del COMMIT
                await db.commit()
                os._exit(137)                         # muere DESPUÉS del COMMIT, sin responder
        else:
            await service.claim_bonus(user, "bono-caida-0001")   # ya confirmado al volver
            os._exit(137)

    asyncio.run(main())
    """
)


def _crash(user: uuid.UUID, when: str, what: str) -> int:
    r = subprocess.run(  # noqa: S603
        [sys.executable, "-c", CRASH, str(user), when, what],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=os.environ.copy(),
    )
    return r.returncode


async def test_saldo_inicial_caida_antes_del_commit_y_reintento() -> None:
    u = await make_user(wallet=False)
    assert await asyncio.to_thread(_crash, u, "antes", "signup") == 137
    assert await tx_count(u) == 0  # sin saldo, sin transacción
    async with get_sessionmaker()() as db:
        r = await ledger.grant_signup(db, u)
        await db.commit()
    assert r.available == 10_000 and await balances(u) == (10_000, 0, 0, 1)


async def test_saldo_inicial_caida_despues_del_commit_y_reintento_idempotente() -> None:
    u = await make_user(wallet=False)
    assert await asyncio.to_thread(_crash, u, "despues", "signup") == 137
    assert await balances(u) == (10_000, 0, 0, 1)  # el saldo SÍ se concedió aunque el proceso murió
    async with get_sessionmaker()() as db:
        r = await ledger.grant_signup(db, u)  # el reintento (p. ej. al repetir la verificación) no duplica
        await db.commit()
    assert r.replayed is True and await balances(u) == (10_000, 0, 0, 1) and await tx_count(u) == 1


async def test_bono_caida_despues_del_commit_el_reintento_devuelve_el_original() -> None:
    u = await make_user()
    assert await asyncio.to_thread(_crash, u, "despues", "bonus") == 137
    assert await balances(u) == (1_000, 0, 0, 1)
    r = await service.claim_bonus(u, "bono-caida-0001")
    assert r.replayed is True and await balances(u) == (1_000, 0, 0, 1)
    assert isinstance(ledger, object)


async def test_un_fallo_de_auditoria_en_un_bono_no_consume_el_enfriamiento(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.audit import service as audit

    u = await make_user()

    async def boom(*a: object, **k: object) -> None:
        raise RuntimeError("fallo simulado de la auditoria")

    monkeypatch.setattr(audit, "append", boom)
    with pytest.raises(RuntimeError):
        await service.claim_bonus(u, "bono-fallo-0001")
    monkeypatch.undo()
    assert await balances(u) == (0, 0, 0, 0) and await tx_count(u) == 0  # nada quedó
    assert (await service.claim_bonus(u, "bono-fallo-0002")).available == 1_000  # y el enfriamiento no se gastó


# ================================================================================================ campaña de carga
async def test_campana_500_operaciones_en_un_monedero_y_100_monederos_en_paralelo() -> None:
    """Criterio H2-D: >= 500 operaciones concurrentes sobre un mismo monedero y >= 100 monederos en paralelo,
    repetido 5 veces, con operaciones económicas reales (reservas y liquidaciones) y saldo final exacto."""
    # PostgreSQL local admite 50 conexiones (H0): el pool de la campaña usa 24; las demás tareas esperan turno.
    engine = create_async_engine(build_url(), pool_size=24, max_overflow=0, pool_timeout=60)
    try:
        await _campana(async_sessionmaker(engine, expire_on_commit=False))
    finally:
        await engine.dispose()


async def _campana(maker: async_sessionmaker[AsyncSession]) -> None:
    for _ in range(5):
        u = await make_user()
        await fund(u, 500_000)

        async def worker(user: uuid.UUID = u) -> None:
            for i in range(10):
                res = uuid.uuid4()
                await service.reserve(user, 10, res, maker=maker)
                await service.settle(res, 0 if i % 2 == 0 else 25, maker=maker)

        results = await together([worker for _ in range(25)])  # 25 x 10 x 2 = 500 operaciones concurrentes
        assert not [r for r in results if isinstance(r, Exception)], [r for r in results if isinstance(r, Exception)][
            :3
        ]
        assert await balances(u) == (
            500_000 + 25 * 25,
            0,
            0,
            1 + 500,
        )  # cada trabajador: +125 de premios -100 apostados
        await consistent(u)

    users = [await make_user() for _ in range(100)]

    async def small(user: uuid.UUID) -> None:
        await service.claim_bonus(user, f"campana-{user.hex[:12]}", maker=maker)
        res = uuid.uuid4()
        await execute(
            LedgerRequest(
                user,
                "admin_adjust",
                f"campana-fondos-{user.hex[:12]}",
                (Posting("issuance", -100), Posting("player_available", 100)),
                "admin",
                "test",
            ),
            maker=maker,
        )  # solo el pool de la campaña: no se agotan las conexiones de PostgreSQL
        await service.reserve(user, 40, res, maker=maker)
        await service.settle(res, 60, maker=maker)

    results = await together([lambda user=user: small(user) for user in users])  # type: ignore[misc]
    assert not [r for r in results if isinstance(r, Exception)], [r for r in results if isinstance(r, Exception)][:3]
    for user in users:
        assert await balances(user) == (1_000 + 100 - 40 + 60, 0, 0, 4)
    await consistent()
