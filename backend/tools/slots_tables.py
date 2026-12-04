"""Genera las tablas de la especificación matemática de VOGEL SLOTS (probabilidad EXACTA de cada combinación en una
línea y su aporte al RTP). Se ejecuta dentro del contenedor del backend:  python -m tools.slots_tables > tablas.md"""

import json
import sys
from collections import Counter
from fractions import Fraction
from itertools import product
from math import prod
from pathlib import Path

from app.modules.games.slots import game as g
from app.modules.games.slots import model as m


def per_line() -> Counter[tuple[str, int]]:
    """{(símbolo, cantidad): combinaciones de 40^5} para UNA línea (todas las líneas tienen la misma distribución)."""
    out: Counter[tuple[str, int]] = Counter()
    for line in product(m.SYMBOLS, repeat=5):
        found = m.line_result(list(line))
        if found:
            out[(found[0], found[1])] += prod(m.SYMBOL_COUNTS[s] for s in line)
    return out


def main() -> None:
    total = 40**5
    ways = per_line()
    print("### Probabilidad exacta por combinación (una línea) y aporte al RTP\n")
    print(
        "| Combinación | Premio (× línea) | Combinaciones de 102 400 000 | Probabilidad en una línea | 1 de cada | Aporte al RTP |"
    )
    print("|---|---:|---:|---:|---:|---:|")
    rtp = Fraction(0)
    for symbol in m.PAYTABLE:
        for count in (3, 4, 5):
            n = ways[(symbol, count)]
            units = m.PAYTABLE[symbol][count - 3]
            share = Fraction(n * units, total)
            rtp += share
            every = f"{total / n:,.0f}".replace(",", " ") if n else "—"
            print(
                f"| {m.SYMBOL_NAMES[symbol]} ×{count} | {units} | {n:,} | {n / total:.6%} | {every} | {float(share):.4%} |".replace(
                    ",", " "
                )
            )
    assert rtp == g.RTP_LINES
    print(f"\nSuma de líneas = **{rtp}** = {float(rtp):.6%} (con 20 líneas y apuesta de 20 unidades).")
    print(f"\nAlguna combinación en una línea concreta: {sum(ways.values()) / total:.4%}.")
    if len(sys.argv) > 1:
        e = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
        print(
            "\n### Distribución de las rondas SIN giros gratis (enumeración exhaustiva; porcentaje sobre todas las rondas)\n"
        )
        print("| Pago respecto a la apuesta | Combinaciones | Porcentaje |\n|---|---:|---:|")
        for label, n in e["buckets_without_bonus"].items():
            print(f"| {label} | {int(n):,} | {int(n) / total:.4%} |".replace(",", " "))
        print("\n### Bonos en pantalla\n\n| Bonos | Combinaciones | Probabilidad |\n|---|---:|---:|")
        for k, n in enumerate(e["bonus_counts"]):
            print(f"| {k} | {int(n):,} | {int(n) / total:.6%} |".replace(",", " "))
        print(
            f"\nMáximo de líneas en un solo giro: {e['max_line_units_one_spin']} unidades ({e['max_line_units_one_spin'] / 20:g} veces la apuesta)."
        )


if __name__ == "__main__":
    main()
