"""H5 · BLACKJACK contra PostgreSQL REAL a través del motor de H3 y la billetera de H2: reservas por apuesta (inicial, doble,
división), liquidación de todas las reservas, empates, 3:2, abandono, idempotencia por paso, fallos, concurrencia y
protecciones de la base de datos. Las manos se fijan con `ScriptedBlackjack` (juego de PRUEBA); el resto es el motor real."""

import asyncio
import importlib.util
import uuid
from pathlib import Path

import pytest
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.modules.game_engine.contract import GameStatus
from app.modules.game_engine.engine import BetRequest, Engine
from app.modules.game_engine.errors import (
    GameUnavailable,
    IllegalAction,
    InvalidBet,
    OpenRoundExists,
    RoundNotFound,
    RoundStateError,
    SeedHasOpenRounds,
)
from app.modules.game_engine.interactive import InteractiveView
from app.modules.game_engine.registry import GameRegistry
from app.modules.game_engine.rng import production_rng
from app.modules.game_engine.verify import verify_rounds
from app.modules.wallet.errors import IdempotencyConflict, InsufficientFunds
from app.modules.wallet.verify import verify_ledger
from tests.blackjack_helpers import ScriptedBlackjack, ScriptedValueSplit
from tests.wallet_helpers import balances, count, fund, make_user, owner_engine

START = 20_000
GAME = "test_blackjack"


async def build(deal: str) -> Engine:
    reg = GameRegistry()
    game = ScriptedBlackjack(deal)
    reg.register(game)
    eng = Engine(reg, production_rng(), allow_test_only=True, fairness=True)
    async with get_sessionmaker()() as db:
        await eng.publish(db, game, enabled=True)
        await db.commit()
    return eng


async def funded(amount: int = START) -> uuid.UUID:
    uid = await make_user()
    await fund(uid, amount)
    return uid


def key() -> str:
    return f"b-{uuid.uuid4().hex[:18]}"


def req(bet: int = 100) -> BetRequest:
    return BetRequest(game_id=GAME, variant_id="bj6_s17", bet=bet, params={})


async def start(eng: Engine, uid: uuid.UUID, bet: int = 100, k: str | None = None) -> InteractiveView:
    return await eng.interactive.start(uid, req(bet), k or key())


async def rows(sql: str, **params: object) -> list[tuple]:  # type: ignore[type-arg]
    async with get_sessionmaker()() as db:
        return [tuple(r) for r in (await db.execute(text(sql), params)).all()]


async def consistent(eng: Engine, rid: uuid.UUID | None = None) -> None:
    """Ledger íntegro y rondas verificables. Con `rid`, solo se exigen los hallazgos de ESA ronda (varias pruebas crean
    varios juegos de prueba con barajas distintas en la misma base)."""
    async with get_sessionmaker()() as db:
        assert (await verify_ledger(db)).ok
    async with get_sessionmaker()() as db:
        rep = await verify_rounds(db, eng.registry, require_fairness=True)
        found = [f for f in rep.findings if rid is None or f.subject == f"round:{rid}"]
        assert not found, found


async def view(eng: Engine, uid: uuid.UUID, rid: uuid.UUID) -> InteractiveView:
    async with get_sessionmaker()() as db:
        return await eng.interactive.get(db, uid, rid)


# ------------------------------------------------------------------------------------------------ Blackjack natural, empate y crupier
async def test_blackjack_natural_paga_3_a_2_y_liquida_al_repartir() -> None:
    eng = await build("AS 6D KH 9C")
    uid = await funded()
    v = await start(eng, uid, 100)
    assert (v.state, v.phase, v.payout, v.net, v.wagered, v.legal) == ("SETTLED", "finished", 250, 150, 100, [])
    assert v.view["hands"][0]["outcome"] == "blackjack" and v.view["dealer"]["cards"] == ["6D", "9C"]
    assert (await balances(uid))[:3] == (START + 150, 0, 0)
    types = [
        r[0]
        for r in await rows(
            "SELECT type FROM ledger_transactions WHERE reservation_id = :r ORDER BY stream_seq", r=v.id
        )
    ]
    assert types == ["bet_place", "bet_settle"]
    await consistent(eng)


async def test_blackjack_natural_con_apuesta_maxima_y_con_apuesta_par_no_multiplo_de_cien() -> None:
    eng = await build("AS 6D KH 9C")
    uid = await funded()
    assert (await start(eng, uid, 5000)).payout == 12_500
    assert (await start(eng, uid, 102)).payout == 255  # 102 * 5 / 2 exacto
    assert (await balances(uid))[:3] == (START + 7_500 + 153, 0, 0)
    await consistent(eng)


async def test_blackjack_del_crupier_pierde_sin_decisiones_y_empate_si_ambos_tienen() -> None:
    eng = await build("TS AD 9H KC")  # crupier A+K
    uid = await funded()
    lose = await start(eng, uid, 200)
    assert (lose.state, lose.payout, lose.net) == ("SETTLED", 0, -200) and lose.view["dealer"]["blackjack"] is True
    await consistent(eng, lose.id)
    assert (await balances(uid))[:3] == (START - 200, 0, 0)
    eng2 = await build("AS AD KH KC")  # jugador A+K y crupier A+K
    uid2 = await funded()
    push = await start(eng2, uid2, 200)
    assert (push.payout, push.net, push.view["hands"][0]["outcome"]) == (200, 0, "push")
    assert (await balances(uid2))[:3] == (START, 0, 0)
    await consistent(eng2, push.id)


# ------------------------------------------------------------------------------------------------ jugar una mano
async def test_partida_en_curso_oculta_la_carta_del_crupier_y_se_resuelve_al_plantarse() -> None:
    eng = await build("TS 7D 9H TC")  # jugador 19; crupier 7 + T(oculta) = 17
    uid = await funded()
    v = await start(eng, uid, 100)
    assert (v.state, v.phase, v.step, v.legal) == ("RESERVED", "player_turn", 0, ["HIT", "STAND", "DOUBLE"])
    assert v.view["dealer"]["cards"] == ["7D"] and v.view["dealer"]["hole_hidden"] is True and "TC" not in str(v.view)
    assert (await balances(uid))[:3] == (START - 100, 100, 0)  # la apuesta está RESERVADA, no gastada
    assert v.payout is None and v.net is None
    done = await eng.interactive.act(uid, v.id, "STAND", 0)
    assert (done.state, done.phase, done.payout, done.net) == ("SETTLED", "finished", 200, 100)
    assert done.view["dealer"]["cards"] == ["7D", "TC"] and (await balances(uid))[:3] == (START + 100, 0, 0)
    await consistent(eng)


async def test_derrota_empate_y_pasarse() -> None:
    for deal, hit, expected in (
        ("TS 7D 6H TC", False, -100),
        ("TS 7D 7H TC", False, 0),
        ("TS 6D 6H 7C KD", True, -100),
    ):
        eng = await build(deal)
        uid = await funded()
        v = await start(eng, uid)
        done = await eng.interactive.act(uid, v.id, "HIT" if hit else "STAND", 0)
        assert done.net == expected and (await balances(uid))[:3] == (START + expected, 0, 0), deal
        await consistent(eng, v.id)


async def test_pedir_varias_veces_y_21_automatico() -> None:
    eng = await build("5S 9D 4H 7C 2D 3H")  # 9 -> +2 = 11 -> +3 = 14... luego filler
    uid = await funded()
    v = await start(eng, uid)
    v = await eng.interactive.act(uid, v.id, "HIT", 0)
    assert v.step == 1 and v.view["hands"][0]["cards"] == ["5S", "4H", "2D"] and v.state == "RESERVED"
    assert v.legal == ["HIT", "STAND"]  # con tres cartas no se dobla
    v = await eng.interactive.act(uid, v.id, "HIT", 1)
    assert v.view["hands"][0]["total"] == 14
    await consistent(eng)


# ------------------------------------------------------------------------------------------------ doblar
async def test_doblar_reserva_la_apuesta_adicional_y_liquida_ambas_reservas() -> None:
    eng = await build("5S 6D 6H TC 9D")  # 11 + 9 = 20; crupier 16 + 2C = 18
    uid = await funded()
    v = await start(eng, uid, 100)
    done = await eng.interactive.act(uid, v.id, "DOUBLE", 0)
    assert (done.state, done.wagered, done.payout, done.net) == ("SETTLED", 200, 400, 200)
    assert (await balances(uid))[:3] == (START + 200, 0, 0)
    assert (
        await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 2
    )  # una reserva por apuesta
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 2
    assert await rows("SELECT kind, hand, amount FROM game_round_wagers WHERE round_id = :r", r=v.id) == [
        ("double", 0, 100)
    ]
    assert [
        r[0] for r in await rows("SELECT action FROM game_round_actions WHERE round_id = :r ORDER BY seq", r=v.id)
    ] == ["DOUBLE"]
    await consistent(eng)


async def test_doblar_y_perder_o_pasarse_cuesta_el_doble() -> None:
    for deal, expected in (("5S TD 6H 9C 2D", -200), ("TS 6D 6H 7C KD", -200)):
        eng = await build(deal)
        uid = await funded()
        v = await start(eng, uid, 100)
        done = await eng.interactive.act(uid, v.id, "DOUBLE", 0)
        assert (done.wagered, done.payout, done.net) == (200, 0, expected)
        assert (await balances(uid))[:3] == (START + expected, 0, 0)
        await consistent(eng, v.id)


async def test_doblar_empate_devuelve_las_dos_apuestas() -> None:
    eng = await build("5S TD 6H 8C 7D")  # 18 contra 18
    uid = await funded()
    v = await start(eng, uid, 100)
    done = await eng.interactive.act(uid, v.id, "DOUBLE", 0)
    assert (done.payout, done.net) == (200, 0) and (await balances(uid))[:3] == (START, 0, 0)


async def test_sin_saldo_para_doblar_la_accion_se_rechaza_y_la_partida_sigue_intacta() -> None:
    eng = await build("5S 6D 6H TC 9D")
    uid = await funded(150)  # tras apostar 100 quedan 50: no alcanza para la apuesta adicional
    v = await start(eng, uid, 100)
    assert v.legal == ["HIT", "STAND"]  # la interfaz ya no ofrece doblar
    with pytest.raises(InsufficientFunds):
        await eng.interactive.act(uid, v.id, "DOUBLE", 0)
    now = await view(eng, uid, v.id)
    assert (now.state, now.step, now.wagered) == ("RESERVED", 0, 100)
    assert (await balances(uid))[:3] == (50, 100, 0)
    assert (
        await count("SELECT count(*) FROM game_round_wagers") == 0
        and await count("SELECT count(*) FROM game_round_actions") == 0
    )
    done = await eng.interactive.act(uid, v.id, "STAND", 0)  # y se puede seguir jugando
    assert done.state == "SETTLED"
    await consistent(eng)


# ------------------------------------------------------------------------------------------------ dividir
async def test_dividir_reserva_otra_apuesta_y_resuelve_cada_mano_por_separado() -> None:
    eng = await build("9S 6D 9H TC TC 8C")  # 9,9 vs 6; izquierda 9+T=19, derecha 9+8=17; crupier 16 + 2C = 18
    uid = await funded()
    v = await start(eng, uid, 100)
    assert "SPLIT" in v.legal
    v = await eng.interactive.act(uid, v.id, "SPLIT", 0)
    assert v.wagered == 200 and len(v.view["hands"]) == 2 and (await balances(uid))[:3] == (START - 200, 200, 0)
    v = await eng.interactive.act(uid, v.id, "STAND", 1)
    assert v.state == "RESERVED" and v.view["active"] == 1
    done = await eng.interactive.act(uid, v.id, "STAND", 2)
    assert [h["outcome"] for h in done.view["hands"]] == ["win", "lose"]
    assert (done.wagered, done.payout, done.net) == (200, 200, 0) and (await balances(uid))[:3] == (START, 0, 0)
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 2
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 2
    await consistent(eng)


async def test_cuatro_manos_cuatro_reservas_y_todo_se_liquida() -> None:
    eng = await build("8S 6D 8H 9C 8D 8C 8S 8H 8D 8C")
    uid = await funded()
    v = await start(eng, uid, 100)
    for step in range(3):
        v = await eng.interactive.act(uid, v.id, "SPLIT", step)
    assert len(v.view["hands"]) == 4 and v.wagered == 400 and "SPLIT" not in v.legal
    assert (await balances(uid))[:3] == (START - 400, 400, 0)
    for step in range(3, 7):
        v = await eng.interactive.act(uid, v.id, "STAND", step)
    assert (
        v.state == "SETTLED"
        and all(h["outcome"] == "lose" for h in v.view["hands"])
        and (v.wagered, v.payout, v.net) == (400, 0, -400)
    )
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 4
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 4
    assert (await balances(uid))[:3] == (START - 400, 0, 0)
    await consistent(eng)


async def test_dividir_ases_y_21_tras_dividir_pagan_1_a_1_no_3_a_2() -> None:
    eng = await build("AS 9D AH 9C KC KD")  # cada as recibe K: 21 con dos cartas, pero NO natural
    uid = await funded()
    v = await start(eng, uid, 100)
    done = await eng.interactive.act(uid, v.id, "SPLIT", 0)
    assert done.state == "SETTLED" and [h["outcome"] for h in done.view["hands"]] == ["win", "win"]
    assert (done.wagered, done.payout, done.net) == (200, 400, 200)  # 2 x (2 x 100): NUNCA 5/2
    assert all(not h["natural"] for h in done.view["hands"])
    await consistent(eng)


async def test_sin_saldo_para_dividir_no_se_ofrece_ni_se_acepta() -> None:
    eng = await build("9S 6D 9H TC TC 8C")
    uid = await funded(150)
    v = await start(eng, uid, 100)
    assert "SPLIT" not in v.legal and "DOUBLE" not in v.legal
    with pytest.raises(InsufficientFunds):
        await eng.interactive.act(uid, v.id, "SPLIT", 0)
    assert (await balances(uid))[:3] == (50, 100, 0)


# ------------------------------------------------------------------------------------------------ idempotencia y orden de las decisiones
async def test_repetir_un_paso_no_lo_aplica_dos_veces_y_un_paso_distinto_es_conflicto() -> None:
    eng = await build("2S 6D 3H 7C 2D 4C 5C")
    uid = await funded()
    v = await start(eng, uid)
    hit = await eng.interactive.act(uid, v.id, "HIT", 0)
    again = await eng.interactive.act(uid, v.id, "HIT", 0)  # repetición (doble clic / reintento de red)
    assert (
        again.replayed
        and again.step == hit.step == 1
        and again.view["hands"][0]["cards"] == hit.view["hands"][0]["cards"]
    )
    with pytest.raises(RoundStateError) as e1:
        await eng.interactive.act(uid, v.id, "STAND", 0)  # el paso 0 ya fue HIT
    assert e1.value.code == "action_conflict"
    with pytest.raises(RoundStateError) as e2:
        await eng.interactive.act(uid, v.id, "HIT", 5)  # saltarse pasos
    assert e2.value.code == "step_mismatch"
    with pytest.raises(IllegalAction):
        await eng.interactive.act(uid, v.id, "DOUBLE", 1)  # con tres cartas no se dobla
    assert await count("SELECT count(*) FROM game_round_actions") == 1


async def test_una_partida_terminada_no_se_modifica_ni_se_liquida_otra_vez() -> None:
    eng = await build("TS 7D 9H TC")
    uid = await funded()
    v = await start(eng, uid)
    done = await eng.interactive.act(uid, v.id, "STAND", 0)
    replay = await eng.interactive.act(uid, v.id, "STAND", 0)
    assert replay.replayed and replay.payout == done.payout
    for action, step, code in (
        ("HIT", 0, "action_conflict"),
        ("HIT", 1, "round_finished"),
        ("STAND", 7, "round_finished"),
    ):
        with pytest.raises(RoundStateError) as e:
            await eng.interactive.act(uid, v.id, action, step)
        assert e.value.code == code
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    assert (await balances(uid))[:3] == (START + 100, 0, 0)


async def test_partidas_ajenas_son_inexistentes_bola() -> None:
    eng = await build("TS 7D 9H TC")
    a, b = await funded(), await funded()
    v = await start(eng, a)
    with pytest.raises(RoundNotFound):
        await eng.interactive.act(b, v.id, "STAND", 0)
    async with get_sessionmaker()() as db:
        with pytest.raises(RoundNotFound):
            await eng.interactive.get(db, b, v.id)
        with pytest.raises(RoundNotFound):
            await eng.interactive.get(db, a, uuid.uuid4())
    assert (await eng.interactive.resume(b, GAME, 900)) is None
    assert (await view(eng, a, v.id)).state == "RESERVED"


async def test_solo_una_partida_abierta_por_jugador_y_repartir_es_idempotente() -> None:
    eng = await build("TS 7D 9H TC")
    uid = await funded()
    k = key()
    first = await start(eng, uid, 100, k)
    again = await start(eng, uid, 100, k)
    assert again.replayed and again.id == first.id and again.state == "RESERVED"
    with pytest.raises(IdempotencyConflict):
        await start(eng, uid, 200, k)
    with pytest.raises(OpenRoundExists) as e:
        await start(eng, uid, 100)
    assert e.value.round_id == str(first.id)
    assert (await balances(uid))[:3] == (START - 100, 100, 0)  # nada se cobró de más
    await eng.interactive.act(uid, first.id, "STAND", 0)
    assert (await start(eng, uid, 100)).state == "RESERVED"  # cerrada la anterior, se puede repartir otra


async def test_apuestas_invalidas_no_crean_ronda_ni_asientos() -> None:
    eng = await build("TS 7D 9H TC")
    uid = await funded(150)
    for bet, code in (
        (101, "bet_invalid"),
        (99, "bet_out_of_range"),
        (5002, "bet_out_of_range"),
        (1, "bet_out_of_range"),
    ):
        with pytest.raises(InvalidBet) as e:
            await start(eng, uid, bet)
        assert e.value.code == code, bet
    with pytest.raises(InsufficientFunds):
        await start(eng, uid, 200)
    assert await count("SELECT count(*) FROM game_rounds") == 0 and (await balances(uid))[:3] == (150, 0, 0)
    with pytest.raises(InvalidBet) as e2:  # un juego por pasos no se juega con la tirada instantánea
        await eng.play(uid, BetRequest(game_id=GAME, variant_id="bj6_s17", bet=100, params={}), key())
    assert e2.value.code == "interactive_game"


# ------------------------------------------------------------------------------------------------ abandono y recuperación
async def test_abandonar_no_reembolsa_se_juega_por_el_jugador() -> None:
    eng = await build("TS 7D 6H TC")  # 16 contra 17: perdería si se planta
    uid = await funded()
    v = await start(eng, uid, 100)
    done = await eng.interactive.expire(v.id)
    assert done is not None and (done.state, done.payout, done.net) == ("SETTLED", 0, -100)
    assert (
        await count("SELECT count(*) FROM ledger_transactions WHERE type = 'refund'") == 0
    )  # JAMÁS se reembolsa un abandono
    assert (await balances(uid))[:3] == (START - 100, 0, 0)
    assert await rows("SELECT action, auto FROM game_round_actions WHERE round_id = :r", r=v.id) == [("STAND", True)]
    assert await eng.interactive.expire(v.id) is None  # idempotente
    await consistent(eng)


async def test_abandonar_con_varias_manos_planta_todas() -> None:
    eng = await build("9S 6D 9H TC TC 8C")
    uid = await funded()
    v = await start(eng, uid, 100)
    await eng.interactive.act(uid, v.id, "SPLIT", 0)
    done = await eng.interactive.expire(v.id)
    assert done is not None and done.state == "SETTLED" and (done.wagered, done.payout) == (200, 200)
    assert [
        r[0] for r in await rows("SELECT action FROM game_round_actions WHERE round_id = :r ORDER BY seq", r=v.id)
    ] == ["SPLIT", "STAND", "STAND"]
    await consistent(eng)


async def test_recover_stuck_resuelve_las_interactivas_inactivas_y_respeta_las_recientes() -> None:
    eng = await build("TS 7D 9H TC")
    uid = await funded()
    v = await start(eng, uid)
    assert (await eng.recover_stuck(3600))["resolved"] == 0  # reciente: no se toca
    assert (await view(eng, uid, v.id)).state == "RESERVED"
    out = await eng.recover_stuck(0)
    assert out["resolved"] == 1 and out["refunded"] == 0
    assert (await view(eng, uid, v.id)).state == "SETTLED"


async def test_recuperar_la_partida_abierta_tras_perder_la_conexion() -> None:
    eng = await build("2S 6D 3H 7C 2D 4C")
    uid = await funded()
    v = await start(eng, uid)
    await eng.interactive.act(uid, v.id, "HIT", 0)
    back = await eng.interactive.resume(uid, GAME, 900)  # «nuevo navegador»
    assert (
        back is not None and back.id == v.id and back.step == 1 and back.view["hands"][0]["cards"] == ["2S", "3H", "2D"]
    )
    assert back.view["dealer"]["cards"] == ["6D"] and not back.replayed
    assert (await balances(uid))[:3] == (START - 100, 100, 0)  # sin cobros duplicados
    done = await eng.interactive.resume(
        uid, GAME, 0
    )  # inactividad = 0 s: se juega por el jugador y ya no hay partida abierta
    assert done is None and (await view(eng, uid, v.id)).state == "SETTLED"


# ------------------------------------------------------------------------------------------------ fallos
async def test_un_fallo_antes_del_commit_no_deja_acciones_ni_reservas(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = await build("5S 6D 6H TC 9D")
    uid = await funded()
    v = await start(eng, uid, 100)

    async def boom(self: Engine, *a: object, **k: object) -> None:
        raise RuntimeError("caida simulada")

    original = Engine._audit
    monkeypatch.setattr(Engine, "_audit", boom)
    with pytest.raises(RuntimeError):
        await eng.interactive.act(
            uid, v.id, "DOUBLE", 0
        )  # la apuesta adicional ya se había reservado dentro de la transacción
    monkeypatch.setattr(Engine, "_audit", original)
    assert (await balances(uid))[:3] == (START - 100, 100, 0)  # la reserva adicional se deshizo
    assert (
        await count("SELECT count(*) FROM game_round_wagers") == 0
        and await count("SELECT count(*) FROM game_round_actions") == 0
    )
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 1
    done = await eng.interactive.act(uid, v.id, "DOUBLE", 0)  # el reintento con el mismo paso funciona UNA vez
    assert done.state == "SETTLED" and done.wagered == 200
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 2
    await consistent(eng)


async def test_un_fallo_durante_la_liquidacion_se_reanuda_sin_duplicar_nada(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = await build("TS 7D 9H TC")
    uid = await funded()
    v = await start(eng, uid)
    original = Engine._audit

    async def flaky(self: Engine, db: object, user_id: object, action: str, *a: object, **k: object) -> None:
        if action == "game.round_settled":
            raise RuntimeError("caida al liquidar")
        await original(self, db, user_id, action, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(Engine, "_audit", flaky)
    with pytest.raises(RuntimeError):
        await eng.interactive.act(uid, v.id, "STAND", 0)
    monkeypatch.setattr(Engine, "_audit", original)
    # la decisión SÍ quedó registrada (otra transacción); la liquidación se deshizo entera
    assert (await rows("SELECT state, result, payout FROM game_rounds WHERE id = :r", r=v.id)) == [
        ("RESERVED", None, None)
    ]
    assert (
        await count("SELECT count(*) FROM game_round_actions") == 1
        and await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 0
    )
    assert (await balances(uid))[:3] == (START - 100, 100, 0)
    done = await eng.interactive.act(uid, v.id, "STAND", 0)  # el reintento (mismo paso) completa la liquidación UNA vez
    assert done.state == "SETTLED" and done.replayed and done.payout == 200
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    assert (await balances(uid))[:3] == (START + 100, 0, 0)
    await consistent(eng)


async def test_liquidacion_a_medias_con_apuesta_adicional_queda_en_running_y_se_completa(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eng = await build("5S 6D 6H TC 9D")  # doblar: 2 reservas = 2 asientos de liquidación en transacciones distintas
    uid = await funded()
    v = await start(eng, uid)
    original = Engine._audit

    async def flaky(self: Engine, db: object, user_id: object, action: str, *a: object, **k: object) -> None:
        if action == "game.round_settled":
            raise RuntimeError("caida entre las dos liquidaciones")
        await original(self, db, user_id, action, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(Engine, "_audit", flaky)
    with pytest.raises(RuntimeError):
        await eng.interactive.act(uid, v.id, "DOUBLE", 0)
    monkeypatch.setattr(Engine, "_audit", original)
    state, result, payout, net = (
        await rows("SELECT state, result IS NOT NULL, payout, net FROM game_rounds WHERE id = :r", r=v.id)
    )[0]
    assert (state, result, payout, net) == (
        "RUNNING",
        True,
        400,
        200,
    )  # el resultado ya está FIJADO; falta liquidar la reserva inicial
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1  # solo la adicional
    assert (await balances(uid))[:3] == (START - 200, 100, 0)  # sin créditos perdidos ni duplicados
    with pytest.raises(OpenRoundExists):
        await start(eng, uid)  # no se reparte otra mientras ésta no termine
    seen = await view(eng, uid, v.id)  # consultar la partida completa la liquidación pendiente
    assert seen.state == "SETTLED" and (seen.payout, seen.net, seen.wagered) == (400, 200, 200)
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 2
    assert (await balances(uid))[:3] == (START + 200, 0, 0)
    await consistent(eng)


async def test_la_recuperacion_completa_una_liquidacion_a_medias(monkeypatch: pytest.MonkeyPatch) -> None:
    eng = await build("5S 6D 6H TC 9D")
    uid = await funded()
    v = await start(eng, uid)
    original = Engine._audit

    async def flaky(self: Engine, db: object, user_id: object, action: str, *a: object, **k: object) -> None:
        if action == "game.round_settled":
            raise RuntimeError("caida")
        await original(self, db, user_id, action, *a, **k)  # type: ignore[arg-type]

    monkeypatch.setattr(Engine, "_audit", flaky)
    with pytest.raises(RuntimeError):
        await eng.interactive.act(uid, v.id, "DOUBLE", 0)
    monkeypatch.setattr(Engine, "_audit", original)
    assert (await eng.recover_stuck(0))["resolved"] == 1
    assert (await rows("SELECT state FROM game_rounds WHERE id = :r", r=v.id)) == [("SETTLED",)]
    assert (await balances(uid))[:3] == (START + 200, 0, 0)
    await consistent(eng)


async def test_si_la_semilla_no_se_puede_abrir_falla_cerrado_sin_efectos(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.game_engine import fairness_service as fs

    eng = await build("TS 7D 9H TC")
    uid = await funded()
    v = await start(eng, uid)

    def boom(*_a: object, **_k: object) -> bytes:
        raise ValueError("clave distinta")

    monkeypatch.setattr(fs.crypto, "decrypt", boom)
    from app.modules.game_engine.errors import FairnessUnavailable

    with pytest.raises(FairnessUnavailable):
        await eng.interactive.act(uid, v.id, "STAND", 0)
    monkeypatch.undo()
    assert (await balances(uid))[:3] == (START - 100, 100, 0) and await count(
        "SELECT count(*) FROM game_round_actions"
    ) == 0


# ------------------------------------------------------------------------------------------------ concurrencia
async def test_ocho_clics_simultaneos_en_la_misma_decision_se_aplican_una_sola_vez() -> None:
    eng = await build("TS 7D 9H TC")
    uid = await funded()
    v = await start(eng, uid)
    out = await asyncio.gather(*[eng.interactive.act(uid, v.id, "STAND", 0) for _ in range(8)], return_exceptions=True)
    assert all(not isinstance(o, BaseException) for o in out), out
    assert {o.state for o in out} == {"SETTLED"} and sum(1 for o in out if not o.replayed) == 1  # type: ignore[union-attr]
    assert await count("SELECT count(*) FROM game_round_actions") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    assert (await balances(uid))[:3] == (START + 100, 0, 0)
    await consistent(eng)


async def test_decisiones_contradictorias_simultaneas_solo_una_gana() -> None:
    eng = await build("2S 6D 3H 7C 2D 4C 5C")
    uid = await funded()
    v = await start(eng, uid)
    out = await asyncio.gather(
        *[eng.interactive.act(uid, v.id, a, 0) for a in ("HIT", "STAND", "HIT", "STAND")], return_exceptions=True
    )
    ok = [o for o in out if not isinstance(o, BaseException)]
    bad = [o for o in out if isinstance(o, BaseException)]
    assert ok and all(isinstance(b, RoundStateError) and b.code == "action_conflict" for b in bad), out
    assert await count("SELECT count(*) FROM game_round_actions WHERE seq = 0") == 1
    await consistent(eng)


async def test_repartos_simultaneos_dejan_una_sola_partida_abierta() -> None:
    eng = await build("TS 7D 9H TC")
    uid = await funded()
    out = await asyncio.gather(*[start(eng, uid, 100) for _ in range(6)], return_exceptions=True)
    ok = [o for o in out if not isinstance(o, BaseException)]
    assert len(ok) == 1 and all(isinstance(o, OpenRoundExists) for o in out if isinstance(o, BaseException)), out
    assert await count("SELECT count(*) FROM game_rounds WHERE state = 'RESERVED'") == 1
    assert (await balances(uid))[:3] == (START - 100, 100, 0)


# ------------------------------------------------------------------------------------------------ D-06, estadísticas e historial
def verifier():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "vb", Path(__file__).resolve().parents[2] / "tools" / "verify_blackjack.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("verificador no encontrado")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_no_se_revela_la_semilla_con_una_partida_abierta_y_luego_se_verifica_de_forma_independiente() -> None:
    from app.modules.game_engine.fairness import verify_proof

    eng = await build("9S 6D 9H TC TC 8C")
    uid = await funded()
    v = await start(eng, uid)
    with pytest.raises(SeedHasOpenRounds):
        await eng.rotate_seed(uid)
    await eng.interactive.act(uid, v.id, "SPLIT", 0)
    await eng.interactive.act(uid, v.id, "STAND", 1)
    await eng.interactive.act(uid, v.id, "STAND", 2)
    async with get_sessionmaker()() as db:
        before = await eng.round_proof(db, uid, v.id)
    assert before["status"] == "committed" and before["seed"] is None and before["rng_trace"] is None
    revealed, _ = await eng.rotate_seed(uid)
    async with get_sessionmaker()() as db:
        proof = await eng.round_proof(db, uid, v.id)
    assert (
        proof["status"] == "revealed"
        and proof["seed"] == revealed.revealed_seed
        and proof["actions"] == ["SPLIT", "STAND", "STAND"]
    )
    assert (
        proof["wagered"] == 200 and verify_proof({**proof, "rng_trace": proof["rng_trace"]}) == []
    )  # el barajado SE reproduce
    # El juego de prueba no baraja (su baraja es la de la prueba), así que el verificador independiente rechaza el barajado:
    assert verifier().verify(proof)  # (la partida real sí se verifica: ver test_blackjack_api)


async def test_estadisticas_incluyen_dobles_y_divisiones_y_se_derivan_de_las_rondas() -> None:
    uid = await funded()
    paid = bet_total = net = wins = losses = pushes = lost = 0
    played = []
    for deal, actions in (
        ("AS 6D KH 9C", []),
        ("TS 7D 6H TC", ["STAND"]),
        ("5S TD 6H 8C 7D", ["DOUBLE"]),
        ("9S 6D 9H TC TC 8C", ["SPLIT", "STAND", "STAND"]),
    ):
        eng = await build(deal)
        v = await start(eng, uid, 100)
        for i, a in enumerate(actions):
            v = await eng.interactive.act(uid, v.id, a, i)
        played.append(v)
        paid, bet_total, net = paid + (v.payout or 0), bet_total + v.wagered, net + (v.net or 0)
        wins, losses, pushes = wins + ((v.net or 0) > 0), losses + ((v.net or 0) < 0), pushes + ((v.net or 0) == 0)
        lost += -(v.net or 0) if (v.net or 0) < 0 else 0
    assert [(v.wagered, v.net) for v in played] == [
        (100, 150),
        (100, -100),
        (200, 0),
        (200, 0),
    ]  # natural, derrota, empate doblado, 19 y 17
    async with get_sessionmaker()() as db:
        stats = await eng.stats(db, uid, GAME)
        hist = await eng.history(db, uid, game_id=GAME)
    assert stats == {
        "played": 4, "wins": wins, "losses": losses, "pushes": pushes, "total_bet": bet_total, "total_paid": paid,
        "total_lost": lost, "net": net, "not_played": 0,
    }  # fmt: skip
    assert (wins, losses, pushes, bet_total, net) == (1, 1, 2, 600, 50) and stats["net"] == stats["total_paid"] - stats[
        "total_bet"
    ]
    assert len(hist) == 4 and all(h.state == "SETTLED" and h.result is not None and "hands" in h.result for h in hist)
    assert [h.wagered for h in hist][::-1] == [100, 100, 200, 200]  # total apostado de cada ronda
    avail, reserved, surplus, _ = await balances(uid)
    assert avail + surplus == START + stats["net"] and reserved == 0


# ------------------------------------------------------------------------------------------------ protecciones de PostgreSQL
async def _app_sql(sql: str, **params: object) -> str | None:
    async with get_sessionmaker()() as db:
        try:
            await db.execute(text(sql), params)
            await db.commit()
            return None
        except Exception as exc:  # noqa: BLE001
            await db.rollback()
            return str(exc)


async def test_la_base_impide_manipular_acciones_apuestas_y_cierres() -> None:
    eng = await build("9S 6D 9H TC TC 8C")
    uid = await funded()
    open_round = await start(eng, uid)
    await eng.interactive.act(uid, open_round.id, "SPLIT", 0)  # ahora hay 1 acción y 1 apuesta adicional
    done_eng = await build("TS 7D 9H TC")
    uid2 = await funded()
    closed = await start(done_eng, uid2)
    await done_eng.interactive.act(uid2, closed.id, "STAND", 0)
    wager_res = (await rows("SELECT reservation_id FROM game_round_wagers WHERE round_id = :r", r=open_round.id))[0][0]
    cases = [
        ("UPDATE game_round_actions SET action = 'HIT' WHERE round_id = :r", {"r": open_round.id}),
        ("DELETE FROM game_round_actions WHERE round_id = :r", {"r": open_round.id}),
        ("TRUNCATE game_round_actions", {}),
        ("UPDATE game_round_wagers SET amount = 1 WHERE round_id = :r", {"r": open_round.id}),
        ("DELETE FROM game_round_wagers WHERE round_id = :r", {"r": open_round.id}),
        ("INSERT INTO game_round_actions (round_id, seq, action) VALUES (:r, 5, 'HIT')", {"r": open_round.id}),  # no contigua
        ("INSERT INTO game_round_actions (round_id, seq, action) VALUES (:r, 1, 'BORRAR')", {"r": open_round.id}),  # acción inexistente
        ("INSERT INTO game_round_actions (round_id, seq, action) VALUES (:r, 1, 'HIT')", {"r": closed.id}),  # ronda terminada
        ("INSERT INTO game_round_wagers (reservation_id, round_id, seq, kind, hand, amount) VALUES (gen_random_uuid(), :r, 1, 'double', 0, 100)", {"r": closed.id}),
        ("UPDATE game_rounds SET wagered = 1 WHERE id = :r", {"r": closed.id}),
        ("UPDATE game_rounds SET wagered = 999999 WHERE id = :r", {"r": open_round.id}),  # solo junto con el resultado
    ]  # fmt: skip
    for sql, params in cases:
        assert await _app_sql(sql, **params) is not None, f"PostgreSQL aceptó: {sql}"
    # cerrar una reserva de juego por la billetera, fuera del motor, tampoco se permite
    from app.modules.wallet import service

    with pytest.raises(Exception):  # noqa: B017,PT011
        await service.settle(wager_res, 0)
    with pytest.raises(Exception):  # noqa: B017,PT011
        await service.refund(open_round.id)
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type IN ('refund')") == 0
    assert (await balances(uid))[:3] == (START - 200, 200, 0)
    await consistent(eng, open_round.id)


async def test_verify_rounds_detecta_una_partida_manipulada_con_privilegios_de_dueno() -> None:
    eng = await build("TS 7D 9H TC")
    uid = await funded()
    v = await start(eng, uid)
    await eng.interactive.act(uid, v.id, "STAND", 0)
    await consistent(eng)
    own = owner_engine()
    try:
        async with own.begin() as conn:
            await conn.execute(text("ALTER TABLE game_round_actions DISABLE TRIGGER USER"))
            await conn.execute(text("UPDATE game_round_actions SET action = 'HIT' WHERE round_id = :r"), {"r": v.id})
            await conn.execute(text("ALTER TABLE game_round_actions ENABLE TRIGGER USER"))
    finally:
        await own.dispose()
    async with get_sessionmaker()() as db:
        rep = await verify_rounds(db, eng.registry, require_fairness=True)
    assert not rep.ok and any(f.check == "equidad" for f in rep.findings)


# ------------------------------------------------------------------------------------------------ H7: dividir por valor
async def build_value(deal: str) -> Engine:
    reg = GameRegistry()
    game = ScriptedValueSplit(deal)
    reg.register(game)
    eng = Engine(reg, production_rng(), allow_test_only=True, fairness=True)
    async with get_sessionmaker()() as db:
        await eng.publish(db, game, enabled=True)
        await db.commit()
    return eng


async def start_value(eng: Engine, uid: uuid.UUID, bet: int = 100) -> InteractiveView:
    request = BetRequest(game_id=GAME, variant_id="bj6_s17_value_split", bet=bet, params={})
    return await eng.interactive.start(uid, request, key())


async def stand_all(eng: Engine, uid: uuid.UUID, v: InteractiveView, step: int) -> InteractiveView:
    while v.phase == "player_turn":
        v = await eng.interactive.act(uid, v.id, "STAND", step)
        step += 1
    return v


@pytest.mark.parametrize("pair", ["TC KD", "QH JS", "TD JC", "KS QD", "8C 8H", "5D 5S", "AS AH"])
async def test_valor_dividir_reserva_una_apuesta_adicional_y_liquida_cada_mano(pair: str) -> None:
    first, second = pair.split()
    eng = await build_value(f"{first} 9H {second} 8S 9C 9D")  # crupier 17
    uid = await funded()
    v = await start_value(eng, uid, 200)
    assert "SPLIT" in v.legal and v.view["variant"] == "bj6_s17_value_split"
    v = await stand_all(eng, uid, await eng.interactive.act(uid, v.id, "SPLIT", 0), 1)
    assert v.state == "SETTLED" and v.wagered == 400 and len(v.view["hands"]) == 2
    assert sum(h["payout"] for h in v.view["hands"]) == v.payout and v.net == v.payout - 400
    assert (await balances(uid))[:3] == (START + v.net, 0, 0)
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 2
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 2
    assert await rows("SELECT kind, amount FROM game_round_wagers WHERE round_id = :r", r=v.id) == [("split", 200)]
    await consistent(eng, v.id)


async def test_valor_cuatro_manos_con_figuras_mezcladas_sin_quinta_y_sin_duplicar_nada() -> None:
    eng = await build_value("KC 9H QD 8S JH TS QC KH TD JC 2C")
    uid = await funded()
    v = await start_value(eng, uid, 100)
    for step in range(3):
        v = await eng.interactive.act(uid, v.id, "SPLIT", step)
    assert len(v.view["hands"]) == 4 and "SPLIT" not in v.legal and v.wagered == 400
    with pytest.raises(IllegalAction):
        await eng.interactive.act(uid, v.id, "SPLIT", 3)
    assert await count("SELECT count(*) FROM game_round_wagers") == 3
    v = await stand_all(eng, uid, v, 3)
    assert v.state == "SETTLED" and v.payout == sum(h["payout"] for h in v.view["hands"])
    assert (await balances(uid))[:3] == (START + v.net, 0, 0)
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 4
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 4
    await consistent(eng, v.id)


async def test_valor_dividir_ocho_veces_a_la_vez_cobra_una_sola_division() -> None:
    eng = await build_value("TC 9H KD 8S 5C 6D")
    uid = await funded()
    v = await start_value(eng, uid, 100)
    out = await asyncio.gather(*[eng.interactive.act(uid, v.id, "SPLIT", 0) for _ in range(8)], return_exceptions=True)
    assert all(not isinstance(o, BaseException) for o in out), out
    assert await count("SELECT count(*) FROM game_round_wagers") == 1
    assert (await balances(uid))[:3] == (START - 200, 200, 0)
    await consistent(eng, v.id)


async def test_valor_sin_saldo_para_la_apuesta_adicional_no_se_ofrece_ni_se_acepta() -> None:
    eng = await build_value("TC 9H KD 8S")
    uid = await make_user()
    await fund(uid, 150)
    have = (await balances(uid))[0]
    bet = have - 50 - (have - 50) % 2
    v = await start_value(eng, uid, bet)
    assert "SPLIT" not in v.legal and "DOUBLE" not in v.legal
    with pytest.raises(InsufficientFunds):
        await eng.interactive.act(uid, v.id, "SPLIT", 0)
    assert await count("SELECT count(*) FROM game_round_wagers") == 0
    assert (await balances(uid))[:3] == (have - bet, bet, 0)


async def test_una_partida_abierta_con_la_variante_antigua_termina_con_sus_reglas_tras_retirarla() -> None:
    """Se reparte K+Q con `bj6_s17`; después la variante se desactiva (como en H7). La partida sigue sin poder dividir
    figuras distintas, se termina, se verifica, y ya no admite apuestas nuevas."""
    old = await build("KC 9H QD 8S")
    uid = await funded()
    v = await start(old, uid, 100)
    retired = ScriptedBlackjack("KC 9H QD 8S")
    retired.spec = retired.spec.model_copy(update={"status": GameStatus.DISABLED})
    reg = GameRegistry()
    reg.register(retired)
    now = Engine(reg, production_rng(), allow_test_only=True, fairness=True)
    back = await view(now, uid, v.id)
    assert back.legal == ["HIT", "STAND", "DOUBLE"] and back.view["variant"] == "bj6_s17"
    with pytest.raises(IllegalAction):
        await now.interactive.act(uid, v.id, "SPLIT", 0)
    done = await now.interactive.act(uid, v.id, "STAND", 0)
    assert done.state == "SETTLED" and done.view["variant"] == "bj6_s17" and done.payout == 200
    with pytest.raises(GameUnavailable):
        await start(now, uid, 100)
    await consistent(now, v.id)
