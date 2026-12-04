"""Boletos de fútbol de varias selecciones (parlay) con 1X2 y más/menos goles, contra PostgreSQL, Redis y la API REALES.

Los partidos son SINTÉTICOS y se escriben con el rol real `vc_sports` mediante el código del sincronizador."""

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app import sports_sync
from app.db.session import get_sessionmaker
from app.modules.game_engine.engine import get_engine
from app.modules.sports import odds as op
from app.modules.wallet.errors import LedgerRejected
from tests.arcade_helpers import consistent, hdr, ready
from tests.conftest import admin_with_mfa
from tests.integration.test_sports import ADM, S, as_sports, finish, new_eid, settle
from tests.wallet_helpers import balances


def payload(eid: str, kickoff: datetime, h2h: tuple[float, float, float], totals: tuple[float, float] | None,
            point: float = 2.5) -> dict[str, Any]:  # fmt: skip
    bms = []
    for k in ("casa_a", "casa_b", "casa_c"):
        markets: list[dict[str, Any]] = [
            {"key": "h2h", "outcomes": [{"name": "Prueba Local", "price": h2h[0]}, {"name": "Draw", "price": h2h[1]},
                                        {"name": "Prueba Visita", "price": h2h[2]}]}
        ]  # fmt: skip
        if totals is not None:
            markets.append(
                {"key": "totals", "outcomes": [{"name": "Over", "price": totals[0], "point": point},
                                               {"name": "Under", "price": totals[1], "point": point}]}
            )  # fmt: skip
        bms.append({"key": k, "markets": markets})
    return {"id": eid, "sport_key": "soccer_epl", "commence_time": kickoff.isoformat(), "home_team": "Prueba Local",
            "away_team": "Prueba Visita", "bookmakers": bms}  # fmt: skip


async def publish(eid: str, h2h: tuple[float, float, float] = (2.10, 3.40, 3.80),
                  totals: tuple[float, float] | None = (1.90, 1.95), hours: int = 3) -> None:  # fmt: skip
    ev = op.OddsEvent.model_validate(payload(eid, datetime.now(UTC) + timedelta(hours=hours), h2h, totals))

    async def go(db: Any) -> None:
        assert await sports_sync.store_odds(db, ev)
        if totals is not None:
            assert await sports_sync.store_totals(db, ev)

    await as_sports(go)


async def event(client: httpx.AsyncClient, eid: str) -> dict[str, Any]:
    r = await client.get(f"{S}/events")
    assert r.status_code == 200, r.text
    found = [e for e in r.json()["events"] if e["id"] == eid]
    assert found
    return found[0]


def line(ev: dict[str, Any], point: int | None = None) -> dict[str, Any]:
    """Línea de goles del partido: la indicada o, si no se indica, la REAL (la que publican las casas)."""
    found = [t for t in ev["totals"] if (t["point_x100"] == point if point is not None else not t["modeled"])]
    assert len(found) == 1, ev["totals"]
    return found[0]


def leg(ev: dict[str, Any], selection: str, point: int | None = None) -> dict[str, Any]:
    if selection in ("over", "under"):
        t = line(ev, point)
        return {"event_id": ev["id"], "market": "totals", "selection": selection, "odds_id": t["id"],
                "odds_x100": t[selection], "point_x100": t["point_x100"]}  # fmt: skip
    return {"event_id": ev["id"], "market": "h2h", "selection": selection, "odds_id": ev["odds"]["id"],
            "odds_x100": ev["odds"][selection]}  # fmt: skip


async def buy(client: httpx.AsyncClient, p: dict, legs: list[dict[str, Any]], stake: int = 100,  # type: ignore[type-arg]
              key: str | None = None) -> httpx.Response:  # fmt: skip
    return await client.post(f"{S}/slips", json={"legs": legs, "stake": stake}, headers=hdr(p, key))


async def slips(client: httpx.AsyncClient) -> list[dict[str, Any]]:
    r = await client.get(f"{S}/slips")
    assert r.status_code == 200, r.text
    return list(r.json()["items"])


# ---------------------------------------------------------------------------------------------- cuotas de goles
async def test_el_partido_publica_la_cuota_de_goles(client: httpx.AsyncClient) -> None:
    await ready(client)
    with_goals, without = new_eid(), new_eid()
    await publish(with_goals)
    await publish(without, totals=None)
    a = await event(client, with_goals)
    assert {k: line(a)[k] for k in ("point_x100", "over", "under", "bookmakers", "modeled")} == {
        "point_x100": 250, "over": 190, "under": 195, "bookmakers": 3, "modeled": False,
    }  # fmt: skip
    points = [t["point_x100"] for t in a["totals"]]
    assert points == sorted(points) and {150, 250, 350} <= set(points)  # varias líneas, de menor a mayor
    assert len({t["id"] for t in a["totals"]}) == len(points)
    assert (await event(client, without))["totals"] == []


# ---------------------------------------------------------------------------------------------- parlay
async def test_parlay_gana_con_el_producto_de_las_cuotas_y_es_idempotente(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    e1, e2 = new_eid(), new_eid()
    await publish(e1)
    await publish(e2, h2h=(1.55, 4.00, 5.50))
    a, b = await event(client, e1), await event(client, e2)
    legs = [leg(a, "home"), leg(b, "over")]
    before = await balances(p["uid"])
    r = await buy(client, p, legs, stake=300, key="slip-000001")
    assert r.status_code == 200, r.text
    s = r.json()["slip"]
    # 2.10 × 1.90 = 3.99 → 300 × 3.99 = 1 197
    assert (s["status"], s["stake"], s["total_odds_x100"], s["potential_payout"]) == ("open", 300, 399, 1197)
    assert [x["status"] for x in s["legs"]] == ["pending", "pending"]
    again = await buy(client, p, legs, stake=300, key="slip-000001")
    assert again.status_code == 200 and again.json()["replayed"] and again.json()["slip"]["id"] == s["id"]
    assert (await buy(client, p, legs, stake=301, key="slip-000001")).status_code == 422
    mid = await balances(p["uid"])
    assert (before[0] - mid[0], mid[1] - before[1]) == (300, 300)

    assert await finish(e1, 2, 0)  # gana el local
    assert (await settle())["settled"] == 0  # falta el otro partido: el boleto sigue abierto
    assert [x["status"] for x in (await slips(client))[0]["legs"]] == ["won", "pending"]
    assert await finish(e2, 2, 1)  # 3 goles: más de 2,5
    assert (await settle())["settled"] == 1
    done = (await slips(client))[0]
    assert (done["status"], done["payout"]) == ("won", 1197)
    after = await balances(p["uid"])
    assert (after[0] - mid[0], mid[1] - after[1]) == (1197, 300)
    await consistent()


async def test_parlay_pierde_si_falla_una_seleccion(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    e1, e2 = new_eid(), new_eid()
    await publish(e1)
    await publish(e2)
    a, b = await event(client, e1), await event(client, e2)
    assert (await buy(client, p, [leg(a, "draw"), leg(b, "under")], stake=200)).status_code == 200
    assert await finish(e1, 1, 1)  # empate: acierta
    assert await finish(e2, 3, 0)  # 3 goles: falla «menos de 2,5»
    assert (await settle())["settled"] == 1
    s = (await slips(client))[0]
    assert (s["status"], s["payout"], [x["status"] for x in s["legs"]]) == ("lost", 0, ["won", "lost"])
    await consistent()


async def test_seleccion_anulada_cuenta_uno_y_todas_anuladas_se_reembolsa(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    e1, e2, e3 = new_eid(), new_eid(), new_eid()
    for e in (e1, e2, e3):
        await publish(e)
    a, b, c = await event(client, e1), await event(client, e2), await event(client, e3)
    r1 = await buy(client, p, [leg(a, "home"), leg(b, "away")], stake=100)
    r2 = await buy(client, p, [leg(c, "over")], stake=250)
    assert r1.status_code == r2.status_code == 200
    rid2 = uuid.UUID(r2.json()["slip"]["id"])
    with pytest.raises(LedgerRejected, match="anulan todas"):  # sin anulación, la base no lo devuelve
        await get_engine().refund(rid2, reason="intento")
    p_before = await balances(p["uid"])
    await client.post("/api/v1/auth/logout", headers=p["csrf"])
    adm = await admin_with_mfa(client)
    for e in (e2, e3):
        r = await client.post(
            f"{ADM}/sports/events/{e}/void", json={"reason": "partido suspendido"}, headers=adm["csrf"]
        )
        assert r.status_code == 200, r.text
    # e3 anulado: el boleto sencillo se reembolsa entero
    after_void = await balances(p["uid"])
    assert (after_void[0] - p_before[0], p_before[1] - after_void[1]) == (250, 250)
    assert await finish(e1, 1, 0)  # gana el local; el otro partido está anulado (= 1,00)
    assert (await settle())["settled"] == 1
    final = await balances(p["uid"])
    assert final[0] - after_void[0] == 210  # 100 × 2,10 × 1,00
    await consistent()


async def test_linea_calculada_se_apuesta_y_un_lote_viejo_ya_no_vale(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    e1 = new_eid()
    await publish(e1)
    a = await event(client, e1)
    old = leg(a, "over", 150)  # «más de 1,5»: línea calculada a partir de la real (2,5)
    assert line(a, 150)["modeled"] and old["odds_x100"] < line(a)["over"]
    await publish(e1, totals=(2.05, 1.80))  # las casas mueven la línea: nuevo lote con todas las líneas
    r = await buy(client, p, [old])
    assert r.status_code == 409 and r.json()["error"]["code"] == "odds_changed"
    b = await event(client, e1)
    fresh = leg(b, "over", 150)
    assert fresh["odds_id"] != old["odds_id"]
    r = await buy(client, p, [fresh], stake=100)
    assert r.status_code == 200, r.text
    s = r.json()["slip"]
    assert (s["legs"][0]["point_x100"], s["total_odds_x100"]) == (150, fresh["odds_x100"])
    assert await finish(e1, 1, 1)  # 2 goles: más de 1,5
    assert (await settle())["settled"] == 1
    done = (await slips(client))[0]
    assert (done["status"], done["payout"]) == ("won", fresh["odds_x100"])  # 100 × cuota
    await consistent()


async def test_la_base_rechaza_una_linea_de_un_lote_anterior(client: httpx.AsyncClient) -> None:
    """Aunque la aplicación no lo revisara, la base solo admite cuotas de goles del ÚLTIMO lote del partido."""
    p = await ready(client, extra=5_000)
    e1 = new_eid()
    await publish(e1)
    old = leg(await event(client, e1), "under", 350)
    await publish(e1, totals=(1.70, 2.20))
    from app.modules.sports import service

    async def stale_ok(db: Any, *, limit: int = 120, event_id: str | None = None) -> list[dict[str, Any]]:
        rows = await real(db, limit=limit, event_id=event_id)
        for r in rows:  # «comprometida»: vuelve a ofrecer la línea vieja
            r["totals"] = [{**t, "id": old["odds_id"], "under": old["odds_x100"]} if t["point_x100"] == 350 else t
                           for t in r["totals"]]  # fmt: skip
        return rows

    real = service.open_events
    service.open_events = stale_ok  # type: ignore[assignment]
    try:
        rejected = (await buy(client, p, [old])).status_code >= 400
    except Exception:  # noqa: BLE001 - la base corta la transacción
        rejected = True
    finally:
        service.open_events = real  # type: ignore[assignment]
    assert rejected
    assert await slips(client) == []
    await consistent()


# ---------------------------------------------------------------------------------------------- validaciones
async def test_rechazos_del_boleto(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    start = await balances(p["uid"])
    e1, e2 = new_eid(), new_eid()
    await publish(e1)
    await publish(e2, h2h=(45.0, 40.0, 1.02))
    a, b = await event(client, e1), await event(client, e2)
    same = await buy(client, p, [leg(a, "home"), leg(a, "over")])
    assert same.status_code == 422  # una selección por partido
    stale = {**leg(a, "home"), "odds_x100": 250}
    r = await buy(client, p, [stale])
    assert r.status_code == 409 and r.json()["error"]["code"] == "odds_changed"
    nine = [leg(a, "home")] * 9
    assert (await buy(client, p, nine)).status_code == 422  # máximo 8 selecciones
    bad_point = {**leg(a, "over"), "point_x100": 300}
    assert (await buy(client, p, [bad_point])).status_code in (409, 422)
    # momio combinado por encima de 1 000: 45 × 40 = 1 800
    e3 = new_eid()
    await publish(e3, h2h=(40.0, 30.0, 1.05))
    c = await event(client, e3)
    huge = await buy(client, p, [leg(b, "home"), leg(c, "home")])
    assert huge.status_code == 422
    assert await balances(p["uid"]) == start  # ningún rechazo tocó el saldo
    assert (await slips(client)) == []
    await consistent()


# ---------------------------------------------------------------------------------------------- protecciones
async def test_la_base_rechaza_un_pago_distinto_al_de_los_resultados(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client, extra=5_000)
    e1 = new_eid()
    await publish(e1)
    a = await event(client, e1)
    assert (await buy(client, p, [leg(a, "away")])).status_code == 200
    assert await finish(e1, 3, 0)  # gana el local: el boleto pierde
    from app.modules.games.futbol import boleto

    monkeypatch.setattr(boleto.FootballSlipGame, "payout", lambda self, bet, params, ev: 10_000)  # «comprometido»
    assert (await settle())["errors"] == 1
    assert (await slips(client))[0]["status"] == "open"  # nada se acreditó
    monkeypatch.undo()
    assert (await settle())["settled"] == 1
    await consistent()


async def test_la_aplicacion_no_puede_escribir_cuotas_de_goles_ni_cambiar_selecciones(
    client: httpx.AsyncClient,
) -> None:
    p = await ready(client, extra=5_000)
    e1 = new_eid()
    await publish(e1)
    a = await event(client, e1)
    assert (await buy(client, p, [leg(a, "over")])).status_code == 200
    async with get_sessionmaker()() as db:
        with pytest.raises(DBAPIError):
            await db.execute(
                text(
                    "INSERT INTO sports_totals (event_id, point_x100, over_x100, under_x100, bookmakers, source, "
                    "source_digest) VALUES (:e, 250, 5000, 5000, 3, '[]', decode(repeat('00', 32), 'hex'))"
                ),
                {"e": e1},
            )
        await db.rollback()
        with pytest.raises(DBAPIError):
            await db.execute(text("UPDATE sports_slip_legs SET odds_x100 = 5000 WHERE event_id = :e"), {"e": e1})
        await db.rollback()
    await consistent()
