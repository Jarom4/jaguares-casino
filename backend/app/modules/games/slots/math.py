"""Matemática EXACTA de VOGEL SLOTS (aritmética racional; sin simulación ni coma flotante en las magnitudes).

Método analítico: cada rodillo se detiene en una de sus 40 posiciones con la misma probabilidad e independencia, así que
el espacio completo son 40^5 = 102 400 000 resultados. En vez de recorrerlo, se programa dinámicamente rodillo a
rodillo el estado de una línea (valor esperado) y de CADA PAR de líneas (segundo momento), más la cantidad de bonos
(cruces con el bono). El contraste independiente es la enumeración exhaustiva de `tools/slots_enumerate.mjs`.

Con X = unidades de una ronda, B = unidades de líneas de un giro, K = bonos en pantalla, S(K) = unidades del bono,
N(K) = giros gratis y m = multiplicador de los giros gratis (F_i independientes y con la misma distribución que B):
    X = B + S(K) + m * (F_1 + ... + F_N(K))
    E[X]  = E[B] + E[S] + m E[N] E[B]
    E[X²] = E[(B+S)²] + 2m E[(B+S) N] E[B] + m² (E[N] E[B²] + E[N(N-1)] E[B]²)
"""

from collections import Counter
from collections.abc import Callable, Hashable
from fractions import Fraction
from functools import cache, lru_cache
from itertools import combinations
from typing import Any

from app.modules.games.slots import model as m

TOTAL_STOPS = m.STRIP_LENGTH**m.REELS_COUNT

# Estado de una línea mientras se leen los rodillos: ("open", comodines_iniciales, comodines_abiertos, objetivo, racha,
# racha_abierta) o ("done", resultado_en_unidades) cuando ya no puede cambiar.
State = tuple[Any, ...]
_START: State = ("open", 0, True, None, 0, True)


def _finish(wilds: int, target: str | None, run: int) -> int:
    best = m.PAYTABLE[m.WILD][wilds - 3] if wilds >= 3 else 0
    if target is not None and run >= 3:
        best = max(best, m.PAYTABLE[target][run - 3])
    return best


@cache
def step(state: State, symbol: str, reel: int) -> State:
    if state[0] == "done":
        return state
    _, wilds, wild_open, target, run, run_open = state
    if wild_open:
        if symbol == m.WILD:
            wilds, run = wilds + 1, run + 1
        else:
            wild_open = False
            if symbol == m.BONUS:
                run_open = False
            else:
                target, run = symbol, run + 1
    elif run_open:
        if symbol in (target, m.WILD):
            run += 1
        else:
            run_open = False
    if reel == m.REELS_COUNT - 1 or (not wild_open and not run_open):
        return ("done", _finish(wilds, target, run))
    return ("open", wilds, wild_open, target, run, run_open)


def _joint(reel: int, key: Callable[[list[str]], Hashable]) -> Counter[Any]:
    """Distribución (en número de paradas) de lo que `key` mira en la ventana de un rodillo."""
    return Counter(key(m.window(reel, stop)) for stop in range(m.STRIP_LENGTH))


def line_distribution(rows: tuple[int, ...]) -> Counter[tuple[int, int]]:
    """{(unidades de la línea, bonos en pantalla): nº de resultados} de entre los 40^5."""
    states: Counter[tuple[State, int]] = Counter({(_START, 0): 1})
    for reel in range(m.REELS_COUNT):
        seen = _joint(reel, lambda w, r=rows[reel]: (w[r], int(m.BONUS in w)))  # type: ignore[misc]
        nxt: Counter[tuple[State, int]] = Counter()
        for (state, k), ways in states.items():
            for (symbol, bonus), n in seen.items():
                nxt[(step(state, symbol, reel), k + bonus)] += ways * n
        states = nxt
    return Counter({(state[1], k): ways for (state, k), ways in states.items()})


def pair_product_sum(rows_a: tuple[int, ...], rows_b: tuple[int, ...]) -> int:
    """Suma sobre los 40^5 resultados de (unidades línea A) * (unidades línea B)."""
    states: Counter[tuple[State, State]] = Counter({(_START, _START): 1})
    for reel in range(m.REELS_COUNT):
        seen = _joint(reel, lambda w, a=rows_a[reel], b=rows_b[reel]: (w[a], w[b]))  # type: ignore[misc]
        nxt: Counter[tuple[State, State]] = Counter()
        for (sa, sb), ways in states.items():
            for (xa, xb), n in seen.items():
                na, nb = step(sa, xa, reel), step(sb, xb, reel)
                if (na[0] == "done" and na[1] == 0) or (nb[0] == "done" and nb[1] == 0):
                    continue  # el producto ya es cero
                nxt[(na, nb)] += ways * n
        states = nxt
    return sum(ways * sa[1] * sb[1] for (sa, sb), ways in states.items())


def bonus_distribution() -> dict[int, Fraction]:
    """P(K = k): como mucho hay un bono por ventana, e independencia entre rodillos."""
    states: Counter[int] = Counter({0: 1})
    for reel in range(m.REELS_COUNT):
        seen = _joint(reel, lambda w: w.count(m.BONUS))
        nxt: Counter[int] = Counter()
        for k, ways in states.items():
            for extra, n in seen.items():
                nxt[k + extra] += ways * n
        states = nxt
    return {k: Fraction(states[k], TOTAL_STOPS) for k in range(m.REELS_COUNT + 1)}


def _scatter_units(k: int) -> int:
    return m.SCATTER_MULTIPLIER.get(k, 0) * m.LINE_COUNT


def expectation() -> dict[str, Fraction]:
    """Valor esperado y RTP por componentes (todo respecto a la apuesta total de 20 unidades)."""
    lines = Fraction(0)
    for rows in m.PAYLINES:
        lines += Fraction(sum(units * ways for (units, _k), ways in line_distribution(rows).items()), TOTAL_STOPS)
    k = bonus_distribution()
    scatter = sum((k[i] * _scatter_units(i) for i in k), Fraction(0))
    spins = sum((k[i] * m.FREE_SPINS.get(i, 0) for i in k), Fraction(0))
    free = m.FREE_MULTIPLIER * spins * lines
    bet = m.LINE_COUNT
    return {
        "rtp_lines": lines / bet,
        "rtp_scatter": scatter / bet,
        "rtp_free": free / bet,
        "rtp": (lines + scatter + free) / bet,
        "expected_free_spins": spins,
        "trigger_probability": sum((k[i] for i in m.FREE_SPINS), Fraction(0)),
    }


@lru_cache(maxsize=1)
def variance_units() -> tuple[Fraction, Fraction]:
    """(E[X], Var[X]) en unidades, de forma exacta."""
    k_dist = bonus_distribution()
    e_b = Fraction(0)
    e_b_by_k: Counter[int] = Counter()  # Σ unidades * resultados, separado por K
    e_b2 = Fraction(0)
    for rows in m.PAYLINES:
        for (units, k), ways in line_distribution(rows).items():
            e_b_by_k[k] += units * ways
            e_b2 += Fraction(units * units * ways, TOTAL_STOPS)
    for total in e_b_by_k.values():
        e_b += Fraction(total, TOTAL_STOPS)
    for a, b in combinations(m.PAYLINES, 2):
        e_b2 += Fraction(2 * pair_product_sum(a, b), TOTAL_STOPS)
    s = {k: _scatter_units(k) for k in k_dist}
    n = {k: m.FREE_SPINS.get(k, 0) for k in k_dist}
    e_s = sum((k_dist[k] * s[k] for k in k_dist), Fraction(0))
    e_n = sum((k_dist[k] * n[k] for k in k_dist), Fraction(0))
    e_nn = sum((k_dist[k] * n[k] * (n[k] - 1) for k in k_dist), Fraction(0))
    e_b_s = sum((Fraction(e_b_by_k[k], TOTAL_STOPS) * s[k] for k in k_dist), Fraction(0))
    e_b_n = sum((Fraction(e_b_by_k[k], TOTAL_STOPS) * n[k] for k in k_dist), Fraction(0))
    e_s2 = sum((k_dist[k] * s[k] * s[k] for k in k_dist), Fraction(0))
    e_s_n = sum((k_dist[k] * s[k] * n[k] for k in k_dist), Fraction(0))
    mult = m.FREE_MULTIPLIER
    mean = e_b + e_s + mult * e_n * e_b
    second = (
        e_b2 + 2 * e_b_s + e_s2
        + 2 * mult * (e_b_n + e_s_n) * e_b
        + mult * mult * (e_n * e_b2 + e_nn * e_b * e_b)
    )  # fmt: skip
    return mean, second - mean * mean
