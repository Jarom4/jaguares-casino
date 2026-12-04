"""Ayudas de póker: construir barajas con manos concretas y jugar secuencias."""

from app.modules.games.poker.evaluator import card_from_code
from app.modules.games.poker.rules import Hand


def deck_for(stacks: list[int], button: int, holes: dict[int, str], board: str = "") -> list[int]:
    """Baraja que reparte `holes` a cada asiento y `board` como comunitarias (respetando las cartas quemadas)."""
    n = len(stacks)
    order = sorted((i for i in range(n) if stacks[i] > 0), key=lambda i: (i - button - 1) % n)
    given = {i: [card_from_code(c) for c in holes.get(i, "").split()] for i in order}
    community = [card_from_code(c) for c in board.split()]
    used = {c for cards in given.values() for c in cards} | set(community)
    spare = iter(c for c in range(52) if c not in used)
    for i in order:
        while len(given[i]) < 2:
            given[i].append(next(spare))
    while len(community) < 5:
        community.append(next(spare))
    deck = [given[i][k] for k in range(2) for i in order]
    for chunk in (community[:3], community[3:4], community[4:]):
        deck.append(next(spare))
        deck.extend(chunk)
    deck.extend(spare)
    return deck


def table(stacks: list[int], button: int = 0, holes: dict[int, str] | None = None, board: str = "",
          sb: int = 10, bb: int = 20) -> Hand:  # fmt: skip
    return Hand(deck_for(stacks, button, holes or {}, board), list(stacks), button, sb, bb)


def run(hand: Hand, *moves: str) -> Hand:
    """Cada movimiento: "accion" o "accion:total" aplicado a quien tiene el turno."""
    for move in moves:
        name, _, amount = move.partition(":")
        assert hand.to_act is not None, (move, hand.log)
        hand.act(hand.to_act, name, int(amount) if amount else None)
    return hand
