"""H6 · RULETA por la API REAL (motor de producción, CSPRNG de H3, compromiso D-06, PostgreSQL y Redis reales)."""

import asyncio
import importlib.util
import random
import uuid
from pathlib import Path

import httpx
import pytest

from app.modules.game_engine.bootstrap import publish_builtin_games
from app.modules.game_engine.engine import get_engine
from app.modules.games.roulette.game import SELECTIONS
from app.modules.wallet import ledger
from tests.conftest import player
from tests.wallet_helpers import balances, count, fund, spend, user_id_of

G = "/api/v1/games"
SPIN = f"{G}/ruleta/rounds"


def hdr(p: dict, key: str | None = None) -> dict[str, str]:  # type: ignore[type-arg]
    return {**p["csrf"], "Idempotency-Key": key or f"k-{uuid.uuid4().hex[:20]}"}


def verifier():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "vr", Path(__file__).resolve().parents[2] / "tools" / "verify_roulette.py"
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
    return {"variant_id": "europea_0", "bet": sum(bets.values()) if total is None else total, "params": {"bets": bets}}


async def spin(client: httpx.AsyncClient, p: dict, bets: dict[str, int], key: str | None = None) -> httpx.Response:  # type: ignore[type-arg]
    return await client.post(SPIN, json=body(bets), headers=hdr(p, key))


async def wallet(client: httpx.AsyncClient) -> dict:  # type: ignore[type-arg]
    return (await client.get("/api/v1/wallet")).json()


async def test_catalogo_publica_la_ruleta_con_sus_reglas(client: httpx.AsyncClient) -> None:
    await ready(client)
    item = next(i for i in (await client.get(G)).json() if i["game_id"] == "ruleta")
    assert (item["variant_id"], item["min_bet"], item["max_bet"], item["instant"]) == (
        "europea_0",
        100,
        1_000_000,
        True,
    )
    info = item["info"]
    assert (
        info["pockets"] == 37 and info["rtp"] == "36/37" and info["house_edge"] == "1/37" and len(info["wheel"]) == 37
    )
    assert info["max_selection"] == 5_000 and "seed" not in str(item)


async def test_un_giro_con_varias_apuestas_cuadra_billetera_historial_y_ledger(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    bets = {"straight:17": 100, "split:17-20": 200, "red": 500, "dozen2": 300, "column2": 100}
    r = await spin(client, p, bets)
    assert r.status_code == 200, r.text
    b = r.json()
    assert b["state"] == "SETTLED" and b["bet"] == 1_200 and b["result"]["number"] in range(37)
    expected = verifier().gross(bets, b["result"]["number"])
    assert b["payout"] == expected and b["net"] == expected - 1_200
    assert sum(b["result"]["wins"].values()) == expected
    w = await wallet(client)
    assert w["available"] == 10_000 + b["net"] and w["reserved"] == 0
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    hist = (await client.get(f"{G}/rounds", params={"game_id": "ruleta"})).json()["items"]
    assert hist[0]["id"] == b["id"] and hist[0]["params"]["bets"] == bets and hist[0]["payout"] == expected
    stats = (await client.get(f"{G}/ruleta/stats")).json()
    assert stats["played"] == 1 and stats["total_bet"] == 1_200 and stats["net"] == b["net"]


async def test_todas_las_modalidades_por_la_api_y_cada_giro_se_verifica_de_forma_independiente(
    client: httpx.AsyncClient,
) -> None:
    p = await ready(client, extra=300_000)
    vr = verifier()
    sample: dict[str, str] = {}
    for key, (kind, _) in SELECTIONS.items():
        sample.setdefault(kind, key)
    assert len(sample) == 13
    rng = random.Random(11)
    plan = [{key: 100} for key in sample.values()]
    plan += [{k: rng.choice((100, 250, 5000)) for k in rng.sample(sorted(SELECTIONS), rng.randint(2, 12))}
             for _ in range(27)]  # fmt: skip
    ids = []
    for bets in plan:
        r = await spin(client, p, bets)
        assert r.status_code == 200, r.text
        out = r.json()
        assert out["payout"] == vr.gross(bets, out["result"]["number"])
        ids.append(out["id"])
    before = (await client.get(f"{G}/fairness/rounds/{ids[0]}")).json()
    assert before["seed"] is None and before["rng_trace"] is None and vr.verify(before)
    assert (await client.post(f"{G}/fairness/rotate", headers=p["csrf"])).status_code == 200
    for rid in ids:
        proof = (await client.get(f"{G}/fairness/rounds/{rid}")).json()
        assert vr.verify(proof) == [], (rid, vr.verify(proof))
    # una prueba manipulada se detecta
    forged = {**proof, "payout": proof["payout"] + 100}
    assert any("pago" in x for x in vr.verify(forged))
    forged = {**proof, "result": {**proof["result"], "number": (proof["result"]["number"] + 1) % 37}}
    assert any("numero" in x for x in vr.verify(forged))


@pytest.mark.parametrize(
    "payload",
    [
        {"variant_id": "europea_0", "bet": 100, "params": {}},
        {"variant_id": "europea_0", "bet": 100, "params": {"bets": {}}},
        {"variant_id": "europea_0", "bet": 100, "params": {"bets": {"red": 100}, "number": 17}},
        {"variant_id": "europea_0", "bet": 100, "params": {"bets": {"straight:37": 100}}},
        {"variant_id": "europea_0", "bet": 100, "params": {"bets": {"split:1-5": 100}}},
        {"variant_id": "europea_0", "bet": 99, "params": {"bets": {"red": 99}}},
        {"variant_id": "europea_0", "bet": 5001, "params": {"bets": {"red": 5001}}},
        {"variant_id": "europea_0", "bet": 100, "params": {"bets": {"red": 200}}},
        {"variant_id": "europea_0", "bet": 300, "params": {"bets": {"red": 200}}},
        {"variant_id": "europea_0", "bet": 100, "params": {"bets": {"red": 100.5}}},
        {"variant_id": "europea_0", "bet": 100, "params": {"bets": {"red": "100"}}},
        {"variant_id": "europea_0", "bet": 100, "params": {"bets": [{"red": 100}]}},
        {"variant_id": "europea_0", "bet": 100, "params": {"bets": {"red": 100}}, "payout": 999999},
        {"variant_id": "europea_0", "bet": 100, "params": {"bets": {"red": 100}}, "result": {"number": 1}},
        {"variant_id": "europea_0", "bet": 2_000_000, "params": {"bets": {"red": 5000}}},
    ],
)
async def test_solicitudes_manipuladas_se_rechazan_sin_mover_creditos(client: httpx.AsyncClient, payload: dict) -> None:  # type: ignore[type-arg]
    p = await ready(client)
    r = await client.post(SPIN, json=payload, headers=hdr(p))
    assert r.status_code in (400, 422), (r.status_code, r.text)
    assert await count("SELECT count(*) FROM game_rounds") == 0
    assert (await wallet(client))["available"] == 10_000


async def test_sin_csrf_sin_clave_o_con_origen_ajeno_no_hay_giro(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    b = body({"red": 100})
    assert (await client.post(SPIN, json=b, headers={"Idempotency-Key": "k-1234567890"})).status_code == 403
    assert (await client.post(SPIN, json=b, headers=p["csrf"])).status_code == 400
    evil = {**hdr(p), "Origin": "https://evil.example"}
    assert (await client.post(SPIN, json=b, headers=evil)).status_code == 403
    assert await count("SELECT count(*) FROM game_rounds") == 0


async def test_el_total_no_puede_superar_el_saldo_ni_usar_reservado_o_excedente(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    await spend(p["uid"], 9_700)  # quedan 300
    r = await spin(client, p, {"red": 200, "black": 200})
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_funds", r.text
    assert (await balances(p["uid"]))[:3] == (300, 0, 0)
    assert (await spin(client, p, {"red": 200, "black": 100})).status_code == 200


async def test_doble_clic_y_repeticion_son_un_solo_giro(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    h = hdr(p)
    out = await asyncio.gather(*[client.post(SPIN, json=body({"red": 100, "straight:3": 100}), headers=h)
                                 for _ in range(8)])  # fmt: skip
    assert all(o.status_code == 200 for o in out), [o.text for o in out if o.status_code != 200]
    assert len({o.json()["id"] for o in out}) == 1 and len({o.json()["result"]["number"] for o in out}) == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    again = await client.post(SPIN, json=body({"red": 100, "straight:3": 100}), headers=h)
    assert again.json()["replayed"] is True and again.json()["id"] == out[0].json()["id"]
    # la misma clave con OTRA apuesta (aunque sume lo mismo) es un conflicto: no se puede cambiar tras el cierre
    other = await client.post(SPIN, json=body({"black": 100, "straight:3": 100}), headers=h)
    assert other.status_code == 422 and other.json()["error"]["code"] == "idempotency_conflict"
    assert await count("SELECT count(*) FROM game_rounds") == 1


async def test_giros_simultaneos_distintos_nunca_dejan_saldo_negativo(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    await spend(p["uid"], 9_000)  # quedan 1.000
    out = await asyncio.gather(*[spin(client, p, {"red": 400}) for _ in range(8)])
    codes = [o.status_code for o in out]
    assert set(codes) <= {200, 409}, [o.text for o in out]
    ok = [o.json() for o in out if o.status_code == 200]
    available, reserved, surplus, _ = await balances(p["uid"])
    assert reserved == 0 and available >= 0 and available == 1_000 + sum(o["net"] for o in ok) and surplus == 0


async def test_fallo_a_mitad_de_la_liquidacion_no_pierde_creditos_y_el_reintento_completa(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    real = ledger.post

    async def broken(db, req):  # type: ignore[no-untyped-def]
        if req.type == "bet_settle":
            raise RuntimeError("caida simulada durante la liquidacion")
        return await real(db, req)

    monkeypatch.setattr(ledger, "post", broken)
    key = f"k-{uuid.uuid4().hex[:20]}"
    with pytest.raises(RuntimeError):
        await spin(client, p, {"red": 500, "straight:7": 100}, key)
    assert (await balances(p["uid"]))[:3] == (9_400, 600, 0)  # reservado, sin resultado ni pago a medias
    assert await count("SELECT count(*) FROM game_rounds WHERE state = 'RESERVED' AND result IS NULL") == 1
    monkeypatch.setattr(ledger, "post", real)
    r = await spin(client, p, {"red": 500, "straight:7": 100}, key)  # el cliente reintenta con la MISMA clave
    assert r.status_code == 200 and r.json()["state"] == "SETTLED"
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    assert (await balances(p["uid"]))[:2] == (9_400 + r.json()["payout"], 0)


async def test_un_giro_abandonado_a_medias_se_reembolsa_una_sola_vez(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    real = ledger.post

    async def broken(db, req):  # type: ignore[no-untyped-def]
        if req.type == "bet_settle":
            raise RuntimeError("caida simulada")
        return await real(db, req)

    monkeypatch.setattr(ledger, "post", broken)
    with pytest.raises(RuntimeError):
        await spin(client, p, {"even": 300})
    monkeypatch.setattr(ledger, "post", real)
    eng = get_engine()
    done = await eng.recover_stuck(0)
    assert done["refunded"] == 1 and done["resolved"] == 0
    assert (await eng.recover_stuck(0))["refunded"] == 0
    assert (await balances(p["uid"]))[:3] == (10_000, 0, 0)


async def test_un_jugador_no_puede_ver_giros_ajenos(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    p = await ready(client)
    mine = (await spin(client, p, {"red": 100})).json()
    async with make_client() as other:
        await player(other)
        for url in (f"{G}/rounds/{mine['id']}", f"{G}/fairness/rounds/{mine['id']}"):
            assert (await other.get(url)).status_code == 404, url
        assert (await other.get(f"{G}/rounds", params={"game_id": "ruleta"})).json()["items"] == []


async def test_la_ruleta_no_admite_la_ruta_por_pasos(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    r = await client.post(f"{G}/ruleta/hands", json={"variant_id": "europea_0", "bet": 100}, headers=hdr(p))
    assert r.status_code in (404, 422), r.text
    assert await count("SELECT count(*) FROM game_rounds") == 0
