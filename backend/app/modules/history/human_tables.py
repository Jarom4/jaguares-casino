"""Verificación de las estancias en MESAS ENTRE PERSONAS ya jugadas (retirado). Solo lectura: reconstruye cada mano
desde su semilla cifrada y comprometida, comprueba la cadena de fichas y la conservación en la mesa."""

import hashlib
import uuid
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.modules.game_engine.engine import canonical
from app.modules.game_engine.fairness import SeededEntropy, TracedRng, commitment_of
from app.modules.games.poker.rules import Hand
from app.modules.history.specs import LEVELS

SEED_AAD = "vogel-mesa-v1"


class HandCorrupt(Exception):
    """La mano guardada no se puede reconstruir."""


def deck_for(seed: bytes, hand_no: int) -> tuple[list[int], list[list[int]]]:
    rng = TracedRng(SeededEntropy(seed, hand_no))
    deck = list(range(52))
    rng.shuffle(deck)
    return deck, [[n, v] for n, v in rng.trace]


def _aad(table_id: uuid.UUID, hand_no: int) -> bytes:
    return f"{SEED_AAD}:{table_id}:{hand_no}".encode()


def open_seed(table_id: uuid.UUID, hand_no: int, sealed: bytes, commitment: bytes) -> bytes:
    try:
        seed = crypto.decrypt(bytes(sealed), aad=_aad(table_id, hand_no))
    except Exception as exc:  # noqa: BLE001 - clave distinta o dato alterado
        raise HandCorrupt("no se pudo abrir la semilla de la mano") from exc
    if commitment_of(seed) != bytes(commitment):
        raise HandCorrupt("la semilla no coincide con su compromiso")
    return seed


def rebuild(table_id: uuid.UUID, level: str, seats: int, row: Any, actions: list[Any]) -> tuple[Hand, bytes, list[Any]]:
    """Reconstruye una mano: baraja de su semilla + participantes + decisiones guardadas."""
    seed = open_seed(table_id, row.hand_no, row.seed_sealed, row.commitment)
    deck, trace = deck_for(seed, row.hand_no)
    stacks = [0] * seats
    for p in row.players:
        stacks[int(p["seat"])] = int(p["stack"])
    sb, bb = LEVELS[level][0], LEVELS[level][1]
    try:
        hand = Hand(deck, stacks, row.button, sb, bb)
        for a in actions:
            hand.act(a.seat_no, a.action, a.to_amount)
    except (ValueError, IndexError, AssertionError) as exc:
        raise HandCorrupt("las decisiones guardadas no reproducen la mano") from exc
    return hand, seed, trace


def public_result(hand: Hand) -> dict[str, Any]:
    """Lo que se guarda de una mano terminada: SOLO información pública. Ninguna carta privada."""
    view = hand.view(-1)
    return {
        "board": view["board"],
        "showdown": view["showdown"],
        "pots": view["pots"],
        "returned": view["returned"],
        "log": view["log"],
        "final_stacks": hand.final_stacks,
    }


async def check_seat(db: AsyncSession, round_row: Any) -> list[str]:
    """Comprobación de `verify-rounds`: reconstruye cada mano del asiento, su cadena de fichas y la conservación."""
    seat = (
        await db.execute(
            text(
                "SELECT s.id, s.table_id, s.buy_in, s.stack, s.left_at, t.level, t.seats FROM mp_seats s "
                "JOIN mp_tables t ON t.id = s.table_id WHERE s.round_id = :r"
            ),
            {"r": round_row.id},
        )
    ).first()
    if seat is None:
        return [] if round_row.state in ("FAILED", "CREATED", "VALIDATED") else ["ronda de mesa sin asiento"]
    problems: list[str] = []
    totals = (
        await db.execute(text("SELECT sum(stack), sum(buy_in) FROM mp_seats WHERE table_id = :t"), {"t": seat.table_id})
    ).one()
    if totals[0] != totals[1]:
        problems.append("las fichas de la mesa no coinciden con lo comprado")
    rows = (
        await db.execute(
            text(
                "SELECT table_id, hand_no, button, players, commitment, seed_sealed, rng_trace, result, completed_at "
                "FROM mp_hands WHERE table_id = :t AND players @> CAST(:me AS jsonb) ORDER BY hand_no"
            ),
            {"t": seat.table_id, "me": canonical([{"seat_id": str(seat.id)}]).decode()},
        )
    ).all()
    running = seat.buy_in
    for row in rows:
        mine = next(p for p in row.players if p["seat_id"] == str(seat.id))
        if int(mine["stack"]) != running:
            problems.append(f"mano {row.hand_no}: la pila inicial no sigue a la mano anterior")
        if row.completed_at is None or (row.result or {}).get("aborted"):
            continue
        actions = (
            await db.execute(
                text(
                    "SELECT seat_no, action, to_amount FROM mp_actions "
                    "WHERE table_id = :t AND hand_no = :h ORDER BY seq"
                ),
                {"t": seat.table_id, "h": row.hand_no},
            )
        ).all()
        try:
            hand, seed, trace = rebuild(seat.table_id, seat.level, seat.seats, row, list(actions))
        except HandCorrupt as exc:
            return [*problems, f"mano {row.hand_no}: {exc}"]
        if hashlib.sha256(seed).digest() != bytes(row.commitment):
            problems.append(f"mano {row.hand_no}: el compromiso no corresponde a la semilla")
        if not hand.over or canonical(public_result(hand)) != canonical(row.result):
            problems.append(f"mano {row.hand_no}: el resultado no se reproduce")
        if [list(x) for x in row.rng_trace] != trace:
            problems.append(f"mano {row.hand_no}: la traza del barajado no se reproduce")
        running = int(row.result["final_stacks"][int(mine["seat"])])
    if seat.stack != running:
        problems.append("las fichas del asiento no resultan de sus manos")
    if round_row.state == "SETTLED" and round_row.payout != running:
        problems.append("lo cobrado no es la pila final")
    if (round_row.state == "SETTLED") != (seat.left_at is not None):
        problems.append("el estado del asiento no coincide con el de la ronda")
    return problems
