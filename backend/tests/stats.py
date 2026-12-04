"""Utilidades estadísticas SOLO para pruebas (sin SciPy): chi-cuadrado y su cola, y una prueba z.

Interpretación (importante): una prueba estadística NO demuestra matemáticamente la corrección; solo no encuentra desviaciones
detectables con el tamaño de muestra usado. Las pruebas de este proyecto fijan una tolerancia MUY conservadora (alfa = 1e-9):
con una fuente correcta fallarían por azar con probabilidad de 1 entre mil millones por prueba, y con tamaños de muestra de
centenares de miles detectan sesgos relativos de pocos puntos porcentuales (ver docs/19 §Pruebas estadísticas).
"""

import math
from collections import Counter
from collections.abc import Hashable, Iterable

ALPHA = 1e-9


def _gamma_q(a: float, x: float) -> float:
    """Gamma incompleta regularizada superior Q(a, x) (series y fracción continua, Numerical Recipes)."""
    if x < 0 or a <= 0:
        raise ValueError("argumentos inválidos")
    if x == 0:
        return 1.0
    gln = math.lgamma(a)
    if x < a + 1:
        ap, total, delta = a, 1.0 / a, 1.0 / a
        for _ in range(10_000):
            ap += 1
            delta *= x / ap
            total += delta
            if abs(delta) < abs(total) * 1e-15:
                break
        return 1.0 - total * math.exp(-x + a * math.log(x) - gln)
    b = x + 1.0 - a
    c = 1.0 / 1e-300
    d = 1.0 / b
    h = d
    for i in range(1, 10_000):
        an = -i * (i - a)
        b += 2.0
        d = an * d + b
        d = 1e-300 if abs(d) < 1e-300 else d
        c = b + an / c
        c = 1e-300 if abs(c) < 1e-300 else c
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < 1e-15:
            break
    return math.exp(-x + a * math.log(x) - gln) * h


def chi2_sf(statistic: float, df: int) -> float:
    """P(X >= statistic) para X ~ chi-cuadrado con `df` grados de libertad."""
    return _gamma_q(df / 2.0, statistic / 2.0)


def chi2_gof(observed: Counter[Hashable], expected_prob: dict[Hashable, float], n: int) -> tuple[float, int, float]:
    """Bondad de ajuste: (estadístico, grados de libertad, valor p)."""
    stat = 0.0
    for key, p in expected_prob.items():
        e = n * p
        stat += (observed.get(key, 0) - e) ** 2 / e
    df = len(expected_prob) - 1
    return stat, df, chi2_sf(stat, df)


def chi2_independence(table: list[list[int]]) -> tuple[float, int, float]:
    """Independencia (o homogeneidad) en una tabla de contingencia: (estadístico, gl, valor p)."""
    rows = [sum(r) for r in table]
    cols = [sum(c) for c in zip(*table, strict=True)]
    n = sum(rows)
    stat = 0.0
    for i, r in enumerate(table):
        for j, obs in enumerate(r):
            e = rows[i] * cols[j] / n
            if e > 0:
                stat += (obs - e) ** 2 / e
    df = (len(table) - 1) * (len(table[0]) - 1)
    return stat, df, chi2_sf(stat, df)


def z_two_sided_p(z: float) -> float:
    return math.erfc(abs(z) / math.sqrt(2))


def count_all(values: Iterable[Hashable]) -> Counter[Hashable]:
    return Counter(values)
