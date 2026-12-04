"""H7 · Blackjack `bj6_s17_value_split`: se dividen cartas del mismo VALOR. La variante `bj6_s17` queda intacta."""

import importlib.util
import itertools
import random
from collections import Counter
from pathlib import Path

import pytest

from app.modules.game_engine.contract import GameStatus
from app.modules.game_engine.registry import get_registry
from app.modules.games.blackjack.game import BlackjackGame, BlackjackParams, ValueSplitBlackjackGame
from app.modules.games.blackjack.rules import (
    RANK_CHARS,
    RANK_SPLIT,
    SHOE_SIZE,
    VALUE_SPLIT,
    Table,
    splittable,
)
from tests.blackjack_helpers import FILLER, cards
from tests.unit.test_blackjack_rules import policy, tool

# Huella publicada en H5 (tabla game_versions): si cambia, se habría modificado una variante inmutable.
H5_SPEC_HASH = "d3b54e8c8cc1d0373279cc9d6dc2d637fdac8171a9432d2948d31ac403ef3dc9"
FIVE_NINE = "5C 9D"  # relleno neutro


def table(first: str, second: str, variant: str = VALUE_SPLIT, rest: str = "", up: str = "9H", hole: str = "8S",
          bet: int = 100) -> Table:  # fmt: skip
    """Reparto: jugador, crupier visible, jugador, oculta; después `rest` y relleno."""
    return Table(shoe=cards(f"{first} {up} {second} {hole} {rest}") + cards(FILLER), bet=bet, variant=variant)


# ------------------------------------------------------------------------------------------------ la tabla del encargo
@pytest.mark.parametrize(
    ("first", "second", "allowed"),
    [
        ("TC", "KD", True),
        ("QH", "JS", True),
        ("TD", "JC", True),
        ("KS", "QD", True),
        ("8C", "8H", True),
        ("5D", "5S", True),
        ("7C", "7D", True),
        ("AS", "AH", True),
        ("9C", "TD", False),
        ("8H", "9S", False),
        ("AC", "TH", False),
    ],
)
def test_ejemplos_obligatorios_en_ambos_ordenes(first: str, second: str, allowed: bool) -> None:
    for a, b in ((first, second), (second, first)):
        t = table(a, b)
        if a[0] == "A" and b[0] == "T" or a[0] == "T" and b[0] == "A":
            assert t.finished and t.legal == []  # As + 10 es Blackjack natural: no hay decisión que tomar
            continue
        assert ("SPLIT" in t.legal) is allowed, (a, b, t.legal)


def test_todas_las_169_parejas_de_rangos() -> None:
    value = {r: min(i + 1, 10) for i, r in enumerate(RANK_CHARS)}
    for a, b in itertools.product(RANK_CHARS, repeat=2):
        x, y = cards(f"{a}C {b}D")
        assert splittable(x, y, VALUE_SPLIT) is (value[a] == value[b]), (a, b)
        assert splittable(x, y, RANK_SPLIT) is (a == b), (a, b)
    assert (
        sum(splittable(*cards(f"{a}C {b}D"), VALUE_SPLIT) for a, b in itertools.product(RANK_CHARS, repeat=2)) == 9 + 16
    )


@pytest.mark.parametrize(("first", "second"), [("TC", "KD"), ("QH", "JS"), ("TD", "JC"), ("KS", "QD")])
def test_la_variante_antigua_sigue_sin_dividir_figuras_distintas(first: str, second: str) -> None:
    old = table(first, second, RANK_SPLIT)
    assert "SPLIT" not in old.legal
    with pytest.raises(ValueError, match="no permitida"):
        old.apply("SPLIT")
    assert old.acts == [] and old.extra == []


@pytest.mark.parametrize(("first", "second"), [("9C", "TD"), ("8H", "9S"), ("2C", "3D"), ("AC", "5H"), ("6S", "KD")])
def test_intentar_dividir_valores_distintos_falla_sin_cobrar(first: str, second: str) -> None:
    t = table(first, second)
    with pytest.raises(ValueError, match="no permitida"):
        t.apply("SPLIT")
    assert t.extra == [] and t.total_wagered() == 100 and len(t.hands) == 1


def test_variante_desconocida_se_rechaza() -> None:
    with pytest.raises(ValueError, match="desconocida"):
        table("8C", "8D", "bj6_s17_libre")


# ------------------------------------------------------------------------------------------------ divisiones sucesivas
def test_hasta_cuatro_manos_mezclando_dieces_y_figuras() -> None:
    # K+Q -> (K, J) y (Q, ...) -> vuelve a dividir hasta 4 manos y no más
    t = table("KC", "QD", rest="JH TS QC KH TD JC")
    assert "SPLIT" in t.legal
    t.apply("SPLIT")  # K J | Q T
    assert [len(h.cards) for h in t.hands] == [2, 2] and "SPLIT" in t.legal
    t.apply("SPLIT")  # K Q | J K | Q T
    assert len(t.hands) == 3 and "SPLIT" in t.legal
    t.apply("SPLIT")
    assert len(t.hands) == 4 and "SPLIT" not in t.legal
    with pytest.raises(ValueError, match="no permitida"):
        t.apply("SPLIT")
    assert [w[0] for w in t.extra] == ["split"] * 3 and t.total_wagered() == 400


def test_dividir_ases_una_carta_por_mano_sin_redividir_ni_doblar() -> None:
    t = table("AS", "AH", rest="AD KC")
    assert "SPLIT" in t.legal
    t.apply("SPLIT")  # A A | A K: ni siquiera la nueva pareja de ases se puede volver a dividir
    assert t.finished and [len(h.cards) for h in t.hands] == [2, 2] and t.total_wagered() == 200
    assert [a for a in t.acts] == ["SPLIT"] and all(not h.doubled for h in t.hands)


def test_21_tras_dividir_paga_1_a_1_y_nunca_3_a_2() -> None:
    # dos dieces; a cada uno le cae un As: dos 21 que NO son Blackjack natural. Crupier 17.
    t = table("KC", "QD", rest="AH AS")
    t.apply("SPLIT")
    assert t.finished
    assert [(h.total, h.outcome, h.payout, h.natural) for h in t.hands] == [(21, "win", 200, False)] * 2
    assert t.gross() == 400 and t.total_wagered() == 400 - 200


def test_cada_mano_dividida_se_liquida_por_separado_con_doblaje() -> None:
    # T+J (crupier 17). Mano 1: T+9 = 19 (plantarse, gana). Mano 2: J+6 -> doblar con 2 = 18 (gana el doble).
    t = table("TC", "JD", rest="9H 6S 2C", up="9H", hole="8S")
    t.apply("SPLIT")
    t.apply("STAND")
    assert "DOUBLE" in t.legal
    t.apply("DOUBLE")
    assert t.finished
    assert [(h.total, t.stake(h), h.payout, h.outcome) for h in t.hands] == [
        (19, 100, 200, "win"),
        (18, 200, 400, "win"),
    ]
    assert t.total_wagered() == 300 and t.gross() == 600
    assert [(k, i, a) for k, i, a in t.extra] == [("split", 0, 100), ("double", 1, 100)]


def test_la_vista_en_curso_sigue_ocultando_la_carta_del_crupier() -> None:
    t = table("KC", "QD")
    t.apply("SPLIT")
    if not t.finished:
        view = t.public()
        assert view["variant"] == VALUE_SPLIT and view["dealer"]["hole_hidden"] and len(view["dealer"]["cards"]) == 1


# ------------------------------------------------------------------------------------------------ verificación independiente
def test_diferencial_30000_partidas_con_la_reimplementacion_independiente() -> None:
    other = tool()
    rng = random.Random(7777)
    seen: Counter[str] = Counter()
    for _ in range(30000):
        shoe = [c % 52 for c in range(SHOE_SIZE)]
        rng.shuffle(shoe)
        t = Table(shoe=list(shoe), bet=rng.choice([100, 102, 5000]), variant=VALUE_SPLIT)
        mixed = False
        while not t.finished:
            action = "SPLIT" if "SPLIT" in t.legal and rng.random() < 0.8 else policy(t, rng)
            if action == "SPLIT":
                a, b = t.hands[t.active].cards
                mixed = mixed or a % 13 != b % 13
            t.apply(action)
        mine = t.transcript()
        assert mine == other.play(shoe, mine["bet"], mine["actions"], VALUE_SPLIT)
        seen["mixed_split"] += mixed
        seen["four_hands"] += len(mine["hands"]) == 4
    assert seen["mixed_split"] > 500 and seen["four_hands"] > 20, seen


def test_el_verificador_distingue_las_variantes() -> None:
    other = tool()
    shoe = cards("KC 9H QD 8S 5C 6D") + cards(FILLER)
    new = other.play(shoe, 100, ["SPLIT", "STAND", "STAND"], VALUE_SPLIT)
    assert new["variant"] == VALUE_SPLIT and len(new["hands"]) == 2
    with pytest.raises(ValueError, match="no permitida"):
        other.play(shoe, 100, ["SPLIT", "STAND", "STAND"], RANK_SPLIT)


# ------------------------------------------------------------------------------------------------ versionado
def test_bj6_s17_conserva_su_especificacion_exacta_y_queda_sin_apuestas_nuevas() -> None:
    reg = get_registry()
    variants = {g.spec.variant_id: g for g in reg.all() if g.spec.game_id == "blackjack"}
    assert set(variants) == {RANK_SPLIT, VALUE_SPLIT}
    old, new = variants[RANK_SPLIT], variants[VALUE_SPLIT]
    assert old.spec.spec_hash().hex() == H5_SPEC_HASH == BlackjackGame().spec.spec_hash().hex()
    assert old.spec.status == GameStatus.DISABLED and new.spec.status == GameStatus.AVAILABLE
    assert new.spec.rules_version == "2.0.0" and new.spec.spec_hash() != old.spec.spec_hash()
    assert [s.variant_id for s in reg.public_catalog() if s.game_id == "blackjack"] == [VALUE_SPLIT]
    same = {k: v for k, v in old.spec.math.items() if k != "split"}
    assert same == {k: v for k, v in new.spec.math.items() if k != "split"}  # pagos y reglas restantes idénticos
    assert (old.spec.min_bet, old.spec.max_bet, old.spec.paytable_version) == (
        new.spec.min_bet,
        new.spec.max_bet,
        new.spec.paytable_version,
    )


def test_la_baraja_es_la_misma_en_ambas_variantes() -> None:
    """La nueva regla no toca el generador: con los mismos bytes, ambas variantes barajan igual."""
    from app.modules.game_engine.rng import SecureRng

    class Counter_:  # noqa: N801
        def __init__(self) -> None:
            self.i = 0

        def read(self, n: int) -> bytes:
            self.i += 1
            return (self.i * 2654435761 % (1 << (8 * n))).to_bytes(n, "big")

    a = BlackjackGame().new_shoe(BlackjackParams(), SecureRng(Counter_()))
    b = ValueSplitBlackjackGame().new_shoe(BlackjackParams(), SecureRng(Counter_()))
    assert a == b


def math_tool():  # type: ignore[no-untyped-def]
    path = Path(__file__).resolve().parents[2] / "tools" / "blackjack_math.py"
    spec = importlib.util.spec_from_file_location("bjmath", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("herramienta no encontrada")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_con_la_estrategia_de_referencia_la_nueva_regla_no_cambia_el_resultado() -> None:
    """La estrategia de referencia NUNCA divide dieces: la regla nueva solo AÑADE una opción, así que con las mismas
    barajas el resultado es idéntico. (Quien divida dieces distintos juega distinto: ver la prueba siguiente.)"""
    m = math_tool()
    assert m.SPLIT_CHART[10] == set()
    assert m.simulate(15000, seed=11, variant=RANK_SPLIT) == m.simulate(15000, seed=11, variant=VALUE_SPLIT)


@pytest.mark.parametrize("up", range(2, 12))
def test_dividir_dos_dieces_vale_menos_que_plantarse_en_20_contra_cualquier_carta(up: int) -> None:
    """Valor esperado exacto (baraja infinita) de plantarse con 20 frente a dividir (cota superior: cada mano nueva se
    juega de forma óptima, sin re-dividir). La nueva opción no es ventajosa para el jugador."""
    m = math_tool()
    u = 1 if up == 11 else up
    stand = m._stand_exact(20, u)
    one = 0
    for value, p in m.P_CARD.items():
        hard, ace = 10 + value, value == 1
        best = max(m.hit_value(hard, ace, u), m.double_ev(hard, ace, u))
        one += p * best
    assert 2 * one < stand
