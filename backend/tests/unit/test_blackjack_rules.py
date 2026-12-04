"""H5 · BLACKJACK: reglas, puntuación, pagos y casos límite, con barajas CONTROLADAS (solo en tests). Orden de reparto:
jugador, crupier (visible), jugador, crupier (oculta); después, las cartas que cada acción vaya pidiendo."""

import importlib.util
import json
import random
from collections import Counter
from pathlib import Path

import pytest

from app.modules.game_engine.rng import SecureRng
from app.modules.games.blackjack.game import BlackjackGame, BlackjackParams
from app.modules.games.blackjack.rules import (
    MAX_HANDS,
    RANK_CHARS,
    SHOE_SIZE,
    SUIT_CHARS,
    Table,
    card_code,
    card_points,
    hand_value,
    is_natural,
    rank_of,
)
from tests.stats import ALPHA, chi2_gof, z_two_sided_p
from tests.synthetic_games import ScriptedEntropy

FILLER = "2C 3D 4H 5S 6C 7D 8H 9S TC JD QH KS AC " * 30


def C(text: str) -> list[int]:
    return [RANK_CHARS.index(t[0]) + 13 * SUIT_CHARS.index(t[1]) for t in text.split()]


def T(deal: str, bet: int = 100) -> Table:
    return Table(shoe=C(deal) + C(FILLER), bet=bet)


def run(deal: str, *actions: str, bet: int = 100) -> Table:
    t = T(deal, bet)
    for a in actions:
        t.apply(a)
    return t


# ------------------------------------------------------------------------------------------------ cartas y puntuación
def test_la_baraja_tiene_312_cartas_y_codigos_unicos() -> None:
    assert SHOE_SIZE == 312 and len({card_code(c) for c in range(52)}) == 52
    assert [card_code(c) for c in (0, 12, 13, 25, 51)] == ["AC", "KC", "AD", "KD", "KS"]
    assert [rank_of(c) for c in C("AC 2C TC JC QC KC")] == [1, 2, 10, 11, 12, 13]
    assert [card_points(c) for c in C("AC 2C 9C TC JC QC KC")] == [1, 2, 9, 10, 10, 10, 10]


@pytest.mark.parametrize(
    ("cards", "total", "soft"),
    [
        ("AC KD", 21, True), ("AC AD", 12, True), ("AC AD AH", 13, True), ("AC 5D", 16, True), ("AC 5D TC", 16, False),
        ("AC AD 9H", 21, True), ("AC AD 9H 5S", 16, False), ("KC QD 5S", 25, False), ("9C 9D 3S", 21, False),
        ("2C 3D", 5, False), ("AC 6D", 17, True), ("AC 6D 5C", 12, False), ("TC 6D AH", 17, False),
        ("AC AD AH AS", 14, True), ("AC AD AH AS 7C", 21, True), ("5C 5D AH", 21, True),
    ],
)  # fmt: skip
def test_puntuacion_con_el_as_flexible(cards: str, total: int, soft: bool) -> None:
    assert hand_value(C(cards)) == (total, soft)


def test_blackjack_natural_solo_con_dos_cartas() -> None:
    assert is_natural(C("AC KD")) and is_natural(C("TH AS")) and is_natural(C("AC QD"))
    assert not is_natural(C("AC 5D 5C")) and not is_natural(C("7C 7D 7H")) and not is_natural(C("KC QD"))


# ------------------------------------------------------------------------------------------------ Blackjack natural y empates
def test_blackjack_natural_paga_3_a_2_y_termina_al_repartir() -> None:
    t = T("AS 6D KH 9C")  # jugador A+K, crupier 6 (sin comprobación de Blackjack)
    assert t.finished and t.legal == []
    h = t.hands[0]
    assert (h.outcome, h.payout, h.natural) == ("blackjack", 250, True)  # apuesta + 1,5 x apuesta = 100 + 150
    assert t.total_wagered() == 100 and t.gross() == 250 and len(t.dealer) == 2 and t.pos == 4  # el crupier no pide


@pytest.mark.parametrize(("bet", "paid"), [(100, 250), (102, 255), (5000, 12500), (200, 500), (3500, 8750)])
def test_el_3_a_2_es_exacto_con_cantidades_pares(bet: int, paid: int) -> None:
    assert T("AS 6D KH 9C", bet).hands[0].payout == paid == bet * 5 // 2
    assert bet * 5 % 2 == 0


def test_la_apuesta_impar_o_no_positiva_se_rechaza() -> None:
    for bad in (99, 101, 0, -2, 1):
        with pytest.raises(ValueError):
            T("AS 6D KH 9C", bad)


def test_blackjack_del_jugador_y_del_crupier_es_empate() -> None:
    for deal in ("AS AD KH KC", "KS AD AH KC", "AS TD KH AC"):  # crupier con A visible o carta de valor 10 visible
        t = T(deal)
        h = t.hands[0]
        assert t.finished and t.dealer_blackjack and (h.outcome, h.payout) == ("push", 100), deal


def test_blackjack_del_crupier_con_as_visible_y_mano_normal_pierde_sin_decisiones() -> None:
    t = T("TS AD 9H KC")  # jugador 19; crupier A + K
    assert t.finished and t.dealer_blackjack and t.legal == []
    assert (t.hands[0].outcome, t.hands[0].payout) == ("lose", 0) and t.total_wagered() == 100


def test_el_crupier_comprueba_con_diez_visible_y_con_as_y_no_con_otras_cartas() -> None:
    assert T("9S TD 8H AC").finished  # visible 10, oculta A => Blackjack, la ronda ya terminó
    assert not T(
        "9S 9D 8H AC"
    ).finished  # visible 9: aunque la oculta sea As no hay comprobación (no puede ser Blackjack)
    t = T("9S AD 8H 5C")  # visible As pero sin Blackjack: la partida continúa
    assert not t.finished and not t.dealer_blackjack and t.legal == ["HIT", "STAND", "DOUBLE"]


def test_un_21_tras_dividir_no_es_blackjack_y_paga_1_a_1() -> None:
    # A,A divididos: cada As recibe K => 21 con dos cartas pero NO natural. Crupier 9+9 = 18 => gana 1:1
    t = run("AS 9D AH 9C KC KD", "SPLIT")
    assert t.finished
    assert [(h.total, h.natural, h.outcome, h.payout) for h in t.hands] == [
        (21, False, "win", 200),
        (21, False, "win", 200),
    ]
    assert t.total_wagered() == 200 and t.gross() == 400


def test_un_21_con_tres_cartas_tampoco_es_blackjack() -> None:
    t = run("5S 9D 6H 8C TC", "HIT")  # 5+6+10 = 21; crupier 17
    assert t.hands[0].total == 21 and t.finished and not t.hands[0].natural
    assert (t.hands[0].outcome, t.hands[0].payout) == ("win", 200)


# ------------------------------------------------------------------------------------------------ pedir, plantarse y resultados
def test_victoria_derrota_y_empate_con_17_del_crupier() -> None:
    assert run("TS 7D 9H TC", "STAND").hands[0].payout == 200  # 19 vs 17
    assert run("TS 7D 7H TC", "STAND").hands[0].payout == 100  # 17 vs 17
    assert run("TS 7D 6H TC", "STAND").hands[0].outcome == "lose"  # 16 vs 17


def test_pasarse_de_21_pierde_aunque_el_crupier_tambien_se_pase() -> None:
    t = run("TS 6D 6H 7C KD", "HIT")  # jugador 10+6+10 = 26 (bust); el crupier no necesita jugar
    h = t.hands[0]
    assert (h.outcome, h.payout, h.bust) == ("bust", 0, True)
    assert len(t.dealer) == 2  # no pidió: todas las manos se pasaron


def test_crupier_se_pasa_y_el_jugador_con_16_gana() -> None:
    t = run("TS 6D 6H TC KD", "STAND")  # jugador 16, crupier 6+10=16 pide K => 26
    assert t.dealer == C("6D TC KD") and (t.hands[0].outcome, t.hands[0].payout) == ("win", 200)


def test_el_crupier_se_planta_en_17_suave_s17() -> None:
    t = run("TS 6D 9H AC", "STAND")  # crupier A+6 = 17 suave: SE PLANTA (S17)
    assert t.dealer == C("6D AC") and t.pos == 4 and t.hands[0].outcome == "win"  # 19 > 17
    t2 = run("TS 6D 8H AC", "STAND")  # 18 vs 17 suave
    assert len(t2.dealer) == 2 and t2.hands[0].outcome == "win"


def test_el_crupier_pide_con_16_y_con_17_duro_se_planta_y_con_suave_16_pide() -> None:
    t = run("TS 5D 8H TC 5H", "STAND")  # 15 duro: pide 5 => 20
    assert t.dealer == C("5D TC 5H") and hand_value(t.dealer)[0] == 20
    t2 = run("TS 5D 8H AC KS", "STAND")  # A+5 = 16 suave: pide K => 16 duro... sigue (6+10)=16 => pide de nuevo
    assert hand_value(t2.dealer)[0] >= 17 and len(t2.dealer) >= 3
    t3 = run("TS TD 8H 7C", "STAND")  # 17 duro: se planta
    assert len(t3.dealer) == 2


def test_el_jugador_con_21_se_planta_automaticamente() -> None:
    t = run("5S 6D 6H TC KC", "HIT")  # 5+6+K = 21 => se planta solo; termina la ronda
    assert t.hands[0].total == 21 and t.finished and t.acts == ["HIT"]


def test_acciones_ilegales_y_despues_del_final_se_rechazan() -> None:
    t = T("TS 6D 5H 7C")
    for bad in ("SPLIT", "hit", "SURRENDER", "INSURANCE", ""):
        with pytest.raises(ValueError):
            t.apply(bad)
    t.apply("STAND")
    assert t.finished
    for any_action in ("HIT", "STAND", "DOUBLE", "SPLIT"):
        with pytest.raises(ValueError):
            t.apply(any_action)


# ------------------------------------------------------------------------------------------------ doblar
def test_doblar_paga_el_doble_en_victoria_y_devuelve_el_doble_en_empate() -> None:
    win = run("5S 6D 6H TC 9D", "DOUBLE")  # jugador 20; crupier 6+10 = 16 -> pide (filler 2C) -> 18 -> se queda
    assert win.hands[0].total == 20 and win.dealer == C("6D TC 2C") and win.hands[0].payout == 400
    assert win.hands[0].doubled and win.total_wagered() == 200 and win.extra == [("double", 0, 100)]
    tie = run("5S TD 6H 8C 7D", "DOUBLE")  # jugador 5+6+7 = 18; crupier 10+8 = 18
    assert (
        tie.hands[0].total == 18
        and tie.dealer == C("TD 8C")
        and (tie.hands[0].outcome, tie.hands[0].payout) == ("push", 200)
    )
    loss = run("5S TD 6H 9C 2D", "DOUBLE")  # jugador 13; crupier 19
    assert (loss.hands[0].outcome, loss.hands[0].payout) == ("lose", 0) and loss.total_wagered() == 200


def test_doblar_y_pasarse_pierde_la_apuesta_doble() -> None:
    t = run("TS 6D 6H 7C KD", "DOUBLE")  # 16 + K = 26
    assert (
        t.hands[0].bust
        and t.hands[0].payout == 0
        and t.total_wagered() == 200
        and t.gross() == 0
        and len(t.dealer) == 2
    )


def test_no_se_puede_doblar_con_mas_de_dos_cartas() -> None:
    t = run("2S 6D 3H 7C 2D", "HIT")  # 2+3+2 = 7, sigue
    assert "DOUBLE" not in t.legal and "SPLIT" not in t.legal
    with pytest.raises(ValueError):
        t.apply("DOUBLE")


# ------------------------------------------------------------------------------------------------ dividir
def test_dividir_pareja_reparte_una_carta_a_cada_mano_y_resuelve_por_separado() -> None:
    # 8,8 vs 6: split => izquierda 8+TC=18 (se queda), derecha 8+3=11.. luego juega
    t = run("8S 6D 8H 9C TC 3C", "SPLIT")
    assert t.extra == [("split", 0, 100)] and len(t.hands) == 2
    assert [card_code(c) for c in t.hands[0].cards] == ["8S", "TC"] and [card_code(c) for c in t.hands[1].cards] == [
        "8H",
        "3C",
    ]
    assert t.active == 0 and t.legal == ["HIT", "STAND", "DOUBLE"]
    t.apply("STAND")  # 18
    assert t.active == 1 and not t.finished
    t.apply("DOUBLE")  # 11 + carta del filler (2C) = 13
    assert t.finished and t.total_wagered() == 100 + 200
    assert [t.stake(h) for h in t.hands] == [100, 200]


def test_se_permite_doblar_despues_de_dividir_pero_no_ases() -> None:
    t = run("8S 6D 8H 9C TC 3C", "SPLIT")
    assert "DOUBLE" in t.legal  # DAS
    a = run("AS 9D AH 9C 5C 4C", "SPLIT")  # ases: una carta y se plantan
    assert a.finished and [len(h.cards) for h in a.hands] == [2, 2] and a.extra == [("split", 0, 100)]
    assert all(h.aces_split for h in a.hands)


def test_dividir_ases_solo_una_carta_y_no_se_vuelve_a_dividir() -> None:
    t = T("AS 6D AH 9C AC AD")  # tras dividir llegan otros dos ases: NO se vuelve a dividir
    t.apply("SPLIT")
    assert t.finished and len(t.hands) == 2 and t.hands[0].cards == C("AS AC") and t.hands[1].cards == C("AH AD")
    assert len(t.extra) == 1  # solo una división
    with pytest.raises(ValueError):
        t.apply("SPLIT")


def test_hasta_cuatro_manos_y_no_mas() -> None:
    t = T("8S 6D 8H 9C 8D 8C 8S 8H 8D 8C")  # cada carta repartida tras dividir es otro 8: se puede volver a dividir
    seen = 0
    while "SPLIT" in t.legal:
        t.apply("SPLIT")
        seen += 1
        assert len(t.hands) <= MAX_HANDS
    assert len(t.hands) == MAX_HANDS and seen == 3 and "SPLIT" not in t.legal
    assert t.total_wagered() == 400 and [e[0] for e in t.extra] == ["split"] * 3
    with pytest.raises(ValueError):
        t.apply("SPLIT")


def test_solo_se_divide_el_mismo_rango() -> None:
    assert "SPLIT" not in T("KS 6D QH 9C").legal  # K y Q no son pareja (decisión documentada)
    assert (
        "SPLIT" in T("KS 6D KH 9C").legal
        and "SPLIT" in T("2S 6D 2H 9C").legal
        and "SPLIT" not in T("8S 6D 9H 9C").legal
    )


def test_cada_mano_dividida_se_liquida_por_separado() -> None:
    # 7,7 vs 10 visible (9 oculta => 19): izq 7+8=15 (pierde), der 7+K=17 (pierde)... usamos crupier 16 para variedad
    t = run("7S 6D 7H TC 8C KC", "SPLIT", "STAND", "STAND")  # crupier 6+10 = 16 pide 2C = 18
    outcomes = [(h.total, h.outcome, h.payout) for h in t.hands]
    assert outcomes == [(15, "lose", 0), (17, "lose", 0)] and t.gross() == 0 and t.total_wagered() == 200
    mixed = run("9S 6D 9H TC TC 8C", "SPLIT", "STAND", "STAND")  # 19 y 17 vs 16+2=18
    assert [(h.total, h.outcome, h.payout) for h in mixed.hands] == [(19, "win", 200), (17, "lose", 0)]
    assert mixed.gross() == 200 and mixed.total_wagered() == 200  # neto 0


def test_si_todas_las_manos_se_pasan_el_crupier_no_pide() -> None:
    z = run("TS 6D TH TC 5C 5C KD KH", "SPLIT")  # 10,10 -> manos [T,5] y [T,5]
    assert len(z.hands) == 2
    for _ in range(2):
        z.apply("HIT")  # 15 + K = 25 en cada mano
    assert z.finished and all(h.bust for h in z.hands) and len(z.dealer) == 2 and z.gross() == 0


# ------------------------------------------------------------------------------------------------ información oculta y estado
def test_la_vista_publica_nunca_muestra_la_carta_oculta_ni_las_futuras_y_no_filtra_la_baraja() -> None:
    t = T("9S 6D 8H 4C")  # oculta 4C; siguientes: filler
    view = t.public()
    text = json.dumps(view)
    assert (
        view["phase"] == "player_turn" and view["dealer"]["cards"] == ["6D"] and view["dealer"]["hole_hidden"] is True
    )
    assert "4C" not in text and "shoe" not in view and "hole" not in view and "deck" not in view
    assert view["dealer"]["total"] == 6 and "blackjack" not in view["dealer"]
    t.apply("STAND")
    final = t.public()
    assert final["phase"] == "finished" and len(final["dealer"]["cards"]) >= 2 and "4C" in json.dumps(final)


def test_transcripcion_solo_al_terminar() -> None:
    t = T("9S 6D 8H 4C")
    with pytest.raises(ValueError):
        t.transcript()
    t.apply("STAND")
    tr = t.transcript()
    assert (
        tr["variant"] == "bj6_s17" and tr["actions"] == ["STAND"] and tr["wagered"] == 100 and tr["payout"] == t.gross()
    )
    assert tr["cards_dealt"] == t.pos and tr["hands"][0]["outcome"] in {"win", "lose", "push"}


# ------------------------------------------------------------------------------------------------ propiedades (barajas aleatorias, solo tests)
def policy(t: Table, rng: random.Random) -> str:
    legal = t.legal
    hand = t.hands[t.active]
    if "SPLIT" in legal and rng.random() < 0.5:
        return "SPLIT"
    if "DOUBLE" in legal and rng.random() < 0.25:
        return "DOUBLE"
    return "HIT" if hand.total < 17 and rng.random() < 0.8 else "STAND"


def test_invariantes_en_miles_de_partidas_aleatorias() -> None:
    rng = random.Random(20261124)  # solo para generar casos de prueba
    for _ in range(4000):
        shoe = [c % 52 for c in range(SHOE_SIZE)]
        rng.shuffle(shoe)
        t = Table(shoe=shoe, bet=rng.choice([100, 150, 400, 5000]))
        while not t.finished:
            t.apply(policy(t, rng))
        tr = t.transcript()
        used = sum(len(h["cards"]) for h in tr["hands"]) + len(tr["dealer"]["cards"])
        assert used == tr["cards_dealt"] == t.pos <= 100
        assert (
            tr["wagered"]
            == sum(h["stake"] for h in tr["hands"])
            == t.bet * (len(tr["hands"]) + sum(1 for h in tr["hands"] if h["doubled"]))
        )
        assert tr["payout"] == sum(h["payout"] for h in tr["hands"]) >= 0 and len(tr["hands"]) <= MAX_HANDS
        assert tr["wagered"] == t.bet + sum(e[2] for e in t.extra)
        for h in tr["hands"]:
            assert h["outcome"] in {"blackjack", "win", "push", "lose", "bust"}
            assert h["payout"] in {0, h["stake"], 2 * h["stake"], h["stake"] * 5 // 2}
            assert (h["outcome"] == "blackjack") == (h["natural"] and h["payout"] > h["stake"])
            if h["outcome"] == "bust":
                assert h["total"] > 21 and h["payout"] == 0
            if h["natural"]:
                assert len(h["cards"]) == 2 and not h["from_split"] and tr["actions"] == []


def tool():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "verify_blackjack", Path(__file__).resolve().parents[2] / "tools" / "verify_blackjack.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("verificador no encontrado")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_reimplementacion_independiente_coincide_en_decenas_de_miles_de_partidas() -> None:
    """Prueba DIFERENCIAL: las reglas de la aplicación y las del verificador independiente (otro código, otro estilo)
    producen exactamente la misma transcripción (cartas, manos, crupier, pagos) para las mismas barajas y decisiones."""
    other = tool()
    rng = random.Random(5150)
    kinds: Counter[str] = Counter()
    for _ in range(30000):
        shoe = [c % 52 for c in range(SHOE_SIZE)]
        rng.shuffle(shoe)
        bet = rng.choice([100, 102, 250, 5000])
        t = Table(shoe=list(shoe), bet=bet)
        while not t.finished:
            t.apply(policy(t, rng))
        mine = t.transcript()
        theirs = other.play(shoe, bet, mine["actions"])
        assert mine == theirs
        for h in mine["hands"]:
            kinds[h["outcome"]] += 1
        kinds["split"] += sum(1 for a in mine["actions"] if a == "SPLIT")
        kinds["double"] += sum(1 for h in mine["hands"] if h["doubled"])
    assert all(
        kinds[k] > 100 for k in ("blackjack", "win", "push", "lose", "bust", "split", "double")
    )  # cubrió todos los casos


# ------------------------------------------------------------------------------------------------ barajado (CSPRNG de H3)
def test_el_barajado_con_fuente_guionizada_es_fisher_yates_exacto() -> None:
    game = BlackjackGame()
    needed = sum(2 if i + 1 > 256 else 1 for i in range(311, 0, -1))  # bytes que pide cada randbelow(i + 1)
    shoe = game.new_shoe(
        BlackjackParams(), SecureRng(ScriptedEntropy(bytes(needed)))
    )  # siempre j = 0: rotación determinista
    base = [c % 52 for c in range(SHOE_SIZE)]
    expected = list(base)
    for i in range(len(expected) - 1, 0, -1):
        expected[i], expected[0] = expected[0], expected[i]
    assert shoe == expected and sorted(shoe) == sorted(base)


def test_cada_baraja_real_tiene_312_cartas_6_de_cada_una() -> None:
    from app.modules.game_engine.rng import production_rng

    game = BlackjackGame()
    for _ in range(20):
        shoe = game.new_shoe(BlackjackParams(), production_rng())
        assert len(shoe) == 312 and Counter(shoe) == Counter({c: 6 for c in range(52)})


def test_el_barajado_real_es_uniforme_primera_carta_y_pareja_inicial() -> None:
    """H0: la carta de la posición 0 es uniforme sobre 52 cartas y P(rangos de las dos primeras iguales) = 23/311.
    N = 7.000 barajados; alfa = 1e-9 (tests/stats.py)."""
    from app.modules.game_engine.rng import production_rng

    game, rng = BlackjackGame(), production_rng()
    n = 7000
    first: Counter[int] = Counter()
    same = 0
    last: Counter[int] = Counter()
    for _ in range(n):
        shoe = game.new_shoe(BlackjackParams(), rng)
        first[shoe[0]] += 1
        last[shoe[-1]] += 1
        same += rank_of(shoe[0]) == rank_of(shoe[1])
    for counts in (first, last):
        _s, df, p = chi2_gof(counts, {c: 1 / 52 for c in range(52)}, n)  # type: ignore[arg-type]
        assert df == 51 and p > ALPHA, p
    expected = 23 / 311
    z = (same / n - expected) / ((expected * (1 - expected) / n) ** 0.5)
    assert z_two_sided_p(z) > ALPHA, (same / n, expected)
