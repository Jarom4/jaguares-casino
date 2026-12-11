"""H4 · DADOS contra PostgreSQL REAL, a través del motor de H3 y la billetera de H2. La economía se comprueba con dados
GUIONIZADOS (fuente de pruebas, solo en tests/) y el funcionamiento de producción (CSPRNG + compromiso D-06) con el motor real."""

import asyncio
import uuid

import pytest
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.modules.game_engine.engine import BetRequest, Engine
from app.modules.game_engine.errors import InvalidBet
from app.modules.game_engine.fairness import verify_proof
from app.modules.game_engine.registry import GameRegistry
from app.modules.game_engine.rng import production_rng
from app.modules.game_engine.verify import verify_rounds
from app.modules.games.dice.game import DiceGame, DiceParams, gross_payout
from app.modules.wallet.errors import InsufficientFunds
from app.modules.wallet.verify import verify_ledger
from tests.synthetic_games import scripted_rng
from tests.wallet_helpers import balances, count, fund, make_user

START = 20_000


def bet(mode: str, bet_amount: int = 100, **sel: int) -> BetRequest:
    return BetRequest(game_id="dados", variant_id="suma_2d6", bet=bet_amount, params={"mode": mode, **sel})


async def build(rng=None, *, fairness: bool = False) -> Engine:  # type: ignore[no-untyped-def]
    reg = GameRegistry()
    reg.register(DiceGame())
    eng = Engine(reg, rng or production_rng(), allow_test_only=False, fairness=fairness)
    async with get_sessionmaker()() as db:
        await eng.publish(db, reg.get_exact(DiceGame().spec.key), enabled=True)  # type: ignore[arg-type]
        await db.commit()
    return eng


async def funded(amount: int = START) -> uuid.UUID:
    uid = await make_user()
    await fund(uid, amount)
    return uid


def load_verifier():  # type: ignore[no-untyped-def]
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location(
        "vf", Path(__file__).resolve().parents[2] / "tools" / "verify_fairness.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("verificador no encontrado")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def key() -> str:
    return f"d-{uuid.uuid4().hex[:18]}"


async def consistent(eng: Engine, fairness: bool = False) -> None:
    async with get_sessionmaker()() as db:
        assert (await verify_ledger(db)).ok
    async with get_sessionmaker()() as db:
        rep = await verify_rounds(db, eng.registry, require_fairness=fairness)
        assert rep.ok, rep.findings


# ------------------------------------------------------------------------------------------------ economía exacta (dados guionizados)
CASES = [
    # (modalidad, selección, dado1, dado2, apuesta, gana?)
    ("exact", {"value": 7}, 3, 4, 100, True),
    ("exact", {"value": 7}, 1, 2, 100, False),
    ("exact", {"value": 2}, 1, 1, 5000, True),
    ("exact", {"value": 12}, 6, 6, 250, True),
    ("exact", {"value": 12}, 6, 5, 250, False),
    ("range", {"low": 6, "high": 8}, 2, 4, 1000, True),
    ("range", {"low": 6, "high": 8}, 4, 4, 1000, True),
    ("range", {"low": 6, "high": 8}, 1, 4, 1000, False),
    ("range", {"low": 6, "high": 8}, 5, 4, 1000, False),
    ("over", {"value": 9}, 5, 6, 333, True),
    ("over", {"value": 9}, 4, 5, 333, False),  # 9 NO es mayor que 9
    ("under", {"value": 5}, 1, 2, 777, True),
    ("under", {"value": 5}, 2, 3, 777, False),  # 5 NO es menor que 5
]


@pytest.mark.parametrize(("mode", "sel", "d1", "d2", "amount", "wins"), CASES)
async def test_cada_modalidad_liquida_exactamente_lo_que_dice_la_tabla(
    mode: str, sel: dict[str, int], d1: int, d2: int, amount: int, wins: bool
) -> None:
    eng = await build(scripted_rng(d1 - 1, d2 - 1))
    uid = await funded()
    view = await eng.play(uid, bet(mode, amount, **sel), key())
    n = DiceParams(mode=mode, **sel).favorable  # type: ignore[arg-type]
    gross = gross_payout(amount, n) if wins else 0
    assert view.state == "SETTLED" and view.outcome == ("win" if wins else "lose")
    assert view.result == {"dice": [d1, d2], "sum": d1 + d2, "outcome": "win" if wins else "lose"}
    assert (view.bet, view.payout, view.net) == (amount, gross, gross - amount)
    assert (await balances(uid))[:3] == (START - amount + gross, 0, 0)  # sin créditos creados ni perdidos
    # ledger: una reserva y una liquidación, enlazadas a la ronda
    types = [
        r[0]
        for r in await _rows(
            "SELECT type FROM ledger_transactions WHERE reservation_id = :r ORDER BY stream_seq", r=view.id
        )
    ]
    assert types == ["bet_place", "bet_settle"]
    await consistent(eng)


async def _rows(sql: str, **params: object) -> list[tuple]:  # type: ignore[type-arg]
    async with get_sessionmaker()() as db:
        return [tuple(r) for r in (await db.execute(text(sql), params)).all()]


async def test_limites_de_apuesta_y_selecciones_invalidas_no_tocan_los_creditos() -> None:
    eng = await build(scripted_rng(0, 0, 0, 0))
    uid = await funded()
    for amount in (99, 5001, 1):
        with pytest.raises(InvalidBet):
            await eng.play(uid, bet("exact", amount, value=7), key())
    for bad in (
        bet("exact", 100, value=1),
        bet("range", 100, low=5, high=5),
        bet("over", 100, value=2),
        bet("odd", 100, value=3),
    ):
        with pytest.raises(InvalidBet):
            await eng.play(uid, bad, key())
    assert (await balances(uid))[:3] == (START, 0, 0) and await count("SELECT count(*) FROM game_rounds") == 0
    ok_min = await eng.play(uid, bet("exact", 100, value=7), key())  # los límites exactos SÍ se aceptan
    ok_max = await eng.play(uid, bet("exact", 5000, value=7), key())
    assert ok_min.state == ok_max.state == "SETTLED"


async def test_saldo_insuficiente_no_crea_ronda_ni_asientos() -> None:
    eng = await build(scripted_rng(0, 0))
    uid = await funded(99)
    before = await count("SELECT count(*) FROM ledger_transactions")
    with pytest.raises(InsufficientFunds):
        await eng.play(uid, bet("exact", 100, value=7), key())
    assert (
        await count("SELECT count(*) FROM game_rounds") == 0
        and await count("SELECT count(*) FROM ledger_transactions") == before
    )
    assert (await balances(uid))[:3] == (99, 0, 0)


async def test_no_se_puede_apostar_mas_de_lo_que_se_tiene_ni_dejar_saldo_negativo() -> None:
    eng = await build(scripted_rng(0, 0, 0, 0, 0, 0))
    uid = await funded(250)
    await eng.play(uid, bet("exact", 100, value=7), key())  # pierde (1+1 = 2)
    await eng.play(uid, bet("exact", 100, value=7), key())
    with pytest.raises(InsufficientFunds):
        await eng.play(uid, bet("exact", 100, value=7), key())  # quedan 50
    avail, reserved, surplus, _ = await balances(uid)
    assert (avail, reserved, surplus) == (50, 0, 0) and min(avail, reserved, surplus) >= 0
    await consistent(eng)


async def test_un_premio_grande_cerca_del_limite_va_al_excedente_sin_perder_creditos() -> None:
    eng = await build(scripted_rng(0, 0))  # 1 + 1 = 2
    uid = await funded(995_000)
    view = await eng.play(uid, bet("exact", 5000, value=2), key())  # n=1: 34,92 x 5000 = 174.600
    assert view.payout == 174_600
    avail, reserved, surplus, _ = await balances(uid)
    assert reserved == 0 and avail + reserved <= 1_000_000 and surplus > 0  # el exceso del tope pasa a excedente (H2)
    assert avail + surplus == 995_000 - 5000 + 174_600
    await consistent(eng)


async def test_repetir_la_misma_solicitud_no_repite_apuesta_ni_premio_y_cambiarla_se_rechaza() -> None:
    eng = await build(scripted_rng(2, 3, 5, 5))
    uid = await funded()
    k = key()
    first = await eng.play(uid, bet("exact", 100, value=6), k)
    again = await eng.play(uid, bet("exact", 100, value=6), k)
    assert again.replayed and again.id == first.id and again.payout == first.payout and again.result == first.result
    from app.modules.wallet.errors import IdempotencyConflict

    for changed in (bet("exact", 200, value=6), bet("exact", 100, value=7), bet("over", 100, value=6)):
        with pytest.raises(IdempotencyConflict):
            await eng.play(uid, changed, k)
    assert await count("SELECT count(*) FROM game_rounds") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type IN ('bet_place','bet_settle')") == 2
    assert (await balances(uid))[:3] == (START - 100 + (first.payout or 0), 0, 0)
    await consistent(eng)


async def test_resolver_de_nuevo_una_ronda_liquidada_no_paga_dos_veces() -> None:
    eng = await build(scripted_rng(2, 3))  # 3 + 4 = 7
    uid = await funded()
    view = await eng.play(uid, bet("exact", 100, value=7), key())
    assert view.payout == 582
    for _ in range(3):
        again = await eng.resolve(view.id, user_id=uid)
        assert again.replayed and again.payout == 582
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    assert (await balances(uid))[:3] == (START - 100 + 582, 0, 0)


# ------------------------------------------------------------------------------------------------ concurrencia
async def test_doble_clic_diez_solicitudes_simultaneas_son_una_sola_apuesta() -> None:
    eng = await build(fairness=True)
    uid = await funded()
    k = key()
    out = await asyncio.gather(*[eng.play(uid, bet("exact", 100, value=7), k) for _ in range(10)])
    assert len({v.id for v in out}) == 1 and all(v.state == "SETTLED" for v in out)
    assert len({v.payout for v in out}) == 1 and len({tuple(v.result["dice"]) for v in out if v.result}) == 1
    assert await count("SELECT count(*) FROM game_rounds") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_place'") == 1
    assert await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    await consistent(eng, fairness=True)


async def test_apuestas_simultaneas_con_fondos_justos_nunca_dejan_saldo_negativo() -> None:
    eng = await build(fairness=True)
    uid = await funded(1000)  # alcanza para 10 apuestas de 100
    out = await asyncio.gather(
        *[eng.play(uid, bet("under", 100, value=4), key()) for _ in range(16)], return_exceptions=True
    )
    ok = [o for o in out if not isinstance(o, BaseException)]
    failed = [o for o in out if isinstance(o, BaseException)]
    assert len(ok) <= 16 and all(isinstance(f, InsufficientFunds) for f in failed), out
    avail, reserved, surplus, _ = await balances(uid)
    assert min(avail, reserved, surplus) >= 0 and reserved == 0
    total_in = 1000
    paid = sum(o.payout or 0 for o in ok)
    assert avail + surplus == total_in - 100 * len(ok) + paid  # conservación exacta
    await consistent(eng, fairness=True)


async def test_un_fallo_a_mitad_de_la_liquidacion_se_recupera_sin_perder_creditos(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    eng = await build(fairness=True)
    uid = await funded()
    placed = await eng.place_bet(uid, bet("exact", 100, value=7), key())
    original = Engine._audit

    async def boom(self: Engine, *a: object, **k: object) -> None:
        raise RuntimeError("caida durante la liquidacion")

    monkeypatch.setattr(Engine, "_audit", boom)
    with pytest.raises(RuntimeError):
        await eng.resolve(placed.id, user_id=uid)
    monkeypatch.setattr(Engine, "_audit", original)
    assert (await _rows("SELECT state, result FROM game_rounds WHERE id = :r", r=placed.id)) == [("RESERVED", None)]
    assert (await balances(uid))[:3] == (START - 100, 100, 0)
    done = await eng.resolve(placed.id, user_id=uid)  # el reintento liquida UNA vez
    assert (
        done.state == "SETTLED"
        and await count("SELECT count(*) FROM ledger_transactions WHERE type = 'bet_settle'") == 1
    )
    await consistent(eng, fairness=True)


# ------------------------------------------------------------------------------------------------ producción: CSPRNG + D-06 + estadísticas
async def test_rondas_reales_son_coherentes_verificables_y_las_estadisticas_salen_de_los_registros() -> None:
    eng = await build(fairness=True)
    uid = await funded(200_000)
    plays = [
        ("exact", {"value": 7}),
        ("range", {"low": 6, "high": 8}),
        ("over", {"value": 9}),
        ("under", {"value": 5}),
        ("exact", {"value": 2}),
    ]
    views = []
    for i in range(30):
        mode, sel = plays[i % len(plays)]
        views.append(await eng.play(uid, bet(mode, 100 + 10 * i, **sel), key()))
    wins = 0
    for v in views:
        assert v.result is not None and v.params is not None
        a, b = v.result["dice"]
        p = DiceParams(**v.params)
        won = (a + b) in p.sums
        wins += won
        assert 1 <= a <= 6 and 1 <= b <= 6 and v.result["sum"] == a + b
        assert v.outcome == ("win" if won else "lose")
        assert v.payout == (gross_payout(v.bet, p.favorable) if won else 0)
    assert [v.nonce for v in views] == list(range(30))  # números de ronda consecutivos de la semilla comprometida
    async with get_sessionmaker()() as db:
        st = await eng.stats(db, uid, "dados")
    assert st == {
        "played": 30, "wins": wins, "losses": 30 - wins, "total_bet": sum(v.bet for v in views),
        "total_paid": sum(v.payout or 0 for v in views), "total_lost": sum(v.bet for v in views if v.outcome == "lose"),
        "net": sum(v.net or 0 for v in views), "not_played": 0, "pushes": 0,
    }  # fmt: skip
    assert st["net"] == st["total_paid"] - st["total_bet"]
    avail, reserved, surplus, _ = await balances(uid)
    assert avail + surplus == 200_000 + st["net"] and reserved == 0
    # D-06: revelar y verificar de forma independiente (semilla, compromiso y traza) y que los dados salen de la traza
    revealed, _fresh = await eng.rotate_seed(uid)
    tool = load_verifier()
    for v in views:
        async with get_sessionmaker()() as db:
            proof = await eng.round_proof(db, uid, v.id)
        assert proof["status"] == "revealed" and proof["seed"] == revealed.revealed_seed
        assert verify_proof(proof) == [] and tool.verify(proof) == []
        trace = proof["rng_trace"]
        assert [t[0] for t in trace] == [6, 6] and [trace[0][1] + 1, trace[1][1] + 1] == v.result[
            "dice"
        ]  # los dados SON la traza
    await consistent(eng, fairness=True)


async def test_el_motor_de_produccion_registra_dados_y_usa_compromiso() -> None:
    from app.modules.game_engine.engine import get_engine

    prod = get_engine()
    assert prod.fair and [g.spec.game_id for g in prod.registry.all()] == [
        "dados",
        "blackjack",
        "blackjack",
        "ruleta",
        "baccarat",
        "casino_holdem",
        "crash",
        "futbol_1x2",
        "futbol_boleto",
        "futbol_boleto",  # versiones 1.0.0 y 1.1.0
        "slots",
        "plinko",
        "mines",
        "poker",
        "poker",
        "poker_mesas",
    ]


async def test_nada_modifica_las_rondas_de_dados_por_la_via_de_la_aplicacion() -> None:
    eng = await build(scripted_rng(2, 3))
    uid = await funded()
    view = await eng.play(uid, bet("exact", 100, value=7), key())
    for sql in (
        "UPDATE game_rounds SET payout = 999999, net = 999899 WHERE id = :r",
        "UPDATE game_rounds SET result = '{\"dice\":[6,6]}'::jsonb WHERE id = :r",
        "UPDATE game_rounds SET bet = 1 WHERE id = :r",
        "DELETE FROM game_rounds WHERE id = :r",
    ):
        async with get_sessionmaker()() as db:
            try:
                await db.execute(text(sql), {"r": view.id})
                await db.commit()
                raise AssertionError(f"PostgreSQL aceptó: {sql}")
            except AssertionError:
                raise
            except Exception:  # noqa: BLE001
                await db.rollback()
