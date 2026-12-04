"""RULETA EUROPEA de un solo cero (variante `europea_0`, versión 1.0.0). Módulo PURO: no conoce billetera, ledger, auditoría
ni base de datos. Un giro = un número uniforme en 0..36 obtenido con el generador que entrega el motor (muestreo por
rechazo, sin sesgo). Una ronda admite VARIAS apuestas simultáneas; el importe total reservado es exactamente su suma.

Selecciones (clave canónica -> números cubiertos). Con k números el pago NETO es 36/k - 1 : 1 y el pago BRUTO es 36/k veces
la apuesta ganadora (incluye su devolución). Por eso TODAS las selecciones tienen RTP = (k/37)·(36/k) = 36/37.

    straight:n            pleno            k=1   35:1   (n = 0..36)
    split:a-b             caballo          k=2   17:1   (vecinos en la mesa; incluye 0-1, 0-2, 0-3)
    street:a-b-c          transversal      k=3   11:1   (cada fila; incluye los tríos 0-1-2 y 0-2-3)
    corner:a-b-c-d        cuadro           k=4    8:1   (bloques 2x2; incluye 0-1-2-3)
    line:a-...-f          seisena          k=6    5:1   (dos filas contiguas)
    dozen1|2|3            docena           k=12   2:1
    column1|2|3           columna          k=12   2:1
    red black even odd low high            k=18   1:1

El 0 no pertenece a rojo, negro, par, impar, falta, pasa, docenas ni columnas (se pierden: no hay «la partage»).
"""

from fractions import Fraction
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from app.modules.game_engine.contract import Evaluation, Game, GameSpec, GameStatus, OutcomeProbability
from app.modules.game_engine.rng import SecureRng

GAME_ID = "ruleta"
VARIANT_ID = "europea_0"
POCKETS = 37
MIN_SELECTION, MAX_SELECTION = 100, 5_000
MAX_TOTAL = 1_000_000  # tope de fondos jugables (D-15); el saldo disponible limita además en la billetera

RED = frozenset({1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36})
# Orden físico de la rueda europea (en sentido horario a partir del 0).
WHEEL = (0, 32, 15, 19, 4, 21, 2, 25, 17, 34, 6, 27, 13, 36, 11, 30, 8, 23, 10, 5, 24, 16, 33, 1, 20, 14, 31, 9, 22, 18,
         29, 7, 28, 12, 35, 3, 26)  # fmt: skip


def color_of(number: int) -> str:
    return "green" if number == 0 else "red" if number in RED else "black"


def _key(kind: str, numbers: tuple[int, ...]) -> str:
    return f"{kind}:{'-'.join(str(n) for n in numbers)}"


def _build_selections() -> dict[str, tuple[str, frozenset[int]]]:
    out: dict[str, tuple[str, frozenset[int]]] = {}

    def add(key: str, kind: str, numbers: Any) -> None:
        if key in out:
            raise RuntimeError("seleccion duplicada")
        out[key] = (kind, frozenset(numbers))

    for n in range(POCKETS):
        add(_key("straight", (n,)), "straight", (n,))
    splits: list[tuple[int, ...]] = [(0, 1), (0, 2), (0, 3)]
    splits += [(n, n + 1) for n in range(1, 37) if n % 3 != 0]  # misma fila
    splits += [(n, n + 3) for n in range(1, 34)]  # misma columna, filas contiguas
    for s in splits:
        add(_key("split", s), "split", s)
    streets: list[tuple[int, ...]] = [(0, 1, 2), (0, 2, 3)]
    streets += [(n, n + 1, n + 2) for n in range(1, 35, 3)]
    for s in streets:
        add(_key("street", s), "street", s)
    corners: list[tuple[int, ...]] = [(0, 1, 2, 3)]
    corners += [(n, n + 1, n + 3, n + 4) for n in range(1, 33) if n % 3 != 0]
    for s in corners:
        add(_key("corner", s), "corner", s)
    for n in range(1, 32, 3):
        line = tuple(range(n, n + 6))
        add(_key("line", line), "line", line)
    everything = range(1, 37)
    for i in (1, 2, 3):
        add(f"dozen{i}", "dozen", range(12 * (i - 1) + 1, 12 * i + 1))
        add(f"column{i}", "column", range(i, 37, 3))
    add("red", "red", RED)
    add("black", "black", (n for n in everything if n not in RED))
    add("even", "even", (n for n in everything if n % 2 == 0))
    add("odd", "odd", (n for n in everything if n % 2 == 1))
    add("low", "low", range(1, 19))
    add("high", "high", range(19, 37))
    return out


SELECTIONS: dict[str, tuple[str, frozenset[int]]] = _build_selections()
NET_ODDS: dict[str, int] = {
    "straight": 35, "split": 17, "street": 11, "corner": 8, "line": 5, "dozen": 2, "column": 2,
    "red": 1, "black": 1, "even": 1, "odd": 1, "low": 1, "high": 1,
}  # fmt: skip


def covered(selection: str) -> frozenset[int]:
    return SELECTIONS[selection][1]


def net_odds(selection: str) -> int:
    return NET_ODDS[SELECTIONS[selection][0]]


def selection_return(selection: str, amount: int, number: int) -> int:
    """Pago BRUTO de UNA selección para un número ganador (0 si pierde)."""
    return amount * (net_odds(selection) + 1) if number in covered(selection) else 0


class RouletteParams(BaseModel):
    """`bets` = {clave de selección: importe ACUMULADO de esa selección}. Estricta: sin campos extra ni claves inventadas."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    bets: dict[str, int]

    @field_validator("bets")
    @classmethod
    def _valid(cls, v: dict[str, int]) -> dict[str, int]:
        if not 1 <= len(v) <= len(SELECTIONS):
            raise ValueError("se necesita al menos una apuesta")
        for key, amount in v.items():
            if key not in SELECTIONS:
                raise ValueError("seleccion de ruleta desconocida")
            if not MIN_SELECTION <= amount <= MAX_SELECTION:
                raise ValueError("cada seleccion admite de 100 a 5000 creditos")
        return dict(sorted(v.items()))

    @property
    def total(self) -> int:
        return sum(self.bets.values())


class RouletteGame(Game):
    def __init__(self) -> None:
        self.spec = GameSpec(
            game_id=GAME_ID,
            name="Ruleta",
            game_version="1.0.0",
            variant_id=VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=MIN_SELECTION,
            max_bet=MAX_TOTAL,
            instant=True,
            status=GameStatus.AVAILABLE,
            description="Ruleta europea de un solo cero (0-36) con apuestas internas y externas.",
            math={
                "pockets": POCKETS,
                "wheel": list(WHEEL),
                "red": sorted(RED),
                "net_odds": NET_ODDS,
                "selections": len(SELECTIONS),
                "min_selection": MIN_SELECTION,
                "max_selection": MAX_SELECTION,
                "max_total": MAX_TOTAL,
                "rtp": "36/37",
                "house_edge": "1/37",
                "zero_rule": "las apuestas externas pierden con el 0",
                "payout": "amount * (net_odds + 1) por cada seleccion ganadora",
            },
        )

    # ------------------------------------------------------------------------------------------ contrato
    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return RouletteParams(**params)

    def validate_stake(self, bet: int, params: BaseModel) -> None:
        if not isinstance(params, RouletteParams) or bet != params.total:
            raise ValueError("el importe total debe ser exactamente la suma de las apuestas")

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        """Un único sorteo uniforme de 0..36. Las apuestas, el jugador y su saldo NO intervienen."""
        return {"number": rng.randbelow(POCKETS)}

    @staticmethod
    def _number(raw: dict[str, Any]) -> int:
        number = raw.get("number")
        if isinstance(number, bool) or not isinstance(number, int) or not 0 <= number < POCKETS:
            raise ValueError("resultado de ruleta invalido")
        return number

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        if not isinstance(params, RouletteParams):
            raise TypeError("parametros de otro juego")
        number = self._number(raw)
        wins = {k: selection_return(k, a, number) for k, a in params.bets.items() if number in covered(k)}
        gross, total = sum(wins.values()), params.total
        outcome = "win" if gross > total else "push" if gross == total else "lose"
        return Evaluation(
            outcome=outcome,
            details={"number": number, "color": color_of(number), "wins": wins, "total_bet": total},
        )

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        if not isinstance(params, RouletteParams) or bet != params.total:
            raise TypeError("apuesta incoherente con sus parametros")
        number = self._number(evaluation.details)
        return sum(selection_return(k, a, number) for k, a in params.bets.items())

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        return [OutcomeProbability(raw={"number": n}, probability=Fraction(1, POCKETS)) for n in range(POCKETS)]

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        number = self._number(raw)
        return {
            "number": number,
            "color": color_of(number),
            "wins": evaluation.details["wins"],
            "outcome": evaluation.outcome,
        }

    def public_info(self) -> dict[str, Any]:
        return {
            "pockets": POCKETS,
            "wheel": list(WHEEL),
            "red": sorted(RED),
            "net_odds": NET_ODDS,
            "min_selection": MIN_SELECTION,
            "max_selection": MAX_SELECTION,
            "rtp": "36/37",
            "house_edge": "1/37",
        }
