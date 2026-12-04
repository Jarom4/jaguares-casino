"""Matemática de BACCARAT Punto Banco (8 barajas) para docs/24: cálculo EXACTO (Fraction) y simulación independiente.

Independiente de la aplicación: usa las reglas del verificador (`verify_baccarat.py`, tabla de Banker como matriz) y un
algoritmo distinto del servidor: un ÁRBOL de probabilidad que reparte carta a carta y solo pide las que las reglas exigen.

Supuestos: 416 cartas (8 barajas), baraja completa recién mezclada en cada ronda, reparto sin reposición, Banker paga
0,95:1, Tie 8:1, y en empate se devuelven Player y Banker.

Uso:  python tools/baccarat_math.py [rondas_de_simulacion]
"""

import importlib.util
import random
import sys
from fractions import Fraction
from functools import lru_cache
from pathlib import Path

_spec = importlib.util.spec_from_file_location("verify_baccarat", Path(__file__).with_name("verify_baccarat.py"))
if _spec is None or _spec.loader is None:
    raise RuntimeError("no se encontro el verificador")
vb = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(vb)


class _NeedCard(Exception):
    pass


def _card(value: int) -> int:
    return 9 if value == 0 else value - 1


@lru_cache(maxsize=1)
def leaves() -> list[tuple[Fraction, list[int], list[int]]]:
    """Todas las rondas posibles (por valores) con su probabilidad exacta."""
    out: list[tuple[Fraction, list[int], list[int]]] = []

    def explore(prefix: list[int], counts: list[int], remaining: int, num: int, den: int) -> None:
        it = iter(prefix)

        def draw() -> int:
            try:
                return _card(next(it))
            except StopIteration:
                raise _NeedCard from None

        try:
            player, banker = vb.deal(draw)
        except _NeedCard:
            for value in range(10):
                if counts[value]:
                    n = counts[value]
                    counts[value] -= 1
                    explore([*prefix, value], counts, remaining - 1, num * n, den * remaining)
                    counts[value] += 1
            return
        out.append((Fraction(num, den), player, banker))

    explore([], [128, *([32] * 9)], 416, 1, 1)
    return out


@lru_cache(maxsize=1)
def exact() -> dict:
    zero = Fraction(0)
    win = {"player": zero, "banker": zero, "tie": zero}
    natural_any = natural_player = natural_banker = zero
    third_player = third_banker = zero
    cards_used = {4: zero, 5: zero, 6: zero}
    totals = {"player": [zero] * 10, "banker": [zero] * 10}
    for p, player, banker in leaves():
        winner = vb.winner_of(player, banker)
        win[winner] += p
        pn = vb.score(player[:2]) >= 8
        bn = vb.score(banker[:2]) >= 8
        natural_any += p if pn or bn else 0
        natural_player += p if pn else 0
        natural_banker += p if bn else 0
        third_player += p if len(player) == 3 else 0
        third_banker += p if len(banker) == 3 else 0
        cards_used[len(player) + len(banker)] += p
        totals["player"][vb.score(player)] += p
        totals["banker"][vb.score(banker)] += p
    if sum(win.values()) != 1:
        raise AssertionError("las probabilidades no suman 1")
    ev = {
        "player": win["player"] - win["banker"],
        "banker": Fraction(19, 20) * win["banker"] - win["player"],
        "tie": 8 * win["tie"] - (1 - win["tie"]),
    }
    return {
        "win": win,
        "natural_any": natural_any,
        "natural_player": natural_player,
        "natural_banker": natural_banker,
        "third_player": third_player,
        "third_banker": third_banker,
        "cards_used": cards_used,
        "totals": totals,
        "ev": ev,
        "rtp": {k: 1 + v for k, v in ev.items()},
        "banker_ev_without_commission": win["banker"] - win["player"],
    }


def simulate(n: int, seed: int = 20261124) -> dict:
    """Simulación sobre las 416 cartas FÍSICAS (con `random` de semilla fija: el casino usa su CSPRNG)."""
    rng = random.Random(seed)
    shoe = [c % 52 for c in range(416)]
    counts = {"player": 0, "banker": 0, "tie": 0, "natural": 0}
    for _ in range(n):
        picked = iter(rng.sample(shoe, 6))
        player, banker = vb.deal(lambda picked=picked: next(picked))
        counts[vb.winner_of(player, banker)] += 1
        counts["natural"] += vb.score(player[:2]) >= 8 or vb.score(banker[:2]) >= 8
    return {"rounds": n, **counts}


def pct(x: float | Fraction, d: int = 4) -> str:
    return f"{float(x) * 100:.{d}f} %"


def report(n: int) -> str:
    e = exact()
    w, ev = e["win"], e["ev"]
    out = ["# Baccarat Punto Banco (8 barajas): matemática exacta y simulación independiente\n"]
    out.append(
        "Supuestos: 416 cartas, baraja completa nueva en cada ronda, sin reposición dentro de la ronda; Banker 0,95:1, "
        "Tie 8:1, empate devuelve Player y Banker.\n"
    )
    out.append("## Resultado de la ronda (exacto)\n")
    out.append("| Resultado | Probabilidad | Fracción exacta |\n|---|---:|---|")
    for k in ("banker", "player", "tie"):
        out.append(f"| {k.title()} | {pct(w[k])} | {w[k]} |")
    out.append(
        f"\n- Natural en alguna mano: **{pct(e['natural_any'])}**; en Player {pct(e['natural_player'])}; en Banker {pct(e['natural_banker'])}."
    )
    out.append(f"- Player pide tercera carta: {pct(e['third_player'])}; Banker pide: {pct(e['third_banker'])}.")
    out.append("- Cartas usadas: " + ", ".join(f"{k} → {pct(v)}" for k, v in e["cards_used"].items()) + ".\n")
    out.append("## Distribución de la puntuación final\n")
    out.append("| Puntos | Player | Banker |\n|---:|---:|---:|")
    for i in range(10):
        out.append(f"| {i} | {pct(e['totals']['player'][i], 3)} | {pct(e['totals']['banker'][i], 3)} |")
    out.append("\n## Apuestas\n")
    out.append(
        "| Apuesta | Pago neto | Valor esperado por crédito | RTP | Ventaja de la casa |\n|---|---:|---:|---:|---:|"
    )
    for k, odds in (("banker", "0,95:1"), ("player", "1:1"), ("tie", "8:1")):
        out.append(f"| {k.title()} | {odds} | {float(ev[k]):+.6f} | {pct(e['rtp'][k])} | {pct(-ev[k])} |")
    free = e["banker_ev_without_commission"]
    out.append(
        f"\n**Efecto de la comisión:** sin comisión, Banker tendría valor esperado {float(free):+.6f} (ventaja del jugador "
        f"{pct(free)}). La comisión del 5 % sobre la ganancia resta 0,05 · P(Banker) = {float(Fraction(1, 20) * w['banker']):.6f} "
        f"y lo deja en {float(ev['banker']):+.6f}.\n"
    )
    s = simulate(n)
    out.append(f"## Simulación independiente ({n:,} rondas)\n".replace(",", "."))
    out.append("| Suceso | Simulado | Exacto | Desviación (σ) |\n|---|---:|---:|---:|")
    for label, key, p in (
        ("Banker", "banker", w["banker"]),
        ("Player", "player", w["player"]),
        ("Tie", "tie", w["tie"]),
        ("Natural", "natural", e["natural_any"]),
    ):
        q = float(p)
        sigma = (q * (1 - q) / n) ** 0.5
        out.append(f"| {label} | {pct(s[key] / n)} | {pct(p)} | {(s[key] / n - q) / sigma:+.2f} |")
    return "\n".join(out) + "\n"


if __name__ == "__main__":
    print(report(int(sys.argv[1]) if len(sys.argv) > 1 else 200_000))
