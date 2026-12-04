"""Verificador INDEPENDIENTE de una sesión de póker de VOGEL CASINO (D-06). Solo biblioteca estándar: no importa nada de
la aplicación. Tiene su PROPIO flujo aleatorio, barajado, evaluador de manos (otro algoritmo) y reparto de botes.

Uso:
    python backend/tools/verify_poker.py prueba.json
donde `prueba.json` es la respuesta de  GET /api/v1/poker/tables/{id}/proof  de una mesa ya abandonada, después de revelar
la semilla (POST /api/v1/games/fairness/rotate).

Comprueba: (1) SHA-256(semilla) == compromiso publicado antes de sentarse; (2) en cada mano, la baraja sale de la subclave
HMAC(semilla, "vogel-poker-v1" || ronda || mano); (3) las cartas propias, las comunitarias y las mostradas coinciden con esa
baraja; (4) las fichas aportadas y los botes (principal y secundarios) reparten exactamente lo registrado; (5) la cadena de
fichas entre manos y el importe cobrado al levantarse.
No re-comprueba la LEGALIDAD de cada decisión (eso lo exige el servidor al jugar y `verify-rounds`).
Un compromiso demuestra que la semilla no cambió después de publicarse; NO demuestra que el operador no la eligiera antes.
"""

import hashlib
import hmac
import json
import sys
from itertools import combinations

STREAM_LABEL = b"vogel-rng-v1"
HAND_LABEL = b"vogel-poker-v1"
RANKS = "23456789TJQKA"
SUITS = "CDHS"


# ---------------------------------------------------------------------------------------------- baraja
def hand_key(seed: bytes, nonce: int, hand_no: int) -> bytes:
    return hmac.new(seed, HAND_LABEL + nonce.to_bytes(8, "big") + hand_no.to_bytes(4, "big"), hashlib.sha256).digest()


def shuffled(seed: bytes, nonce: int, hand_no: int) -> tuple[list[int], list[list[int]]]:
    key = hand_key(seed, nonce, hand_no)
    buffer, counter = b"", 0
    deck = list(range(52))
    trace = []
    for i in range(51, 0, -1):
        n = i + 1
        bits = (n - 1).bit_length()
        nbytes, mask = (bits + 7) // 8, (1 << bits) - 1
        while True:
            while len(buffer) < nbytes:
                buffer += hmac.new(
                    key, STREAM_LABEL + (0).to_bytes(8, "big") + counter.to_bytes(8, "big"), hashlib.sha256
                ).digest()
                counter += 1
            value, buffer = int.from_bytes(buffer[:nbytes], "big") & mask, buffer[nbytes:]
            if value < n:
                break
        trace.append([n, value])
        deck[i], deck[value] = deck[value], deck[i]
    return deck, trace


def code(card: int) -> str:
    return RANKS[card % 13] + SUITS[card // 13]


# ---------------------------------------------------------------------------------------------- evaluador (por conteos)
def score5(cards: list[int]) -> tuple[int, ...]:
    """Mismo orden que las reglas, calculado de otra forma: patrón de repeticiones + máscara de rangos."""
    count = [0] * 13
    mask = 0
    for c in cards:
        count[c % 13] += 1
        mask |= 1 << (c % 13)
    by_count = sorted((r for r in range(13) if count[r]), key=lambda r: (-count[r], -r))
    shape = "".join(str(count[r]) for r in by_count)
    flush = all(c // 13 == cards[0] // 13 for c in cards)
    straight = None
    if shape == "11111":
        wheel = (1 << 12) | 0b1111
        if mask == wheel:
            straight = 3
        else:
            low = (mask & -mask).bit_length() - 1
            if mask >> low == 0b11111:
                straight = low + 4
    if straight is not None and flush:
        return (8, straight)
    table = {"41": 7, "32": 6, "311": 3, "221": 2, "2111": 1}
    if shape in ("41", "32"):
        return (table[shape], *by_count)
    if flush:
        return (5, *by_count)
    if straight is not None:
        return (4, straight)
    return (table.get(shape, 0), *by_count)


def score7(cards: list[int]) -> tuple[int, ...]:
    return max(score5(list(c)) for c in combinations(cards, 5))


# ---------------------------------------------------------------------------------------------- botes
def pots_won(contrib: list[int], folded: list[bool], scores: dict[int, tuple[int, ...]], button: int) -> list[int]:
    """Reparto por botes: los niveles consecutivos con los MISMOS aspirantes forman un solo bote (así las fichas sueltas
    se reparten una sola vez por bote, igual que en la mesa)."""
    n = len(contrib)
    alive = [i for i in range(n) if not folded[i] and contrib[i] > 0]
    levels = sorted({contrib[i] for i in alive})
    pots: list[tuple[int, list[int]]] = []
    previous = 0
    for level in levels:
        amount = sum(min(c, level) - min(c, previous) for c in contrib)
        eligible = [i for i in alive if contrib[i] >= level]
        if amount:
            if pots and pots[-1][1] == eligible:
                pots[-1] = (pots[-1][0] + amount, eligible)
            else:
                pots.append((amount, eligible))
        previous = level
    extra = sum(max(0, c - previous) for c in contrib)
    if extra and pots:
        pots[-1] = (pots[-1][0] + extra, pots[-1][1])
    won = [0] * n
    for amount, eligible in pots:
        if len(eligible) == 1:
            winners = eligible
        else:
            top = max(scores[i] for i in eligible)
            winners = [i for i in eligible if scores[i] == top]
        order = sorted(winners, key=lambda i: (i - button - 1) % n)
        share, odd = divmod(amount, len(order))
        for k, i in enumerate(order):
            won[i] += share + (1 if k < odd else 0)
    return won


# ---------------------------------------------------------------------------------------------- una mano
def check_hand(seed: bytes, nonce: int, hand: dict) -> list[str]:
    n_hand = hand["hand_no"]
    label = f"mano {n_hand}"
    deck, trace = shuffled(seed, nonce, n_hand)
    problems = []
    if hand["rng_trace"] != trace:
        problems.append(f"FALLO {label}: el barajado registrado no se reproduce")
    stacks, button = hand["start_stacks"], hand["button"]
    result = hand["result"]
    n = len(stacks)
    seated = [i for i in range(n) if stacks[i] > 0]
    order = sorted(seated, key=lambda i: (i - button - 1) % n)
    holes = {i: [] for i in seated}
    pos = 0
    for _ in range(2):
        for i in order:
            holes[i].append(deck[pos])
            pos += 1
    board = []
    for count in (3, 1, 1):
        pos += 1  # carta quemada
        board += deck[pos : pos + count]
        pos += count
    shown = result["board"]
    if shown != [code(c) for c in board[: len(shown)]]:
        problems.append(f"FALLO {label}: las cartas comunitarias no salen de la baraja")
    for seat in result["seats"]:
        if seat["cards"] is not None and seat["cards"] != [code(c) for c in holes.get(seat["seat"], [])]:
            problems.append(f"FALLO {label}: las cartas del asiento {seat['seat']} no coinciden")
    contrib = [0] * n
    folded = [stacks[i] == 0 for i in range(n)]
    for entry in result["log"]:
        contrib[entry["seat"]] += entry["amount"]
        if entry["action"] == "fold":
            folded[entry["seat"]] = True
    for seat, amount in result["returned"].items():
        contrib[int(seat)] -= amount
    if any(contrib[i] > stacks[i] or contrib[i] < 0 for i in range(n)):
        problems.append(f"FALLO {label}: alguien aportó más de lo que tenía")
    alive = [i for i in range(n) if not folded[i]]
    scores = {}
    if len(alive) > 1:
        if len(shown) != 5:
            problems.append(f"FALLO {label}: showdown sin las cinco comunitarias")
        scores = {i: score7(holes[i] + board) for i in alive}
    won = pots_won(contrib, folded, scores, button)
    final = [stacks[i] - contrib[i] + won[i] for i in range(n)]
    if final != result["final_stacks"]:
        problems.append(f"FALLO {label}: el reparto de botes no coincide ({final} != {result['final_stacks']})")
    if sum(final) != sum(stacks):
        problems.append(f"FALLO {label}: no se conservan las fichas")
    return problems


def verify(proof: dict) -> list[str]:
    if proof.get("status") != "revealed" or not proof.get("seed"):
        return ["la semilla aun no esta revelada: no se puede verificar (solo hay compromiso)"]
    try:
        seed = bytes.fromhex(proof["seed"])
        commitment = bytes.fromhex(proof["commitment"])
        nonce = int(proof["nonce"])
        hands = proof["hands"]
        buy_in, payout, hero = int(proof["buy_in"]), int(proof["payout"]), int(proof["hero_seat"])
    except (KeyError, ValueError, TypeError):
        return ["formato de prueba invalido"]
    if len(seed) != 32 or hashlib.sha256(seed).digest() != commitment:
        return ["FALLO: la semilla revelada NO coincide con el compromiso"]
    problems: list[str] = []
    stack = buy_in
    previous: dict | None = None
    for k, hand in enumerate(hands, 1):
        if hand["hand_no"] != k:
            return [*problems, "FALLO: faltan manos o no son consecutivas"]
        if hand["start_stacks"][hero] != stack:
            problems.append(f"FALLO mano {k}: tu pila inicial no sigue a la mano anterior")
        if previous is not None:
            before = previous["result"]["final_stacks"]
            for i, now in enumerate(hand["start_stacks"]):
                if i != hero and now != before[i] and not (before[i] < hand["rebuy_below"] and now == hand["rebuy_to"]):
                    problems.append(f"FALLO mano {k}: la pila del asiento {i} cambió sin motivo")
        try:
            problems += check_hand(seed, nonce, hand)
        except (KeyError, ValueError, TypeError, IndexError):
            return [*problems, f"FALLO: formato de la mano {k} invalido"]
        stack = hand["result"]["final_stacks"][hero]
        previous = hand
    if stack != payout:
        problems.append("FALLO: lo cobrado al levantarte no es tu pila final")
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
    print(f"VERIFICADA: {len(proof['hands'])} manos reproducidas; buy-in {proof['buy_in']}, cobrado {proof['payout']}.")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
