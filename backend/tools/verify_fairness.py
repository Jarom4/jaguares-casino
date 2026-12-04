"""Verificador INDEPENDIENTE de una ronda de VOGEL CASINO (D-06). Solo usa la biblioteca estándar de Python: no importa
nada del proyecto, así que no depende de que el servidor diga la verdad sobre su propio código.

Uso:
    python backend/tools/verify_fairness.py prueba.json
donde `prueba.json` es la respuesta de  GET /api/v1/games/fairness/rounds/{id}  (después de revelar la semilla con
POST /api/v1/games/fairness/rotate).

Comprueba, en este orden:
  1. SHA-256(semilla revelada) == compromiso publicado ANTES de la ronda.
  2. Regenera el flujo  HMAC-SHA256(semilla, "vogel-rng-v1" || nonce(8, big-endian) || contador(8, big-endian))  y repite,
     con muestreo por rechazo sobre bits enmascarados, cada extracción registrada (n, valor).
La conversión de esas extracciones en el resultado del juego (p. ej. «el número sorteado») está definida por las reglas
publicadas de cada juego (docs/20); este verificador comprueba la parte criptográfica, no interpreta el juego.

Limitaciones (importante): un compromiso demuestra que la semilla no cambió después de publicarse; NO demuestra que el
operador no la eligiera de antemano. Si guardaste el compromiso ANTES de apostar, también puedes comprobar que es el mismo.
"""

import hashlib
import hmac
import json
import sys

LABEL = b"vogel-rng-v1"
MAX_REJECTIONS = 1000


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
    for _ in range(MAX_REJECTIONS):
        value = int.from_bytes(stream.read(nbytes), "big") & mask
        if value < n:
            return value
    raise RuntimeError("flujo sin valor valido")


def verify(proof: dict) -> list[str]:
    problems: list[str] = []
    if proof.get("status") != "revealed" or not proof.get("seed") or proof.get("rng_trace") is None:
        return ["la semilla aun no esta revelada: no se puede verificar (solo hay compromiso)"]
    try:
        seed = bytes.fromhex(proof["seed"])
        commitment = bytes.fromhex(proof["commitment"])
        nonce = int(proof["nonce"])
        trace = [(int(n), int(v)) for n, v in proof["rng_trace"]]
    except (KeyError, ValueError, TypeError):
        return ["formato de prueba invalido"]
    if proof.get("scheme") != "vogel-rng-v1":
        problems.append("esquema desconocido")
    if len(seed) != 32 or hashlib.sha256(seed).digest() != commitment:
        return [*problems, "FALLO: la semilla revelada NO coincide con el compromiso"]
    stream = Stream(seed, nonce)
    for index, (n, expected) in enumerate(trace):
        if n < 1 or not 0 <= expected < n:
            problems.append(f"extraccion {index}: valores fuera de rango")
            break
        if randbelow(stream, n) != expected:
            problems.append(f"FALLO: la extraccion {index} (n={n}) no se reproduce con la semilla")
            break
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
        f"VERIFICADA: la semilla coincide con el compromiso y las {len(proof['rng_trace'])} extracciones se reproducen."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
