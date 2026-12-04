"""H8 · Texas Hold'em No-Limit: ciegas, turnos, apuestas mínimas, all-in, botes secundarios, empates y reparto."""

import random

import pytest

from app.modules.games.poker.evaluator import best
from app.modules.games.poker.rules import Hand, IllegalMove
from tests.poker_helpers import run, table
from tests.unit.test_poker_evaluator import VP


# ------------------------------------------------------------------------------------------------ ciegas, reparto y turnos
def test_ciegas_reparto_y_primer_turno_con_seis() -> None:
    t = table([1000] * 6, button=0)
    assert (t.sb_seat, t.bb_seat, t.to_act) == (1, 2, 3)
    assert [s.total for s in t.seats] == [0, 10, 20, 0, 0, 0] and t.pot_total == 30
    assert all(len(s.hole) == 2 for s in t.seats)
    cards = [c for s in t.seats for c in s.hole]
    assert len(set(cards)) == 12 and cards and t.pos == 12


def test_mano_a_mano_el_boton_pone_la_pequena_y_habla_primero_antes_del_flop_y_ultimo_despues() -> None:
    t = table([1000, 1000], button=1)
    assert (t.sb_seat, t.bb_seat, t.to_act) == (1, 0, 1)
    run(t, "call")
    assert t.to_act == 0 and "check" in t.legal()["actions"]
    run(t, "check")
    assert t.street == 1 and len(t.board) == 3 and t.to_act == 0  # después del flop habla primero quien no es botón


def test_la_ciega_grande_tiene_la_opcion_y_despues_habla_el_primero_a_la_izquierda_del_boton() -> None:
    t = table([1000] * 4, button=0)
    run(t, "call", "call", "call")
    assert t.to_act == 2 and t.legal()["to_call"] == 0 and "raise" in t.legal()["actions"]
    run(t, "check")
    assert t.street == 1 and t.to_act == 1


def test_no_se_puede_actuar_fuera_de_turno_ni_con_la_mano_terminada() -> None:
    t = table([1000] * 3)
    with pytest.raises(IllegalMove, match="turno"):
        t.act((t.to_act + 1) % 3, "fold")  # type: ignore[operator]
    run(t, "fold", "fold")
    assert t.over
    with pytest.raises(IllegalMove):
        t.act(0, "check")
    assert t.legal() == {"actions": []}


# ------------------------------------------------------------------------------------------------ acciones y límites
def test_check_call_bet_raise_y_subida_minima() -> None:
    t = table([1000] * 3, button=0)  # SB 1, BB 2, habla 0
    legal = t.legal()
    assert legal == {"to_call": 20, "max_to": 1000, "min_to": 40, "actions": ["fold", "call", "raise", "allin"]}
    with pytest.raises(IllegalMove, match="limites"):
        t.act(0, "raise", 39)
    with pytest.raises(IllegalMove, match="limites"):
        t.act(0, "raise", 1001)
    with pytest.raises(IllegalMove, match="no permitida"):
        t.act(0, "check")
    with pytest.raises(IllegalMove, match="no permitida"):
        t.act(0, "bet", 100)
    run(t, "raise:60")  # subida de 40
    assert t.legal()["min_to"] == 100 and t.legal()["to_call"] == 50
    run(t, "raise:150")  # subida de 90
    assert t.legal()["min_to"] == 240
    run(t, "fold", "call")
    assert t.street == 1 and t.current_bet == 0 and t.pot_total == 320
    assert t.legal()["actions"][:2] == ["fold", "check"] and "bet" in t.legal()["actions"] and t.legal()["min_to"] == 20
    with pytest.raises(IllegalMove, match="limites"):
        t.act(t.to_act, "bet", 19)  # type: ignore[arg-type]


@pytest.mark.parametrize("amount", [True, "100", 100.0, None])
def test_importe_con_tipo_invalido(amount: object) -> None:
    t = table([1000] * 3)
    with pytest.raises(IllegalMove):
        t.act(0, "raise", amount)  # type: ignore[arg-type]
    with pytest.raises(IllegalMove, match="importe"):
        t.act(0, "call", 20)


def test_un_all_in_corto_no_reabre_la_apuesta_a_quien_ya_hablo() -> None:
    t = table([1000, 1000, 130, 1000], button=3)  # SB 0, BB 1, habla 2 (130 fichas)
    run(t, "call", "raise:100")  # el 2 iguala; el 3 sube a 100
    run(t, "call", "call")  # 0 y 1 igualan
    assert t.to_act == 2 and "allin" in t.legal()["actions"]
    run(t, "allin")  # sube solo 30 (menos que la subida completa de 80)
    assert t.current_bet == 130
    for _ in range(3):
        legal = t.legal()
        assert "raise" not in legal["actions"] and "allin" not in legal["actions"], legal
        assert legal["actions"] == ["fold", "call"] and legal["to_call"] == 30
        run(t, "call")
    assert t.street == 1


def test_un_all_in_completo_si_reabre_la_apuesta() -> None:
    t = table([1000, 1000, 300, 1000], button=3)
    run(t, "call", "raise:100", "call", "call", "allin")  # sube 200 >= 80
    assert "raise" in t.legal()["actions"] and t.legal()["min_to"] == 500


# ------------------------------------------------------------------------------------------------ finales
def test_si_todos_se_retiran_gana_sin_mostrar_y_se_devuelve_lo_no_igualado() -> None:
    t = table([1000] * 3, button=0)
    run(t, "raise:500", "fold", "fold")
    assert t.over and not t.showdown and t.board == []
    assert t.returned == {0: 480} and t.final_stacks == [1030, 990, 980]
    assert t.view(1)["seats"][0]["cards"] is None  # nadie ve las cartas del ganador si no hubo showdown


def test_bote_principal_y_dos_secundarios_con_tres_all_in_distintos() -> None:
    # 0: 100 (AA, gana el principal); 1: 300 (KK, gana el 1.er secundario); 2: 700 (QQ, gana el 2.º); 3: 1000 (72)
    t = table([100, 300, 700, 1000], button=3, holes={0: "AS AH", 1: "KS KH", 2: "QS QH", 3: "7C 2D"},
              board="3S 8H 9D JC 4S")  # fmt: skip
    while not t.over:
        legal = t.legal()
        run(t, "allin" if "allin" in legal["actions"] else "call")
    assert t.showdown
    assert [(p.amount, p.eligible, p.winners) for p in t.pots] == [
        (400, [0, 1, 2, 3], [0]),
        (600, [1, 2, 3], [1]),
        (800, [2, 3], [2]),
    ]
    assert t.returned == {3: 300} and t.final_stacks == [400, 600, 800, 300]


def test_el_mejor_all_in_corto_no_puede_ganar_mas_de_lo_que_cubrio() -> None:
    t = table([50, 500, 500], button=0, holes={0: "AS AH", 1: "KS KH", 2: "2C 7D"}, board="3S 8H 9D JC 4S")
    run(t, "allin", "call", "call")
    run(t, "bet:200", "call")
    while not t.over:
        run(t, "check")
    assert sum(t.final_stacks) == 1050 and t.final_stacks == [150, 650, 250]


def test_empate_divide_el_bote_y_las_fichas_sueltas_van_a_la_izquierda_del_boton() -> None:
    # 0 y 1 juegan la mesa (empate); 2 aporta la ciega pequeña y se retira: bote impar
    t = table([1000, 1000, 1000], button=2, holes={0: "2C 3D", 1: "2D 3C", 2: "4C 5D"}, board="AS KS QH JD TC",
              sb=5, bb=15)  # fmt: skip
    run(t, "call", "call", "check")  # 2 llama, 0 completa, 1 (BB) pasa
    run(t, "check", "check", "fold")  # el 2 se retira en el flop: aportó 15
    while not t.over:
        run(t, "check")
    assert t.pot_total == 45 and [p.winners for p in t.pots] == [[0, 1]]
    assert t.final_stacks == [1008, 1007, 985]  # 23 y 22: la ficha suelta al primero a la izquierda del botón


def test_empate_en_bote_secundario() -> None:
    t = table([100, 400, 400], button=0, holes={0: "AS AH", 1: "KS QD", 2: "KD QS"}, board="2S 7H 9D JC 4C")
    while not t.over:
        legal = t.legal()
        run(t, "allin" if "allin" in legal["actions"] else "call")
    assert [(p.amount, p.winners) for p in t.pots] == [(300, [0]), (600, [1, 2])]
    assert t.final_stacks == [300, 300, 300]


def test_si_todos_estan_all_in_se_reparten_las_cartas_que_faltan() -> None:
    t = table([200, 200], button=0)
    run(t, "allin", "call")
    assert t.over and t.showdown and len(t.board) == 5 and sum(t.final_stacks) == 400


def test_asientos_sin_fichas_no_juegan_y_el_boton_salta() -> None:
    t = table([500, 0, 500, 0, 500, 0], button=0)
    assert (t.sb_seat, t.bb_seat) == (2, 4) and t.seats[1].hole == [] and t.view(0)["seats"][1]["in_hand"] is False


def test_la_ciega_incompleta_deja_all_in_y_se_resuelve() -> None:
    t = table([1000, 5, 12], button=0)
    while not t.over:
        run(t, "call" if "call" in t.legal()["actions"] else "check")
    assert sum(t.final_stacks) == 1017


# ------------------------------------------------------------------------------------------------ privacidad de la vista
def test_la_vista_de_un_asiento_no_contiene_cartas_ajenas_ni_futuras() -> None:
    holes = {0: "AS AH", 1: "KS KH", 2: "QS QH"}
    t = table([500] * 3, button=0, holes=holes, board="2C 3C 4D 9H TD")
    for viewer in range(3):
        text = str(t.view(viewer))
        for other, cards in holes.items():
            for card in cards.split():
                assert (card in text) is (other == viewer), (viewer, other, card)
        assert not any(c in text for c in ("2C", "3C", "4D", "9H", "TD"))  # aún no hay comunitarias
    run(t, "call", "call", "check")
    assert t.view(0)["board"] == ["2C", "3C", "4D"] and "9H" not in str(t.view(0))
    run(t, "fold", "check", "check")  # el asiento 1 se retira
    while not t.over:
        run(t, "check")
    shown = t.view(0)
    assert shown["seats"][1]["cards"] is None and "KS" not in str(shown)  # quien se retiró NUNCA se muestra
    assert shown["seats"][2]["cards"] == ["QS", "QH"]


# ------------------------------------------------------------------------------------------------ fuzz y diferencial
def random_hand(rng: random.Random) -> tuple[Hand, list[int]]:
    n = rng.randint(2, 6)
    stacks = [rng.choice((15, 40, 100, 333, 1000, 5000)) for _ in range(n)]
    deck = rng.sample(range(52), 52)
    t = Hand(list(deck), list(stacks), rng.randrange(n), 10, 20)
    guard = 0
    while not t.over:
        legal = t.legal()
        assert legal["actions"], t.log
        action = rng.choices(
            legal["actions"], [2 if a == "fold" else 5 if a in ("check", "call") else 2 for a in legal["actions"]]
        )[0]
        to = rng.randint(legal["min_to"], legal["max_to"]) if action in ("bet", "raise") else None
        t.act(t.to_act, action, to)  # type: ignore[arg-type]
        guard += 1
        assert guard < 300
    return t, stacks


def test_12000_manos_aleatorias_conservan_fichas_y_coinciden_con_el_reparto_independiente() -> None:
    rng = random.Random(808)
    seen = {"side": 0, "split": 0, "showdown": 0, "uncontested": 0}
    for _ in range(12_000):
        t, stacks = random_hand(rng)
        assert sum(t.final_stacks) == sum(stacks) and min(t.final_stacks) >= 0
        contrib = [s.total for s in t.seats]
        folded = [s.folded for s in t.seats]
        alive = [s.index for s in t.seats if not s.folded]
        scores = {i: best(t.seats[i].hole + t.board)[0] for i in alive} if len(alive) > 1 else {}
        won = VP.pots_won(contrib, folded, scores, t.button)
        assert [s.won for s in t.seats] == won, (t.log, contrib, folded)
        assert all(p.winners and set(p.winners) <= set(p.eligible) for p in t.pots)
        seen["side"] += len(t.pots) > 1
        seen["split"] += any(len(p.winners) > 1 for p in t.pots)
        seen["showdown"] += t.showdown
        seen["uncontested"] += not t.showdown
        # reproducir la mano con sus acciones da exactamente lo mismo
        again = Hand(list(t.deck), list(stacks), t.button, 10, 20)
        for e in t.log:
            if e["action"] not in ("small_blind", "big_blind"):
                again.act(e["seat"], e["action"], e["to"] if e["action"] in ("bet", "raise") else None)
        assert again.final_stacks == t.final_stacks and again.log == t.log
    assert min(seen.values()) > 100, seen
