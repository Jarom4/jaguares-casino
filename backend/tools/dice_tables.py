"""Genera las tablas matemáticas de Dados para docs/20-h4-dados-resultados.md con aritmética EXACTA (Fraction) usando las
mismas funciones que el juego. Uso (dentro del contenedor, con PYTHONPATH=/srv):  python tools/dice_tables.py"""

from fractions import Fraction

from app.modules.game_engine.analysis import analyze
from app.modules.games.dice.game import MULTIPLIER_CENTS, WAYS, DiceGame, DiceParams, all_valid_selections, gross_payout


def pct(f: Fraction, digits: int = 3) -> str:
    return f"{float(f) * 100:.{digits}f} %"


def main() -> None:
    game = DiceGame()
    sels = all_valid_selections()
    by_n: dict[int, list[DiceParams]] = {}
    for s in sels:
        by_n.setdefault(s.favorable, []).append(s)

    print("### Distribución de la suma\n")
    print("| Suma | Combinaciones | Probabilidad | Decimal |\n|---:|---:|---:|---:|")
    for s, w in WAYS.items():
        print(f"| {s} | {w} | {w}/36 | {pct(Fraction(w, 36), 2)} |")
    print(f"| **Total** | **{sum(WAYS.values())}** | **36/36 = 1** | **100 %** |\n")

    print("### Tabla de pagos por número de combinaciones ganadoras (n)\n")
    print(
        "| n | P(ganar) | Multiplicador | Pago bruto (apuesta 100) | Ganancia neta (100) | RTP real (100) | RTP real (1.000) | RTP real (5.000) | RTP mín. | RTP máx. | Ventaja máx. | Selecciones |"
    )
    print("|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    worst = Fraction(1)
    best = Fraction(0)
    for n in sorted(by_n):
        rtps = [Fraction(n * gross_payout(b, n), 36 * b) for b in range(100, 5001)]
        lo, hi = min(rtps), max(rtps)
        worst, best = min(worst, lo), max(best, hi)
        r = {b: Fraction(n * gross_payout(b, n), 36 * b) for b in (100, 1000, 5000)}
        print(
            f"| {n} | {n}/36 = {pct(Fraction(n, 36), 2)} | ×{MULTIPLIER_CENTS[n] / 100:.2f} | {gross_payout(100, n)} | +{gross_payout(100, n) - 100} | "
            f"{pct(r[100])} | {pct(r[1000])} | {pct(r[5000])} | {pct(lo)} | {pct(hi)} | {pct(1 - lo)} | {len(by_n[n])} |"
        )
    print(
        f"\nRTP real mínimo sobre todas las selecciones y apuestas enteras de 100 a 5.000: **{pct(worst)}**; máximo: **{pct(best)}**; ventaja de la casa entre **{pct(1 - best)}** y **{pct(1 - worst)}**.\n"
    )

    print("### Las 74 selecciones válidas\n")
    print("| Modalidad | Selección | Sumas ganadoras | n | P(ganar) | Multiplicador |\n|---|---|---|---:|---:|---:|")
    for s in sels:
        label = {
            "exact": f"= {s.value}",
            "range": f"{s.low}–{s.high}",
            "over": f"> {s.value}",
            "under": f"< {s.value}",
        }[s.mode]
        print(
            f"| {s.mode} | {label} | {','.join(str(x) for x in sorted(s.sums))} | {s.favorable} | {s.favorable}/36 | ×{MULTIPLIER_CENTS[s.favorable] / 100:.2f} |"
        )

    print("\n### Ejemplo con todas las magnitudes (suma exacta = 7, apuesta 1.000)\n")
    m = analyze(game, DiceParams(mode="exact", value=7), 1000)
    print(
        f"- P(ganar) = {m.p_win}, P(perder) = {m.p_lose}, pago bruto = {m.max_gross}, neto si gana = {m.max_gross - 1000}"
    )
    print(
        f"- E[pago] = {m.expected_gross} = {float(m.expected_gross):.4f}; RTP = {m.rtp} = {pct(m.rtp)}; ventaja = {pct(m.house_edge)}"
    )
    print(f"- Varianza = {m.variance}; desviación estándar = {m.std_dev:.2f}; volatilidad = {m.volatility:.3f}")


if __name__ == "__main__":
    main()
