"""Verificador INDEPENDIENTE de una ronda de Baccarat Punto Banco de VOGEL CASINO (D-06). Solo biblioteca estándar: no
importa nada de la aplicación. La tabla de la tercera carta está escrita aquí como una MATRIZ (otra representación que la
del servidor), igual que el flujo aleatorio, el barajado de 416 cartas y los pagos.

Uso:
    python backend/tools/verify_baccarat.py prueba.json
donde `prueba.json` es la respuesta de  GET /api/v1/games/fairness/rounds/{id}  de una ronda, después de revelar la semilla.

Un compromiso demuestra que la semilla no cambió después de publicarse; NO demuestra que el operador no la eligiera antes.
"""

import hashlib
import hmac
import json
import sys

LABEL = b"vogel-rng-v1"
SHOE = 416
RANKS = "A23456789TJQK"
SUITS = "CDHS"
# Fila = total de Banker (0..7); columna = valor de la tercera carta de Player (0..9). D = pide, S = se planta.
#          t=  0123456789
TABLEAU = (
    "DDDDDDDDDD",  # 0
    "DDDDDDDDDD",  # 1
    "DDDDDDDDDD",  # 2
    "DDDDDDDDSD",  # 3
    "SSDDDDDDSS",  # 4
    "SSSSDDDDSS",  # 5
    "SSSSSSDDSS",  # 6
    "SSSSSSSSSS",  # 7
)


class Stream:
    def __init__(self, seed: bytes, nonce: int) -> None:
        self.seed, self.prefix, self.counter, self.buf = seed, LABEL + nonce.to_bytes(8, "big"), 0, b""

    def read(self, n: int) -> bytes:
        while len(self.buf) < n:
            self.buf += hmac.new(self.seed, self.prefix + self.counter.to_bytes(8, "big"), hashlib.sha256).digest()
            self.counter += 1
        out, self.buf = self.buf[:n], self.buf[n:]
        return out


def randbelow(stream: Stream, n: int) -> int:
    if n == 1:
        return 0
    bits = (n - 1).bit_length()
    nbytes, mask = (bits + 7) // 8, (1 << bits) - 1
    for _ in range(1000):
        value = int.from_bytes(stream.read(nbytes), "big") & mask
        if value < n:
            return value
    raise RuntimeError("flujo sin valor valido")


def shuffled_shoe(seed: bytes, nonce: int) -> tuple[list[int], list[list[int]]]:
    stream = Stream(seed, nonce)
    shoe = [c % 52 for c in range(SHOE)]
    trace = []
    for i in range(SHOE - 1, 0, -1):
        j = randbelow(stream, i + 1)
        trace.append([i + 1, j])
        shoe[i], shoe[j] = shoe[j], shoe[i]
    return shoe, trace


def points(card: int) -> int:
    return "0123456789".index(str((card % 13 + 1) if card % 13 < 9 else 0))


def score(cards: list[int]) -> int:
    return sum(map(points, cards)) % 10


def deal(draw) -> tuple[list[int], list[int]]:  # type: ignore[no-untyped-def]
    """`draw()` entrega la siguiente carta (de la baraja barajada o de un muestreo en las simulaciones)."""
    first = [draw() for _ in range(4)]
    player, banker = [first[0], first[2]], [first[1], first[3]]
    if max(score(player), score(banker)) < 8:
        if score(player) <= 5:
            player.append(draw())
            if score(banker) <= 7 and TABLEAU[score(banker)][points(player[2])] == "D":
                banker.append(draw())
        elif score(banker) <= 5:
            banker.append(draw())
    return player, banker


def winner_of(player: list[int], banker: list[int]) -> str:
    p, b = score(player), score(banker)
    return "tie" if p == b else ("player" if p > b else "banker")


def gross(bets: dict[str, int], winner: str) -> int:
    total = 0
    for kind, amount in bets.items():
        if kind == "tie":
            total += 9 * amount if winner == "tie" else 0
        elif winner == "tie":
            total += amount
        elif kind == winner:
            if kind == "banker" and amount % 20:
                raise ValueError("importe no multiplo de 20")
            total += amount + (amount if kind == "player" else amount - amount // 20)
    return total


def code(card: int) -> str:
    return RANKS[card % 13] + SUITS[card // 13]


def verify(proof: dict) -> list[str]:
    if proof.get("status") != "revealed" or not proof.get("seed") or proof.get("rng_trace") is None:
        return ["la semilla aun no esta revelada: no se puede verificar (solo hay compromiso)"]
    if proof.get("game_id") != "baccarat":
        return ["la prueba no es de una ronda de Baccarat"]
    try:
        seed = bytes.fromhex(proof["seed"])
        commitment = bytes.fromhex(proof["commitment"])
        nonce = int(proof["nonce"])
        trace = [[int(a), int(b)] for a, b in proof["rng_trace"]]
        bets = {str(k): int(v) for k, v in proof["params"]["bets"].items()}
        stored = {"player": list(proof["result"]["player"]), "banker": list(proof["result"]["banker"])}
        bet, payout = int(proof["bet"]), int(proof["payout"])
    except (KeyError, ValueError, TypeError, AttributeError):
        return ["formato de prueba invalido"]
    if len(seed) != 32 or hashlib.sha256(seed).digest() != commitment:
        return ["FALLO: la semilla revelada NO coincide con el compromiso"]
    problems = []
    shoe, mine = shuffled_shoe(seed, nonce)
    if mine != trace:
        problems.append("FALLO: el barajado registrado no se reproduce con la semilla y el numero de ronda")
    it = iter(shoe)
    player, banker = deal(lambda: next(it))
    if stored != {"player": player, "banker": banker}:
        problems.append("FALLO: las cartas repartidas no coinciden con la reconstruccion independiente")
    if not bets or any(k not in ("player", "banker", "tie") for k in bets):
        return [*problems, "FALLO: apuestas desconocidas"]
    if sum(bets.values()) != bet:
        problems.append("FALLO: la suma de las apuestas no es el importe reservado")
    try:
        if gross(bets, winner_of(player, banker)) != payout:
            problems.append("FALLO: el pago no coincide con la reconstruccion independiente")
    except ValueError as exc:
        problems.append(f"FALLO: {exc}")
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
    r = proof["result"]
    print(
        f"VERIFICADA: Player {[code(c) for c in r['player']]} Banker {[code(c) for c in r['banker']]}, "
        f"pago {proof['payout']} sobre {proof['bet']} apostados."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
