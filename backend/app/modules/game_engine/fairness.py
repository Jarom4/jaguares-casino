"""D-06 · Compromiso criptográfico (commit-reveal) con semilla generada SOLO por el servidor. Módulo PURO (sin base de datos).

Esquema (versión `vogel-rng-v1`):
  * Semilla S = 32 bytes del CSPRNG del sistema operativo (`os.urandom`). El cliente no interviene.
  * Compromiso C = SHA-256(S). Se registra y se muestra al jugador ANTES de que exista cualquier resultado que use S.
  * Cada ronda recibe un número de ronda `nonce` consecutivo y asignado por el servidor (0, 1, 2…).
  * Los bytes aleatorios de la ronda son el flujo  B_i = HMAC-SHA256(S, "vogel-rng-v1" || nonce(8) || i(8)),  i = 0, 1, …
    concatenados. Sobre ese flujo se aplica el MISMO muestreo por rechazo (`SecureRng.randbelow`) del motor.
  * Al rotar, el servidor REVELA S. Cualquiera puede comprobar SHA-256(S) == C, regenerar el flujo y repetir las
    extracciones registradas (`rng_trace`) de cada ronda de esa semilla.

Qué garantiza: una vez publicado C, el servidor no puede cambiar S ni, por tanto, los resultados de esas rondas sin que se
note; el cliente no influye en el flujo (ni semilla, ni nonce, ni clave de idempotencia).
Qué NO garantiza: que S haya sido elegida «al azar» y no seleccionada de antemano por el operador (ver ADR-0004).
"""

import hashlib
import hmac
from collections.abc import Sequence
from typing import Any

from app.modules.game_engine.rng import MAX_REJECTIONS, EntropyExhaustedError, SecureRng

SCHEME = "vogel-rng-v1"
SEED_BYTES = 32
_LABEL = SCHEME.encode("ascii")
Trace = list[tuple[int, int]]


def commitment_of(seed: bytes) -> bytes:
    if len(seed) != SEED_BYTES:
        raise ValueError("la semilla debe tener 32 bytes")
    return hashlib.sha256(seed).digest()


def new_seed(source: Any) -> bytes:
    """Semilla nueva desde una fuente de entropía (la de producción es `OsEntropy`: os.urandom)."""
    seed: bytes = source.read(SEED_BYTES)
    if len(seed) != SEED_BYTES:
        raise ValueError("la fuente no entregó 32 bytes")
    return seed


class SeededEntropy:
    """Flujo determinista de bytes de UNA ronda: HMAC-SHA256(semilla, etiqueta || nonce || contador)."""

    name = SCHEME

    def __init__(self, seed: bytes, nonce: int) -> None:
        if len(seed) != SEED_BYTES:
            raise ValueError("la semilla debe tener 32 bytes")
        if isinstance(nonce, bool) or not isinstance(nonce, int) or not 0 <= nonce < 2**63:
            raise ValueError("nonce invalido")
        self._seed = seed
        self._prefix = _LABEL + nonce.to_bytes(8, "big")
        self._counter = 0
        self._buffer = b""

    def read(self, n: int) -> bytes:
        if n <= 0:
            raise ValueError("n debe ser positivo")
        while len(self._buffer) < n:
            block = hmac.new(self._seed, self._prefix + self._counter.to_bytes(8, "big"), hashlib.sha256).digest()
            self._buffer += block
            self._counter += 1
        out, self._buffer = self._buffer[:n], self._buffer[n:]
        return out


class TracedRng(SecureRng):
    """`SecureRng` sin cambios de comportamiento que además anota cada extracción (n, valor) para poder repetirla."""

    def __init__(self, source: Any) -> None:
        super().__init__(source)
        self.trace: Trace = []

    def randbelow(self, n: int) -> int:
        value = super().randbelow(n)
        self.trace.append((n, value))
        return value


def replay_trace(seed: bytes, nonce: int, trace: Sequence[Sequence[int]]) -> bool:
    """Repite las extracciones registradas con el MISMO algoritmo de rechazo y comprueba que dan los mismos valores."""
    entropy = SeededEntropy(seed, nonce)
    for n, expected in trace:
        if n <= 0 or expected < 0 or expected >= n:
            return False
        if n == 1:
            if expected != 0:
                return False
            continue
        bits = (n - 1).bit_length()
        nbytes = (bits + 7) // 8
        mask = (1 << bits) - 1
        for _ in range(MAX_REJECTIONS):
            value = int.from_bytes(entropy.read(nbytes), "big") & mask
            if value < n:
                if value != expected:
                    return False
                break
        else:
            raise EntropyExhaustedError("flujo sin valor valido")
    return True


def verify_proof(proof: dict[str, Any]) -> list[str]:
    """Comprobación independiente de una prueba revelada. Devuelve la lista de problemas (vacía = verificada)."""
    problems: list[str] = []
    try:
        seed = bytes.fromhex(str(proof["seed"]))
        commitment = bytes.fromhex(str(proof["commitment"]))
        nonce = int(proof["nonce"])
        trace = [(int(a), int(b)) for a, b in proof["rng_trace"]]
    except (KeyError, ValueError, TypeError):
        return ["prueba incompleta o con formato invalido"]
    if proof.get("scheme") != SCHEME:
        problems.append("esquema desconocido")
    if len(seed) != SEED_BYTES or hashlib.sha256(seed).digest() != commitment:
        problems.append("la semilla revelada NO coincide con el compromiso")
        return problems
    try:
        if not replay_trace(seed, nonce, trace):
            problems.append("las extracciones registradas NO se reproducen con la semilla y el numero de ronda")
    except (ValueError, EntropyExhaustedError):
        problems.append("extracciones invalidas")
    return problems
