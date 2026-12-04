"""H9 · VOGEL SLOTS: reglas, evaluación y matemática exacta. Contrastes independientes: el verificador de
`tools/verify_slots.py` (otra implementación) y la enumeración exhaustiva de `tools/slots_enumerate.mjs` (40^5 = 102 400 000
combinaciones; su salida está en `tests/fixtures/slots_enumeracion.json`)."""

import ast
import importlib.util
import inspect
import json
import math
from collections import Counter
from fractions import Fraction
from itertools import product
from pathlib import Path

import pytest

from app.modules.game_engine.fairness import SeededEntropy
from app.modules.game_engine.rng import SecureRng
from app.modules.games.slots import game as g
from app.modules.games.slots import math as mm
from app.modules.games.slots import model as m

ROOT = Path(__file__).resolve().parents[2]
ENUM = json.loads((ROOT / "tests" / "fixtures" / "slots_enumeracion.json").read_text(encoding="utf-8"))
GAME = g.SlotsGame()
P = GAME.parse_params({})


def _tool():  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location("vs", ROOT / "tools" / "verify_slots.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("verificador no encontrado")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VS = _tool()


def stops_with_bonus(k: int) -> list[int]:
    """Paradas con exactamente `k` bonos en pantalla (uno por rodillo como máximo)."""
    out = []
    for reel in range(5):
        wanted = reel < k
        out.append(next(s for s in range(40) if (m.BONUS in m.window(reel, s)) == wanted))
    return out


# ------------------------------------------------------------------------------------------------ tiras, líneas y premios
def test_tiras_composicion_exacta_y_ventanas_sin_repetidos() -> None:
    assert len(m.STRIPS) == 5 and sum(m.SYMBOL_COUNTS.values()) == m.STRIP_LENGTH == 40
    for reel, strip in enumerate(m.STRIPS):
        assert len(strip) == 40 and Counter(strip) == Counter(m.SYMBOL_COUNTS), reel
        for stop in range(40):
            assert len(set(m.window(reel, stop))) == 3, (reel, stop)
    assert len(set(m.STRIPS)) == 5


def test_veinte_lineas_distintas_y_validas() -> None:
    assert len(m.PAYLINES) == m.LINE_COUNT == 20 and len(set(m.PAYLINES)) == 20
    assert all(len(line) == 5 and set(line) <= {0, 1, 2} for line in m.PAYLINES)


def test_la_tabla_de_pagos_crece_con_el_valor_y_con_la_cantidad() -> None:
    order = ["dado", "ficha", "as", "estrella", "lingote", "corona", "diamante", "vogel"]
    assert set(m.PAYTABLE) == set(order) == set(m.SYMBOLS) - {m.BONUS}
    for a, b in zip(order, order[1:], strict=False):
        assert all(x <= y for x, y in zip(m.PAYTABLE[a], m.PAYTABLE[b], strict=True)), (a, b)
    assert all(p[0] < p[1] < p[2] for p in m.PAYTABLE.values())


V, D, T, F, B = "vogel", "diamante", "dado", "ficha", "bono"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ([T, T, T, F, F], ("dado", 3, 3)),
        ([T, T, T, T, F], ("dado", 4, 16)),
        ([T, T, T, T, T], ("dado", 5, 50)),
        ([T, T, F, T, T], None),  # solo cuentan los consecutivos desde la izquierda
        ([F, T, T, T, T], None),
        ([T, V, T, F, F], ("dado", 3, 3)),  # comodín en medio
        ([V, V, D, F, F], ("diamante", 3, 25)),  # comodines al principio
        ([V, V, V, D, D], ("diamante", 5, 500)),  # paga la MAYOR lectura, no las dos
        ([V, V, V, T, T], ("vogel", 3, 50)),  # empate 50 = 50: VOGEL
        ([V, V, V, V, T], ("vogel", 4, 250)),
        ([V, V, V, V, V], ("vogel", 5, 1250)),
        ([V, V, V, B, D], ("vogel", 3, 50)),  # el comodín no sustituye al bono
        ([V, V, B, D, D], None),
        ([B, B, B, B, B], None),  # el bono no forma líneas
        ([D, D, B, D, D], None),
        ([V, V, F, T, D], ("ficha", 3, 5)),
    ],
)
def test_evaluacion_de_una_linea(line: list[str], expected: tuple[str, int, int] | None) -> None:
    assert m.line_result(line) == expected


def test_las_59049_lineas_posibles_pagan_lo_mismo_que_el_verificador_independiente() -> None:
    code = {"vogel": "V", "diamante": "D", "corona": "C", "lingote": "L", "estrella": "E", "as": "A", "ficha": "F",
            "dado": "T", "bono": "B"}  # fmt: skip
    for line in product(m.SYMBOLS, repeat=5):
        mine = m.line_result(list(line))
        assert (mine[2] if mine else 0) == VS.line_units("".join(code[s] for s in line)), line


def test_cada_linea_paga_como_mucho_una_vez_y_senala_las_casillas_ganadoras() -> None:
    rng = SecureRng(SeededEntropy(b"\x07" * 32, 0))
    for _ in range(4_000):
        grid = m.grid_for([rng.randbelow(40) for _ in range(5)])
        wins = m.line_wins(grid)
        assert len({w.line for w in wins}) == len(wins) <= 20
        for w in wins:
            cells = w.as_dict()["cells"]
            assert [c[0] for c in cells] == list(range(w.count))
            assert all(grid[r][row] in (w.symbol, "vogel") and m.PAYLINES[w.line - 1][r] == row for r, row in cells)
            assert w.units == m.PAYTABLE[w.symbol][w.count - 3]


def test_miles_de_rondas_coinciden_con_la_reconstruccion_independiente() -> None:
    for nonce in range(6_000):
        seed = bytes([nonce % 251]) * 32
        raw = GAME.draw(P, SecureRng(SeededEntropy(seed, nonce)))
        stops, free, _draws, units = VS.rebuild(seed, nonce)
        assert (raw["stops"], raw["free_stops"]) == (stops, free)
        assert GAME.evaluate(P, raw).details["total_units"] == units


# ------------------------------------------------------------------------------------------------ bono y giros gratis
@pytest.mark.parametrize(("k", "mult", "spins"), [(0, 0, 0), (2, 0, 0), (3, 2, 6), (4, 10, 10), (5, 50, 15)])
def test_bono_en_cualquier_posicion_paga_y_da_los_giros_documentados(k: int, mult: int, spins: int) -> None:
    stops = stops_with_bonus(k)
    assert m.free_spin_count(stops) == spins
    free = [stops_with_bonus(0)] * spins
    d = m.settle(stops, free)
    assert (d["bonus"]["count"], d["bonus"]["multiplier"], d["bonus"]["free_spins"]) == (k, mult, spins)
    assert d["bonus"]["units"] == mult * 20
    line_free = sum(f["line_units"] for f in d["free"])
    assert d["free_units"] == 2 * line_free
    assert d["total_units"] == d["base"]["line_units"] + mult * 20 + 2 * line_free


def test_en_los_giros_gratis_no_hay_premio_de_bono_ni_reactivacion() -> None:
    trigger = stops_with_bonus(3)
    d = m.settle(trigger, [stops_with_bonus(5)] * 6)
    assert len(d["free"]) == 6 and d["bonus"]["free_spins"] == 6
    assert all(f["units"] == 2 * f["line_units"] for f in d["free"])


def test_la_cantidad_de_giros_gratis_no_se_puede_falsear() -> None:
    ok = {"stops": stops_with_bonus(3), "free_stops": [stops_with_bonus(0)] * 6}
    GAME.evaluate(P, ok)
    for bad in (
        {**ok, "free_stops": ok["free_stops"] + [stops_with_bonus(0)]},
        {**ok, "free_stops": []},
        {"stops": stops_with_bonus(0), "free_stops": [stops_with_bonus(0)]},
        {**ok, "stops": [0, 0, 0, 0, 40]},
        {**ok, "stops": [0, 0, 0, 0]},
        {**ok, "stops": [0, 0, 0, 0, True]},
        {**ok, "extra": 1},
    ):
        with pytest.raises(ValueError, match="invalid|no corresponde"):
            GAME.evaluate(P, bad)


# ------------------------------------------------------------------------------------------------ apuesta y azar
@pytest.mark.parametrize("bad", [{"lines": 1}, {"stops": [0] * 5}, {"bet_per_line": 5}, {"free_stops": []}])
def test_el_giro_no_admite_parametros_del_cliente(bad: dict) -> None:  # type: ignore[type-arg]
    with pytest.raises(ValueError, match="Extra inputs"):
        GAME.parse_params(bad)


def test_apuesta_multiplo_de_20_y_pago_entero() -> None:
    for bet in (100, 120, 1000, 5000):
        GAME.validate_stake(bet, P)
    for bet in (101, 110, 4999):
        with pytest.raises(ValueError, match="multiplo"):
            GAME.validate_stake(bet, P)
    ev = GAME.evaluate(P, {"stops": stops_with_bonus(0), "free_stops": []})
    units = ev.details["total_units"]
    assert GAME.payout(5000, P, ev) == 250 * units and GAME.payout(100, P, ev) == 5 * units


def test_una_ganancia_menor_que_la_apuesta_no_se_llama_victoria() -> None:
    seen: dict[str, int] = {}
    rng = SecureRng(SeededEntropy(b"\x11" * 32, 1))
    for _ in range(3_000):
        ev = GAME.evaluate(P, GAME.draw(P, rng))
        units = ev.details["total_units"]
        expected = "win" if units > 20 else "push" if units == 20 else "partial" if units else "lose"
        assert ev.outcome == expected
        seen[ev.outcome] = seen.get(ev.outcome, 0) + 1
    assert set(seen) == {"win", "push", "partial", "lose"}


def test_el_sorteo_solo_recibe_parametros_y_generador() -> None:
    # sin jugador, saldo, historial ni apuesta: no hay forma de adaptar el resultado
    assert list(inspect.signature(g.SlotsGame.draw).parameters) == ["self", "params", "rng"]


def test_el_modulo_de_tragamonedas_no_importa_billetera_base_ni_otras_fuentes_de_azar() -> None:
    folder = ROOT / "app" / "modules" / "games" / "slots"
    for file in folder.glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = (
                [a.name for a in node.names] if isinstance(node, ast.Import)
                else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            )  # fmt: skip
            for name in names:
                assert not name.startswith(("random", "secrets", "os", "sqlalchemy", "numpy")), (file.name, name)
                assert "wallet" not in name and "db" not in name.split("."), (file.name, name)


def test_paradas_uniformes_con_el_generador_real_del_motor() -> None:
    rng = SecureRng(SeededEntropy(b"\x2a" * 32, 5))
    counts = [Counter() for _ in range(5)]  # type: ignore[var-annotated]
    n = 40_000
    for _ in range(n):
        raw = GAME.draw(P, rng)
        for reel, stop in enumerate(raw["stops"]):
            counts[reel][stop] += 1
    for reel in range(5):
        chi = sum((counts[reel][s] - n / 40) ** 2 / (n / 40) for s in range(40))
        assert chi < 83, (reel, chi)  # 39 grados de libertad; p ≈ 0.0001


# ------------------------------------------------------------------------------------------------ matemática exacta
def test_rtp_exacto_por_el_metodo_analitico() -> None:
    e = mm.expectation()
    assert (e["rtp"], e["rtp_lines"], e["rtp_scatter"], e["rtp_free"]) == (
        g.RTP,
        g.RTP_LINES,
        g.RTP_SCATTER,
        g.RTP_FREE,
    )
    assert g.RTP == g.RTP_LINES + g.RTP_SCATTER + g.RTP_FREE
    assert abs(g.RTP - Fraction(96, 100)) < Fraction(1, 100_000)  # objetivo del propietario: 96 %
    assert g.RTP < 1 and e["trigger_probability"] == g.TRIGGER_PROBABILITY


def test_varianza_exacta_por_el_metodo_analitico() -> None:
    mean, variance = mm.variance_units()
    assert mean == g.RTP * 20 and variance == g.VARIANCE_UNITS
    assert 2.7 < math.sqrt(variance) / 20 < 2.8


def test_el_valor_esperado_de_cada_linea_coincide_con_la_cuenta_por_simbolos() -> None:
    """Segunda derivación sin tiras: en una línea cada rodillo muestra un símbolo con probabilidad (cantidad/40)."""
    by_counts = Fraction(0)
    for line in product(m.SYMBOLS, repeat=5):
        found = m.line_result(list(line))
        if found:
            by_counts += found[2] * math.prod(Fraction(m.SYMBOL_COUNTS[s], 40) for s in line)
    for rows in m.PAYLINES:
        dist = mm.line_distribution(rows)
        assert sum(dist.values()) == mm.TOTAL_STOPS
        assert Fraction(sum(u * w for (u, _k), w in dist.items()), mm.TOTAL_STOPS) == by_counts
    assert by_counts == g.RTP_LINES
    a = m.PAYLINES[0]
    assert mm.pair_product_sum(a, a) == sum(u * u * w for (u, _k), w in mm.line_distribution(a).items())


def test_la_enumeracion_exhaustiva_independiente_da_las_mismas_fracciones() -> None:
    assert ENUM["combinations"] == str(40**5)
    assert Fraction(ENUM["rtp"]) == g.RTP
    assert Fraction(ENUM["rtp_lines"]) == g.RTP_LINES
    assert Fraction(ENUM["variance_units"]) == g.VARIANCE_UNITS
    assert Fraction(ENUM["hit_frequency"]) == g.HIT_FREQUENCY
    assert Fraction(ENUM["above_bet"]) == g.ABOVE_BET_FREQUENCY
    assert Fraction(ENUM["at_least_bet"]) == g.AT_LEAST_BET_FREQUENCY
    k = mm.bonus_distribution()
    assert [int(k[i] * 40**5) for i in range(6)] == [int(x) for x in ENUM["bonus_counts"]]
    assert sum(k.values()) == 1
    assert ENUM["max_round_units_bound"] == g.MAX_ROUND_UNITS_BOUND


def test_la_especificacion_publicada_lleva_las_tiras_los_premios_y_las_cifras() -> None:
    spec = GAME.spec.math
    assert spec["strips"] == [list(s) for s in m.STRIPS] and spec["rtp"] == str(g.RTP)
    assert Fraction(GAME.public_info()["exact"]["rtp"]) == g.RTP
    assert GAME.public_info()["percent"]["rtp"] == 96.0004


def test_simulacion_de_contraste_dentro_de_cinco_desviaciones() -> None:
    """La simulación NO define el RTP: solo comprueba que el motor se comporta como dice el cálculo exacto."""
    rng = SecureRng(SeededEntropy(b"\x5c" * 32, 9))
    n = 120_000
    total = hits = triggers = 0
    for _ in range(n):
        units = GAME.evaluate(P, GAME.draw(P, rng)).details
        total += units["total_units"]
        hits += units["total_units"] > 0
        triggers += units["bonus"]["free_spins"] > 0
    sd = math.sqrt(g.VARIANCE_UNITS) / 20
    assert abs(total / 20 / n - float(g.RTP)) < 5 * sd / math.sqrt(n)
    for seen, p in ((hits, float(g.HIT_FREQUENCY)), (triggers, float(g.TRIGGER_PROBABILITY))):
        assert abs(seen / n - p) < 5 * math.sqrt(p * (1 - p) / n)
