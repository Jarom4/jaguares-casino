"""H10 · CRASH por la API REAL. Para probar el protocolo temporal sin esperar minutos, las pruebas fijan el punto de caída
(sustituyendo la función de la distribución) y el RELOJ DEL SERVIDOR (`CrashService._clock`). Una prueba aparte usa el
reloj real de PostgreSQL sin sustituirlo."""

import asyncio
import time
import uuid
from datetime import timedelta

import httpx
import pytest
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.modules.crash import service as crash_service
from app.modules.crash.service import CrashService
from app.modules.game_engine.engine import get_engine
from app.modules.games.crash import game as cr
from app.modules.security import ratelimit
from tests.arcade_helpers import G, break_settlement, consistent, hdr, ready, tool
from tests.conftest import player
from tests.wallet_helpers import balances, count, spend

C = "/api/v1/crash"
VC = tool("verify_crash")


class Clock:
    """Reloj del SERVIDOR guionizado: `at(ms)` = milisegundos desde el despegue de la ronda indicada."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.rid: str | None = None
        self.ms = -cr.COUNTDOWN_MS
        real = CrashService._clock  # noqa: SLF001
        outer = self

        async def fake(service: CrashService):  # type: ignore[no-untyped-def]
            if outer.rid is None:
                return await real(service)
            async with get_sessionmaker()() as db:
                created = (
                    await db.execute(
                        text("SELECT created_at FROM game_rounds WHERE id = :r"), {"r": uuid.UUID(outer.rid)}
                    )
                ).scalar_one()
            return created + timedelta(milliseconds=cr.COUNTDOWN_MS + outer.ms)

        monkeypatch.setattr(CrashService, "_clock", fake)
        # reloj guionizado = detenido: desde que llega la solicitud no pasa tiempo (R-20 se prueba aparte, con reloj vivo)
        monkeypatch.setattr("app.modules.crash.service.monotonic", lambda: 0.0)

    def at(self, ms: int) -> None:
        self.ms = ms


def fix_point(monkeypatch: pytest.MonkeyPatch, x: int) -> None:
    monkeypatch.setattr(cr, "crash_point", lambda _u: x)


def ms_for(c: int) -> int:
    """Primer instante en que la curva muestra al menos `c`."""
    return cr.first_tick(c, strictly_above=False) * cr.TICK_MS


async def bet(
    client: httpx.AsyncClient, p: dict, amount: int = 1_000, auto: int | None = None, key: str | None = None
) -> httpx.Response:  # type: ignore[type-arg]
    return await client.post(f"{C}/rounds", json={"bet": amount, "auto_cashout_x100": auto}, headers=hdr(p, key))


async def cashout(client: httpx.AsyncClient, p: dict, rid: str) -> httpx.Response:  # type: ignore[type-arg]
    return await client.post(f"{C}/rounds/{rid}/cashout", headers=p["csrf"])


async def look(client: httpx.AsyncClient, rid: str) -> dict:  # type: ignore[type-arg]
    r = await client.get(f"{C}/rounds/{rid}")
    assert r.status_code == 200, r.text
    return r.json()


async def opened(client: httpx.AsyncClient, p: dict, clock: Clock, **kw) -> str:  # type: ignore[no-untyped-def, type-arg]
    clock.rid = None
    r = await bet(client, p, **kw)
    assert r.status_code == 200, r.text
    clock.rid = r.json()["id"]
    clock.at(-cr.COUNTDOWN_MS)
    return clock.rid


async def test_catalogo_con_la_matematica(client: httpx.AsyncClient) -> None:
    await ready(client)
    item = next(i for i in (await client.get(G)).json() if i["game_id"] == "crash")
    assert (item["min_bet"], item["max_bet"], item["instant"]) == (100, 5_000, False)
    assert item["info"]["rtp_percent"] == 99.0 and item["info"]["countdown_ms"] == 3_000


async def test_fases_curva_cobro_y_nunca_se_revela_la_caida_antes_de_tiempo(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 437)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock)
    assert (await balances(p["uid"]))[:3] == (9_000, 1_000, 0)
    s = await look(client, rid)
    assert s["phase"] == "countdown" and s["crash_x100"] is None and s["multiplier_x100"] is None
    r = await cashout(client, p, rid)
    assert r.status_code == 409 and r.json()["error"]["code"] == "too_early"
    clock.at(100)  # en vuelo pero aún en 1.00x
    assert (await cashout(client, p, rid)).json()["error"]["code"] == "too_early"
    seen = []
    for target in (110, 150, 200, 300):
        clock.at(ms_for(target))
        s = await look(client, rid)
        assert s["phase"] == "flying" and s["crash_x100"] is None and s["multiplier_x100"] >= target
        seen.append(s["multiplier_x100"])
        for url in (f"{G}/hands/{rid}", f"{G}/rounds/{rid}", f"{G}/fairness/rounds/{rid}", f"{G}/rounds?game_id=crash",
                    f"{C}/rounds/{rid}", f"{C}/active"):  # fmt: skip
            other = await client.get(url)
            assert other.status_code == 200 and "437" not in other.text.replace(rid, ""), (url, other.text)
            assert '"seed":"' not in other.text.replace(" ", "")
    assert seen == sorted(seen)
    assert (await client.post(f"{G}/fairness/rotate", headers=p["csrf"])).status_code == 409
    clock.at(ms_for(200))
    expected = cr.multiplier_at(ms_for(200))
    r = await cashout(client, p, rid)
    done = r.json()
    assert r.status_code == 200 and done["phase"] == "finished" and done["close"] == "manual"
    assert done["cashed_x100"] == expected and done["payout"] == 1_000 * expected // 100
    assert done["crash_x100"] == 437  # ya cerrada, sí se muestra
    assert (await balances(p["uid"]))[:3] == (9_000 + done["payout"], 0, 0)
    await consistent()


@pytest.mark.parametrize("late", [0, 1, 60, 1_000, 1_999, 2_500, 90_000])
async def test_un_cobro_que_llega_en_la_caida_o_despues_nunca_paga(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, late: int
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 250)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock)
    clock.at(cr.crash_ms(250) + late)
    r = await cashout(client, p, rid)
    assert r.status_code == 409 and r.json()["error"]["code"] in ("too_late", "round_finished"), r.text
    clock.at(cr.crash_ms(250) + max(late, cr.GRACE_MS))
    s = await look(client, rid)
    assert (s["phase"], s["close"], s["payout"], s["net"], s["crash_x100"]) == ("finished", "crash", 0, -1_000, 250)
    assert (await cashout(client, p, rid)).json()["payout"] == 0  # repetir devuelve la MISMA pérdida
    assert (await balances(p["uid"]))[:3] == (9_000, 0, 0)
    await consistent()


async def test_un_cobro_justo_antes_de_la_caida_si_paga(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 250)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock)
    clock.at(cr.crash_ms(250) - 1)
    done = (await cashout(client, p, rid)).json()
    assert done["close"] == "manual" and done["cashed_x100"] <= 250 and done["payout"] > 0


async def test_la_caida_no_se_registra_antes_del_margen_y_un_cobro_recibido_a_tiempo_gana_la_carrera(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 300)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock)
    clock.at(cr.crash_ms(300) + 500)  # ya cayó, pero dentro del margen
    s = await look(client, rid)
    assert s["phase"] == "closing" and s["crash_x100"] == 300 and s["state"] == "RESERVED" and s["payout"] is None
    assert await count("SELECT count(*) FROM game_round_actions") == 0
    clock.at(ms_for(180))  # un cobro RECIBIDO antes de la caída, procesado después de esa consulta
    done = (await cashout(client, p, rid)).json()
    assert done["close"] == "manual" and done["payout"] == 1_000 * cr.multiplier_at(ms_for(180)) // 100
    await consistent()


async def test_cobros_simultaneos_y_repetidos_pagan_una_vez(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 1_000)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock)
    clock.at(ms_for(250))
    out = await asyncio.gather(*[cashout(client, p, rid) for _ in range(10)])
    assert all(o.status_code == 200 for o in out), [o.text for o in out]
    assert len({(o.json()["cashed_x100"], o.json()["payout"]) for o in out}) == 1
    clock.at(ms_for(900))  # repetir más tarde NO mejora el cobro
    again = (await cashout(client, p, rid)).json()
    assert again["replayed"] and again["payout"] == out[0].json()["payout"]
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    assert await count("SELECT count(*) FROM game_round_actions") == 1
    await consistent()


async def test_consultas_simultaneas_tras_la_caida_registran_un_solo_cierre(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 200)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock)
    clock.at(cr.crash_ms(200) + cr.GRACE_MS + 10)
    out = await asyncio.gather(*[look(client, rid) for _ in range(10)])
    assert {(s["close"], s["payout"]) for s in out} <= {("crash", 0), (None, None)}
    assert (await look(client, rid))["close"] == "crash"
    assert await count("SELECT count(*) FROM game_round_actions") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    await consistent()


@pytest.mark.parametrize(("x", "auto", "close", "paid"), [(500, 200, "auto", 2_000), (150, 200, "crash", 0),
                                                          (200, 200, "auto", 2_000), (100_000, None, "max", 1_000_000)])  # fmt: skip
async def test_auto_cobro_y_tope_se_cumplen_sin_que_el_jugador_este_conectado(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, x: int, auto: int | None, close: str, paid: int
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, x)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock, auto=auto)
    clock.at(cr.closing(x, auto)[1] + cr.GRACE_MS + 100_000)  # vuelve mucho después
    s = (await client.get(f"{C}/active")).json()["round"]
    assert (s["id"], s["close"], s["payout"]) == (rid, close, paid), s
    assert (await client.get(f"{C}/active")).json()["round"] is None
    available, reserved, surplus, _ = await balances(p["uid"])
    assert reserved == 0 and available + surplus == 9_000 + paid
    await consistent()


async def test_pedir_cobro_despues_del_auto_cobro_entrega_el_auto_no_un_valor_mayor(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 800)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock, auto=200)
    clock.at(ms_for(600))
    done = (await cashout(client, p, rid)).json()
    assert (done["close"], done["cashed_x100"], done["payout"]) == ("auto", 200, 2_000)


async def test_recuperacion_tras_reinicio_y_abandono_sin_reembolsos(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 300)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock)
    clock.at(ms_for(150))
    done = await get_engine().recover_stuck(0)  # ronda todavía en vuelo: no se toca ni se reembolsa
    assert done["refunded"] == 0
    assert (await look(client, rid))["phase"] == "flying"
    clock.at(cr.crash_ms(300) + cr.GRACE_MS + 1)
    assert (await get_engine().recover_stuck(0))["refunded"] == 0  # «reinicio»: todo sale de la base de datos
    s = await look(client, rid)
    assert (s["close"], s["payout"]) == ("crash", 0)
    assert (await balances(p["uid"]))[:3] == (9_000, 0, 0)
    await consistent()


async def test_fallo_al_liquidar_un_cobro_se_completa_sin_perderlo_ni_duplicarlo(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 600)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock)
    clock.at(ms_for(220))
    expected = 1_000 * cr.multiplier_at(ms_for(220)) // 100
    repair = break_settlement(monkeypatch)
    with pytest.raises(RuntimeError):
        await cashout(client, p, rid)
    repair()
    clock.at(cr.crash_ms(600) + 60_000)  # el cobro quedó registrado a tiempo: la caída posterior no lo anula
    s = await look(client, rid)
    assert (s["close"], s["payout"]) == ("manual", expected)
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    await consistent()


async def test_una_ronda_abierta_idempotencia_limites_y_saldo(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 5_000)
    for body in ({"bet": 150}, {"bet": 99}, {"bet": 5_100}, {"bet": 100, "auto_cashout_x100": 100},
                 {"bet": 100, "auto_cashout_x100": 100_001}, {"bet": 100, "auto_cashout_x100": 2.5},
                 {"bet": 100, "crash_x100": 100_000}, {"bet": 100, "multiplier_x100": 900}, {"bet": "100"}):  # fmt: skip
        r = await client.post(f"{C}/rounds", json=body, headers=hdr(p))
        assert r.status_code in (400, 422), (body, r.text)
    assert await count("SELECT count(*) FROM game_rounds") == 0
    key = f"k-{uuid.uuid4().hex[:20]}"
    out = await asyncio.gather(*[bet(client, p, 500, 300, key) for _ in range(6)])
    assert all(o.status_code == 200 for o in out), [o.text for o in out]
    assert len({o.json()["id"] for o in out}) == 1
    r = await bet(client, p, 500, 400, key)
    assert r.status_code == 422 and r.json()["error"]["code"] == "idempotency_conflict"
    r = await bet(client, p, 100)
    assert r.status_code == 409 and r.json()["error"]["code"] == "open_round_exists"
    assert (await balances(p["uid"]))[:3] == (9_500, 500, 0)
    await spend(p["uid"], 9_500)


async def test_sin_saldo_no_hay_ronda(client: httpx.AsyncClient) -> None:
    p = await ready(client)
    await spend(p["uid"], 9_950)
    r = await bet(client, p, 100)
    assert r.status_code == 409 and r.json()["error"]["code"] == "insufficient_funds"
    assert await count("SELECT count(*) FROM game_rounds") == 0


async def test_rondas_ajenas_csrf_cuerpo_ignorado_y_ruta_por_pasos(
    client: httpx.AsyncClient,
    make_client,
    monkeypatch: pytest.MonkeyPatch,  # type: ignore[no-untyped-def]
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 900)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock)
    clock.at(ms_for(150))
    async with make_client() as other:
        q = await player(other)
        for r in (await cashout(other, q, rid), await other.get(f"{C}/rounds/{rid}")):
            assert r.status_code == 404, r.text
        assert (await other.get(f"{C}/active")).json()["round"] is None
    assert (await client.post(f"{C}/rounds/{rid}/cashout")).status_code == 403
    for body in ({"action": "HIT", "step": 0}, {"action": "STAND", "step": 0}):
        r = await client.post(f"{G}/hands/{rid}/actions", json=body, headers=p["csrf"])
        assert r.status_code in (400, 409, 422), (r.status_code, r.text)
    assert await count("SELECT count(*) FROM game_round_actions") == 0
    forged = await client.post(f"{C}/rounds/{rid}/cashout", json={"multiplier_x100": 90_000, "elapsed_ms": 99_999},
                               headers=p["csrf"])  # fmt: skip
    assert forged.status_code == 200 and forged.json()["cashed_x100"] == cr.multiplier_at(ms_for(150))


async def test_con_el_reloj_real_de_postgresql(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin sustituir el reloj (solo el punto de caída): cuenta atrás, cobro en vuelo y otra ronda que cae sola."""
    p = await ready(client)
    wanted, by_draw = [5_000], {}  # type: ignore[var-annotated]
    # cada sorteo conserva SU punto: al verificar, la ronda se reproduce con el mismo con el que se jugó
    monkeypatch.setattr(cr, "crash_point", lambda u: by_draw.setdefault(u, wanted[0]))
    rid = (await bet(client, p, 100)).json()["id"]
    await asyncio.sleep(cr.COUNTDOWN_MS / 1000 + 0.8)
    s = await look(client, rid)
    assert s["phase"] == "flying" and 101 <= s["multiplier_x100"] < 200
    done = (await cashout(client, p, rid)).json()
    assert s["multiplier_x100"] <= done["cashed_x100"] <= 220 and done["payout"] == done["cashed_x100"]
    wanted[0] = 101
    second = (await bet(client, p, 100)).json()["id"]
    await asyncio.sleep((cr.COUNTDOWN_MS + cr.crash_ms(101) + cr.GRACE_MS) / 1000 + 0.4)
    assert (await look(client, second))["close"] == "crash"
    await consistent()  # con la misma función de distribución con la que se jugaron


async def test_rondas_con_el_sorteo_real_se_verifican_de_forma_independiente_d06(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    clock = Clock(monkeypatch)
    ids = []
    for i in range(10):
        auto = 150 if i % 2 else None
        rid = await opened(client, p, clock, amount=100, auto=auto)
        x = await _x_of(rid)
        if i % 4 == 0 and x >= 120:
            clock.at(ms_for(110))
            assert (await cashout(client, p, rid)).status_code == 200
        else:
            clock.at(cr.closing(x, auto)[1] + cr.GRACE_MS + 1)
            assert (await look(client, rid))["phase"] == "finished"
        ids.append(rid)
    clock.rid = None
    proof = (await client.get(f"{G}/fairness/rounds/{ids[0]}")).json()
    assert proof["seed"] is None and proof["rng_trace"] is None and VC.verify(proof)
    assert (await client.post(f"{G}/fairness/rotate", headers=p["csrf"])).status_code == 200
    for rid in ids:
        proof = (await client.get(f"{G}/fairness/rounds/{rid}")).json()
        assert VC.verify(proof) == [], (rid, VC.verify(proof))
    assert any("pago" in x for x in VC.verify({**proof, "payout": proof["payout"] + 1}))
    assert any("caida" in x for x in VC.verify({**proof, "result": {**proof["result"], "crash_x100": 99_999}}))
    assert VC.verify({**proof, "actions": ["MAX"]})
    assert any("compromiso" in x for x in VC.verify({**proof, "seed": "00" * 32}))
    await consistent()


async def _x_of(rid: str) -> int:
    from tests.arcade_helpers import inner_state

    return int((await inner_state(rid)).x)


@pytest.mark.parametrize("delay", [0.8, 3.2])
async def test_un_cobro_recibido_a_tiempo_no_se_pierde_aunque_el_servidor_tarde_en_atenderlo(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch, delay: float
) -> None:
    """R-20: llega 600 ms ANTES de la caída y el servidor tarda `delay` s (con 3.2 s ya pasó la caída y su margen de
    2 s) mientras otras consultas piden el estado. Debe cobrarse al multiplicador de la LLEGADA."""
    p = await ready(client)
    fix_point(monkeypatch, 250)
    real_clock = CrashService._clock  # noqa: SLF001
    live: dict[str, object] = {}

    async def clock(service: CrashService):  # type: ignore[no-untyped-def]
        if "base" not in live:
            return await real_clock(service)
        return live["base"] + timedelta(seconds=time.monotonic() - live["t0"])  # type: ignore[operator]

    monkeypatch.setattr(CrashService, "_clock", clock)
    rid = (await bet(client, p)).json()["id"]
    async with get_sessionmaker()() as db:
        created = (
            await db.execute(text("SELECT created_at FROM game_rounds WHERE id = :r"), {"r": uuid.UUID(rid)})
        ).scalar_one()
    arrival_ms = cr.crash_ms(250) - 600  # milisegundos desde el despegue en el momento de llegar el cobro
    real_hit = ratelimit.hit
    waiting = asyncio.Event()

    async def slow_hit(key: str, **kw):  # type: ignore[no-untyped-def]
        if key.startswith("arcade:act:"):
            waiting.set()
            await asyncio.sleep(delay)
        return await real_hit(key, **kw)

    monkeypatch.setattr(ratelimit, "hit", slow_hit)
    live.update(base=created + timedelta(milliseconds=cr.COUNTDOWN_MS + arrival_ms), t0=time.monotonic())
    pending = asyncio.create_task(cashout(client, p, rid))
    await waiting.wait()
    while not pending.done():  # la interfaz sigue consultando: nadie puede cerrar la ronda por delante del cobro
        await look(client, rid)
        await asyncio.sleep(0.2)
    r = await pending
    assert r.status_code == 200, r.text
    done = r.json()
    assert done["close"] == "manual" and done["crash_x100"] == 250
    assert cr.multiplier_at(arrival_ms) <= done["cashed_x100"] <= cr.multiplier_at(arrival_ms + 400) < 250
    assert done["payout"] == 1_000 * done["cashed_x100"] // 100
    assert not crash_service._IN_FLIGHT  # noqa: SLF001
    await consistent()


async def test_la_marca_de_cobro_en_curso_no_se_queda_pegada(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    p = await ready(client)
    fix_point(monkeypatch, 250)
    clock = Clock(monkeypatch)
    rid = await opened(client, p, clock)
    assert (await cashout(client, p, rid)).status_code == 409  # muy pronto
    assert (await cashout(client, p, str(uuid.uuid4()))).status_code == 404
    assert (await client.post(f"{C}/rounds/{rid}/cashout")).status_code in (401, 403)  # sin testigo CSRF
    assert not crash_service._IN_FLIGHT  # noqa: SLF001
    clock.at(cr.crash_ms(250) + cr.GRACE_MS)
    assert (await look(client, rid))["close"] == "crash"  # el cierre automático sigue funcionando
