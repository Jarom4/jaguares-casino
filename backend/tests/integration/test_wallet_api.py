"""API de la billetera (/api/v1/wallet): autorización en servidor, CSRF, idempotencia, límites, aislamiento entre
jugadores (IDOR/BOLA) y que el cliente nunca decide saldos, importes ni fechas."""

import uuid

import httpx
import pytest
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.modules.wallet import service
from tests.conftest import ORIGIN, admin_with_mfa, player
from tests.wallet_helpers import backdate, balances, fund, spend, user_id_of

# R1: pruebas CONTABLES que liquidan reservas sin partida (atajo explícito, ver conftest `unlinked_settlements`).
pytestmark = pytest.mark.usefixtures("unlinked_settlements")

W = "/api/v1/wallet"
GETS = [W, f"{W}/net-worth", f"{W}/transactions", f"{W}/stats", f"{W}/leaderboard"]
POSTS = [f"{W}/bonus", f"{W}/recharge", f"{W}/release"]


def hdr(p: dict, key: str | None = None) -> dict[str, str]:  # type: ignore[type-arg]
    return {**p["csrf"], "Idempotency-Key": key or f"k-{uuid.uuid4().hex[:20]}"}


# ------------------------------------------------------------------------------------------------ acceso
@pytest.mark.parametrize("path", GETS)
async def test_anonimo_no_lee_la_billetera(client: httpx.AsyncClient, path: str) -> None:
    assert (await client.get(path)).status_code == 401


@pytest.mark.parametrize("path", POSTS)
async def test_anonimo_no_opera_la_billetera(client: httpx.AsyncClient, path: str) -> None:
    r = await client.post(path, headers={"Idempotency-Key": "clave-anonima-01"})
    assert r.status_code == 401


@pytest.mark.parametrize("path", POSTS)
async def test_las_mutaciones_exigen_csrf_y_origen(client: httpx.AsyncClient, make_client, path: str) -> None:  # type: ignore[no-untyped-def]
    p = await player(client)
    key = {"Idempotency-Key": "clave-sin-csrf-01"}
    assert (await client.post(path, headers=key)).status_code == 403  # sin token CSRF
    assert (await client.post(path, headers={**key, "X-CSRF-Token": "token-falso"})).status_code == 403
    async with make_client(with_origin=False) as sin_origen:
        sin_origen.cookies = client.cookies
        assert (await sin_origen.post(path, headers={**key, **p["csrf"]})).status_code == 403  # sin Origin
    async with make_client() as ajeno:
        ajeno.cookies = client.cookies
        r = await ajeno.post(path, headers={**key, **p["csrf"], "Origin": "https://evil.example"})
        assert r.status_code == 403  # origen cruzado, aunque la cookie y el token sean válidos
    assert (await balances(await user_id_of(p["email"])))[0] == 10_000  # nada se movió


@pytest.mark.parametrize("path", POSTS)
async def test_la_clave_de_idempotencia_es_obligatoria_y_valida(client: httpx.AsyncClient, path: str) -> None:
    p = await player(client)
    r = await client.post(path, headers=p["csrf"])
    assert r.status_code == 400 and r.json()["error"]["code"] == "idempotency_key_required"
    for bad in ("corta", "x" * 65, "con espacios en la clave", "clave;punto-y-coma-01", "a/b/c/d/e/f/g/h"):
        r = await client.post(path, headers={**p["csrf"], "Idempotency-Key": bad})
        assert r.status_code == 400 and r.json()["error"]["code"] == "idempotency_key_invalid", bad


# ------------------------------------------------------------------------------------------------ lectura
async def test_consulta_de_billetera_tras_verificar_el_correo(client: httpx.AsyncClient) -> None:
    p = await player(client)
    body = (await client.get(W)).json()
    assert (body["available"], body["reserved"], body["surplus"], body["net_worth"]) == (10_000, 0, 0, 10_000)
    assert body["funds_cap"] == 1_000_000 and body["headroom"] == 990_000 and body["max_release"] == 0
    assert body["bonus"] == {"amount": 1_000, "eligible": True, "reason": None, "available_at": None}
    assert body["recharge"]["eligible"] is False and body["recharge"]["reason"] == "has_funds"
    assert body["recharge"]["amount"] == 5_000 and body["recharge"]["max_in_window"] == 3
    assert "server_time" in body and "user_id" not in body and p["email"] not in str(body)
    nw = (await client.get(f"{W}/net-worth")).json()
    assert nw["net_worth"] == 10_000 and nw["rank"] == 1 and nw["ranking_visible"] is True


async def test_administrador_sin_billetera_de_jugador(client: httpx.AsyncClient) -> None:
    await admin_with_mfa(client)
    for path in (W, f"{W}/net-worth", f"{W}/transactions", f"{W}/stats"):
        r = await client.get(path)
        assert r.status_code == 404 and r.json()["error"]["code"] == "wallet_not_found", path
    assert (await client.get(f"{W}/leaderboard")).status_code == 200  # la clasificación sí es consultable


# ------------------------------------------------------------------------------------------------ bono
async def test_bono_por_la_api_repeticion_y_enfriamiento(client: httpx.AsyncClient) -> None:
    p = await player(client)
    u = await user_id_of(p["email"])
    r = await client.post(f"{W}/bonus", headers=hdr(p, "bono-api-clave-001"))
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["type"], body["replayed"], body["amount"]) == ("daily_bonus", False, 1_000)
    assert body["wallet"] == {"available": 11_000, "reserved": 0, "surplus": 0, "net_worth": 11_000}
    again = await client.post(f"{W}/bonus", headers=hdr(p, "bono-api-clave-001"))  # reintento de red: misma clave
    assert again.status_code == 200 and again.json()["replayed"] is True
    assert again.json()["transaction_id"] == body["transaction_id"]
    assert (await balances(u))[0] == 11_000  # una sola concesión
    nuevo = await client.post(f"{W}/bonus", headers=hdr(p, "bono-api-clave-002"))
    err = nuevo.json()["error"]
    assert (
        nuevo.status_code == 409
        and err["code"] == "bonus_cooldown"
        and err["reason"] == "cooldown"
        and "available_at" in err
    )
    state = (await client.get(W)).json()["bonus"]
    assert state["eligible"] is False and state["reason"] == "cooldown" and state["available_at"] is not None
    assert (await balances(u))[0] == 11_000
    await backdate(u, "daily_bonus", hours=25)  # pasan 24 h
    ok = await client.post(f"{W}/bonus", headers=hdr(p, "bono-api-clave-003"))
    assert ok.status_code == 200 and ok.json()["wallet"]["available"] == 12_000


async def test_misma_clave_con_otra_operacion_es_un_conflicto(client: httpx.AsyncClient) -> None:
    p = await player(client)
    await client.post(f"{W}/bonus", headers=hdr(p, "clave-compartida-01"))
    r = await client.post(
        f"{W}/recharge", headers=hdr(p, "clave-compartida-01")
    )  # otra operación, clave distinta de ledger
    assert r.status_code == 409  # la recarga se rechaza por sus propias reglas, no por la clave del bono


async def test_recarga_y_liberacion_rechazadas_por_la_api(client: httpx.AsyncClient) -> None:
    p = await player(client)
    u = await user_id_of(p["email"])
    r = await client.post(f"{W}/recharge", headers=hdr(p))
    assert (
        r.status_code == 409
        and r.json()["error"]["code"] == "recharge_not_eligible"
        and r.json()["error"]["reason"] == "has_funds"
    )
    r = await client.post(f"{W}/release", headers=hdr(p))
    assert (
        r.status_code == 409
        and r.json()["error"]["code"] == "nothing_to_release"
        and r.json()["error"]["reason"] == "no_surplus"
    )
    assert await balances(u) == (10_000, 0, 0, 1)  # ningún rechazo movió créditos


async def test_recarga_por_la_api_con_saldo_cero(client: httpx.AsyncClient) -> None:
    p = await player(client)
    u = await user_id_of(p["email"])
    await spend(u, 10_000)
    r = await client.post(f"{W}/recharge", headers=hdr(p, "recarga-api-0001"))
    assert r.status_code == 200 and r.json()["amount"] == 5_000 and r.json()["wallet"]["available"] == 5_000
    await spend(u, 5_000)
    r = await client.post(f"{W}/recharge", headers=hdr(p))
    assert r.status_code == 409 and r.json()["error"]["reason"] == "cooldown"  # 12 h entre recargas


async def _with_surplus(u: uuid.UUID) -> None:
    await spend(u, 10_000)
    await fund(u, 1_000_000)
    r1, r2 = uuid.uuid4(), uuid.uuid4()
    await service.reserve(u, 100_000, r1)
    await service.settle(r1, 300_000)
    await service.reserve(u, 1_000, r2)
    await service.settle(r2, 0)  # A=999,000, S=200,000


async def test_liberacion_por_la_api_el_cliente_no_elige_el_importe(client: httpx.AsyncClient) -> None:
    p = await player(client)
    u = await user_id_of(p["email"])
    await _with_surplus(u)
    w = (await client.get(W)).json()
    assert (w["surplus"], w["max_release"]) == (200_000, 1_000)
    r = await client.post(
        f"{W}/release", headers=hdr(p, "liberar-api-0001"), json={"amount": 150_000, "user_id": str(uuid.uuid4())}
    )
    assert r.status_code == 200, r.text
    assert r.json()["amount"] == 1_000  # el servidor calculó min(excedente, holgura); el cuerpo se ignoró
    assert (await balances(u))[:3] == (1_000_000, 0, 199_000)
    again = await client.post(f"{W}/release", headers=hdr(p, "liberar-api-0001"))
    assert again.json()["replayed"] is True and (await balances(u))[:3] == (1_000_000, 0, 199_000)
    nada = await client.post(f"{W}/release", headers=hdr(p))
    assert nada.status_code == 409 and nada.json()["error"]["reason"] == "no_headroom"


# ------------------------------------------------------------------------------------------------ aislamiento (IDOR/BOLA)
async def test_un_jugador_no_ve_ni_mueve_la_billetera_de_otro(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    a = await player(client)
    ua = await user_id_of(a["email"])
    await fund(ua, 555)
    async with make_client() as cb:
        b = await player(cb)
        ub = await user_id_of(b["email"])
        mine = (await cb.get(W, params={"user_id": str(ua)})).json()  # el identificador se ignora
        assert mine["available"] == 10_000 and mine["version"] == 1
        assert (await cb.get(f"{W}/{ua}")).status_code == 404  # no existe ninguna ruta por identificador
        assert (await cb.get(f"{W}/transactions", params={"user": str(ua)})).json()["items"][0]["after"][
            "available"
        ] == 10_000
        r = await cb.post(f"{W}/bonus", headers=hdr(b), json={"user_id": str(ua), "wallet_id": str(ua)})
        assert r.status_code == 200 and r.json()["wallet"]["available"] == 11_000
    assert (await balances(ua))[0] == 10_555  # A no cambió por lo que hizo B
    assert (await balances(ub))[0] == 11_000
    tx_a = (await client.get(f"{W}/transactions")).json()["items"]
    assert {m["after"]["available"] for m in tx_a} == {10_000, 10_555}  # solo movimientos propios


# ------------------------------------------------------------------------------------------------ historial, estadísticas, clasificación
async def test_historial_y_estadisticas_por_la_api(client: httpx.AsyncClient) -> None:
    p = await player(client)
    u = await user_id_of(p["email"])
    res = uuid.uuid4()
    await service.reserve(u, 100, res)
    await service.settle(res, 250)
    await client.post(f"{W}/bonus", headers=hdr(p))
    h = (await client.get(f"{W}/transactions", params={"limit": 2})).json()
    assert [m["type"] for m in h["items"]] == ["daily_bonus", "bet_settle"] and h["next_before"] == 3
    h2 = (await client.get(f"{W}/transactions", params={"limit": 10, "before": h["next_before"]})).json()
    assert [m["type"] for m in h2["items"]] == ["bet_place", "signup_grant"] and h2["next_before"] is None
    assert h2["items"][1]["delta"] == {"available": 10_000, "reserved": 0, "surplus": 0}
    s = (await client.get(f"{W}/stats")).json()
    assert (s["bonuses_claimed"], s["bets_settled_won"], s["net_result"]) == (1, 1, 150)
    for bad in ({"limit": 0}, {"limit": 51}, {"before": 0}, {"limit": "x"}):
        assert (await client.get(f"{W}/transactions", params=bad)).status_code == 422


async def test_clasificacion_por_patrimonio_con_alias_publicos(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    a = await player(client)
    ua = await user_id_of(a["email"])
    await fund(ua, 40_000)
    async with make_client() as cb:
        b = await player(cb)
        priv = await user_id_of(b["email"])
        await fund(priv, 90_000)
        async with get_sessionmaker()() as db:
            await db.execute(text("UPDATE profiles SET stats_visibility = 'private' WHERE user_id = :u"), {"u": priv})
            await db.commit()
        mine = (await cb.get(f"{W}/leaderboard")).json()
        assert mine["me"] == {"rank": None, "net_worth": 100_000, "visible": False}
    board = (await client.get(f"{W}/leaderboard")).json()
    assert [row["alias"] for row in board["items"]] == [a["alias"]] and board["items"][0]["rank"] == 1
    assert set(board["items"][0]) == {"rank", "alias", "avatar", "net_worth"}  # sin identificadores ni correos
    assert board["me"]["rank"] == 1 and board["items"][0]["net_worth"] == 50_000


# ------------------------------------------------------------------------------------------------ abuso
async def test_limite_de_uso_en_las_operaciones(client: httpx.AsyncClient) -> None:
    p = await player(client)
    u = await user_id_of(p["email"])
    codes = []
    for _ in range(26):
        codes.append((await client.post(f"{W}/bonus", headers=hdr(p))).status_code)
    assert codes[0] == 200 and 429 in codes and codes.count(200) == 1
    assert (await balances(u))[0] == 11_000  # el abuso no obtuvo más créditos


async def test_errores_uniformes_sin_detalles_internos(client: httpx.AsyncClient) -> None:
    p = await player(client)
    r = await client.post(f"{W}/bonus", headers=hdr(p, "uniforme-clave-001"))
    r2 = await client.post(f"{W}/bonus", headers=hdr(p, "uniforme-clave-002"))
    text_ = r2.text.lower()
    for leak in ("traceback", "sqlalchemy", "asyncpg", "ledger_", "postgres", "psycopg"):
        assert leak not in text_
    assert r.status_code == 200 and r2.status_code == 409 and ORIGIN
