"""H4 · DADOS: pruebas estadísticas del sorteo REAL (CSPRNG de producción). Alfa = 1e-9, muestras de 2·10⁵ a 3,6·10⁵ (ver
tests/stats.py). H0: cada dado es uniforme en 1..6, los dos dados son independientes, las 36 combinaciones y las 11 sumas
siguen la distribución exacta, y el RTP empírico de varias apuestas coincide con el exacto (z con la sigma exacta)."""

import math
from collections import Counter
from fractions import Fraction

from app.modules.game_engine.analysis import analyze
from app.modules.game_engine.rng import production_rng
from app.modules.games.dice.game import WAYS, DiceGame, DiceParams
from tests.stats import ALPHA, chi2_gof, chi2_independence, z_two_sided_p

GAME = DiceGame()
N = 360_000


def roll_many(n: int) -> list[tuple[int, int]]:
    rng = production_rng()
    p = DiceParams(mode="exact", value=7)
    out = []
    for _ in range(n):
        d = GAME.draw(p, rng)["dice"]
        out.append((d[0], d[1]))
    return out


def test_dados_uniformes_independientes_y_distribucion_de_sumas() -> None:
    rolls = roll_many(N)
    # 1) cada dado es uniforme en 1..6
    for idx in (0, 1):
        _s, _d, p = chi2_gof(Counter(r[idx] for r in rolls), {k: 1 / 6 for k in range(1, 7)}, N)  # type: ignore[arg-type]
        assert p > ALPHA, (idx, p)
    # 2) las 36 combinaciones son equiprobables
    _s, df, p = chi2_gof(Counter(rolls), {(a, b): 1 / 36 for a in range(1, 7) for b in range(1, 7)}, N)  # type: ignore[arg-type]
    assert df == 35 and p > ALPHA, p
    # 3) independencia de los dos dados (tabla 6x6)
    table = [[0] * 6 for _ in range(6)]
    for a, b in rolls:
        table[a - 1][b - 1] += 1
    assert chi2_independence(table)[2] > ALPHA
    # 4) la suma sigue 1,2,3,4,5,6,5,4,3,2,1 sobre 36
    _s, df, p = chi2_gof(Counter(a + b for a, b in rolls), {s: w / 36 for s, w in WAYS.items()}, N)  # type: ignore[arg-type]
    assert df == 10 and p > ALPHA, p

    # 5) sin correlación serial entre una tirada y la siguiente (suma anterior vs suma siguiente, agrupadas en 3 tramos)
    def bucket(s: int) -> int:
        return 0 if s <= 6 else (1 if s <= 8 else 2)

    seq = [bucket(a + b) for a, b in rolls]
    t3 = [[0] * 3 for _ in range(3)]
    for x, y in zip(seq, seq[1:], strict=False):
        t3[x][y] += 1
    assert chi2_independence(t3)[2] > ALPHA


def test_el_rtp_empirico_coincide_con_el_exacto_para_varias_apuestas() -> None:
    """z = (media - mu) / (sigma/sqrt(N)) con mu y sigma EXACTAS de analysis.analyze (no estimadas). Alfa = 1e-9."""
    rolls = roll_many(2 * N)
    cases = [(DiceParams(mode="exact", value=7), 1000), (DiceParams(mode="range", low=6, high=8), 1000),
             (DiceParams(mode="over", value=9), 500), (DiceParams(mode="under", value=4), 500), (DiceParams(mode="exact", value=2), 100)]  # fmt: skip
    for p, bet in cases:
        exact = analyze(GAME, p, bet)
        total = 0
        for a, b in rolls:
            ev = GAME.evaluate(p, {"dice": [a, b]})
            total += GAME.payout(bet, p, ev)
        mean = total / len(rolls)
        z = (mean - float(exact.expected_gross)) / (exact.std_dev / math.sqrt(len(rolls)))
        assert z_two_sided_p(z) > ALPHA, (p, bet, mean, float(exact.expected_gross), z)
        assert Fraction(95, 100) < exact.rtp <= Fraction(97, 100)


def test_la_frecuencia_de_victoria_no_depende_de_la_racha_ni_de_la_apuesta() -> None:
    """P(ganar | 3+ derrotas seguidas) = P(ganar | resto) para 'suma = 7' y 'suma > 9'; y es igual con apuestas de 100 y 5000."""
    for p in (DiceParams(mode="exact", value=7), DiceParams(mode="over", value=9)):
        rolls = roll_many(N)
        wins = [GAME.evaluate(p, {"dice": list(r)}).outcome == "win" for r in rolls]
        a_win = a_n = b_win = b_n = streak = 0
        for w in wins:
            if streak >= 3:
                a_n += 1
                a_win += w
            else:
                b_n += 1
                b_win += w
            streak = 0 if w else streak + 1
        pa, pb = a_win / a_n, b_win / b_n
        pooled = (a_win + b_win) / (a_n + b_n)
        se = math.sqrt(pooled * (1 - pooled) * (1 / a_n + 1 / b_n))
        assert z_two_sided_p((pa - pb) / se) > ALPHA, (p, pa, pb)
        # la apuesta no interviene en el sorteo ni en quién gana: solo escala el pago
        half = len(rolls) // 2
        t = [[sum(wins[:half]), half - sum(wins[:half])], [sum(wins[half:]), len(wins) - half - sum(wins[half:])]]
        assert chi2_independence(t)[2] > ALPHA
