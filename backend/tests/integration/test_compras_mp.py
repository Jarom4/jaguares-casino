"""Compra de fichas con Mercado Pago SIMULADO (sin internet). El servidor solo acredita lo que confirma la API de
Mercado Pago (aprobado, MXN, monto exacto, external_reference de esa compra), una sola vez, y nunca lo que diga el
navegador o un aviso. Solo entra dinero: no existe ninguna ruta de retiro."""

import asyncio
import hashlib
import hmac
import itertools
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.core.config import get_settings
from app.db.session import get_sessionmaker
from app.main import app
from app.modules.payments import gateway
from app.modules.wallet.errors import LedgerRejected
from app.modules.wallet.ledger import LedgerRequest, Posting, execute
from tests.conftest import player
from tests.wallet_helpers import balances, spend, user_id_of

pytestmark = pytest.mark.usefixtures("unlinked_settlements")

C = "/api/pagos/compras"
W = "/api/pagos/webhook"
START = 10_000  # bono de bienvenida


class FakeMP:
    """Mercado Pago simulado: guarda las preferencias creadas y deja «pagar» con cualquier estado o dato."""

    def __init__(self) -> None:
        self.configured = True
        self.prefs: dict[str, dict[str, Any]] = {}
        self.payments: dict[str, dict[str, Any]] = {}
        self._ids = itertools.count(1_000_000_001)

    def health(self) -> dict[str, Any]:
        return {"ok": True, "configured": False, "mp_configured": self.configured}

    def mp_create_preference(self, **kw: Any) -> dict[str, Any]:
        if not self.configured:
            raise gateway.GatewayError("not_configured", 503)
        self.prefs[kw["purchase_id"]] = kw
        return {
            "preference_id": "pref-" + kw["purchase_id"],
            "init_point": "https://www.mercadopago.com.mx/checkout/v1/redirect?pref_id=real",
            "sandbox_init_point": "https://sandbox.mercadopago.com.mx/checkout/v1/redirect?pref_id=prueba",
        }

    def pay(self, purchase_id: str, status: str = "approved", **override: Any) -> str:
        pid = str(next(self._ids))
        self.payments[pid] = {
            "id": pid, "status": status, "currency_id": "MXN", "live_mode": False,
            "transaction_amount": float(self.prefs[purchase_id]["amount_mxn"]), "external_reference": purchase_id,
            **override,
        }  # fmt: skip
        return pid

    def mp_get_payment(self, payment_id: str) -> dict[str, Any]:
        if payment_id not in self.payments:
            raise gateway.GatewayError("mp_not_found", 502)
        return dict(self.payments[payment_id])

    def mp_search(self, ref: str) -> list[dict[str, Any]]:
        return [dict(p) for p in self.payments.values() if p["external_reference"] == ref]

    refunds: list[str]
    refund_fails = False

    def mp_refund(self, *, payment_id: str, purchase_id: str) -> dict[str, Any]:
        if self.refund_fails:
            raise gateway.GatewayError("mp_rejected", 502)
        self.refunds = [*getattr(self, "refunds", []), payment_id]
        self.payments[payment_id]["status"] = "refunded"  # devolución total
        return {"status": "approved"}


@pytest.fixture
def mp(monkeypatch: pytest.MonkeyPatch) -> FakeMP:
    fake = FakeMP()
    for name in ("health", "mp_create_preference", "mp_get_payment", "mp_search", "mp_refund"):
        monkeypatch.setattr(gateway, name, getattr(fake, name))
    return fake


async def buy(client: httpx.AsyncClient, p: dict[str, Any], amount: Any = 100, accept: Any = True) -> httpx.Response:
    return await client.post(C, json={"amount_mxn": amount, "accept_terms": accept}, headers=p["csrf"])


async def check(client: httpx.AsyncClient, p: dict[str, Any], purchase_id: str) -> httpx.Response:
    return await client.post(f"{C}/{purchase_id}/revisar", headers=p["csrf"])


def mp_client() -> httpx.AsyncClient:
    """Lo que llega de Mercado Pago: sin sesión, sin Origin, sin CSRF."""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="https://localhost:8443")


async def notify(payment_id: str, headers: dict[str, str] | None = None) -> httpx.Response:
    async with mp_client() as c:
        return await c.post(
            f"{W}?data.id={payment_id}&type=payment",
            json={"type": "payment", "action": "payment.updated", "data": {"id": payment_id}},
            headers=headers or {},
        )


async def status_of(purchase_id: str) -> str:
    async with get_sessionmaker()() as db:
        return str(
            (await db.execute(text("SELECT status FROM chip_purchases WHERE id = :i"), {"i": purchase_id})).scalar_one()
        )


# ------------------------------------------------------------------------------------------------ flujo
async def test_pago_aprobado_acredita_una_sola_vez(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    info = (await client.get(C)).json()
    assert info["enabled"] is True and info["test_mode"] is True and info["chips_per_mxn"] == 20
    assert [(x["amount_mxn"], x["chips"]) for x in info["packages"]] == [(50, 1000), (100, 2000), (200, 4000)]

    r = await buy(client, p, 100)
    assert r.status_code == 200, r.text
    cid = r.json()["purchase_id"]
    assert r.json()["checkout_url"].startswith("https://www.mercadopago.com.mx/")  # init_point (vendedor de prueba)
    pref = mp.prefs[cid]
    assert pref["amount_mxn"] == 100 and pref["chips"] == 2000
    assert pref["back_url"] == f"https://localhost:8443/billetera?compra={cid}"
    assert pref["notification_url"] is None and pref["auto_return"] is True  # localhost: sin webhook
    assert (await balances(uid))[0] == START  # crear la compra no da fichas

    assert (await check(client, p, cid)).json()["status"] == "pendiente"  # aún sin pago
    mp.pay(cid)
    r = await check(client, p, cid)
    assert r.status_code == 200 and r.json()["status"] == "acreditada" and r.json()["chips"] == 2000
    for _ in range(3):  # recargar la página de regreso no vuelve a acreditar
        assert (await check(client, p, cid)).json()["status"] == "acreditada"
    assert (await balances(uid))[0] == START + 2000
    hist = (await client.get("/api/v1/wallet/transactions")).json()["items"]
    assert hist[0]["type"] == "chip_purchase" and hist[0]["delta"]["available"] == 2000


async def test_avisos_repetidos_y_simultaneos_no_duplican(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 50)).json()["purchase_id"]
    pid = mp.pay(cid)
    results = await asyncio.gather(*(notify(pid) for _ in range(5)), check(client, p, cid), check(client, p, cid))
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    for _ in range(3):
        assert (await notify(pid)).status_code == 200
    assert (await balances(uid))[0] == START + 1000
    assert await status_of(cid) == "acreditada"


@pytest.mark.parametrize(
    "override",
    [
        {"transaction_amount": 99.99},
        {"transaction_amount": 1000},
        {"transaction_amount": "100.5"},
        {"currency_id": "USD"},
        {"currency_id": "BRL"},
    ],
)
async def test_monto_o_moneda_distintos_no_acreditan(
    client: httpx.AsyncClient, mp: FakeMP, override: dict[str, Any]
) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 100)).json()["purchase_id"]
    pid = mp.pay(cid, **override)
    assert (await notify(pid)).status_code == 200
    assert (await check(client, p, cid)).json()["status"] == "pendiente"
    assert (await balances(uid))[0] == START


async def test_pago_de_otra_compra_no_acredita_esta(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    a = (await buy(client, p, 100)).json()["purchase_id"]
    b = (await buy(client, p, 100)).json()["purchase_id"]
    mp.pay(a)
    # el pago es de `a`: revisar `b` no lo toma (external_reference distinto)
    assert (await check(client, p, b)).json()["status"] == "pendiente"
    assert (await balances(uid))[0] == START


async def test_pago_rechazado_no_acredita_y_un_reintento_aprobado_si(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 200)).json()["purchase_id"]
    pid = mp.pay(cid, status="rejected")
    await notify(pid)
    assert (await check(client, p, cid)).json()["status"] == "rechazada"
    assert (await balances(uid))[0] == START
    mp.pay(cid, status="approved")  # la persona reintentó con otra tarjeta en la misma preferencia
    assert (await check(client, p, cid)).json()["status"] == "acreditada"
    assert (await balances(uid))[0] == START + 4000


@pytest.mark.parametrize("motivo", ["refunded", "charged_back"])
async def test_devolucion_o_contracargo_retira_las_fichas(client: httpx.AsyncClient, mp: FakeMP, motivo: str) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 100)).json()["purchase_id"]
    pid = mp.pay(cid)
    await notify(pid)
    assert (await balances(uid))[0] == START + 2000
    mp.payments[pid]["status"] = motivo
    assert (await notify(pid)).status_code == 200
    assert (await balances(uid))[0] == START
    r = (await client.get(C)).json()["items"][0]
    assert r["status"] == "devuelta" and r["chips_removed"] == 2000
    for _ in range(2):  # avisos repetidos no retiran dos veces
        await notify(pid)
        await check(client, p, cid)
    assert (await balances(uid))[0] == START
    hist = (await client.get("/api/v1/wallet/transactions")).json()["items"]
    assert hist[0]["type"] == "chip_purchase_refund" and hist[0]["delta"]["available"] == -2000


async def test_contracargo_con_fichas_gastadas_retira_lo_que_queda(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 100)).json()["purchase_id"]
    pid = mp.pay(cid)
    await notify(pid)
    await spend(uid, START + 1500)  # le quedan 500
    mp.payments[pid]["status"] = "charged_back"
    await notify(pid)
    assert (await balances(uid))[0] == 0  # nunca negativo
    assert (await client.get(C)).json()["items"][0]["chips_removed"] == 500


async def test_aviso_falso_no_acredita(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 100)).json()["purchase_id"]
    for fake_id in ("999999999", "abc", "-1", ""):  # pago inexistente en Mercado Pago o id basura
        r = await notify(fake_id)
        assert r.status_code == 200 and r.json()["result"] == "ignored", fake_id
    # un aviso con cuerpo inventado («approved», monto) no sirve: solo cuenta lo que diga la API
    async with mp_client() as c:
        r = await c.post(
            W,
            json={
                "type": "payment",
                "data": {"id": "999999999", "status": "approved", "external_reference": cid, "transaction_amount": 100},
            },
        )
    assert r.json()["result"] == "ignored"
    assert await status_of(cid) == "pendiente" and (await balances(uid))[0] == START


async def test_no_se_puede_ver_ni_verificar_la_compra_de_otro(
    client: httpx.AsyncClient, make_client: Any, mp: FakeMP
) -> None:
    p = await player(client)
    cid = (await buy(client, p, 100)).json()["purchase_id"]
    mp.pay(cid)
    async with make_client() as other:
        q = await player(other)
        r = await check(other, q, cid)
        assert r.status_code == 404 and r.json()["error"]["code"] == "purchase_not_found"
        assert (await other.get(C)).json()["items"] == []
        assert (await balances(await user_id_of(q["email"])))[0] == START
    assert await status_of(cid) == "pendiente"  # tampoco se acreditó al dueño
    assert (await balances(await user_id_of(p["email"])))[0] == START


async def test_maximo_diario(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    for amount in (200, 200, 100):
        assert (await buy(client, p, amount)).status_code == 200
    r = await buy(client, p, 50)
    assert r.status_code == 409 and r.json()["error"]["code"] == "purchase_daily_limit"
    assert (await client.get(C)).json()["used_today_mxn"] == 500


async def test_limite_de_intentos_por_hora(
    client: httpx.AsyncClient, mp: FakeMP, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "max_diario_mxn", 100_000)
    p = await player(client)
    codes = [(await buy(client, p, 50)).status_code for _ in range(11)]
    assert codes[:10] == [200] * 10 and codes[10] == 429


async def test_firma_del_webhook(client: httpx.AsyncClient, mp: FakeMP, monkeypatch: pytest.MonkeyPatch) -> None:
    secret = "secreto-de-prueba"
    monkeypatch.setattr(get_settings(), "mp_webhook_secret", secret)
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 100)).json()["purchase_id"]
    pid = mp.pay(cid)
    ts, rid = "1733300000000", "req-abc-123"

    def sig(key: str) -> str:
        manifest = f"id:{pid};request-id:{rid};ts:{ts};"
        return hmac.new(key.encode(), manifest.encode(), hashlib.sha256).hexdigest()

    for bad in ({}, {"x-signature": f"ts={ts},v1={sig('otra-clave')}", "x-request-id": rid},
                {"x-signature": f"ts=1,v1={sig(secret)}", "x-request-id": rid},
                {"x-signature": f"ts={ts},v1={sig(secret)}", "x-request-id": "otro"}):  # fmt: skip
        r = await notify(pid, bad)
        assert r.status_code == 401, bad
    assert await status_of(cid) == "pendiente" and (await balances(uid))[0] == START

    r = await notify(pid, {"x-signature": f"ts={ts},v1={sig(secret)}", "x-request-id": rid})
    assert r.status_code == 200 and r.json()["result"] == "processed"
    assert (await balances(uid))[0] == START + 2000


async def test_sin_token_la_compra_esta_desactivada(client: httpx.AsyncClient, mp: FakeMP) -> None:
    mp.configured = False
    p = await player(client)
    assert (await client.get(C)).json()["enabled"] is False
    r = await buy(client, p, 100)
    assert r.status_code == 503 and r.json()["error"]["code"] == "purchases_disabled"
    assert mp.prefs == {} and (await client.get(C)).json()["items"] == []


# ------------------------------------------------------------------------------------------------ entradas inválidas
@pytest.mark.parametrize("amount", [75, 0, -100, 1_000_000, "100", 100.0, True, None])
async def test_solo_paquetes_fijos(client: httpx.AsyncClient, mp: FakeMP, amount: Any) -> None:
    p = await player(client)
    assert (await buy(client, p, amount)).status_code == 422
    assert mp.prefs == {}


@pytest.mark.parametrize("accept", [False, None, "true", 1])
async def test_la_casilla_es_obligatoria(client: httpx.AsyncClient, mp: FakeMP, accept: Any) -> None:
    p = await player(client)
    assert (await buy(client, p, 100, accept)).status_code == 422
    assert mp.prefs == {}


async def test_el_cliente_no_manda_fichas_ni_estado(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    r = await client.post(C, json={"amount_mxn": 100, "accept_terms": True, "chips": 999_999}, headers=p["csrf"])
    assert r.status_code == 422 and mp.prefs == {}
    assert (await client.post(C, json={"amount_mxn": 100, "accept_terms": True})).status_code == 403  # sin CSRF


async def test_no_existe_ruta_de_retiro(client: httpx.AsyncClient, mp: FakeMP) -> None:
    paths = {getattr(r, "path", "") for r in app.routes}
    assert not [x for x in paths if any(w in x.lower() for w in ("withdraw", "retiro", "retirar", "cashout", "payout"))]


# ------------------------------------------------------------------------------------------------ la base protege
async def test_la_base_rechaza_fichas_sin_compra_acreditada(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 100)).json()["purchase_id"]  # pendiente
    with pytest.raises(LedgerRejected):
        await execute(
            LedgerRequest(
                user_id=uid, type="chip_purchase", idempotency_key=f"purchase:{cid}",
                postings=(Posting("issuance", -2000), Posting("player_available", 2000)), actor_type="system",
            )
        )  # fmt: skip
    async with get_sessionmaker()() as db:
        with pytest.raises(DBAPIError):  # pendiente -> devuelta no es una transición válida
            await db.execute(text("UPDATE chip_purchases SET status = 'devuelta' WHERE id = :i"), {"i": cid})
            await db.commit()
    assert (await balances(uid))[0] == START


# ------------------------------------------------------------------------------------------------ devolver mi depósito
async def refund(client: httpx.AsyncClient, p: dict[str, Any], purchase_id: str) -> httpx.Response:
    return await client.post(f"{C}/{purchase_id}/devolver", headers=p["csrf"])


async def test_devolver_regresa_el_pago_completo_y_retira_las_fichas(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 100)).json()["purchase_id"]
    pid = mp.pay(cid)
    await check(client, p, cid)
    assert (await balances(uid))[0] == START + 2000
    r = await refund(client, p, cid)
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "devuelta" and r.json()["chips_removed"] == 2000
    assert mp.refunds == [pid]  # se devolvió ESE pago, completo
    assert (await balances(uid))[0] == START
    for _ in range(2):  # repetir no vuelve a pedir la devolución ni retira de más
        assert (await refund(client, p, cid)).json()["status"] == "devuelta"
    assert mp.refunds == [pid] and (await balances(uid))[0] == START


async def test_devolver_tras_perder_regresa_el_dinero_y_retira_lo_que_queda(
    client: httpx.AsyncClient, mp: FakeMP
) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 100)).json()["purchase_id"]
    mp.pay(cid)
    await check(client, p, cid)
    await spend(uid, START + 1500)  # perdió casi todo jugando
    r = await refund(client, p, cid)
    assert r.json()["status"] == "devuelta" and r.json()["chips_removed"] == 500
    assert (await balances(uid))[0] == 0


async def test_solo_se_devuelve_una_compra_propia_y_acreditada(
    client: httpx.AsyncClient, make_client: Any, mp: FakeMP
) -> None:
    p = await player(client)
    cid = (await buy(client, p, 100)).json()["purchase_id"]
    r = await refund(client, p, cid)  # pendiente: no hay pago que devolver
    assert r.status_code == 409 and r.json()["error"]["code"] == "purchase_not_refundable"
    mp.pay(cid)
    await check(client, p, cid)
    async with make_client() as other:
        q = await player(other)
        assert (await refund(other, q, cid)).status_code == 404
    assert getattr(mp, "refunds", []) == [] and await status_of(cid) == "acreditada"


async def test_si_mercado_pago_falla_no_se_retiran_fichas(client: httpx.AsyncClient, mp: FakeMP) -> None:
    p = await player(client)
    uid = await user_id_of(p["email"])
    cid = (await buy(client, p, 100)).json()["purchase_id"]
    mp.pay(cid)
    await check(client, p, cid)
    mp.refund_fails = True
    r = await refund(client, p, cid)
    assert r.status_code == 503 and r.json()["error"]["code"] == "payments_unavailable"
    assert await status_of(cid) == "acreditada" and (await balances(uid))[0] == START + 2000
