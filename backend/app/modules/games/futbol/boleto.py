"""BOLETO DE FÚTBOL (sencilla o parlay): de 1 a 8 selecciones de partidos REALES en un mismo boleto. Módulo PURO.

Variante `boleto`. Versiones INMUTABLES una vez publicadas:
  * 1.0.0 — una selección por partido: 1X2 o más/menos goles (sigue liquidando los boletos ya vendidos).
  * 1.1.0 — añade el mercado `combo`: ganador Y goles del MISMO partido como una sola selección con su propia cuota
    (probabilidad conjunta; ver `sports.odds.combo_prices`). Nunca paga más que las dos cuotas multiplicadas.

  * Mercados: `h2h` (gana local, empate o gana visitante, 90 minutos) y `totals` (más o menos de una línea de goles
    terminada en ,5 — p. ej. 2,5 —, así que nunca hay empate de la línea). Una selección por partido.
  * El resultado NO lo genera el casino: es el marcador final que publica el proveedor (The Odds API) y guarda el
    servicio `sports-sync` con su propio rol de base de datos. Este juego nunca consume azar.
  * Cada cuota se FIJA al comprar. Momio combinado = producto de las cuotas. Pago bruto = apuesta × producto de las
    cuotas de las selecciones acertadas, en créditos enteros y redondeado hacia abajo; si falla una selección, 0.
  * Selección de un partido anulado (o sin resultado 72 h después del inicio) cuenta como cuota 1,00. Si se anulan
    TODAS, se devuelve la apuesta.
  * El boleto se liquida cuando todas sus selecciones tienen resultado o están anuladas.
  * Apuesta de 10 a 5 000 créditos; cada cuota entre 1,01 y 50,00; momio combinado máximo 1 000,00.
  * No hay ventaja fija de la casa: el margen es el de las casas de apuestas reales que forman la cuota (mediana baja).
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.modules.game_engine.contract import Evaluation, Game, GameSpec, GameStatus, OutcomeProbability
from app.modules.game_engine.rng import SecureRng
from app.modules.games.futbol.game import EVENT_ID_PATTERN, MAX_ODDS_X100, MIN_ODDS_X100, outcome_of

GAME_ID = "futbol_boleto"
VARIANT_ID = "boleto"
MIN_STAKE = 10
MAX_STAKE = 5_000
MAX_LEGS = 8
MAX_TOTAL_ODDS_X100 = 100_000  # momio combinado máximo: 1 000,00
UUID_PATTERN = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$"
H2H = ("home", "draw", "away")
TOTALS = ("over", "under")
COMBOS = tuple(f"{r}_{s}" for r in H2H for s in TOTALS)
ComboSelection = Literal["home_over", "home_under", "draw_over", "draw_under", "away_over", "away_under"]


class Leg(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    event_id: str = Field(pattern=EVENT_ID_PATTERN)
    market: Literal["h2h", "totals", "combo"]
    selection: Literal["home", "draw", "away", "over", "under"] | ComboSelection
    odds_id: str = Field(pattern=UUID_PATTERN)  # cuota 1X2 (h2h y combo) o línea de goles (totals)
    odds_x100: int = Field(ge=MIN_ODDS_X100, le=MAX_ODDS_X100)
    point_x100: int | None = Field(default=None, ge=50, le=1050)
    totals_id: str | None = Field(default=None, pattern=UUID_PATTERN)  # solo combo: la línea de goles

    @model_validator(mode="after")
    def _coherent(self) -> "Leg":
        if self.market == "h2h" and (
            self.selection not in H2H or self.point_x100 is not None or self.totals_id is not None
        ):
            raise ValueError("seleccion 1X2 no valida")
        if self.market == "totals" and (
            self.selection not in TOTALS
            or self.point_x100 is None
            or self.point_x100 % 100 != 50
            or self.totals_id is not None
        ):
            raise ValueError("seleccion de goles no valida")
        if self.market == "combo" and (
            self.selection not in COMBOS
            or self.point_x100 is None
            or self.point_x100 % 100 != 50
            or self.totals_id is None
        ):
            raise ValueError("combinacion ganador + goles no valida")
        return self


class SlipParams(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    legs: list[Leg] = Field(min_length=1, max_length=MAX_LEGS)
    total_odds_x100: int = Field(ge=MIN_ODDS_X100, le=MAX_TOTAL_ODDS_X100)

    @model_validator(mode="after")
    def _combined(self) -> "SlipParams":
        if len({leg.event_id for leg in self.legs}) != len(self.legs):
            raise ValueError("una seleccion por partido")
        if self.total_odds_x100 != total_odds_x100([leg.odds_x100 for leg in self.legs]):
            raise ValueError("el momio combinado no coincide")
        return self


class LegResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    event_id: str = Field(pattern=EVENT_ID_PATTERN)
    void: bool = False
    home_score: int | None = Field(default=None, ge=0, le=99)
    away_score: int | None = Field(default=None, ge=0, le=99)

    @model_validator(mode="after")
    def _shape(self) -> "LegResult":
        if self.void != (self.home_score is None and self.away_score is None) or (
            (self.home_score is None) != (self.away_score is None)
        ):
            raise ValueError("una seleccion tiene marcador o esta anulada")
        return self


class SlipResult(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    legs: list[LegResult] = Field(min_length=1, max_length=MAX_LEGS)


def product_x100(odds: list[int]) -> tuple[int, int]:
    """(numerador, denominador) exactos del producto de cuotas ×100: Π odds / 100^n."""
    num = 1
    for o in odds:
        num *= o
    return num, 100 ** len(odds)


def total_odds_x100(odds: list[int]) -> int:
    """Momio combinado ×100, redondeado hacia abajo (para mostrar y para el tope)."""
    num, den = product_x100(odds)
    return num * 100 // den


def leg_outcome(leg: Leg, home: int, away: int) -> str:
    over = (home + away) * 100 > (leg.point_x100 or 0)
    if leg.market == "h2h":
        return "won" if outcome_of(home, away) == leg.selection else "lost"
    if leg.market == "combo":
        result, side = leg.selection.split("_")
        return "won" if outcome_of(home, away) == result and over == (side == "over") else "lost"
    return "won" if over == (leg.selection == "over") else "lost"


def slip_payout(stake: int, params: SlipParams, outcomes: list[str]) -> int:
    """Pago bruto entero: apuesta × producto de las cuotas acertadas (anuladas = 1,00); 0 si falla una."""
    if "lost" in outcomes:
        return 0
    won = [leg.odds_x100 for leg, o in zip(params.legs, outcomes, strict=True) if o == "won"]
    num, den = product_x100(won)
    return stake * num // den


class FootballSlipGame(Game):
    """Rondas del servicio deportivo (`managed`): los endpoints genéricos del motor no pueden usarlas y la recuperación
    automática nunca las reembolsa (solo si se anulan todas sus selecciones)."""

    managed = True
    external_result = True

    spec = GameSpec(
        game_id=GAME_ID,
        name="Boleto de fútbol",
        game_version="1.0.0",
        variant_id=VARIANT_ID,
        rules_version="1.0.0",
        paytable_version="1.0.0",
        min_bet=MIN_STAKE,
        max_bet=MAX_STAKE,
        instant=False,
        status=GameStatus.AVAILABLE,
        description="Sencilla o parlay de 1 a 8 partidos reales: 1X2 o más/menos goles; cuotas fijas al comprar.",
        math={
            "markets": ["h2h_90min", "totals_x.5_goles"],
            "legs": [1, MAX_LEGS],
            "payout": "floor(stake * prod(odds_x100 acertadas) / 100^k); 0 si falla una; anulada = 1.00",
            "odds_x100_range": [MIN_ODDS_X100, MAX_ODDS_X100],
            "max_total_odds_x100": MAX_TOTAL_ODDS_X100,
            "void": "seleccion de partido anulado o sin resultado 72 h despues del inicio cuenta 1.00; todas anuladas: se devuelve",
            "odds_source": "mediana baja por resultado de las casas de la region eu de The Odds API",
        },
    )

    allow_combo = False

    def parse_params(self, params: dict[str, Any]) -> SlipParams:
        parsed = SlipParams.model_validate(params)
        if not self.allow_combo and any(leg.market == "combo" for leg in parsed.legs):
            raise ValueError("esta version del boleto no admite ganador + goles del mismo partido")
        return parsed

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        raise NotImplementedError("el resultado lo publica el proveedor deportivo, no el casino")

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        if not isinstance(params, SlipParams):
            raise TypeError("parametros de otro juego")
        result = SlipResult.model_validate(raw)
        if [r.event_id for r in result.legs] != [leg.event_id for leg in params.legs]:
            raise ValueError("el resultado no corresponde a las selecciones del boleto")
        outcomes = [
            "void" if r.void else leg_outcome(leg, r.home_score or 0, r.away_score or 0)
            for leg, r in zip(params.legs, result.legs, strict=True)
        ]
        if all(o == "void" for o in outcomes):
            raise ValueError("un boleto con todas sus selecciones anuladas se reembolsa, no se liquida")
        return Evaluation(
            outcome="lose" if "lost" in outcomes else "win",
            details={"legs": outcomes, "total_odds_x100": params.total_odds_x100},
        )

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        if not isinstance(params, SlipParams):
            raise TypeError("parametros de otro juego")
        return slip_payout(bet, params, list(evaluation.details["legs"]))

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        raise NotImplementedError("las probabilidades de un partido real no son exactas ni las fija el casino")

    def public_info(self) -> dict[str, Any]:
        return {
            "min_stake": MIN_STAKE,
            "max_stake": MAX_STAKE,
            "max_legs": MAX_LEGS,
            "max_total_odds": MAX_TOTAL_ODDS_X100 / 100,
            "odds_range": [MIN_ODDS_X100 / 100, MAX_ODDS_X100 / 100],
            "close_before_kickoff_seconds": 120,
            "void_after_hours": 72,
        }


class FootballSlipGameV11(FootballSlipGame):
    """1.1.0: además de 1X2 y goles, la combinación ganador + goles del MISMO partido como una sola selección."""

    allow_combo = True

    spec = GameSpec(
        game_id=GAME_ID,
        name="Boleto de fútbol",
        game_version="1.1.0",
        variant_id=VARIANT_ID,
        rules_version="1.1.0",
        paytable_version="1.1.0",
        min_bet=MIN_STAKE,
        max_bet=MAX_STAKE,
        instant=False,
        status=GameStatus.AVAILABLE,
        description=(
            "Sencilla o parlay de 1 a 8 partidos reales: 1X2, más/menos goles o ganador + goles del mismo partido; "
            "cuotas fijas al comprar."
        ),
        math={
            "markets": ["h2h_90min", "totals_x.5_goles", "combo_h2h_y_totals_mismo_partido"],
            "legs": [1, MAX_LEGS],
            "one_leg_per_event": True,
            "combo_price": (
                "floor(100 / (P_conjunta * (1 + margen))); P_conjunta con goles de cada equipo ~ Poisson independientes "
                "(media de la linea de goles, reparto que reproduce el 1X2); margen = max(margen 1X2, margen goles, 4 %) "
                "+ 3 %, tope 20 %; nunca mayor que cuota_1X2 * cuota_goles ni que 50.00"
            ),
            "payout": "floor(stake * prod(odds_x100 acertadas) / 100^k); 0 si falla una; anulada = 1.00",
            "odds_x100_range": [MIN_ODDS_X100, MAX_ODDS_X100],
            "max_total_odds_x100": MAX_TOTAL_ODDS_X100,
            "void": "seleccion de partido anulado o sin resultado 72 h despues del inicio cuenta 1.00; todas anuladas: se devuelve",
            "odds_source": "mediana baja por resultado de las casas de la region eu de The Odds API",
        },
    )
