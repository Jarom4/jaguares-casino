"""Evaluador de manos de póker. Puro y determinista.

Carta = entero 0..51: rango = c % 13 (0 = '2' … 12 = As), palo = c // 13 (C, D, H, S).
`rank5` devuelve una tupla comparable: (categoría, desempates…). Mayor tupla = mejor mano; iguales = empate exacto.
`best` elige la mejor mano de 5 entre 5, 6 o 7 cartas probando TODAS las combinaciones (21 con 7 cartas).
"""

from itertools import combinations

RANKS = "23456789TJQKA"
SUITS = "CDHS"

HIGH, PAIR, TWO_PAIR, TRIPS, STRAIGHT, FLUSH, FULL, QUADS, STRAIGHT_FLUSH = range(9)
ROYAL_RANK = 12  # una escalera de color al As es la «escalera real» (la mejor escalera de color)

CATEGORY_NAME = {
    HIGH: "carta alta",
    PAIR: "pareja",
    TWO_PAIR: "doble pareja",
    TRIPS: "trío",
    STRAIGHT: "escalera",
    FLUSH: "color",
    FULL: "full house",
    QUADS: "póker",
    STRAIGHT_FLUSH: "escalera de color",
}


def card_code(card: int) -> str:
    return RANKS[card % 13] + SUITS[card // 13]


def card_from_code(code: str) -> int:
    return RANKS.index(code[0]) + 13 * SUITS.index(code[1])


def rank5(cards: tuple[int, ...] | list[int]) -> tuple[int, ...]:
    ranks = sorted((c % 13 for c in cards), reverse=True)
    flush = len({c // 13 for c in cards}) == 1
    counts: dict[int, int] = {}
    for r in ranks:
        counts[r] = counts.get(r, 0) + 1
    # grupos ordenados por (repeticiones, rango): define el orden de los desempates y los «kickers»
    groups = sorted(counts.items(), key=lambda kv: (kv[1], kv[0]), reverse=True)
    ordered = tuple(r for r, _ in groups)
    straight_high = -1
    if len(counts) == 5:
        if ranks[0] - ranks[4] == 4:
            straight_high = ranks[0]
        elif ranks == [12, 3, 2, 1, 0]:  # A-2-3-4-5: el As vale como carta baja; es la escalera MÁS BAJA
            straight_high = 3
    if straight_high >= 0 and flush:
        return (STRAIGHT_FLUSH, straight_high)
    if groups[0][1] == 4:
        return (QUADS, *ordered)
    if groups[0][1] == 3 and groups[1][1] == 2:
        return (FULL, *ordered)
    if flush:
        return (FLUSH, *ranks)
    if straight_high >= 0:
        return (STRAIGHT, straight_high)
    if groups[0][1] == 3:
        return (TRIPS, *ordered)
    if groups[0][1] == 2 and groups[1][1] == 2:
        return (TWO_PAIR, *ordered)
    if groups[0][1] == 2:
        return (PAIR, *ordered)
    return (HIGH, *ranks)


def best(cards: list[int]) -> tuple[tuple[int, ...], tuple[int, ...]]:
    """(puntuación, las 5 cartas que la forman)."""
    if not 5 <= len(cards) <= 7 or len(set(cards)) != len(cards):
        raise ValueError("se necesitan de 5 a 7 cartas distintas")
    top: tuple[int, ...] = ()
    chosen: tuple[int, ...] = ()
    for combo in combinations(cards, 5):
        score = rank5(combo)
        if score > top:
            top, chosen = score, combo
    return top, chosen


def hand_name(score: tuple[int, ...]) -> str:
    if score[0] == STRAIGHT_FLUSH and score[1] == ROYAL_RANK:
        return "escalera real"
    return CATEGORY_NAME[score[0]]
