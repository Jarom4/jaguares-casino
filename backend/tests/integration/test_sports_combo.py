"""Ganador + goles del MISMO partido (mercado `combo`, boleto 1.1.0) contra PostgreSQL, Redis y la API REALES."""

from typing import Any

import httpx
from sqlalchemy import text

from app.db.session import get_sessionmaker
from tests.arcade_helpers import consistent, ready
from tests.integration.test_sports import finish, new_eid, settle
from tests.integration.test_sports_slips import buy, event, leg, line, publish, slips
from tests.wallet_helpers import balances


def combo(ev: dict[str, Any], selection: str, point: int | None = None) -> dict[str, Any]:
    t = line(ev, point)
    return {"event_id": ev["id"], "market": "combo", "selection": selection, "odds_id": ev["odds"]["id"],
            "totals_id": t["id"], "point_x100": t["point_x100"], "odds_x100": t["combo"][selection]}  # fmt: skip


async def test_el_partido_ofrece_combos_por_debajo_del_producto(client: httpx.AsyncClient) -> None:
    await ready(client)
    e1 = new_eid()
    await publish(e1)
    a = await event(client, e1)
    for t in a["totals"]:
        for sel, price in t["combo"].items():
            result, side = sel.split("_")
            assert price <= a["odds"][result] * t[side] // 100
    for t in a["totals"]:
        if t["point_x100"] == 50:  # con 0,5 goles «local y menos» es imposible: no se ofrece
            assert "home_under" not in t["combo"] and "away_under" not in t["combo"]


async def test_combo_gana_si_aciertan_ganador_y_goles(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    e1, e2 = new_eid(), new_eid()
    await publish(e1)
    await publish(e2, h2h=(1.55, 4.00, 5.50))
    a, b = await event(client, e1), await event(client, e2)
    c = combo(a, "home_over")
    before = await balances(p["uid"])
    r = await buy(client, p, [c, leg(b, "home")], stake=200, key="combo-000001")
    assert r.status_code == 200, r.text
    s = r.json()["slip"]
    total = c["odds_x100"] * 155 // 100
    assert (s["status"], s["total_odds_x100"]) == ("open", total)
    assert s["legs"][0]["market"] == "combo" and s["legs"][0]["selection"] == "home_over"
    assert await finish(e1, 3, 1)  # gana el local con 4 goles
    assert await finish(e2, 1, 0)
    assert (await settle())["settled"] == 1
    done = (await slips(client))[0]
    payout = 200 * c["odds_x100"] * 155 // 10_000
    assert (done["status"], done["payout"]) == ("won", payout)
    after = await balances(p["uid"])
    assert after[0] - before[0] == payout - 200
    await consistent()


async def test_combo_pierde_si_falla_una_de_las_dos(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    e1 = new_eid()
    await publish(e1)
    a = await event(client, e1)
    assert (await buy(client, p, [combo(a, "home_over")])).status_code == 200
    assert await finish(e1, 1, 0)  # ganó el local pero con 1 gol
    assert (await settle())["settled"] == 1
    assert (await slips(client))[0]["status"] == "lost"
    await consistent()


async def test_rechazos_del_combo(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    start = await balances(p["uid"])
    e1, e2 = new_eid(), new_eid()
    await publish(e1)
    await publish(e2)
    a, b = await event(client, e1), await event(client, e2)
    good = combo(a, "home_over")
    product = a["odds"]["home"] * line(a)["over"] // 100
    greedy = {**good, "odds_x100": product}  # el cliente pide el producto en vez del precio del servidor
    r = await buy(client, p, [greedy])
    assert r.status_code == 409 and r.json()["error"]["code"] == "odds_changed"
    other = {**good, "totals_id": line(b)["id"]}  # línea de OTRO partido
    assert (await buy(client, p, [other])).status_code == 409
    no_line = {k: v for k, v in good.items() if k != "totals_id"}
    assert (await buy(client, p, [no_line])).status_code == 422
    twice = await buy(client, p, [good, leg(a, "home")])  # el mismo partido dos veces
    assert twice.status_code == 422
    assert await balances(p["uid"]) == start
    assert await slips(client) == []
    await consistent()


async def test_la_base_rechaza_un_combo_por_encima_del_producto(client: httpx.AsyncClient) -> None:
    """Aunque el servidor «comprometido» ofreciera un combo inflado, la base solo admite hasta el producto."""
    p = await ready(client, extra=5_000)
    e1 = new_eid()
    await publish(e1)
    a = await event(client, e1)
    product = a["odds"]["home"] * line(a)["over"] // 100
    from app.modules.sports import service

    real = service.open_events

    async def inflated(db: Any, *, limit: int = 120, event_id: str | None = None) -> list[dict[str, Any]]:
        rows = await real(db, limit=limit, event_id=event_id)
        for r in rows:
            for t in r["totals"]:
                t["combo"] = {**t["combo"], "home_over": product + 1}
        return rows

    service.open_events = inflated  # type: ignore[assignment]
    try:
        rejected = (await buy(client, p, [{**combo(a, "home_over"), "odds_x100": product + 1}])).status_code >= 400
    except Exception:  # noqa: BLE001 - la base corta la transacción
        rejected = True
    finally:
        service.open_events = real  # type: ignore[assignment]
    assert rejected
    assert await slips(client) == []
    async with get_sessionmaker()() as db:
        n = (await db.execute(text("SELECT count(*) FROM sports_slip_legs WHERE event_id = :e"), {"e": e1})).scalar()
    assert n == 0
    await consistent()


async def test_el_combo_usa_la_version_1_1_0(client: httpx.AsyncClient) -> None:
    p = await ready(client, extra=5_000)
    e1 = new_eid()
    await publish(e1)
    a = await event(client, e1)
    assert (await buy(client, p, [combo(a, "draw_under")])).status_code == 200
    async with get_sessionmaker()() as db:
        v = (
            await db.execute(
                text(
                    "SELECT r.rules_version FROM game_rounds r JOIN sports_slip_legs l ON l.round_id = r.id "
                    "WHERE l.event_id = :e"
                ),
                {"e": e1},
            )
        ).scalar()
    assert v == "1.1.0"
    await consistent()
