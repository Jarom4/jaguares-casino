"""Simulación de CONTRASTE de VOGEL SLOTS con el generador real (os.urandom). No define el RTP (ese sale del cálculo
exacto): solo comprueba que el motor se comporta como dice la matemática.  Uso:  python -m tools.slots_simulation [rondas]"""

import math
import sys

from app.modules.game_engine.rng import production_rng
from app.modules.games.slots import game as g


def main() -> int:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 3_000_000
    slots = g.SlotsGame()
    params = slots.parse_params({})
    rng = production_rng()
    total = hits = above = triggers = 0
    for _ in range(n):
        d = slots.evaluate(params, slots.draw(params, rng)).details
        units = d["total_units"]
        total += units
        hits += units > 0
        above += units > 20
        triggers += d["bonus"]["free_spins"] > 0
    sd = math.sqrt(g.VARIANCE_UNITS) / 20
    rows = [
        ("RTP", total / 20 / n, float(g.RTP), sd / math.sqrt(n)),
        *[
            (name, seen / n, float(p), math.sqrt(float(p) * (1 - float(p)) / n))
            for name, seen, p in (
                ("paga algo", hits, g.HIT_FREQUENCY),
                ("paga más que la apuesta", above, g.ABOVE_BET_FREQUENCY),
                ("bono", triggers, g.TRIGGER_PROBABILITY),
            )
        ],
    ]
    print(f"{n:,} rondas con el generador de producción (simulación de contraste)")
    worst = 0.0
    for name, seen, exact, error in rows:
        z = (seen - exact) / error
        worst = max(worst, abs(z))
        print(f"{name:26s} observado {seen:.6f} · exacto {exact:.6f} · desviación {z:+.2f} errores estándar")
    print("DENTRO DE LO ESPERADO" if worst < 5 else "FUERA DE LO ESPERADO")
    return 0 if worst < 5 else 1


if __name__ == "__main__":
    sys.exit(main())
