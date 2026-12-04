"""Operaciones económicas de la billetera (H2) contra PostgreSQL real: saldo inicial integrado con H1, bono diario,
recarga, reservas/liquidaciones/reembolsos, desbordamiento, liberación, historial, estadísticas, clasificación y
reversiones rechazadas. Las reglas con tiempo se prueban 'viajando' en la base de PRUEBAS (backdate) y también con
asientos crudos para comprobar que PostgreSQL las vuelve a exigir."""

import contextlib
import uuid

import httpx
import pytest
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.modules.wallet import ledger, service
from app.modules.wallet.errors import (
    BonusCooldown,
    BonusNoHeadroom,
    IdempotencyConflict,
    InsufficientFunds,
    InvalidAmount,
    NothingToRelease,
    RechargeNotEligible,
    ReservationClosed,
    ReservationNotFound,
)
from app.modules.wallet.service import OpMeta
from app.modules.wallet.verify import verify_ledger
from tests.conftest import create_admin, login, register, register_verified
from tests.wallet_helpers import (
    attempt,
    backdate,
    balances,
    count,
    fund,
    make_user,
    spend,
    tx_count,
    user_id_of,
)

# R1: pruebas CONTABLES que liquidan reservas sin partida (atajo explícito, ver conftest `unlinked_settlements`).
pytestmark = pytest.mark.usefixtures("unlinked_settlements")

CAP = 1_000_000


async def consistent(user: uuid.UUID | None = None) -> None:
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db, user_id=user)
    assert report.ok, report.findings


async def audit_actions(user: uuid.UUID) -> list[str]:
    async with get_sessionmaker()() as db:
        rows = (
            await db.execute(
                text("SELECT action FROM audit_log WHERE stream_id = :s ORDER BY stream_seq"), {"s": f"wallet:{user}"}
            )
        ).all()
    return [r[0] for r in rows]


# ================================================================================================ saldo inicial (integración con H1)
async def test_al_verificar_el_correo_se_crea_la_billetera_y_se_concede_el_saldo_inicial(
    client: httpx.AsyncClient,
) -> None:
    email, _ = await register_verified(client)
    u = await user_id_of(email)
    assert await balances(u) == (10_000, 0, 0, 1)
    assert await tx_count(u) == 1
    assert await audit_actions(u) == ["wallet.opened", "wallet.signup_grant"]
    async with get_sessionmaker()() as db:  # la verificación de correo y el saldo comparten transacción y auditoría
        verified = (
            await db.execute(text("SELECT count(*) FROM audit_log WHERE action = 'auth.email_verified'"))
        ).scalar_one()
    assert verified == 1
    await consistent(u)


async def test_sin_verificar_el_correo_no_hay_billetera(client: httpx.AsyncClient) -> None:
    email, _ = await register(client)
    u = await user_id_of(email)
    assert await count("SELECT count(*) FROM wallets WHERE user_id = :u", u=u) == 0
    assert await tx_count(u) == 0


async def test_verificaciones_repetidas_no_duplican_el_saldo(client: httpx.AsyncClient) -> None:
    from tests.conftest import mailpit_token

    email, _ = await register(client)
    token = await mailpit_token(email, expect_in_subject="Verifica")
    assert (await client.post("/api/v1/auth/verify-email", json={"token": token})).status_code == 200
    for _ in range(3):
        again = await client.post("/api/v1/auth/verify-email", json={"token": token})
        assert again.status_code == 400  # el enlace es de un solo uso
    u = await user_id_of(email)
    assert await balances(u) == (10_000, 0, 0, 1) and await tx_count(u) == 1


async def test_dos_verificaciones_simultaneas_con_el_mismo_token(make_client) -> None:  # type: ignore[no-untyped-def]
    import asyncio

    from tests.conftest import mailpit_token

    async with make_client("10.90.0.1") as c0:
        email, _ = await register(c0)
    token = await mailpit_token(email, expect_in_subject="Verifica")

    async def verify(ip: str) -> int:
        async with make_client(ip) as c:
            return (await c.post("/api/v1/auth/verify-email", json={"token": token})).status_code

    codes = sorted(await asyncio.gather(verify("10.90.0.2"), verify("10.90.0.3"), verify("10.90.0.4")))
    assert codes.count(200) == 1  # solo una verificación triunfa
    u = await user_id_of(email)
    assert await balances(u) == (10_000, 0, 0, 1) and await tx_count(u) == 1
    await consistent(u)


async def test_si_el_saldo_inicial_falla_la_verificacion_se_deshace(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.conftest import mailpit_token

    email, _ = await register(client)
    token = await mailpit_token(email, expect_in_subject="Verifica")

    async def boom(*a: object, **k: object) -> None:
        raise RuntimeError("fallo simulado del saldo inicial")

    monkeypatch.setattr(ledger, "grant_signup", boom)
    with pytest.raises(RuntimeError):
        await client.post("/api/v1/auth/verify-email", json={"token": token})
    monkeypatch.undo()
    u = await user_id_of(email)
    assert await count("SELECT count(*) FROM wallets WHERE user_id = :u", u=u) == 0
    status = await _scalar("SELECT status FROM users WHERE id = :u", u=u)
    assert status == "pending"  # ni verificado ni con saldo: atómico
    # el mismo enlace sigue siendo válido y ahora todo funciona
    assert (await client.post("/api/v1/auth/verify-email", json={"token": token})).status_code == 200
    assert await balances(u) == (10_000, 0, 0, 1)


async def _scalar(sql: str, **params):  # type: ignore[no-untyped-def]
    async with get_sessionmaker()() as db:
        return (await db.execute(text(sql), params)).scalar()


async def test_el_administrador_no_recibe_billetera_de_jugador(client: httpx.AsyncClient) -> None:
    email, _ = await create_admin()
    u = await user_id_of(email)
    assert await count("SELECT count(*) FROM wallets WHERE user_id = :u", u=u) == 0
    data = await login(client, email)
    assert data["state"] in ("mfa_enroll_required", "mfa_required")
    # y el servicio tampoco se la crea por su cuenta
    async with get_sessionmaker()() as db:
        with pytest.raises(Exception, match="administradores"):
            await ledger.grant_signup(db, u)


# ================================================================================================ bono diario
async def test_bono_primera_concesion_enfriamiento_y_repeticion() -> None:
    u = await make_user()
    r1 = await service.claim_bonus(u, "bono-clave-0001")
    assert (r1.available, r1.replayed) == (1_000, False)
    r1b = await service.claim_bonus(u, "bono-clave-0001")  # misma clave: mismo resultado, sin efectos
    assert r1b.replayed is True and r1b.tx_id == r1.tx_id and await balances(u) == (1_000, 0, 0, 1)
    with pytest.raises(BonusCooldown) as exc:
        await service.claim_bonus(u, "bono-clave-0002")
    assert exc.value.reason == "cooldown" and exc.value.available_at is not None
    assert await balances(u) == (1_000, 0, 0, 1) and await tx_count(u) == 1  # el rechazo no mueve nada
    assert "wallet.bonus_rejected" in await audit_actions(u)  # y queda registrado
    await consistent(u)


async def test_bono_despues_de_24_horas() -> None:
    u = await make_user()
    await service.claim_bonus(u, "bono-clave-0001")
    await backdate(u, "daily_bonus", hours=23)
    with pytest.raises(BonusCooldown):
        await service.claim_bonus(u, "bono-clave-0002")
    await backdate(u, "daily_bonus", hours=1.01)  # ya pasaron 24 h
    r = await service.claim_bonus(u, "bono-clave-0003")
    assert r.available == 2_000 and not r.replayed
    # el enfriamiento recomienza tras la concesión exitosa
    with pytest.raises(BonusCooldown):
        await service.claim_bonus(u, "bono-clave-0004")


async def test_bono_sin_holgura_no_se_concede_ni_consume_el_enfriamiento() -> None:
    u = await make_user()
    await fund(u, CAP - 500)  # holgura 500 < 1,000
    with pytest.raises(BonusNoHeadroom):
        await service.claim_bonus(u, "bono-clave-0001")
    assert await tx_count(u) == 1  # solo el ajuste de prueba: el rechazo no creó nada
    await spend(u, 600)  # ahora hay holgura de 1,100
    r = await service.claim_bonus(u, "bono-clave-0002")  # se concede DE INMEDIATO: no se gastó enfriamiento
    assert r.available == CAP - 500 - 600 + 1_000
    await consistent(u)


async def test_bono_con_cobro_previo_y_sin_holgura_tampoco_reinicia_el_enfriamiento() -> None:
    u = await make_user()
    await service.claim_bonus(u, "bono-clave-0001")
    await backdate(u, "daily_bonus", hours=30)
    await fund(u, CAP - 1_000 - 100)  # A = 999,900 → holgura 100
    with pytest.raises(BonusNoHeadroom):
        await service.claim_bonus(u, "bono-clave-0002")
    await spend(u, 5_000)
    assert (
        await service.claim_bonus(u, "bono-clave-0003")
    ).replayed is False  # sigue elegible: el rechazo no tocó nada


async def test_la_base_de_datos_vuelve_a_exigir_las_24_horas_del_bono() -> None:
    u = await make_user()
    await service.claim_bonus(u, "bono-clave-0001")
    bonus = [("issuance", -1_000), ("player_available", 1_000)]
    err = await attempt(u, "daily_bonus", bonus)  # asiento crudo que se salta el servicio
    assert err and "24 h" in err
    await backdate(u, "daily_bonus", hours=25)
    assert await attempt(u, "daily_bonus", bonus) is None


async def test_la_fecha_de_una_transaccion_debe_ser_la_del_servidor() -> None:
    u = await make_user()
    err = await attempt(u, "admin_adjust", [("issuance", -5), ("player_available", 5)], created_offset_hours=-48)
    assert err and "fecha" in err.lower()


# ================================================================================================ recarga de recuperación
async def test_recarga_con_saldo_cero() -> None:
    u = await make_user()  # monedero vacío
    r = await service.claim_recharge(u, "recarga-clave-01")
    assert r.available == 5_000 and await tx_count(u) == 1
    again = await service.claim_recharge(u, "recarga-clave-01")
    assert again.replayed is True and await balances(u) == (5_000, 0, 0, 1)
    await consistent(u)


async def test_recarga_rechazada_con_saldo_reservado_excedente_o_apuestas_abiertas() -> None:
    u = await make_user()
    await fund(u, 100)
    with pytest.raises(RechargeNotEligible) as e1:
        await service.claim_recharge(u, "recarga-clave-01")
    assert e1.value.reason == "has_funds"
    v = uuid.uuid4()
    await service.reserve(u, 100, v)  # A=0, R=100: apuesta abierta
    with pytest.raises(RechargeNotEligible) as e2:
        await service.claim_recharge(u, "recarga-clave-02")
    assert e2.value.reason == "has_funds"  # R > 0 cuenta como patrimonio
    await service.settle(v, 0)  # pérdida → todo en cero
    # con excedente tampoco
    s = await make_user()
    await fund(s, CAP)
    r1 = uuid.uuid4()
    await service.reserve(s, 1_000, r1)
    await service.settle(r1, 5_000)  # premio con desbordamiento → excedente > 0
    assert (await balances(s))[2] > 0
    await spend(s, CAP)  # gasta todo el disponible: A=R=0 pero S>0
    assert (await balances(s))[:2] == (0, 0)
    with pytest.raises(RechargeNotEligible) as e3:
        await service.claim_recharge(s, "recarga-clave-03")
    assert e3.value.reason == "has_funds"  # "excedente > 0" → sin recarga
    assert (await service.claim_recharge(u, "recarga-clave-04")).available == 5_000  # tras perderlo todo, sí procede


async def test_recarga_limite_de_12_horas_y_tres_por_siete_dias_moviles() -> None:
    u = await make_user()
    for n in range(3):
        r = await service.claim_recharge(u, f"recarga-clave-{n:02d}")
        assert r.available == 5_000
        await spend(u, 5_000)  # vuelve a cero
        with pytest.raises(RechargeNotEligible) as e:
            await service.claim_recharge(u, f"recarga-extra-{n:02d}")
        assert e.value.reason in ("cooldown", "weekly_limit")
        await backdate(u, "recovery_topup", hours=13)  # pasan las 12 h
    # tres en los últimos siete días: la cuarta se rechaza aunque hayan pasado las 12 h
    with pytest.raises(RechargeNotEligible) as e4:
        await service.claim_recharge(u, "recarga-cuarta-01")
    assert e4.value.reason == "weekly_limit" and e4.value.available_at is not None
    before = await tx_count(u)
    with pytest.raises(RechargeNotEligible):
        await service.claim_recharge(u, "recarga-cuarta-02")
    assert await tx_count(u) == before  # los rechazos no consumen límites
    # la ventana es móvil: pasados siete días desde la más antigua, vuelve a estar disponible
    await backdate(u, "recovery_topup", hours=24 * 7)
    assert (await service.claim_recharge(u, "recarga-cuarta-03")).available == 5_000
    await consistent_without_chain(u)


async def consistent_without_chain(user: uuid.UUID) -> None:
    """Tras viajar en el tiempo la cadena de hashes ya no coincide a propósito; se comprueban los saldos."""
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db, user_id=user)
    assert {f.check for f in report.findings} <= {"cadena", "tiempo"}, report.findings


async def test_la_base_de_datos_vuelve_a_exigir_las_reglas_de_la_recarga() -> None:
    u = await make_user()
    topup = [("issuance", -5_000), ("player_available", 5_000)]
    assert await attempt(u, "recovery_topup", topup) is None
    err = await attempt(u, "recovery_topup", topup)  # hay saldo (5,000) → no procede
    assert err and "disponible + reservado + excedente = 0" in err
    await spend(u, 5_000)
    err = await attempt(u, "recovery_topup", topup)
    assert err and "12 h" in err
    await backdate(u, "recovery_topup", hours=13)
    assert await attempt(u, "recovery_topup", topup) is None
    await spend(u, 5_000)
    await backdate(u, "recovery_topup", hours=13)
    assert await attempt(u, "recovery_topup", topup) is None  # la tercera
    await spend(u, 5_000)
    await backdate(u, "recovery_topup", hours=13)
    err = await attempt(u, "recovery_topup", topup)
    assert err and "tres en los ultimos siete dias" in err


# ================================================================================================ reservas, liquidaciones y reembolsos
async def test_reserva_valida_ganancia_perdida_y_reembolso() -> None:
    u = await make_user()
    await fund(u, 10_000)
    win, lose, ref = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await service.reserve(u, 100, win)
    assert await balances(u) == (9_900, 100, 0, 2)
    r = await service.settle(win, 198)  # gana: premio íntegro (docs/15 §8)
    assert (r.available, r.reserved, r.surplus) == (10_098, 0, 0)
    await service.reserve(u, 100, lose)
    r = await service.settle(lose, 0)  # pierde
    assert (r.available, r.reserved) == (9_998, 0)
    await service.reserve(u, 250, ref)
    r = await service.refund(ref)  # cancelada: vuelve entera
    assert (r.available, r.reserved) == (9_998, 0)
    assert await balances(u) == (9_998, 0, 0, 7)
    await consistent(u)


async def test_reserva_superior_al_saldo_y_estados_invalidos() -> None:
    u = await make_user()
    await fund(u, 500)
    with pytest.raises(InsufficientFunds):
        await service.reserve(u, 501, uuid.uuid4())
    for bad in (0, -5):
        with pytest.raises(InvalidAmount):
            await service.reserve(u, bad, uuid.uuid4())
    with pytest.raises(InvalidAmount):
        await service.reserve(u, True, uuid.uuid4())  # type: ignore[arg-type]
    assert await tx_count(u) == 1 and await balances(u) == (500, 0, 0, 1)  # nada se movió
    res = uuid.uuid4()
    await service.reserve(u, 100, res)
    with pytest.raises(ReservationClosed):  # reutilizar el mismo identificador de reserva con otra clave
        await service.reserve(u, 100, res, key="reserva-otra-clave-1")
    with pytest.raises(ReservationNotFound):
        await service.settle(uuid.uuid4(), 10)
    with pytest.raises(ReservationNotFound):
        await service.refund(uuid.uuid4())
    for bad_payout in (-1, True, 1.5):
        with pytest.raises(InvalidAmount):
            await service.settle(res, bad_payout)  # type: ignore[arg-type]


async def test_liquidaciones_duplicadas_y_cierres_incompatibles() -> None:
    u = await make_user()
    await fund(u, 5_000)
    r = uuid.uuid4()
    await service.reserve(u, 300, r)
    first = await service.settle(r, 600)
    same = await service.settle(r, 600)  # reintento con la misma clave derivada: resultado original
    assert same.replayed and same.tx_id == first.tx_id
    with pytest.raises(IdempotencyConflict):  # misma clave, otro premio: conflicto
        await service.settle(r, 999)
    with pytest.raises(ReservationClosed):  # otra clave: la reserva ya está cerrada
        await service.settle(r, 600, key="liquidar-otra-clave-1")
    with pytest.raises(ReservationClosed):  # no se puede reembolsar lo ya liquidado
        await service.refund(r)
    assert await balances(u) == (5_000 - 300 + 600, 0, 0, 3)  # premio acreditado UNA sola vez
    r2 = uuid.uuid4()
    await service.reserve(u, 100, r2)
    await service.refund(r2)
    with pytest.raises(ReservationClosed):  # ni liquidar lo ya reembolsado
        await service.settle(r2, 50)
    await consistent(u)


@pytest.mark.parametrize(
    "a0,stake,payout,expect_a,expect_s",
    [
        (1_000_000, 100_000, 300_000, 1_000_000, 200_000),  # docs/08 §4: premio superior al límite
        (500_000, 50_000, 120_000, 570_000, 0),  # premio parcial que cabe entero
        (1_000_000, 1_000, 1_000, 1_000_000, 0),  # justo en el límite
        (1_000_000, 1_000, 1_001, 1_000_000, 1),  # uno por encima
        (1_000_000, 1_000, 5_000_000, 1_000_000, 4_999_000),  # excedente grande
        (999_000, 1_000, 0, 999_000, 0),  # pérdida cerca del millón
    ],
)
async def test_premios_cerca_del_limite_se_acreditan_integros(
    a0: int, stake: int, payout: int, expect_a: int, expect_s: int
) -> None:
    u = await make_user()
    await fund(u, a0)
    res = uuid.uuid4()
    await service.reserve(u, stake, res)
    r = await service.settle(res, payout)
    # `a0 - stake` + premio al disponible; el resto al excedente
    assert (r.available, r.reserved, r.surplus) == (expect_a if payout else a0 - stake, 0, expect_s), (r, expect_a)
    a, rr, s, _ = await balances(u)
    assert a + rr <= CAP and a + rr + s == a0 - stake + payout  # patrimonio = antes - apuesta + premio
    await consistent(u)


async def test_el_excedente_no_se_puede_apostar_directamente() -> None:
    u = await make_user()
    await fund(u, CAP)
    r1 = uuid.uuid4()
    await service.reserve(u, 1_000, r1)
    await service.settle(r1, 10_000)  # A=1,000,000, S=9,000
    await spend(u, CAP)  # A=0, S=9,000
    assert (await balances(u))[:3] == (0, 0, 9_000)
    with pytest.raises(InsufficientFunds):
        await service.reserve(u, 1, uuid.uuid4())  # hay patrimonio, pero el excedente no es apostable


async def test_aislamiento_la_liquidacion_solo_afecta_al_dueno_de_la_reserva() -> None:
    a, b = await make_user(), await make_user()
    await fund(a, 1_000)
    await fund(b, 1_000)
    res = uuid.uuid4()
    await service.reserve(a, 100, res)
    await service.settle(res, 500)
    assert await balances(b) == (1_000, 0, 0, 1)  # B no cambió
    assert (await balances(a))[:3] == (1_400, 0, 0)


# ================================================================================================ liberación de excedente
async def _surplus_state(u: uuid.UUID) -> None:
    """A=999,000, R=0, S=200,000."""
    await fund(u, CAP)
    r1 = uuid.uuid4()
    await service.reserve(u, 100_000, r1)
    await service.settle(r1, 300_000)  # → A=1,000,000, S=200,000
    r2 = uuid.uuid4()
    await service.reserve(u, 1_000, r2)
    await service.settle(r2, 0)
    assert (await balances(u))[:3] == (999_000, 0, 200_000)


async def test_liberacion_parcial_total_e_idempotente() -> None:
    u = await make_user()
    await _surplus_state(u)
    r = await service.release_surplus(u, "liberar-clave-01")  # parcial: min(200,000, 1,000)
    assert (r.available, r.surplus) == (CAP, 199_000)
    again = await service.release_surplus(u, "liberar-clave-01")  # reintento: sin efectos
    assert again.replayed and again.tx_id == r.tx_id and (await balances(u))[:3] == (CAP, 0, 199_000)
    with pytest.raises(NothingToRelease) as e:
        await service.release_surplus(u, "liberar-clave-02")  # sin holgura
    assert e.value.reason == "no_headroom"
    await spend(u, 300_000)  # A = 700,000 → holgura 300,000 ≥ excedente
    r = await service.release_surplus(u, "liberar-clave-03")  # total: todo el excedente
    assert (r.available, r.surplus) == (700_000 + 199_000, 0)
    with pytest.raises(NothingToRelease) as e2:
        await service.release_surplus(u, "liberar-clave-04")
    assert e2.value.reason == "no_surplus"
    await consistent(u)


async def test_la_liberacion_nunca_supera_el_limite_aunque_se_repita() -> None:
    u = await make_user()
    await _surplus_state(u)
    await spend(u, 50_000)  # holgura 51,000
    for n in range(6):
        with contextlib.suppress(NothingToRelease):
            await service.release_surplus(u, f"liberar-repite-{n}")
        a, r, s, _ = await balances(u)
        assert a + r <= CAP and s >= 0
    assert (await balances(u))[:3] == (CAP, 0, 200_000 - 51_000)


# ================================================================================================ historial, estadísticas, clasificación
async def test_historial_paginado_y_solo_propio() -> None:
    a, b = await make_user(), await make_user()
    await fund(a, 5_000)
    res = uuid.uuid4()
    await service.reserve(a, 100, res)
    await service.settle(res, 250)
    await service.claim_bonus(a, "bono-historial-01")
    await fund(b, 1)
    async with get_sessionmaker()() as db:
        page1 = await service.history(db, a, limit=2)
        page2 = await service.history(db, a, before_seq=page1[-1]["seq"], limit=10)
        other = await service.history(db, b, limit=10)
    assert [m["type"] for m in page1] == ["daily_bonus", "bet_settle"]
    assert [m["seq"] for m in page1 + page2] == [4, 3, 2, 1]
    assert page1[1]["delta"] == {"available": 250, "reserved": -100, "surplus": 0}
    assert {m["id"] for m in other}.isdisjoint({m["id"] for m in page1 + page2})
    assert all(m["after"]["available"] >= 0 for m in page1 + page2)


async def test_estadisticas_economicas() -> None:
    u = await make_user()
    await fund(u, 10_000)
    w, lo, rf = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await service.reserve(u, 100, w)
    await service.settle(w, 198)
    await service.reserve(u, 100, lo)
    await service.settle(lo, 0)
    await service.reserve(u, 40, rf)
    await service.refund(rf)
    await service.claim_bonus(u, "bono-stats-0001")
    async with get_sessionmaker()() as db:
        s = await service.stats(db, u)
    assert s["bonuses_claimed"] == 1 and s["refunds"] == 1
    assert (s["bets_settled_won"], s["bets_settled_lost"]) == (1, 1)
    assert s["total_reserved"] == 240 and s["total_staked_settled"] == 200 and s["total_paid_out"] == 198
    assert s["net_result"] == -2  # 198 pagados - 200 apostados


async def test_clasificacion_por_patrimonio_total_sin_bots_ni_privados_ni_cerrados() -> None:
    top, mid, low = await make_user(), await make_user(), await make_user()
    private, bot, closed = await make_user(), await make_user(bot="sim"), await make_user()
    await fund(top, 300)
    await fund(mid, 200)
    await fund(low, 100)
    await fund(private, 900)
    await fund(bot, 5_000)  # un bot con mucho saldo no aparece en la clasificación
    await fund(closed, 800)
    async with get_sessionmaker()() as db:
        await db.execute(text("UPDATE profiles SET stats_visibility = 'private' WHERE user_id = :u"), {"u": private})
        await db.execute(text("UPDATE users SET status = 'closed' WHERE id = :u"), {"u": closed})
        await db.commit()
    # el excedente cuenta para el patrimonio: un jugador con A=0 y excedente grande queda por encima
    whale = await make_user()
    await fund(whale, CAP)
    r = uuid.uuid4()
    await service.reserve(whale, 1_000, r)
    await service.settle(r, 50_000)  # A=1,000,000, S=49,000... (patrimonio 1,049,000)
    await spend(whale, CAP)  # A=0: solo excedente
    async with get_sessionmaker()() as db:
        rows = await service.leaderboard(db, limit=10)
        me_top = await service.my_rank(db, top)
        me_private = await service.my_rank(db, private)
        me_bot = await service.my_rank(db, bot)
    aliases = [r["net_worth"] for r in rows]
    assert aliases == sorted(aliases, reverse=True)
    assert rows[0]["net_worth"] == 49_000  # la «ballena» con solo excedente encabeza
    assert [r["net_worth"] for r in rows] == [49_000, 300, 200, 100]  # sin privado, bot ni cerrado
    assert me_top["rank"] == 2 and me_private == {"rank": None, "net_worth": 900, "visible": False}
    assert me_bot["rank"] is None


# ================================================================================================ reversiones
async def test_reversion_rechazada_si_ya_gasto_registra_el_rechazo_y_no_crea_deuda() -> None:
    u = await make_user()
    bonus = await service.claim_bonus(u, "bono-reversion-01")
    await spend(u, 700)
    before = await balances(u)
    with pytest.raises(InsufficientFunds):
        await service.reverse_transaction(
            u, bonus.tx_id, key="rev-reversion-0001", reason="error", meta=OpMeta(actor_type="admin", actor_id="a")
        )
    assert await balances(u) == before and before[0] == 300  # nunca negativo, nada cambió
    assert "wallet.reversal_rejected" in await audit_actions(u)
    await consistent_without_chain(u)
    # con créditos suficientes la reversión sí procede
    await fund(u, 700)
    r = await service.reverse_transaction(
        u, bonus.tx_id, key="rev-reversion-0002", reason="error", meta=OpMeta(actor_type="admin", actor_id="a")
    )
    assert r.available == 0 and r.type == "reversal"
    assert await tx_count(u) == 4  # el rechazo no creó ninguna transacción


# ================================================================================================ contabilidad global
async def test_todo_suma_cero_y_el_ledger_se_verifica_tras_un_dia_de_actividad() -> None:
    users = [await make_user() for _ in range(5)]
    for i, u in enumerate(users):
        await fund(u, 10_000 * (i + 1))
        await service.claim_bonus(u, f"bono-dia-{i:04d}")
        res = uuid.uuid4()
        await service.reserve(u, 500, res)
        await service.settle(res, 0 if i % 2 else 1_500)
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db)
        total = (await db.execute(text("SELECT COALESCE(sum(amount),0) FROM ledger_entries"))).scalar_one()
    assert report.ok, report.findings
    assert total == 0 and report.wallets == 5
