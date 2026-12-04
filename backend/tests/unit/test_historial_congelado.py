"""FASE 1 · El código de los juegos RETIRADOS se conserva solo para VERIFICAR su historial, y no puede cambiar.

Las huellas de abajo se calcularon con el código ANTERIOR a la limpieza (commit ea36901), antes de mover nada: para unas
semillas fijas, qué sale y cuánto paga cada juego retirado. Si una sola cambia, las rondas históricas dejarían de
verificarse y esta prueba falla."""

import hashlib
import json
from typing import Any

import pytest

from app.modules.game_engine.contract import GameStatus
from app.modules.game_engine.fairness import SeededEntropy
from app.modules.game_engine.registry import get_registry
from app.modules.game_engine.rng import SecureRng
from app.modules.games.mines.game import MinesGame, MinesParams
from app.modules.games.plinko.game import TABLES, PlinkoGame, PlinkoParams
from app.modules.games.poker.rules import Hand
from app.modules.games.slots.game import SlotsGame, SlotsParams
from app.modules.history.bot_tables import deck_for as bots_deck
from app.modules.history.human_tables import deck_for as table_deck

SEED = bytes(range(32))


def rng(nonce: int) -> SecureRng:
    return SecureRng(SeededEntropy(SEED, nonce))


def slots() -> list[Any]:
    game, params, out = SlotsGame(), SlotsParams(), []
    for nonce in range(600):
        raw = game.draw(params, rng(nonce))
        out.append([raw, game.payout(100, params, game.evaluate(params, raw))])
    return out


def plinko() -> list[Any]:
    game, out = PlinkoGame(), []
    for rows, risk in sorted(TABLES):
        params = PlinkoParams(rows=rows, risk=risk)
        for nonce in range(120):
            raw = game.draw(params, rng(nonce))
            out.append([rows, risk, raw, game.payout(100, params, game.evaluate(params, raw))])
    return out


def mines() -> list[Any]:
    game, out = MinesGame(), []
    for count in range(1, 25):
        params = MinesParams(mines=count)
        for nonce in range(25):
            layout = game.new_shoe(params, rng(nonce))
            state = game.replay(params, layout, 100, [])
            tile = nonce % 25
            while not state.finished and len(state.actions) < 3:
                state.apply(f"PICK:{tile}")
                tile = (tile + 7) % 25
            if not state.finished:
                state.apply("CASHOUT")
            out.append([layout, state.transcript(), state.gross_payout()])
    return out


def _play(deck: list[int], seats: int, button: int) -> list[Any]:
    """Guion fijo: pasar si se puede; si no, igualar con asientos pares y retirarse con impares."""
    hand = Hand(deck, [1_000] * seats, button, 10, 20)
    log: list[Any] = []
    while not hand.over:
        seat = hand.to_act
        assert seat is not None
        legal = hand.legal()["actions"]
        action = "check" if "check" in legal else "call" if "call" in legal and (seat + len(log)) % 3 else "fold"
        hand.act(seat, action, None)
        log.append([seat, action])
    return [log, hand.final_stacks, hand.view(0)["board"]]


def bot_tables() -> list[Any]:
    out = []
    for nonce in range(40):
        for hand_no in range(1, 5):
            deck, trace = bots_deck(SEED, nonce, hand_no)
            out.append([deck, trace, _play(deck, 2 + (nonce + hand_no) % 5, hand_no % 2)])
    return out


def human_tables() -> list[Any]:
    out = []
    for hand_no in range(1, 161):
        deck, trace = table_deck(SEED, hand_no)
        out.append([deck, trace, _play(deck, 2 + hand_no % 5, hand_no % 2)])
    return out


def digest(data: Any) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


BUILDERS = {"slots": slots, "plinko": plinko, "mines": mines, "poker_bots": bot_tables, "poker_mesas": human_tables}
FROZEN: dict[str, str] = {
    "mines": "51767a03b713b04ce813f0e656d30a1c18680b2760cc81115729af992da752c5",
    "plinko": "72114eb3911e7acd9727bcff3677743dd61e4104fddb12c2a34260baf4554b39",
    "poker_bots": "268aeba7d4d7cecb431107cab8ee41f5043279c174289c54abd102ab34bcd410",
    "poker_mesas": "0bc00563d1559c7b058fd9c1ab45ae3760974b005466de408c29b0e706f18e8a",
    "slots": "f65a8a82dd18bc7a94cd6be3965531b96ccf4c7f96b4b76fa4cc69e06514354c",
}


@pytest.mark.parametrize("name", sorted(BUILDERS))
def test_el_codigo_de_verificacion_de_los_juegos_retirados_no_cambio(name: str) -> None:
    assert digest(BUILDERS[name]()) == FROZEN[name], name


# huella publicada en `game_versions` por el código anterior a la limpieza
SPEC_HASHES = {
    "poker/holdem_nl_bots/1.0.0/1.0.0/1.0.0": "54afb9dd219d5d8b46735e93ed2565d24b7e8a430543dc01f9e29cf07b30a9a4",
    "poker/holdem_nl_bots/1.1.0/1.0.0/1.0.0": "c85e55f283d66ebb644106e2c10b954f0c721137eb0ff8658072c9c90831fd12",
    "slots/vogel_5x3_20/1.0.0/1.0.0/1.0.0": "7bd07a9f71779c65fce852aef56a01365cddc1625a3eff78f2509a461e224892",
    "plinko/tablero_v1/1.0.0/1.0.0/1.0.0": "8d8b69ce9d5339f08cbb8a28bf61fc3bb037c6c468b45368c08e345b7be06953",
    "mines/campo_25/1.0.0/1.0.0/1.0.0": "47b7f06c6f639e173db3d54780c2227164dfd4434ad8fdc54f06c5e958d48ae3",
    "poker_mesas/holdem_nl_humanos/1.0.0/1.0.0/1.0.0": "25c8405d39cc451974180a49370a13d07ab286eeed19f5fc8fa64d713dda9975",
}


def test_las_especificaciones_retiradas_conservan_su_huella_publicada() -> None:
    found = {"/".join(g.spec.key): g.spec.spec_hash().hex() for g in get_registry().all()}
    assert {k: found.get(k) for k in SPEC_HASHES} == SPEC_HASHES
    assert all(
        g.spec.status == GameStatus.DISABLED for g in get_registry().all() if "/".join(g.spec.key) in SPEC_HASHES
    )
