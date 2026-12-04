"""Especificaciones EXACTAS de las dos modalidades de póker retiradas (contra bots y entre personas). Siguen en el
registro, desactivadas, para que sus rondas antiguas conserven nombre y versión en el historial. Su huella no puede
cambiar: es la que quedó publicada en `game_versions`."""

from typing import Any

from pydantic import BaseModel

from app.modules.game_engine.contract import Evaluation, Game, GameSpec, GameStatus, OutcomeProbability
from app.modules.game_engine.rng import SecureRng

BOTS_GAME_ID = "poker"
BOTS_VARIANT_ID = "holdem_nl_bots"
TABLES_GAME_ID = "poker_mesas"
TABLES_VARIANT_ID = "holdem_nl_humanos"
HERO_SEAT = 0

# nivel -> (ciega pequeña, ciega grande, buy-in mínimo, buy-in máximo)
LEVELS: dict[str, tuple[int, int, int, int]] = {
    "10_20": (10, 20, 400, 2_000),
    "25_50": (25, 50, 1_000, 5_000),
    "50_100": (50, 100, 2_000, 5_000),
}

_DIFFICULTIES_1_0: dict[str, list[str]] = {
    "principiante": ["principiante", "principiante", "principiante", "conservador", "principiante"],
    "mixta": ["conservador", "equilibrado", "agresivo", "principiante", "equilibrado"],
    "exigente": ["equilibrado", "agresivo", "equilibrado", "conservador", "agresivo"],
    "conservadora": ["conservador"] * 5,
    "agresiva": ["agresivo"] * 5,
}
_DIFFICULTIES_1_1 = {
    **_DIFFICULTIES_1_0,
    "experta": ["estrategico", "agresivo", "estrategico", "equilibrado", "estrategico"],
}


class RetiredTable(Game):
    """Modalidad retirada: no admite apuestas, parámetros ni resultados nuevos."""

    managed = True

    def __init__(self, spec: GameSpec) -> None:
        self.spec = spec

    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        raise ValueError("juego retirado")

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        raise NotImplementedError("juego retirado")

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        raise NotImplementedError("juego retirado")

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        raise NotImplementedError("juego retirado")

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        raise NotImplementedError("juego retirado")

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        return {**raw, "outcome": evaluation.outcome}

    def public_info(self) -> dict[str, Any]:
        return {}


def _bots(game_version: str, difficulties: dict[str, list[str]]) -> RetiredTable:
    return RetiredTable(
        GameSpec(
            game_id=BOTS_GAME_ID,
            name="Póker",
            game_version=game_version,
            variant_id=BOTS_VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=400,
            max_bet=5_000,
            instant=False,
            status=GameStatus.DISABLED,
            description="Texas Hold'em No-Limit contra oponentes controlados por el sistema (sin comisión).",
            math={
                "variant": "texas_holdem_no_limit",
                "opponents": "bots del sistema (no hay otros jugadores humanos)",
                "rake": 0,
                "levels": {k: list(v) for k, v in LEVELS.items()},
                "difficulties": {k: list(v) for k, v in difficulties.items()},
                "max_players": 6,
                "bot_rebuy": "un bot sin fichas para la ciega grande vuelve a tener el buy-in de la mesa",
                "odd_chips": "primer ganador a la izquierda del botón",
            },
        )
    )


def retired_tables() -> list[RetiredTable]:
    humans = RetiredTable(
        GameSpec(
            game_id=TABLES_GAME_ID,
            name="Póker multijugador",
            game_version="1.0.0",
            variant_id=TABLES_VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=400,
            max_bet=5_000,
            instant=False,
            status=GameStatus.DISABLED,
            description="Texas Hold'em No-Limit entre personas en mesas compartidas (sin comisión ni bots).",
            math={
                "variant": "texas_holdem_no_limit",
                "opponents": "otros jugadores humanos",
                "rake": 0,
                "levels": {k: list(v) for k, v in LEVELS.items()},
                "min_players": 2,
                "max_players": 6,
                "odd_chips": "primer ganador a la izquierda del botón",
            },
        )
    )
    return [_bots("1.0.0", _DIFFICULTIES_1_0), _bots("1.1.0", _DIFFICULTIES_1_1), humans]
