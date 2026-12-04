"""Matemática de BLACKJACK `bj6_s17` para docs/21-h5-blackjack-resultados.md: cálculos EXACTOS (Fraction) y simulación
INDEPENDIENTE (usa la reimplementación de las reglas de `verify_blackjack.py`, no el código de la aplicación).

Qué se calcula y bajo qué supuestos (importante: en Blackjack el RTP NO es único, depende de las decisiones del jugador):
  1. EXACTO, baraja finita de 6 mazos (312 cartas): probabilidad de Blackjack natural, de que el crupier lo tenga según su
     carta visible, y distribución final del crupier (17, 18, 19, 20, 21, Blackjack, se pasa) según su carta visible, con S17.
     Se quita de la baraja SOLO la carta visible; por intercambiabilidad, las cartas del jugador (desconocidas para el crupier)
     no cambian esa distribución.
  2. EXACTO, baraja INFINITA (aproximación de libro de texto, para decidir): valor esperado (por unidad apostada) de plantarse,
     pedir y doblar para cada total del jugador contra cada carta visible, y la acción óptima. De aquí sale la ESTRATEGIA DE
     REFERENCIA (más el cuadro habitual de divisiones). Las cifras de decisión son aproximadas (baraja infinita), no exactas
     para 6 mazos; la simulación mide la realidad de 6 mazos.
  3. SIMULACIÓN independiente con la estrategia de referencia sobre barajas de 6 mazos barajadas en cada ronda (como el casino):
     ventaja de la casa y RTP con intervalo de confianza, frecuencias de resultados y rendimiento por carta visible.
Estrategia de referencia = decisiones de máximo valor esperado (baraja infinita) + cuadro de divisiones; NO es la única posible.
"""

import importlib.util
import math
import random
import sys
from fractions import Fraction
from functools import cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("verify_blackjack", HERE / "verify_blackjack.py")
if _spec is None or _spec.loader is None:
    raise RuntimeError("no se encontro verify_blackjack.py")
vb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vb)

UP_LABEL = {1: "A", 2: "2", 3: "3", 4: "4", 5: "5", 6: "6", 7: "7", 8: "8", 9: "9", 10: "10"}


# ---------------------------------------------------------------------------------------------- 1. exacto, baraja finita
def p_natural() -> Fraction:
    """P(As + carta de valor 10 en las dos primeras cartas) con 6 mazos: 2 · (24 · 96) / (312 · 311)."""
    return Fraction(2 * 24 * 96, 312 * 311)


def dealer_distribution_finite(up: int) -> dict[str, Fraction]:
    """Distribución final del crupier con carta visible `up` (1 = As … 10) en una baraja de 6 mazos sin esa carta."""
    counts = [0] + [24] * 9 + [96]  # índice = valor 1..10
    counts[up] -= 1
    total_cards = 311

    @cache
    def finish(cnt: tuple[int, ...], hard: int, ace: bool, n: int, first: bool) -> tuple[tuple[str, Fraction], ...]:
        best = hard + 10 if ace and hard + 10 <= 21 else hard
        if not first and best >= 17:
            label = "bust" if best > 21 else str(best)
            return ((label, Fraction(1)),)
        acc: dict[str, Fraction] = {}
        for v in range(1, 11):
            if cnt[v] == 0:
                continue
            p = Fraction(cnt[v], n)
            nxt = list(cnt)
            nxt[v] -= 1
            two_cards = first
            h2, a2 = hard + v, ace or v == 1
            if two_cards and h2 + (10 if a2 and h2 + 10 <= 21 else 0) == 21:
                acc["BJ"] = acc.get("BJ", Fraction(0)) + p  # dos cartas = 21: Blackjack del crupier
                continue
            for lab, q in finish(tuple(nxt), h2, a2, n - 1, False):
                acc[lab] = acc.get(lab, Fraction(0)) + p * q
        return tuple(acc.items())

    out = dict(finish(tuple(counts), up, up == 1, total_cards, True))
    return {k: out.get(k, Fraction(0)) for k in ("17", "18", "19", "20", "21", "BJ", "bust")}


# ---------------------------------------------------------------------------------------------- 2. exacto, baraja infinita (decisiones)
P_CARD = {v: Fraction(1, 13) for v in range(1, 10)} | {10: Fraction(4, 13)}


@cache
def dealer_infinite(up: int) -> dict[str, Fraction]:
    """Distribución final del crupier (baraja infinita) CONDICIONADA a no tener Blackjack (la ronda sigue solo si no lo tiene)."""

    @cache
    def finish(hard: int, ace: bool) -> tuple[tuple[str, Fraction], ...]:
        best = hard + 10 if ace and hard + 10 <= 21 else hard
        if best >= 17:
            return (("bust" if best > 21 else str(best), Fraction(1)),)
        acc: dict[str, Fraction] = {}
        for v, p in P_CARD.items():
            for lab, q in finish(hard + v, ace or v == 1):
                acc[lab] = acc.get(lab, Fraction(0)) + p * q
        return tuple(acc.items())

    acc: dict[str, Fraction] = {}
    mass = Fraction(0)
    for v, p in P_CARD.items():
        if up in (1, 10) and ((up == 1 and v == 10) or (up == 10 and v == 1)):
            continue  # Blackjack del crupier: se excluye (condición de que la ronda continúe)
        mass += p
        for lab, q in finish(up + v, up == 1 or v == 1):
            acc[lab] = acc.get(lab, Fraction(0)) + p * q
    return {k: acc.get(k, Fraction(0)) / mass for k in ("17", "18", "19", "20", "21", "bust")}


def _stand_exact(total: int, up: int) -> Fraction:
    d = dealer_infinite(up)
    ev = d["bust"]
    for t in range(17, 22):
        ev += d[str(t)] * (1 if total > t else (0 if total == t else -1))
    return ev


@cache
def hit_value(hard: int, ace: bool, up: int) -> Fraction:
    """Valor esperado de la mano (hard, ace) sabiendo que ya recibió una carta extra: max(plantarse, pedir)."""
    best = hard + 10 if ace and hard + 10 <= 21 else hard
    if best > 21:
        return Fraction(-1)
    if best == 21:
        return _stand_exact(21, up)
    return max(_stand_exact(best, up), _hit_ev(hard, ace, up))


@cache
def _hit_ev(hard: int, ace: bool, up: int) -> Fraction:
    return sum((p * hit_value(hard + v, ace or v == 1, up) for v, p in P_CARD.items()), Fraction(0))


def double_ev(hard: int, ace: bool, up: int) -> Fraction:
    total = Fraction(0)
    for v, p in P_CARD.items():
        h2, a2 = hard + v, ace or v == 1
        best = h2 + 10 if a2 and h2 + 10 <= 21 else h2
        total += p * (Fraction(-1) if best > 21 else _stand_exact(best, up))
    return 2 * total


def best_action(hard: int, ace: bool, up: int) -> str:
    best = hard + 10 if ace and hard + 10 <= 21 else hard
    options = {"STAND": _stand_exact(best, up), "HIT": _hit_ev(hard, ace, up), "DOUBLE": double_ev(hard, ace, up)}
    return max(options, key=lambda k: options[k])


SPLIT_CHART = {  # valor de la carta -> cartas visibles contra las que se divide (cuadro habitual con DAS y S17)
    1: set(range(1, 11)), 8: set(range(1, 11)), 10: set(), 5: set(), 4: {5, 6}, 6: set(range(2, 7)),
    7: set(range(2, 8)), 9: {2, 3, 4, 5, 6, 8, 9}, 3: set(range(2, 8)), 2: set(range(2, 8)),
}  # fmt: skip


def strategy(round_: "vb.Round", legal: list[str]) -> str:
    """Estrategia de referencia: divide según el cuadro; si no, la acción de mayor valor esperado (baraja infinita)."""
    hand = round_.hands[round_.live]
    cards = hand["c"]
    up = vb.pts(round_.up)
    if "SPLIT" in legal and up in SPLIT_CHART.get(vb.pts(cards[0]), set()):
        return "SPLIT"
    hard = sum(vb.pts(c) for c in cards)
    ace = any(c % 13 == 0 for c in cards)
    action = best_action(hard, ace, up)
    if action == "DOUBLE" and "DOUBLE" not in legal:
        action = (
            "HIT"
            if _hit_ev(hard, ace, up) > _stand_exact(hard + 10 if ace and hard + 10 <= 21 else hard, up)
            else "STAND"
        )
    return action


# ---------------------------------------------------------------------------------------------- 3. simulación independiente
def simulate(n: int, seed: int = 20261124, bet: int = 100, variant: str = "bj6_s17") -> dict:
    rng = random.Random(seed)  # semilla fija: reproducible (solo para simulación; el casino usa el CSPRNG)
    stats = {"rounds": 0, "wagered": 0, "payout": 0, "sumsq": 0, "natural": 0, "dealer_bj": 0, "push_bj": 0, "hands": 0,
             "win": 0, "lose": 0, "push": 0, "bust": 0, "blackjack": 0, "splits": 0, "doubles": 0}  # fmt: skip
    per_up = {u: {"rounds": 0, "net": 0} for u in range(1, 11)}
    for _ in range(n):
        idx = rng.sample(range(vb.SHOE), 64)
        it = iter(c % 52 for c in idx)
        r = vb.Round(lambda it=it: next(it), bet, variant)
        while not r.over:
            r.apply(strategy(r, r.legal()))
        res = r.result()
        net = res["payout"] - res["wagered"]
        stats["rounds"] += 1
        stats["wagered"] += res["wagered"]
        stats["payout"] += res["payout"]
        stats["sumsq"] += net * net
        stats["dealer_bj"] += res["dealer"]["blackjack"]
        stats["natural"] += res["hands"][0]["natural"] and not res["hands"][0]["from_split"]
        stats["push_bj"] += res["hands"][0]["natural"] and res["dealer"]["blackjack"]
        stats["splits"] += res["actions"].count("SPLIT")
        stats["doubles"] += sum(h["doubled"] for h in res["hands"])
        for h in res["hands"]:
            stats["hands"] += 1
            stats[{"blackjack": "blackjack"}.get(h["outcome"], h["outcome"])] += 1
        u = vb.pts(r.up)
        per_up[u]["rounds"] += 1
        per_up[u]["net"] += net
    stats["per_up"] = per_up
    return stats


# ---------------------------------------------------------------------------------------------- informe
def pct(x: float | Fraction, d: int = 3) -> str:
    return f"{float(x) * 100:.{d}f} %"


def report(n: int) -> str:
    out: list[str] = []
    w = out.append
    w("## A. Exacto con baraja de 6 mazos (312 cartas)\n")
    pn = p_natural()
    w(f"- Probabilidad de **Blackjack natural** del jugador = 2·24·96 / (312·311) = **{pn}** = {pct(pn, 4)}.")
    w(
        f"- Probabilidad de Blackjack del crupier dada su carta visible: As visible → 96/311 = **{pct(Fraction(96, 311), 3)}**; carta de valor 10 visible → 24/311 = **{pct(Fraction(24, 311), 3)}**; otras → 0 (no hay comprobación)."
    )
    w(f"- Probabilidad incondicional de que el crupier tenga Blackjack = **{pn}** (por simetría).\n")
    w("Distribución final del crupier según su carta visible (S17, 6 mazos, exacta):\n")
    w(
        "| Visible | 17 | 18 | 19 | 20 | 21 (sin BJ) | Blackjack | Se pasa | Suma |\n|---|---:|---:|---:|---:|---:|---:|---:|---:|"
    )
    for up in range(2, 12):
        u = 1 if up == 11 else up
        d = dealer_distribution_finite(u)
        total = sum(d.values())
        assert total == 1
        w(
            f"| {'A' if u == 1 else u} | "
            + " | ".join(pct(d[k], 2) for k in ("17", "18", "19", "20", "21", "BJ", "bust"))
            + f" | {total} |"
        )
    w("")
    w(
        "## B. Valor esperado de las decisiones (baraja infinita, exacto; por crédito apostado, el crupier NO tiene Blackjack)\n"
    )
    w(
        "Total duro del jugador (dos cartas, sin pareja especial) contra cada carta visible. Acción óptima y su valor esperado:\n"
    )
    w(
        "| Jugador | "
        + " | ".join("A" if u == 1 else str(u) for u in (2, 3, 4, 5, 6, 7, 8, 9, 10, 1))
        + " |\n|---|"
        + "---|" * 10
    )
    for hard in range(5, 20):
        cells = []
        for u in (2, 3, 4, 5, 6, 7, 8, 9, 10, 1):
            a = best_action(hard, False, u)
            ev = {"STAND": _stand_exact(hard, u), "HIT": _hit_ev(hard, False, u), "DOUBLE": double_ev(hard, False, u)}[
                a
            ]
            cells.append(f"{a[0]} {float(ev):+.3f}")
        w(f"| duro {hard} | " + " | ".join(cells) + " |")
    for soft in range(13, 21):
        cells = []
        for u in (2, 3, 4, 5, 6, 7, 8, 9, 10, 1):
            a = best_action(soft - 10, True, u)
            ev = {
                "STAND": _stand_exact(soft, u),
                "HIT": _hit_ev(soft - 10, True, u),
                "DOUBLE": double_ev(soft - 10, True, u),
            }[a]
            cells.append(f"{a[0]} {float(ev):+.3f}")
        w(f"| suave {soft} | " + " | ".join(cells) + " |")
    w(
        "\nS = plantarse, H = pedir, D = doblar (cuando se puede; si no, la mejor de las otras). El valor esperado se refiere a UNA unidad apostada inicialmente (doblar ya incluye la apuesta doble).\n"
    )
    w(
        "Ejemplo: contra un 10, un 16 duro: plantarse "
        + f"{float(_stand_exact(16, 10)):+.4f}"
        + " frente a pedir "
        + f"{float(_hit_ev(16, False, 10)):+.4f}"
        + " (se pierde menos pidiendo, aunque ambas son negativas).\n"
    )
    millones = format(n, ",").replace(",", ".")
    w(
        f"## C. Simulación independiente con la estrategia de referencia ({millones} rondas; baraja de 6 mazos nueva en cada ronda)\n"
    )
    st = simulate(n)
    rounds, wag, pay = st["rounds"], st["wagered"], st["payout"]
    rtp = pay / wag
    mean_net = (pay - wag) / rounds
    var = st["sumsq"] / rounds - mean_net**2
    se_per_bet = math.sqrt(var / rounds) / (wag / rounds)  # error típico de la ventaja por unidad apostada (aprox.)
    w(
        f"- RTP medido (sobre lo apostado, incluyendo dobles y divisiones) = **{pct(rtp, 3)}**; ventaja de la casa = **{pct(1 - rtp, 3)}** ± {pct(1.96 * se_per_bet, 3)} (IC 95 %)."
    )
    w(
        f"- Blackjack natural del jugador: {pct(st['natural'] / rounds, 3)} de las rondas (exacto {pct(pn, 3)}); Blackjack del crupier: {pct(st['dealer_bj'] / rounds, 3)}; ambos: {pct(st['push_bj'] / rounds, 3)}."
    )
    hands = st["hands"]
    w(
        f"- Resultado por mano ({hands:,} manos): victoria (1:1) {pct(st['win'] / hands, 2)} · Blackjack (3:2) {pct(st['blackjack'] / hands, 2)} · empate {pct(st['push'] / hands, 2)} · derrota {pct(st['lose'] / hands, 2)} · se pasa {pct(st['bust'] / hands, 2)}.".replace(
            ",", "."
        )
    )
    w(f"- Divisiones por ronda: {st['splits'] / rounds:.4f}; manos dobladas por ronda: {st['doubles'] / rounds:.4f}.\n")
    w("Rendimiento neto medio por ronda (en unidades de apuesta) según la carta visible del crupier:\n")
    w("| Visible | Rondas | Neto medio |\n|---|---:|---:|")
    for u in (2, 3, 4, 5, 6, 7, 8, 9, 10, 1):
        d = st["per_up"][u]
        w(f"| {'A' if u == 1 else u} | {d['rounds']:,} | {d['net'] / d['rounds'] / 100:+.4f} |".replace(",", "."))
    return "\n".join(out)


if __name__ == "__main__":
    print(report(int(sys.argv[1]) if len(sys.argv) > 1 else 200_000))
