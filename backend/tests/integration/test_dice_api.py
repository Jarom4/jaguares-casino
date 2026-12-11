"""H4 · DADOS por la API REAL (motor de producción: registro real, CSPRNG y compromiso D-06; sin sustituir nada):
catálogo, apuesta, respuesta, historial, estadísticas, billetera, seguridad (BOLA, manipulación, repetición, concurrencia)."""

import asyncio
import uuid

import httpx
import pytest

from app.modules.game_engine.bootstrap import publish_builtin_games
from app.modules.game_engine.fairness import verify_proof
from app.modules.games.dice.game import DiceParams, gross_payout
from tests.conftest import player
from tests.wallet_helpers import balances, count, spend, user_id_of

G = "/api/v1/games"
URL = f"{G}/dados/rounds"
SEVEN = {"variant_id": "suma_2d6", "bet": 100, "params": {"mode": "exact", "value": 7}}
FORBIDDEN = (
    "result_digest",
    "spec_hash",
    "idempotency_key",
    "request_fingerprint",
    "user_id",
    "Traceback",
    "asyncpg",
    "sqlalchemy",
)


def hdr(p: dict, key: str | None = None) -> dict[str, str]:  # type: ignore[type-arg]
    return {**p["csrf"], "Idempotency-Key": key or f"k-{uuid.uuid4().hex[:20]}"}


async def ready(client: httpx.AsyncClient) -> dict:  # type: ignore[type-arg]
    """Publica el juego de producción (como el arranque) e inicia sesión con un jugador con el saldo inicial de 10.000."""
    assert await publish_builtin_games() == [
        "dados",
        "blackjack",
        "ruleta",
        "baccarat",
        "casino_holdem",
        "crash",
        "futbol_1x2",
        "futbol_boleto",
        "futbol_boleto",  # versiones 1.0.0 y 1.1.0
    ]
    p = await player(client)
    p["uid"] = await user_id_of(p["email"])
    return p


async def wallet_available(client: httpx.AsyncClient) -> int:
    r = await client.get("/api/v1/wallet")
    assert r.status_code == 200
    return int(r.json()["available"])


# ------------------------------------------------------------------------------------------------ catálogo
async def test_el_catalogo_exige_sesion_y_solo_lista_dados_publicado(client: httpx.AsyncClient) -> None:
    assert (await client.get(G)).status_code == 401
    p = await player(client)
    assert (await client.get(G)).json() == []  # aún no publicado: no se ofrece (falla cerrado)
    r = await client.post(URL, json=SEVEN, headers=hdr(p))
    assert r.status_code == 404 and r.json()["error"]["code"] == "game_unavailable"
    assert await count("SELECT count(*) FROM game_rounds") == 0
    assert await publish_builtin_games() == [
        "dados",
        "blackjack",
        "ruleta",
        "baccarat",
        "casino_holdem",
        "crash",
        "futbol_1x2",
        "futbol_boleto",
        "futbol_boleto",  # versiones 1.0.0 y 1.1.0
    ]
    cat = (await client.get(G)).json()
    assert [i["game_id"] for i in cat] == [
        "dados",
        "blackjack",
        "ruleta",
        "baccarat",
        "casino_holdem",
        "crash",
    ]  # H7: los juegos reales
    cat = [i for i in cat if i["game_id"] == "dados"]
    item = cat[0]
    assert (item["variant_id"], item["min_bet"], item["max_bet"], item["instant"]) == ("suma_2d6", 100, 5000, True)
    assert (item["game_version"], item["rules_version"], item["paytable_version"]) == ("1.0.0", "1.0.0", "1.0.0")
    assert item["info"]["multiplier_cents"]["6"] == 582 and item["info"]["ways"]["7"] == 6
    assert item["info"]["modes"] == ["exact", "range", "over", "under"] and "seed" not in str(item)


async def test_publicar_dos_veces_es_idempotente(client: httpx.AsyncClient) -> None:
    await publish_builtin_games()
    await publish_builtin_games()
    assert await count("SELECT count(*) FROM game_versions WHERE game_id = 'dados'") == 1
    assert await count("SELECT count(*) FROM game_catalog WHERE game_id = 'dados' AND enabled AND NOT test_only") == 1


# ------------------------------------------------------------------------------------------------ jugar
async def test_una_tirada_completa_de_punta_a_punta(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    start = await wallet_available(client)
    assert start == 10_000
    r = await client.post(URL, json=SEVEN, headers=hdr(p))
    assert r.status_code == 200, r.text
    body = r.json()
    a, b = body["result"]["dice"]
    assert 1 <= a <= 6 and 1 <= b <= 6 and body["result"]["sum"] == a + b and body["state"] == "SETTLED"
    won = a + b == 7
    assert body["outcome"] == ("win" if won else "lose") and body["bet"] == 100
    assert body["payout"] == (gross_payout(100, 6) if won else 0) == (582 if won else 0)
    assert body["net"] == body["payout"] - 100 and body["params"] == {
        "mode": "exact",
        "value": 7,
        "low": None,
        "high": None,
    }
    assert (
        body["fairness"]["nonce"] == 0
        and len(body["fairness"]["commitment"]) == 64
        and body["fairness"]["seed_revealed"] is False
    )
    for word in FORBIDDEN:
        assert word not in r.text, word
    assert await wallet_available(client) == start - 100 + body["payout"]  # la billetera ve exactamente lo mismo
    types = [t["type"] for t in (await client.get("/api/v1/wallet/transactions")).json()["items"]]
    assert "bet_place" in types and "bet_settle" in types  # movimientos reales en el ledger
    hist = (await client.get(f"{G}/rounds", params={"game_id": "dados"})).json()["items"]
    assert [h["id"] for h in hist] == [body["id"]] and hist[0]["result"]["dice"] == [a, b]


async def test_las_cuatro_modalidades_por_la_api(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    selections = [
        {"mode": "exact", "value": 8}, {"mode": "range", "low": 5, "high": 9},
        {"mode": "over", "value": 7}, {"mode": "under", "value": 6},
    ]  # fmt: skip
    start = await wallet_available(client)
    total_net = 0
    for sel in selections:
        r = await client.post(URL, json={**SEVEN, "bet": 200, "params": sel}, headers=hdr(p))
        assert r.status_code == 200, (sel, r.text)
        out = r.json()
        dp = DiceParams(**sel)
        a, b = out["result"]["dice"]
        assert (out["outcome"] == "win") == ((a + b) in dp.sums)
        assert out["payout"] == (gross_payout(200, dp.favorable) if out["outcome"] == "win" else 0)
        total_net += out["net"]
    assert await wallet_available(client) == start + total_net
    st = (await client.get(f"{G}/dados/stats")).json()
    assert st["played"] == 4 and st["total_bet"] == 800 and st["net"] == total_net == st["total_paid"] - 800
    assert st["wins"] + st["losses"] == 4 and st["not_played"] == 0


async def test_estadisticas_e_historial_salen_de_las_rondas_reales(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    assert (await client.get(f"{G}/dados/stats")).json() == {
        "played": 0, "wins": 0, "losses": 0, "total_bet": 0, "total_paid": 0, "total_lost": 0, "net": 0, "not_played": 0, "pushes": 0,
    }  # fmt: skip
    outs = [(await client.post(URL, json={**SEVEN, "bet": 100 + i * 50}, headers=hdr(p))).json() for i in range(7)]
    st = (await client.get(f"{G}/dados/stats")).json()
    assert st["played"] == 7 and st["wins"] == sum(o["outcome"] == "win" for o in outs)
    assert st["total_bet"] == sum(o["bet"] for o in outs) and st["total_paid"] == sum(o["payout"] for o in outs)
    assert st["total_lost"] == sum(o["bet"] for o in outs if o["outcome"] == "lose")
    assert st["net"] == sum(o["net"] for o in outs)
    page1 = (await client.get(f"{G}/rounds", params={"game_id": "dados", "limit": 3})).json()
    page2 = (
        await client.get(f"{G}/rounds", params={"game_id": "dados", "limit": 10, "before": page1["next_before"]})
    ).json()
    assert [i["id"] for i in page1["items"] + page2["items"]] == [o["id"] for o in outs][::-1]
    assert (await client.get(f"{G}/rounds", params={"game_id": "otro_juego"})).json()["items"] == []
    for bad in ("DADOS", "d", "a;b", "x" * 40):
        assert (await client.get(f"{G}/rounds", params={"game_id": bad})).status_code == 422


# ------------------------------------------------------------------------------------------------ validación y manipulación
BAD_BODIES = [
    {**SEVEN, "bet": 99}, {**SEVEN, "bet": 5001}, {**SEVEN, "bet": 0}, {**SEVEN, "bet": -100}, {**SEVEN, "bet": 100.5},
    {**SEVEN, "bet": "100"}, {**SEVEN, "bet": True}, {**SEVEN, "bet": None}, {**SEVEN, "bet": 10**15},
    {**SEVEN, "params": {"mode": "exact", "value": 1}}, {**SEVEN, "params": {"mode": "exact", "value": 13}},
    {**SEVEN, "params": {"mode": "exact"}}, {**SEVEN, "params": {"mode": "exact", "value": 7, "low": 2, "high": 5}},
    {**SEVEN, "params": {"mode": "range", "low": 5, "high": 5}}, {**SEVEN, "params": {"mode": "range", "low": 9, "high": 4}},
    {**SEVEN, "params": {"mode": "range", "low": 2, "high": 12}}, {**SEVEN, "params": {"mode": "range", "low": 3, "high": 12}},
    {**SEVEN, "params": {"mode": "over", "value": 2}}, {**SEVEN, "params": {"mode": "under", "value": 12}},
    {**SEVEN, "params": {"mode": "exact", "value": "7"}}, {**SEVEN, "params": {"mode": "exact", "value": 7.0}},
    {**SEVEN, "params": {"mode": "pares", "value": 7}}, {**SEVEN, "params": {}}, {**SEVEN, "params": []},
    {**SEVEN, "params": {"mode": "exact", "value": 7, "multiplier": 99}}, {**SEVEN, "params": {"mode": "exact", "value": 7, "seed": 1}},
    {**SEVEN, "variant_id": "otra_variante"}, {**SEVEN, "variant_id": "x"}, {**SEVEN, "variant_id": "A;DROP"},
    {**SEVEN, "result": [6, 6]}, {**SEVEN, "dice": [1, 1]}, {**SEVEN, "payout": 10**9}, {**SEVEN, "multiplier": 100},
    {**SEVEN, "seed": "00" * 32}, {**SEVEN, "user_id": str(uuid.uuid4())}, {**SEVEN, "state": "SETTLED"}, {**SEVEN, "net": 5},
    {"bet": 100}, {}, [], "texto",
]  # fmt: skip


@pytest.mark.parametrize("body", BAD_BODIES)
async def test_todo_lo_invalido_o_manipulado_se_rechaza_sin_efectos(client: httpx.AsyncClient, body: object) -> None:
    p = await ready(client)
    r = await client.post(URL, json=body, headers=hdr(p))
    assert r.status_code in (404, 422), (body, r.status_code, r.text)
    for word in (
        w for w in FORBIDDEN if w != "user_id"
    ):  # (el nombre del campo enviado se devuelve: no es un dato interno)
        assert word not in r.text
    assert await count("SELECT count(*) FROM game_rounds") == 0 and await wallet_available(client) == 10_000


async def test_juego_desconocido_y_ruta_invalida(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    r = await client.post(f"{G}/ruleta/rounds", json=SEVEN, headers=hdr(p))
    assert r.status_code == 404 and r.json()["error"]["code"] == "game_unavailable"
    for bad in ("DADOS", "d", "dados;x", "../dados"):
        assert (await client.post(f"{G}/{bad}/rounds", json=SEVEN, headers=hdr(p))).status_code in (404, 422)
    assert await count("SELECT count(*) FROM game_rounds") == 0


async def test_acceso_sin_sesion_sin_csrf_y_con_origen_ajeno(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    anon = await client.post(URL, json=SEVEN, headers={"Idempotency-Key": "clave-anonima-01"})
    assert anon.status_code == 401
    p = await ready(client)
    k = {"Idempotency-Key": "clave-sin-csrf-0001"}
    assert (await client.post(URL, json=SEVEN, headers=k)).status_code == 403
    assert (await client.post(URL, json=SEVEN, headers={**k, "X-CSRF-Token": "falso"})).status_code == 403
    async with make_client() as ajeno:
        ajeno.cookies = client.cookies
        assert (
            await ajeno.post(URL, json=SEVEN, headers={**k, **p["csrf"], "Origin": "https://evil.example"})
        ).status_code == 403
    r = await client.post(URL, json=SEVEN, headers=p["csrf"])  # sin clave de idempotencia
    assert r.status_code == 400 and r.json()["error"]["code"] == "idempotency_key_required"
    assert await count("SELECT count(*) FROM game_rounds") == 0


async def test_un_jugador_no_accede_a_la_administracion(client: httpx.AsyncClient) -> None:
    await ready(client)
    for path in ("/api/v1/admin/users", "/api/v1/admin/audit/verify"):
        assert (await client.get(path)).status_code in (401, 403, 404, 405)


async def test_bola_las_rondas_ajenas_son_inexistentes(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    a = await ready(client)
    rid = (await client.post(URL, json=SEVEN, headers=hdr(a))).json()["id"]
    async with make_client() as other:
        b = await player(other)
        for path in (f"{G}/rounds/{rid}", f"{G}/fairness/rounds/{rid}"):
            r = await other.get(path)
            ghost = await other.get(path.replace(rid, str(uuid.uuid4())))
            assert (
                r.status_code == ghost.status_code == 404 and r.json()["error"]["code"] == ghost.json()["error"]["code"]
            )
        assert (await other.get(f"{G}/rounds", params={"game_id": "dados"})).json()["items"] == []
        assert (await other.get(f"{G}/dados/stats")).json()["played"] == 0
        # ni siquiera reutilizando la misma clave de idempotencia se alcanza la ronda de otro jugador
        k = f"k-{uuid.uuid4().hex[:20]}"
        mine = (await client.post(URL, json=SEVEN, headers=hdr(a, k))).json()
        theirs = (await other.post(URL, json=SEVEN, headers=hdr(b, k))).json()
        assert mine["id"] != theirs["id"]


async def test_saldo_insuficiente_y_limites_de_saldo(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    await spend(p["uid"], 9_950)  # quedan 50
    r = await client.post(URL, json=SEVEN, headers=hdr(p))
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_funds"
    assert await count("SELECT count(*) FROM game_rounds") == 0 and (await balances(p["uid"]))[:3] == (50, 0, 0)


# ------------------------------------------------------------------------------------------------ repeticiones y concurrencia
async def test_repetir_la_solicitud_devuelve_la_misma_ronda_y_cambiarla_se_rechaza(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    h = hdr(p)
    first = (await client.post(URL, json=SEVEN, headers=h)).json()
    again = (await client.post(URL, json=SEVEN, headers=h)).json()
    assert (
        again["id"] == first["id"]
        and again["replayed"] is True
        and again["result"] == first["result"]
        and again["payout"] == first["payout"]
    )
    changed = await client.post(URL, json={**SEVEN, "bet": 200}, headers=h)
    assert changed.status_code == 422 and changed.json()["error"]["code"] == "idempotency_conflict"
    other_sel = await client.post(URL, json={**SEVEN, "params": {"mode": "exact", "value": 8}}, headers=h)
    assert other_sel.status_code == 422
    assert await count("SELECT count(*) FROM game_rounds") == 1
    assert await wallet_available(client) == 10_000 - 100 + first["payout"]


async def test_doble_clic_ocho_solicitudes_simultaneas_son_una_sola_apuesta(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    h = hdr(p)
    out = await asyncio.gather(*[client.post(URL, json=SEVEN, headers=h) for _ in range(8)])
    assert all(o.status_code == 200 for o in out), [o.text for o in out if o.status_code != 200]
    ids = {o.json()["id"] for o in out}
    assert len(ids) == 1 and len({o.json()["payout"] for o in out}) == 1
    assert await count("SELECT count(*) FROM game_rounds") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1


async def test_apuestas_distintas_simultaneas_con_poco_saldo(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    await spend(p["uid"], 9_000)  # 1.000 créditos
    out = await asyncio.gather(*[client.post(URL, json=SEVEN, headers=hdr(p)) for _ in range(14)])
    ok = [o.json() for o in out if o.status_code == 200]
    bad = [o for o in out if o.status_code != 200]
    assert all(o.status_code == 409 and o.json()["error"]["code"] == "insufficient_funds" for o in bad), [
        o.text for o in bad
    ]
    avail, reserved, surplus, _ = await balances(p["uid"])
    assert min(avail, reserved, surplus) >= 0 and reserved == 0
    assert avail + surplus == 1000 - 100 * len(ok) + sum(o["payout"] for o in ok)  # conservación exacta
    assert await count("SELECT count(*) FROM game_rounds WHERE state NOT IN ('SETTLED')") == 0


# ------------------------------------------------------------------------------------------------ verificación D-06
async def test_las_rondas_de_dados_se_verifican_con_el_compromiso(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    commit = (await client.post(f"{G}/fairness/commit", headers=p["csrf"])).json()
    rounds = [(await client.post(URL, json=SEVEN, headers=hdr(p))).json() for _ in range(3)]
    assert {r["fairness"]["commitment"] for r in rounds} == {
        commit["commitment"]
    }  # el compromiso que ya tenía el jugador
    pending = (await client.get(f"{G}/fairness/rounds/{rounds[0]['id']}")).json()
    assert pending["status"] == "committed" and pending["seed"] is None
    rot = (await client.post(f"{G}/fairness/rotate", headers=p["csrf"])).json()
    for r in rounds:
        proof = (await client.get(f"{G}/fairness/rounds/{r['id']}")).json()
        assert proof["status"] == "revealed" and proof["seed"] == rot["revealed"]["revealed_seed"]
        assert verify_proof(proof) == []
        assert [proof["rng_trace"][0][1] + 1, proof["rng_trace"][1][1] + 1] == r["result"][
            "dice"
        ]  # los dados que se mostraron
        assert (await client.get(f"{G}/rounds/{r['id']}")).json()["fairness"]["seed_revealed"] is True
