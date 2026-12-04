"""H8 · Evaluador de manos: comprobación EXHAUSTIVA de las 2.598.960 manos de 5 cartas contra los recuentos conocidos y
contra un segundo evaluador independiente, y casos deterministas de cada categoría y desempate."""

import importlib.util
import random
from collections import Counter
from itertools import combinations
from pathlib import Path

import pytest

from app.modules.games.poker.evaluator import (
    FLUSH,
    FULL,
    HIGH,
    PAIR,
    QUADS,
    STRAIGHT,
    STRAIGHT_FLUSH,
    TRIPS,
    TWO_PAIR,
    best,
    card_from_code,
    hand_name,
    rank5,
)


def tool():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "vp", Path(__file__).resolve().parents[2] / "tools" / "verify_poker.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("verificador no encontrado")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VP = tool()


def h(text: str) -> list[int]:
    return [card_from_code(t) for t in text.split()]


def score(text: str) -> tuple[int, ...]:
    return best(h(text))[0]


def test_exhaustivo_2598960_manos_recuentos_conocidos_7462_clases_y_mismo_orden_que_otro_evaluador() -> None:
    counts: Counter[int] = Counter()
    royal = 0
    pairs: dict[tuple[int, ...], tuple[int, ...]] = {}
    for hand in combinations(range(52), 5):
        mine = rank5(hand)
        counts[mine[0]] += 1
        if mine == (STRAIGHT_FLUSH, 12):
            royal += 1
        theirs = VP.score5(list(hand))
        known = pairs.setdefault(mine, theirs)
        assert known == theirs, (hand, mine, theirs, known)  # misma clase aquí => misma clase allí
    assert royal == 4 and counts[STRAIGHT_FLUSH] == 40  # 36 escaleras de color + 4 escaleras reales
    assert counts == {
        HIGH: 1_302_540,
        PAIR: 1_098_240,
        TWO_PAIR: 123_552,
        TRIPS: 54_912,
        STRAIGHT: 10_200,
        FLUSH: 5_108,
        FULL: 3_744,
        QUADS: 624,
        STRAIGHT_FLUSH: 40,
    }
    assert len(pairs) == 7462  # número conocido de manos distintas en póker
    assert len(set(pairs.values())) == 7462  # y distintas allí => distintas aquí
    by_mine = [pairs[k] for k in sorted(pairs)]
    assert by_mine == sorted(by_mine)  # el ORDEN de las 7462 clases (todos los desempates) coincide


def test_50000_manos_de_siete_cartas_coinciden_en_orden_con_el_evaluador_independiente() -> None:
    rng = random.Random(404)
    for _ in range(50_000):
        deal = rng.sample(range(52), 12)
        board, a, b = deal[:5], deal[5:7], deal[7:9]
        mine = (best(a + board)[0], best(b + board)[0])
        theirs = (VP.score7(a + board), VP.score7(b + board))
        assert (mine[0] > mine[1], mine[0] == mine[1]) == (theirs[0] > theirs[1], theirs[0] == theirs[1]), deal


# ------------------------------------------------------------------------------------------------ las diez categorías
TEN = [
    ("carta alta", "AS KD 9H 7C 4S"),
    ("pareja", "9S 9D KH 7C 4S"),
    ("doble pareja", "9S 9D 4H 4C KS"),
    ("trío", "9S 9D 9H 7C 4S"),
    ("escalera", "9S 8D 7H 6C 5S"),
    ("color", "AS JS 8S 6S 2S"),
    ("full house", "9S 9D 9H 4C 4S"),
    ("póker", "9S 9D 9H 9C 4S"),
    ("escalera de color", "9S 8S 7S 6S 5S"),
    ("escalera real", "AS KS QS JS TS"),
]


def test_las_diez_categorias_en_su_orden_oficial() -> None:
    scores = [score(c) for _, c in TEN]
    assert [hand_name(s) for s in scores] == [n for n, _ in TEN]
    assert scores == sorted(scores) and len(set(scores)) == 10


# ------------------------------------------------------------------------------------------------ desempates y kickers
@pytest.mark.parametrize(
    ("winner", "loser"),
    [
        ("AS KD 9H 7C 4S", "AS QD JH 9C 7S"),  # carta alta: segunda carta
        ("AS KD 9H 7C 4S", "AH KC 9S 7D 3S"),  # carta alta: quinta carta
        ("TS TD 4H 3C 2S", "9S 9D AH KC QS"),  # pareja mayor gana a cualquier kicker
        ("9S 9D AH 7C 4S", "9H 9C KH QC JS"),  # pareja igual: primer kicker
        ("9S 9D AH KC 5S", "9H 9C AD KS 4S"),  # pareja igual: tercer kicker
        ("AS AD 2H 2C 3S", "KS KD QH QC AS"),  # doble pareja: manda la mayor
        ("KS KD QH QC 3S", "KH KC JH JC AS"),  # doble pareja: luego la menor
        ("KS KD QH QC AS", "KH KC QS QD JS"),  # doble pareja: kicker
        ("9S 9D 9H 3C 2S", "8S 8D 8H AC KS"),  # trío
        ("9S 9D 9H AC 2S", "9H 9C 9D KC QS"),  # trío: kicker
        ("6S 5D 4H 3C 2S", "AS 2D 3H 4C 5S"),  # 6-alta gana a la rueda A-5
        ("AS KD QH JC TS", "KS QD JH TC 9S"),
        ("AS JS 8S 6S 3S", "AH JH 8H 6H 2H"),  # color: se comparan las cinco
        ("AS 2S 3S 4S 6S", "KH QH JH 9H 7H"),
        ("3S 3D 3H 2C 2S", "2H 2D 2C AC AS"),  # full: manda el trío
        ("9S 9D 9H AC AS", "9H 9C 9D KC KS"),  # full: luego la pareja
        ("5S 5D 5H 5C 2S", "4S 4D 4H 4C AS"),  # póker
        ("9S 9D 9H 9C AS", "9S 9D 9H 9C KS"),  # póker: kicker
        ("6H 5H 4H 3H 2H", "AS 2S 3S 4S 5S"),  # escalera de color: la rueda es la menor
        ("AS KS QS JS TS", "KH QH JH TH 9H"),  # escalera real gana a escalera de color
        ("2H 3H 4H 5H 7H", "AS AD AH KC QS"),  # color gana a trío
        ("2S 2D 2H 3C 3S", "AH KH QH JH 9H"),  # full gana a color
    ],
)
def test_desempates_y_kickers(winner: str, loser: str) -> None:
    assert score(winner) > score(loser), (winner, loser, score(winner), score(loser))


@pytest.mark.parametrize(
    ("a", "b"),
    [
        ("AS KD 9H 7C 4S", "AH KC 9S 7D 4H"),  # mismos rangos, distintos palos
        ("AS KS QS JS TS", "AH KH QH JH TH"),  # dos escaleras reales empatan
        ("9S 9D 5H 5C AS", "9H 9C 5S 5D AD"),
    ],
)
def test_empates_exactos(a: str, b: str) -> None:
    assert score(a) == score(b)


def test_no_hay_escalera_que_de_la_vuelta() -> None:
    assert score("QS KD AH 2C 3S")[0] == HIGH


@pytest.mark.parametrize(
    ("cards", "name", "five"),
    [
        ("AS KS QS JS TS 2D 3H", "escalera real", "AS KS QS JS TS"),
        ("9S 9D 9H 4C 4S 4D 2H", "full house", "9S 9D 9H 4C 4S"),  # dos tríos: se usa el mayor
        ("KS KD 8H 8C 3S 3D AH", "doble pareja", "KS KD 8H 8C AH"),  # tres parejas: el As es kicker
        ("AS 2D 3H 4C 5S 9D 9H", "escalera", "AS 2D 3H 4C 5S"),
        ("2S 4S 6S 8S TS QS 9D", "color", "4S 6S 8S TS QS"),  # seis del mismo palo: las cinco mayores
        ("5S 6D 7H 8C 9S TD JH", "escalera", "7H 8C 9S TD JH"),
    ],
)
def test_mejor_mano_de_siete(cards: str, name: str, five: str) -> None:
    got_score, got = best(h(cards))
    assert hand_name(got_score) == name and sorted(got) == sorted(h(five))


def test_con_las_cinco_comunitarias_jugando_hay_empate() -> None:
    board = "AS KD QH JC TS"
    assert score("2D 3H " + board) == score("4C 5S " + board)


def test_entradas_invalidas() -> None:
    for bad in ("AS KS QS JS", "AS AS KD QH JC", "AS KS QS JS TS 9S 8S 7S"):
        with pytest.raises(ValueError, match="cartas"):
            best(h(bad))
