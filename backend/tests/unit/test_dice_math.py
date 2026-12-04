"""H4 · DADOS: matemática exacta. Las 36 combinaciones, las 11 sumas, cada modalidad, cada pago, RTP real (con redondeo),
ventaja de la casa y validación de apuestas. Todo en aritmética racional/entera: sin flotantes en lo económico."""

import itertools
import re
from fractions import Fraction
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.modules.game_engine.analysis import analyze
from app.modules.game_engine.contract import Evaluation, GameStatus
from app.modules.game_engine.registry import GameRegistry
from app.modules.games.dice import game as dice_module
from app.modules.games.dice.game import (
    MAX_FAVORABLE,
    MULT_BASIS,
    MULTIPLIER_CENTS,
    WAYS,
    DiceGame,
    DiceParams,
    all_valid_selections,
    gross_payout,
)
from tests.synthetic_games import scripted_rng

GAME = DiceGame()
SELECTIONS = all_valid_selections()
PAIRS = list(itertools.product(range(1, 7), repeat=2))


def params(**kw: object) -> DiceParams:
    return DiceParams(**kw)  # type: ignore[arg-type]


# ------------------------------------------------------------------------------------------------ distribución
def test_las_36_combinaciones_y_las_11_sumas() -> None:
    assert len(PAIRS) == 36 and len(set(PAIRS)) == 36
    counts = {s: sum(1 for a, b in PAIRS if a + b == s) for s in range(2, 13)}
    assert counts == {2: 1, 3: 2, 4: 3, 5: 4, 6: 5, 7: 6, 8: 5, 9: 4, 10: 3, 11: 2, 12: 1}
    assert counts == WAYS and sum(counts.values()) == 36
    probs = {s: Fraction(c, 36) for s, c in counts.items()}
    assert probs[7] == Fraction(1, 6) and probs[2] == Fraction(1, 36) and sum(probs.values()) == 1


def test_outcomes_son_36_combinaciones_equiprobables() -> None:
    out = GAME.outcomes(params(mode="exact", value=7))
    assert len(out) == 36 and all(o.probability == Fraction(1, 36) for o in out)
    assert sum(o.probability for o in out) == 1
    assert {tuple(o.raw["dice"]) for o in out} == set(PAIRS)


def test_la_especificacion_publicada() -> None:
    s = GAME.spec
    assert (s.game_id, s.variant_id, s.game_version, s.rules_version, s.paytable_version) == (
        "dados",
        "suma_2d6",
        "1.0.0",
        "1.0.0",
        "1.0.0",
    )
    assert (s.min_bet, s.max_bet, s.instant, s.status) == (100, 5000, True, GameStatus.AVAILABLE)
    assert s.math["multiplier_cents"] == {str(n): m for n, m in MULTIPLIER_CENTS.items()}
    assert DiceGame().spec.spec_hash() == s.spec_hash()  # estable
    reg = GameRegistry()
    reg.register(GAME)
    other = DiceGame()
    other.spec = other.spec.model_copy(update={"max_bet": 9999})
    with pytest.raises(Exception, match="otra especificación|versión"):
        reg.register(other)  # una versión publicada no se redefine


# ------------------------------------------------------------------------------------------------ tabla de pagos
def test_tabla_de_pagos_es_floor_de_3492_entre_n() -> None:
    assert MULT_BASIS == 36 * 97 == 3492
    assert {n: m for n, m in MULTIPLIER_CENTS.items()} == {n: 3492 // n for n in range(1, 31)}
    assert MULTIPLIER_CENTS[1] == 3492 and MULTIPLIER_CENTS[6] == 582 and MULTIPLIER_CENTS[30] == 116
    assert all(MULTIPLIER_CENTS[n] > 100 for n in range(1, MAX_FAVORABLE + 1))  # ganar SIEMPRE gana créditos


@pytest.mark.parametrize(
    ("bet", "n", "expected"),
    [
        (100, 1, 3492),
        (5000, 1, 174_600),
        (100, 6, 582),
        (1001, 6, 5825),
        (999, 6, 5814),
        (100, 7, 498),
        (150, 30, 174),
        (100, 30, 116),
        (5000, 30, 5800),
    ],
)
def test_pagos_a_mano_con_suelo(bet: int, n: int, expected: int) -> None:
    assert gross_payout(bet, n) == expected == bet * (3492 // n) // 100
    assert isinstance(gross_payout(bet, n), int)


def test_pago_estrictamente_mayor_que_la_apuesta_y_monotono_en_la_apuesta() -> None:
    for n in range(1, 31):
        previous = 0
        for bet in range(100, 5001, 7):
            g = gross_payout(bet, n)
            assert g > bet and g >= previous  # ganar da ganancia neta positiva; más apuesta nunca paga menos
            previous = g


def test_n_fuera_de_tabla_se_rechaza() -> None:
    for n in (0, -1, 31, 36):
        with pytest.raises(ValueError):
            gross_payout(100, n)


# ------------------------------------------------------------------------------------------------ modalidades
def test_hay_74_selecciones_validas() -> None:
    by_mode = {m: sum(1 for x in SELECTIONS if x.mode == m) for m in ("exact", "range", "over", "under")}
    assert by_mode == {"exact": 11, "range": 47, "over": 8, "under": 8} and len(SELECTIONS) == 74


@pytest.mark.parametrize(
    ("kw", "sums", "n"),
    [
        ({"mode": "exact", "value": 7}, {7}, 6),
        ({"mode": "exact", "value": 2}, {2}, 1),
        ({"mode": "range", "low": 6, "high": 8}, {6, 7, 8}, 16),
        ({"mode": "range", "low": 2, "high": 3}, {2, 3}, 3),
        ({"mode": "over", "value": 9}, {10, 11, 12}, 6),
        ({"mode": "over", "value": 4}, set(range(5, 13)), 30),
        ({"mode": "under", "value": 5}, {2, 3, 4}, 6),
        ({"mode": "under", "value": 10}, set(range(2, 10)), 30),
    ],
)
def test_sumas_ganadoras_y_combinaciones_favorables(kw: dict[str, object], sums: set[int], n: int) -> None:
    p = params(**kw)
    assert p.sums == sums and p.favorable == n == sum(1 for a, b in PAIRS if a + b in sums)


@pytest.mark.parametrize(
    "bad",
    [
        {"mode": "exact"},
        {"mode": "exact", "value": 1},
        {"mode": "exact", "value": 13},
        {"mode": "exact", "value": 7, "low": 2},
        {"mode": "exact", "value": 7, "high": 9},
        {"mode": "range", "low": 5, "high": 5},
        {"mode": "range", "low": 8, "high": 6},
        {"mode": "range", "low": 1, "high": 4},
        {"mode": "range", "low": 3, "high": 13},
        {"mode": "range", "low": 3},
        {"mode": "range", "value": 7, "low": 3, "high": 5},
        {"mode": "range", "low": 2, "high": 12},  # certeza
        {"mode": "range", "low": 3, "high": 12},  # 35/36: pagaría menos que la apuesta
        {"mode": "over", "value": 12},
        {"mode": "over", "value": 1},
        {"mode": "over", "value": 2},
        {"mode": "over", "value": 3},
        {"mode": "under", "value": 2},
        {"mode": "under", "value": 13},
        {"mode": "under", "value": 12},
        {"mode": "under", "value": 11},
        {"mode": "over", "value": 7, "low": 2, "high": 4},
        {"mode": "odd", "value": 7},
        {"value": 7},
        {},
        {"mode": "exact", "value": "7"},
        {"mode": "exact", "value": 7.0},
        {"mode": "exact", "value": True},
        {"mode": "exact", "value": 7, "win": True},
        {"mode": "exact", "value": 7, "seed": 1},
        {"mode": "exact", "value": 7, "payout": 9},
    ],
)
def test_selecciones_invalidas_o_contradictorias_se_rechazan(bad: dict[str, object]) -> None:
    with pytest.raises((ValidationError, ValueError)):
        GAME.parse_params(bad)


# ------------------------------------------------------------------------------------------------ evaluación exhaustiva
def test_evaluacion_y_pago_para_cada_seleccion_y_cada_combinacion() -> None:
    """74 selecciones x 36 combinaciones = 2.664 casos comprobados uno por uno contra la definición."""
    bet = 777
    for p in SELECTIONS:
        n = p.favorable
        for a, b in PAIRS:
            ev = GAME.evaluate(p, {"dice": [a, b]})
            win = (a + b) in p.sums
            assert ev.outcome == ("win" if win else "lose") and ev.details == {"dice": [a, b], "sum": a + b}
            assert GAME.payout(bet, p, ev) == (bet * (3492 // n) // 100 if win else 0)


def test_evaluate_rechaza_resultados_imposibles() -> None:
    p = params(mode="exact", value=7)
    for raw in (
        {"dice": [0, 6]},
        {"dice": [7, 1]},
        {"dice": [1]},
        {"dice": [1, 2, 3]},
        {"dice": "ab"},
        {},
        {"dice": [True, 3]},
        {"dice": [1.0, 2]},
    ):
        with pytest.raises(ValueError):
            GAME.evaluate(p, raw)  # type: ignore[arg-type]


def test_public_view() -> None:
    p = params(mode="range", low=6, high=8)
    ev = GAME.evaluate(p, {"dice": [3, 4]})
    assert GAME.public_view({"dice": [3, 4]}, ev) == {"dice": [3, 4], "sum": 7, "outcome": "win"}


# ------------------------------------------------------------------------------------------------ RTP, varianza, ventaja
def test_rtp_real_exacto_para_todas_las_selecciones_y_apuestas_de_muestra() -> None:
    for p in SELECTIONS:
        n = p.favorable
        for bet in (100, 101, 250, 999, 1000, 4999, 5000):
            m = analyze(GAME, p, bet)
            gross = bet * (3492 // n) // 100
            assert m.total_probability == 1
            assert m.p_win == Fraction(n, 36) and m.p_lose == Fraction(36 - n, 36) and m.p_push == 0
            assert m.expected_gross == Fraction(n, 36) * gross
            assert m.rtp == Fraction(n * gross, 36 * bet)  # RTP REAL, con el redondeo incluido
            assert m.house_edge == 1 - m.rtp and m.min_gross == 0 and m.max_gross == gross
            assert Fraction(95, 100) < m.rtp <= Fraction(97, 100)
            assert m.house_edge >= Fraction(3, 100)  # nunca por debajo de la ventaja nominal


def test_rtp_real_en_todas_las_apuestas_posibles_esta_entre_95_89_y_97_por_ciento() -> None:
    """Todas las selecciones x todas las apuestas enteras de 100 a 5000 (7.4·10⁵ casos, aritmética entera)."""
    worst, best = Fraction(1), Fraction(0)
    for n in sorted({p.favorable for p in SELECTIONS}):
        for bet in range(100, 5001):
            rtp = Fraction(n * (bet * (3492 // n) // 100), 36 * bet)
            worst, best = min(worst, rtp), max(best, rtp)
    assert (
        Fraction(9589, 10000) < worst < Fraction(96, 100)
    )  # el peor caso documentado: 95,899 % (n = 25, redondeo desfavorable)
    assert best == Fraction(97, 100)  # el mejor caso: sin redondeo


def test_rtp_nominal_exacto_cuando_no_hay_redondeo() -> None:
    # n=1 con apuesta 100: 34,92 x 100 = 3492 exacto; RTP = 3492/3600 = 97/100
    m = analyze(GAME, params(mode="exact", value=2), 100)
    assert m.rtp == Fraction(97, 100) and m.house_edge == Fraction(3, 100)
    m = analyze(GAME, params(mode="exact", value=7), 100)  # 5,82 x 100 = 582 exacto
    assert m.rtp == Fraction(97, 100)
    m = analyze(GAME, params(mode="exact", value=6), 100)  # n=5: 6,98 x 100 = 698 (no 6,984): RTP < 97 %
    assert m.rtp == Fraction(5 * 698, 36 * 100) < Fraction(97, 100)


def test_varianza_formula_cerrada() -> None:
    p = params(mode="exact", value=7)
    bet = 100
    g = gross_payout(bet, 6)
    m = analyze(GAME, p, bet)
    prob = Fraction(6, 36)
    assert m.variance == g * g * prob * (1 - prob)
    assert m.volatility > 0 and m.std_dev > 0


def test_la_volatilidad_crece_cuanto_menos_probable_es_ganar() -> None:
    vol = [analyze(GAME, params(mode="exact", value=v), 1000).volatility for v in (7, 6, 5, 4, 3, 2)]
    assert vol == sorted(vol)  # 7 (6/36) < 6 (5/36) < ... < 2 (1/36)


# ------------------------------------------------------------------------------------------------ el sorteo (controlado)
def test_los_dados_salen_del_flujo_aleatorio_sin_sesgo_cada_cara_una_vez() -> None:
    """Con el muestreo del motor (3 bits, rechazo de 6 y 7), las 6 caras se aceptan exactamente una vez por dado."""
    p = params(mode="exact", value=7)
    seen = set()
    for first in range(6):
        for second in range(6):
            raw = GAME.draw(p, scripted_rng(first, second))
            assert raw == {"dice": [first + 1, second + 1]}
            seen.add(tuple(raw["dice"]))
    assert seen == set(PAIRS)
    # los valores 6 y 7 (fuera de rango) se descartan y se vuelve a sortear
    assert GAME.draw(p, scripted_rng(7, 6, 2, 6, 7, 5)) == {"dice": [3, 6]}


def test_el_sorteo_no_depende_de_la_seleccion() -> None:
    for p in SELECTIONS[:12]:
        assert GAME.draw(p, scripted_rng(1, 4)) == {"dice": [2, 5]}


# ------------------------------------------------------------------------------------------------ sin flotantes ni azar inseguro
def test_el_codigo_del_juego_no_usa_flotantes_ni_random() -> None:
    src = Path(dice_module.__file__).read_text(encoding="utf-8")
    code = re.sub(r'""".*?"""', "", src, flags=re.S)
    assert not re.search(r"\bfloat\(|import random|from random|Math\.random|\bsecrets\b|time\.|datetime", code)
    import ast

    tree = ast.parse(src)
    assert not [
        n for n in ast.walk(tree) if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)
    ]  # solo // (enteras), nunca /
    assert not [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, float)]


def test_ninguna_modalidad_acepta_valores_no_enteros_en_el_pago() -> None:
    assert isinstance(GAME.payout(100, params(mode="exact", value=7), Evaluation(outcome="win")), int)
    assert GAME.payout(100, params(mode="exact", value=7), Evaluation(outcome="lose")) == 0
