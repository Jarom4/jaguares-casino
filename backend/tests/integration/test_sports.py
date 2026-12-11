"""Fase 2: apuestas deportivas con PostgreSQL, Redis y la API REALES.

Los partidos son SINTÉTICOS («Prueba …»), existen solo en la base de PRUEBAS y se escriben con el rol real `vc_sports`
a través del mismo código del sincronizador (`app.sports_sync`), con respuestas simuladas del proveedor."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app import sports_sync
from app.db.session import get_sessionmaker
from app.modules.game_engine.engine import get_engine
from app.modules.sports import odds as op
from app.modules.sports.service import SportsBook
from app.modules.wallet.errors import LedgerRejected
from tests.arcade_helpers import consistent, hdr, ready
from tests.conftest import admin_with_mfa, role_engine
from tests.wallet_helpers import balances, spend

S = "/api/v1/sports"
ADM = "/api/v1/admin"


def sports_engine() -> Any:
    return role_engine("vc_sports", "/run/secrets/vc_sports_password")


def payload(
    eid: str, kickoff: datetime, prices: tuple[float, float, float], *, sport: str = "soccer_epl"
) -> dict[str, Any]:
    home, draw, away = prices
    bms = [
        {"key": k, "markets": [{"key": "h2h", "outcomes": [{"name": "Prueba Local", "price": home},
                                                           {"name": "Draw", "price": draw},
                                                           {"name": "Prueba Visita", "price": away}]}]}
        for k in ("casa_a", "casa_b", "casa_c")
    ]  # fmt: skip
    return {"id": eid, "sport_key": sport, "commence_time": kickoff.isoformat(), "home_team": "Prueba Local",
            "away_team": "Prueba Visita", "bookmakers": bms}  # fmt: skip


async def as_sports(fn: Any) -> Any:
    eng = sports_engine()
    try:
        async with async_sessionmaker(eng, expire_on_commit=False)() as db:
            out = await fn(db)
            await db.commit()
            return out
    finally:
        await eng.dispose()


async def publish_odds(eid: str, kickoff: datetime, prices: tuple[float, float, float] = (2.10, 3.40, 3.80)) -> None:
    ok = await as_sports(
        lambda db: sports_sync.store_odds(db, op.OddsEvent.model_validate(payload(eid, kickoff, prices)))
    )
    assert ok


async def finish(eid: str, home: int, away: int) -> bool:
    """El partido empieza (el proveedor cambió la hora) y termina con ese marcador."""
    past = datetime.now(UTC) - timedelta(hours=2)

    async def go(db: Any) -> bool:
        await sports_sync.upsert_event(db, op.OddsEvent.model_validate(payload(eid, past, (2, 3, 4))))
        return await sports_sync.store_score(
            db,
            op.ScoreEvent.model_validate(
                {"id": eid, "sport_key": "soccer_epl", "commence_time": past.isoformat(), "completed": True,
                 "home_team": "Prueba Local", "away_team": "Prueba Visita",
                 "scores": [{"name": "Prueba Local", "score": str(home)}, {"name": "Prueba Visita", "score": str(away)}]}
            ),
        )  # fmt: skip

    return bool(await as_sports(go))


def new_eid() -> str:
    return uuid.uuid4().hex


async def current(client: httpx.AsyncClient, eid: str) -> dict[str, Any]:
    r = await client.get(f"{S}/events")
    assert r.status_code == 200, r.text
    found = [e for e in r.json()["events"] if e["id"] == eid]
    assert found, r.json()
    return found[0]


async def buy(client: httpx.AsyncClient, p: dict, ev: dict, selection: str = "home", stake: int = 100,  # type: ignore[type-arg]
              key: str | None = None, **over: Any) -> httpx.Response:  # fmt: skip
    body = {"event_id": ev["id"], "selection": selection, "odds_id": ev["odds"]["id"],
            "odds_x100": ev["odds"][selection], "stake": stake, **over}  # fmt: skip
    return await client.post(f"{S}/tickets", json=body, headers=hdr(p, key))


async def settle() -> dict[str, int]:
    return await SportsBook(get_engine()).settle_due()


# ---------------------------------------------------------------------------------------------- compra
async def test_boleto_reserva_la_apuesta_y_es_idempotente(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    eid = new_eid()
    await publish_odds(eid, datetime.now(UTC) + timedelta(hours=3))
    ev = await current(client, eid)
    assert (ev["odds"]["home"], ev["odds"]["draw"], ev["odds"]["away"], ev["odds"]["bookmakers"]) == (210, 340, 380, 3)
    before = await balances(p["uid"])
    r = await buy(client, p, ev, stake=250, key="ticket-0001")
    assert r.status_code == 200, r.text
    t = r.json()["ticket"]
    assert (t["status"], t["stake"], t["odds_x100"], t["potential_payout"]) == ("open", 250, 210, 525)
    after = await balances(p["uid"])
    assert (before[0] - after[0], after[1] - before[1]) == (250, 250)
    again = await buy(client, p, ev, stake=250, key="ticket-0001")
    assert again.status_code == 200 and again.json()["replayed"] and again.json()["ticket"]["id"] == t["id"]
    assert await balances(p["uid"]) == after
    other = await buy(client, p, ev, stake=300, key="ticket-0001")
    assert other.status_code == 422
    mine = (await client.get(f"{S}/tickets")).json()["items"]
    assert [m["id"] for m in mine] == [t["id"]]
    await consistent()


async def test_cuota_cambiada_partido_cerrado_e_importes_invalidos(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    eid = new_eid()
    kickoff = datetime.now(UTC) + timedelta(hours=3)
    await publish_odds(eid, kickoff)
    old = await current(client, eid)
    await publish_odds(eid, kickoff, (2.30, 3.20, 3.50))
    r = await buy(client, p, old)
    assert r.status_code == 409 and r.json()["error"]["code"] == "odds_changed"
    assert r.json()["error"]["event"]["odds"]["home"] == 230  # la nueva cuota para confirmar
    new = await current(client, eid)
    assert (await buy(client, p, new, odds_x100=999)).status_code == 409  # cuota inventada por el cliente
    assert (await buy(client, p, new, stake=5)).status_code == 422
    assert (await buy(client, p, new, stake=5001)).status_code == 422
    assert (await buy(client, p, new, selection="draw")).status_code == 200
    soon = new_eid()
    await publish_odds(soon, datetime.now(UTC) + timedelta(seconds=60))  # empieza en 1 minuto: ya no se apuesta
    r = await client.get(f"{S}/events")
    assert soon not in [e["id"] for e in r.json()["events"]]
    ghost = {"id": soon, "odds": {"id": new["odds"]["id"], "home": 210}}
    r = await buy(client, p, ghost)
    assert r.status_code == 409 and r.json()["error"]["code"] == "event_closed"
    assert (await balances(p["uid"]))[1] == 100


async def test_sin_saldo_no_hay_boleto(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    eid = new_eid()
    await publish_odds(eid, datetime.now(UTC) + timedelta(hours=3))
    ev = await current(client, eid)
    avail = (await balances(p["uid"]))[0]
    if avail > 50:
        await spend(p["uid"], avail - 50)
    r = await buy(client, p, ev, stake=100)
    assert r.status_code == 409, r.text
    assert (await balances(p["uid"]))[1] == 0


# ---------------------------------------------------------------------------------------------- liquidación
@pytest.mark.parametrize(
    ("selection", "score", "won"),
    [("home", (2, 1), True), ("draw", (2, 1), False), ("draw", (0, 0), True), ("away", (0, 3), True)],
)
async def test_liquidacion_con_el_marcador_real(
    client: httpx.AsyncClient, selection: str, score: tuple[int, int], won: bool
) -> None:
    p = await ready(client, extra=5_000)
    eid = new_eid()
    await publish_odds(eid, datetime.now(UTC) + timedelta(hours=3))
    ev = await current(client, eid)
    r = await buy(client, p, ev, selection=selection, stake=333)
    assert r.status_code == 200, r.text
    before = await balances(p["uid"])
    assert (await settle())["settled"] == 0  # aún sin resultado
    assert await finish(eid, *score)
    done = await settle()
    assert done == {"settled": 1, "refunded": 0, "errors": 0}
    expected = 333 * ev["odds"][selection] // 100 if won else 0
    t = (await client.get(f"{S}/tickets")).json()["items"][0]
    assert (t["status"], t["payout"]) == ("won" if won else "lost", expected)
    after = await balances(p["uid"])
    assert after[1] == before[1] - 333 and (after[0] + after[2]) - (before[0] + before[2]) == expected
    assert (await settle())["settled"] == 0  # nunca dos veces
    await consistent()


async def test_la_base_rechaza_un_pago_distinto_al_del_resultado(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client, extra=5_000)
    eid = new_eid()
    await publish_odds(eid, datetime.now(UTC) + timedelta(hours=3))
    ev = await current(client, eid)
    assert (await buy(client, p, ev, selection="away")).status_code == 200
    assert await finish(eid, 3, 0)  # gana el local: el boleto pierde
    from app.modules.games.futbol import game as fg

    monkeypatch.setattr(fg.FootballGame, "payout", lambda self, bet, params, ev: 10_000)  # backend «comprometido»
    assert (await settle())["errors"] == 1
    t = (await client.get(f"{S}/tickets")).json()["items"][0]
    assert t["status"] == "open"  # nada se acreditó
    monkeypatch.undo()
    assert (await settle())["settled"] == 1
    await consistent()


async def test_anulacion_reembolsa_y_solo_si_corresponde(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    eid = new_eid()
    await publish_odds(eid, datetime.now(UTC) + timedelta(hours=3))
    ev = await current(client, eid)
    r = await buy(client, p, ev, stake=400)
    rid = uuid.UUID(r.json()["ticket"]["id"])
    with pytest.raises(
        LedgerRejected, match="solo se reembolsa"
    ):  # sin anulación ni vencimiento, la base no lo devuelve
        await get_engine().refund(rid, reason="intento")
    before = await balances(p["uid"])
    await client.post("/api/v1/auth/logout", headers=p["csrf"])
    a = await admin_with_mfa(client)
    r = await client.post(f"{ADM}/sports/events/{eid}/void", json={"reason": "partido suspendido"}, headers=a["csrf"])
    assert r.status_code == 200, r.text
    assert r.json()["refunded"] == 1
    after = await balances(p["uid"])
    assert (after[0] - before[0], before[1] - after[1]) == (400, 400)
    assert not await finish(eid, 1, 0)  # un partido anulado ya no recibe resultado
    r = await client.post(f"{ADM}/sports/events/{eid}/void", json={"reason": "otra vez"}, headers=a["csrf"])
    assert r.status_code == 409
    await consistent()


async def test_partido_vencido_sin_resultado_se_reembolsa(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    eid = new_eid()
    await publish_odds(eid, datetime.now(UTC) + timedelta(hours=3))
    ev = await current(client, eid)
    await buy(client, p, ev, stake=150)
    old = datetime.now(UTC) - timedelta(hours=80)
    await as_sports(lambda db: sports_sync.upsert_event(db, op.OddsEvent.model_validate(payload(eid, old, (2, 3, 4)))))
    assert (await get_engine().recover_stuck(0))["refunded"] == 0  # la recuperación genérica no toca boletos
    assert (await settle())["refunded"] == 1
    assert (await client.get(f"{S}/tickets")).json()["items"][0]["status"] == "void"
    await consistent()


# ---------------------------------------------------------------------------------------------- protecciones
async def test_la_aplicacion_no_puede_escribir_datos_deportivos(client: httpx.AsyncClient) -> None:
    await ready(client)
    eid = new_eid()
    await publish_odds(eid, datetime.now(UTC) + timedelta(hours=3))
    async with get_sessionmaker()() as db:  # rol vc_app
        for sql in (
            "INSERT INTO sports_events (id, sport_key, home_team, away_team, commence_time) VALUES ('abcdefgh1234', 'soccer_epl', 'X', 'Y', now())",
            f"UPDATE sports_events SET status = 'completed', home_score = 1, away_score = 0, result = 'home', completed_at = now() WHERE id = '{eid}'",
            f"INSERT INTO sports_odds (event_id, home_x100, draw_x100, away_x100, bookmakers, source, source_digest) VALUES ('{eid}', 5000, 5000, 5000, 3, '[]', decode(repeat('ab',32),'hex'))",
            "DELETE FROM sports_odds",
            "INSERT INTO sports_sync_log (kind, ok) VALUES ('odds', true)",
        ):
            with pytest.raises(DBAPIError) as exc:
                await db.execute(text(sql))
            assert "permission denied" in str(exc.value).lower() or "permiso denegado" in str(exc.value).lower()
            await db.rollback()


async def test_un_resultado_no_cambia_y_no_existe_antes_del_inicio(client: httpx.AsyncClient) -> None:
    await ready(client)
    eid = new_eid()
    await publish_odds(eid, datetime.now(UTC) + timedelta(hours=3))

    async def early(db: Any) -> None:
        await db.execute(
            text(
                "UPDATE sports_events SET status='completed', home_score=1, away_score=0, result='home', completed_at=now() WHERE id=:e"
            ),
            {"e": eid},
        )

    with pytest.raises(DBAPIError):
        await as_sports(early)
    assert await finish(eid, 1, 0)

    async def rewrite(db: Any) -> None:
        await db.execute(
            text("UPDATE sports_events SET home_score = 0, away_score = 1, result = 'away' WHERE id = :e"), {"e": eid}
        )

    with pytest.raises(DBAPIError):
        await as_sports(rewrite)


async def test_boleto_directo_en_la_base_con_cuota_falsa_se_rechaza(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    eid = new_eid()
    await publish_odds(eid, datetime.now(UTC) + timedelta(hours=3))
    ev = await current(client, eid)
    from app.modules.sports.service import SportsBook, TicketRequest

    book = SportsBook(get_engine())
    real = book._place_tx  # noqa: SLF001

    async def forged(db: Any, user_id: Any, req: TicketRequest, key: str, meta: Any) -> Any:
        from app.modules.sports import service as svc

        async def same(*_a: Any, **_k: Any) -> list[dict[str, Any]]:
            return [{**ev, "odds": {**ev["odds"], "home": 5000}}]

        svc.open_events, orig = same, svc.open_events  # el backend «miente» sobre la cuota vigente
        try:
            return await real(db, user_id, req, key, meta)
        finally:
            svc.open_events = orig

    book._place_tx = forged  # type: ignore[method-assign]  # noqa: SLF001
    from app.modules.wallet.service import OpMeta

    with pytest.raises(Exception) as exc:  # noqa: PT011
        await book.place(p["uid"], TicketRequest(eid, "home", ev["odds"]["id"], 5000, 100), "forged-0001", OpMeta())
    assert "cuota" in str(exc.value) or "rechazada" in str(exc.value) or "reglas" in str(exc.value)
    assert (await balances(p["uid"]))[1] == 0


async def test_el_casino_no_lista_las_apuestas_deportivas_como_juego(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=1_000)
    ids = {g["game_id"] for g in (await client.get("/api/v1/games")).json()}
    assert ids == {"dados", "blackjack", "ruleta", "baccarat", "casino_holdem", "crash"}
    r = await client.post(
        "/api/v1/games/futbol_1x2/rounds", json={"variant_id": "1x2", "bet": 100, "params": {}}, headers=hdr(p)
    )
    assert r.status_code in (404, 422)


# ---------------------------------------------------------------------------------------------- sincronizador
async def test_sincronizador_sin_clave_queda_en_espera(
    monkeypatch: pytest.MonkeyPatch, client: httpx.AsyncClient
) -> None:
    a = await admin_with_mfa(client)
    r = await client.post(f"{ADM}/sports/sync", json={"kind": "odds"}, headers=a["csrf"])
    assert r.status_code == 200
    monkeypatch.setattr(sports_sync, "read_key", lambda: "")
    monkeypatch.setattr(
        sports_sync, "get_sessionmaker", lambda: async_sessionmaker(sports_engine(), expire_on_commit=False)
    )
    called: list[str] = []
    monkeypatch.setattr(sports_sync, "http_get", lambda *a, **k: called.append(a[0]))
    await sports_sync.tick()
    assert called == []
    ov = (await client.get(f"{ADM}/sports")).json()
    assert ov["pending_requests"] == 0 and ov["status"]["configured"] is False
    assert ov["log"][0]["kind"] == "config"


async def test_sincronizador_con_respuestas_del_proveedor(
    monkeypatch: pytest.MonkeyPatch, client: httpx.AsyncClient
) -> None:
    p = await ready(client)
    eid = new_eid()
    kickoff = datetime.now(UTC) + timedelta(hours=5)
    calls: list[str] = []

    def fake(path: str, params: dict[str, str], key: str) -> sports_sync.Reply:
        calls.append(path)
        assert key == "clavedepruebaABC123" and "apiKey" not in params  # la clave va en cabecera, no en la URL
        if path == "/v4/sports":
            body: Any = [{"key": "soccer_epl", "group": "Soccer", "title": "EPL", "active": True, "has_outrights": False},
                         {"key": "soccer_prueba_nueva", "group": "Soccer", "title": "Liga de prueba", "active": True, "has_outrights": False},
                         {"key": "basketball_nba", "group": "Basketball", "title": "NBA", "active": True, "has_outrights": False}]  # fmt: skip
            return sports_sync.Reply(200, body, 0, 0, 500)
        if path.endswith("/events"):
            return sports_sync.Reply(
                200, [payload(eid, kickoff, (2, 3, 4)) | {"bookmakers": []}] if "epl" in path else [], 0, 0, 500
            )
        if path.endswith("/odds"):
            return sports_sync.Reply(200, [payload(eid, kickoff, (1.95, 3.6, 4.2))] if "epl" in path else [], 1, 3, 497)
        return sports_sync.Reply(200, [], 2, 5, 495)

    monkeypatch.setattr(sports_sync, "read_key", lambda: "clavedepruebaABC123")
    monkeypatch.setattr(sports_sync, "http_get", fake)
    monkeypatch.setattr(
        sports_sync, "get_sessionmaker", lambda: async_sessionmaker(sports_engine(), expire_on_commit=False)
    )
    await sports_sync.tick()
    assert calls[0] == "/v4/sports" and sum(c.endswith("/odds") for c in calls) == 3  # 3 ligas activas
    ev = await current(client, eid)
    assert (ev["odds"]["home"], ev["odds"]["draw"], ev["odds"]["away"]) == (195, 360, 420)
    calls.clear()
    await sports_sync.tick()
    assert calls == []  # dentro de los intervalos no vuelve a gastar créditos
    leagues = {lg["sport_key"]: lg for lg in (await (await _admin(client)).get(f"{ADM}/sports")).json()["leagues"]}
    assert leagues["soccer_prueba_nueva"]["enabled"] is False and "basketball_nba" not in leagues
    del p


async def test_tras_un_error_del_proveedor_no_reintenta_cada_minuto(
    monkeypatch: pytest.MonkeyPatch, client: httpx.AsyncClient
) -> None:
    await ready(client)
    calls: list[str] = []

    def fake(path: str, params: dict[str, str], key: str) -> sports_sync.Reply:
        calls.append(path)
        if path == "/v4/sports":
            return sports_sync.Reply(200, [], 0, 0, 500)
        return sports_sync.Reply(401, None, None, None, None, "HTTP 401")  # clave mala o sin créditos

    monkeypatch.setattr(sports_sync, "read_key", lambda: "clavedepruebaABC123")
    monkeypatch.setattr(sports_sync, "http_get", fake)
    monkeypatch.setattr(
        sports_sync, "get_sessionmaker", lambda: async_sessionmaker(sports_engine(), expire_on_commit=False)
    )
    await sports_sync.tick()
    n = len(calls)
    await sports_sync.tick()
    assert n > 1 and len(calls) == n  # espera el intervalo normal antes de volver a pedir


async def _admin(client: httpx.AsyncClient) -> httpx.AsyncClient:
    await admin_with_mfa(client)  # el nuevo inicio de sesión reemplaza la sesión del jugador
    return client
