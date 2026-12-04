"""Genera la matemática de Plinko, Mines y Crash (tablas EXACTAS) o una simulación de contraste con el generador real.

    python -m tools.arcade_report tablas      > matematica.md
    python -m tools.arcade_report simulacion  > simulacion.txt

La simulación NO define ningún RTP: solo comprueba que el motor se comporta como dice el cálculo exacto.
"""

import math
import sys
from fractions import Fraction

from app.modules.game_engine.rng import production_rng
from app.modules.games.crash import game as cr
from app.modules.games.mines import game as mn
from app.modules.games.plinko import game as pk


def pct(f: Fraction, digits: int = 4) -> str:
    return f"{f.numerator * 100 / f.denominator:.{digits}f} %"


def plinko() -> None:
    print("# Plinko — 9 configuraciones\n")
    print("P(casilla k) = C(n,k) / 2^n. Multiplicador = m10/10. EV por crédito = RTP − 1.\n")
    print(
        "| Filas | Riesgo | Casillas | RTP exacto | RTP | Ventaja | Valor esperado | Desv. (× apuesta) | Paga > apuesta | Máximo |"
    )
    print("|---:|---|---:|---|---:|---:|---:|---:|---:|---:|")
    for rows, risk in pk.TABLES:
        r, s = pk.rtp(rows, risk), pk.stats(rows, risk)
        print(
            f"| {rows} | {risk} | {rows + 1} | {r} | {pct(r)} | {pct(1 - r)} | −{pct(1 - r)} | {s['std_dev']} | "
            f"{s['above_bet_percent']} % | {s['max_multiplier_x10'] / 10}× |"
        )
    for rows, risk in pk.TABLES:
        print(
            f"\n### {rows} filas, riesgo {risk}\n\n| Casilla | Probabilidad exacta | % | Multiplicador | Aporte al RTP |\n|---:|---|---:|---:|---:|"
        )
        for k, m10 in enumerate(pk.TABLES[(rows, risk)]):
            p = pk.probability(rows, k)
            print(f"| {k + 1} | {p} | {pct(p)} | {m10 / 10}× | {pct(p * Fraction(m10, 10))} |")


def mines() -> None:
    print("\n# Mines — 25 casillas\n")
    print(
        "P(sobrevivir k) = C(25−m,k)/C(25,k). Multiplicador exacto = 99/100 ÷ P. RTP antes del redondeo = 99 % en cada celda "
        "(ventaja 1 %, valor esperado −0.01 por crédito). Desviación = al cobrar exactamente en k.\n"
    )
    for m in range(mn.MIN_MINES, mn.MAX_MINES + 1):
        print(
            f"\n### {m} {'mina' if m == 1 else 'minas'}\n\n| k | Mina en la elección k | P(llegar a k) | Multiplicador exacto | Mostrado | Desv. |\n|---:|---:|---:|---|---:|---:|"
        )
        for row in mn.table(m):
            k = row["picks"]
            print(
                f"| {k} | {pct(Fraction(m, 25 - k + 1), 2)} | {row['survive_percent']} % | {row['multiplier']} | {row['multiplier_x100'] / 100:.2f}× | {row['std_dev']} |"
            )


def crash() -> None:
    print("\n# Crash\n")
    print(f"X = min(⌊99·N/(N−u)⌋, {cr.MAX_X100}) con N = 2^52. P(X ≥ c) = ⌊99·N/c⌋/N. Cobrar en c vale si c ≤ X.\n")
    print(
        "| Objetivo | P(llegar) exacta | % | RTP | Ventaja | Valor esperado | Desv. (× apuesta) | Segundos de vuelo |\n|---:|---|---:|---:|---:|---:|---:|---:|"
    )
    for c in (101, 110, 125, 150, 200, 300, 500, 1_000, 2_000, 5_000, 10_000, 100_000):
        t = cr.target_math(c)
        p = cr.p_reach(c)
        rtp = p * Fraction(c, 100)
        print(
            f"| {c / 100:.2f}× | {p} | {t['win_percent']} % | {pct(rtp, 6)} | {pct(1 - rtp, 6)} | −{pct(1 - rtp, 6)} | {t['std_dev']} | {cr.first_tick(c, strictly_above=False) * cr.TICK_MS / 1000:.2f} |"
        )
    print(f"\nRondas en las que no se puede cobrar (X ≤ 100): {pct(1 - cr.p_reach(101), 6)}.")


def simulate() -> int:
    rng = production_rng()
    rows_out: list[tuple[str, float, float, float]] = []
    for rows, risk in pk.TABLES:
        game, n = pk.PlinkoGame(), 150_000
        params = game.parse_params({"rows": rows, "risk": risk})
        total = sum(pk.TABLES[(rows, risk)][sum(game.draw(params, rng)["path"])] for _ in range(n)) / 10 / n
        rows_out.append(
            (f"plinko {rows} {risk}", total, float(pk.rtp(rows, risk)), math.sqrt(pk.variance(rows, risk) / n))
        )
    field = mn.MinesGame()
    for m, k in ((1, 5), (3, 3), (10, 2), (24, 1)):
        n = 150_000
        params = field.parse_params({"mines": m})
        alive = 0
        for _ in range(n):
            layout = field.new_shoe(params, rng)
            alive += not set(layout[:m]) & set(range(k))
        p = mn.survive(m, k)
        rows_out.append(
            (
                f"mines {m} minas, cobrar en {k}: sobrevivir",
                alive / n,
                float(p),
                math.sqrt(float(p) * (1 - float(p)) / n),
            )
        )
    curve = cr.CrashGame()
    empty = curve.parse_params({})
    n = 2_000_000
    points = [curve.new_shoe(empty, rng)[0] for _ in range(n)]
    for c in (101, 150, 200, 1_000, 10_000):
        p = float(cr.p_reach(c))
        rows_out.append(
            (f"crash llegar a {c / 100:.2f}x", sum(x >= c for x in points) / n, p, math.sqrt(p * (1 - p) / n))
        )
    print("Simulación de contraste con el generador de producción (no define ningún RTP)")
    worst = 0.0
    for name, seen, exact, error in rows_out:
        z = (seen - exact) / error
        worst = max(worst, abs(z))
        print(f"{name:42s} observado {seen:.6f} · exacto {exact:.6f} · {z:+.2f} errores estándar")
    verdict = "DENTRO DE LO ESPERADO" if worst < 5 else "FUERA DE LO ESPERADO"
    print(f"{verdict} (peor desviación {worst:.2f})")
    return 0 if worst < 5 else 1


def main() -> int:
    if len(sys.argv) > 1 and sys.argv[1] == "simulacion":
        return simulate()
    plinko()
    mines()
    crash()
    return 0


if __name__ == "__main__":
    sys.exit(main())
