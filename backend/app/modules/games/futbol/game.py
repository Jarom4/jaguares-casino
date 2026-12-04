"""FÃšTBOL 1X2 (Fase 2): apuesta simple a local, empate o visitante en un partido REAL. MÃ³dulo PURO.

Variante `partido_1x2` (reglas 1.0.0, pagos 1.0.0) â€” INMUTABLE una vez publicada.

  * El resultado NO lo genera el casino: lo publica el proveedor de datos (The Odds API) y lo guarda el servicio
    `sports-sync` con su propio rol de base de datos. Este juego nunca consume azar (`draw` no existe).
  * Mercado de 90 minutos con el marcador final que reporta el proveedor: gana local, empate o gana visitante.
  * La cuota se FIJA al comprar el boleto (la Ãºltima publicada para el partido). Pago bruto = apuesta Ã— cuota, en
    crÃ©ditos enteros y redondeado hacia abajo; si la selecciÃ³n no acierta, 0.
  * Apuesta de 10 a 5 000 crÃ©ditos. Cuotas aceptadas entre 1.01 y 50.00.
  * Un partido anulado, o sin resultado 72 horas despuÃ©s de su inicio, devuelve la apuesta.
  * No hay ventaja fija de la casa: el margen es el de las casas de apuestas reales que forman la cuota (mediana).
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.modules.game_engine.contract import Evaluation, Game, GameSpec, GameStatus, OutcomeProbability
from app.modules.game_engine.rng import SecureRng

GAME_ID = "futbol_1x2"
VARIANT_ID = "partido_1x2"
MIN_STAKE = 10
MAX_STAKE = 5_000
MIN_ODDS_X100 = 101
MAX_ODDS_X100 = 5_000
SELECTIONS = ("home", "draw", "away")
EVENT_ID_PATTERN = r"^[A-Za-z0-9_-]{8,64}$"


class TicketParams(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    event_id: str = Field(pattern=EVENT_ID_PATTERN)
    selection: Literal["home", "draw", "away"]
    odds_id: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    odds_x100: int = Field(ge=MIN_ODDS_X100, le=MAX_ODDS_X100)


class FinalScore(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid", strict=True)

    event_id: str = Field(pattern=EVENT_ID_PATTERN)
    home_score: int = Field(ge=0, le=99)
    away_score: int = Field(ge=0, le=99)


def outcome_of(home: int, away: int) -> str:
    return "home" if home > away else "away" if home < away else "draw"


def gross_payout(stake: int, odds_x100: int, won: bool) -> int:
    """Pago bruto entero: apuesta Ã— cuota redondeado hacia abajo (la base de datos hace la misma cuenta)."""
    return stake * odds_x100 // 100 if won else 0


class FootballGame(Game):
    """Las rondas las lleva el servicio deportivo (`managed`): los endpoints genÃ©ricos del motor no pueden usarlas y la
    recuperaciÃ³n automÃ¡tica nunca las reembolsa (el reembolso solo procede si el partido se anula o vence)."""

    managed = True
    external_result = True

    spec = GameSpec(
        game_id=GAME_ID,
        name="FÃºtbol 1X2",
        game_version="1.0.0",
        variant_id=VARIANT_ID,
        rules_version="1.0.0",
        paytable_version="1.0.0",
        min_bet=MIN_STAKE,
        max_bet=MAX_STAKE,
        instant=False,
        status=GameStatus.AVAILABLE,
        description="Local, empate o visitante en partidos reales; cuota fija al comprar el boleto.",
        math={
            "market": "h2h_90min",
            "payout": "floor(stake * odds_x100 / 100) si acierta, 0 si no",
            "odds_x100_range": [MIN_ODDS_X100, MAX_ODDS_X100],
            "void": "partido anulado o sin resultado 72 h despuÃ©s del inicio: se devuelve la apuesta",
            "odds_source": "mediana por resultado de las casas de la regiÃ³n eu de The Odds API",
        },
    )

    def parse_params(self, params: dict[str, Any]) -> TicketParams:
        return TicketParams.model_validate(params)

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        raise NotImplementedError("el resultado lo publica el proveedor deportivo, no el casino")

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        if not isinstance(params, TicketParams):
            raise TypeError("parametros de otro juego")
        score = FinalScore.model_validate(raw)
        if score.event_id != params.event_id:
            raise ValueError("el resultado es de otro partido")
        result = outcome_of(score.home_score, score.away_score)
        return Evaluation(
            outcome="win" if result == params.selection else "lose",
            details={"result": result, "selection": params.selection, "odds_x100": params.odds_x100},
        )

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        if not isinstance(params, TicketParams):
            raise TypeError("parametros de otro juego")
        return gross_payout(bet, params.odds_x100, evaluation.outcome == "win")

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        raise NotImplementedError("las probabilidades de un partido real no son exactas ni las fija el casino")

    def public_info(self) -> dict[str, Any]:
        return {
            "min_stake": MIN_STAKE,
            "max_stake": MAX_STAKE,
            "odds_range": [MIN_ODDS_X100 / 100, MAX_ODDS_X100 / 100],
            "close_before_kickoff_seconds": 120,
            "void_after_hours": 72,
        }
