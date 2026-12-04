"""H12 · Las simulaciones: reproducibles, aisladas, con límites y CAPACES DE DETECTAR ERRORES (se les introducen fallos a
propósito y deben ponerse en rojo)."""

import ast
import json
from collections import Counter
from pathlib import Path

import pytest

from app.main import app
from app.modules.games.baccarat import game as bac
from app.modules.games.blackjack import rules as bjr
from app.modules.games.casino_holdem import game as chg
from app.modules.games.crash import game as cr
from app.modules.games.roulette import game as rg
from tools.sim import __main__ as cli
from tools.sim.core import Report, chi2_p, sim_rng

QUICK = {"dice": 4_000, "roulette": 4_000, "casino_holdem": 3_000, "blackjack": 1_500}
ROOT = Path(__file__).resolve().parents[2]


def failures(report: Report) -> list[str]:
    return [f"{c['kind']}: {c['name']}" for c in report.checks if not c["ok"]]


@pytest.mark.parametrize("game", sorted(QUICK))
def test_cada_simulacion_pasa_y_es_reproducible_con_la_misma_semilla(game: str) -> None:
    first = cli.run(game, seed="repetible", rounds=QUICK[game])
    again = cli.run(game, seed="repetible", rounds=QUICK[game])
    assert first.ok, (failures(first), first.errors)
    assert first.digest() == again.digest()
    assert cli.run(game, seed="otra", rounds=QUICK[game]).digest() != first.digest()
    assert {"exacta", "integridad", "estadistica"} <= {c["kind"] for c in first.checks}
    json.dumps(first.as_json(), default=str)


def test_baccarat_y_crash_pasan_con_sus_demostraciones_exactas() -> None:
    for game, rounds in (("baccarat", 1_000), ("crash", 5_000)):
        report = cli.run(game, seed="exactas", rounds=rounds)
        assert report.ok, failures(report)
        assert sum(c["kind"] == "exacta" for c in report.checks) >= 3


# ------------------------------------------------------------------------------------------------ detectan errores
def _broken_roulette(monkeypatch: pytest.MonkeyPatch) -> None:
    real = rg.selection_return
    monkeypatch.setattr(
        rg, "selection_return", lambda s, a, n: real(s, a, n) + (a if s.startswith("straight") and real(s, a, n) else 0)
    )


def _broken_casino_holdem(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chg, "ANTE_ODDS", {**chg.ANTE_ODDS, "escalera o menos": 2})


def _broken_blackjack(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        bjr,
        "hand_value",
        lambda cards, real=bjr.hand_value: (real(cards)[0], False) if len(cards) == 3 else real(cards),
    )
    original = bjr.Table._finish  # noqa: SLF001

    def hits_soft_seventeen(self) -> None:  # type: ignore[no-untyped-def]
        original(self)
        for hand in self.hands:
            if hand.outcome == "push" and not hand.natural:
                hand.payout = 0

    monkeypatch.setattr(bjr.Table, "_finish", hits_soft_seventeen)


@pytest.mark.parametrize(
    ("game", "sabotage"),
    [
        ("roulette", _broken_roulette),
        ("casino_holdem", _broken_casino_holdem),
        ("blackjack", _broken_blackjack),
    ],
)
def test_un_error_introducido_a_proposito_pone_la_simulacion_en_rojo(
    monkeypatch: pytest.MonkeyPatch, game: str, sabotage
) -> None:  # type: ignore[no-untyped-def]
    sabotage(monkeypatch)
    try:
        report = cli.run(game, seed="repetible", rounds=QUICK[game])
    except ValueError:
        return  # el propio juego rechaza el estado incoherente: también es detección
    assert not report.ok, f"{game}: el sabotaje pasó inadvertido"


def test_una_tercera_carta_y_un_sorteo_de_crash_mal_hechos_se_detectan(monkeypatch: pytest.MonkeyPatch) -> None:
    real = bac.banker_draws
    monkeypatch.setattr(
        bac, "banker_draws", lambda total, third: True if total == 6 and third == 5 else real(total, third)
    )
    bac.value_distribution.cache_clear()
    try:
        assert not cli.run("baccarat", seed="exactas", rounds=1_500).ok
    finally:
        monkeypatch.undo()
        bac.value_distribution.cache_clear()
    monkeypatch.setattr(cr, "EDGE_NUMERATOR", 98)
    assert not cli.run("crash", seed="exactas", rounds=2_000).ok


def test_la_estadistica_distingue_un_dado_cargado() -> None:
    rng = sim_rng("dado", "cargado")
    fair = Counter(rng.randbelow(6) for _ in range(30_000))
    loaded = Counter(max(rng.randbelow(6), rng.randbelow(6) if rng.randbelow(10) == 0 else 0) for _ in range(30_000))
    uniform = {i: 1 / 6 for i in range(6)}
    assert chi2_p(fair, uniform, 30_000)[2] > 1e-4 > chi2_p(loaded, uniform, 30_000)[2]
    assert chi2_p(Counter({7: 1}), uniform, 1)[2] == 0.0  # un resultado imposible


# ------------------------------------------------------------------------------------------------ límites y aislamiento
def test_limites_tope_de_tiempo_y_rechazo_en_produccion(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys
) -> None:  # type: ignore[no-untyped-def]
    for rounds in (0, cli.MAX_ROUNDS + 1):
        with pytest.raises(ValueError):
            cli.run("dice", seed="x", rounds=rounds)
    with pytest.raises(ValueError):
        cli.run("dice", seed="x", rounds=10, max_seconds=cli.MAX_SECONDS + 1)
    short = cli.run("dice", seed="x", rounds=cli.MAX_ROUNDS, max_seconds=0.3)
    assert short.truncated and short.rounds < cli.MAX_ROUNDS
    for bad in (["--game", "poker"], ["--game", "slots"], ["--game", "tragaperras"]):  # retirados: no existen
        with pytest.raises(SystemExit):
            cli.main(bad)
    assert cli.main(["--game", "dice,roulette", "--rounds", "2000", "--seed", "cli", "--out", str(tmp_path)]) == 0
    payload = json.loads((tmp_path / "informe.json").read_text(encoding="utf-8"))
    assert [r["game"] for r in payload["reports"]] == ["dice", "roulette"] and all(r["ok"] for r in payload["reports"])
    assert (tmp_path / "informe.md").read_text(encoding="utf-8").startswith("# H12")
    assert (tmp_path / "frecuencias-roulette.csv").read_text(encoding="utf-8").startswith("table,category,observed")
    monkeypatch.setenv("APP_ENV", "production")
    assert cli.main(["--game", "dice", "--rounds", "10"]) == 2
    capsys.readouterr()


def test_las_simulaciones_no_tocan_base_de_datos_billetera_ni_red_y_no_estan_en_el_casino() -> None:
    forbidden = ("app.db", "app.api", "app.modules.wallet", "app.modules.audit", "app.modules.auth",
                 "app.core", "sqlalchemy", "redis", "httpx", "socket", "urllib", "requests")  # fmt: skip
    for path in (ROOT / "tools" / "sim").glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            names = (
                [a.name for a in node.names]
                if isinstance(node, ast.Import)
                else [node.module or ""]
                if isinstance(node, ast.ImportFrom)
                else []
            )
            for name in names:
                assert not name.startswith(forbidden), (path.name, name)
        assert "production_rng" not in path.read_text(encoding="utf-8")  # nunca el generador de las partidas reales
    runtime = (ROOT / "Dockerfile").read_text(encoding="utf-8").split("AS runtime", 1)[1]
    assert "COPY tools" not in runtime and "COPY . " not in runtime  # no se despliegan
    assert not [r for r in app.routes if "simul" in getattr(r, "path", "").lower()]
    app_sources = "".join(p.read_text(encoding="utf-8") for p in (ROOT / "app").rglob("*.py"))
    assert "tools.sim" not in app_sources and "sim_rng" not in app_sources
