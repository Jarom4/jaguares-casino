"""BACCARAT PUNTO BANCO (variante `punto_banco_8`, versión 1.0.0). Módulo PURO: no conoce billetera, ledger, auditoría ni
base de datos.

Reglas
------
* 8 barajas de 52 cartas (416), sin comodines. Cada ronda usa una baraja COMPLETA recién barajada con el CSPRNG de H3
  (equivale a una barajadora continua: no se pueden contar cartas entre rondas).
* As = 1; 2..9 = su número; 10, J, Q y K = 0. La mano vale el último dígito de la suma.
* Reparto: Player, Banker, Player, Banker; después, si corresponde, la tercera carta de Player y luego la de Banker.
* NATURAL: si Player o Banker suman 8 o 9 con dos cartas, nadie pide.
* Player: con 0-5 pide; con 6-7 se planta.
* Banker, si Player NO pidió: con 0-5 pide; con 6-7 se planta.
* Banker, si Player pidió (tercera carta de valor t): 0-2 pide siempre; 3 pide salvo t = 8; 4 pide con t de 2 a 7;
  5 pide con t de 4 a 7; 6 pide con t = 6 o 7; 7 se planta.
* Gana la mano de mayor valor; si son iguales, EMPATE.
* El jugador no toma ninguna decisión sobre las cartas: solo elige sus apuestas antes del reparto.

Apuestas y pagos (A = importe de la selección; pago BRUTO, incluye la apuesta devuelta)
    player  gana: 2A      |  en empate: A (devuelta)  |  si gana Banker: 0
    banker  gana: 39A/20  (1:1 menos 5 % de comisión sobre la ganancia)  |  en empate: A  |  si gana Player: 0
    tie     gana: 9A (8:1)                                              |  en otro caso: 0
Cada selección: de 100 a 5.000 créditos y MÚLTIPLO DE 20, así 39A/20 es siempre un entero exacto (sin redondeos).
"""

from fractions import Fraction
from functools import lru_cache
from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from app.modules.game_engine.contract import Evaluation, Game, GameSpec, GameStatus, OutcomeProbability
from app.modules.game_engine.rng import SecureRng

GAME_ID = "baccarat"
VARIANT_ID = "punto_banco_8"
DECKS = 8
SHOE_SIZE = 52 * DECKS  # 416
SELECTIONS = ("player", "banker", "tie")
MIN_SELECTION, MAX_SELECTION, BET_STEP = 100, 5_000, 20
MAX_TOTAL = MAX_SELECTION * len(SELECTIONS)
RANK_CHARS = "A23456789TJQK"
SUIT_CHARS = "CDHS"


def card_code(card: int) -> str:
    return RANK_CHARS[card % 13] + SUIT_CHARS[card // 13]


def card_value(card: int) -> int:
    rank = card % 13 + 1
    return rank if rank <= 9 else 0


def hand_total(cards: list[int]) -> int:
    return sum(card_value(c) for c in cards) % 10


def banker_draws(banker_total: int, player_third: int | None) -> bool:
    """Tabla completa de la tercera carta de Banker (sin naturales). `player_third` = valor, o None si Player se plantó."""
    if player_third is None:
        return banker_total <= 5
    if banker_total <= 2:
        return True
    if banker_total == 3:
        return player_third != 8
    if banker_total == 4:
        return 2 <= player_third <= 7
    if banker_total == 5:
        return 4 <= player_third <= 7
    if banker_total == 6:
        return player_third in (6, 7)
    return False


def play(cards: list[int]) -> dict[str, Any]:
    """Juega un cupón completo a partir de las cartas en ORDEN de salida. Pura y determinista."""
    stream = iter(cards)
    player, banker = [next(stream)], [next(stream)]
    player.append(next(stream))
    banker.append(next(stream))
    natural = hand_total(player) >= 8 or hand_total(banker) >= 8
    if not natural:
        third: int | None = None
        if hand_total(player) <= 5:
            card = next(stream)
            player.append(card)
            third = card_value(card)
        if banker_draws(hand_total(banker), third):
            banker.append(next(stream))
    p, b = hand_total(player), hand_total(banker)
    winner = "player" if p > b else "banker" if b > p else "tie"
    return {
        "player": player,
        "banker": banker,
        "player_total": p,
        "banker_total": b,
        "natural": natural,
        "winner": winner,
    }


def selection_return(selection: str, amount: int, winner: str) -> int:
    """Pago BRUTO de una selección (aritmética entera exacta: los importes son múltiplos de 20)."""
    if selection == "tie":
        return amount * 9 if winner == "tie" else 0
    if winner == "tie":
        return amount
    if selection != winner:
        return 0
    if selection == "player":
        return amount * 2
    return amount * 39 // 20


class BaccaratParams(BaseModel):
    """`bets` = {player|banker|tie: importe}. Estricta: sin campos extra ni selecciones inventadas."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    bets: dict[str, int]

    @field_validator("bets")
    @classmethod
    def _valid(cls, v: dict[str, int]) -> dict[str, int]:
        if not v:
            raise ValueError("se necesita al menos una apuesta")
        for key, amount in v.items():
            if key not in SELECTIONS:
                raise ValueError("seleccion de baccarat desconocida")
            if not MIN_SELECTION <= amount <= MAX_SELECTION:
                raise ValueError("cada apuesta admite de 100 a 5000 creditos")
            if amount % BET_STEP:
                raise ValueError("las apuestas deben ser multiplos de 20")
        return {k: v[k] for k in SELECTIONS if k in v}

    @property
    def total(self) -> int:
        return sum(self.bets.values())


# ---------------------------------------------------------------------------------------------- distribución exacta
VALUE_COUNTS = tuple(128 if v == 0 else 32 for v in range(10))  # 8 barajas: 128 cartas de valor 0; 32 de cada 1..9
Category = tuple[int, int, bool, int, int]  # (total Player, total Banker, natural, cartas Player, cartas Banker)


def _representative(value: int) -> int:
    return 9 if value == 0 else value - 1  # índice de carta (tréboles): 10 para el valor 0


@lru_cache(maxsize=1)
def value_distribution() -> dict[Category, tuple[int, tuple[int, ...]]]:
    """Enumeración EXACTA sin reposición de las 10^6 secuencias de valores de 6 cartas (las no usadas se suman y no
    alteran la probabilidad). Devuelve categoría -> (peso entero, una secuencia representativa de valores)."""
    out: dict[Category, tuple[int, tuple[int, ...]]] = {}
    counts = list(VALUE_COUNTS)

    def walk(prefix: list[int], weight: int) -> None:
        if len(prefix) == 6:
            r = play([_representative(v) for v in prefix])
            key = (r["player_total"], r["banker_total"], r["natural"], len(r["player"]), len(r["banker"]))
            found = out.get(key)
            out[key] = (weight + (found[0] if found else 0), found[1] if found else tuple(prefix))
            return
        for v in range(10):
            n = counts[v]
            counts[v] -= 1
            prefix.append(v)
            walk(prefix, weight * n)
            prefix.pop()
            counts[v] += 1

    walk([], 1)
    return out


def total_weight() -> int:
    result = 1
    for i in range(6):
        result *= SHOE_SIZE - i
    return result


class BaccaratGame(Game):
    def __init__(self) -> None:
        self.spec = GameSpec(
            game_id=GAME_ID,
            name="Baccarat",
            game_version="1.0.0",
            variant_id=VARIANT_ID,
            rules_version="1.0.0",
            paytable_version="1.0.0",
            min_bet=MIN_SELECTION,
            max_bet=MAX_TOTAL,
            instant=True,
            status=GameStatus.AVAILABLE,
            description="Baccarat Punto Banco con 8 barajas: apuesta a Player, Banker (comisión 5 %) o Tie (8:1).",
            math={
                "decks": DECKS,
                "shoe": SHOE_SIZE,
                "fresh_shoe_each_round": True,
                "values": "A=1; 2-9; 10/J/Q/K=0; ultimo digito",
                "player_rule": "pide con 0-5, se planta con 6-7; natural 8-9",
                "banker_rule": "tabla Punto Banco completa",
                "net_odds": {"player": "1:1", "banker": "19:20 (comision 5 %)", "tie": "8:1"},
                "tie_returns_player_and_banker": True,
                "min_selection": MIN_SELECTION,
                "max_selection": MAX_SELECTION,
                "bet_step": BET_STEP,
                "rounding": "ninguno: importes multiplos de 20",
            },
        )

    # ------------------------------------------------------------------------------------------ contrato
    def parse_params(self, params: dict[str, Any]) -> BaseModel:
        return BaccaratParams(**params)

    def validate_stake(self, bet: int, params: BaseModel) -> None:
        if not isinstance(params, BaccaratParams) or bet != params.total:
            raise ValueError("el importe total debe ser exactamente la suma de las apuestas")

    def draw(self, params: BaseModel, rng: SecureRng) -> dict[str, Any]:
        """Único paso aleatorio: barajar las 416 cartas (Fisher–Yates sin sesgo) y repartir en orden. Las apuestas y el
        jugador NO intervienen. Solo se guardan las cartas realmente repartidas."""
        shoe = [c % 52 for c in range(SHOE_SIZE)]
        rng.shuffle(shoe)
        result = play(shoe)
        return {"player": result["player"], "banker": result["banker"]}

    @staticmethod
    def _result(raw: dict[str, Any]) -> dict[str, Any]:
        """Reconstruye y VALIDA el cupón a partir de las cartas guardadas (deben ser exactamente las que piden las reglas)."""
        player, banker = raw.get("player"), raw.get("banker")
        if not isinstance(player, list) or not isinstance(banker, list):
            raise ValueError("resultado de baccarat invalido")
        if not (2 <= len(player) <= 3 and 2 <= len(banker) <= 3) or any(
            isinstance(c, bool) or not isinstance(c, int) or not 0 <= c < 52 for c in [*player, *banker]
        ):
            raise ValueError("resultado de baccarat invalido")
        order = [player[0], banker[0], player[1], banker[1], *player[2:], *banker[2:]]
        try:
            result = play(order)
        except StopIteration as exc:
            raise ValueError("resultado de baccarat invalido") from exc
        if result["player"] != player or result["banker"] != banker:
            raise ValueError("resultado de baccarat invalido: las terceras cartas no siguen las reglas")
        return result

    def evaluate(self, params: BaseModel, raw: dict[str, Any]) -> Evaluation:
        if not isinstance(params, BaccaratParams):
            raise TypeError("parametros de otro juego")
        r = self._result(raw)
        returns = {k: selection_return(k, a, r["winner"]) for k, a in params.bets.items()}
        gross, total = sum(returns.values()), params.total
        return Evaluation(
            outcome="win" if gross > total else "push" if gross == total else "lose",
            details={
                "winner": r["winner"],
                "player_total": r["player_total"],
                "banker_total": r["banker_total"],
                "natural": r["natural"],
                "returns": returns,
                "total_bet": total,
            },
        )

    def payout(self, bet: int, params: BaseModel, evaluation: Evaluation) -> int:
        if not isinstance(params, BaccaratParams) or bet != params.total:
            raise TypeError("apuesta incoherente con sus parametros")
        winner = evaluation.details["winner"]
        if winner not in SELECTIONS:
            raise ValueError("ganador invalido")
        return sum(selection_return(k, a, winner) for k, a in params.bets.items())

    def outcomes(self, params: BaseModel) -> list[OutcomeProbability]:
        total = total_weight()
        out = []
        for weight, values in value_distribution().values():
            r = play([_representative(v) for v in values])
            out.append(
                OutcomeProbability(
                    raw={"player": r["player"], "banker": r["banker"]}, probability=Fraction(weight, total)
                )
            )
        return out

    def public_view(self, raw: dict[str, Any], evaluation: Evaluation) -> dict[str, Any]:
        r = self._result(raw)
        return {
            "player": [card_code(c) for c in r["player"]],
            "banker": [card_code(c) for c in r["banker"]],
            "player_total": r["player_total"],
            "banker_total": r["banker_total"],
            "natural": r["natural"],
            "winner": r["winner"],
            "returns": evaluation.details["returns"],
            "outcome": evaluation.outcome,
        }

    def public_info(self) -> dict[str, Any]:
        return {
            "decks": DECKS,
            "min_selection": MIN_SELECTION,
            "max_selection": MAX_SELECTION,
            "bet_step": BET_STEP,
            "commission": "5%",
            "pays": {"player": "1:1", "banker": "0.95:1", "tie": "8:1"},
        }
