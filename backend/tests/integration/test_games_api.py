"""API del motor de juegos (/api/v1/games): autenticación, CSRF, idempotencia, validación estricta, BOLA, límites de uso,
respuestas sin datos internos y comportamiento seguro si Redis cae. Se usan juegos SINTÉTICOS publicados solo en la prueba."""

import base64
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio
from redis.exceptions import RedisError

from app.api.v1.games import RoundOut
from app.db.session import get_sessionmaker
from app.main import app
from app.modules.game_engine.contract import GameStatus
from app.modules.game_engine.engine import Engine, get_engine
from app.modules.game_engine.registry import GameRegistry, get_registry
from app.modules.game_engine.rng import production_rng
from tests.conftest import ORIGIN, player
from tests.synthetic_games import Deferred, UniformThreshold, scripted_rng
from tests.wallet_helpers import balances, count, fund, spend, user_id_of

G = "/api/v1/games"
ROUND_FIELDS = set(RoundOut.model_fields)
FORBIDDEN_IN_RESPONSES = (
    "result_digest",
    "spec_hash",
    "idempotency_key",
    "request_fingerprint",
    "seed",
    "entropy",
    "user_id",
    "stack",
    "Traceback",
)


def hdr(p: dict, key: str | None = None) -> dict[str, str]:  # type: ignore[type-arg]
    return {**p["csrf"], "Idempotency-Key": key or f"k-{uuid.uuid4().hex[:20]}"}


async def build(*games: object, rng=None) -> Engine:  # type: ignore[no-untyped-def]
    reg = GameRegistry()
    for g in games:
        reg.register(g)  # type: ignore[arg-type]
    eng = Engine(
        reg, rng or production_rng(), allow_test_only=False
    )  # igual que producción: sin herramientas de prueba
    async with get_sessionmaker()() as db:
        for g in games:
            await eng.publish(db, g, enabled=True)  # type: ignore[arg-type]
        await db.commit()
    app.dependency_overrides[get_engine] = lambda: eng
    return eng


@pytest_asyncio.fixture(autouse=True)
async def _restore() -> AsyncIterator[None]:
    yield
    app.dependency_overrides.pop(get_engine, None)


def available(game_id: str = "test_open", **kw: object) -> UniformThreshold:
    return UniformThreshold(status=GameStatus.AVAILABLE, game_id=game_id, **kw)  # type: ignore[arg-type]


async def funded_player(client: httpx.AsyncClient, amount: int = 0) -> dict:  # type: ignore[type-arg]
    p = await player(client)
    p["uid"] = await user_id_of(p["email"])
    if amount:
        await fund(p["uid"], amount)
    return p


BODY = {"variant_id": "n100", "bet": 100, "params": {"target": 50}}


# ------------------------------------------------------------------------------------------------ acceso
@pytest.mark.parametrize(
    ("method", "path"), [("GET", G), ("GET", f"{G}/rounds"), ("GET", f"{G}/rounds/{uuid.uuid4()}")]
)
async def test_anonimo_no_lee_el_motor(client: httpx.AsyncClient, method: str, path: str) -> None:
    assert (await client.request(method, path)).status_code == 401


async def test_anonimo_no_apuesta(client: httpx.AsyncClient) -> None:
    r = await client.post(f"{G}/test_open/rounds", json=BODY, headers={"Idempotency-Key": "clave-anonima-01"})
    assert r.status_code == 401


async def test_apostar_exige_csrf_origen_y_clave_de_idempotencia(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    await build(available(), rng=scripted_rng(10))
    p = await funded_player(client)
    url = f"{G}/test_open/rounds"
    k = {"Idempotency-Key": "clave-sin-csrf-01"}
    assert (await client.post(url, json=BODY, headers=k)).status_code == 403
    assert (await client.post(url, json=BODY, headers={**k, "X-CSRF-Token": "falso"})).status_code == 403
    async with make_client() as ajeno:
        ajeno.cookies = client.cookies
        assert (
            await ajeno.post(url, json=BODY, headers={**k, **p["csrf"], "Origin": "https://evil.example"})
        ).status_code == 403
    r = await client.post(url, json=BODY, headers=p["csrf"])
    assert r.status_code == 400 and r.json()["error"]["code"] == "idempotency_key_required"
    for bad in ("corta", "x" * 65, "con espacios en la clave", "clave;punto-y-coma-01"):
        r = await client.post(url, json=BODY, headers={**p["csrf"], "Idempotency-Key": bad})
        assert r.status_code == 422 and r.json()["error"]["code"] == "idempotency_key_invalid", bad
    assert await count("SELECT count(*) FROM game_rounds") == 0 and (await balances(p["uid"]))[0] == 10_000


# ------------------------------------------------------------------------------------------------ catálogo
async def test_el_catalogo_de_produccion_esta_vacio_y_no_lista_herramientas_de_prueba(
    client: httpx.AsyncClient,
) -> None:
    assert [s.game_id for s in get_registry().public_catalog()] == [
        "dados",
        "blackjack",
        "ruleta",
        "baccarat",
        "casino_holdem",
        "crash",
        "futbol_1x2",
        "futbol_boleto",
        "futbol_boleto",  # versiones 1.0.0 y 1.1.0
    ]  # los juegos reales
    p = await player(client)
    r = await client.get(G)
    assert r.status_code == 200 and r.json() == []  # sin publicar/habilitar en la base: NO se lista (falla cerrado)
    await build(UniformThreshold(), available("test_open"), Deferred())  # una TEST_ONLY, otra AVAILABLE
    r = await client.get(G)
    assert [i["game_id"] for i in r.json()] == ["test_open"]  # solo la disponible
    assert set(r.json()[0]) == {
        "game_id",
        "variant_id",
        "name",
        "game_version",
        "rules_version",
        "paytable_version",
        "min_bet",
        "max_bet",
        "instant",
        "description",
        "info",
    }
    assert p


# ------------------------------------------------------------------------------------------------ apostar
async def test_apuesta_ganadora_devuelve_el_resultado_autorizado_sin_datos_internos(client: httpx.AsyncClient) -> None:
    await build(available(), rng=scripted_rng(10))
    p = await funded_player(client)
    r = await client.post(f"{G}/test_open/rounds", json=BODY, headers=hdr(p))
    assert r.status_code == 200, r.text
    body = r.json()
    assert set(body) == ROUND_FIELDS
    assert (body["state"], body["outcome"], body["bet"], body["payout"], body["net"], body["replayed"]) == (
        "SETTLED",
        "win",
        100,
        198,
        98,
        False,
    )
    for word in FORBIDDEN_IN_RESPONSES:
        assert word not in r.text, word
    assert (await balances(p["uid"]))[:3] == (10_000 - 100 + 198, 0, 0)
    w = await client.get("/api/v1/wallet")
    assert w.status_code == 200 and w.json()["available"] == 10098  # la billetera ve lo mismo (misma fuente de verdad)


async def test_reintento_con_la_misma_clave_devuelve_la_misma_ronda(client: httpx.AsyncClient) -> None:
    await build(available(), rng=scripted_rng(10, 90))
    p = await funded_player(client)
    h = hdr(p)
    a = (await client.post(f"{G}/test_open/rounds", json=BODY, headers=h)).json()
    b = (await client.post(f"{G}/test_open/rounds", json=BODY, headers=h)).json()
    assert a["id"] == b["id"] and b["replayed"] is True and a["payout"] == b["payout"]
    assert await count("SELECT count(*) FROM game_rounds") == 1
    c = await client.post(f"{G}/test_open/rounds", json={**BODY, "bet": 200}, headers=h)
    assert c.status_code == 422 and c.json()["error"]["code"] == "idempotency_conflict" or c.status_code in (409, 422)


async def test_el_cliente_no_puede_inyectar_resultados_pagos_ni_versiones(client: httpx.AsyncClient) -> None:
    await build(available(), rng=scripted_rng(80))
    p = await funded_player(client)
    for extra in ({"result": {"n": 0}}, {"payout": 10**9}, {"seed": 1}, {"outcome": "win"}, {"user_id": str(uuid.uuid4())},
                  {"paytable_version": "9.9.9"}, {"rtp": 5}, {"state": "SETTLED"}):  # fmt: skip
        r = await client.post(f"{G}/test_open/rounds", json={**BODY, **extra}, headers=hdr(p))
        assert r.status_code == 422, extra
    for params in ({"target": 50, "result": 1}, {"target": 50, "seed": 1}, {"target": 0}, {"target": "50"}, {}):
        r = await client.post(f"{G}/test_open/rounds", json={**BODY, "params": params}, headers=hdr(p))
        assert r.status_code == 422, params
    assert await count("SELECT count(*) FROM game_rounds") == 0 and (await balances(p["uid"]))[:3] == (10_000, 0, 0)
    ok = await client.post(
        f"{G}/test_open/rounds", json=BODY, headers=hdr(p)
    )  # y el resultado lo decide SOLO el servidor
    assert ok.json()["outcome"] == "lose"


@pytest.mark.parametrize("bet", [0, -5, 9, 1001, 10**12, 1.5, "100", None, True])
async def test_importes_invalidos_se_rechazan(client: httpx.AsyncClient, bet: object) -> None:
    await build(available())
    p = await funded_player(client)
    r = await client.post(f"{G}/test_open/rounds", json={**BODY, "bet": bet}, headers=hdr(p))
    assert r.status_code == 422, bet
    assert await count("SELECT count(*) FROM game_rounds") == 0


async def test_fondos_insuficientes_y_juegos_inexistentes(client: httpx.AsyncClient) -> None:
    await build(available(), UniformThreshold())
    p = await funded_player(client)
    await spend(p["uid"], 9_950)  # quedan 50 creditos
    r = await client.post(f"{G}/test_open/rounds", json=BODY, headers=hdr(p))
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_funds"
    for game in ("no_existe", "test_threshold"):  # inexistente y herramienta de prueba (no jugable en producción)
        r = await client.post(f"{G}/{game}/rounds", json=BODY, headers=hdr(p))
        assert r.status_code == 404 and r.json()["error"]["code"] == "game_unavailable", game
    assert await count("SELECT count(*) FROM game_rounds") == 0


async def test_error_interno_del_juego_no_filtra_detalles_y_devuelve_la_apuesta(client: httpx.AsyncClient) -> None:
    from tests.synthetic_games import Broken

    broken = Broken()
    broken.spec = broken.spec.model_copy(update={"status": GameStatus.AVAILABLE})
    await build(broken)
    p = await funded_player(client)
    r = await client.post(f"{G}/test_broken/rounds", json=BODY, headers=hdr(p))
    assert r.status_code == 500 and r.json()["error"]["code"] == "game_failed"
    assert "fallo simulado" not in r.text and "RuntimeError" not in r.text and "Traceback" not in r.text
    assert (await balances(p["uid"]))[:3] == (10_000, 0, 0)


# ------------------------------------------------------------------------------------------------ consulta y BOLA
async def test_historial_y_detalle_solo_del_propio_jugador(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    await build(available(), rng=scripted_rng(10, 10, 10))
    a = await funded_player(client)
    ids = [(await client.post(f"{G}/test_open/rounds", json=BODY, headers=hdr(a))).json()["id"] for _ in range(3)]
    async with make_client() as other:
        b = await funded_player(other)
        assert (await other.get(f"{G}/rounds")).json() == {"items": [], "next_before": None}
        for rid in (ids[0], str(uuid.uuid4())):  # ajena e inexistente: respuesta IDÉNTICA (no revela existencia)
            r = await other.get(f"{G}/rounds/{rid}")
            assert r.status_code == 404 and r.json()["error"]["code"] == "round_not_found"
        assert (await other.get(f"{G}/rounds/no-es-uuid")).status_code in (404, 422)
        assert b
    mine = await client.get(f"{G}/rounds/{ids[0]}")
    assert mine.status_code == 200 and mine.json()["id"] == ids[0]
    page = (await client.get(f"{G}/rounds", params={"limit": 2})).json()
    assert [i["id"] for i in page["items"]] == ids[::-1][:2] and page["next_before"]
    rest = (await client.get(f"{G}/rounds", params={"limit": 2, "before": page["next_before"]})).json()
    assert [i["id"] for i in rest["items"]] == ids[::-1][2:] and rest["next_before"] is None
    for bad in ("###", base64.urlsafe_b64encode(b"x|y").decode(), "a" * 200):
        assert (await client.get(f"{G}/rounds", params={"before": bad})).status_code == 422
    for limit in (0, 51, -1, "x"):
        assert (await client.get(f"{G}/rounds", params={"limit": limit})).status_code == 422


# ------------------------------------------------------------------------------------------------ límites y fallos de infraestructura
async def test_limite_de_apuestas_por_minuto(client: httpx.AsyncClient) -> None:
    await build(available())
    p = await funded_player(client, 100_000)
    codes = []
    for _ in range(62):
        codes.append((await client.post(f"{G}/test_open/rounds", json={**BODY, "bet": 10}, headers=hdr(p))).status_code)
    assert codes[:60] == [200] * 60 and codes[60:] == [429, 429]
    assert await count("SELECT count(*) FROM game_rounds") == 60  # las rechazadas no crearon rondas


async def test_si_redis_cae_apostar_falla_cerrado_sin_efectos(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.security import redis_client

    await build(available())
    p = await funded_player(client)

    async def boom(*_a: object, **_k: object) -> None:
        raise RedisError("caido")

    monkeypatch.setattr(redis_client.get_redis(), "eval", boom)
    r = await client.post(f"{G}/test_open/rounds", json=BODY, headers=hdr(p))
    assert r.status_code == 503 and r.json()["error"]["code"] == "service_unavailable"
    assert await count("SELECT count(*) FROM game_rounds") == 0 and (await balances(p["uid"]))[:3] == (10_000, 0, 0)
    assert ORIGIN


async def test_si_el_motor_falla_a_mitad_el_error_es_generico_y_no_hay_efectos(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from httpx import ASGITransport

    eng = await build(available())
    p = await funded_player(client)

    async def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("clave=SECRETO-INTERNO host=10.0.0.9")

    monkeypatch.setattr(Engine, "_audit", boom)
    async with httpx.AsyncClient(
        transport=ASGITransport(app=app, client=("10.88.0.1", 1), raise_app_exceptions=False),
        base_url="https://localhost:8443",
        cookies=client.cookies,
        headers={"Origin": ORIGIN},
    ) as c2:
        r = await c2.post(f"{G}/test_open/rounds", json=BODY, headers=hdr(p))
    assert r.status_code == 500 and "SECRETO-INTERNO" not in r.text and "10.0.0.9" not in r.text
    assert await count("SELECT count(*) FROM game_rounds") == 0 and (await balances(p["uid"]))[:3] == (10_000, 0, 0)
    assert eng
