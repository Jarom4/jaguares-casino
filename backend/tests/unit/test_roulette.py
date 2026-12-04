"""H6 · Ruleta europea: mesa, pagos, matemática EXACTA (independiente de cualquier prueba estadística) y sorteo sin sesgo."""

import importlib.util
import itertools
import random
from collections import Counter
from fractions import Fraction
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.modules.game_engine.analysis import analyze
from app.modules.game_engine.rng import SecureRng, production_rng
from app.modules.games.roulette.game import (
    NET_ODDS,
    RED,
    SELECTIONS,
    WHEEL,
    RouletteGame,
    RouletteParams,
    color_of,
    covered,
    net_odds,
    selection_return,
)

GAME = RouletteGame()
ALL_KEYS = sorted(SELECTIONS)


def tool():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(
        "vr", Path(__file__).resolve().parents[2] / "tools" / "verify_roulette.py"
    )
    if spec is None or spec.loader is None:
        raise RuntimeError("verificador no encontrado")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


INDEPENDENT = tool().table()


def params(bets: dict[str, int]) -> RouletteParams:
    return RouletteParams(bets=bets)


# ------------------------------------------------------------------------------------------------ rueda y mesa
def test_la_rueda_europea_tiene_37_casillas_un_solo_cero_y_18_rojos_18_negros() -> None:
    assert sorted(WHEEL) == list(range(37)) and WHEEL[0] == 0
    colors = Counter(color_of(n) for n in range(37))
    assert colors == {"red": 18, "black": 18, "green": 1} and color_of(0) == "green" and len(RED) == 18
    # En la rueda física los colores alternan (salvo alrededor del cero).
    ring = [color_of(n) for n in WHEEL[1:]]
    assert all(a != b for a, b in itertools.pairwise(ring))


def test_numero_de_selecciones_por_tipo() -> None:
    kinds = Counter(kind for kind, _ in SELECTIONS.values())
    assert kinds == {
        "straight": 37, "split": 60, "street": 14, "corner": 23, "line": 11, "dozen": 3, "column": 3,
        "red": 1, "black": 1, "even": 1, "odd": 1, "low": 1, "high": 1,
    }  # fmt: skip
    assert len(SELECTIONS) == 157


def test_la_mesa_coincide_con_la_reconstruccion_independiente_desde_la_cuadricula() -> None:
    assert set(INDEPENDENT) == set(SELECTIONS)
    for key, (_, numbers) in SELECTIONS.items():
        assert INDEPENDENT[key] == set(numbers), key


def test_apuestas_externas_distribucion_exacta_y_el_cero_no_pertenece_a_ninguna() -> None:
    assert covered("low") == set(range(1, 19)) and covered("high") == set(range(19, 37))
    assert covered("dozen1") == set(range(1, 13)) and covered("dozen3") == set(range(25, 37))
    assert covered("column1") == set(range(1, 37, 3)) and covered("column3") == set(range(3, 37, 3))
    assert covered("even") == set(range(2, 37, 2)) and covered("odd") == set(range(1, 37, 2))
    for outside in ("red", "black", "even", "odd", "low", "high", "dozen1", "dozen2", "dozen3", "column1", "column2",
                    "column3"):  # fmt: skip
        assert 0 not in covered(outside), outside
    for group in (("red", "black"), ("even", "odd"), ("low", "high"), ("dozen1", "dozen2", "dozen3"),
                  ("column1", "column2", "column3")):  # fmt: skip
        union = [n for k in group for n in covered(k)]
        assert sorted(union) == list(range(1, 37)), group


# ------------------------------------------------------------------------------------------------ pagos y matemática
def test_tabla_de_pagos_exigida() -> None:
    assert NET_ODDS == {
        "straight": 35, "split": 17, "street": 11, "corner": 8, "line": 5, "dozen": 2, "column": 2,
        "red": 1, "black": 1, "even": 1, "odd": 1, "low": 1, "high": 1,
    }  # fmt: skip
    assert selection_return("straight:17", 100, 17) == 3_600  # ejemplo del encargo: 3.500 + 100 devueltos
    assert selection_return("straight:17", 100, 18) == 0


@pytest.mark.parametrize("key", ALL_KEYS)
def test_cada_seleccion_en_los_37_resultados_paga_lo_exacto_y_su_rtp_es_36_37(key: str) -> None:
    k = len(covered(key))
    assert net_odds(key) == 36 // k - 1 and 36 % k == 0
    wins = 0
    for number in range(37):
        expected = 100 * (36 // k) if number in INDEPENDENT[key] else 0
        assert selection_return(key, 100, number) == expected
        wins += expected > 0
    assert wins == k
    m = analyze(GAME, params({key: 100}), 100)
    assert m.p_win == Fraction(k, 37) and m.p_lose == Fraction(37 - k, 37) and m.total_probability == 1
    assert m.rtp == Fraction(36, 37) and m.house_edge == Fraction(1, 37)
    assert m.expected_net == Fraction(-100, 37)


def test_el_cero_solo_paga_selecciones_que_lo_incluyen() -> None:
    winners = {k for k in SELECTIONS if selection_return(k, 100, 0)}
    assert winners == {"straight:0", "split:0-1", "split:0-2", "split:0-3", "street:0-1-2", "street:0-2-3",
                       "corner:0-1-2-3"}  # fmt: skip


def test_combinaciones_simultaneas_se_liquidan_como_suma_y_su_rtp_sigue_siendo_36_37() -> None:
    rng = random.Random(2026)
    sel = tool()
    for _ in range(400):
        keys = rng.sample(ALL_KEYS, rng.randint(1, 20))
        bets = {k: rng.randrange(100, 5001) for k in keys}
        p = params(bets)
        total = sum(bets.values())
        GAME.validate_stake(total, p)
        grosses = []
        for number in range(37):
            ev = GAME.evaluate(p, {"number": number})
            gross = GAME.payout(total, p, ev)
            assert gross == sel.gross(bets, number, INDEPENDENT)
            assert gross == sum(ev.details["wins"].values())
            assert ev.outcome == ("win" if gross > total else "push" if gross == total else "lose")
            grosses.append(gross)
        assert Fraction(sum(grosses), 37) == Fraction(36, 37) * total  # exacto para CUALQUIER combinación


def test_todas_las_selecciones_a_la_vez_devuelven_exactamente_36_veces_la_unidad() -> None:
    bets = dict.fromkeys(SELECTIONS, 100)
    p = params(bets)
    for number in range(37):
        gross = GAME.payout(p.total, p, GAME.evaluate(p, {"number": number}))
        assert gross == tool().gross(bets, number, INDEPENDENT)


def test_cobertura_total_con_un_pleno_en_cada_numero_siempre_pierde_una_unidad() -> None:
    p = params({f"straight:{n}": 100 for n in range(37)})
    for number in range(37):
        assert GAME.payout(3_700, p, GAME.evaluate(p, {"number": number})) == 3_600


# ------------------------------------------------------------------------------------------------ validación
@pytest.mark.parametrize(
    "bets",
    [
        {}, {"straight:37": 100}, {"straight:-1": 100}, {"split:1-3": 100}, {"split:2-1": 100}, {"split:3-4": 100},
        {"corner:3-4-6-7": 100}, {"line:2-3-4-5-6-7": 100}, {"street:2-3-4": 100}, {"green": 100}, {"RED": 100},
        {"red": 99}, {"red": 5_001}, {"red": 0}, {"red": -100}, {"red": 100.0}, {"red": "100"}, {"red": True},
    ],
)  # fmt: skip
def test_apuestas_invalidas_rechazadas(bets: dict) -> None:  # type: ignore[type-arg]
    with pytest.raises((ValidationError, ValueError)):
        RouletteParams(bets=bets)


def test_campos_extra_y_total_incoherente_rechazados() -> None:
    with pytest.raises(ValidationError):
        GAME.parse_params({"bets": {"red": 100}, "number": 7})
    p = params({"red": 100, "black": 200})
    for wrong in (100, 200, 299, 301):
        with pytest.raises(ValueError, match="suma"):
            GAME.validate_stake(wrong, p)
    GAME.validate_stake(300, p)


def test_limites_por_seleccion_son_inclusive() -> None:
    assert params({"red": 100, "black": 5_000}).total == 5_100


@pytest.mark.parametrize(
    "raw", [{}, {"number": 37}, {"number": -1}, {"number": "1"}, {"number": True}, {"number": 1.0}]
)
def test_resultado_crudo_invalido(raw: dict) -> None:  # type: ignore[type-arg]
    with pytest.raises(ValueError, match="invalido"):
        GAME.evaluate(params({"red": 100}), raw)


# ------------------------------------------------------------------------------------------------ sorteo sin sesgo
class _Bytes:
    def __init__(self, data: bytes) -> None:
        self.data = bytearray(data)

    def read(self, n: int) -> bytes:
        out, self.data = bytes(self.data[:n]), self.data[n:]
        return out


def test_muestreo_exhaustivo_cada_numero_es_exactamente_equiprobable() -> None:
    """Los 256 bytes posibles: tras enmascarar a 6 bits y rechazar >= 37, cada número sale EXACTAMENTE 4 veces."""
    seen: Counter[int] = Counter()
    rejected = 0
    for byte in range(256):
        if byte & 63 >= 37:
            rejected += 1
            continue
        seen[GAME.draw(params({"red": 100}), SecureRng(_Bytes(bytes([byte]))))["number"]] += 1
    assert set(seen) == set(range(37)) and set(seen.values()) == {4} and rejected == 256 - 148
    # un byte rechazado consume el siguiente (nunca se aplica módulo)
    assert GAME.draw(params({"red": 100}), SecureRng(_Bytes(bytes([37, 63, 12]))))["number"] == 12


def test_el_sorteo_no_depende_de_las_apuestas() -> None:
    data = bytes([5])
    a = GAME.draw(params({"red": 100}), SecureRng(_Bytes(data)))
    b = GAME.draw(params(dict.fromkeys(SELECTIONS, 5_000)), SecureRng(_Bytes(data)))
    assert a == b == {"number": 5}


def test_estadistica_del_generador_de_produccion_chi_cuadrado() -> None:
    """Prueba ESTADÍSTICA (aparte de la matemática exacta): 370.000 giros con os.urandom; chi² con 36 g.l.
    El umbral 85 deja una probabilidad de falso fallo ~ 1e-5."""
    rng = production_rng()
    p = params({"red": 100})
    n = 370_000
    counts = Counter(GAME.draw(p, rng)["number"] for _ in range(n))
    chi2 = sum((counts[i] - n / 37) ** 2 / (n / 37) for i in range(37))
    assert chi2 < 85, chi2
