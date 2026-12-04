"""VOGEL SLOTS (juego `slots`, variante `vogel_5x3_20`, versión 1.0.0). Juego INSTANTÁNEO del motor H3: 5 rodillos × 3
filas, 20 líneas fijas, comodín VOGEL, bono en cualquier posición y giros gratis.

Una ronda = una apuesta = una liquidación. Si salen 3 o más bonos, TODOS los giros gratis se sortean en la misma ronda,
con el mismo flujo comprometido (D-06), y se liquidan juntos: no hay créditos ni giros «pendientes» que puedan
perderse, repetirse o duplicarse. El sorteo (`draw`) no recibe ni la apuesta, ni el jugador, ni su saldo o historial.
"""

from fractions import Fraction
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.modules.game_engine.contract import Evaluation, Game, GameSpec, GameStatus, OutcomeProbability
from app.modules.game_engine.rng import SecureRng
from app.modules.games.slots import model as m

GAME_ID = "slots"
VARIANT_ID = "vogel_5x3_20"

# Cifras EXACTAS (docs/26). `tests/unit/test_slots_math.py` las recalcula con el método analítico y
# `tools/slots_enumerate.mjs` las confirma recorriendo las 40^5 combinaciones.
RTP = Fraction(629_148_128_477, 655_360_000_000)  # 96.000386 %
RTP_LINES = Fraction(6_780_551, 10_240_000)
RTP_SCATTER = Fraction(11_853, 160_000)
RTP_FREE = Fraction(146_642_976_477, 655_360_000_000)
VARIANCE_UNITS = Fraction(3_211_674_620_675_350_755_830_071, 1_073_741_824_000_000_000_000)
HIT_FREQUENCY = Fraction(15_270_009, 25_600_000)  # rondas que pagan algo (59.65 %)
ABOVE_BET_FREQUENCY = Fraction(20_335_547, 102_400_000)  # rondas que pagan MÁS de lo apostado (19.86 %)
AT_LEAST_BET_FREQUENCY = Fraction(2_945_917, 12_800_000)
TRIGGER_PROBABILITY = Fraction(42_579, 1_600_000)  # 3 o más bonos (1 de cada 37.6)
MAX_ROUND_UNITS_BOUND = 63_930  # cota teórica de unidades en una ronda (probabilidad prácticamente nula)


class SlotsParams(BaseModel):
    """El giro no tiene parámetros: las 20 líneas son fijas. Estricto: cualquier campo extra se rechaza."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


def _stops(value: Any) -> list[int]:
    if (
        not isinstance(value, list)
        or len(value) != m.REELS_COUNT
        or any(isinstance(s, bool) or not isinstance(s, int) or not 0 <= s < m.STRIP_LENGTH for s in value)
    ):
        raise ValueError("paradas de rodillos invalidas")
    return list(value)


def parse_raw(raw: dict[str, Any]) -> tuple[list[int], list[list[int]]]:
    """Valida un resultado crudo: la cantidad de giros gratis debe ser EXACTAMENTE la que dictan los bonos."""
    if set(raw) != {"stops", "free_stops"} or not isinstance(raw["free_stops"], list):
        raise ValueError("resultado de tragamonedas invalido")
    stops = _stops(raw["stops"])
    free = [_stops(s) for s in raw["free_stops"]]
    if len(free) != m.free_spin_count(stops):
        raise ValueError("la cantidad de giros gratis no corresponde a los bonos")
    return stops, free


class SlotsGame(Game):
    def __init__(self) -> None:
        self.spec = GameSpec(
            game_id=GAME_ID,
            name="VOGEL SLOTS",
            game_version="1.0.0",
            variant_id=VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=m.MIN_BET,
            max_bet=m.MAX_BET,
            instant=True,
            status=GameStatus.AVAILABLE,
            description="Tragamonedas original de 5 rodillos y 3 filas con 20 líneas fijas, comodín VOGEL y giros gratis.",
            math={
                "reels": m.REELS_COUNT,
                "rows": m.ROWS,
                "lines": [list(p) for p in m.PAYLINES],
                "strips": [list(s) for s in m.STRIPS],
                "paytable_units": {k: list(v) for k, v in m.PAYTABLE.items()},
                "unit": "apuesta total / 20",
                "wild": m.WILD,
                "scatter": m.BONUS,
                "scatter_multiplier": {str(k): v for k, v in m.SCATTER_MULTIPLIER.items()},
                "free_spins": {str(k): v for k, v in m.FREE_SPINS.items()},
                "free_multiplier": m.FREE_MULTIPLIER,
                "free_rules": "solo premios de línea; sin bono ni reactivación durante los giros gratis",
                "rtp": str(RTP),
                "variance_units": str(VARIANCE_UNITS),
                "hit_frequency": str(HIT_FREQUENCY),
                "trigger_probability": str(TRIGGER_PROBABILITY),
            },
        )

    # ------------------------------------------------------------------------------------------ contrato
    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return SlotsParams(**params)

    def validate_bet(self, bet: int) -> None:
        if bet % m.LINE_COUNT:
            raise ValueError("la apuesta debe ser multiplo de 20 (20 lineas)")

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        """Una parada uniforme por rodillo; si hay bono suficiente, además las paradas de cada giro gratis."""
        stops = [rng.randbelow(m.STRIP_LENGTH) for _ in range(m.REELS_COUNT)]
        free = [[rng.randbelow(m.STRIP_LENGTH) for _ in range(m.REELS_COUNT)] for _ in range(m.free_spin_count(stops))]
        return {"stops": stops, "free_stops": free}

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        stops, free = parse_raw(raw)
        details = m.settle(stops, free)
        units = details["total_units"]
        # En unidades, la apuesta son 20: «partial» = se recupera algo pero MENOS de lo apostado (no es una victoria).
        outcome = "win" if units > m.LINE_COUNT else "push" if units == m.LINE_COUNT else "partial" if units else "lose"
        return Evaluation(outcome=outcome, details=details)

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        units = evaluation.details["total_units"]
        if bet % m.LINE_COUNT or isinstance(units, bool) or not isinstance(units, int) or units < 0:
            raise ValueError("apuesta o resultado incoherente")
        return bet // m.LINE_COUNT * units

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        # 40^5 resultados base (y muchos más con giros gratis): no se enumeran en memoria. La matemática exacta está en
        # `slots/math.py` (analítica) y `tools/slots_enumerate.mjs` (exhaustiva).
        raise NotImplementedError("la distribucion de VOGEL SLOTS se calcula en slots/math.py")

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        stops, free = parse_raw(raw)
        return {"stops": stops, "free_stops": free, "outcome": evaluation.outcome, **evaluation.details}

    def public_info(self) -> dict[str, Any]:
        exact = {
            "rtp": RTP,
            "rtp_lines": RTP_LINES,
            "rtp_scatter": RTP_SCATTER,
            "rtp_free": RTP_FREE,
            "hit_frequency": HIT_FREQUENCY,
            "above_bet_frequency": ABOVE_BET_FREQUENCY,
            "at_least_bet_frequency": AT_LEAST_BET_FREQUENCY,
            "trigger_probability": TRIGGER_PROBABILITY,
        }
        return {
            "symbols": list(m.SYMBOLS),
            "names": m.SYMBOL_NAMES,
            "strips": [list(s) for s in m.STRIPS],
            "lines": [list(p) for p in m.PAYLINES],
            "paytable": {k: list(v) for k, v in m.PAYTABLE.items()},
            "scatter_multiplier": {str(k): v for k, v in m.SCATTER_MULTIPLIER.items()},
            "free_spins": {str(k): v for k, v in m.FREE_SPINS.items()},
            "free_multiplier": m.FREE_MULTIPLIER,
            "line_count": m.LINE_COUNT,
            "min_bet": m.MIN_BET,
            "max_bet": m.MAX_BET,
            "exact": {k: str(v) for k, v in exact.items()},
            "percent": {k: round(v.numerator * 100 / v.denominator, 4) for k, v in exact.items()},
            "std_dev_in_bets": round((VARIANCE_UNITS.numerator / VARIANCE_UNITS.denominator) ** 0.5 / m.LINE_COUNT, 3),
            "max_round_multiple_bound": MAX_ROUND_UNITS_BOUND / m.LINE_COUNT,
        }
