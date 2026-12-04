"""VOGEL SLOTS · modelo PURO: símbolos, tiras, líneas, tabla de pagos y evaluación. No genera azar ni conoce billetera,
base de datos o jugadores.

Unidades: todo premio se expresa en UNIDADES = veces la apuesta POR LÍNEA. La apuesta total son 20 unidades (una por
línea), así que `pago = (apuesta_total // 20) * unidades`, siempre entero y sin redondeos.
"""

from dataclasses import dataclass
from typing import Any

REELS_COUNT = 5
ROWS = 3
LINE_COUNT = 20
MIN_BET, MAX_BET = 100, 5_000  # múltiplos de 20 (apuesta por línea de 5 a 250)

WILD = "vogel"
BONUS = "bono"
SYMBOLS = ("vogel", "diamante", "corona", "lingote", "estrella", "as", "ficha", "dado", "bono")
SYMBOL_NAMES = {
    "vogel": "VOGEL (comodín)",
    "diamante": "Diamante",
    "corona": "Corona",
    "lingote": "Lingote",
    "estrella": "Estrella",
    "as": "As de la casa",
    "ficha": "Ficha",
    "dado": "Dado de cristal",
    "bono": "Bono",
}
_CODES = {
    "V": "vogel", "D": "diamante", "C": "corona", "L": "lingote", "E": "estrella",
    "A": "as", "F": "ficha", "T": "dado", "B": "bono",
}  # fmt: skip

# Tiras de los 5 rodillos (40 posiciones cada una). Cada tira tiene: 2 VOGEL, 3 diamante, 3 corona, 4 lingote,
# 5 estrella, 6 as, 7 ficha, 8 dado y 2 bono. Tres posiciones seguidas nunca repiten símbolo.
_STRIPS = (
    "CEVBATDLFACEFTEAFTALEDFBACLTFLTVETAFTDFT",
    "CTDFEVFBVDTAFETFLATLCEADTALBCETFEATFLTFA",
    "ELTAFDAELFTBVFDLTCAECTFCETFATLFBTVATEDAF",
    "CAEDATLCTLDACDTBEVAEFLVFTAFTELFTAFTBFTEF",
    "ALCFTAEDTVLTVAEFCTABLDTFDTFEALFECFTAETFB",
)
STRIPS: tuple[tuple[str, ...], ...] = tuple(tuple(_CODES[c] for c in s) for s in _STRIPS)
STRIP_LENGTH = 40
SYMBOL_COUNTS = {
    "vogel": 2, "diamante": 3, "corona": 3, "lingote": 4, "estrella": 5, "as": 6, "ficha": 7, "dado": 8, "bono": 2,
}  # fmt: skip

# Premios por línea (unidades) para 3, 4 y 5 símbolos seguidos desde el rodillo 1.
PAYTABLE: dict[str, tuple[int, int, int]] = {
    "vogel": (50, 250, 1250),
    "diamante": (25, 120, 500),
    "corona": (20, 80, 275),
    "lingote": (14, 50, 200),
    "estrella": (10, 40, 120),
    "as": (8, 25, 80),
    "ficha": (5, 20, 55),
    "dado": (3, 16, 50),
}
# Bono: cuenta en CUALQUIER posición de la pantalla del giro principal.
SCATTER_MULTIPLIER = {3: 2, 4: 10, 5: 50}  # veces la apuesta TOTAL
FREE_SPINS = {3: 6, 4: 10, 5: 15}
FREE_MULTIPLIER = 2  # los premios de línea de los giros gratis se multiplican por 2

# 20 líneas fijas: fila (0 arriba, 1 centro, 2 abajo) en cada uno de los 5 rodillos.
PAYLINES: tuple[tuple[int, int, int, int, int], ...] = (
    (1, 1, 1, 1, 1), (0, 0, 0, 0, 0), (2, 2, 2, 2, 2), (0, 1, 2, 1, 0), (2, 1, 0, 1, 2),
    (0, 0, 1, 2, 2), (2, 2, 1, 0, 0), (1, 0, 0, 0, 1), (1, 2, 2, 2, 1), (0, 1, 1, 1, 0),
    (2, 1, 1, 1, 2), (1, 0, 1, 2, 1), (1, 2, 1, 0, 1), (0, 1, 0, 1, 0), (2, 1, 2, 1, 2),
    (1, 1, 0, 1, 1), (1, 1, 2, 1, 1), (0, 2, 0, 2, 0), (2, 0, 2, 0, 2), (0, 2, 2, 2, 0),
)  # fmt: skip


@dataclass(frozen=True)
class LineWin:
    line: int  # 1..20
    symbol: str
    count: int  # 3..5 símbolos consecutivos desde la izquierda
    units: int

    def as_dict(self) -> dict[str, Any]:
        cells = [[reel, PAYLINES[self.line - 1][reel]] for reel in range(self.count)]
        return {"line": self.line, "symbol": self.symbol, "count": self.count, "units": self.units, "cells": cells}


def window(reel: int, stop: int) -> list[str]:
    """Las 3 posiciones visibles de un rodillo detenido en `stop` (arriba, centro, abajo)."""
    return [STRIPS[reel][(stop + row) % STRIP_LENGTH] for row in range(ROWS)]


def grid_for(stops: list[int]) -> list[list[str]]:
    """Pantalla como lista de RODILLOS (columna), cada uno con sus 3 filas."""
    return [window(reel, stop) for reel, stop in enumerate(stops)]


def line_result(symbols: list[str]) -> tuple[str, int, int] | None:
    """(símbolo, cantidad, unidades) del ÚNICO premio de una línea, o None.

    Se cuentan símbolos consecutivos desde el rodillo 1. VOGEL sustituye a cualquier símbolo menos el bono. Si una línea
    puede leerse como racha de VOGEL o como racha de otro símbolo con comodines, se paga SOLO la mayor (en empate, VOGEL).
    El bono no forma líneas.
    """
    wilds = 0
    while wilds < REELS_COUNT and symbols[wilds] == WILD:
        wilds += 1
    best: tuple[str, int, int] | None = (WILD, wilds, PAYTABLE[WILD][wilds - 3]) if wilds >= 3 else None
    if wilds < REELS_COUNT and symbols[wilds] != BONUS:
        target = symbols[wilds]
        run = wilds
        while run < REELS_COUNT and symbols[run] in (target, WILD):
            run += 1
        if run >= 3:
            units = PAYTABLE[target][run - 3]
            if best is None or units > best[2]:
                best = (target, run, units)
    return best


def line_wins(grid: list[list[str]]) -> list[LineWin]:
    wins: list[LineWin] = []
    for index, rows in enumerate(PAYLINES, start=1):
        found = line_result([grid[reel][rows[reel]] for reel in range(REELS_COUNT)])
        if found is not None:
            wins.append(LineWin(index, found[0], found[1], found[2]))
    return wins


def bonus_cells(grid: list[list[str]]) -> list[list[int]]:
    return [[reel, row] for reel in range(REELS_COUNT) for row in range(ROWS) if grid[reel][row] == BONUS]


def free_spin_count(stops: list[int]) -> int:
    return FREE_SPINS.get(len(bonus_cells(grid_for(stops))), 0)


def _screen(stops: list[int]) -> dict[str, Any]:
    grid = grid_for(stops)
    wins = line_wins(grid)
    return {"grid": grid, "lines": [w.as_dict() for w in wins], "line_units": sum(w.units for w in wins)}


def settle(stops: list[int], free_stops: list[list[int]]) -> dict[str, Any]:
    """Desglose COMPLETO y determinista de una ronda en unidades (apuesta total = 20 unidades)."""
    base = _screen(stops)
    cells = bonus_cells(base["grid"])
    scatter_multiplier = SCATTER_MULTIPLIER.get(len(cells), 0)
    free = []
    for s in free_stops:
        screen = _screen(s)
        screen["units"] = screen["line_units"] * FREE_MULTIPLIER
        free.append(screen)
    scatter_units = scatter_multiplier * LINE_COUNT
    free_units = sum(f["units"] for f in free)
    return {
        "base": base,
        "bonus": {
            "count": len(cells),
            "cells": cells,
            "multiplier": scatter_multiplier,
            "units": scatter_units,
            "free_spins": len(free),
        },
        "free": free,
        "free_units": free_units,
        "total_units": base["line_units"] + scatter_units + free_units,
    }
