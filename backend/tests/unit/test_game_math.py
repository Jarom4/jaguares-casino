"""Matemática EXACTA del motor (aritmética racional): probabilidades, RTP, ventaja de la casa, varianza, desviación estándar,
volatilidad y pagos enteros con redondeo documentado. Los juegos usados son sintéticos (solo de prueba)."""

import math
from fractions import Fraction

import pytest

from app.modules.game_engine.analysis import analyze
from app.modules.game_engine.contract import Evaluation, OutcomeProbability
from tests.synthetic_games import ThresholdParams, UniformThreshold, Wheel


def threshold(k: int) -> ThresholdParams:
    return ThresholdParams(target=k)


# ------------------------------------------------------------------------------------------------ umbral uniforme
def test_probabilidades_y_clasificacion_de_resultados() -> None:
    g = UniformThreshold()
    m = analyze(g, threshold(50), 100)
    assert m.total_probability == 1
    assert (m.p_win, m.p_lose, m.p_push) == (Fraction(1, 2), Fraction(1, 2), Fraction(0))
    # con apuesta 100 el pago bruto ganador es 198 (neto +98): ganar y perder son conceptos distintos de empatar
    assert g.payout(100, threshold(50), Evaluation(outcome="win")) == 198


def test_rtp_exacto_sin_redondeo_es_99_por_ciento() -> None:
    m = analyze(UniformThreshold(), threshold(50), 100)  # 198 * 1/2 / 100 = 99/100
    assert m.rtp == Fraction(99, 100) and m.house_edge == Fraction(1, 100) and m.expected_net == Fraction(-1)


def test_el_redondeo_hacia_la_casa_cambia_el_rtp_y_se_calcula_con_el_suelo() -> None:
    """Con apuesta 10 el pago ideal sería 19.8; se paga 19 (suelo). El RTP REAL de esa apuesta es 95 %, no 99 %."""
    g = UniformThreshold()
    assert g.payout(10, threshold(50), Evaluation(outcome="win")) == 19
    m = analyze(g, threshold(50), 10)
    assert m.rtp == Fraction(19, 20) == Fraction(95, 100) and m.house_edge == Fraction(1, 20)
    assert m.rtp < Fraction(99, 100)  # el redondeo SOLO favorece a la casa, y se documenta; nunca crea créditos


@pytest.mark.parametrize("k", [1, 2, 10, 33, 50, 75, 99])
@pytest.mark.parametrize("bet", [10, 11, 99, 100, 1000])
def test_el_rtp_nunca_supera_el_nominal_y_las_probabilidades_suman_uno(k: int, bet: int) -> None:
    m = analyze(UniformThreshold(), threshold(k), bet)
    assert m.total_probability == 1 and m.p_win + m.p_push == Fraction(
        k, 100
    )  # con k=99 el pago iguala la apuesta: es empate (neto 0)
    assert m.rtp <= Fraction(99, 100)  # el suelo nunca paga de más
    assert m.house_edge == 1 - m.rtp >= Fraction(1, 100)


def test_varianza_y_desviacion_estandar_coinciden_con_la_formula_cerrada() -> None:
    """Var[G] = G² p (1-p) para un pago G con probabilidad p y 0 en otro caso."""
    k, bet = 20, 100
    g = UniformThreshold().payout(bet, threshold(k), Evaluation(outcome="win"))  # 495
    p = Fraction(k, 100)
    m = analyze(UniformThreshold(), threshold(k), bet)
    assert m.variance == g * g * p * (1 - p)
    assert math.isclose(m.std_dev, math.sqrt(float(m.variance)), rel_tol=1e-12)
    assert math.isclose(m.volatility, m.std_dev / bet, rel_tol=1e-12)


def test_la_volatilidad_crece_cuando_baja_la_probabilidad_de_ganar() -> None:
    g = UniformThreshold()
    vol = [analyze(g, threshold(k), 100).volatility for k in (90, 50, 10, 2)]
    assert vol == sorted(vol)  # mismo RTP aproximado, riesgo (volatilidad) distinto: no son equivalentes


def test_min_y_max_de_pago() -> None:
    m = analyze(UniformThreshold(), threshold(1), 1000)
    assert (m.min_gross, m.max_gross) == (0, 1000 * 99 * 100 // 100)


def test_pagos_exactos_en_enteros_sin_flotantes_con_apuestas_enormes() -> None:
    g = UniformThreshold()
    bet = 2**50 + 12345
    for k in (1, 3, 7, 33, 99):
        got = g.payout(bet, threshold(k), Evaluation(outcome="win"))
        assert isinstance(got, int) and got == (bet * 99 * 100) // (100 * k)
        assert got == math.floor(Fraction(bet * 99, k))  # igualdad con aritmética racional exacta


# ------------------------------------------------------------------------------------------------ rueda con empate
def test_rueda_probabilidades_empate_y_rtp() -> None:
    m = analyze(Wheel(), Wheel().parse_params({}), 100)
    assert m.total_probability == 1
    assert (m.p_win, m.p_push, m.p_lose) == (Fraction(25, 100), Fraction(20, 100), Fraction(55, 100))
    assert (
        m.expected_gross
        == Fraction(0.55) * 0 + Fraction(20, 100) * 100 + Fraction(20, 100) * 200 + Fraction(5, 100) * 500
    )
    assert m.rtp == Fraction(85, 100) and m.house_edge == Fraction(15, 100)


def test_el_empate_devuelve_la_apuesta_y_no_es_ni_ganar_ni_perder() -> None:
    w = Wheel()
    assert w.payout(100, w.parse_params({}), Evaluation(outcome="push")) == 100  # pago bruto = apuesta, neto 0


def test_nueva_tabla_de_pagos_es_otra_version_con_otro_rtp() -> None:
    v1 = analyze(Wheel(), Wheel().parse_params({}), 100)
    v2 = analyze(Wheel(paytable="1.1.0", big=(6, 1)), Wheel().parse_params({}), 100)
    assert v1.rtp == Fraction(85, 100) and v2.rtp == Fraction(90, 100)


# ------------------------------------------------------------------------------------------------ validación de distribuciones
class _BadSum(UniformThreshold):
    def outcomes(self, params):  # type: ignore[no-untyped-def]
        return [OutcomeProbability(raw={"n": 0}, probability=Fraction(1, 2))]


class _NegativePayout(UniformThreshold):
    def payout(self, bet, params, evaluation):  # type: ignore[no-untyped-def]
        return -5


def test_una_distribucion_que_no_suma_uno_se_rechaza() -> None:
    with pytest.raises(ValueError, match="suman"):
        analyze(_BadSum(game_id="test_badsum"), threshold(50), 100)


def test_un_pago_negativo_o_una_apuesta_invalida_se_rechazan() -> None:
    with pytest.raises(ValueError, match="no negativo"):
        analyze(_NegativePayout(game_id="test_negpay"), threshold(50), 100)
    with pytest.raises(ValueError, match="positiva"):
        analyze(UniformThreshold(), threshold(50), 0)
