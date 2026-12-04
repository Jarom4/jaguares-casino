"""H10 · reglas y matemática de Plinko, Mines y Crash, con contrastes independientes (recorrido exhaustivo de caminos y de
campos, conteo directo de la distribución de Crash, reconstrucción por los verificadores de `tools/`)."""

import ast
import importlib.util
import inspect
import math
from collections import Counter
from fractions import Fraction
from itertools import combinations, product
from pathlib import Path

import pytest

from app.modules.game_engine.analysis import analyze
from app.modules.game_engine.fairness import SeededEntropy, TracedRng
from app.modules.game_engine.rng import SecureRng
from app.modules.games.crash import game as cr
from app.modules.games.mines import game as mn
from app.modules.games.plinko import game as pk

ROOT = Path(__file__).resolve().parents[2]


def tool(name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, ROOT / "tools" / f"{name}.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("verificador no encontrado")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


VP, VM, VC = tool("verify_plinko"), tool("verify_mines"), tool("verify_crash")
PLINKO, MINES, CRASH = pk.PlinkoGame(), mn.MinesGame(), cr.CrashGame()


def rng(n: int) -> SecureRng:
    return SecureRng(SeededEntropy(bytes([n % 251]) * 32, n))


# ================================================================================================ PLINKO
@pytest.mark.parametrize(("rows", "risk"), list(pk.TABLES))
def test_plinko_tabla_simetrica_creciente_hacia_los_bordes_y_rtp_en_rango(rows: int, risk: str) -> None:
    t = pk.TABLES[(rows, risk)]
    assert len(t) == rows + 1 and t == t[::-1] and all(t[i] > t[i + 1] for i in range(rows // 2))
    assert Fraction(98_98, 10_000) <= pk.rtp(rows, risk) <= Fraction(99_00, 10_000)
    assert list(VP.table(rows, risk)) == list(t)  # el verificador tiene su propia copia


@pytest.mark.parametrize(("rows", "risk"), list(pk.TABLES))
def test_plinko_rtp_y_varianza_recorriendo_todos_los_caminos(rows: int, risk: str) -> None:
    """Método independiente de la fórmula binomial: los 2^n caminos, uno por uno."""
    total, square, buckets = 0, 0, Counter()  # type: ignore[var-annotated]
    for path in product((0, 1), repeat=rows):
        m10 = pk.TABLES[(rows, risk)][sum(path)]
        buckets[sum(path)] += 1
        total += m10
        square += m10 * m10
    mean = Fraction(total, 10 * 2**rows)
    assert mean == pk.rtp(rows, risk)
    assert Fraction(square, 100 * 2**rows) - mean**2 == pk.variance(rows, risk)
    assert all(Fraction(buckets[k], 2**rows) == pk.probability(rows, k) for k in range(rows + 1))
    result = analyze(PLINKO, PLINKO.parse_params({"rows": rows, "risk": risk}), 1_000)  # análisis común de H3
    assert result.rtp == mean and result.variance == pk.variance(rows, risk) * 1_000_000


@pytest.mark.parametrize("rows", [8, 12, 16])
def test_plinko_la_volatilidad_crece_con_el_riesgo_y_las_probabilidades_no_cambian(rows: int) -> None:
    assert pk.variance(rows, "bajo") < pk.variance(rows, "medio") < pk.variance(rows, "alto")
    draws = {r: PLINKO.draw(PLINKO.parse_params({"rows": rows, "risk": r}), rng(5)) for r in pk.RISKS}
    assert draws["bajo"] == draws["medio"] == draws["alto"]  # el riesgo solo cambia la tabla


def test_plinko_el_recorrido_decide_la_casilla_y_el_pago_es_entero_exacto() -> None:
    p = PLINKO.parse_params({"rows": 8, "risk": "alto"})
    for path, bucket in (([0] * 8, 0), ([1] * 8, 8), ([1, 0] * 4, 4)):
        ev = PLINKO.evaluate(p, {"path": path})
        assert ev.details["bucket"] == bucket
        assert PLINKO.payout(1_230, p, ev) * 10 == 1_230 * pk.TABLES[(8, "alto")][bucket]
    assert PLINKO.evaluate(p, {"path": [1, 0] * 4}).outcome == "partial"  # 0.2x no es victoria
    for bad in ({"path": [0] * 7}, {"path": [0] * 7 + [2]}, {"path": [0] * 7 + [True]}, {"path": [0] * 8, "bucket": 8}):
        with pytest.raises(ValueError, match="invalido"):
            PLINKO.evaluate(p, bad)
    for bad_params in ({"rows": 10, "risk": "bajo"}, {"rows": 8, "risk": "extremo"}, {"rows": 8},
                       {"rows": 8, "risk": "bajo", "bucket": 0}, {"rows": "8", "risk": "bajo"}):  # fmt: skip
        with pytest.raises(ValueError, match="validation error"):
            PLINKO.parse_params(bad_params)
    with pytest.raises(ValueError, match="multiplo"):
        PLINKO.validate_stake(105, p)


def test_plinko_miles_de_lanzamientos_coinciden_con_el_verificador_y_la_distribucion() -> None:
    p = PLINKO.parse_params({"rows": 16, "risk": "medio"})
    for n in range(300):
        seed = bytes([n % 251]) * 32
        assert PLINKO.draw(p, SecureRng(SeededEntropy(seed, n)))["path"] == VP.bits(seed, n, 16)
    source, counts, n = rng(9), Counter(), 40_000  # type: ignore[var-annotated]
    for _ in range(n):
        counts[sum(PLINKO.draw(p, source)["path"])] += 1
    expected = {k: float(pk.probability(16, k)) * n for k in range(17)}
    pooled = [(counts[k], expected[k]) for k in range(3, 14)]
    pooled += [(sum(counts[k] for k in ks), sum(expected[k] for k in ks)) for ks in ((0, 1, 2), (14, 15, 16))]
    chi = sum((o - e) ** 2 / e for o, e in pooled)
    assert chi < 40, chi  # 12 grados de libertad


# ================================================================================================ MINES
@pytest.mark.parametrize("mines", range(1, 25))
def test_mines_multiplicador_exacto_y_rtp_99_en_cada_paso(mines: int) -> None:
    for k in range(1, mn.last_pick(mines) + 1):
        p = mn.survive(mines, k)
        assert p == Fraction(math.comb(25 - mines, k), math.comb(25, k)) == VM.survival(mines, k)
        assert mn.exact_multiplier(mines, k) * p == Fraction(99, 100)  # RTP exacto antes del redondeo
        for bet in (100, 150, 5_000):
            pay = mn.gross(bet, mines, k)
            assert pay == bet * 99 * math.comb(25, k) // (100 * math.comb(25 - mines, k))
            assert Fraction(99, 100) - Fraction(1, bet) < pay * p / bet <= Fraction(99, 100)
    assert [mn.multiplier_x100(mines, k) for k in range(1, mn.last_pick(mines) + 1)] == sorted(
        mn.multiplier_x100(mines, k) for k in range(1, mn.last_pick(mines) + 1)
    )


@pytest.mark.parametrize("mines", [1, 2, 3, 23, 24])
def test_mines_probabilidad_de_sobrevivir_contando_todos_los_campos(mines: int) -> None:
    """Independiente: se enumeran todos los conjuntos de minas y se cuenta cuántos respetan k casillas elegidas."""
    fields = list(combinations(range(25), mines))
    for k in range(1, min(25 - mines, 4) + 1):
        chosen = set(range(k))
        safe = sum(1 for f in fields if not chosen.intersection(f))
        assert Fraction(safe, len(fields)) == mn.survive(mines, k)


def test_mines_cualquier_estrategia_de_parada_tiene_el_mismo_retorno() -> None:
    """Programación dinámica sobre TODAS las políticas: ni la mejor ni la peor superan el 99 % antes del redondeo."""
    for mines in (1, 3, 10, 20, 24):
        top = mn.last_pick(mines)
        best = worst = mn.exact_multiplier(mines, top)
        for k in range(top - 1, 0, -1):
            p_next = Fraction(25 - mines - k, 25 - k)
            stop = mn.exact_multiplier(mines, k)
            best, worst = max(stop, p_next * best), min(stop, p_next * worst)
        first = Fraction(25 - mines, 25)
        assert first * best == first * worst == Fraction(99, 100)


def test_mines_regla_de_parada_automatica() -> None:
    assert mn.last_pick(1) == 24 and mn.last_pick(24) == 1 and mn.last_pick(3) == 22
    for m in range(1, 25):
        k = mn.last_pick(m)
        assert k == 25 - m or mn.exact_multiplier(m, k) >= 1_000
        assert k == 1 or mn.exact_multiplier(m, k - 1) < 1_000
        assert VM.stops_here(m, k) and (k == 1 or not VM.stops_here(m, k - 1))


def _state(mines: int, bet: int = 1_000, layout: list[int] | None = None) -> mn.MinesState:
    return mn.MinesState(bet, mines, layout or list(range(25)))  # minas = casillas 0..m-1


def test_mines_partida_mina_cobro_y_estados() -> None:
    s = _state(3)
    assert "CASHOUT" not in s.legal_actions and len(s.legal_actions) == 25
    with pytest.raises(ValueError, match="no permitida"):
        s.apply("CASHOUT")
    s.apply("PICK:5")
    assert s.safe == 1 and "CASHOUT" in s.legal_actions and "PICK:5" not in s.legal_actions
    view = s.public_view()
    assert "mines" not in view and view["cashout_value"] == mn.gross(1_000, 3, 1)
    with pytest.raises(ValueError, match="no permitida"):
        s.apply("PICK:5")
    s.apply("PICK:0")  # mina
    assert s.status == "lost" and s.gross_payout() == 0 and s.legal_actions == []
    assert s.public_view()["mines"] == [0, 1, 2]
    for bad in ("CASHOUT", "PICK:6", "ABANDON"):
        with pytest.raises(ValueError, match="ya termino"):
            s.apply(bad)

    w = _state(3)
    w.apply("PICK:10")
    w.apply("PICK:11")
    w.apply("CASHOUT")
    assert w.status == "cashed" and w.gross_payout() == mn.gross(1_000, 3, 2)

    auto = _state(24)
    auto.apply("PICK:24")
    assert auto.status == "cashed" and auto.gross_payout() == 24_750


def test_mines_abandono_cobra_lo_ganado_o_devuelve_si_no_se_destapo_nada() -> None:
    untouched = _state(5)
    assert untouched.abandon_action() == "ABANDON"
    untouched.apply("ABANDON")
    assert untouched.gross_payout() == 1_000
    played = _state(5)
    played.apply("PICK:20")
    assert played.abandon_action() == "CASHOUT"
    with pytest.raises(ValueError, match="no permitida"):
        played.apply("ABANDON")


@pytest.mark.parametrize("bad", ["HIT", "STAND", "PICK:25", "PICK:-1", "PICK:05", "pick:3", "CRASH", "CASHOUT:200"])
def test_mines_rechaza_acciones_ajenas(bad: str) -> None:
    s = _state(3)
    assert not s.accepts(bad, auto=False)


def test_mines_el_campo_sale_de_la_semilla_igual_que_en_el_verificador_y_no_depende_de_la_apuesta() -> None:
    for n in range(200):
        seed = bytes([n % 251]) * 32
        traced = TracedRng(SeededEntropy(seed, n))
        layout = MINES.new_shoe(MINES.parse_params({"mines": 1 + n % 24}), traced)
        cells, trace = VM.layout(seed, n)
        assert layout == cells and [list(t) for t in traced.trace] == trace and sorted(layout) == list(range(25))
    assert list(inspect.signature(mn.MinesGame.new_shoe).parameters) == ["self", "params", "rng"]


def test_mines_cada_casilla_es_mina_con_la_misma_probabilidad() -> None:
    source, hits, n = rng(3), Counter(), 20_000  # type: ignore[var-annotated]
    for _ in range(n):
        hits.update(MINES.new_shoe(MINES.parse_params({"mines": 5}), source)[:5])
    chi = sum((hits[t] - n / 5) ** 2 / (n / 5) for t in range(25))
    assert chi < 52, chi


# ================================================================================================ CRASH
def test_crash_la_distribucion_contada_directamente_coincide_con_la_formula() -> None:
    """Independiente de la prueba algebraica: con un N pequeño se recorren TODOS los sorteos y se cuenta."""
    n = 2**16
    values = [min(99 * n // (n - u), cr.MAX_X100) for u in range(n)]
    for c in (99, 100, 101, 102, 150, 200, 1_000, 5_000, 99_999, 100_000):
        assert sum(v >= c for v in values) == 99 * n // c, c


@pytest.mark.parametrize("c", [101, 102, 110, 150, 200, 333, 1_000, 12_345, 100_000])
def test_crash_rtp_exacto_de_cada_objetivo(c: int) -> None:
    p = cr.p_reach(c)
    rtp = p * Fraction(c, 100)
    assert Fraction(99, 100) - Fraction(c, 100 * cr.N) < rtp <= Fraction(99, 100)
    # el sorteo frontera: el último u que NO llega y el primero que SÍ
    first = cr.N - 99 * cr.N // c
    assert cr.crash_point(first) >= c and (first == 0 or cr.crash_point(first - 1) < c)
    assert Fraction(cr.N - first, cr.N) == p


def test_crash_punto_de_caida_extremos_y_verificador() -> None:
    assert cr.crash_point(0) == 99 and cr.crash_point(cr.N - 1) == cr.MAX_X100
    for bad in (-1, cr.N):
        with pytest.raises(ValueError, match="rango"):
            cr.crash_point(bad)
    for n in range(500):
        seed = bytes([n % 251]) * 32
        traced = TracedRng(SeededEntropy(seed, n))
        x = CRASH.new_shoe(CRASH.parse_params({}), traced)[0]
        u = VC.draw(seed, n)
        assert [list(t) for t in traced.trace] == [[cr.N, u]] and x == VC.point(u)
    assert list(inspect.signature(cr.CrashGame.new_shoe).parameters) == ["self", "params", "rng"]


def test_crash_la_curva_es_entera_creciente_y_la_misma_en_el_verificador() -> None:
    v = cr.curve()
    assert v[0] == 100 and v[-1] > cr.MAX_X100 and all(a <= b for a, b in zip(v, v[1:], strict=False))
    for n in (1, 4, 100, 231, 1_000):
        assert v[n] == 100 * 1003**n // 1000**n
    assert {x for x in v if x <= cr.MAX_X100} == VC.curve_values()
    assert cr.multiplier_at(-10) == 100 and cr.multiplier_at(49) == 100 and cr.multiplier_at(231 * 50) == v[231]


@pytest.mark.parametrize("x", [99, 100, 101, 150, 200, 777, 5_000, 99_999, 100_000])
def test_crash_regla_de_cobro_coherente_con_la_curva(x: int) -> None:
    """Cobrar en el paso n vale exactamente si M(n) ≤ X: la caída es el primer paso con M(n) > X."""
    at = cr.crash_ms(x) // cr.TICK_MS
    v = cr.curve()
    assert v[at] > x and (at == 0 or v[at - 1] <= x)
    action, ms = cr.closing(x, None)
    if x >= cr.MAX_X100:
        assert action == "MAX" and cr.multiplier_at(ms) >= cr.MAX_X100
    else:
        assert action == "CRASH" and ms == at * cr.TICK_MS
    auto = max(101, min(x, 150))
    if auto <= x:
        a_action, a_ms = cr.closing(x, auto)
        assert a_action == f"AUTO:{auto}" and a_ms <= ms and cr.multiplier_at(a_ms) >= auto
    if x < cr.MAX_X100:
        assert cr.closing(x, x + 1) == ("CRASH", cr.crash_ms(x))


@pytest.mark.parametrize(
    ("x", "auto", "action", "pays"),
    [
        (250, None, "CRASH", 0),
        (250, None, "CASHOUT:200", 2_000),
        (250, None, "CASHOUT:250", 2_500),
        (250, 200, "AUTO:200", 2_000),
        (250, 200, "CASHOUT:150", 1_500),
        (250, 300, "CRASH", 0),
        (250, 300, "CASHOUT:101", 1_010),
        (cr.MAX_X100, None, "MAX", 1_000_000),
    ],
)
def test_crash_cierres_validos_y_su_pago(x: int, auto: int | None, action: str, pays: int) -> None:
    s = cr.CrashState(1_000, auto, x)
    s.apply(action)
    assert s.gross_payout() == pays and s.finished
    with pytest.raises(ValueError, match="ya termino"):
        s.apply(action)


@pytest.mark.parametrize(
    ("x", "auto", "action"),
    [
        (250, None, "CASHOUT:251"),
        (250, None, "CASHOUT:100"),
        (250, 200, "CRASH"),
        (250, 200, "CASHOUT:200"),
        (250, 200, "CASHOUT:220"),
        (250, 200, "AUTO:201"),
        (250, None, "AUTO:200"),
        (250, None, "MAX"),
        (cr.MAX_X100, None, "CRASH"),
        (99, None, "CASHOUT:101"),
        (250, None, "HIT"),
        (250, None, "STAND"),
        (250, None, "CASHOUT:abc"),
    ],
)
def test_crash_cierres_imposibles_se_rechazan(x: int, auto: int | None, action: str) -> None:
    s = cr.CrashState(1_000, auto, x)
    assert not s.accepts(action, auto=False)


def test_crash_la_vista_en_curso_no_revela_el_punto_de_caida() -> None:
    s = cr.CrashState(1_000, 300, 987)
    assert s.public_view() == {"phase": "playing", "auto_cashout_x100": 300} and s.legal_actions == []
    with pytest.raises(ValueError, match="no ha terminado"):
        s.transcript()


def test_crash_parametros_y_apuesta() -> None:
    for bad in ({"auto_cashout_x100": 100}, {"auto_cashout_x100": 100_001}, {"auto_cashout_x100": 1.5},
                {"crash_x100": 500}, {"auto_cashout_x100": "200"}):  # fmt: skip
        with pytest.raises(ValueError, match="validation error"):
            CRASH.parse_params(bad)
    CRASH.validate_bet(300)
    with pytest.raises(ValueError, match="multiplo"):
        CRASH.validate_bet(150)


def test_crash_simulacion_de_contraste() -> None:
    source, n = rng(21), 100_000
    xs = [CRASH.new_shoe(CRASH.parse_params({}), source)[0] for _ in range(n)]
    for c in (101, 200, 1_000):
        p = float(cr.p_reach(c))
        seen = sum(x >= c for x in xs) / n
        assert abs(seen - p) < 5 * math.sqrt(p * (1 - p) / n), (c, seen, p)


@pytest.mark.parametrize("name", ["plinko", "mines", "crash"])
def test_los_modulos_de_juego_no_importan_billetera_base_reloj_ni_otras_fuentes_de_azar(name: str) -> None:
    for file in (ROOT / "app" / "modules" / "games" / name).glob("*.py"):
        for node in ast.walk(ast.parse(file.read_text(encoding="utf-8"))):
            names = (
                [a.name for a in node.names] if isinstance(node, ast.Import)
                else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            )  # fmt: skip
            for mod in names:
                assert not mod.startswith(("random", "secrets", "os", "time", "datetime", "sqlalchemy", "numpy")), mod
                assert "wallet" not in mod and "db" not in mod.split("."), mod
