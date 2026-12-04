"""Servicio del ledger: idempotencia, rollback, fallos durante la operación, caída del proceso, saldo inicial y
reversiones. Contra PostgreSQL real. Los procesos se terminan DE VERDAD (os._exit) para simular caídas."""

import asyncio
import os
import subprocess
import sys
import textwrap
import uuid

import pytest
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.wallet import ledger
from app.modules.wallet.errors import (
    CapExceeded,
    IdempotencyConflict,
    InsufficientFunds,
    InvalidPosting,
    LedgerRejected,
    NotEligible,
    WalletNotFound,
)
from app.modules.wallet.ledger import LedgerRequest, Posting, execute
from app.modules.wallet.verify import verify_ledger
from tests.wallet_helpers import balances, count, fund, make_user, tx_count


def adjust(user: uuid.UUID, amount: int, key: str | None = None) -> LedgerRequest:
    return LedgerRequest(
        user_id=user,
        type="admin_adjust",
        idempotency_key=key or f"adj-{uuid.uuid4().hex}",
        postings=(Posting("issuance", -amount), Posting("player_available", amount)),
        actor_type="admin",
        actor_id="test",
    )


async def _grant(user: uuid.UUID) -> ledger.LedgerResult:
    async with get_sessionmaker()() as db:
        result = await ledger.grant_signup(db, user)
        await db.commit()
        return result


# ------------------------------------------------------------------------------------------------ saldo inicial
async def test_saldo_inicial_una_sola_vez_al_verificar_el_correo() -> None:
    u = await make_user(wallet=False)
    first = await _grant(u)
    assert (first.available, first.replayed) == (10_000, False)
    again = await _grant(u)  # reintento: devuelve el original
    assert again.replayed is True and again.tx_id == first.tx_id
    assert await balances(u) == (10_000, 0, 0, 1)
    assert await tx_count(u) == 1
    assert await count("SELECT count(*) FROM audit_log WHERE entity_type = 'ledger_tx'") == 1
    assert await count("SELECT count(*) FROM audit_log WHERE action = 'wallet.opened'") == 1


@pytest.mark.parametrize(
    "kwargs",
    [
        {"verified": False},  # correo sin verificar
        {"admin": True},  # los administradores no reciben billetera de jugador automáticamente
        {"bot": "sim"},  # los bots no reciben saldo inicial
        {"bot": "adversary"},
        {"status": "suspended"},
    ],
)
async def test_saldo_inicial_no_elegibles(kwargs: dict) -> None:  # type: ignore[type-arg]
    u = await make_user(wallet=False, **kwargs)
    with pytest.raises(NotEligible):
        await _grant(u)
    assert await count("SELECT count(*) FROM wallets WHERE user_id = :u", u=u) == 0
    assert await tx_count(u) == 0


async def test_saldo_inicial_usuario_inexistente() -> None:
    with pytest.raises(WalletNotFound):
        await _grant(uuid.uuid4())


async def test_el_administrador_puede_existir_sin_billetera_y_no_se_la_crea_nadie_solo() -> None:
    admin = await make_user(wallet=False, admin=True)
    assert await count("SELECT count(*) FROM wallets WHERE user_id = :u", u=admin) == 0
    with pytest.raises(WalletNotFound):
        await execute(adjust(admin, 100))  # sin billetera no hay ninguna operación posible


# ------------------------------------------------------------------------------------------------ idempotencia
async def test_misma_clave_misma_solicitud_un_solo_efecto() -> None:
    u = await make_user()
    r1 = await execute(adjust(u, 500, key="clave-estable-001"))
    r2 = await execute(adjust(u, 500, key="clave-estable-001"))
    assert (r1.replayed, r2.replayed) == (False, True)
    assert r1.tx_id == r2.tx_id and r2.available == 500
    assert await balances(u) == (500, 0, 0, 1)
    assert await tx_count(u) == 1


async def test_misma_clave_otra_solicitud_es_un_conflicto_sin_efectos() -> None:
    u = await make_user()
    await execute(adjust(u, 500, key="clave-estable-002"))
    with pytest.raises(IdempotencyConflict):
        await execute(adjust(u, 600, key="clave-estable-002"))
    assert await balances(u) == (500, 0, 0, 1)


async def test_la_clave_tiene_alcance_por_monedero() -> None:
    a, b = await make_user(), await make_user()
    await execute(adjust(a, 100, key="misma-clave-0001"))
    await execute(adjust(b, 100, key="misma-clave-0001"))
    assert await balances(a) == (100, 0, 0, 1) and await balances(b) == (100, 0, 0, 1)


async def test_un_rechazo_no_consume_la_clave() -> None:
    u = await make_user()
    with pytest.raises(InsufficientFunds):
        await execute(
            LedgerRequest(
                u,
                "admin_adjust",
                "clave-rechazo-01",
                (Posting("issuance", 50), Posting("player_available", -50)),
                "admin",
            )
        )
    await fund(u, 100)
    r = await execute(
        LedgerRequest(
            u, "admin_adjust", "clave-rechazo-01", (Posting("issuance", 50), Posting("player_available", -50)), "admin"
        )
    )
    assert r.replayed is False and r.available == 50


@pytest.mark.parametrize(
    "postings,error",
    [
        ((Posting("issuance", -5), Posting("player_available", 4)), InvalidPosting),  # descuadrado
        ((Posting("player_available", 5),), InvalidPosting),  # una sola entrada
        ((Posting("issuance", 0), Posting("player_available", 0)), InvalidPosting),
        ((Posting("issuance", -5), Posting("inexistente", 5)), InvalidPosting),
        ((Posting("issuance", -(2**63)), Posting("player_available", 2**63)), InvalidPosting),
        ((Posting("issuance", 10**6 + 1), Posting("player_available", -(10**6 + 1))), InsufficientFunds),
    ],
)
async def test_el_servicio_valida_antes_de_tocar_la_base(postings: tuple[Posting, ...], error: type[Exception]) -> None:
    u = await make_user()
    with pytest.raises(error):
        await execute(LedgerRequest(u, "admin_adjust", f"valida-{uuid.uuid4().hex}", postings, "admin"))
    assert await tx_count(u) == 0 and await balances(u) == (0, 0, 0, 0)


async def test_tope_superado_se_rechaza_en_el_servicio() -> None:
    u = await make_user()
    await fund(u, 1_000_000)
    with pytest.raises(CapExceeded):
        await execute(adjust(u, 1))


async def test_tipo_desconocido_y_actor_invalido() -> None:
    u = await make_user()
    with pytest.raises(InvalidPosting):
        await execute(
            LedgerRequest(u, "regalo", "tipo-desconocido-1", (Posting("issuance", -1), Posting("player_available", 1)))
        )
    with pytest.raises(InvalidPosting):
        await execute(
            LedgerRequest(
                u, "admin_adjust", "actor-invalido-1", (Posting("issuance", -1), Posting("player_available", 1)), "root"
            )
        )


# ------------------------------------------------------------------------------------------------ rollback y fallos
async def test_un_fallo_de_auditoria_deshace_todo(monkeypatch: pytest.MonkeyPatch) -> None:
    u = await make_user()

    async def boom(*a: object, **k: object) -> None:
        raise RuntimeError("fallo simulado de la auditoria")

    monkeypatch.setattr(audit, "append", boom)
    with pytest.raises(RuntimeError):
        await execute(adjust(u, 500, key="clave-fallo-aud01"))
    monkeypatch.undo()
    assert await balances(u) == (0, 0, 0, 0)
    assert await tx_count(u) == 0
    assert await count("SELECT count(*) FROM ledger_entries") == 0
    # la clave sigue libre y la operación funciona al reintentar
    r = await execute(adjust(u, 500, key="clave-fallo-aud01"))
    assert r.replayed is False and await balances(u) == (500, 0, 0, 1)


async def test_un_fallo_tras_insertar_las_entradas_deja_el_monedero_intacto() -> None:
    u = await make_user()
    async with get_sessionmaker()() as db:
        await ledger.post(db, adjust(u, 500, key="clave-sin-commit01"))
        # Dentro de la transacción el monedero ya refleja el asiento (derivado por el disparador)…
        inside = (await db.execute(text("SELECT available FROM wallets WHERE user_id = :u"), {"u": u})).scalar_one()
        assert inside == 500
        await db.rollback()  # …y al deshacer desaparece TODO
    assert await balances(u) == (0, 0, 0, 0)
    assert await tx_count(u) == 0


async def test_un_rechazo_de_la_base_en_el_commit_no_deja_asientos_incompletos() -> None:
    """Pasa las validaciones del servicio pero viola la gramática (saldo inicial con importe equivocado)."""
    u = await make_user()
    bad = LedgerRequest(
        u,
        "signup_grant",
        "gramatica-mala-01",
        (Posting("issuance", -5_000), Posting("player_available", 5_000)),
        "system",
    )
    with pytest.raises(LedgerRejected):
        await execute(bad)
    assert await balances(u) == (0, 0, 0, 0)
    assert await tx_count(u) == 0
    assert await count("SELECT count(*) FROM audit_log WHERE entity_type = 'ledger_tx'") == 0
    # un asiento correcto posterior con la misma clave no queda bloqueado
    good = LedgerRequest(
        u,
        "signup_grant",
        "gramatica-mala-01",
        (Posting("issuance", -10_000), Posting("player_available", 10_000)),
        "system",
    )
    assert (await execute(good)).available == 10_000


# ------------------------------------------------------------------------------------------------ caídas reales del proceso
CRASH_SCRIPT = textwrap.dedent(
    """
    import asyncio, os, sys, uuid
    from app.db.session import get_sessionmaker
    from app.modules.wallet.ledger import LedgerRequest, Posting, post

    async def main():
        user, key, when = uuid.UUID(sys.argv[1]), sys.argv[2], sys.argv[3]
        async with get_sessionmaker()() as db:
            await post(db, LedgerRequest(user, "admin_adjust", key,
                       (Posting("issuance", -700), Posting("player_available", 700)), "admin", "crash"))
            if when == "antes":
                os._exit(137)          # el proceso muere ANTES de confirmar
            await db.commit()
            os._exit(137)              # el proceso muere justo DESPUÉS de confirmar, sin responder

    asyncio.run(main())
    """
)


def _run_crashing(user: uuid.UUID, key: str, when: str) -> int:
    r = subprocess.run(  # noqa: S603
        [sys.executable, "-c", CRASH_SCRIPT, str(user), key, when],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
        env=os.environ.copy(),
    )
    return r.returncode


async def test_caida_antes_del_commit_no_deja_efectos_y_el_reintento_funciona() -> None:
    u = await make_user()
    assert await asyncio.to_thread(_run_crashing, u, "clave-caida-ante1", "antes") == 137
    assert await balances(u) == (0, 0, 0, 0) and await tx_count(u) == 0
    r = await execute(adjust(u, 700, key="clave-caida-ante1"))
    assert r.replayed is False and await balances(u) == (700, 0, 0, 1)


async def test_caida_despues_del_commit_el_reintento_devuelve_el_resultado_original() -> None:
    u = await make_user()
    assert await asyncio.to_thread(_run_crashing, u, "clave-caida-desp1", "despues") == 137
    assert await balances(u) == (700, 0, 0, 1)  # el efecto SÍ existe aunque el cliente no recibió respuesta
    r = await execute(
        LedgerRequest(
            u,
            "admin_adjust",
            "clave-caida-desp1",
            (Posting("issuance", -700), Posting("player_available", 700)),
            "admin",
            "crash",
        )
    )
    assert r.replayed is True and r.available == 700
    assert await tx_count(u) == 1 and await balances(u) == (700, 0, 0, 1)


# ------------------------------------------------------------------------------------------------ cadena y auditoría
async def test_cadena_de_hashes_y_auditoria_consistentes_tras_varias_operaciones() -> None:
    u = await make_user()
    for amount in (100, 250, 50):
        await fund(u, amount)
    rows = await _rows(
        "SELECT stream_seq, encode(prev_hash,'hex'), encode(hash,'hex') FROM ledger_transactions WHERE stream_id = :u ORDER BY stream_seq",
        u=u,
    )
    assert [r[0] for r in rows] == [1, 2, 3]
    assert rows[0][1] == "00" * 32 and rows[1][1] == rows[0][2] and rows[2][1] == rows[1][2]
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db)
        assert report.ok, report.findings
        results = await audit.verify_all(db)
        assert all(r.ok for r in results)
        ok, reason = await audit.verify_checkpoints(db)
        assert ok, reason


async def test_la_auditoria_guarda_el_vinculo_y_no_datos_sensibles() -> None:
    u = await make_user()
    await fund(u, 100)
    rows = await _rows(
        "SELECT stream_id, action, entity_type, entity_id, data::text FROM audit_log WHERE entity_type = 'ledger_tx'"
    )
    assert len(rows) == 1
    stream, action, etype, eid, data = rows[0]
    tx = (await _rows("SELECT id::text FROM ledger_transactions WHERE stream_id = :u", u=u))[0][0]
    assert (stream, action, etype, eid) == (f"wallet:{u}", "wallet.admin_adjust", "ledger_tx", tx)
    assert tx in data and "idempotency_key" in data and "before" in data and "after" in data
    for forbidden in ("password", "token", "secret", "cookie"):
        assert forbidden not in data.lower()


async def _rows(sql: str, **params):  # type: ignore[no-untyped-def]
    async with get_sessionmaker()() as db:
        return (await db.execute(text(sql), params)).all()


# ------------------------------------------------------------------------------------------------ reversiones
async def test_reversion_correcta_con_asiento_compensatorio() -> None:
    u = await make_user()
    r = await execute(adjust(u, 1_000, key="origen-reversion-1"))
    async with get_sessionmaker()() as db:
        rev = await ledger.reverse(
            db,
            user_id=u,
            tx_id=r.tx_id,
            idempotency_key="rev-reversion-001",
            actor_type="admin",
            actor_id="test",
            reason="error de operador",
        )
        await db.commit()
    assert rev.type == "reversal" and rev.available == 0
    assert await tx_count(u) == 2  # el original sigue ahí: nunca se borra ni se edita
    assert await balances(u) == (0, 0, 0, 2)
    assert (
        await count(
            "SELECT count(*) FROM audit_log WHERE entity_type = 'ledger_tx' AND data::text LIKE '%reverses_tx_id%'"
        )
        == 1
    )
    async with get_sessionmaker()() as db:
        assert (await verify_ledger(db)).ok


async def test_reversion_imposible_si_el_jugador_ya_gasto_no_crea_deuda_ni_toca_nada() -> None:
    u = await make_user()
    r = await execute(adjust(u, 1_000, key="origen-reversion-2"))
    await execute(  # el jugador "gasta" 600 (vía un ajuste negativo de prueba)
        LedgerRequest(
            u,
            "admin_adjust",
            "gasto-simulado-01",
            (Posting("issuance", 600), Posting("player_available", -600)),
            "admin",
        )
    )
    before = await balances(u)
    async with get_sessionmaker()() as db:
        with pytest.raises(InsufficientFunds):
            await ledger.reverse(
                db,
                user_id=u,
                tx_id=r.tx_id,
                idempotency_key="rev-reversion-002",
                actor_type="admin",
                actor_id="t",
                reason="x",
            )
        await db.rollback()
    assert await balances(u) == before == (400, 0, 0, 2)  # nunca saldo negativo ni deuda
    assert await tx_count(u) == 2


async def test_una_transaccion_no_se_revierte_dos_veces() -> None:
    u = await make_user()
    r = await execute(adjust(u, 1_000, key="origen-reversion-3"))
    async with get_sessionmaker()() as db:
        await ledger.reverse(
            db,
            user_id=u,
            tx_id=r.tx_id,
            idempotency_key="rev-reversion-003",
            actor_type="admin",
            actor_id="t",
            reason="x",
        )
        await db.commit()
    await fund(u, 1_000)  # saldo de sobra: el segundo intento llega hasta la base de datos
    async with get_sessionmaker()() as db:
        with pytest.raises(Exception, match="uq_ledger_transactions_reversion"):
            await ledger.reverse(
                db,
                user_id=u,
                tx_id=r.tx_id,
                idempotency_key="rev-reversion-004",
                actor_type="admin",
                actor_id="t",
                reason="x",
            )
            await db.commit()
        await db.rollback()
    assert await balances(u) == (1_000, 0, 0, 3)


async def test_las_apuestas_y_su_cierre_no_se_revierten() -> None:
    u = await make_user()
    await fund(u, 1_000)
    res = uuid.uuid4()
    bet = await execute(
        LedgerRequest(
            u,
            "bet_place",
            "apuesta-0000001",
            (Posting("player_available", -100), Posting("player_reserved", 100)),
            "system",
            reservation_id=res,
        )
    )
    async with get_sessionmaker()() as db:
        with pytest.raises(NotEligible):
            await ledger.reverse(
                db,
                user_id=u,
                tx_id=bet.tx_id,
                idempotency_key="rev-apuesta-0001",
                actor_type="admin",
                actor_id="t",
                reason="x",
            )
        await db.rollback()
    with pytest.raises(WalletNotFound):
        async with get_sessionmaker()() as db:
            await ledger.reverse(
                db,
                user_id=u,
                tx_id=uuid.uuid4(),
                idempotency_key="rev-inexistente-1",
                actor_type="admin",
                actor_id="t",
                reason="x",
            )
