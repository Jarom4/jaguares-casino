"""Verificador INDEPENDIENTE de tus manos en las mesas multijugador (D-06). Solo biblioteca estándar: no importa nada de
la aplicación. Reutiliza el evaluador y el reparto de botes independientes de `verify_poker.py`.

Uso:
    python backend/tools/verify_mesas.py prueba.json
donde `prueba.json` es la respuesta de  GET /api/v1/mesas/historial/{round_id}/prueba  de una mesa ya CERRADA.

Comprueba en cada mano: (1) SHA-256(semilla) == compromiso publicado antes de repartir; (2) la baraja sale de esa semilla
con el esquema vogel-rng-v1 y el número de mano; (3) las comunitarias coinciden; (4) lo aportado y los botes reparten
exactamente las pilas finales y las fichas se conservan.
No re-comprueba la LEGALIDAD de cada decisión (eso lo exige el servidor al jugar y `verify-rounds`). Un compromiso
demuestra que la baraja no cambió después de publicarse; NO demuestra que el operador no la eligiera antes.
"""

import hashlib
import hmac
import json
import sys

try:
    from tools.verify_poker import code, pots_won, score7
except ImportError:  # ejecutado directamente desde backend/tools
    from verify_poker import code, pots_won, score7

STREAM_LABEL = b"vogel-rng-v1"


def shuffled(seed: bytes, hand_no: int) -> tuple[list[int], list[list[int]]]:
    buffer, counter = b"", 0
    deck = list(range(52))
    trace = []
    for i in range(51, 0, -1):
        n = i + 1
        bits = (n - 1).bit_length()
        nbytes, mask = (bits + 7) // 8, (1 << bits) - 1
        while True:
            while len(buffer) < nbytes:
                block = STREAM_LABEL + hand_no.to_bytes(8, "big") + counter.to_bytes(8, "big")
                buffer += hmac.new(seed, block, hashlib.sha256).digest()
                counter += 1
            value, buffer = int.from_bytes(buffer[:nbytes], "big") & mask, buffer[nbytes:]
            if value < n:
                break
        trace.append([n, value])
        deck[i], deck[value] = deck[value], deck[i]
    return deck, trace


def check_hand(hand: dict) -> list[str]:
    label = f"mano {hand['hand_no']}"
    seed = bytes.fromhex(hand["seed"])
    if len(seed) != 32 or hashlib.sha256(seed).hexdigest() != hand["commitment"]:
        return [f"FALLO {label}: la semilla NO coincide con el compromiso"]
    deck, trace = shuffled(seed, hand["hand_no"])
    problems = []
    if hand["rng_trace"] != trace:
        problems.append(f"FALLO {label}: el barajado registrado no se reproduce")
    n, button, result = int(hand["seats"]), int(hand["button"]), hand["result"]
    stacks = [0] * n
    for entry in hand["stacks"]:
        stacks[entry["seat"]] = entry["stack"]
    order = sorted((i for i in range(n) if stacks[i] > 0), key=lambda i: (i - button - 1) % n)
    holes: dict[int, list[int]] = {i: [] for i in order}
    pos = 0
    for _ in range(2):
        for i in order:
            holes[i].append(deck[pos])
            pos += 1
    board: list[int] = []
    for count in (3, 1, 1):
        pos += 1  # carta quemada
        board += deck[pos : pos + count]
        pos += count
    shown = result["board"]
    if shown != [code(c) for c in board[: len(shown)]]:
        problems.append(f"FALLO {label}: las cartas comunitarias no salen de la baraja")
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
    if proof.get("status") != "revealed":
        return ["la mesa sigue abierta: las semillas aun no se revelan (solo hay compromisos)"]
    try:
        stack = int(proof["buy_in"])
        problems: list[str] = []
        for hand in proof["hands"]:
            mine = next(e["stack"] for e in hand["stacks"] if e["seat"] == hand["your_seat"])
            if mine != stack:
                problems.append(f"FALLO mano {hand['hand_no']}: tu pila inicial no sigue a la mano anterior")
            problems += check_hand(hand)
            stack = hand["result"]["final_stacks"][hand["your_seat"]]
        if proof.get("cash_out") is not None and proof["cash_out"] != stack:
            problems.append("FALLO: lo cobrado al levantarte no es tu pila final")
    except (KeyError, ValueError, TypeError, IndexError, StopIteration):
        return ["formato de prueba invalido"]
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
    print(
        f"VERIFICADA: {len(proof['hands'])} manos reproducidas; compra {proof['buy_in']}, cobrado {proof['cash_out']}."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
