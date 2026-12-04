"""Pruebas ESTADÍSTICAS del generador y de la imparcialidad (H3).

Diseño (para que no sean frágiles):
  * Prueba de bondad de ajuste / independencia chi-cuadrado y prueba z, con alfa = 1e-9 (ver tests/stats.py): con una fuente
    correcta una prueba falla por azar con probabilidad ~1e-9, es decir, nunca en la práctica; no se usan semillas fijas
    porque el generador de producción no admite semillas (a propósito).
  * H0 de cada prueba: la distribución observada es la teórica (o las variables son independientes / homogéneas).
    Se RECHAZA H0 solo si el valor p < 1e-9.
  * Tamaño de muestra: 2e5 a 4e5 por prueba. Con N = 2e5 sobre n = 100 valores, el esperado por celda es 2000 y la
    desviación típica ~45 (2,2 %): un sesgo relativo superior a ~10 % en una celda ya es detectable con alfa = 1e-9.
  * Para demostrar que las pruebas TIENEN POTENCIA, cada una se contrasta con una MUTACIÓN defectuosa (sesgo de módulo,
    «pity timer», correlación) que debe ser rechazada.
  * Una prueba estadística no demuestra la corrección: solo no encuentra desviaciones detectables. La corrección del
    muestreo se demuestra de forma exhaustiva en test_rng.py.
"""

import math
import os
from collections import Counter

from app.modules.game_engine.analysis import analyze
from app.modules.game_engine.rng import production_rng
from tests.stats import ALPHA, chi2_gof, chi2_independence, z_two_sided_p
from tests.synthetic_games import Adaptive, ThresholdParams, UniformThreshold, Wheel

N = 200_000


def uniform(n: int) -> dict[object, float]:
    return {i: 1 / n for i in range(n)}


# ------------------------------------------------------------------------------------------------ uniformidad
def test_randbelow_es_uniforme_para_varios_rangos() -> None:
    rng = production_rng()
    for n in (2, 3, 6, 10, 37, 100, 257):
        obs = Counter(rng.randbelow(n) for _ in range(N))
        _stat, _df, p = chi2_gof(obs, uniform(n), N)  # type: ignore[arg-type]
        assert p > ALPHA, (n, p)


def test_independencia_serial_de_valores_consecutivos() -> None:
    """H0: X_i y X_{i+1} son independientes (tabla 6x6 de pares consecutivos de un dado de 6 caras)."""
    rng = production_rng()
    xs = [rng.randbelow(6) for _ in range(N + 1)]
    table = [[0] * 6 for _ in range(6)]
    for a, b in zip(xs, xs[1:], strict=False):
        table[a][b] += 1
    _stat, df, p = chi2_independence(table)
    assert df == 25 and p > ALPHA, p


def test_barajado_uniforme_sobre_las_24_permutaciones() -> None:
    rng = production_rng()
    obs: Counter[tuple[int, ...]] = Counter()
    for _ in range(N):
        items = [0, 1, 2, 3]
        rng.shuffle(items)
        obs[tuple(items)] += 1
    assert len(obs) == 24
    _s, _d, p = chi2_gof(obs, {k: 1 / 24 for k in obs}, N)  # type: ignore[arg-type]
    assert p > ALPHA, p


def test_los_bits_individuales_son_equiprobables() -> None:
    rng = production_rng()
    n_bits = 16
    ones = [0] * n_bits
    for _ in range(N):
        v = rng.randbelow(2**n_bits)
        for b in range(n_bits):
            ones[b] += (v >> b) & 1
    for b, c in enumerate(ones):
        z = (c - N / 2) / math.sqrt(N / 4)
        assert z_two_sided_p(z) > ALPHA, (b, z)


# ------------------------------------------------------------------------------------------------ pesos y RTP empírico
def test_indice_ponderado_respeta_los_pesos() -> None:
    rng = production_rng()
    weights = [55, 20, 20, 5]
    obs = Counter(rng.weighted_index(weights) for _ in range(N))
    _s, _d, p = chi2_gof(obs, {i: w / 100 for i, w in enumerate(weights)}, N)  # type: ignore[arg-type]
    assert p > ALPHA, p


def test_rtp_empirico_coincide_con_el_exacto_dentro_de_la_tolerancia() -> None:
    """H0: la media del pago por ronda es la esperada (85 % para la rueda con apuesta 100).
    Estadístico z = (media - mu) / (sigma / sqrt(N)) con sigma exacta de analysis.analyze (no estimada)."""
    game, rng = Wheel(), production_rng()
    params = game.parse_params({})
    exact = analyze(game, params, 100)
    total = 0
    for _ in range(N * 2):
        ev = game.evaluate(params, game.draw(params, rng))
        total += game.payout(100, params, ev)
    mean = total / (N * 2)
    z = (mean - float(exact.expected_gross)) / (exact.std_dev / math.sqrt(N * 2))
    assert z_two_sided_p(z) > ALPHA, (mean, z)
    assert abs(mean / 100 - float(exact.rtp)) < 0.02  # tolerancia absoluta adicional de 2 puntos de RTP


def test_frecuencia_de_victoria_del_umbral_coincide_con_la_teorica() -> None:
    g, rng = UniformThreshold(), production_rng()
    for target in (5, 50, 95):
        params = ThresholdParams(target=target)
        wins = sum(g.evaluate(params, g.draw(params, rng)).outcome == "win" for _ in range(N))
        z = (wins - N * target / 100) / math.sqrt(N * (target / 100) * (1 - target / 100))
        assert z_two_sided_p(z) > ALPHA, (target, z)


# ------------------------------------------------------------------------------------------------ imparcialidad
def _win_rate_after_streak(game: UniformThreshold, n: int, streak: int = 3) -> tuple[float, float, int, int]:
    """Frecuencia de victoria tras >= `streak` derrotas seguidas vs. en el resto de casos."""
    rng, params = production_rng(), ThresholdParams(target=50)
    losses = 0
    a_win = a_n = b_win = b_n = 0
    for _ in range(n):
        won = game.evaluate(params, game.draw(params, rng)).outcome == "win"
        if losses >= streak:
            a_n += 1
            a_win += won
        else:
            b_n += 1
            b_win += won
        losses = 0 if won else losses + 1
    return a_win / a_n, b_win / b_n, a_n, b_n


def _two_proportion_p(p1: float, n1: int, p2: float, n2: int) -> float:
    pooled = (p1 * n1 + p2 * n2) / (n1 + n2)
    se = math.sqrt(pooled * (1 - pooled) * (1 / n1 + 1 / n2))
    return z_two_sided_p((p1 - p2) / se)


def test_la_probabilidad_de_ganar_no_depende_de_la_racha_previa() -> None:
    """H0: P(ganar | 3+ derrotas previas) = P(ganar | resto). Con el juego honesto no se rechaza."""
    pa, pb, na, nb = _win_rate_after_streak(UniformThreshold(), 400_000)
    assert na > 30_000
    assert _two_proportion_p(pa, na, pb, nb) > ALPHA, (pa, pb)


def test_la_prueba_DETECTA_un_juego_que_ajusta_la_probabilidad_tras_una_racha() -> None:
    """MUTACIÓN: 'pity timer'. La prueba anterior debe rechazarlo (si no, no tendría potencia)."""
    pa, pb, na, nb = _win_rate_after_streak(Adaptive(), 400_000)
    assert pa > 0.95 and abs(pb - 0.5) < 0.05
    assert _two_proportion_p(pa, na, pb, nb) < ALPHA


def test_la_prueba_DETECTA_el_sesgo_de_modulo() -> None:
    """MUTACIÓN: reducir un byte con `% 200` (sesgo de módulo): los valores 0..55 salen el doble de veces."""
    obs = Counter(os.urandom(1)[0] % 200 for _ in range(N))
    _s, _d, p = chi2_gof(obs, uniform(200), N)  # type: ignore[arg-type]
    assert p < ALPHA


def test_la_prueba_DETECTA_correlacion_serial() -> None:
    """MUTACIÓN: un generador que repite el valor anterior con probabilidad 1/6 extra."""
    rng = production_rng()
    prev, xs = 0, []
    for _ in range(N):
        x = prev if rng.randbelow(6) == 0 else rng.randbelow(6)
        xs.append(x)
        prev = x
    table = [[0] * 6 for _ in range(6)]
    for a, b in zip(xs, xs[1:], strict=False):
        table[a][b] += 1
    assert chi2_independence(table)[2] < ALPHA


def test_los_resultados_son_homogeneos_entre_apuestas_y_los_pagos_proporcionales() -> None:
    """Independencia del tamaño de la apuesta: el sorteo no recibe la apuesta (ver test_game_contract), y la tasa de
    victoria con apuesta 10, 100 y 1000 es homogénea (chi-cuadrado de homogeneidad); el pago escala exactamente."""
    g, rng, params = UniformThreshold(), production_rng(), ThresholdParams(target=50)
    table = []
    for bet in (10, 100, 1000):
        wins = sum(g.evaluate(params, g.draw(params, rng)).outcome == "win" for _ in range(N))
        table.append([wins, N - wins])
        won = g.payout(bet, params, g.evaluate(params, {"n": 0}))
        assert won == (bet * 99 * 100) // (100 * 50)
    assert chi2_independence(table)[2] > ALPHA
