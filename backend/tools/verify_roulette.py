"""Verificador INDEPENDIENTE de un giro de Ruleta europea de VOGEL CASINO (D-06). Solo biblioteca estándar: no importa nada
de la aplicación. Reconstruye por su cuenta la mesa (a partir de la cuadrícula física 12x3), el flujo aleatorio de la semilla
comprometida, el número ganador (muestreo por rechazo sobre 37 casillas) y los pagos.

Uso:
    python backend/tools/verify_roulette.py prueba.json
donde `prueba.json` es la respuesta de  GET /api/v1/games/fairness/rounds/{id}  de un giro, después de revelar la semilla.

Comprueba: (1) SHA-256(semilla) == compromiso, (2) la única extracción registrada (37, número) sale de la semilla y el número
de ronda, (3) el número guardado es ese y (4) el pago bruto es el que corresponde a las apuestas guardadas.
Un compromiso demuestra que la semilla no cambió después de publicarse; NO demuestra que el operador no la eligiera antes.
"""

import hashlib
import hmac
import json
import sys

LABEL = b"vogel-rng-v1"
# La mesa como se ve: 12 filas de 3 números.
GRID = [[3 * row + col for col in (1, 2, 3)] for row in range(12)]
REDS = {
    int(x)
    for x in ["1", "3", "5", "7", "9", "12", "14", "16", "18", "19", "21", "23", "25", "27", "30", "32", "34", "36"]
}


class Stream:
    def __init__(self, seed: bytes, nonce: int) -> None:
        self.seed, self.prefix, self.counter, self.buf = seed, LABEL + nonce.to_bytes(8, "big"), 0, b""

    def read(self, n: int) -> bytes:
        while len(self.buf) < n:
            self.buf += hmac.new(self.seed, self.prefix + self.counter.to_bytes(8, "big"), hashlib.sha256).digest()
            self.counter += 1
        out, self.buf = self.buf[:n], self.buf[n:]
        return out


def spin(seed: bytes, nonce: int) -> int:
    """37 casillas: 6 bits (0..63) y se rechaza todo valor >= 37, así los 37 son equiprobables."""
    stream = Stream(seed, nonce)
    for _ in range(1000):
        value = stream.read(1)[0] & 0b111111
        if value < 37:
            return value
    raise RuntimeError("flujo sin valor valido")


def table() -> dict[str, set[int]]:
    """Todas las selecciones y los números que cubren, derivadas de la cuadrícula."""
    sel: dict[str, set[int]] = {}

    def put(kind: str, nums: list[int]) -> None:
        sel[f"{kind}:" + "-".join(map(str, sorted(nums)))] = set(nums)

    for n in range(37):
        put("straight", [n])
    for r, row in enumerate(GRID):
        put("street", row)
        for c in range(3):
            if c < 2:
                put("split", [row[c], row[c + 1]])
            if r < 11:
                put("split", [row[c], GRID[r + 1][c]])
            if c < 2 and r < 11:
                put("corner", [row[c], row[c + 1], GRID[r + 1][c], GRID[r + 1][c + 1]])
        if r < 11:
            put("line", row + GRID[r + 1])
    for first in GRID[0]:
        put("split", [0, first])
    put("street", [0, 1, 2])
    put("street", [0, 2, 3])
    put("corner", [0, 1, 2, 3])
    numbers = [n for row in GRID for n in row]
    for i in range(3):
        sel[f"dozen{i + 1}"] = {n for row in GRID[4 * i : 4 * i + 4] for n in row}
        sel[f"column{i + 1}"] = {row[i] for row in GRID}
    sel["red"] = set(REDS)
    sel["black"] = set(numbers) - REDS
    sel["even"] = {n for n in numbers if n % 2 == 0}
    sel["odd"] = {n for n in numbers if n % 2}
    sel["low"] = {n for n in numbers if n <= 18}
    sel["high"] = {n for n in numbers if n >= 19}
    return sel


def gross(bets: dict[str, int], number: int, sel: dict[str, set[int]] | None = None) -> int:
    """Pago bruto: cada selección ganadora de k números devuelve 36/k veces su importe (incluye la apuesta)."""
    sel = sel or table()
    total = 0
    for key, amount in bets.items():
        numbers = sel[key]
        if number in numbers:
            total += amount * (36 // len(numbers))
    return total


def verify(proof: dict) -> list[str]:
    if proof.get("status") != "revealed" or not proof.get("seed") or proof.get("rng_trace") is None:
        return ["la semilla aun no esta revelada: no se puede verificar (solo hay compromiso)"]
    if proof.get("game_id") != "ruleta":
        return ["la prueba no es de un giro de Ruleta"]
    try:
        seed = bytes.fromhex(proof["seed"])
        commitment = bytes.fromhex(proof["commitment"])
        nonce = int(proof["nonce"])
        trace = [[int(a), int(b)] for a, b in proof["rng_trace"]]
        bets = {str(k): int(v) for k, v in proof["params"]["bets"].items()}
        number = int(proof["result"]["number"])
        bet, payout = int(proof["bet"]), int(proof["payout"])
    except (KeyError, ValueError, TypeError, AttributeError):
        return ["formato de prueba invalido"]
    if len(seed) != 32 or hashlib.sha256(seed).digest() != commitment:
        return ["FALLO: la semilla revelada NO coincide con el compromiso"]
    problems: list[str] = []
    mine = spin(seed, nonce)
    if trace != [[37, mine]]:
        problems.append("FALLO: la extraccion registrada no se reproduce con la semilla y el numero de ronda")
    if number != mine:
        problems.append("FALLO: el numero ganador no coincide con la reconstruccion independiente")
    sel = table()
    if any(k not in sel for k in bets):
        return [*problems, "FALLO: hay una seleccion que no existe en la mesa"]
    if sum(bets.values()) != bet:
        problems.append("FALLO: la suma de las apuestas no es el importe reservado")
    if gross(bets, mine, sel) != payout:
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
    print(f"VERIFICADO: numero {proof['result']['number']}, pago {proof['payout']} sobre {proof['bet']} apostados.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
