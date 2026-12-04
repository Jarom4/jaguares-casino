"""Verificación de las sesiones de PÓKER CONTRA BOTS ya jugadas (retirado). Solo lectura: reconstruye cada mano desde
la semilla comprometida y las decisiones guardadas. No contiene lógica de bots."""

import hashlib
import hmac
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.game_engine.engine import canonical
from app.modules.game_engine.fairness import SeededEntropy, TracedRng
from app.modules.games.poker.rules import Hand, IllegalMove
from app.modules.history.specs import HERO_SEAT, LEVELS

HAND_LABEL = b"vogel-poker-v1"


class TableConfig(BaseModel):
    """Configuración guardada de una sesión antigua."""

    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    players: int = Field(ge=2, le=6)
    level: Literal["10_20", "25_50", "50_100"]
    difficulty: Literal["principiante", "mixta", "exigente", "conservadora", "agresiva", "experta"]
    decision_seconds: Literal[30, 60, 120] = 60

    @property
    def blinds(self) -> tuple[int, int]:
        return LEVELS[self.level][0], LEVELS[self.level][1]


def hand_key(seed: bytes, nonce: int, hand_no: int) -> bytes:
    return hmac.new(seed, HAND_LABEL + nonce.to_bytes(8, "big") + hand_no.to_bytes(4, "big"), hashlib.sha256).digest()


def deck_for(seed: bytes, nonce: int, hand_no: int) -> tuple[list[int], list[list[int]]]:
    rng = TracedRng(SeededEntropy(hand_key(seed, nonce, hand_no), 0))
    deck = list(range(52))
    rng.shuffle(deck)
    return deck, [[n, v] for n, v in rng.trace]


def hand_result(hand: Hand) -> dict[str, Any]:
    """Resumen PERSISTIDO de una mano terminada: solo tus cartas y las mostradas en el showdown (las retiradas, no)."""
    view = hand.view(HERO_SEAT)
    return {
        "board": view["board"],
        "showdown": view["showdown"],
        "seats": [
            {
                "seat": s["seat"],
                "cards": s["cards"],
                "hand_name": s.get("hand_name"),
                "folded": s["folded"],
                "won": s["won"],
            }
            for s in view["seats"]
        ],
        "log": view["log"],
        "pots": view["pots"],
        "returned": view["returned"],
        "final_stacks": hand.final_stacks,
    }


async def check_session(db: AsyncSession, row: Any, seed: bytes | None) -> list[str]:
    """Comprobación de `verify-rounds`: reconstruye cada mano (reglas incluidas) y la cadena de fichas."""
    raw = (
        await db.execute(text("SELECT config FROM poker_sessions WHERE round_id = :r"), {"r": row.id})
    ).scalar_one_or_none()
    if raw is None:
        return ["mesa de poker sin sesion"]
    if seed is None:
        return ["no se puede abrir la semilla de la mesa"]
    config = TableConfig(**raw)
    sb, bb = config.blinds
    hands = (
        await db.execute(
            text(
                "SELECT hand_no, button, start_stacks, result, rng_trace FROM poker_hands "
                "WHERE round_id = :r ORDER BY hand_no"
            ),
            {"r": row.id},
        )
    ).all()
    problems: list[str] = []
    previous: list[int] | None = None
    for n, (hand_no, button, start, result, trace) in enumerate(hands, 1):
        if hand_no != n:
            return [*problems, "manos no consecutivas"]
        expected = [row.bet] * config.players if previous is None else [
            s if i == HERO_SEAT or s >= bb else row.bet for i, s in enumerate(previous)
        ]  # fmt: skip
        if list(start) != expected:
            problems.append(f"mano {n}: las pilas iniciales no siguen a la mano anterior")
        deck, mine = deck_for(seed, int(row.nonce), n)
        hand = Hand(deck, list(start), button, sb, bb)
        actions = await db.execute(
            text("SELECT seat, action, to_amount FROM poker_actions WHERE round_id = :r AND hand_no = :h ORDER BY seq"),
            {"r": row.id, "h": n},
        )
        try:
            for seat, action, to in actions.all():
                hand.act(seat, action, to)
        except IllegalMove:
            return [*problems, f"mano {n}: contiene una jugada ilegal"]
        if result is None:
            if n != len(hands):
                problems.append(f"mano {n}: quedo sin terminar")
            continue
        if not hand.over or canonical(hand_result(hand)) != canonical(result):
            problems.append(f"mano {n}: el resultado no se reproduce")
        if [list(x) for x in trace] != mine:
            problems.append(f"mano {n}: la traza del barajado no se reproduce")
        previous = list(result["final_stacks"])
    if row.state == "SETTLED" and (previous is None or row.payout != previous[HERO_SEAT]):
        problems.append("lo cobrado no es la pila final")
    return problems
