"""Verificador INDEPENDIENTE de una partida de Mines de VOGEL CASINO (D-06). Solo biblioteca estándar.

Uso:  python backend/tools/verify_mines.py prueba.json
donde `prueba.json` es GET /api/v1/games/fairness/rounds/{id} de una partida terminada, después de revelar la semilla.

Comprueba: SHA-256(semilla) == compromiso; las 25 casillas se barajan con la semilla y el número de ronda (Fisher–Yates
con muestreo por rechazo); las minas son las primeras m; las casillas elegidas producen el desenlace guardado; y el pago
es ⌊apuesta · 0.99 / P(sobrevivir)⌋, calculando P como producto de probabilidades elección por elección. NO puede
comprobar CUÁNDO se envió cada decisión. Un compromiso no demuestra que el operador no eligiera la semilla antes.
"""

import hashlib
import hmac
import json
import sys
from fractions import Fraction


class Stream:
    def __init__(self, seed: bytes, nonce: int) -> None:
        self.seed, self.prefix, self.counter, self.buf = seed, b"vogel-rng-v1" + nonce.to_bytes(8, "big"), 0, b""

    def byte(self) -> int:
        if not self.buf:
            self.buf = hmac.new(self.seed, self.prefix + self.counter.to_bytes(8, "big"), hashlib.sha256).digest()
            self.counter += 1
        value, self.buf = self.buf[0], self.buf[1:]
        return value

    def below(self, n: int) -> int:
        mask = (1 << (n - 1).bit_length()) - 1
        for _ in range(1000):
            value = self.byte() & mask
            if value < n:
                return value
        raise RuntimeError("flujo sin valor valido")


def layout(seed: bytes, nonce: int) -> tuple[list[int], list[list[int]]]:
    stream, cells, trace = Stream(seed, nonce), list(range(25)), []
    for i in range(24, 0, -1):
        j = stream.below(i + 1)
        trace.append([i + 1, j])
        cells[i], cells[j] = cells[j], cells[i]
    return cells, trace


def survival(mines: int, picks: int) -> Fraction:
    p = Fraction(1)
    for i in range(picks):
        p *= Fraction(25 - mines - i, 25 - i)
    return p


def stops_here(mines: int, picks: int) -> bool:
    """La partida se cobra sola al quedarse sin casillas seguras o al llegar a 1 000×."""
    return picks == 25 - mines or Fraction(99, 100) / survival(mines, picks) >= 1000


def replay(mines_at: set[int], count: int, bet: int, actions: list[str]) -> tuple[str, list[int], int, int]:
    """(desenlace, casillas elegidas, seguras, pago). Lanza ValueError si las acciones no son posibles."""
    picks: list[int] = []
    safe, status = 0, "playing"
    for action in actions:
        if status != "playing":
            raise ValueError("hay decisiones despues del final")
        if action == "CASHOUT" and safe:
            status = "cashed"
        elif action == "ABANDON" and not picks:
            status = "abandoned"
        elif action.startswith("PICK:"):
            tile = int(action[5:])
            if not 0 <= tile < 25 or tile in picks:
                raise ValueError("casilla imposible")
            picks.append(tile)
            if tile in mines_at:
                status = "lost"
            else:
                safe += 1
                if stops_here(count, safe):
                    status = "cashed"
        else:
            raise ValueError("accion desconocida o fuera de estado")
    if status == "playing":
        raise ValueError("la partida no termino")
    if status == "lost":
        pay = 0
    elif status == "abandoned":
        pay = bet
    else:
        value = bet * Fraction(99, 100) / survival(count, safe)
        pay = value.numerator // value.denominator
    return status, picks, safe, pay


def verify(proof: dict) -> list[str]:
    if proof.get("status") != "revealed" or not proof.get("seed") or proof.get("rng_trace") is None:
        return ["la semilla aun no esta revelada: no se puede verificar (solo hay compromiso)"]
    if proof.get("game_id") != "mines" or proof.get("paytable_version") != "1.0.0":
        return ["la prueba no es de Mines 1.0.0"]
    try:
        seed = bytes.fromhex(proof["seed"])
        commitment = bytes.fromhex(proof["commitment"])
        nonce = int(proof["nonce"])
        trace = [[int(a), int(b)] for a, b in proof["rng_trace"]]
        count = int(proof["params"]["mines"])
        result, actions = proof["result"], [str(a) for a in proof["actions"]]
        bet, payout = int(proof["bet"]), int(proof["payout"])
        saved = (result["status"], list(result["picks"]), result["safe"], list(result["mines"]))
    except (KeyError, ValueError, TypeError, AttributeError):
        return ["formato de prueba invalido"]
    if len(seed) != 32 or hashlib.sha256(seed).digest() != commitment:
        return ["FALLO: la semilla revelada NO coincide con el compromiso"]
    cells, mine_trace = layout(seed, nonce)
    mines_at = set(cells[:count])
    problems: list[str] = []
    if trace != mine_trace:
        problems.append("FALLO: las extracciones registradas no se reproducen con la semilla y el numero de ronda")
    if saved[3] != sorted(mines_at):
        problems.append("FALLO: la posicion de las minas no coincide con la reconstruccion independiente")
    try:
        status, picks, safe, pay = replay(mines_at, count, bet, actions)
    except ValueError as exc:
        return [*problems, f"FALLO: las decisiones guardadas no son posibles ({exc})"]
    if saved[:3] != (status, picks, safe):
        problems.append("FALLO: el desenlace no coincide con las decisiones guardadas")
    if pay != payout:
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
    print(f"VERIFICADO: {proof['result']['status']}, pago {proof['payout']} sobre {proof['bet']} apostados.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
