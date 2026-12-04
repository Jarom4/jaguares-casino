"""DADOS · dos dados estándar de seis caras con apuestas sobre la SUMA (variante `suma_2d6`, versión 1.0.0).

Este módulo es PURO: no conoce la billetera, el ledger, la auditoría ni la base de datos. Solo implementa el contrato de H3
(`Game`): valida la apuesta, sortea los dados con el generador que le entrega el motor, evalúa y calcula el pago BRUTO en
créditos enteros. La especificación matemática completa (probabilidades, pagos, RTP) está en `docs/20-h4-dados-resultados.md`
y las cifras se calculan con `game_engine.analysis` en aritmética racional exacta.

Reglas
------
* Se lanzan dos dados de 6 caras (cada cara 1..6 con probabilidad exactamente 1/6, independientes); suma S = d1 + d2 ∈ [2, 12].
  Las 36 combinaciones ordenadas son equiprobables (1/36). Formas de obtener cada suma: 2→1, 3→2, 4→3, 5→4, 6→5, 7→6, 8→5,
  9→4, 10→3, 11→2, 12→1.
* Modalidades (una sola selección por ronda; no hay combinaciones ni apuestas contradictorias):
    exact  : gana si S = valor                     (valor ∈ 2..12)
    range  : gana si lo <= S <= hi                 (2 <= lo < hi <= 12; un rango de un solo valor es «exact»)
    over   : gana si S > valor                     (valor ∈ 2..11)
    under  : gana si S < valor                     (valor ∈ 3..12)
* Solo se aceptan selecciones con n combinaciones favorables, 1 <= n <= 30 (probabilidad de ganar <= 5/6). Con n mayor el
  pago sería inferior a la apuesta («ganar» perdiendo créditos) o la apuesta sería cierta.

Pagos (tabla fija `paytable 1.0.0`)
-----------------------------------
  multiplicador_centésimas(n) = floor(3492 / n)            3492 = 36 × 97  → RTP nominal 97 %
  pago bruto = floor(apuesta × multiplicador_centésimas(n) / 100)   (créditos enteros, redondeo hacia ABAJO = a favor de la casa)
Es la misma tabla para todos los jugadores: no depende del saldo, la identidad ni el historial. Perder paga 0. No hay empates.
El RTP REAL depende de la apuesta (por los dos suelos) y se calcula siempre sobre estos pagos reales (ver el informe).
"""

from fractions import Fraction
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, model_validator

from app.modules.game_engine.contract import Evaluation, Game, GameSpec, GameStatus, OutcomeProbability
from app.modules.game_engine.rng import SecureRng

SIDES = 6
MIN_SUM, MAX_SUM = 2, 12
WAYS: dict[int, int] = {s: 6 - abs(s - 7) for s in range(MIN_SUM, MAX_SUM + 1)}  # formas de obtener cada suma
TOTAL_COMBINATIONS = SIDES * SIDES  # 36
MULT_BASIS = 36 * 97  # RTP nominal 97/100
MAX_FAVORABLE = 30
MULTIPLIER_CENTS: dict[int, int] = {n: MULT_BASIS // n for n in range(1, MAX_FAVORABLE + 1)}

GAME_ID = "dados"
VARIANT_ID = "suma_2d6"
Mode = Literal["exact", "range", "over", "under"]


def multiplier_cents(favorable: int) -> int:
    if not 1 <= favorable <= MAX_FAVORABLE:
        raise ValueError("combinaciones favorables fuera de la tabla de pagos")
    return MULTIPLIER_CENTS[favorable]


def gross_payout(bet: int, favorable: int) -> int:
    """Pago bruto de una apuesta GANADORA, en créditos enteros (suelo)."""
    return bet * multiplier_cents(favorable) // 100


class DiceParams(BaseModel):
    """Selección de la apuesta. Estricta: tipos exactos, sin campos extra, sin combinaciones contradictorias."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    mode: Mode
    value: int | None = None
    low: int | None = None
    high: int | None = None

    @model_validator(mode="after")
    def _coherent(self) -> "DiceParams":
        if self.mode == "range":
            if self.value is not None or self.low is None or self.high is None:
                raise ValueError("el rango exige solo 'low' y 'high'")
            if not (MIN_SUM <= self.low < self.high <= MAX_SUM):
                raise ValueError("rango no valido: 2 <= low < high <= 12")
        else:
            if self.value is None or self.low is not None or self.high is not None:
                raise ValueError("esta modalidad exige solo 'value'")
            lo, hi = {"exact": (2, 12), "over": (2, 11), "under": (3, 12)}[self.mode]
            if not lo <= self.value <= hi:
                raise ValueError("valor fuera de rango para la modalidad")
        if not 1 <= self.favorable <= MAX_FAVORABLE:
            raise ValueError("seleccion no admitida: demasiado probable (mas de 30 de 36 combinaciones)")
        return self

    @property
    def sums(self) -> frozenset[int]:
        """Sumas ganadoras."""
        value, low, high = self.value, self.low, self.high
        if self.mode == "range":
            if low is None or high is None:
                raise ValueError("rango incompleto")
            return frozenset(range(low, high + 1))
        if value is None:
            raise ValueError("falta el valor")
        if self.mode == "exact":
            return frozenset({value})
        if self.mode == "over":
            return frozenset(s for s in range(MIN_SUM, MAX_SUM + 1) if s > value)
        return frozenset(s for s in range(MIN_SUM, MAX_SUM + 1) if s < value)

    @property
    def favorable(self) -> int:
        return sum(WAYS[s] for s in self.sums)


class DiceGame(Game):
    def __init__(self) -> None:
        self.spec = GameSpec(
            game_id=GAME_ID,
            name="Dados",
            game_version="1.0.0",
            variant_id=VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=100,
            max_bet=5000,
            instant=True,
            status=GameStatus.AVAILABLE,
            description="Dos dados de seis caras: apuesta a la suma exacta, a un rango o a mayor/menor que un valor.",
            math={
                "dice": 2,
                "sides": SIDES,
                "combinations": TOTAL_COMBINATIONS,
                "ways": {str(s): w for s, w in WAYS.items()},
                "modes": ["exact", "range", "over", "under"],
                "max_favorable": MAX_FAVORABLE,
                "mult_basis": MULT_BASIS,
                "nominal_rtp": "97/100",
                "multiplier_cents": {str(n): m for n, m in MULTIPLIER_CENTS.items()},
                "payout": "floor(bet * multiplier_cents / 100)",
                "rounding": "floor (hacia la casa)",
            },
        )

    # ------------------------------------------------------------------------------------------ contrato
    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return DiceParams(**params)

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        """Dos sorteos independientes y uniformes de 0..5 (+1). El jugador, la apuesta y la selección NO intervienen."""
        first = rng.randbelow(SIDES) + 1
        second = rng.randbelow(SIDES) + 1
        return {"dice": [first, second]}

    @staticmethod
    def _dice(raw: dict[str, Any]) -> tuple[int, int]:
        dice = raw.get("dice")
        if (
            not isinstance(dice, list)
            or len(dice) != 2
            or any(isinstance(d, bool) or not isinstance(d, int) or not 1 <= d <= SIDES for d in dice)
        ):
            raise ValueError("resultado de dados invalido")
        return dice[0], dice[1]

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        if not isinstance(params, DiceParams):
            raise TypeError("parametros de otro juego")
        first, second = self._dice(raw)
        total = first + second
        return Evaluation(
            outcome="win" if total in params.sums else "lose",
            details={"dice": [first, second], "sum": total},
        )

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        if not isinstance(params, DiceParams):
            raise TypeError("parametros de otro juego")
        if evaluation.outcome != "win":
            return 0
        return gross_payout(bet, params.favorable)

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        return [
            OutcomeProbability(raw={"dice": [a, b]}, probability=Fraction(1, TOTAL_COMBINATIONS))
            for a in range(1, SIDES + 1)
            for b in range(1, SIDES + 1)
        ]

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        first, second = self._dice(raw)
        return {"dice": [first, second], "sum": first + second, "outcome": evaluation.outcome}

    def public_info(self) -> dict[str, Any]:
        return {
            "dice": 2,
            "sides": SIDES,
            "combinations": TOTAL_COMBINATIONS,
            "ways": {str(s): w for s, w in WAYS.items()},
            "multiplier_cents": {str(n): m for n, m in MULTIPLIER_CENTS.items()},
            "max_favorable": MAX_FAVORABLE,
            "modes": ["exact", "range", "over", "under"],
            "nominal_rtp": "97/100",
            "rounding": "floor",
        }


def all_valid_selections() -> list[DiceParams]:
    """Todas las selecciones aceptadas (para pruebas y documentación)."""
    out: list[DiceParams] = []
    candidates: list[dict[str, Any]] = [{"mode": "exact", "value": v} for v in range(2, 13)]
    candidates += [{"mode": "range", "low": lo, "high": hi} for lo in range(2, 12) for hi in range(lo + 1, 13)]
    candidates += [{"mode": "over", "value": v} for v in range(2, 12)]
    candidates += [{"mode": "under", "value": v} for v in range(3, 13)]
    for c in candidates:
        try:
            out.append(DiceParams(**c))
        except ValueError:
            continue
    return out
