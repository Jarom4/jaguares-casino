"""API de D-06 (/api/v1/games/fairness/*): compromiso, revelación y prueba por ronda. El motor se usa en modo de producción
(`fairness=True`, sin herramientas de prueba)."""

import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
import pytest_asyncio

from app.db.session import get_sessionmaker
from app.main import app
from app.modules.game_engine import fairness_service as fs
from app.modules.game_engine.contract import GameStatus
from app.modules.game_engine.engine import Engine, get_engine
from app.modules.game_engine.fairness import verify_proof
from app.modules.game_engine.registry import GameRegistry
from app.modules.game_engine.rng import production_rng
from tests.conftest import player
from tests.synthetic_games import Deferred, UniformThreshold
from tests.wallet_helpers import count, fund, user_id_of

G = "/api/v1/games"
BODY = {"variant_id": "n100", "bet": 100, "params": {"target": 50}}


def hdr(p: dict, key: str | None = None) -> dict[str, str]:  # type: ignore[type-arg]
    return {**p["csrf"], "Idempotency-Key": key or f"k-{uuid.uuid4().hex[:20]}"}


async def build(*games: object) -> Engine:  # type: ignore[no-untyped-def]
    reg = GameRegistry()
    for g in games:
        reg.register(g)  # type: ignore[arg-type]
    eng = Engine(reg, production_rng(), allow_test_only=False, fairness=True)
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


def open_game() -> UniformThreshold:
    return UniformThreshold(status=GameStatus.AVAILABLE, game_id="test_open")


def open_deferred() -> Deferred:
    d = Deferred()
    d.spec = d.spec.model_copy(update={"status": GameStatus.AVAILABLE, "game_id": "test_pasos"})
    return d


async def funded_player(client: httpx.AsyncClient) -> dict:  # type: ignore[type-arg]
    p = await player(client)
    p["uid"] = await user_id_of(p["email"])
    await fund(p["uid"], 1000)
    return p


# ------------------------------------------------------------------------------------------------ acceso
@pytest.mark.parametrize("method", ["GET", "POST"])
@pytest.mark.parametrize(
    "path", ["/fairness/seeds", "/fairness/commit", "/fairness/rotate", f"/fairness/rounds/{uuid.uuid4()}"]
)
async def test_anonimo_no_accede(client: httpx.AsyncClient, method: str, path: str) -> None:
    r = await client.request(method, G + path)
    assert r.status_code in (401, 405)
    if method == ("POST" if "rounds" not in path and "seeds" not in path else "GET"):
        assert r.status_code == 401


@pytest.mark.parametrize("path", ["/fairness/commit", "/fairness/rotate"])
async def test_commit_y_rotate_exigen_csrf_y_origen(client: httpx.AsyncClient, make_client, path: str) -> None:  # type: ignore[no-untyped-def]
    await build(open_game())
    p = await funded_player(client)
    assert (await client.post(G + path)).status_code == 403
    assert (await client.post(G + path, headers={"X-CSRF-Token": "falso"})).status_code == 403
    async with make_client() as ajeno:
        ajeno.cookies = client.cookies
        assert (await ajeno.post(G + path, headers={**p["csrf"], "Origin": "https://evil.example"})).status_code == 403
    assert await count("SELECT count(*) FROM fairness_seeds") == 0  # nada se creó


# ------------------------------------------------------------------------------------------------ flujo
async def test_flujo_completo_commit_apuesta_revelacion_y_verificacion(client: httpx.AsyncClient) -> None:
    await build(open_game())
    p = await funded_player(client)
    c = await client.post(G + "/fairness/commit", headers=p["csrf"])
    assert c.status_code == 200
    commit = c.json()
    assert commit["scheme"] == "vogel-rng-v1" and commit["state"] == "ACTIVE" and commit["revealed_seed"] is None
    assert len(commit["commitment"]) == 64 and commit["next_nonce"] == 0
    again = (await client.post(G + "/fairness/commit", headers=p["csrf"])).json()
    assert again["commitment"] == commit["commitment"]  # idempotente

    ids = []
    for _ in range(3):
        r = await client.post(f"{G}/test_open/rounds", json=BODY, headers=hdr(p))
        assert r.status_code == 200, r.text
        body = r.json()
        assert body["fairness"]["commitment"] == commit["commitment"]  # el compromiso que ya tenía el jugador
        ids.append((body["id"], body["fairness"]["nonce"]))
    assert [n for _, n in ids] == [0, 1, 2]

    pending = (await client.get(f"{G}/fairness/rounds/{ids[0][0]}")).json()
    assert pending["status"] == "committed" and pending["seed"] is None and pending["rng_trace"] is None

    # mientras está activa, la semilla NO aparece en ninguna respuesta
    async with get_sessionmaker()() as db:
        seed = fs.unseal(await fs.get_active(db, p["uid"]))  # type: ignore[arg-type]
    texts = [
        (await client.get(G + path)).text
        for path in ("/fairness/seeds", f"/fairness/rounds/{ids[1][0]}", "/rounds", "")
    ]
    assert all(seed.hex() not in t for t in texts)

    rot = await client.post(G + "/fairness/rotate", headers=p["csrf"])
    assert rot.status_code == 200
    out = rot.json()
    assert out["revealed"]["state"] == "REVEALED" and out["revealed"]["revealed_seed"] == seed.hex()
    assert out["active"]["seed_index"] == 2 and out["active"]["commitment"] != commit["commitment"]
    assert out["active"]["revealed_seed"] is None

    for rid, nonce in ids:
        proof = (await client.get(f"{G}/fairness/rounds/{rid}")).json()
        assert proof["status"] == "revealed" and proof["nonce"] == nonce and proof["seed"] == seed.hex()
        assert proof["commitment"] == commit["commitment"] and verify_proof(proof) == []
    hist = (await client.get(G + "/fairness/seeds")).json()["items"]
    assert (
        [i["seed_index"] for i in hist] == [2, 1]
        and hist[0]["revealed_seed"] is None
        and hist[1]["revealed_seed"] == seed.hex()
    )
    assert len((await client.get(G + "/fairness/seeds", params={"limit": 1})).json()["items"]) == 1
    for bad in (0, 51, "x"):
        assert (await client.get(G + "/fairness/seeds", params={"limit": bad})).status_code == 422


async def test_no_se_revela_con_rondas_abiertas(client: httpx.AsyncClient) -> None:
    await build(open_deferred())
    p = await funded_player(client)
    r = await client.post(f"{G}/test_pasos/rounds", json=BODY, headers=hdr(p))
    assert r.status_code == 200 and r.json()["state"] == "RESERVED"
    rot = await client.post(G + "/fairness/rotate", headers=p["csrf"])
    assert rot.status_code == 409 and rot.json()["error"]["code"] == "seed_has_open_rounds"
    assert "seed" not in rot.text.replace("seed_has_open_rounds", "")
    assert (await client.get(G + "/fairness/seeds")).json()["items"][0]["state"] == "ACTIVE"


async def test_el_cliente_no_puede_enviar_semilla_ni_compromiso(client: httpx.AsyncClient) -> None:
    await build(open_game())
    p = await funded_player(client)
    for extra in ({"seed": "00" * 32}, {"client_seed": "abc"}, {"nonce": 5}, {"commitment": "00" * 32}):
        r = await client.post(f"{G}/test_open/rounds", json={**BODY, **extra}, headers=hdr(p))
        assert r.status_code == 422, extra
    r = await client.post(f"{G}/test_open/rounds", json={**BODY, "params": {"target": 50, "seed": 1}}, headers=hdr(p))
    assert r.status_code == 422
    assert await count("SELECT count(*) FROM game_rounds") == 0


async def test_bola_la_prueba_de_otro_jugador_es_indistinguible_de_una_inexistente(
    client: httpx.AsyncClient, make_client
) -> None:  # type: ignore[no-untyped-def]
    await build(open_game())
    a = await funded_player(client)
    rid = (await client.post(f"{G}/test_open/rounds", json=BODY, headers=hdr(a))).json()["id"]
    async with make_client() as other:
        b = await funded_player(other)
        await other.post(G + "/fairness/commit", headers=b["csrf"])
        mine = await other.get(f"{G}/fairness/rounds/{rid}")
        ghost = await other.get(f"{G}/fairness/rounds/{uuid.uuid4()}")
        assert mine.status_code == ghost.status_code == 404
        assert mine.json()["error"]["code"] == ghost.json()["error"]["code"] == "round_not_found"
        assert (await other.get(G + "/fairness/seeds")).json()["items"][0]["state"] == "ACTIVE"
        assert (await other.get(f"{G}/fairness/rounds/no-es-uuid")).status_code in (404, 422)


async def test_si_la_semilla_no_se_puede_abrir_la_api_responde_503_generico(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    await build(open_game())
    p = await funded_player(client)
    await client.post(G + "/fairness/commit", headers=p["csrf"])

    def boom(*_a: object, **_k: object) -> bytes:
        raise ValueError("clave=SECRETO-INTERNO")

    monkeypatch.setattr(fs.crypto, "decrypt", boom)
    r = await client.post(f"{G}/test_open/rounds", json=BODY, headers=hdr(p))
    assert r.status_code == 503 and r.json()["error"]["code"] == "fairness_unavailable"
    assert "SECRETO-INTERNO" not in r.text and "Traceback" not in r.text
    # la ronda quedó reservada, sin resultado: la recuperación la reembolsa
    monkeypatch.undo()
    assert await count("SELECT count(*) FROM game_rounds WHERE state = 'RESERVED' AND result IS NULL") == 1
