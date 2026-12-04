"""PÓKER contra la casa (Casino Hold'em). Una persona contra el sistema: sin bots y sin otros jugadores. El crupier no
decide nada: sigue una regla fija. Módulo PURO (sin base de datos, billetera ni azar propio).

Variante `holdem_casa` (reglas 1.0.0, pagos 1.0.0) — INMUTABLE una vez publicada.

  * Una baraja de 52 cartas, barajada por completo en cada partida.
  * Apuesta inicial (ANTE) de 100 a 5000. Se reparten 2 cartas al jugador, 2 al crupier (OCULTAS) y las 3 del FLOP.
  * Una sola decisión: RETIRARSE (FOLD, se pierde el ante) o IGUALAR (CALL, apuesta adicional de 2 × ante).
  * Al igualar se muestran turn y river. Cada uno forma su mejor mano de 5 cartas con sus 2 y las 5 comunes.
  * El crupier CALIFICA con pareja de 4 o mejor.
  * El ante que gana paga según la mano DEL JUGADOR: escalera real 100:1, escalera de color 20:1, póker 10:1,
    full house 3:1, color 2:1, escalera o menos 1:1.
  * Crupier no califica: el ante paga según la tabla y la apuesta de igualar se devuelve.
  * Crupier califica y gana el jugador: el ante paga según la tabla y la de igualar paga 1:1.
    Empate: se devuelven las dos. Gana el crupier: se pierden las dos.
  * Sin apuestas laterales, sin comisión y sin progresivo. Todo es aritmética entera.
  * Abandono: una partida inactiva se juega como RETIRADA (nunca arriesga créditos que el jugador no decidió arriesgar).
  * Para repartir hace falta saldo para el ante y para poder igualar (3 × ante).

El valor esperado exacto con la estrategia óptima se calcula con un programa independiente (`tools/casino_holdem_ev`);
ver `docs/33`.
"""

from typing import Any

from pydantic import BaseModel, ConfigDict

from app.modules.game_engine.contract import Evaluation, GameSpec, GameStatus, InteractiveGame, InteractiveState
from app.modules.game_engine.rng import SecureRng
from app.modules.games.poker.evaluator import (
    FLUSH,
    FULL,
    PAIR,
    QUADS,
    ROYAL_RANK,
    STRAIGHT_FLUSH,
    best,
    card_code,
    hand_name,
)

GAME_ID = "casino_holdem"
VARIANT_ID = "holdem_casa"
CALL = "CALL"
FOLD = "FOLD"
ACTIONS = (CALL, FOLD)
CALL_FACTOR = 2  # igualar cuesta 2 × ante
MIN_ANTE = 100
MAX_ANTE = 5_000
QUALIFYING_PAIR = 2  # índice del rango «4» en el evaluador (0 = «2»)

# pago NETO del ante (X a 1) según la mano del jugador
ANTE_ODDS: dict[str, int] = {
    "escalera real": 100,
    "escalera de color": 20,
    "póker": 10,
    "full house": 3,
    "color": 2,
    "escalera o menos": 1,
}


def ante_odds(score: tuple[int, ...]) -> int:
    if score[0] == STRAIGHT_FLUSH:
        return ANTE_ODDS["escalera real" if score[1] == ROYAL_RANK else "escalera de color"]
    if score[0] == QUADS:
        return ANTE_ODDS["póker"]
    if score[0] == FULL:
        return ANTE_ODDS["full house"]
    if score[0] == FLUSH:
        return ANTE_ODDS["color"]
    return ANTE_ODDS["escalera o menos"]


def dealer_qualifies(score: tuple[int, ...]) -> bool:
    return score[0] > PAIR or (score[0] == PAIR and score[1] >= QUALIFYING_PAIR)


def settle(player: tuple[int, ...], dealer: tuple[int, ...], ante: int) -> tuple[str, int, int]:
    """(desenlace, lo que devuelve el ante, lo que devuelve la apuesta de igualar) cuando el jugador IGUALÓ."""
    call = CALL_FACTOR * ante
    won_ante = ante * (1 + ante_odds(player))
    if not dealer_qualifies(dealer):
        return "dealer_not_qualified", won_ante, call
    if player > dealer:
        return "win", won_ante, 2 * call
    if player == dealer:
        return "tie", ante, call
    return "lose", 0, 0


class CasinoHoldemParams(BaseModel):
    """Sin parámetros de apuesta: el jugador envía el ante y, después, su única decisión."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class CasinoHoldemState(InteractiveState):
    def __init__(self, shoe: list[int], ante: int) -> None:
        if len(shoe) != 52 or len(set(shoe)) != 52:
            raise ValueError("baraja no valida")
        self.ante = ante
        self._player = shoe[0:2]
        self._dealer = shoe[2:4]
        self._board = shoe[4:9]
        self._decision: str | None = None

    @property
    def finished(self) -> bool:
        return self._decision is not None

    @property
    def legal_actions(self) -> list[str]:
        return [] if self.finished else list(ACTIONS)

    @property
    def actions(self) -> list[str]:
        return [] if self._decision is None else [self._decision]

    @property
    def wagers(self) -> list[tuple[str, int, int]]:
        return [("call", 0, CALL_FACTOR * self.ante)] if self._decision == CALL else []

    def apply(self, action: str) -> None:
        if self.finished or action not in ACTIONS:
            raise ValueError("accion no permitida")
        self._decision = action

    def total_wagered(self) -> int:
        return self.ante + sum(amount for _kind, _hand, amount in self.wagers)

    def _returns(self) -> tuple[str, int, int]:
        if self._decision == FOLD:
            return "fold", 0, 0
        player, dealer = best(self._player + self._board)[0], best(self._dealer + self._board)[0]
        return settle(player, dealer, self.ante)

    def gross_payout(self) -> int:
        if not self.finished:
            raise ValueError("la ronda no ha terminado")
        _outcome, ante_back, call_back = self._returns()
        return ante_back + call_back

    def transcript(self) -> dict[str, Any]:
        if not self.finished:
            raise ValueError("la ronda no ha terminado")
        outcome, ante_back, call_back = self._returns()
        called = self._decision == CALL
        board = self._board if called else self._board[:3]  # al retirarse, turn y river no se reparten
        player_score, player_cards = best(self._player + board)
        dealer_score, dealer_cards = best(self._dealer + board)
        return {
            "decision": self._decision,
            "player": [card_code(c) for c in self._player],
            "dealer": [card_code(c) for c in self._dealer],
            "board": [card_code(c) for c in board],
            "player_hand": hand_name(player_score),
            "dealer_hand": hand_name(dealer_score),
            "player_best": [card_code(c) for c in player_cards],
            "dealer_best": [card_code(c) for c in dealer_cards],
            "dealer_qualifies": dealer_qualifies(dealer_score) if called else None,
            "result": outcome,
            "ante": self.ante,
            "call": CALL_FACTOR * self.ante if called else 0,
            "ante_odds": ante_odds(player_score) if outcome in ("win", "dealer_not_qualified") else 0,
            "ante_return": ante_back,
            "call_return": call_back,
        }

    def evaluation_details(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {"decision": raw["decision"], "result": raw["result"], "player_hand": raw["player_hand"]}

    def abandon_action(self) -> str | None:
        return None if self.finished else FOLD

    def public_view(self) -> dict[str, Any]:
        """Antes de decidir: SOLO tus cartas y el flop. Ni las del crupier ni turn ni river salen del servidor."""
        if self.finished:
            return {**self.transcript(), "phase": "finished"}
        flop = self._board[:3]
        score, cards = best(self._player + flop)
        return {
            "phase": "player_turn",
            "player": [card_code(c) for c in self._player],
            "board": [card_code(c) for c in flop],
            "player_hand": hand_name(score),
            "player_best": [card_code(c) for c in cards],
            "dealer_cards": 2,
            "ante": self.ante,
            "call_cost": CALL_FACTOR * self.ante,
        }


class CasinoHoldemGame(InteractiveGame):
    def __init__(self, status: GameStatus = GameStatus.AVAILABLE) -> None:
        self.spec = GameSpec(
            game_id=GAME_ID,
            name="Póker",
            game_version="1.0.0",
            variant_id=VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=MIN_ANTE,
            max_bet=MAX_ANTE,
            instant=False,
            status=status,
            description="Casino Hold'em: tú contra la casa. Ves tus cartas y el flop, y decides si igualas o te retiras.",
            math={
                "decks": 1,
                "opponent": "la casa (reglas fijas; sin bots ni otros jugadores)",
                "call": "2 × ante",
                "dealer_qualifies": "pareja de 4 o mejor",
                "ante_odds": dict(ANTE_ODDS),
                "dealer_not_qualified": "el ante paga según la tabla; la apuesta de igualar se devuelve",
                "win": "el ante paga según la tabla; la apuesta de igualar paga 1:1",
                "tie": "se devuelven las dos apuestas",
                "lose": "se pierden las dos apuestas",
                "fold": "se pierde el ante",
                "abandon": "retirada",
                "side_bets": False,
                "rake": 0,
                "actions": list(ACTIONS),
                "rounding": "ninguno: todos los pagos son múltiplos enteros del ante",
            },
        )

    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return CasinoHoldemParams(**params)

    def required_balance(self, bet: int) -> int:
        return bet * (1 + CALL_FACTOR)

    def new_shoe(self, params: BaseModel, rng: SecureRng) -> list[int]:
        deck = list(range(52))
        rng.shuffle(deck)  # Fisher–Yates con el CSPRNG del motor (H3)
        return deck

    def replay(self, params: BaseModel, shoe: list[int], bet: int, actions: list[str]) -> InteractiveState:
        state = CasinoHoldemState(shoe, bet)
        for action in actions:
            state.apply(action)
        return state

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        """Historial: la transcripción completa de la partida terminada."""
        return {**raw, "outcome": evaluation.outcome}

    def public_info(self) -> dict[str, Any]:
        return {
            "ante_odds": dict(ANTE_ODDS),
            "dealer_qualifies": "pareja de 4 o mejor",
            "call_factor": CALL_FACTOR,
            "actions": list(ACTIONS),
        }
