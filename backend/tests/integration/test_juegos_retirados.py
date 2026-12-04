"""FASE 1: Slots, Plinko, Mines, el póker contra bots y las mesas entre personas ya NO se pueden jugar (ni por la API,
ni por el motor, ni escribiendo en la base) y su historial sigue visible y verificable."""

import contextlib
import json
import uuid
from collections.abc import AsyncIterator

import httpx
import pytest
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.modules.game_engine.bootstrap import publish_builtin_games
from app.modules.game_engine.engine import BetRequest, Engine, get_engine
from app.modules.game_engine.errors import GameEngineError
from app.modules.game_engine.registry import GameRegistry
from app.modules.game_engine.rng import production_rng
from app.modules.game_engine.verify import verify_rounds
from app.modules.games.builtin import RETIRED_GAME_IDS
from app.modules.games.mines.game import MinesGame
from app.modules.games.plinko.game import PlinkoGame
from app.modules.games.slots.game import SlotsGame
from app.modules.wallet.verify import verify_ledger
from tests.arcade_helpers import G, hdr, ready
from tests.wallet_helpers import balances, count, owner_engine, triggers_off

DEFINITIVE = {"dados", "blackjack", "ruleta", "baccarat", "casino_holdem", "crash"}


async def test_solo_se_publican_los_seis_juegos(client: httpx.AsyncClient) -> None:
    # Fase 2: también se publica el fútbol 1X2, pero el catálogo de juegos de casino (/games) sigue siendo de seis.
    assert set(await publish_builtin_games()) == DEFINITIVE | {"futbol_1x2", "futbol_boleto"}
    await ready(client)
    assert {i["game_id"] for i in (await client.get(G)).json()} == DEFINITIVE


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("get", "/api/v1/poker/tables"),
        ("post", "/api/v1/poker/tables"),
        ("get", "/api/v1/poker/active"),
        ("get", "/api/v1/mesas"),
        ("post", "/api/v1/mesas"),
        ("get", "/api/v1/mines/active"),
        ("post", "/api/v1/mines/rounds"),
        ("get", "/ws/mesas"),
    ],
)
async def test_las_rutas_retiradas_no_existen(client: httpx.AsyncClient, method: str, path: str) -> None:
    p = await ready(client)
    r = await client.request(method, path, headers=hdr(p), json={} if method == "post" else None)
    assert r.status_code in (404, 405), (path, r.status_code, r.text)


@pytest.mark.parametrize(
    ("game_id", "variant", "params", "url"),
    [
        ("slots", "vogel_5x3_20", {}, "rounds"),
        ("plinko", "tablero_v1", {"rows": 8, "risk": "bajo"}, "rounds"),
        ("mines", "campo_25", {"mines": 3}, "hands"),
        ("poker", "holdem_nl_bots", {}, "rounds"),
        ("poker_mesas", "holdem_nl_humanos", {}, "rounds"),
    ],
)
async def test_el_motor_rechaza_apostar_en_un_juego_retirado(
    client: httpx.AsyncClient,
    game_id: str,
    variant: str,
    params: dict,
    url: str,  # type: ignore[type-arg]
) -> None:
    """Con una apuesta BIEN FORMADA (parámetros válidos de ese juego) el motor sigue negándose."""
    p = await ready(client)
    before = await balances(p["uid"])
    body = {"variant_id": variant, "bet": 500, **({"params": params} if url == "rounds" else {})}
    r = await client.post(f"{G}/{game_id}/{url}", json=body, headers=hdr(p))
    codes = ("game_unavailable", "interactive_game", "invalid_bet")
    assert r.status_code >= 400 and r.json()["error"]["code"] in codes, r.text
    request = BetRequest(game_id=game_id, variant_id=variant, bet=500, params=params)
    key = f"k-{uuid.uuid4().hex}"
    with pytest.raises(GameEngineError):
        if game_id == "mines":
            await get_engine().interactive.start(p["uid"], request, key)
        else:
            await get_engine().play(p["uid"], request, key)
    assert await balances(p["uid"]) == before and await count("SELECT count(*) FROM game_rounds") == 0


@contextlib.asynccontextmanager
async def _retirement_lifted() -> AsyncIterator[None]:
    """SOLO para fabricar historial de prueba: quita el bloqueo de la base y lo repone al salir."""
    eng = owner_engine()
    try:
        async with eng.begin() as conn:
            await conn.execute(text("ALTER TABLE game_rounds DISABLE TRIGGER game_rounds_retired"))
        yield
    finally:
        async with eng.begin() as conn:
            await conn.execute(text("ALTER TABLE game_rounds ENABLE TRIGGER game_rounds_retired"))
        await eng.dispose()


@pytest.mark.parametrize("game_id", sorted(RETIRED_GAME_IDS))
async def test_la_base_rechaza_una_ronda_nueva_de_un_juego_retirado(client: httpx.AsyncClient, game_id: str) -> None:
    """Aunque la aplicación se viera comprometida, PostgreSQL no admite la fila."""
    p = await ready(client)
    async with get_sessionmaker()() as db:
        gv = (await db.execute(text("SELECT id FROM game_versions LIMIT 1"))).scalar_one()
        with pytest.raises(Exception, match="fue retirado"):
            await db.execute(
                text(
                    "INSERT INTO game_rounds (id, user_id, game_version_id, game_id, variant_id, rules_version, "
                    "paytable_version, state, bet, params, idempotency_key, request_fingerprint) VALUES "
                    "(gen_random_uuid(), :u, :v, :g, 'x', '1.0.0', '1.0.0', 'CREATED', 100, '{}', :k, "
                    "decode(repeat('00', 32), 'hex'))"
                ),
                {"u": p["uid"], "v": gv, "g": game_id, "k": uuid.uuid4().hex},
            )


@pytest.mark.parametrize(
    "table", ["poker_sessions", "poker_hands", "poker_actions", "mp_tables", "mp_seats", "mp_hands", "mp_actions"]
)
async def test_la_aplicacion_no_escribe_en_las_mesas_retiradas(table: str) -> None:
    for privilege in ("INSERT", "UPDATE", "DELETE"):
        assert await count(f"SELECT has_table_privilege('vc_app', '{table}', '{privilege}')::int") == 0, privilege  # noqa: S608
    assert await count(f"SELECT has_table_privilege('vc_app', '{table}', 'SELECT')::int") == 1  # noqa: S608


def _historical_registry() -> GameRegistry:
    """Los juegos retirados tal como se jugaban (disponibles): solo para fabricar historial en la prueba."""
    registry = GameRegistry()
    for game in (SlotsGame(), PlinkoGame(), MinesGame()):
        registry.register(game)
    return registry


async def test_el_historial_retirado_se_ve_y_se_verifica_recalculando(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=20_000)
    old = Engine(_historical_registry(), production_rng(), allow_test_only=False, fairness=True)
    async with _retirement_lifted():
        async with get_sessionmaker()() as db:
            for game in old.registry.all():
                await old.publish(db, game, enabled=True)
            await db.execute(text("UPDATE game_catalog SET enabled = true"))
            await db.commit()
        for i in range(4):
            await old.play(
                p["uid"], BetRequest(game_id="slots", variant_id="vogel_5x3_20", bet=100, params={}), f"s-{i:020d}"
            )
            await old.play(
                p["uid"],
                BetRequest(game_id="plinko", variant_id="tablero_v1", bet=100, params={"rows": 8, "risk": "bajo"}),
                f"p-{i:020d}",
            )
        started = await old.interactive.start(
            p["uid"], BetRequest(game_id="mines", variant_id="campo_25", bet=100, params={"mines": 3}), "m-" + "0" * 20
        )
        await old.interactive.expire(started.id)

    # con el registro de PRODUCCIÓN (retirados desactivados): se ven y se recalculan
    history = (await client.get(f"{G}/rounds?limit=50")).json()["items"]
    assert sorted({r["game_id"] for r in history}) == ["mines", "plinko", "slots"] and len(history) == 9
    assert all(r["state"] == "SETTLED" and r["result"] for r in history)
    async with get_sessionmaker()() as db:
        report = await verify_rounds(db, get_engine().registry, require_fairness=True)
        assert report.ok and report.rounds == 9, report.findings
    async with get_sessionmaker()() as db:
        assert (await verify_ledger(db)).ok

    # R-05: sin el código, el verificador NO puede decir «OK»
    async with get_sessionmaker()() as db:
        blind = await verify_rounds(db, GameRegistry(), require_fairness=True)
    assert {f.check for f in blind.findings} == {"no_verificable"} and len(blind.findings) == 9

    # un resultado alterado de un juego retirado se detecta
    eng = owner_engine()
    async with eng.begin() as conn, triggers_off(conn, "game_rounds"):
        row = (await conn.execute(text("SELECT id, result FROM game_rounds WHERE game_id = 'slots' LIMIT 1"))).one()
        forged = dict(row.result)
        first = next(iter(forged))
        forged[first] = "alterado"
        await conn.execute(
            text("UPDATE game_rounds SET result = CAST(:j AS jsonb) WHERE id = :i"),
            {"j": json.dumps(forged), "i": row.id},
        )
    await eng.dispose()
    async with get_sessionmaker()() as db:
        report = await verify_rounds(db, get_engine().registry, require_fairness=True)
    assert not report.ok and "huella" in {f.check for f in report.findings}
