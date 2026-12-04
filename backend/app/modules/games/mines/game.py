"""MINES (juego `mines`, variante `campo_25`). Juego POR PASOS sobre el contrato interactivo de H3; módulo PURO.

Modelo: 25 casillas, m minas (1..24) elegidas al apostar. El único azar es una permutación uniforme de las 25 casillas
(Fisher–Yates con el generador del motor, derivado de la semilla comprometida): las minas son sus primeras m posiciones.
No depende de la apuesta, del jugador ni de las casillas que se vayan eligiendo: queda fijado antes de la primera.

Premio al cobrar tras k casillas seguras:  pago = ⌊apuesta · 99 · C(25,k) / (100 · C(25−m,k))⌋
C(25−m,k)/C(25,k) es la probabilidad de sobrevivir k elecciones, así que antes del redondeo el RTP es 99 % para
CUALQUIER estrategia de parada (docs/27). La partida termina sola al destapar todas las seguras o al alcanzar un
multiplicador de 1 000× o más (regla de parada, no un recorte: se paga la fórmula en ese k).

Acciones: `PICK:<casilla 0..24>` y `CASHOUT` (con al menos una segura). `ABANDON` solo la aplica el sistema a una partida
abandonada SIN ninguna casilla destapada (no se supo nada: se devuelve la apuesta).
"""

from fractions import Fraction
from functools import cache
from math import comb
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.modules.game_engine.contract import Evaluation, GameSpec, GameStatus, InteractiveGame, InteractiveState
from app.modules.game_engine.rng import SecureRng

GAME_ID = "mines"
VARIANT_ID = "campo_25"
TILES = 25
MIN_MINES, MAX_MINES = 1, 24
MIN_BET, MAX_BET = 100, 5_000
RTP = Fraction(99, 100)
AUTO_CASHOUT_MULTIPLIER = 1_000


def survive(mines: int, picks: int) -> Fraction:
    """Probabilidad de que las primeras `picks` casillas elegidas sean seguras."""
    return Fraction(comb(TILES - mines, picks), comb(TILES, picks))


def exact_multiplier(mines: int, picks: int) -> Fraction:
    if picks == 0:
        return Fraction(1)
    return RTP / survive(mines, picks)


def gross(bet: int, mines: int, picks: int) -> int:
    """Pago bruto entero (redondeo hacia abajo) tras `picks` seguras."""
    m = exact_multiplier(mines, picks)
    return bet * m.numerator // m.denominator


@cache
def last_pick(mines: int) -> int:
    """Máximo de seguras que se pueden destapar: todas las seguras, o la primera que llega a 1 000×."""
    for k in range(1, TILES - mines + 1):
        if exact_multiplier(mines, k) >= AUTO_CASHOUT_MULTIPLIER:
            return k
    return TILES - mines


def multiplier_x100(mines: int, picks: int) -> int:
    """Multiplicador que se MUESTRA (centésimas, hacia abajo). El pago usa la fracción exacta."""
    m = exact_multiplier(mines, picks)
    return 100 * m.numerator // m.denominator


def table(mines: int) -> list[dict[str, Any]]:
    out = []
    for k in range(1, last_pick(mines) + 1):
        p, mult = survive(mines, k), exact_multiplier(mines, k)
        var = mult * mult * p - RTP * RTP
        out.append(
            {
                "picks": k,
                "survive": str(p),
                "survive_percent": round(p.numerator * 100 / p.denominator, 6),
                "next_mine_percent": round(mines * 100 / (TILES - k + 1), 4),
                "multiplier": str(mult),
                "multiplier_x100": multiplier_x100(mines, k),
                "std_dev": round((var.numerator / var.denominator) ** 0.5, 3),
            }
        )
    return out


class MinesParams(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    mines: int = Field(ge=MIN_MINES, le=MAX_MINES)


class MinesState(InteractiveState):
    def __init__(self, bet: int, mines: int, layout: list[int]) -> None:
        self.bet = bet
        self.mine_count = mines
        self.mines = frozenset(layout[:mines])
        self.picks: list[int] = []
        self._log: list[str] = []
        self.status = "playing"  # playing | lost | cashed | abandoned

    @property
    def safe(self) -> int:
        return sum(1 for t in self.picks if t not in self.mines)

    @property
    def finished(self) -> bool:
        return self.status != "playing"

    @property
    def legal_actions(self) -> list[str]:
        if self.finished:
            return []
        moves = [f"PICK:{t}" for t in range(TILES) if t not in self.picks]
        return [*moves, "CASHOUT"] if self.safe else moves

    @property
    def actions(self) -> list[str]:
        return list(self._log)

    @property
    def wagers(self) -> list[tuple[str, int, int]]:
        return []

    def abandon_action(self) -> str | None:
        return None if self.finished else "CASHOUT" if self.safe else "ABANDON"

    def apply(self, action: str) -> None:
        if self.finished:
            raise ValueError("la partida ya termino")
        if action == "CASHOUT" and self.safe:
            self.status = "cashed"
        elif action == "ABANDON" and not self.picks:
            self.status = "abandoned"
        elif action.startswith("PICK:") and action in self.legal_actions:
            tile = int(action[5:])
            self.picks.append(tile)
            if tile in self.mines:
                self.status = "lost"
            elif self.safe >= last_pick(self.mine_count):
                self.status = "cashed"  # todas las seguras o 1 000×: se cobra solo
        else:
            raise ValueError("accion no permitida")
        self._log.append(action)

    def total_wagered(self) -> int:
        return self.bet

    def gross_payout(self) -> int:
        if not self.finished:
            raise ValueError("la partida no ha terminado")
        if self.status == "lost":
            return 0
        if self.status == "abandoned":
            return self.bet
        return gross(self.bet, self.mine_count, self.safe)

    def transcript(self) -> dict[str, Any]:
        """Resultado completo: SOLO existe cuando la partida terminó (entonces las minas ya se pueden mostrar)."""
        if not self.finished:
            raise ValueError("la partida no ha terminado")
        return {
            "mine_count": self.mine_count,
            "mines": sorted(self.mines),
            "picks": list(self.picks),
            "safe": self.safe,
            "status": self.status,
            "multiplier_x100": 0 if self.status == "lost" else multiplier_x100(self.mine_count, self.safe),
        }

    def evaluation_details(self, raw: dict[str, Any]) -> dict[str, Any]:
        return {"status": raw["status"], "safe": raw["safe"], "multiplier_x100": raw["multiplier_x100"]}

    def public_view(self) -> dict[str, Any]:
        """Durante la partida: solo lo ya destapado. NUNCA la posición de las minas."""
        if self.finished:
            return {**self.transcript(), "phase": "finished"}
        k = self.safe
        return {
            "phase": "playing",
            "mine_count": self.mine_count,
            "picks": list(self.picks),
            "safe": k,
            "multiplier_x100": multiplier_x100(self.mine_count, k),
            "next_multiplier_x100": multiplier_x100(self.mine_count, k + 1),
            "cashout_value": gross(self.bet, self.mine_count, k) if k else 0,
            "next_value": gross(self.bet, self.mine_count, k + 1),
            "next_mine_chance": [self.mine_count, TILES - k],
            "max_picks": last_pick(self.mine_count),
        }


class MinesGame(InteractiveGame):
    def __init__(self) -> None:
        self.spec = GameSpec(
            game_id=GAME_ID,
            name="Mines",
            game_version="1.0.0",
            variant_id=VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=MIN_BET,
            max_bet=MAX_BET,
            instant=False,
            status=GameStatus.AVAILABLE,
            description="Campo de 25 casillas con 1 a 24 minas: destapa y cobra antes de pisar una.",
            math={
                "tiles": TILES,
                "mines": [MIN_MINES, MAX_MINES],
                "layout": "minas = primeras m posiciones de una permutacion uniforme de las 25",
                "payout": "floor(bet * 99 * C(25,k) / (100 * C(25-m,k)))",
                "rtp_before_rounding": str(RTP),
                "auto_cashout_multiplier": AUTO_CASHOUT_MULTIPLIER,
            },
        )

    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return MinesParams(**params)

    def new_shoe(self, params: BaseModel, rng: SecureRng) -> list[int]:
        layout = list(range(TILES))
        rng.shuffle(layout)
        return layout

    def replay(self, params: BaseModel, shoe: list[int], bet: int, actions: list[str]) -> InteractiveState:
        if not isinstance(params, MinesParams):
            raise TypeError("parametros de otro juego")
        if sorted(shoe) != list(range(TILES)):
            raise ValueError("campo invalido")
        state = MinesState(bet, params.mines, shoe)
        for action in actions:
            state.apply(action)
        return state

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        return {**raw, "phase": "finished", "outcome": evaluation.outcome}

    def public_info(self) -> dict[str, Any]:
        return {
            "tiles": TILES,
            "min_mines": MIN_MINES,
            "max_mines": MAX_MINES,
            "rtp_percent": 99.0,
            "auto_cashout_multiplier": AUTO_CASHOUT_MULTIPLIER,
            "tables": {str(m): table(m) for m in range(MIN_MINES, MAX_MINES + 1)},
        }
