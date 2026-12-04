"""PÓKER contra la casa (Casino Hold'em): reglas, pagos, información oculta y coincidencia con el verificador
independiente."""

import importlib.util
import random
from pathlib import Path
from typing import Any

import pytest

from app.modules.game_engine.fairness import SeededEntropy, TracedRng
from app.modules.game_engine.rng import SecureRng
from app.modules.games.casino_holdem import game as ch
from app.modules.games.poker.evaluator import best, card_from_code
from app.modules.integrity.checks import LIMITS


def tool():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "vch", Path(__file__).resolve().parents[2] / "tools" / "verify_casino_holdem.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def deck(player: str, dealer: str, board: str) -> list[int]:
    chosen = [card_from_code(c) for c in f"{player} {dealer} {board}".split()]
    assert len(chosen) == 9 and len(set(chosen)) == 9
    return chosen + [c for c in range(52) if c not in chosen]


def play(player: str, dealer: str, board: str, action: str, ante: int = 100) -> ch.CasinoHoldemState:
    state = ch.CasinoHoldemState(deck(player, dealer, board), ante)
    state.apply(action)
    return state


# (mano del jugador, crupier, tablero, desenlace, pago bruto con ante 100 al igualar)
CASES = {
    "escalera_real": ("AS KS", "9C 9D", "QS JS TS 2C 3D", "win", 100 * 101 + 400),
    "escalera_de_color": ("9S 8S", "AC AD", "7S 6S 5S 2C 3D", "win", 100 * 21 + 400),
    "poker": ("7C 7D", "AC KD", "7H 7S 2C 3D 9H", "win", 100 * 11 + 400),
    "full": ("7C 7D", "4C 4D", "7H 2S 2C 3D 9H", "win", 100 * 4 + 400),
    "color": ("2H 9H", "AC KD", "4H 7H JH 3D AS", "win", 100 * 3 + 400),
    "escalera": ("8C 9D", "AC AD", "TH JS QC 2D 3H", "win", 100 * 2 + 400),
    "pareja_gana": ("KC KD", "5C 5D", "2H 7S 9C JD 3H", "win", 200 + 400),
    "no_califica_pareja_de_3": ("AC KD", "3C 3D", "2H 7S 9C JD 4H", "dealer_not_qualified", 200 + 200),
    "no_califica_aunque_pierdas": ("5H 6D", "AC KD", "2H 8S 9C JD 3H", "dealer_not_qualified", 200 + 200),
    "califica_con_pareja_de_4": ("AC KD", "4C 4D", "2H 7S 9C JD 3H", "lose", 0),
    "empate": ("2C 3D", "2D 3C", "AH KS QC JD TH", "tie", 100 + 200),
    "pierde": ("2C 7D", "AC AD", "AH KS 9C 4D 3H", "lose", 0),
}


@pytest.mark.parametrize("name", sorted(CASES))
def test_cada_desenlace_paga_lo_que_dice_la_tabla(name: str) -> None:
    player, dealer, board, result, gross = CASES[name]
    state = play(player, dealer, board, "CALL")
    t = state.transcript()
    assert (t["result"], state.gross_payout(), state.total_wagered()) == (result, gross, 300)
    assert t["ante_return"] + t["call_return"] == gross
    assert state.wagers == [("call", 0, 200)]


def test_retirarse_pierde_solo_el_ante_y_no_reparte_turn_ni_river() -> None:
    state = play("AS KS", "9C 9D", "QS JS TS 2C 3D", "FOLD")  # incluso con la mejor mano posible
    assert (state.gross_payout(), state.total_wagered(), state.wagers) == (0, 100, [])
    assert state.transcript()["board"] == ["QS", "JS", "TS"] and state.transcript()["dealer_qualifies"] is None


def test_antes_de_decidir_no_salen_las_cartas_ocultas() -> None:
    cards = deck("AS KS", "9C 9D", "QS JH 4D 2C 3D")
    view = ch.CasinoHoldemState(cards, 100).public_view()
    assert view["board"] == ["QS", "JH", "4D"] and view["player"] == ["AS", "KS"] and view["dealer_cards"] == 2
    text = str(view)
    assert not any(hidden in text for hidden in ("9C", "9D", "2C", "3D"))
    assert "dealer" not in view and "result" not in view


def test_solo_hay_una_decision_y_solo_dos_validas() -> None:
    state = ch.CasinoHoldemState(deck("AS KS", "9C 9D", "QS JS TS 2C 3D"), 100)
    assert state.legal_actions == ["CALL", "FOLD"] and state.abandon_action() == "FOLD"
    with pytest.raises(ValueError, match="no ha terminado"):
        state.gross_payout()
    with pytest.raises(ValueError, match="no ha terminado"):
        state.transcript()
    for bad in ("HIT", "DOUBLE", "CASHOUT", "call", ""):
        with pytest.raises(ValueError, match="no permitida"):
            state.apply(bad)
    state.apply("CALL")
    for again in ("CALL", "FOLD"):
        with pytest.raises(ValueError, match="no permitida"):
            state.apply(again)
    assert state.legal_actions == [] and state.abandon_action() is None


@pytest.mark.parametrize("broken", [list(range(51)), [0] * 52])
def test_una_baraja_defectuosa_se_rechaza(broken: list[int]) -> None:
    with pytest.raises(ValueError, match="baraja"):
        ch.CasinoHoldemState(broken, 100)


def test_el_pago_maximo_es_el_tope_registrado() -> None:
    best_case = max((play(p, d, b, "CALL") for p, d, b, _r, _g in CASES.values()), key=lambda s: s.gross_payout())
    assert best_case.gross_payout() * 100 == LIMITS["casino_holdem"][2] * best_case.total_wagered()  # 35 × apostado
    assert max(ch.ANTE_ODDS.values()) == 100 and ch.CasinoHoldemGame().required_balance(250) == 750


def test_el_juego_y_el_verificador_independiente_coinciden_en_partidas_barajadas() -> None:
    """Misma semilla -> mismas cartas, mismo desenlace y mismo pago, con dos implementaciones separadas."""
    v, game, params = tool(), ch.CasinoHoldemGame(), ch.CasinoHoldemParams()
    pick = random.Random(7)  # noqa: S311 - elige la decisión de la prueba; las cartas salen del flujo comprometido
    seed, seen = bytes(range(1, 33)), set()
    for nonce in range(4_000):
        rng = TracedRng(SeededEntropy(seed, nonce))
        shoe = game.new_shoe(params, rng)
        codes, trace = v.shuffled_deck(seed, nonce)
        assert [list(t) for t in rng.trace] == trace
        decision = "FOLD" if pick.random() < 0.15 else "CALL"
        state = game.replay(params, shoe, 100, [decision])
        mine: dict[str, Any] = v.replay(codes, 100, decision)
        theirs = state.transcript()
        assert [theirs[k] for k in ("result", "player", "dealer", "board")] == [
            mine[k] for k in ("result", "player", "dealer", "board")
        ], nonce
        assert (state.gross_payout(), state.total_wagered()) == (mine["payout"], mine["wagered"]), nonce
        assert state.gross_payout() * 100 <= LIMITS["casino_holdem"][2] * state.total_wagered()
        seen.add(theirs["result"])
    assert seen == {"fold", "win", "tie", "lose", "dealer_not_qualified"}


def test_el_verificador_independiente_compara_manos_igual_que_el_evaluador() -> None:
    v = tool()
    rng = random.Random(11)  # noqa: S311 - muestreo de la prueba
    codes = [v.RANKS[c % 13] + v.SUITS[c // 13] for c in range(52)]
    for _ in range(6_000):
        cards = rng.sample(range(52), 9)
        a, b = cards[:2] + cards[4:], cards[2:4] + cards[4:]
        ours = (best(a)[0] > best(b)[0], best(a)[0] == best(b)[0])
        mine = v.best([codes[c] for c in a]), v.best([codes[c] for c in b])
        assert ours == (mine[0] > mine[1], mine[0] == mine[1]), cards


def test_el_barajado_usa_el_rng_del_motor() -> None:
    calls: list[int] = []

    class Spy(SecureRng):
        def __init__(self) -> None:
            super().__init__(SeededEntropy(bytes(32), 0))

        def shuffle(self, items: list[Any]) -> None:  # type: ignore[override]
            calls.append(len(items))
            super().shuffle(items)

    shoe = ch.CasinoHoldemGame().new_shoe(ch.CasinoHoldemParams(), Spy())
    assert calls == [52] and sorted(shoe) == list(range(52))
