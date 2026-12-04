"""Depósitos de PRUEBA (Stripe en modo prueba, simulado aquí): el servidor verifica el pago en Stripe antes de
acreditar, acredita una sola vez el importe exacto del depósito, nunca lo que diga el cliente, respeta límites y
aislamiento entre jugadores, y la base rechaza cualquier asiento `deposit` sin un depósito pagado detrás."""

import asyncio
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.session import get_sessionmaker
from app.modules.payments import gateway
from app.modules.wallet.errors import LedgerRejected
from app.modules.wallet.ledger import LedgerRequest, Posting, execute
from tests.conftest import player
from tests.wallet_helpers import attempt, balances, fund, user_id_of

pytestmark = pytest.mark.usefixtures("unlinked_settlements")

D = "/api/v1/wallet/deposits"


class FakeStripe:
    """Pasarela simulada: guarda las sesiones creadas y deja marcarlas como pagadas o alterarlas."""

    def __init__(self) -> None:
        self.sessions: dict[str, dict[str, Any]] = {}
        self.configured = True

    def health(self) -> dict[str, Any]:
        return {"ok": True, "configured": self.configured}

    def create_checkout(self, *, deposit_id: str, user_id: str, amount_mxn: int, origin: str) -> dict[str, Any]:
        if not self.configured:
            raise gateway.GatewayError("not_configured", 503)
        sid = "cs_test_" + uuid.uuid4().hex
        self.sessions[sid] = {
            "id": sid, "status": "open", "payment_status": "unpaid", "amount_total": amount_mxn * 100,
            "currency": "mxn", "client_reference_id": user_id, "deposit_id": deposit_id, "livemode": False,
            "origin": origin,
        }  # fmt: skip
        return {"session_id": sid, "url": f"https://checkout.stripe.com/c/pay/{sid}"}

    def get_checkout(self, session_id: str) -> dict[str, Any]:
        s = dict(self.sessions[session_id])
        s.pop("origin", None)
        return s

    def pay(self, deposit_id: str) -> dict[str, Any]:
        s = next(x for x in self.sessions.values() if x["deposit_id"] == deposit_id)
        s.update(status="complete", payment_status="paid")
        return s

    def expire(self, deposit_id: str) -> None:
        s = next(x for x in self.sessions.values() if x["deposit_id"] == deposit_id)
        s.update(status="expired")


@pytest.fixture
def stripe(monkeypatch: pytest.MonkeyPatch) -> FakeStripe:
    fake = FakeStripe()
    monkeypatch.setattr(gateway, "health", fake.health)
    monkeypatch.setattr(gateway, "create_checkout", fake.create_checkout)
    monkeypatch.setattr(gateway, "get_checkout", fake.get_checkout)
    return fake


async def start(client: httpx.AsyncClient, p: dict[str, Any], amount: Any) -> httpx.Response:
    return await client.post(D, json={"amount_mxn": amount}, headers=p["csrf"])


async def confirm(client: httpx.AsyncClient, p: dict[str, Any], deposit_id: str) -> httpx.Response:
    return await client.post(f"{D}/{deposit_id}/confirm", headers=p["csrf"])


# ------------------------------------------------------------------------------------------------ acceso
async def test_anonimo_no_ve_ni_crea_depositos(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    assert (await client.get(D)).status_code == 401
    assert (await client.post(D, json={"amount_mxn": 100})).status_code == 401


async def test_crear_deposito_exige_csrf(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    await player(client)
    assert (await client.post(D, json={"amount_mxn": 100})).status_code == 403
    assert stripe.sessions == {}


# ------------------------------------------------------------------------------------------------ flujo
async def test_deposito_pagado_se_acredita_una_sola_vez(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    info = (await client.get(D)).json()
    assert info["test_mode"] is True and info["configured"] is True and info["used_today_mxn"] == 0
    assert (info["min_mxn"], info["max_mxn"], info["credits_per_mxn"]) == (10, 5000, 1)

    r = await start(client, p, 250)
    assert r.status_code == 200, r.text
    dep = r.json()["deposit_id"]
    assert r.json()["checkout_url"].startswith("https://checkout.stripe.com/")
    assert next(iter(stripe.sessions.values()))["origin"] == "https://localhost:8443"
    assert (await balances(uid))[0] == 10_000  # crear la sesión no da créditos

    # vuelve de Stripe sin haber pagado: no pasa nada
    r = await confirm(client, p, dep)
    assert r.status_code == 200 and r.json()["status"] == "open"
    assert (await balances(uid))[0] == 10_000

    stripe.pay(dep)
    r = await confirm(client, p, dep)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "paid" and r.json()["credits"] == 250 and r.json()["paid_at"]
    assert (await balances(uid))[0] == 10_250
    for _ in range(3):  # recargar la página de regreso no vuelve a acreditar
        assert (await confirm(client, p, dep)).json()["status"] == "paid"
    assert (await balances(uid))[0] == 10_250

    hist = (await client.get("/api/v1/wallet/transactions")).json()["items"]
    assert hist[0]["type"] == "deposit" and hist[0]["delta"]["available"] == 250
    info = (await client.get(D)).json()
    assert info["used_today_mxn"] == 250 and info["items"][0]["status"] == "paid"


@pytest.mark.parametrize("bad", [9, 5001, 0, -100, "100", 100.5, True, None])
async def test_importe_fuera_de_rango_o_no_entero(client: httpx.AsyncClient, stripe: FakeStripe, bad: Any) -> None:
    p = await player(client)
    r = await start(client, p, bad)
    assert r.status_code == 422, (bad, r.text)
    assert stripe.sessions == {}


async def test_el_cliente_no_puede_mandar_mas_campos(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    p = await player(client)
    r = await client.post(D, json={"amount_mxn": 100, "credits": 999_999}, headers=p["csrf"])
    assert r.status_code == 422 and stripe.sessions == {}


async def test_limite_diario(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    p = await player(client)
    assert (await start(client, p, 5000)).status_code == 200
    assert (await start(client, p, 5000)).status_code == 200
    r = await start(client, p, 10)
    assert r.status_code == 409 and r.json()["error"]["code"] == "deposit_daily_limit"


async def test_pago_que_no_coincide_no_acredita(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    dep = (await start(client, p, 100)).json()["deposit_id"]
    s = stripe.pay(dep)
    for field, value in (
        ("amount_total", 999_900),
        ("currency", "usd"),
        ("livemode", True),
        ("client_reference_id", str(uuid.uuid4())),
    ):
        original = s[field]
        s[field] = value
        r = await confirm(client, p, dep)
        assert r.status_code == 409 and r.json()["error"]["code"] == "deposit_mismatch", field
        s[field] = original
    assert (await balances(uid))[0] == 10_000
    assert (await confirm(client, p, dep)).json()["status"] == "paid"
    assert (await balances(uid))[0] == 10_100


async def test_otro_jugador_no_confirma_mi_deposito(
    client: httpx.AsyncClient, make_client: Any, stripe: FakeStripe
) -> None:
    p = await player(client)
    dep = (await start(client, p, 100)).json()["deposit_id"]
    stripe.pay(dep)
    async with make_client() as other:
        q = await player(other)
        r = await confirm(other, q, dep)
        assert r.status_code == 404
        assert (await balances(await user_id_of(q["email"])))[0] == 10_000
    assert (await balances(await user_id_of(p["email"])))[0] == 10_000  # tampoco se acreditó al dueño


async def test_sin_clave_de_stripe(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    stripe.configured = False
    p = await player(client)
    assert (await client.get(D)).json()["configured"] is False
    r = await start(client, p, 100)
    assert r.status_code == 503 and r.json()["error"]["code"] == "payments_not_configured"
    async with get_sessionmaker()() as db:
        status = (
            await db.execute(
                text("SELECT status FROM payment_deposits WHERE user_id = :u"), {"u": await user_id_of(p["email"])}
            )
        ).scalar_one()
    assert status == "failed"


async def test_lo_que_no_cabe_bajo_el_limite_va_al_excedente(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    await fund(uid, 1_000_000 - 10_000 - 40)  # quedan 40 de holgura
    dep = (await start(client, p, 100)).json()["deposit_id"]
    stripe.pay(dep)
    assert (await confirm(client, p, dep)).json()["status"] == "paid"
    available, reserved, surplus, _ = await balances(uid)
    assert (available, reserved, surplus) == (1_000_000, 0, 60)


# ------------------------------------------------------------------------------------------------ defensas en la base
async def test_la_base_rechaza_un_deposito_sin_pago(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    fake = uuid.uuid4()
    with pytest.raises(LedgerRejected):
        await execute(
            LedgerRequest(
                user_id=uid, type="deposit", idempotency_key=f"deposit:{fake}",
                postings=(Posting("issuance", -500), Posting("player_available", 500)),
            )
        )  # fmt: skip
    # con un depósito ABIERTO (no pagado) tampoco
    dep = (await start(client, p, 100)).json()["deposit_id"]
    err = await attempt(uid, "deposit", [("issuance", -100), ("player_available", 100)], key=f"deposit:{dep}")
    assert err is not None and "deposito sin pago confirmado" in err
    assert (await balances(uid))[0] == 10_000


async def test_la_base_protege_la_fila_del_deposito(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    p = await player(client)
    dep = (await start(client, p, 100)).json()["deposit_id"]
    stripe.pay(dep)
    assert (await confirm(client, p, dep)).json()["status"] == "paid"
    for sql in (
        "UPDATE payment_deposits SET amount_mxn = 5000 WHERE id = :i",
        "UPDATE payment_deposits SET status = 'open', paid_at = NULL WHERE id = :i",
        "DELETE FROM payment_deposits WHERE id = :i",
    ):
        async with get_sessionmaker()() as db:
            with pytest.raises(DBAPIError):
                await db.execute(text(sql), {"i": dep})
                await db.commit()
            await db.rollback()
    # marcar pagado un depósito recién creado (sin pasar por Stripe) tampoco: solo un depósito abierto se paga
    dep2 = (await start(client, p, 50)).json()["deposit_id"]
    async with get_sessionmaker()() as db:
        await db.execute(text("UPDATE payment_deposits SET status = 'expired' WHERE id = :i"), {"i": dep2})
        await db.commit()
    async with get_sessionmaker()() as db:
        with pytest.raises(DBAPIError):
            await db.execute(
                text("UPDATE payment_deposits SET status = 'paid', paid_at = now() WHERE id = :i"), {"i": dep2}
            )
            await db.commit()


# ------------------------------------------------------------------------------------------------ conciliación
async def test_pago_sin_volver_al_casino_se_acredita_al_abrir_la_billetera(
    client: httpx.AsyncClient, stripe: FakeStripe
) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    dep = (await start(client, p, 300)).json()["deposit_id"]
    stripe.pay(dep)  # pagó en Stripe y cerró la pestaña: nunca llamó a /confirm
    info = (await client.get(D)).json()
    assert info["items"][0]["status"] == "paid"
    assert (await balances(uid))[0] == 10_300
    (await client.get(D)).json()  # volver a abrirla no acredita otra vez
    assert (await balances(uid))[0] == 10_300


async def test_deposito_abandonado_vence_y_libera_el_limite(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    p = await player(client)
    a = (await start(client, p, 5000)).json()["deposit_id"]
    assert (await start(client, p, 5000)).status_code == 200
    assert (await start(client, p, 10)).status_code == 409  # límite de 24 h lleno con depósitos sin pagar
    stripe.expire(a)  # la sesión de Stripe venció sin pago
    info = (await client.get(D)).json()
    assert next(d for d in info["items"] if d["id"] == a)["status"] == "expired"
    assert info["used_today_mxn"] == 5000
    assert (await start(client, p, 10)).status_code == 200


async def test_confirmaciones_simultaneas_acreditan_una_vez(client: httpx.AsyncClient, stripe: FakeStripe) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    dep = (await start(client, p, 400)).json()["deposit_id"]
    stripe.pay(dep)
    results = await asyncio.gather(*(confirm(client, p, dep) for _ in range(5)), client.get(D))
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    assert (await balances(uid))[0] == 10_400
