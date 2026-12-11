"""H5 · BLACKJACK por la API REAL (motor de producción: registro real, CSPRNG de H3, compromiso D-06; sin sustituir nada).
Partidas completas con decisiones aleatorias, información oculta, manipulación del cliente, repetición, concurrencia,
recuperación y verificación independiente de cada partida con la semilla revelada."""

import asyncio
import importlib.util
import random
import uuid
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text

from app.modules.game_engine.bootstrap import publish_builtin_games
from tests.conftest import player
from tests.wallet_helpers import balances, count, fund, owner_engine, spend, user_id_of

G = "/api/v1/games"
START = "/api/v1/games/blackjack/hands"
BODY = {"variant_id": "bj6_s17_value_split", "bet": 100}
FORBIDDEN_KEYS = {
    "shoe",
    "deck",
    "hole",
    "hole_card",
    "seed",
    "rng_trace",
    "result_digest",
    "spec_hash",
    "idempotency_key",
    "user_id",
}


def hdr(p: dict, key: str | None = None) -> dict[str, str]:  # type: ignore[type-arg]
    return {**p["csrf"], "Idempotency-Key": key or f"k-{uuid.uuid4().hex[:20]}"}


def verifier():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "vb", Path(__file__).resolve().parents[2] / "tools" / "verify_blackjack.py"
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


def keys_of(obj: object) -> set[str]:
    if isinstance(obj, dict):
        return set(obj) | {k for v in obj.values() for k in keys_of(v)}
    if isinstance(obj, list):
        return {k for v in obj for k in keys_of(v)}
    return set()


def assert_no_hidden_info(body: dict) -> None:  # type: ignore[type-arg]
    """Una partida EN CURSO nunca muestra la carta oculta del crupier ni nada de la baraja."""
    assert not keys_of(body) & FORBIDDEN_KEYS, keys_of(body) & FORBIDDEN_KEYS
    if body["phase"] == "player_turn":
        dealer = body["view"]["dealer"]
        assert len(dealer["cards"]) == 1 and dealer["hole_hidden"] is True and "blackjack" not in dealer
        assert body["payout"] is None and body["net"] is None


async def deal(client: httpx.AsyncClient, p: dict, bet: int = 100, key: str | None = None) -> httpx.Response:  # type: ignore[type-arg]
    return await client.post(START, json={**BODY, "bet": bet}, headers=hdr(p, key))


async def act(client: httpx.AsyncClient, p: dict, rid: str, action: str, step: int) -> httpx.Response:  # type: ignore[type-arg]
    return await client.post(f"{G}/hands/{rid}/actions", json={"action": action, "step": step}, headers=p["csrf"])


async def play_out(client: httpx.AsyncClient, p: dict, rng: random.Random, bet: int = 100) -> tuple[dict, list[dict]]:  # type: ignore[type-arg]
    """Reparte y decide al azar entre las acciones que el servidor ofrece, hasta terminar. Devuelve (final, todas las respuestas)."""
    r = await deal(client, p, bet)
    assert r.status_code == 200, r.text
    body, seen = r.json(), []
    seen.append(body)
    assert_no_hidden_info(body)
    while body["phase"] == "player_turn":
        legal = body["legal"]
        assert legal and set(legal) <= {"HIT", "STAND", "DOUBLE", "SPLIT"}
        hand = body["view"]["hands"][body["view"]["active"]]
        choice = (
            "SPLIT"
            if "SPLIT" in legal and rng.random() < 0.6
            else ("DOUBLE" if "DOUBLE" in legal and rng.random() < 0.3 else ("HIT" if hand["total"] < 16 else "STAND"))
        )
        r = await act(client, p, body["id"], choice, body["step"])
        assert r.status_code == 200, (choice, r.text)
        body = r.json()
        seen.append(body)
        assert_no_hidden_info(body)
    assert body["state"] == "SETTLED" and body["phase"] == "finished"
    return body, seen


# ------------------------------------------------------------------------------------------------ catálogo
async def test_el_catalogo_exige_sesion_y_lista_blackjack_publicado(client: httpx.AsyncClient) -> None:
    assert (await client.get(G)).status_code == 401
    p = await player(client)
    assert (await client.get(G)).json() == []
    r = await deal(client, p)
    assert r.status_code == 404 and r.json()["error"]["code"] == "game_unavailable"  # sin publicar: falla cerrado
    assert await publish_builtin_games() == [
        "dados",
        "blackjack",
        "ruleta",
        "baccarat",
        "casino_holdem",
        "crash",
        "futbol_1x2",  # Fase 2: se publica; el catálogo de /games no lo lista (tiene su propia página)
        "futbol_boleto",
        "futbol_boleto",  # versiones 1.0.0 y 1.1.0
    ]
    item = next(i for i in (await client.get(G)).json() if i["game_id"] == "blackjack")
    assert (item["variant_id"], item["min_bet"], item["max_bet"], item["instant"]) == (
        "bj6_s17_value_split",
        100,
        5000,
        False,
    )
    assert item["info"]["decks"] == 6 and item["info"]["dealer"] == "S17" and item["info"]["blackjack_pays"] == "3:2"
    assert item["info"]["bet_step"] == 2 and item["info"]["max_hands"] == 4 and "seed" not in str(item)


# ------------------------------------------------------------------------------------------------ partidas completas
async def test_una_partida_completa_cuadra_con_la_billetera_el_historial_y_las_estadisticas(
    client: httpx.AsyncClient,
) -> None:
    p = await ready(client)
    rng = random.Random(7)
    final, seen = await play_out(client, p, rng, 200)
    w = (await client.get("/api/v1/wallet")).json()
    net_all = (await client.get(f"{G}/blackjack/stats")).json()["net"]  # incluye las manos que terminaron al repartir
    assert w["available"] + w["surplus"] == 10_000 + net_all and w["reserved"] == 0 and final["net"] is not None
    assert final["wagered"] >= 200 and final["net"] == final["payout"] - final["wagered"]
    v = final["view"]
    assert (
        sum(h["payout"] for h in v["hands"]) == final["payout"]
        and sum(h["stake"] for h in v["hands"]) == final["wagered"]
    )
    assert final["fairness"]["nonce"] == 0 and len(final["fairness"]["commitment"]) == 64
    hist = (await client.get(f"{G}/rounds", params={"game_id": "blackjack"})).json()["items"]
    assert (
        [h["id"] for h in hist] == [final["id"]]
        and hist[0]["wagered"] == final["wagered"]
        and hist[0]["result"]["hands"] == v["hands"]
    )
    st = (await client.get(f"{G}/blackjack/stats")).json()
    assert (
        st["played"] == 1
        and st["total_bet"] == final["wagered"]
        and st["net"] == final["net"] == st["total_paid"] - st["total_bet"]
    )
    types = [t["type"] for t in (await client.get("/api/v1/wallet/transactions", params={"limit": 50})).json()["items"]]
    assert types.count("bet_place") == types.count("bet_settle") >= 1 and "refund" not in types
    again = await client.get(f"{G}/hands/{final['id']}")
    assert again.json()["view"] == v and again.json()["payout"] == final["payout"]


async def test_treinta_partidas_aleatorias_y_cada_una_se_verifica_con_la_semilla_revelada(
    client: httpx.AsyncClient,
) -> None:
    p = await ready(client, 40_000)
    rng = random.Random(1234)
    finals = []
    for _ in range(30):
        final, _seen = await play_out(client, p, rng, rng.choice([100, 150, 400]))
        finals.append(final)
    assert [f["fairness"]["nonce"] for f in finals] == list(range(30)) and len(
        {f["fairness"]["commitment"] for f in finals}
    ) == 1
    commit = finals[0]["fairness"]["commitment"]
    w = (await client.get("/api/v1/wallet")).json()
    assert w["available"] + w["surplus"] == 50_000 + sum(f["net"] for f in finals) and w["reserved"] == 0
    before = (await client.get(f"{G}/fairness/rounds/{finals[0]['id']}")).json()
    assert before["status"] == "committed" and before["seed"] is None and before["rng_trace"] is None
    rot = (await client.post(f"{G}/fairness/rotate", headers=p["csrf"])).json()
    tool = verifier()
    kinds = set()
    for f in finals:
        proof = (await client.get(f"{G}/fairness/rounds/{f['id']}")).json()
        assert (
            proof["status"] == "revealed"
            and proof["seed"] == rot["revealed"]["revealed_seed"]
            and proof["commitment"] == commit
        )
        assert (
            len(proof["rng_trace"]) == 311
            and proof["actions"] == f["view"]["actions"]
            and proof["wagered"] == f["wagered"]
        )
        assert tool.verify(proof) == [], (
            f["view"]["actions"],
            tool.verify(proof),
        )  # barajado, cartas, manos y pagos reproducidos
        kinds |= {h["outcome"] for h in f["view"]["hands"]} | set(f["view"]["actions"])
    assert {"win", "lose"} <= kinds  # el azar real produjo varios resultados distintos
    st = (await client.get(f"{G}/blackjack/stats")).json()
    assert st["played"] == 30 and st["wins"] + st["losses"] + st["pushes"] == 30
    assert st["net"] == sum(f["net"] for f in finals) and st["total_bet"] == sum(f["wagered"] for f in finals)


# ------------------------------------------------------------------------------------------------ seguridad: el cliente solo envía decisiones
BAD_DEALS = [
    {**BODY, "bet": 99}, {**BODY, "bet": 5002}, {**BODY, "bet": 101}, {**BODY, "bet": 0}, {**BODY, "bet": -100}, {**BODY, "bet": 100.5},
    {**BODY, "bet": "100"}, {**BODY, "bet": True}, {**BODY, "bet": None}, {**BODY, "bet": 10**15}, {**BODY, "variant_id": "otra"},
    {**BODY, "variant_id": "x"}, {**BODY, "variant_id": "A;DROP"}, {"bet": 100}, {}, [], "texto",
    {**BODY, "cards": ["AS", "KH"]}, {**BODY, "shoe": [0] * 312}, {**BODY, "dealer": ["TS", "TD"]}, {**BODY, "result": "blackjack"},
    {**BODY, "payout": 10**9}, {**BODY, "seed": "00" * 32}, {**BODY, "nonce": 0}, {**BODY, "user_id": str(uuid.uuid4())},
    {**BODY, "state": "SETTLED"}, {**BODY, "params": {"decks": 1}}, {**BODY, "hands": 4}, {**BODY, "blackjack_pays": "2:1"},
]  # fmt: skip


@pytest.mark.parametrize("body", BAD_DEALS)
async def test_repartir_con_datos_invalidos_o_manipulados_se_rechaza_sin_efectos(
    client: httpx.AsyncClient, body: object
) -> None:
    p = await ready(client)
    r = await client.post(START, json=body, headers=hdr(p))
    assert r.status_code in ((404, 422) if isinstance(body, dict) and body.get("variant_id") == "otra" else (422,)), (
        body,
        r.status_code,
        r.text,
    )
    assert await count("SELECT count(*) FROM game_rounds") == 0 and (await balances(p["uid"]))[:3] == (10_000, 0, 0)


BAD_ACTIONS = [
    {"action": "SURRENDER", "step": 0}, {"action": "INSURANCE", "step": 0}, {"action": "hit", "step": 0}, {"action": "", "step": 0},
    {"action": "HIT", "step": -1}, {"action": "HIT", "step": 10**6}, {"action": "HIT", "step": "0"}, {"action": "HIT", "step": 0.5},
    {"action": "HIT", "step": True}, {"action": "HIT"}, {"step": 0}, {}, [], "HIT", {"action": ["HIT"], "step": 0},
    {"action": "HIT", "step": 0, "card": "AS"}, {"action": "HIT", "step": 0, "result": "win"}, {"action": "STAND", "step": 0, "payout": 99},
    {"action": "HIT", "step": 0, "hand": 3}, {"action": "DOUBLE", "step": 0, "bet": 1}, {"action": "SPLIT", "step": 0, "seed": "00"},
]  # fmt: skip


@pytest.mark.parametrize("body", BAD_ACTIONS)
async def test_decisiones_invalidas_o_manipuladas_se_rechazan_y_la_partida_no_cambia(
    client: httpx.AsyncClient, body: object
) -> None:
    p = await ready(client)
    rid = None
    for i in range(30):  # una mano que no termine al repartir
        r = await deal(client, p, 100, f"deal-open-{i}-{uuid.uuid4().hex[:8]}")
        b = r.json()
        if b["phase"] == "player_turn":
            rid = b["id"]
            break
    assert rid is not None
    r = await client.post(f"{G}/hands/{rid}/actions", json=body, headers=p["csrf"])
    assert r.status_code == 422, (body, r.status_code, r.text)
    now = (await client.get(f"{G}/hands/{rid}")).json()
    assert (
        now["step"] == 0 and now["state"] == "RESERVED" and await count("SELECT count(*) FROM game_round_actions") == 0
    )


async def _open_hand(client: httpx.AsyncClient, p: dict) -> dict:  # type: ignore[type-arg]
    for i in range(40):
        r = await deal(client, p, 100, f"open-{i}-{uuid.uuid4().hex[:8]}")
        assert r.status_code == 200, r.text
        b = r.json()
        if b["phase"] == "player_turn":
            return b  # type: ignore[no-any-return]
    raise AssertionError("no se pudo abrir una mano")


async def test_acciones_ilegales_fuera_de_turno_o_saltandose_pasos(client: httpx.AsyncClient) -> None:
    p = await ready(client, 20_000)
    b = await _open_hand(client, p)
    rid = b["id"]
    hit = await act(client, p, rid, "HIT", 0)
    assert hit.status_code == 200
    h = hit.json()
    if h["phase"] == "player_turn":
        assert "DOUBLE" not in h["legal"] and "SPLIT" not in h["legal"]  # con tres cartas no se dobla ni se divide
        for bad in ("DOUBLE", "SPLIT"):
            r = await act(client, p, rid, bad, h["step"])
            assert r.status_code == 422 and r.json()["error"]["code"] == "illegal_action"
        assert (await act(client, p, rid, "HIT", 7)).json()["error"]["code"] == "step_mismatch"
        assert (await act(client, p, rid, "STAND", 0)).json()["error"][
            "code"
        ] == "action_conflict"  # el paso 0 ya fue HIT
        again = await act(client, p, rid, "HIT", 0)  # repetición exacta: mismo estado, sin pedir otra carta
        assert (
            again.status_code == 200
            and again.json()["replayed"] is True
            and again.json()["view"]["hands"] == h["view"]["hands"]
        )
    end = (
        await act(client, p, rid, "STAND", (await client.get(f"{G}/hands/{rid}")).json()["step"])
        if h["phase"] == "player_turn"
        else None
    )
    last = (await client.get(f"{G}/hands/{rid}")).json()
    assert last["state"] == "SETTLED"
    for action, step, code in (("HIT", last["step"], "round_finished"), ("STAND", 99, "round_finished")):
        r = await act(client, p, rid, action, step)
        assert r.status_code == 409 and r.json()["error"]["code"] == code
    assert end is None or end.status_code == 200


async def test_solo_una_partida_abierta_y_repartir_es_idempotente(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    b = await _open_hand(client, p)
    r = await deal(client, p, 100)
    assert (
        r.status_code == 409
        and r.json()["error"]["code"] == "open_round_exists"
        and r.json()["error"]["round_id"] == b["id"]
    )
    # la misma clave devuelve la MISMA partida; con otra apuesta es un conflicto
    key = f"open-key-{uuid.uuid4().hex[:8]}"
    await act(client, p, b["id"], "STAND", 0)
    first = (await deal(client, p, 100, key)).json()
    again = (await deal(client, p, 100, key)).json()
    assert again["id"] == first["id"] and again["replayed"] is True
    conflict = await deal(client, p, 200, key)
    assert conflict.status_code == 422 and conflict.json()["error"]["code"] == "idempotency_conflict"


async def test_saldo_insuficiente_y_apuestas_fuera_de_limites(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    await spend(p["uid"], 9_950)  # quedan 50
    r = await deal(client, p, 100)
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_funds"
    assert await count("SELECT count(*) FROM game_rounds") == 0 and (await balances(p["uid"]))[:3] == (50, 0, 0)


async def test_sin_saldo_para_doblar_o_dividir_la_interfaz_no_lo_ofrece_y_el_servidor_lo_rechaza(
    client: httpx.AsyncClient,
) -> None:
    p = await ready(client)
    for attempt in range(40):
        avail = (await balances(p["uid"]))[
            0
        ]  # se deja EXACTAMENTE 150: tras apostar 100 quedan 50 (no alcanza para otra apuesta)
        if avail > 150:
            await spend(p["uid"], avail - 150)
        elif avail < 150:
            await fund(p["uid"], 150 - avail)
        r = await deal(client, p, 100, f"poor-{attempt}-{uuid.uuid4().hex[:8]}")
        assert r.status_code == 200, r.text
        b = r.json()
        if b["phase"] == "player_turn":
            break
    else:
        raise AssertionError("no se pudo abrir una mano")
    assert (await balances(p["uid"]))[:3] == (50, 100, 0)
    assert "DOUBLE" not in b["legal"] and "SPLIT" not in b["legal"] and "HIT" in b["legal"]
    r = await act(client, p, b["id"], "DOUBLE", 0)
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_funds"
    now = (await client.get(f"{G}/hands/{b['id']}")).json()
    assert now["step"] == 0 and now["state"] == "RESERVED" and (await balances(p["uid"]))[:3] == (50, 100, 0)
    assert (await act(client, p, b["id"], "STAND", 0)).status_code == 200  # la partida sigue y se puede terminar


# ------------------------------------------------------------------------------------------------ acceso
async def test_sin_sesion_sin_csrf_y_con_origen_ajeno(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    assert (await client.post(START, json=BODY, headers={"Idempotency-Key": "clave-anonima-01"})).status_code == 401
    assert (await client.get(f"{G}/blackjack/hands/active")).status_code == 401
    assert (await client.get(f"{G}/hands/{uuid.uuid4()}")).status_code == 401
    assert (await client.post(f"{G}/hands/{uuid.uuid4()}/actions", json={"action": "HIT", "step": 0})).status_code in (
        401,
        403,
    )
    p = await ready(client)
    k = {"Idempotency-Key": "clave-sin-csrf-0001"}
    assert (await client.post(START, json=BODY, headers=k)).status_code == 403
    assert (await client.post(START, json=BODY, headers={**k, "X-CSRF-Token": "falso"})).status_code == 403
    async with make_client() as ajeno:
        ajeno.cookies = client.cookies
        assert (
            await ajeno.post(START, json=BODY, headers={**k, **p["csrf"], "Origin": "https://evil.example"})
        ).status_code == 403
    assert (await client.post(START, json=BODY, headers=p["csrf"])).json()["error"][
        "code"
    ] == "idempotency_key_required"
    assert (
        await client.post(
            f"{G}/hands/{uuid.uuid4()}/actions", json={"action": "HIT", "step": 0}, headers={"X-CSRF-Token": "falso"}
        )
    ).status_code == 403
    assert await count("SELECT count(*) FROM game_rounds") == 0
    assert (await client.get("/api/v1/admin/users")).status_code in (401, 403)


async def test_bola_partidas_ajenas_son_inexistentes(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    a = await ready(client)
    b = await _open_hand(client, a)
    async with make_client() as other:
        o = await player(other)
        for r in (
            await other.get(f"{G}/hands/{b['id']}"),
            await act(other, o, b["id"], "STAND", 0),
            await other.get(f"{G}/fairness/rounds/{b['id']}"),
        ):
            ghost = await other.get(f"{G}/hands/{uuid.uuid4()}")
            assert (
                r.status_code == ghost.status_code == 404 and r.json()["error"]["code"] == ghost.json()["error"]["code"]
            )
        assert (await other.get(f"{G}/blackjack/hands/active")).json() == {"round": None}
        assert (await other.get(f"{G}/rounds", params={"game_id": "blackjack"})).json()["items"] == []
        assert (await other.get(f"{G}/blackjack/stats")).json()["played"] == 0
    assert (await client.get(f"{G}/hands/{b['id']}")).json()["state"] == "RESERVED"  # la partida de A sigue intacta


# ------------------------------------------------------------------------------------------------ repetición y concurrencia
async def test_doble_clic_repartir_seis_veces_es_una_sola_partida(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    h = hdr(p)
    out = await asyncio.gather(*[client.post(START, json=BODY, headers=h) for _ in range(6)])
    assert all(o.status_code == 200 for o in out), [o.text for o in out if o.status_code != 200]
    assert len({o.json()["id"] for o in out}) == 1
    assert (
        await count("SELECT count(*) FROM game_rounds") == 1
        and await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 1
    )


async def test_doble_clic_en_una_decision_se_aplica_una_sola_vez(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    b = await _open_hand(client, p)
    out = await asyncio.gather(*[act(client, p, b["id"], "STAND", 0) for _ in range(8)])
    assert all(o.status_code == 200 for o in out), [o.text for o in out if o.status_code != 200]
    assert {o.json()["state"] for o in out} == {"SETTLED"} and len({o.json()["payout"] for o in out}) == 1
    assert (
        await count("SELECT count(*) FROM game_round_actions WHERE round_id = :r", r=b["id"]) == 1
        and await count(
            "SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle' AND reservation_id = :r", r=b["id"]
        )
        == 1
    )


async def test_repartos_distintos_simultaneos_dejan_una_sola_partida_abierta(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    out = await asyncio.gather(*[deal(client, p, 100) for _ in range(6)])
    ok = [o for o in out if o.status_code == 200]
    assert len(ok) == 1 and all(
        o.status_code == 409 and o.json()["error"]["code"] == "open_round_exists" for o in out if o.status_code != 200
    )
    assert await count("SELECT count(*) FROM game_rounds WHERE state IN ('RESERVED','RUNNING')") <= 1


# ------------------------------------------------------------------------------------------------ recuperación y abandono
async def test_recuperar_la_partida_abierta_desde_otro_cliente(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    p = await ready(client)
    b = await _open_hand(client, p)
    r = await act(client, p, b["id"], "HIT", 0)
    cur = r.json()
    async with make_client() as fresh:  # «cerré el navegador y volví»: otro cliente con la misma sesión
        fresh.cookies = client.cookies
        back = (await fresh.get(f"{G}/blackjack/hands/active")).json()["round"]
        if cur["phase"] == "player_turn":
            assert (
                back is not None
                and back["id"] == b["id"]
                and back["step"] == cur["step"]
                and back["view"] == cur["view"]
            )
            assert_no_hidden_info(back)
            assert back["legal"] == cur["legal"] and back["bet"] == 100
        else:
            assert back is None
    w = (await client.get("/api/v1/wallet")).json()
    net_all = (await client.get(f"{G}/blackjack/stats")).json()[
        "net"
    ]  # rondas ya terminadas (incluye las que acabaron al repartir)
    open_stake = 100 if cur["phase"] == "player_turn" else 0
    assert w["reserved"] == open_stake and w["available"] + w["reserved"] + w["surplus"] == 10_000 + net_all


async def test_el_abandono_se_juega_por_el_jugador_y_nunca_se_reembolsa(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    b = await _open_hand(client, p)
    own = owner_engine()
    try:
        async with own.begin() as conn:  # «pasaron 20 minutos»: se retrasa la ronda (solo en la base de PRUEBAS)
            await conn.execute(text("ALTER TABLE game_rounds DISABLE TRIGGER USER"))
            await conn.execute(
                text("UPDATE game_rounds SET created_at = created_at - interval '20 minutes' WHERE id = :r"),
                {"r": b["id"]},
            )
            await conn.execute(text("ALTER TABLE game_rounds ENABLE TRIGGER USER"))
    finally:
        await own.dispose()
    back = (await client.get(f"{G}/blackjack/hands/active")).json()
    assert back == {"round": None}  # se jugó por él (se plantó) y se liquidó
    final = (await client.get(f"{G}/hands/{b['id']}")).json()
    assert final["state"] == "SETTLED" and final["view"]["actions"] == ["STAND"]
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'refund'") == 0
    assert await count("SELECT count(*) FROM game_round_actions WHERE auto") == 1
    w = (await client.get("/api/v1/wallet")).json()
    net_all = (await client.get(f"{G}/blackjack/stats")).json()["net"]  # incluye las manos que terminaron al repartir
    assert w["available"] + w["surplus"] == 10_000 + net_all and w["reserved"] == 0 and final["net"] is not None


async def test_no_se_revela_la_semilla_con_una_partida_abierta(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    b = await _open_hand(client, p)
    r = await client.post(f"{G}/fairness/rotate", headers=p["csrf"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "seed_has_open_rounds"
    await act(client, p, b["id"], "STAND", 0)
    assert (await client.post(f"{G}/fairness/rotate", headers=p["csrf"])).status_code == 200


# ------------------------------------------------------------------------------------------------ H7: versionado
async def test_la_variante_antigua_ya_no_admite_apuestas_y_el_historial_dice_la_version(
    client: httpx.AsyncClient,
) -> None:
    p = await ready(client)
    r = await client.post(START, json={"variant_id": "bj6_s17", "bet": 100}, headers=hdr(p))
    assert r.status_code == 404 and r.json()["error"]["code"] == "game_unavailable", r.text
    assert await count("SELECT count(*) FROM game_rounds") == 0
    assert (await client.get("/api/v1/wallet")).json()["available"] == 10_000
    final, _ = await play_out(client, p, random.Random(5))
    assert final["variant_id"] == "bj6_s17_value_split" and final["rules_version"] == "2.0.0"
    assert final["view"]["variant"] == "bj6_s17_value_split"
    row = (await client.get(f"{G}/rounds", params={"game_id": "blackjack"})).json()["items"][0]
    assert (row["variant_id"], row["rules_version"]) == ("bj6_s17_value_split", "2.0.0")
    assert (await client.post(f"{G}/fairness/rotate", headers=p["csrf"])).status_code == 200
    proof = (await client.get(f"{G}/fairness/rounds/{final['id']}")).json()
    tool = verifier()
    assert proof["variant_id"] == "bj6_s17_value_split" and tool.verify(proof) == []
    assert tool.verify({**proof, "variant_id": "bj6_s17"})  # la transcripción dice otra variante
    assert tool.verify({**proof, "variant_id": "otra"}) == ["variante de Blackjack desconocida en la prueba"]
