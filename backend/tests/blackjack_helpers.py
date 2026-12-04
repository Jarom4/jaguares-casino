"""Ayudas de prueba de Blackjack. `ScriptedBlackjack` es un juego de PRUEBA (estado TEST_ONLY, nunca en producción) idéntico a
Blackjack salvo que la baraja es la indicada por la prueba: así se ejercitan con PostgreSQL real las rondas, reservas,
liquidaciones y fallos con manos concretas. Todo lo demás (semilla comprometida, acciones, billetera) es el motor real."""

from typing import Any

from pydantic import BaseModel

from app.modules.game_engine.contract import GameStatus
from app.modules.game_engine.rng import SecureRng
from app.modules.games.blackjack.game import BlackjackGame, ValueSplitBlackjackGame
from app.modules.games.blackjack.rules import RANK_CHARS, SUIT_CHARS

FILLER = "2C 3D 4H 5S 6C 7D 8H 9S TC JD QH KS AC " * 30


def cards(text: str) -> list[int]:
    return [RANK_CHARS.index(t[0]) + 13 * SUIT_CHARS.index(t[1]) for t in text.split()]


class ScriptedBlackjack(BlackjackGame):
    def __init__(self, deal: str) -> None:
        super().__init__()
        self.spec = self.spec.model_copy(update={"game_id": "test_blackjack", "status": GameStatus.TEST_ONLY})
        self.script = cards(deal) + cards(FILLER)

    def new_shoe(self, params: BaseModel, rng: SecureRng) -> list[int]:
        return list(self.script)

    def public_info(self) -> dict[str, Any]:
        return {}


class ScriptedValueSplit(ValueSplitBlackjackGame):
    """Como `ScriptedBlackjack`, con las reglas de la variante vigente (división por valor)."""

    def __init__(self, deal: str, status: GameStatus = GameStatus.TEST_ONLY) -> None:
        super().__init__()
        self.spec = self.spec.model_copy(update={"game_id": "test_blackjack", "status": status})
        self.script = cards(deal) + cards(FILLER)

    def new_shoe(self, params: BaseModel, rng: SecureRng) -> list[int]:
        return list(self.script)

    def public_info(self) -> dict[str, Any]:
        return {}
