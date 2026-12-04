"""Juegos del casino. Los SEIS definitivos: Dados, Blackjack, Ruleta, Baccarat, Póker y Crash.

Los juegos retirados (Fase 1) siguen registrados DESACTIVADOS: el motor rechaza apostar en ellos y su única función es
mostrar y verificar las rondas que ya existen."""

from app.modules.game_engine.contract import Game, GameStatus
from app.modules.game_engine.registry import GameRegistry
from app.modules.games.baccarat.game import BaccaratGame
from app.modules.games.blackjack.game import BlackjackGame, ValueSplitBlackjackGame
from app.modules.games.casino_holdem.game import CasinoHoldemGame
from app.modules.games.crash.game import CrashGame
from app.modules.games.dice.game import DiceGame
from app.modules.games.futbol.boleto import FootballSlipGame, FootballSlipGameV11
from app.modules.games.futbol.game import FootballGame
from app.modules.games.mines.game import MinesGame
from app.modules.games.plinko.game import PlinkoGame
from app.modules.games.roulette.game import RouletteGame
from app.modules.games.slots.game import SlotsGame
from app.modules.history.specs import retired_tables

RETIRED_GAME_IDS = ("slots", "plinko", "mines", "poker", "poker_mesas")


def _retired(game: Game) -> Game:
    """Misma especificación (misma huella: el estado no forma parte de ella), pero desactivada."""
    game.spec = game.spec.model_copy(update={"status": GameStatus.DISABLED})
    return game


def register_builtin_games(registry: GameRegistry) -> None:
    registry.register(DiceGame())
    registry.register(BlackjackGame(status=GameStatus.DISABLED))  # H5: solo historial y verificación
    registry.register(ValueSplitBlackjackGame())  # H7: la variante que se juega
    registry.register(RouletteGame())
    registry.register(BaccaratGame())
    registry.register(CasinoHoldemGame())  # Póker: individual contra la casa
    registry.register(CrashGame())
    registry.register(FootballGame())  # Fase 2: apuestas deportivas (rondas del servicio deportivo)
    registry.register(FootballSlipGame())  # boletos de fútbol: sencilla o parlay, 1X2 y más/menos goles
    registry.register(FootballSlipGameV11())  # 1.1.0: + ganador y goles del mismo partido (combo)
    # ---- retirados: solo historial y verificación ----
    registry.register(_retired(SlotsGame()))
    registry.register(_retired(PlinkoGame()))
    registry.register(_retired(MinesGame()))
    for table in retired_tables():
        registry.register(table)
