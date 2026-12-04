"""BLACKJACK · implementación del contrato de juegos interactivos de H3. Las reglas completas están en `rules.py` y en
`docs/21` (H5) y `docs/24` (H7, división por valor). El motor guarda SOLO la lista de acciones; la baraja sale del flujo comprometido (D-06)."""

from typing import Any

from pydantic import BaseModel, ConfigDict

from app.modules.game_engine.contract import Evaluation, GameSpec, GameStatus, InteractiveGame, InteractiveState
from app.modules.game_engine.rng import SecureRng
from app.modules.games.blackjack.rules import (
    ACTIONS,
    DECKS,
    MAX_HANDS,
    RANK_SPLIT,
    SHOE_SIZE,
    VALUE_SPLIT,
    Table,
)

GAME_ID = "blackjack"
VARIANT_ID = RANK_SPLIT  # variante histórica (H5)
VALUE_VARIANT_ID = VALUE_SPLIT  # variante vigente (H7)


class BlackjackParams(BaseModel):
    """Blackjack no tiene parámetros de apuesta: el jugador solo envía el importe y, luego, decisiones."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class BlackjackState(InteractiveState):
    def __init__(self, table: Table) -> None:
        self._t = table

    @property
    def table(self) -> Table:
        return self._t

    @property
    def finished(self) -> bool:
        return self._t.finished

    @property
    def legal_actions(self) -> list[str]:
        return self._t.legal

    @property
    def actions(self) -> list[str]:
        return list(self._t.acts)

    @property
    def wagers(self) -> list[tuple[str, int, int]]:
        return list(self._t.extra)

    def apply(self, action: str) -> None:
        self._t.apply(action)

    def total_wagered(self) -> int:
        return self._t.total_wagered()

    def gross_payout(self) -> int:
        if not self._t.finished:
            raise ValueError("la ronda no ha terminado")
        return self._t.gross()

    def transcript(self) -> dict[str, Any]:
        return self._t.transcript()

    def evaluation_details(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {"hands": [h["outcome"] for h in raw["hands"]]}

    def abandon_action(self) -> str | None:
        return None if self.finished else "STAND"

    def public_view(self) -> dict[str, Any]:
        return self._t.public()


class BlackjackGame(InteractiveGame):
    """`bj6_s17`: la especificación de H5, INMUTABLE (su huella no cambia). La disponibilidad sí es mutable: desde H7 se
    registra desactivada (sin apuestas nuevas) para poder terminar, mostrar y verificar sus partidas."""

    variant = VARIANT_ID

    def __init__(self, status: GameStatus = GameStatus.AVAILABLE) -> None:
        self.spec = GameSpec(
            game_id=GAME_ID,
            name="Blackjack",
            game_version="1.0.0",
            variant_id=VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=100,
            max_bet=5000,
            instant=False,
            status=status,
            description="Blackjack contra el crupier: 6 barajas, el crupier se planta en todo 17, Blackjack paga 3:2.",
            math={
                "decks": DECKS,
                "shoe": SHOE_SIZE,
                "dealer": "S17 (se planta en todo 17, también suave)",
                "peek": "el crupier comprueba Blackjack con As o carta de valor 10",
                "blackjack_pays": "3:2",
                "win_pays": "1:1",
                "push": "devuelve la apuesta",
                "double": "dos primeras cartas, también tras dividir (no ases)",
                "split": "mismo rango, hasta 4 manos, ases: una carta y sin re-dividir",
                "surrender": False,
                "insurance": False,
                "bet_step": 2,
                "max_hands": MAX_HANDS,
                "actions": list(ACTIONS),
                "payout": "natural: 5*A/2; victoria: 2*A; empate: A; derrota: 0 (A = apuesta de la mano; doblada: 2A)",
                "rounding": "ninguno: las apuestas son pares y 5*A/2 es exacto",
            },
        )

    def validate_bet(self, bet: int) -> None:
        if bet % 2:
            raise ValueError("la apuesta debe ser una cantidad par")

    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return BlackjackParams(**params)

    def new_shoe(self, params: BaseModel, rng: SecureRng) -> list[int]:
        shoe = [c % 52 for c in range(SHOE_SIZE)]  # 6 barajas: cada carta 0..51 seis veces
        rng.shuffle(shoe)  # Fisher–Yates con el CSPRNG del motor (H3): uniforme sobre las permutaciones
        return shoe

    def replay(self, params: BaseModel, shoe: list[int], bet: int, actions: list[str]) -> InteractiveState:
        state = BlackjackState(Table(shoe=list(shoe), bet=bet, variant=self.variant))
        for action in actions:
            state.apply(action)
        return state

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        """Historial: la transcripción completa de la partida terminada (todas las cartas ya repartidas)."""
        return {**raw, "outcome": evaluation.outcome}

    def public_info(self) -> dict[str, Any]:
        return {
            "decks": DECKS,
            "dealer": "S17",
            "blackjack_pays": "3:2",
            "win_pays": "1:1",
            "max_hands": MAX_HANDS,
            "bet_step": 2,
            "actions": list(ACTIONS),
            "variant": self.variant,
        }


class ValueSplitBlackjackGame(BlackjackGame):
    """`bj6_s17_value_split` (H7): igual que `bj6_s17`, pero se dividen cartas del mismo VALOR."""

    variant = VALUE_VARIANT_ID

    def __init__(self, status: GameStatus = GameStatus.AVAILABLE) -> None:
        super().__init__(status)
        math = {
            **self.spec.math,
            "split": "mismo valor (10, J, Q y K entre sí), hasta 4 manos, ases: una carta y sin re-dividir",
        }
        self.spec = GameSpec(
            **{**self.spec.model_dump(), "variant_id": VALUE_VARIANT_ID, "rules_version": "2.0.0", "status": status,
               "description": "Blackjack contra el crupier: 6 barajas, S17, paga 3:2 y se dividen cartas del mismo valor.",
               "math": math}
        )  # fmt: skip

    def public_info(self) -> dict[str, Any]:
        return {**super().public_info(), "split": "value"}
