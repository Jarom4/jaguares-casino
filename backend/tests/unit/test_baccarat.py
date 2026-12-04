"""H7 · Baccarat Punto Banco: tabla completa de terceras cartas, naturales, pagos y matemática EXACTA contrastada con una
implementación independiente."""

import importlib.util
import itertools
import random
from collections import Counter
from fractions import Fraction
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.modules.game_engine.analysis import analyze
from app.modules.game_engine.rng import SecureRng, production_rng
from app.modules.games.baccarat.game import (
    RANK_CHARS,
    SUIT_CHARS,
    BaccaratGame,
    BaccaratParams,
    banker_draws,
    card_value,
    hand_total,
    play,
    selection_return,
    total_weight,
    value_distribution,
)

GAME = BaccaratGame()


def load(name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[2] / "tools" / f"{name}.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("herramienta no encontrada")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VB = load("verify_baccarat")


def cards(text: str) -> list[int]:
    return [RANK_CHARS.index(t[0]) + 13 * SUIT_CHARS.index(t[1]) for t in text.split()]


def of_value(value: int) -> int:
    return 9 if value == 0 else value - 1


def two(total: int) -> list[int]:
    """Dos cartas que suman `total` (módulo 10)."""
    return [of_value(0), of_value(total)]


def coup(player: int, banker: int, third: int | None = None, extra: int = 0) -> dict:  # type: ignore[type-arg]
    p, b = two(player), two(banker)
    rest = ([of_value(third)] if third is not None else []) + [of_value(extra)]
    return play([p[0], b[0], p[1], b[1], *rest, of_value(0)])


# ------------------------------------------------------------------------------------------------ valores
def test_valores_de_las_cartas() -> None:
    got = [card_value(c) for c in cards(" ".join(f"{r}C" for r in RANK_CHARS))]
    assert got == [1, 2, 3, 4, 5, 6, 7, 8, 9, 0, 0, 0, 0]
    assert hand_total(cards("7C 8D")) == 5 and hand_total(cards("KC QD JH")) == 0 and hand_total(cards("9C AD")) == 0


# ------------------------------------------------------------------------------------------------ tabla de terceras cartas
# La tabla de Punto Banco escrita a mano: total de Banker -> terceras cartas de Player con las que PIDE.
OFFICIAL = {0: set(range(10)), 1: set(range(10)), 2: set(range(10)), 3: set(range(10)) - {8}, 4: {2, 3, 4, 5, 6, 7},
            5: {4, 5, 6, 7}, 6: {6, 7}, 7: set()}  # fmt: skip


@pytest.mark.parametrize("banker", range(8))
@pytest.mark.parametrize("third", range(10))
def test_tabla_completa_de_banker_cuando_player_pide(banker: int, third: int) -> None:
    expected = third in OFFICIAL[banker]
    assert banker_draws(banker, third) is expected
    assert (VB.TABLEAU[banker][third] == "D") is expected  # el verificador independiente coincide
    # y en una ronda completa (Player con 0..5 siempre pide la tercera)
    for player in range(6):
        r = coup(player, banker, third)
        assert len(r["player"]) == 3 and len(r["banker"]) == (3 if expected else 2), (player, banker, third)


@pytest.mark.parametrize("player", range(10))
@pytest.mark.parametrize("banker", range(10))
def test_las_100_combinaciones_iniciales(player: int, banker: int) -> None:
    r = coup(player, banker, third=0, extra=0)
    if player >= 8 or banker >= 8:
        assert r["natural"] and len(r["player"]) == 2 and len(r["banker"]) == 2
        assert r["winner"] == ("tie" if player == banker else "player" if player > banker else "banker")
        return
    assert not r["natural"]
    assert len(r["player"]) == (3 if player <= 5 else 2)
    if player >= 6:  # Player se planta: Banker pide con 0-5
        assert len(r["banker"]) == (3 if banker <= 5 else 2)
    else:
        assert len(r["banker"]) == (3 if 0 in OFFICIAL.get(banker, set()) else 2)


@pytest.mark.parametrize("banker", range(8))
def test_banker_cuando_player_se_planta(banker: int) -> None:
    assert banker_draws(banker, None) is (banker <= 5)


def test_orden_del_reparto_alterna_y_las_terceras_salen_al_final() -> None:
    r = play(cards("AC 2D 3H 4S 5C 6D 9H"))  # P: A,3 (4) | B: 2,4 (6) | P3: 5 -> 9 | B6 con 5: se planta
    assert r["player"] == cards("AC 3H 5C") and r["banker"] == cards("2D 4S") and r["winner"] == "player"
    r = play(cards("AC 2D 3H 4S 6C 5D"))  # P3 = 6 -> B (6) pide
    assert r["player"] == cards("AC 3H 6C") and r["banker"] == cards("2D 4S 5D")
    assert (r["player_total"], r["banker_total"], r["winner"]) == (0, 1, "banker")


def test_diferencial_30000_rondas_con_la_implementacion_independiente() -> None:
    rng = random.Random(2468)
    seen: Counter[str] = Counter()
    for _ in range(30000):
        shoe = [c % 52 for c in rng.sample(range(416), 6)]
        mine = play(list(shoe))
        it = iter(shoe)
        player, banker = VB.deal(lambda it=it: next(it))
        assert (mine["player"], mine["banker"], mine["winner"]) == (player, banker, VB.winner_of(player, banker))
        seen[mine["winner"]] += 1
        seen[f"{len(player)}-{len(banker)}"] += 1
        seen["natural"] += mine["natural"]
    assert all(seen[k] > 300 for k in ("player", "banker", "tie", "natural", "2-2", "2-3", "3-2", "3-3")), seen


# ------------------------------------------------------------------------------------------------ pagos
def test_pagos_exactos_en_los_tres_resultados() -> None:
    assert [selection_return("player", 100, w) for w in ("player", "banker", "tie")] == [200, 0, 100]
    assert [selection_return("banker", 100, w) for w in ("player", "banker", "tie")] == [0, 195, 100]
    assert [selection_return("tie", 100, w) for w in ("player", "banker", "tie")] == [0, 0, 900]


def test_la_comision_es_exacta_para_todo_importe_permitido() -> None:
    for amount in range(100, 5001, 20):
        gross = selection_return("banker", amount, "banker")
        assert Fraction(gross) == amount + Fraction(95, 100) * amount, amount
        assert gross == VB.gross({"banker": amount}, "banker")


@pytest.mark.parametrize(
    "bets",
    [
        {}, {"player": 99}, {"player": 110}, {"banker": 130}, {"tie": 5001}, {"tie": 5020}, {"player": 80},
        {"player": 0}, {"player": -100}, {"player": 100.0}, {"player": "100"}, {"player": True}, {"pair": 100},
        {"Player": 100}, {"player": 100, "extra": 100},
    ],
)  # fmt: skip
def test_apuestas_invalidas(bets: dict) -> None:  # type: ignore[type-arg]
    with pytest.raises((ValidationError, ValueError)):
        BaccaratParams(bets=bets)


def test_limites_y_total() -> None:
    p = BaccaratParams(bets={"tie": 5000, "player": 100, "banker": 120})
    assert list(p.bets) == ["player", "banker", "tie"] and p.total == 5220
    GAME.validate_stake(5220, p)
    with pytest.raises(ValueError, match="suma"):
        GAME.validate_stake(5200, p)
    with pytest.raises(ValidationError):
        GAME.parse_params({"bets": {"player": 100}, "winner": "player"})


def test_combinaciones_de_apuestas_se_liquidan_como_suma() -> None:
    for chosen in itertools.chain.from_iterable(
        itertools.combinations(("player", "banker", "tie"), n) for n in (1, 2, 3)
    ):
        bets = dict(zip(chosen, (120, 300, 500), strict=False))
        p = BaccaratParams(bets=bets)
        for raw in ({"player": cards("9C KD"), "banker": cards("7C KD")}, {"player": cards("7C KD"), "banker": cards("9C KD")},
                    {"player": cards("8C KD"), "banker": cards("8H KS")}):  # fmt: skip
            ev = GAME.evaluate(p, raw)
            gross = GAME.payout(p.total, p, ev)
            assert gross == VB.gross(bets, ev.details["winner"]) == sum(ev.details["returns"].values())


def test_un_resultado_que_no_sigue_las_reglas_se_rechaza() -> None:
    params = BaccaratParams(bets={"player": 100})
    for raw in (
        {"player": cards("9C KD 2H"), "banker": cards("7C KD")},  # natural y aun así pidió
        {"player": cards("2C 3D"), "banker": cards("7C KD")},  # debía pedir
        {"player": cards("6C KD"), "banker": cards("2C 3D")},  # Banker debía pedir
        {"player": cards("6C"), "banker": cards("2C 3D")},
        {"player": [99, 1], "banker": [1, 2]},
        {},
    ):
        with pytest.raises(ValueError, match="invalido"):
            GAME.evaluate(params, raw)


# ------------------------------------------------------------------------------------------------ matemática exacta
@pytest.fixture(scope="module")
def exact() -> dict:  # type: ignore[type-arg]
    return load("baccarat_math").exact()  # type: ignore[no-any-return]


def test_dos_calculos_exactos_independientes_dan_las_mismas_fracciones(exact: dict) -> None:  # type: ignore[type-arg]
    """Servidor: enumeración de 10^6 secuencias de 6 valores. Herramienta: árbol carta a carta con la tabla en matriz."""
    mine = {"player": 0, "banker": 0, "tie": 0}
    natural = 0
    for (p, b, is_natural, _np, _nb), (weight, _rep) in value_distribution().items():
        mine["player" if p > b else "banker" if b > p else "tie"] += weight
        natural += weight if is_natural else 0
    assert sum(mine.values()) == total_weight()
    assert {k: Fraction(v, total_weight()) for k, v in mine.items()} == exact["win"]
    assert Fraction(natural, total_weight()) == exact["natural_any"]


def test_probabilidades_conocidas_de_punto_banco_con_8_barajas(exact: dict) -> None:  # type: ignore[type-arg]
    got = {k: round(float(v), 6) for k, v in exact["win"].items()}
    assert got == {"banker": 0.458597, "player": 0.446247, "tie": 0.095156}
    assert {k: round(float(v), 6) for k, v in exact["ev"].items()} == {
        "banker": -0.010579,
        "player": -0.012351,
        "tie": -0.143596,
    }
    assert round(float(exact["natural_any"]), 4) == 0.3430
    assert exact["natural_player"] == exact["natural_banker"]  # simetría de las dos primeras cartas
    assert sum(exact["totals"]["player"]) == 1 == sum(exact["totals"]["banker"]) == sum(exact["cards_used"].values())


@pytest.mark.parametrize("selection", ["player", "banker", "tie"])
def test_el_motor_calcula_el_mismo_rtp_con_sus_propios_pagos(selection: str, exact: dict) -> None:  # type: ignore[type-arg]
    m = analyze(GAME, BaccaratParams(bets={selection: 100}), 100)
    assert m.rtp == exact["rtp"][selection] and m.house_edge == -exact["ev"][selection]
    assert m.total_probability == 1


def test_sin_comision_banker_favoreceria_al_jugador(exact: dict) -> None:  # type: ignore[type-arg]
    assert exact["banker_ev_without_commission"] > 0 > exact["ev"]["banker"]
    assert exact["banker_ev_without_commission"] - exact["ev"]["banker"] == Fraction(1, 20) * exact["win"]["banker"]


# ------------------------------------------------------------------------------------------------ barajado
def test_draw_baraja_las_416_cartas_y_no_depende_de_las_apuestas() -> None:
    class Spy(SecureRng):
        def __init__(self) -> None:
            super().__init__(production_rng().source)
            self.lengths: list[int] = []

        def shuffle(self, items) -> None:  # type: ignore[no-untyped-def]
            self.lengths.append(len(items))
            assert Counter(items) == Counter({c: 8 for c in range(52)})
            super().shuffle(items)

    spy = Spy()
    raw = GAME.draw(BaccaratParams(bets={"tie": 100}), spy)
    assert spy.lengths == [416] and set(raw) == {"player", "banker"}

    class Fixed:
        def __init__(self) -> None:
            self.i = 0

        def read(self, n: int) -> bytes:
            self.i += 1
            return (self.i * 2654435761 % (1 << (8 * n))).to_bytes(n, "big")

    a = GAME.draw(BaccaratParams(bets={"player": 100}), SecureRng(Fixed()))
    b = GAME.draw(BaccaratParams(bets={"banker": 5000, "tie": 5000}), SecureRng(Fixed()))
    assert a == b


def test_el_azar_real_se_parece_a_la_distribucion_exacta(exact: dict) -> None:  # type: ignore[type-arg]
    """Prueba ESTADÍSTICA (aparte de la exacta): 20.000 rondas con el CSPRNG; tolerancia de 6 sigmas."""
    rng = production_rng()
    n = 20_000
    p = BaccaratParams(bets={"player": 100})
    seen = Counter(GAME.evaluate(p, GAME.draw(p, rng)).details["winner"] for _ in range(n))
    for key, prob in exact["win"].items():
        q = float(prob)
        assert abs(seen[key] / n - q) < 6 * (q * (1 - q) / n) ** 0.5, (key, seen)
