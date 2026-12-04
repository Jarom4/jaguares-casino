"""Boleto de fútbol (parlay) y cuota de goles: reglas PURAS, sin base de datos."""

import pytest

from app.modules.games.futbol.boleto import (
    FootballSlipGame,
    Leg,
    SlipParams,
    leg_outcome,
    product_x100,
    slip_payout,
    total_odds_x100,
)
from app.modules.sports import odds as op

U = "00000000-0000-0000-0000-000000000001"


def h2h(eid: str, sel: str, odds: int) -> dict:  # type: ignore[type-arg]
    return {"event_id": eid, "market": "h2h", "selection": sel, "odds_id": U, "odds_x100": odds, "point_x100": None}


def tot(eid: str, sel: str, odds: int, point: int = 250) -> dict:  # type: ignore[type-arg]
    return {"event_id": eid, "market": "totals", "selection": sel, "odds_id": U, "odds_x100": odds, "point_x100": point}


def params(*legs: dict) -> SlipParams:  # type: ignore[type-arg]
    return SlipParams.model_validate(
        {"legs": list(legs), "total_odds_x100": total_odds_x100([x["odds_x100"] for x in legs])}
    )


def test_momio_combinado_y_pago_exactos() -> None:
    assert product_x100([210, 190]) == (39900, 10000)
    assert total_odds_x100([210, 190]) == 399
    assert total_odds_x100([155, 155, 155]) == 372  # 3,723875 → 3,72
    p = params(h2h("partido01", "home", 155), h2h("partido02", "home", 155), h2h("partido03", "home", 155))
    assert slip_payout(1000, p, ["won", "won", "won"]) == 3723  # usa el producto exacto, no el momio redondeado
    assert slip_payout(1000, p, ["won", "void", "won"]) == 2402  # anulada = 1,00
    assert slip_payout(1000, p, ["won", "lost", "won"]) == 0


@pytest.mark.parametrize(
    ("sel", "home", "away", "expected"),
    [("over", 2, 1, "won"), ("over", 1, 1, "lost"), ("under", 1, 1, "won"), ("under", 0, 3, "lost")],
)
def test_mas_o_menos_goles(sel: str, home: int, away: int, expected: str) -> None:
    assert leg_outcome(Leg.model_validate(tot("partido01", sel, 190)), home, away) == expected


def test_parametros_invalidos() -> None:
    with pytest.raises(ValueError):
        params(h2h("partido01", "home", 200), tot("partido01", "over", 190))  # mismo partido dos veces
    with pytest.raises(ValueError):
        params(tot("partido01", "over", 190, point=300))  # línea sin ,5
    with pytest.raises(ValueError):
        params(h2h("partido01", "over", 190))  # selección de otro mercado
    with pytest.raises(ValueError):
        params(*(h2h(f"partido{i:02d}", "home", 200) for i in range(9)))  # más de 8
    with pytest.raises(ValueError):
        params(h2h("partido01", "home", 4500), h2h("partido02", "home", 4000))  # momio > 1 000
    with pytest.raises(ValueError):
        SlipParams.model_validate({"legs": [h2h("partido01", "home", 200)], "total_odds_x100": 201})


def test_evaluacion_del_juego() -> None:
    g = FootballSlipGame()
    p = params(h2h("partido01", "home", 200), tot("partido02", "under", 180))
    raw = {"legs": [{"event_id": "partido01", "void": False, "home_score": 1, "away_score": 0},
                    {"event_id": "partido02", "void": True, "home_score": None, "away_score": None}]}  # fmt: skip
    ev = g.evaluate(p, raw)
    assert (ev.outcome, ev.details["legs"], g.payout(100, p, ev)) == ("win", ["won", "void"], 200)
    with pytest.raises(ValueError):  # todas anuladas: se reembolsa, no se liquida
        g.evaluate(params(h2h("partido01", "home", 200)), {"legs": [raw["legs"][1] | {"event_id": "partido01"}]})
    with pytest.raises(ValueError):  # resultado de otros partidos
        g.evaluate(p, {"legs": list(reversed(raw["legs"]))})


def _totals_event(lines: list[tuple[str, float, float, float]]) -> op.OddsEvent:
    return op.OddsEvent.model_validate(
        {"id": "partido01", "sport_key": "soccer_epl", "commence_time": "2030-01-01T00:00:00Z", "home_team": "A",
         "away_team": "B", "bookmakers": [
             {"key": bm, "markets": [{"key": "totals", "outcomes": [{"name": "Over", "price": o, "point": pt},
                                                                     {"name": "Under", "price": u, "point": pt}]}]}
             for bm, pt, o, u in lines]}
    )  # fmt: skip


def test_consenso_de_goles_elige_la_linea_mas_publicada() -> None:
    c = op.totals_consensus(
        _totals_event([("a", 2.5, 1.90, 1.95), ("b", 2.5, 1.85, 2.00), ("c", 2.5, 1.95, 1.90), ("d", 3.5, 3.0, 1.4)])
    )
    assert c is not None and (c.point_x100, c.over_x100, c.under_x100, c.bookmakers) == (250, 190, 195, 3)
    assert op.totals_consensus(_totals_event([("a", 3.0, 1.9, 1.9), ("b", 3.0, 1.9, 1.9)])) is None  # sin ,5
    assert op.totals_consensus(_totals_event([("a", 2.5, 1.9, 1.9)])) is None  # una sola casa


def test_lineas_de_goles_calculadas_desde_la_linea_real() -> None:
    ev = _totals_event([("a", 2.5, 1.90, 1.95), ("b", 2.5, 1.85, 2.00), ("c", 2.5, 1.95, 1.90)])
    lines = op.totals_lines(ev)
    points = [c.point_x100 for c in lines]
    assert points == sorted(points) and 250 in points and {150, 350} <= set(points)
    assert all(p % 100 == 50 for p in points)
    main = next(c for c in lines if c.point_x100 == 250)
    assert (main.modeled, main.over_x100, main.under_x100) == (False, 190, 195)  # la línea real conserva su cuota
    modeled = [c for c in lines if c.modeled]
    assert modeled and all(c.source[0]["model"] == "poisson" and c.bookmakers == 3 for c in modeled)
    # más goles exigidos → «más de» paga más y «menos de» paga menos
    assert [c.over_x100 for c in lines] == sorted(c.over_x100 for c in lines)
    assert [c.under_x100 for c in lines] == sorted((c.under_x100 for c in lines), reverse=True)
    # mismo margen que la línea real (el redondeo hacia abajo solo lo sube un poco)
    real_margin = 100 / 190 + 100 / 195 - 1
    for c in modeled:
        m = 100 / c.over_x100 + 100 / c.under_x100 - 1
        assert real_margin - 1e-9 <= m <= real_margin + 0.02, (c.point_x100, m)
        assert min(c.over_x100, c.under_x100) >= 105
    assert len({c.digest for c in lines}) == len(lines)
    assert op.totals_lines(_totals_event([("a", 2.5, 1.9, 1.9)])) == []  # sin línea real no se calcula nada


# ---------------------------------------------------------------------------------------------- ganador + goles
V = "00000000-0000-0000-0000-000000000002"


def combo(eid: str, sel: str, odds: int, point: int = 250, totals_id: str | None = V) -> dict:  # type: ignore[type-arg]
    return {"event_id": eid, "market": "combo", "selection": sel, "odds_id": U, "odds_x100": odds,
            "point_x100": point, "totals_id": totals_id}  # fmt: skip


@pytest.mark.parametrize(
    "line",
    [(180, 360, 450, 250, 190, 195), (210, 340, 380, 250, 190, 195), (150, 420, 700, 50, 105, 900),
     (300, 330, 260, 350, 260, 150), (120, 800, 2000, 150, 140, 290)],
)  # fmt: skip
def test_la_cuota_del_combo_nunca_supera_el_producto_ni_regala_margen(line: tuple[int, ...]) -> None:
    home, draw, away, point, over, under = line
    prices = op.combo_prices(*line)
    assert prices
    single = {"home": home, "draw": draw, "away": away, "over": over, "under": under}
    for sel, price in prices.items():
        result, side = sel.split("_")
        assert op.MIN_ODDS_X100 <= price <= min(single[result] * single[side] // 100, op.MAX_ODDS_X100)
    # la suma de probabilidades implícitas ofrecidas supera 1: la casa conserva su margen
    assert sum(100 / p for p in prices.values()) > 1.0


def test_combo_imposible_no_se_ofrece() -> None:
    prices = op.combo_prices(180, 360, 450, 50, 105, 900)
    assert "home_under" not in prices and "away_under" not in prices  # con 0 goles no hay ganador
    assert "draw_under" in prices and "draw_over" in prices  # 0-0 o 1-1, 2-2...


def test_combo_gana_solo_si_aciertan_ganador_y_goles() -> None:
    leg = Leg.model_validate(combo("partido01", "home_over", 280))
    assert leg_outcome(leg, 3, 0) == "won"
    assert leg_outcome(leg, 1, 0) == "lost"  # ganó el local pero hubo menos de 2,5
    assert leg_outcome(leg, 2, 2) == "lost"  # más de 2,5 pero empate
    under = Leg.model_validate(combo("partido01", "draw_under", 500))
    assert leg_outcome(under, 1, 1) == "won" and leg_outcome(under, 2, 2) == "lost"


@pytest.mark.parametrize(
    "bad",
    [combo("partido01", "home_over", 280, totals_id=None), combo("partido01", "home_over", 280, point=300),
     combo("partido01", "home", 280), {**combo("partido01", "home_over", 280), "point_x100": None},
     {**h2h("partido01", "home", 210), "totals_id": V}, {**tot("partido01", "over", 190), "totals_id": V}],
)  # fmt: skip
def test_combo_mal_formado_se_rechaza(bad: dict) -> None:  # type: ignore[type-arg]
    with pytest.raises(ValueError):
        Leg.model_validate(bad)


def test_la_version_1_0_no_admite_combo_y_la_1_1_si() -> None:
    from app.modules.games.futbol.boleto import FootballSlipGameV11

    raw = {"legs": [combo("partido01", "home_over", 280)], "total_odds_x100": 280}
    with pytest.raises(ValueError):
        FootballSlipGame().parse_params(raw)
    assert FootballSlipGameV11().parse_params(raw).legs[0].market == "combo"
    assert FootballSlipGameV11.spec.game_version == "1.1.0" and FootballSlipGame.spec.game_version == "1.0.0"
    # un mismo partido no puede ir dos veces aunque una sea combo
    with pytest.raises(ValueError):
        FootballSlipGameV11().parse_params(
            {"legs": [combo("partido01", "home_over", 280), h2h("partido01", "home", 210)], "total_odds_x100": 588}
        )
