"""Verificador INDEPENDIENTE de un giro de VOGEL SLOTS (D-06). Solo biblioteca estándar: no importa nada de la
aplicación. Tiene su propia copia de las tiras y premios publicados (versión 1.0.0), reconstruye el flujo aleatorio de la
semilla comprometida, las paradas (también las de los giros gratis), las líneas, el bono y el pago.

Uso:
    python backend/tools/verify_slots.py prueba.json
donde `prueba.json` es la respuesta de  GET /api/v1/games/fairness/rounds/{id}  de un giro, después de revelar la semilla.

Comprueba: (1) SHA-256(semilla) == compromiso, (2) cada extracción registrada sale de la semilla y el número de ronda,
(3) las paradas guardadas son esas, (4) hay tantos giros gratis como dictan los bonos y (5) el pago es el que
corresponde. Un compromiso demuestra que la semilla no cambió después de publicarse; NO demuestra que el operador no la
eligiera antes.
"""

import hashlib
import hmac
import json
import sys

LABEL = b"vogel-rng-v1"
STRIPS = [
    "CEVBATDLFACEFTEAFTALEDFBACLTFLTVETAFTDFT",
    "CTDFEVFBVDTAFETFLATLCEADTALBCETFEATFLTFA",
    "ELTAFDAELFTBVFDLTCAECTFCETFATLFBTVATEDAF",
    "CAEDATLCTLDACDTBEVAEFLVFTAFTELFTAFTBFTEF",
    "ALCFTAEDTVLTVAEFCTABLDTFDTFEALFECFTAETFB",
]
# V VOGEL · D diamante · C corona · L lingote · E estrella · A as · F ficha · T dado · B bono
PAYS = {
    "V": {3: 50, 4: 250, 5: 1250},
    "D": {3: 25, 4: 120, 5: 500},
    "C": {3: 20, 4: 80, 5: 275},
    "L": {3: 14, 4: 50, 5: 200},
    "E": {3: 10, 4: 40, 5: 120},
    "A": {3: 8, 4: 25, 5: 80},
    "F": {3: 5, 4: 20, 5: 55},
    "T": {3: 3, 4: 16, 5: 50},
}
# Cada línea escrita como la fila (S superior, M media, I inferior) que usa en cada rodillo.
LINES = [
    "MMMMM",
    "SSSSS",
    "IIIII",
    "SMIMS",
    "IMSMI",
    "SSMII",
    "IIMSS",
    "MSSSM",
    "MIIIM",
    "SMMMS",
    "IMMMI",
    "MSMIM",
    "MIMSM",
    "SMSMS",
    "IMIMI",
    "MMSMM",
    "MMIMM",
    "SISIS",
    "ISISI",
    "SIIIS",
]
ROW = {"S": 0, "M": 1, "I": 2}
BONUS_PRIZE = {3: 2, 4: 10, 5: 50}
BONUS_SPINS = {3: 6, 4: 10, 5: 15}


class Stream:
    def __init__(self, seed: bytes, nonce: int) -> None:
        self.seed, self.prefix, self.counter, self.buf = seed, LABEL + nonce.to_bytes(8, "big"), 0, b""

    def read(self, n: int) -> bytes:
        while len(self.buf) < n:
            self.buf += hmac.new(self.seed, self.prefix + self.counter.to_bytes(8, "big"), hashlib.sha256).digest()
            self.counter += 1
        out, self.buf = self.buf[:n], self.buf[n:]
        return out


def draw40(stream: Stream) -> int:
    """40 posiciones: 6 bits (0..63) y se rechaza todo valor >= 40."""
    for _ in range(1000):
        value = stream.read(1)[0] & 0b111111
        if value < 40:
            return value
    raise RuntimeError("flujo sin valor valido")


def columns(stops: list[int]) -> list[str]:
    return [(STRIPS[r] * 2)[s : s + 3] for r, s in enumerate(stops)]


def line_units(text: str) -> int:
    """Mejor premio de una línea: para cada símbolo, cuántas posiciones iniciales lo igualan (o son VOGEL)."""
    best = 0
    for symbol, table in PAYS.items():
        allowed = {symbol, "V"}
        run = len(text) - len(text.lstrip("".join(allowed)))
        if run >= 3 and symbol in text[:run]:
            best = max(best, table[run])
    return best


def screen_units(stops: list[int]) -> int:
    cols = columns(stops)
    return sum(line_units("".join(cols[r][ROW[row]] for r, row in enumerate(line))) for line in LINES)


def bonus_count(stops: list[int]) -> int:
    return sum(col.count("B") for col in columns(stops))


def rebuild(seed: bytes, nonce: int) -> tuple[list[int], list[list[int]], list[int], int]:
    """(paradas, paradas de giros gratis, todas las extracciones en orden, unidades totales)."""
    stream = Stream(seed, nonce)
    stops = [draw40(stream) for _ in range(5)]
    k = bonus_count(stops)
    free = [[draw40(stream) for _ in range(5)] for _ in range(BONUS_SPINS.get(k, 0))]
    units = screen_units(stops) + BONUS_PRIZE.get(k, 0) * 20 + 2 * sum(screen_units(f) for f in free)
    return stops, free, stops + [s for f in free for s in f], units


def verify(proof: dict) -> list[str]:
    if proof.get("status") != "revealed" or not proof.get("seed") or proof.get("rng_trace") is None:
        return ["la semilla aun no esta revelada: no se puede verificar (solo hay compromiso)"]
    if proof.get("game_id") != "slots" or proof.get("paytable_version") != "1.0.0":
        return ["la prueba no es de un giro de VOGEL SLOTS 1.0.0"]
    try:
        seed = bytes.fromhex(proof["seed"])
        commitment = bytes.fromhex(proof["commitment"])
        nonce = int(proof["nonce"])
        trace = [[int(a), int(b)] for a, b in proof["rng_trace"]]
        saved_stops = [int(x) for x in proof["result"]["stops"]]
        saved_free = [[int(x) for x in f] for f in proof["result"]["free_stops"]]
        bet, payout = int(proof["bet"]), int(proof["payout"])
    except (KeyError, ValueError, TypeError, AttributeError):
        return ["formato de prueba invalido"]
    if len(seed) != 32 or hashlib.sha256(seed).digest() != commitment:
        return ["FALLO: la semilla revelada NO coincide con el compromiso"]
    stops, free, draws, units = rebuild(seed, nonce)
    problems: list[str] = []
    if trace != [[40, d] for d in draws]:
        problems.append("FALLO: las extracciones registradas no se reproducen con la semilla y el numero de ronda")
    if saved_stops != stops:
        problems.append("FALLO: las paradas de los rodillos no coinciden con la reconstruccion independiente")
    if saved_free != free:
        problems.append("FALLO: los giros gratis no coinciden con la reconstruccion independiente")
    if bet % 20 or bet // 20 * units != payout:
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
    free = len(proof["result"]["free_stops"])
    print(f"VERIFICADO: pago {proof['payout']} sobre {proof['bet']} apostados ({free} giros gratis).")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
