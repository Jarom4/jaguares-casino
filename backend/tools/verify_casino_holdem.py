"""Verificador INDEPENDIENTE de una partida de Póker contra la casa (Casino Hold'em) de VOGEL CASINO (D-06). Solo
biblioteca estándar: no importa nada de la aplicación. Reimplementa por su cuenta el flujo aleatorio de la semilla
comprometida, el barajado Fisher–Yates, la comparación de manos y los pagos, y compara con lo que el servidor guardó.

Uso:
    python backend/tools/verify_casino_holdem.py prueba.json
donde `prueba.json` es la respuesta de  GET /api/v1/games/fairness/rounds/{id}  de una partida TERMINADA, después de revelar
la semilla (POST /api/v1/games/fairness/rotate).

Un compromiso demuestra que la semilla no cambió después de publicarse; NO demuestra que el operador no la eligiera antes.
"""

import hashlib
import hmac
import json
import sys
from itertools import combinations

LABEL = b"vogel-rng-v1"
RANKS = "23456789TJQKA"
SUITS = "CDHS"


# ---------------------------------------------------------------------------------------------- flujo y barajado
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


def shuffled_deck(seed: bytes, nonce: int) -> tuple[list[str], list[list[int]]]:
    stream = Stream(seed, nonce)
    deck = list(range(52))
    trace: list[list[int]] = []
    for i in range(51, 0, -1):
        j = randbelow(stream, i + 1)
        trace.append([i + 1, j])
        deck[i], deck[j] = deck[j], deck[i]
    return [RANKS[c % 13] + SUITS[c // 13] for c in deck], trace


# ---------------------------------------------------------------------------------------------- manos y pagos
def strength(hand: tuple[str, ...]) -> tuple[int, list[int]]:
    """(categoría 0..8, desempates). Escrito aparte del evaluador de la aplicación."""
    values = sorted((RANKS.index(c[0]) + 2 for c in hand), reverse=True)
    flush = len({c[1] for c in hand}) == 1
    shape = sorted(((values.count(v), v) for v in set(values)), reverse=True)
    sizes = [s for s, _ in shape]
    order = [v for _, v in shape]
    high = 0
    if len(shape) == 5:
        if values[0] - values[4] == 4:
            high = values[0]
        elif values == [14, 5, 4, 3, 2]:
            high = 5
    if high and flush:
        return 8, [high]
    if sizes[0] == 4:
        return 7, order
    if sizes[:2] == [3, 2]:
        return 6, order
    if flush:
        return 5, values
    if high:
        return 4, [high]
    if sizes[0] == 3:
        return 3, order
    if sizes[:2] == [2, 2]:
        return 2, order
    if sizes[0] == 2:
        return 1, order
    return 0, values


def best(cards: list[str]) -> tuple[int, list[int]]:
    return max(strength(h) for h in combinations(cards, 5))


def multiplier(score: tuple[int, list[int]]) -> int:
    category, ties = score
    if category == 8:
        return 100 if ties[0] == 14 else 20
    return {7: 10, 6: 3, 5: 2}.get(category, 1)


def replay(deck: list[str], ante: int, decision: str) -> dict:
    player, dealer, board = deck[0:2], deck[2:4], deck[4:9]
    if decision == "FOLD":
        return {"result": "fold", "player": player, "dealer": dealer, "board": board[:3], "payout": 0, "wagered": ante}
    mine, theirs = best(player + board), best(dealer + board)
    qualifies = theirs[0] > 1 or (theirs[0] == 1 and theirs[1][0] >= 4)
    call = 2 * ante
    if not qualifies:
        result, payout = "dealer_not_qualified", ante * (1 + multiplier(mine)) + call
    elif mine > theirs:
        result, payout = "win", ante * (1 + multiplier(mine)) + 2 * call
    elif mine == theirs:
        result, payout = "tie", ante + call
    else:
        result, payout = "lose", 0
    return {
        "result": result,
        "player": player,
        "dealer": dealer,
        "board": board,
        "payout": payout,
        "wagered": ante + call,
    }


def verify(proof: dict) -> list[str]:
    if proof.get("game_id") != "casino_holdem":
        return ["la prueba no es de Poker contra la casa"]
    if not proof.get("seed"):
        return ["la semilla todavia no se ha revelado"]
    seed = bytes.fromhex(proof["seed"])
    if hashlib.sha256(seed).hexdigest() != proof["commitment"]:
        return ["SHA-256(semilla) no coincide con el compromiso"]
    deck, trace = shuffled_deck(seed, int(proof["nonce"]))
    if [list(t) for t in proof.get("rng_trace") or []] != trace:
        return ["las extracciones del barajado no se reproducen"]
    actions = proof.get("actions") or []
    if len(actions) != 1 or actions[0] not in ("CALL", "FOLD"):
        return ["la partida debe tener exactamente una decision (CALL o FOLD)"]
    mine = replay(deck, int(proof["bet"]), actions[0])
    saved = proof.get("result") or {}
    problems = [f"no coincide: {k}" for k in ("result", "player", "dealer", "board") if saved.get(k) != mine[k]]
    if proof.get("payout") != mine["payout"]:
        problems.append("el pago no coincide")
    if proof.get("wagered") != mine["wagered"]:
        problems.append("el total apostado no coincide")
    return problems


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    with open(sys.argv[1], encoding="utf-8") as fh:
        problems = verify(json.load(fh))
    for p in problems:
        print("FALLO:", p)
    if not problems:
        print("OK: la partida se reproduce con la semilla revelada.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
