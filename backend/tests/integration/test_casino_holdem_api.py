"""PÓKER contra la casa por la API y el motor REALES (CSPRNG, compromiso D-06, PostgreSQL y Redis reales)."""

import asyncio
import random
import uuid

import httpx
import pytest

from app.modules.game_engine.engine import get_engine
from tests.arcade_helpers import G, break_settlement, consistent, hdr, ready, tool
from tests.conftest import player
from tests.wallet_helpers import balances, count, spend, user_id_of

DEAL = f"{G}/casino_holdem/hands"
FORBIDDEN = {"shoe", "deck", "seed", "rng_trace", "result_digest", "spec_hash", "idempotency_key", "user_id"}


def keys_of(obj: object) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in keys_of(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in keys_of(v)}
    return set()


def assert_hidden(body: dict) -> None:  # type: ignore[type-arg]
    assert not keys_of(body) & FORBIDDEN
    if body["phase"] == "player_turn":
        view = body["view"]
        assert len(view["board"]) == 3 and view["dealer_cards"] == 2
        assert not {"dealer", "result", "dealer_hand", "dealer_best"} & set(view)
        assert body["payout"] is None and body["net"] is None


async def deal(client: httpx.AsyncClient, p: dict, bet: int = 100, key: str | None = None) -> httpx.Response:  # type: ignore[type-arg]
    return await client.post(DEAL, json={"variant_id": "holdem_casa", "bet": bet}, headers=hdr(p, key))


async def act(client: httpx.AsyncClient, p: dict, rid: str, action: str, step: int = 0) -> httpx.Response:  # type: ignore[type-arg]
    return await client.post(f"{G}/hands/{rid}/actions", json={"action": action, "step": step}, headers=p["csrf"])


async def test_muchas_partidas_completas_cuadran_y_se_verifican_con_la_semilla(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=50_000)
    rng = random.Random(3)  # noqa: S311 - elige la decisión de la prueba
    start = sum((await balances(p["uid"]))[:2])
    total, rounds = 0, []
    for _ in range(40):
        r = await deal(client, p)
        assert r.status_code == 200, r.text
        body = r.json()
        assert_hidden(body)
        assert (body["phase"], body["legal"], body["wagered"]) == ("player_turn", ["CALL", "FOLD"], 100)
        assert (await balances(p["uid"]))[1] == 100  # solo el ante queda reservado
        action = "FOLD" if rng.random() < 0.2 else "CALL"
        r = await act(client, p, body["id"], action)
        assert r.status_code == 200, r.text
        done = r.json()
        assert_hidden(done)
        assert (done["state"], done["phase"], done["legal"]) == ("SETTLED", "finished", [])
        assert done["wagered"] == (300 if action == "CALL" else 100) and done["net"] == done["payout"] - done["wagered"]
        total += done["net"]
        rounds.append((done, action))
    available, reserved = (await balances(p["uid"]))[:2]
    assert (available + reserved, reserved) == (start + total, 0)
    assert (await client.post(f"{G}/fairness/rotate", headers=p["csrf"])).status_code == 200
    verifier = tool("verify_casino_holdem")
    for done, action in rounds:
        proof = (await client.get(f"{G}/fairness/rounds/{done['id']}")).json()
        assert proof["actions"] == [action] and verifier.verify(proof) == []
    tampered = {**proof, "payout": proof["payout"] + 100}
    assert verifier.verify(tampered) != []
    history = (await client.get(f"{G}/rounds?game_id=casino_holdem&limit=50")).json()["items"]
    assert len(history) == 40
    await consistent()


async def test_repetir_la_peticion_no_cobra_dos_veces(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    key = f"k-{uuid.uuid4().hex[:20]}"
    first, again = await deal(client, p, key=key), await deal(client, p, key=key)
    assert first.json()["id"] == again.json()["id"] and again.json()["replayed"] is True
    clash = await deal(client, p, bet=200, key=key)  # misma clave, otra apuesta
    assert clash.status_code in (409, 422) and clash.json()["error"]["code"] == "idempotency_conflict", clash.text
    assert (await deal(client, p)).json()["error"]["code"] == "open_round_exists"
    rid = first.json()["id"]
    one, two = await act(client, p, rid, "CALL"), await act(client, p, rid, "CALL")
    assert one.status_code == two.status_code == 200 and two.json()["replayed"] is True
    assert one.json()["payout"] == two.json()["payout"]
    assert (await act(client, p, rid, "FOLD")).status_code == 409  # ya decidiste otra cosa
    assert (await act(client, p, rid, "FOLD", step=1)).status_code == 409
    assert (
        await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place' AND stream_id = :u", u=p["uid"])
        == 2
    )
    await consistent()


async def test_igualar_y_retirarse_a_la_vez_solo_aplica_una_decision(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=20_000)
    for _ in range(8):
        rid = (await deal(client, p)).json()["id"]
        replies = await asyncio.gather(*(act(client, p, rid, a) for a in ("CALL", "FOLD", "CALL", "FOLD")))
        codes = sorted(r.status_code for r in replies)
        assert codes.count(200) == 2 and codes.count(409) == 2, [r.text for r in replies]
        assert await count("SELECT count(*) FROM game_round_actions WHERE round_id = :r", r=uuid.UUID(rid)) == 1
    await consistent()


async def test_hace_falta_saldo_para_repartir_y_para_igualar(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    available = (await balances(p["uid"]))[0]
    await spend(p["uid"], available - 299)  # alcanza para el ante, no para igualar
    r = await deal(client, p)
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_funds", r.text
    assert (await balances(p["uid"]))[:2] == (299, 0) and await count("SELECT count(*) FROM game_rounds") == 0


async def test_si_el_saldo_baja_despues_de_repartir_solo_queda_retirarse(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    rid = (await deal(client, p)).json()["id"]
    available = (await balances(p["uid"]))[0]
    await spend(p["uid"], available - 150)
    body = (await client.get(f"{G}/hands/{rid}")).json()
    assert body["legal"] == ["FOLD"]
    r = await act(client, p, rid, "CALL")
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_funds", r.text
    assert (await balances(p["uid"]))[:2] == (150, 100)
    assert await count("SELECT count(*) FROM game_round_actions") == 0
    assert (await act(client, p, rid, "FOLD")).json()["net"] == -100
    await consistent()


@pytest.mark.parametrize("bet", [99, 5_001, 0, -100])
async def test_el_ante_tiene_limites(client: httpx.AsyncClient, bet: int) -> None:
    p = await ready(client, extra=50_000)
    assert (await deal(client, p, bet=bet)).status_code in (422, 400, 409)
    assert await count("SELECT count(*) FROM game_rounds") == 0


async def test_decisiones_ajenas_o_de_otro_juego_se_rechazan(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    rid = (await deal(client, p)).json()["id"]
    for bad in ("HIT", "STAND", "DOUBLE", "SPLIT"):
        refused = await act(client, p, rid, bad)
        assert (refused.status_code, refused.json()["error"]["code"]) == (422, "illegal_action"), bad
    extra = {"action": "CALL", "step": 0, "payout": 999999, "cards": ["AS", "KS"]}
    assert (await client.post(f"{G}/hands/{rid}/actions", json=extra, headers=p["csrf"])).status_code == 422
    other = await player(client)  # la sesión pasa a ser de otra persona
    assert (await client.get(f"{G}/hands/{rid}")).status_code == 404
    assert (await act(client, other, rid, "CALL")).status_code == 404
    assert (await balances(await user_id_of(other["email"])))[1] == 0
    assert await count("SELECT count(*) FROM game_round_actions") == 0


async def test_abandonar_equivale_a_retirarse(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    start = (await balances(p["uid"]))[0]
    rid = (await deal(client, p)).json()["id"]
    view = await get_engine().interactive.expire(uuid.UUID(rid))
    assert view is not None and (view.state, view.payout, view.wagered) == ("SETTLED", 0, 100)
    assert (await balances(p["uid"]))[:2] == (start - 100, 0)
    assert await count("SELECT count(*) FROM game_round_actions WHERE action = 'FOLD' AND auto") == 1
    await consistent()


async def test_una_caida_al_liquidar_se_recupera_sin_duplicar(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client, extra=5_000)
    start = (await balances(p["uid"]))[0]
    rid = (await deal(client, p)).json()["id"]
    repair = break_settlement(monkeypatch)
    with pytest.raises(RuntimeError, match="caida simulada"):
        await act(client, p, rid, "CALL")
    assert (await balances(p["uid"]))[1] == 300  # las dos reservas siguen ahí
    repair()
    body = (await client.get(f"{G}/hands/{rid}")).json()
    assert body["state"] == "SETTLED"
    assert (await balances(p["uid"]))[:2] == (start + body["net"], 0)
    assert (await client.get(f"{G}/hands/{rid}")).json()["payout"] == body["payout"]
    await consistent()


async def test_el_catalogo_ofrece_el_poker_contra_la_casa(client: httpx.AsyncClient) -> None:
    await ready(client)
    items = {i["game_id"]: i for i in (await client.get(G)).json()}
    assert set(items) == {"dados", "blackjack", "ruleta", "baccarat", "casino_holdem", "crash"}
    poker = items["casino_holdem"]
    assert (poker["name"], poker["min_bet"], poker["max_bet"], poker["info"]["call_factor"]) == ("Póker", 100, 5_000, 2)
