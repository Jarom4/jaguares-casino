"""Verificador INDEPENDIENTE de una ronda de Crash de VOGEL CASINO (D-06). Solo biblioteca estándar.

Uso:  python backend/tools/verify_crash.py prueba.json
donde `prueba.json` es GET /api/v1/games/fairness/rounds/{id} de una ronda cerrada, después de revelar la semilla.

Comprueba: SHA-256(semilla) == compromiso; el sorteo u de 52 bits sale de la semilla y el número de ronda; el punto de
caída es el mayor entero X con X·(N−u) ≤ 99·N (tope 100 000); el cierre guardado es posible para ese punto y el
auto-cobro elegido; un cobro manual es un valor real de la curva; y el pago es apuesta·c/100.
NO puede comprobar el INSTANTE en que llegó un cobro manual: ese lo mide el reloj del servidor. Un compromiso no
demuestra que el operador no eligiera la semilla antes.
"""

import hashlib
import hmac
import json
import sys

N = 1 << 52
CAP = 100_000


def draw(seed: bytes, nonce: int) -> int:
    """52 bits: 7 bytes del flujo con máscara; como N es potencia de dos, el primer valor siempre sirve."""
    block = hmac.new(seed, b"vogel-rng-v1" + nonce.to_bytes(8, "big") + (0).to_bytes(8, "big"), hashlib.sha256).digest()
    return int.from_bytes(block[:7], "big") % N


def point(u: int) -> int:
    """Búsqueda binaria del mayor X con X·(N−u) ≤ 99·N."""
    low, high = 99, 99 * N
    while low < high:
        mid = (low + high + 1) // 2
        if mid * (N - u) <= 99 * N:
            low = mid
        else:
            high = mid - 1
    return min(low, CAP)


def curve_values() -> set[int]:
    values, num, den = set(), 100, 1
    while num // den <= CAP:
        values.add(num // den)
        num, den = num * 1003, den * 1000
    return values


def paid_at(x: int, auto: int | None, action: str) -> int:
    """Multiplicador cobrado (0 = caída). ValueError si ese cierre no es posible."""
    auto_wins = auto is not None and auto <= x
    if action.startswith("CASHOUT:"):
        c = int(action[8:])
        if 101 <= c <= x and (auto is None or c < auto) and c in curve_values():
            return c
    elif action.startswith("AUTO:"):
        if auto_wins and int(action[5:]) == auto:
            return auto
    elif action == "MAX":
        if not auto_wins and x >= CAP:
            return CAP
    elif action == "CRASH" and not auto_wins and x < CAP:
        return 0
    raise ValueError("cierre imposible para este punto de caida")


def verify(proof: dict) -> list[str]:
    if proof.get("status") != "revealed" or not proof.get("seed") or proof.get("rng_trace") is None:
        return ["la semilla aun no esta revelada: no se puede verificar (solo hay compromiso)"]
    if proof.get("game_id") != "crash" or proof.get("paytable_version") != "1.0.0":
        return ["la prueba no es de Crash 1.0.0"]
    try:
        seed = bytes.fromhex(proof["seed"])
        commitment = bytes.fromhex(proof["commitment"])
        nonce = int(proof["nonce"])
        trace = [[int(a), int(b)] for a, b in proof["rng_trace"]]
        raw_auto = proof["params"].get("auto_cashout_x100")
        auto = None if raw_auto is None else int(raw_auto)
        actions = [str(a) for a in proof["actions"]]
        x_saved, cashed_saved = int(proof["result"]["crash_x100"]), proof["result"]["cashed_x100"]
        bet, payout = int(proof["bet"]), int(proof["payout"])
    except (KeyError, ValueError, TypeError, AttributeError):
        return ["formato de prueba invalido"]
    if len(seed) != 32 or hashlib.sha256(seed).digest() != commitment:
        return ["FALLO: la semilla revelada NO coincide con el compromiso"]
    u = draw(seed, nonce)
    x = point(u)
    problems: list[str] = []
    if trace != [[N, u]]:
        problems.append("FALLO: el sorteo registrado no se reproduce con la semilla y el numero de ronda")
    if x_saved != x:
        problems.append("FALLO: el punto de caida no coincide con la reconstruccion independiente")
    if len(actions) != 1:
        return [*problems, "FALLO: una ronda se cierra exactamente una vez"]
    try:
        cashed = paid_at(x, auto, actions[0])
    except ValueError as exc:
        return [*problems, f"FALLO: {exc}"]
    if (cashed or None) != cashed_saved:
        problems.append("FALLO: el multiplicador cobrado no coincide con el cierre")
    if bet % 100 or bet * cashed != payout * 100:
        problems.append("FALLO: el pago no coincide con la reconstruccion independiente")
    return problems


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__)
        return 2
    with open(argv[1], encoding="utf-8") as fh:
        proof = json.load(fh)
    problems = verify(proof)
    if problems:
        for p in problems:
            print(p)
        return 1
    x = proof["result"]["crash_x100"] / 100
    print(f"VERIFICADO: caida en {x:.2f}x, pago {proof['payout']} sobre {proof['bet']} apostados.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
