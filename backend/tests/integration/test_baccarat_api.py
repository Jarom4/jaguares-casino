"""H7 · BACCARAT por la API REAL (motor de producción, CSPRNG de H3, compromiso D-06, PostgreSQL y Redis reales)."""

import asyncio
import importlib.util
import random
import uuid
from pathlib import Path

import httpx
import pytest

from app.modules.game_engine.bootstrap import publish_builtin_games
from app.modules.game_engine.engine import get_engine
from app.modules.wallet import ledger
from tests.conftest import player
from tests.wallet_helpers import balances, count, fund, spend, user_id_of

G = "/api/v1/games"
URL = f"{G}/baccarat/rounds"
FORBIDDEN = {"shoe", "deck", "seed", "rng_trace", "result_digest", "spec_hash", "idempotency_key", "user_id"}


def hdr(p: dict, key: str | None = None) -> dict[str, str]:  # type: ignore[type-arg]
    return {**p["csrf"], "Idempotency-Key": key or f"k-{uuid.uuid4().hex[:20]}"}


def verifier():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "vbac", Path(__file__).resolve().parents[2] / "tools" / "verify_baccarat.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("verificador no encontrado")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def ready(client: httpx.AsyncClient, extra: int = 0) -> dict:  # type: ignore[type-arg]
    await publish_builtin_games()
    p = await player(client)
    p["uid"] = await user_id_of(p["email"])
    if extra:
        await fund(p["uid"], extra)
    return p


def body(bets: dict[str, int], total: int | None = None) -> dict:  # type: ignore[type-arg]
    return {
        "variant_id": "punto_banco_8",
        "bet": sum(bets.values()) if total is None else total,
        "params": {"bets": bets},
    }


async def deal(client: httpx.AsyncClient, p: dict, bets: dict[str, int], key: str | None = None) -> httpx.Response:  # type: ignore[type-arg]
    return await client.post(URL, json=body(bets), headers=hdr(p, key))


def keys_of(obj: object) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in keys_of(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in keys_of(v)}
    return set()


async def test_catalogo_publica_baccarat_con_sus_reglas(client: httpx.AsyncClient) -> None:
    await ready(client)
    item = next(i for i in (await client.get(G)).json() if i["game_id"] == "baccarat")
    assert (item["variant_id"], item["min_bet"], item["max_bet"], item["instant"]) == (
        "punto_banco_8",
        100,
        15000,
        True,
    )
    info = item["info"]
    assert info["decks"] == 8 and info["bet_step"] == 20 and info["max_selection"] == 5000
    assert info["pays"] == {"player": "1:1", "banker": "0.95:1", "tie": "8:1"}


async def test_una_ronda_cuadra_billetera_ledger_historial_y_no_filtra_cartas_de_mas(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    bets = {"player": 200, "banker": 120, "tie": 100}
    r = await deal(client, p, bets)
    assert r.status_code == 200, r.text
    b = r.json()
    res = b["result"]
    assert b["state"] == "SETTLED" and b["bet"] == 420
    assert b["payout"] == verifier().gross(bets, res["winner"]) == sum(res["returns"].values())
    assert b["net"] == b["payout"] - 420
    assert not keys_of(b) & FORBIDDEN
    assert 2 <= len(res["player"]) <= 3 and 2 <= len(res["banker"]) <= 3  # solo las repartidas; nunca la baraja
    w = (await client.get("/api/v1/wallet")).json()
    assert w["available"] == 10_000 + b["net"] and w["reserved"] == 0
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    row = (await client.get(f"{G}/rounds", params={"game_id": "baccarat"})).json()["items"][0]
    assert row["id"] == b["id"] and row["params"]["bets"] == bets and row["result"] == res
    st = (await client.get(f"{G}/baccarat/stats")).json()
    assert st["played"] == 1 and st["total_bet"] == 420 and st["net"] == b["net"]


async def test_sesenta_rondas_reales_se_verifican_de_forma_independiente(client: httpx.AsyncClient) -> None:
    p = await ready(client, 900_000)
    vb = verifier()
    rng = random.Random(3)
    ids, winners, naturals, thirds = [], set(), 0, 0
    for _ in range(60):
        chosen = rng.sample(["player", "banker", "tie"], rng.randint(1, 3))
        bets = {k: rng.choice((100, 120, 5000, 340)) for k in chosen}
        out = (await deal(client, p, bets)).json()
        assert out["payout"] == vb.gross(bets, out["result"]["winner"])
        ids.append(out["id"])
        winners.add(out["result"]["winner"])
        naturals += out["result"]["natural"]
        thirds += len(out["result"]["player"]) == 3
    assert {"player", "banker"} <= winners and naturals > 3 and thirds > 10
    before = (await client.get(f"{G}/fairness/rounds/{ids[0]}")).json()
    assert before["seed"] is None and before["rng_trace"] is None and vb.verify(before)
    assert (await client.post(f"{G}/fairness/rotate", headers=p["csrf"])).status_code == 200
    for rid in ids:
        proof = (await client.get(f"{G}/fairness/rounds/{rid}")).json()
        assert len(proof["rng_trace"]) == 415 and vb.verify(proof) == [], (rid, vb.verify(proof))
    assert any("pago" in x for x in vb.verify({**proof, "payout": proof["payout"] + 20}))
    swapped = {**proof, "result": {"player": proof["result"]["banker"], "banker": proof["result"]["player"]}}
    assert any("cartas" in x for x in vb.verify(swapped))
    assert any("compromiso" in x for x in vb.verify({**proof, "seed": "00" * 32}))


@pytest.mark.parametrize(
    "payload",
    [
        {"variant_id": "punto_banco_8", "bet": 100, "params": {}},
        {"variant_id": "punto_banco_8", "bet": 100, "params": {"bets": {}}},
        {"variant_id": "punto_banco_8", "bet": 110, "params": {"bets": {"banker": 110}}},
        {"variant_id": "punto_banco_8", "bet": 99, "params": {"bets": {"player": 99}}},
        {"variant_id": "punto_banco_8", "bet": 5020, "params": {"bets": {"player": 5020}}},
        {"variant_id": "punto_banco_8", "bet": 100, "params": {"bets": {"player": 200}}},
        {"variant_id": "punto_banco_8", "bet": 100, "params": {"bets": {"pair": 100}}},
        {"variant_id": "punto_banco_8", "bet": 100, "params": {"bets": {"player": 100}, "cards": ["9C", "9D"]}},
        {"variant_id": "punto_banco_8", "bet": 100, "params": {"bets": {"player": 100}, "winner": "player"}},
        {
            "variant_id": "punto_banco_8",
            "bet": 100,
            "params": {"bets": {"player": 100}},
            "result": {"winner": "player"},
        },
        {"variant_id": "punto_banco_8", "bet": 100, "params": {"bets": {"player": 100}}, "payout": 900},
        {"variant_id": "punto_banco_8", "bet": 20000, "params": {"bets": {"tie": 5000}}},
        {"variant_id": "punto_banco_8", "bet": 100.5, "params": {"bets": {"player": 100}}},
    ],
)
async def test_solicitudes_manipuladas_se_rechazan_sin_mover_creditos(client: httpx.AsyncClient, payload: dict) -> None:  # type: ignore[type-arg]
    p = await ready(client)
    r = await client.post(URL, json=payload, headers=hdr(p))
    assert r.status_code in (400, 422), (r.status_code, r.text)
    assert await count("SELECT count(*) FROM game_rounds") == 0
    assert (await client.get("/api/v1/wallet")).json()["available"] == 10_000


async def test_csrf_origen_clave_y_ruta_por_pasos(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    b = body({"player": 100})
    assert (await client.post(URL, json=b, headers={"Idempotency-Key": "k-1234567890"})).status_code == 403
    assert (await client.post(URL, json=b, headers=p["csrf"])).status_code == 400
    assert (await client.post(URL, json=b, headers={**hdr(p), "Origin": "https://evil.example"})).status_code == 403
    r = await client.post(f"{G}/baccarat/hands", json={"variant_id": "punto_banco_8", "bet": 100}, headers=hdr(p))
    assert r.status_code in (404, 422)
    assert await count("SELECT count(*) FROM game_rounds") == 0


async def test_el_total_no_supera_el_saldo_disponible(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    await spend(p["uid"], 9_700)
    r = await deal(client, p, {"player": 200, "banker": 120})
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_funds", r.text
    assert (await balances(p["uid"]))[:3] == (300, 0, 0)
    assert (await deal(client, p, {"player": 200, "banker": 100})).status_code == 200


async def test_doble_clic_es_una_sola_ronda_y_cambiar_la_apuesta_es_conflicto(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    h = hdr(p)
    out = await asyncio.gather(*[client.post(URL, json=body({"banker": 200, "tie": 100}), headers=h) for _ in range(8)])
    assert all(o.status_code == 200 for o in out), [o.text for o in out if o.status_code != 200]
    assert len({o.json()["id"] for o in out}) == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    again = await client.post(URL, json=body({"banker": 200, "tie": 100}), headers=h)
    assert again.json()["replayed"] is True
    other = await client.post(URL, json=body({"player": 200, "tie": 100}), headers=h)
    assert other.status_code == 422 and other.json()["error"]["code"] == "idempotency_conflict"
    assert await count("SELECT count(*) FROM game_rounds") == 1


async def test_rondas_simultaneas_nunca_dejan_saldo_negativo(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    await spend(p["uid"], 9_000)
    out = await asyncio.gather(*[deal(client, p, {"player": 400}) for _ in range(8)])
    assert {o.status_code for o in out} <= {200, 409}, [o.text for o in out]
    ok = [o.json() for o in out if o.status_code == 200]
    available, reserved, surplus, _ = await balances(p["uid"])
    assert reserved == 0 and available >= 0 and available == 1_000 + sum(o["net"] for o in ok) and surplus == 0


async def test_fallo_al_liquidar_y_recuperacion_sin_duplicar(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    real = ledger.post

    async def broken(db, req):  # type: ignore[no-untyped-def]
        if req.type == "bet_settle":
            raise RuntimeError("caida simulada")
        return await real(db, req)

    monkeypatch.setattr(ledger, "post", broken)
    key = f"k-{uuid.uuid4().hex[:20]}"
    with pytest.raises(RuntimeError):
        await deal(client, p, {"banker": 500}, key)
    assert (await balances(p["uid"]))[:3] == (9_500, 500, 0)
    assert await count("SELECT count(*) FROM game_rounds WHERE state = 'RESERVED' AND result IS NULL") == 1
    with pytest.raises(RuntimeError):
        await deal(client, p, {"player": 300})  # una segunda ronda que tampoco se liquida
    monkeypatch.setattr(ledger, "post", real)
    r = await deal(client, p, {"banker": 500}, key)  # reintento con la MISMA clave: completa la primera
    assert r.status_code == 200 and r.json()["state"] == "SETTLED"
    done = await get_engine().recover_stuck(0)  # la abandonada se reembolsa una sola vez
    assert done["refunded"] == 1 and (await get_engine().recover_stuck(0))["refunded"] == 0
    assert (await balances(p["uid"]))[:3] == (9_500 + r.json()["payout"], 0, 0)
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'refund'") == 1


async def test_un_jugador_no_puede_ver_rondas_ajenas(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    p = await ready(client)
    mine = (await deal(client, p, {"player": 100})).json()
    async with make_client() as other:
        await player(other)
        for url in (f"{G}/rounds/{mine['id']}", f"{G}/fairness/rounds/{mine['id']}"):
            assert (await other.get(url)).status_code == 404, url
        assert (await other.get(f"{G}/rounds", params={"game_id": "baccarat"})).json()["items"] == []
