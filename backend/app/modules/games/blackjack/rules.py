"""BLACKJACK · reglas y estado de una mano. Módulo PURO (sin base de datos, billetera, ledger ni auditoría).

Variante `bj6_s17` (reglas 1.0.0, pagos 1.0.0) — INMUTABLE una vez publicada; cualquier cambio es una versión nueva:

  * 6 barajas de 52 cartas = 312 cartas, sin comodines. 2–10 valen su número; J, Q, K valen 10; el As vale 1 u 11.
  * Reparto: jugador, crupier (visible), jugador, crupier (OCULTA). La carta oculta ya está repartida (no se «sortea» después).
  * Si la carta visible del crupier es As o vale 10, el crupier COMPRUEBA Blackjack (peek): si lo tiene, la ronda termina en
    ese momento (el jugador pierde salvo que también tenga Blackjack natural: empate). El jugador nunca dobla ni divide
    contra un Blackjack del crupier.
  * BLACKJACK NATURAL: As + carta de valor 10 en las DOS primeras cartas, SIN haber dividido. Paga 3:2. Un 21 de otro tipo
    (con 3+ cartas o tras dividir) es un 21 normal y paga 1:1; nunca 3:2.
  * Decisiones: PEDIR (HIT), PLANTARSE (STAND), DOBLAR (DOUBLE) y DIVIDIR (SPLIT). Sin rendición ni seguro.
      - DOBLAR: solo con exactamente dos cartas; apuesta adicional igual a la de esa mano; UNA carta más y la mano termina.
        Se permite doblar tras dividir parejas que no sean ases; NO tras dividir ases.
      - DIVIDIR: solo con dos cartas del MISMO RANGO (K–Q no es pareja; decisión de diseño documentada), apuesta adicional
        igual a la inicial. Hasta CUATRO manos; se puede volver a dividir (máx. 4 manos). Al dividir, se reparte una carta a
        la mano izquierda y luego a la derecha. Ases: cada mano recibe UNA sola carta y se planta; no se vuelve a dividir
        ases ni se dobla en ellos.
      - Una mano que llega a 21 se planta automáticamente; una mano que pasa de 21 se pierde («bust»).
  * El crupier juega solo si hay al menos una mano sin pasarse; pide hasta tener 17 o más y SE PLANTA EN TODO 17, también en
    17 «suave» (S17). Si todas las manos se pasaron, el crupier muestra su carta oculta y no pide.
  * Pagos (apuesta de la mano = A; las apuestas son CANTIDADES PARES para que 3:2 sea exacto):
      Blackjack natural: devuelve A + 1,5·A = 5A/2   |   Victoria: 2A   |   Empate: A   |   Derrota o «bust»: 0
    Una mano doblada tiene apuesta 2A (la inicial más la adicional). Empate del jugador y crupier con Blackjack: A.
  * Todo es aritmética entera. El orden de las cartas lo decide el servidor al barajar con el CSPRNG de H3; el jugador solo
    envía decisiones.

Variante `bj6_s17_value_split` (H7, reglas 2.0.0) — la que se juega desde H7. Es IDÉNTICA salvo la división:
  * DIVIDIR: dos cartas del MISMO VALOR de Blackjack, aunque tengan distinto rango: 10, J, Q y K (todas valen 10) se
    dividen entre sí; 2..9 solo con otra del mismo número; As con As. Todo lo demás (4 manos, ases, doblar tras dividir,
    pagos, S17, baraja) no cambia.
`bj6_s17` se conserva tal cual para las partidas ya jugadas (o abiertas) con ella; no admite apuestas nuevas.
"""

from dataclasses import dataclass, field
from typing import Any

DECKS = 6
SHOE_SIZE = 52 * DECKS  # 312
MAX_HANDS = 4
RANK_CHARS = "A23456789TJQK"
SUIT_CHARS = "CDHS"  # tréboles, diamantes, corazones, picas
ACTIONS = ("HIT", "STAND", "DOUBLE", "SPLIT")
RANK_SPLIT = "bj6_s17"  # H5: dividir solo el mismo rango
VALUE_SPLIT = "bj6_s17_value_split"  # H7: dividir el mismo valor (10, J, Q, K entre sí)
VARIANTS = (RANK_SPLIT, VALUE_SPLIT)


def rank_of(card: int) -> int:
    """1 = As … 13 = K."""
    return card % 13 + 1


def card_code(card: int) -> str:
    """Código legible de dos caracteres: rango (A,2..9,T,J,Q,K) + palo (C,D,H,S)."""
    return RANK_CHARS[card % 13] + SUIT_CHARS[card // 13]


def card_points(card: int) -> int:
    return min(rank_of(card), 10)


def splittable(first: int, second: int, variant: str) -> bool:
    """¿Forman estas dos cartas una pareja divisible en la variante? (el As vale 1 aquí: solo empareja con otro As)."""
    if variant == VALUE_SPLIT:
        return card_points(first) == card_points(second)
    if variant == RANK_SPLIT:
        return rank_of(first) == rank_of(second)
    raise ValueError("variante de blackjack desconocida")


def hand_value(cards: list[int]) -> tuple[int, bool]:
    """(mejor total, es suave). El As cuenta 11 si con ello no se pasa de 21."""
    total = sum(card_points(c) for c in cards)
    if any(rank_of(c) == 1 for c in cards) and total + 10 <= 21:
        return total + 10, True
    return total, False


def is_natural(cards: list[int]) -> bool:
    return len(cards) == 2 and hand_value(cards)[0] == 21


@dataclass
class Hand:
    cards: list[int]
    from_split: bool = False
    aces_split: bool = False  # nació de dividir ases: una sola carta y se planta
    doubled: bool = False
    done: bool = False
    natural: bool = False
    outcome: str = ""
    payout: int = 0

    @property
    def total(self) -> int:
        return hand_value(self.cards)[0]

    @property
    def soft(self) -> bool:
        return hand_value(self.cards)[1]

    @property
    def bust(self) -> bool:
        return hand_value(self.cards)[0] > 21


@dataclass
class Table:
    """Una ronda completa reconstruida desde la baraja y las acciones. Determinista y sin estado oculto."""

    shoe: list[int]
    bet: int
    variant: str = RANK_SPLIT  # la variante fija la regla de división; nunca cambia durante la ronda
    pos: int = 0
    hands: list[Hand] = field(default_factory=list)
    dealer: list[int] = field(default_factory=list)
    acts: list[str] = field(default_factory=list)
    extra: list[tuple[str, int, int]] = field(default_factory=list)
    active: int = 0
    over: bool = False
    dealer_blackjack: bool = False

    def __post_init__(self) -> None:
        if self.variant not in VARIANTS:
            raise ValueError("variante de blackjack desconocida")
        if self.bet <= 0 or self.bet % 2:
            raise ValueError("la apuesta debe ser un entero par positivo")
        if len(self.shoe) < 60:
            raise ValueError("baraja demasiado corta")
        p1, up, p2, hole = (self._draw() for _ in range(4))
        self.hands = [Hand([p1, p2])]
        self.dealer = [up, hole]
        peek = card_points(up) == 10 or rank_of(up) == 1
        self.dealer_blackjack = peek and is_natural(self.dealer)
        self.hands[0].natural = is_natural(self.hands[0].cards)
        if self.dealer_blackjack or self.hands[0].natural:
            self.hands[0].done = True
            self._finish()

    # ------------------------------------------------------------------------------------------ utilidades
    def _draw(self) -> int:
        card = self.shoe[self.pos]
        self.pos += 1
        return card

    def stake(self, hand: Hand) -> int:
        return self.bet * (2 if hand.doubled else 1)

    @property
    def finished(self) -> bool:
        return self.over

    def can_split(self, hand: Hand) -> bool:
        return (
            len(hand.cards) == 2
            and splittable(hand.cards[0], hand.cards[1], self.variant)
            and len(self.hands) < MAX_HANDS
            and not hand.aces_split
        )

    def can_double(self, hand: Hand) -> bool:
        return len(hand.cards) == 2 and not hand.aces_split

    @property
    def legal(self) -> list[str]:
        if self.over:
            return []
        hand = self.hands[self.active]
        out = ["HIT", "STAND"]
        if self.can_double(hand):
            out.append("DOUBLE")
        if self.can_split(hand):
            out.append("SPLIT")
        return out

    # ------------------------------------------------------------------------------------------ acciones
    def apply(self, action: str) -> None:
        if action not in self.legal:
            raise ValueError(f"accion no permitida: {action}")
        index = self.active
        hand = self.hands[index]
        if action == "HIT":
            hand.cards.append(self._draw())
            if hand.total >= 21:
                hand.done = True
        elif action == "STAND":
            hand.done = True
        elif action == "DOUBLE":
            self.extra.append(("double", index, self.bet))
            hand.doubled = True
            hand.cards.append(self._draw())
            hand.done = True
        else:  # SPLIT
            self.extra.append(("split", index, self.bet))
            aces = rank_of(hand.cards[0]) == 1
            left = Hand([hand.cards[0]], from_split=True, aces_split=aces)
            right = Hand([hand.cards[1]], from_split=True, aces_split=aces)
            left.cards.append(self._draw())
            right.cards.append(self._draw())
            for h in (left, right):
                if h.aces_split or h.total >= 21:
                    h.done = True
            self.hands[index : index + 1] = [left, right]
        self.acts.append(action)
        self._advance()

    def _advance(self) -> None:
        while self.active < len(self.hands) and self.hands[self.active].done:
            self.active += 1
        if self.active >= len(self.hands):
            self._finish()

    def _finish(self) -> None:
        live = any(not h.bust for h in self.hands) and not self.dealer_blackjack
        if live and not (len(self.hands) == 1 and self.hands[0].natural):
            while hand_value(self.dealer)[0] < 17:  # S17: se planta en cualquier 17, también suave
                self.dealer.append(self._draw())
        dealer_total = hand_value(self.dealer)[0]
        for hand in self.hands:
            stake = self.stake(hand)
            if hand.natural:
                hand.outcome, hand.payout = ("push", stake) if self.dealer_blackjack else ("blackjack", stake * 5 // 2)
            elif self.dealer_blackjack:
                hand.outcome, hand.payout = "lose", 0
            elif hand.bust:
                hand.outcome, hand.payout = "bust", 0
            elif dealer_total > 21 or hand.total > dealer_total:
                hand.outcome, hand.payout = "win", 2 * stake
            elif hand.total == dealer_total:
                hand.outcome, hand.payout = "push", stake
            else:
                hand.outcome, hand.payout = "lose", 0
        self.over = True
        self.active = len(self.hands)

    # ------------------------------------------------------------------------------------------ cifras
    def total_wagered(self) -> int:
        return sum(self.stake(h) for h in self.hands)

    def gross(self) -> int:
        return sum(h.payout for h in self.hands)

    def _hand_json(self, h: Hand) -> dict[str, Any]:
        total, soft = hand_value(h.cards)
        out: dict[str, Any] = {
            "cards": [card_code(c) for c in h.cards],
            "total": total,
            "soft": soft,
            "stake": self.stake(h),
            "doubled": h.doubled,
            "from_split": h.from_split,
        }
        if self.over:
            out.update({"outcome": h.outcome, "payout": h.payout, "natural": h.natural})
        return out

    def transcript(self) -> dict[str, Any]:
        if not self.over:
            raise ValueError("la ronda no ha terminado")
        total, soft = hand_value(self.dealer)
        return {
            "variant": self.variant,
            "bet": self.bet,
            "actions": list(self.acts),
            "hands": [self._hand_json(h) for h in self.hands],
            "dealer": {
                "cards": [card_code(c) for c in self.dealer],
                "total": total,
                "soft": soft,
                "blackjack": self.dealer_blackjack,
            },
            "wagered": self.total_wagered(),
            "payout": self.gross(),
            "cards_dealt": self.pos,
        }

    def public(self) -> dict[str, Any]:
        """Vista para el jugador. En curso: SOLO la carta visible del crupier; la oculta y las futuras nunca salen."""
        if self.over:
            t = self.transcript()
            t["phase"] = "finished"
            return t
        up = self.dealer[0]
        return {
            "variant": self.variant,
            "phase": "player_turn",
            "bet": self.bet,
            "actions": list(self.acts),
            "active": self.active,
            "hands": [self._hand_json(h) for h in self.hands],
            "dealer": {
                "cards": [card_code(up)],
                "total": card_points(up) if rank_of(up) != 1 else 11,
                "soft": rank_of(up) == 1,
                "hole_hidden": True,
            },
            "wagered": self.total_wagered(),
        }
