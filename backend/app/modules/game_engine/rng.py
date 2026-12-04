"""Generador aleatorio del motor de juegos (CSPRNG) y muestreo SIN SESGO.

Diseño (ver docs/adr/ADR-0002):
- La única fuente de entropía de producción es `os.urandom` (en Linux, la llamada `getrandom(2)` del kernel): un
  CSPRNG del sistema operativo, resembrado por el kernel. NO hay semilla, NO hay estado propio que el cliente (ni
  nadie) pueda fijar, y NO se pre-calcula ni se guarda en memoria ninguna secuencia (no hay búfer de bytes futuros).
- Cada sorteo pide a la fuente exactamente los bytes que necesita. El rango se obtiene por MUESTREO POR RECHAZO
  sobre bits enmascarados: se descartan los valores >= n en lugar de aplicar módulo, de modo que cada valor del rango
  tiene exactamente la misma probabilidad (sin sesgo de módulo). Probabilidad de rechazo por intento < 1/2.
- `SecureRng` acepta cualquier `EntropySource` SOLO para poder escribir pruebas deterministas con bytes guionizados
  (esas fuentes viven en `tests/`, no en el código de la aplicación). El código de producción construye el motor con
  `production_rng()` y no existe ninguna variable de entorno, opción de configuración ni «modo de pruebas» que cambie
  la fuente; una prueba comprueba que el motor de producción usa `OsEntropy`.
- `random` (Mersenne Twister) está prohibido en toda la aplicación por regla de ruff (TID251).
"""

import os
from collections.abc import MutableSequence, Sequence
from typing import Protocol, TypeVar

T = TypeVar("T")
MAX_REJECTIONS = 1_000  # con p(rechazo) < 1/2 la probabilidad de agotarlos es < 2**-1000: un fallo real de la fuente


class EntropySource(Protocol):
    def read(self, n: int) -> bytes:
        """Devuelve exactamente `n` bytes."""


class OsEntropy:
    """Bytes del sistema operativo. Sin estado, sin semilla, sin búfer."""

    name = "os.urandom"

    def read(self, n: int) -> bytes:
        if n <= 0:
            raise ValueError("n debe ser positivo")
        return os.urandom(n)


class EntropyExhaustedError(RuntimeError):
    """La fuente no produjo un valor válido tras muchísimos intentos (señal de una fuente rota)."""


class SecureRng:
    """Muestreo uniforme de enteros sobre una fuente de entropía criptográfica."""

    def __init__(self, source: EntropySource) -> None:
        self._source = source

    @property
    def source(self) -> EntropySource:
        return self._source

    def randbelow(self, n: int) -> int:
        """Entero uniforme en [0, n) por muestreo por rechazo (sin sesgo de módulo)."""
        if isinstance(n, bool) or not isinstance(n, int) or n <= 0:
            raise ValueError("n debe ser un entero positivo")
        if n == 1:
            return 0
        bits = (n - 1).bit_length()
        nbytes = (bits + 7) // 8
        mask = (1 << bits) - 1
        for _ in range(MAX_REJECTIONS):
            value = int.from_bytes(self._source.read(nbytes), "big") & mask
            if value < n:
                return value
        raise EntropyExhaustedError("la fuente de entropía no produjo un valor válido")

    def randint(self, low: int, high: int) -> int:
        """Entero uniforme en [low, high] (ambos incluidos)."""
        if high < low:
            raise ValueError("rango vacío")
        return low + self.randbelow(high - low + 1)

    def choice(self, items: Sequence[T]) -> T:
        if not items:
            raise ValueError("secuencia vacía")
        return items[self.randbelow(len(items))]

    def shuffle(self, items: MutableSequence[T]) -> None:
        """Fisher–Yates con índices sin sesgo: cada permutación es equiprobable."""
        for i in range(len(items) - 1, 0, -1):
            j = self.randbelow(i + 1)
            items[i], items[j] = items[j], items[i]

    def weighted_index(self, weights: Sequence[int]) -> int:
        """Índice elegido con probabilidad weights[i] / sum(weights), con PESOS ENTEROS (exacto, sin flotantes)."""
        if not weights or any(isinstance(w, bool) or not isinstance(w, int) or w < 0 for w in weights):
            raise ValueError("los pesos deben ser enteros no negativos")
        total = sum(weights)
        if total <= 0:
            raise ValueError("la suma de pesos debe ser positiva")
        ticket = self.randbelow(total)
        for index, weight in enumerate(weights):
            if ticket < weight:
                return index
            ticket -= weight
        raise AssertionError("inalcanzable")  # pragma: no cover


def production_rng() -> SecureRng:
    """El ÚNICO constructor de RNG que usa el código de producción."""
    return SecureRng(OsEntropy())
