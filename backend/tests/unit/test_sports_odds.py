"""Fase 2: lectura de las respuestas del proveedor, cuota del casino y reglas del boleto (módulos PUROS).

Los partidos de estas pruebas son DATOS SINTÉTICOS con la forma documentada de The Odds API (equipos «Prueba …»); jamás
llegan a la base del casino."""

from datetime import UTC, datetime

import pytest

from app.modules.games.futbol.game import FootballGame, TicketParams, gross_payout, outcome_of
from app.modules.sports import odds as op

EID = "0123456789abcdef0123456789abcdef"


def bookmaker(
    key: str, home: float, draw: float, away: float, *, names: tuple[str, str] = ("Prueba Local", "Prueba Visita")
) -> dict:  # type: ignore[type-arg]
    return {
        "key": key,
        "title": key.upper(),
        "markets": [
            {
                "key": "h2h",
                "outcomes": [
                    {"name": names[0], "price": home},
                    {"name": "Draw", "price": draw},
                    {"name": names[1], "price": away},
                ],
            }
        ],
    }


def event(bms: list[dict]) -> op.OddsEvent:  # type: ignore[type-arg]
    return op.OddsEvent.model_validate(
        {
            "id": EID,
            "sport_key": "soccer_epl",
            "sport_title": "EPL",
            "commence_time": "2030-01-01T20:00:00Z",
            "home_team": "Prueba Local",
            "away_team": "Prueba Visita",
            "bookmakers": bms,
        }
    )


def test_la_cuota_es_la_mediana_baja_truncada_a_centesimas() -> None:
    c = op.consensus(
        event([bookmaker("a", 2.10, 3.40, 3.80), bookmaker("b", 2.05, 3.50, 3.90), bookmaker("c", 2.159, 3.3, 3.7)])
    )
    assert c is not None
    assert (c.home_x100, c.draw_x100, c.away_x100, c.bookmakers) == (210, 340, 380, 3)
    # con un número par de casas se toma el precio MÁS BAJO de los dos centrales (nunca mejor que el mercado)
    c2 = op.consensus(event([bookmaker("a", 2.0, 3.0, 4.0), bookmaker("b", 2.2, 3.2, 4.4)]))
    assert c2 is not None and (c2.home_x100, c2.draw_x100, c2.away_x100) == (200, 300, 400)


def test_la_huella_permite_recalcular_la_cuota_desde_la_fuente() -> None:
    c = op.consensus(event([bookmaker("b", 2.0, 3.0, 4.0), bookmaker("a", 2.2, 3.2, 4.4)]))
    assert c is not None
    assert [s["bookmaker"] for s in c.source] == ["a", "b"]  # orden estable
    again = op.consensus_from_source(EID, c.source)
    assert again == c and op.source_digest(EID, c.source) == c.digest


@pytest.mark.parametrize(
    "bms",
    [
        [bookmaker("a", 2.0, 3.0, 4.0)],  # una sola casa
        [bookmaker("a", 2.0, 3.0, 4.0), bookmaker("b", 2.0, 3.0, 4.0, names=("Otro", "Prueba Visita"))],
        [bookmaker("a", 2.0, 3.0, 60.0), bookmaker("b", 2.0, 3.0, 70.0)],  # fuera de rango (máx. 50.00)
        [bookmaker("a", 1.0, 3.0, 4.0), bookmaker("b", 1.0, 3.0, 4.0)],  # precio no válido
        [],
    ],
)
def test_sin_dos_casas_completas_y_en_rango_no_hay_cuota(bms: list[dict]) -> None:  # type: ignore[type-arg]
    assert op.consensus(event(bms)) is None


def test_se_ignoran_mercados_sin_empate_o_con_otros_mercados() -> None:
    two_way = {
        "key": "x",
        "markets": [
            {
                "key": "h2h",
                "outcomes": [{"name": "Prueba Local", "price": 1.5}, {"name": "Prueba Visita", "price": 2.5}],
            }
        ],
    }
    totals = {"key": "y", "markets": [{"key": "totals", "outcomes": [{"name": "Over", "price": 1.9}]}]}
    c = op.consensus(event([two_way, totals, bookmaker("a", 2.0, 3.0, 4.0), bookmaker("b", 2.0, 3.0, 4.0)]))
    assert c is not None and c.bookmakers == 2


def test_un_elemento_malformado_no_tumba_la_lista() -> None:
    good = {
        "id": EID,
        "sport_key": "soccer_epl",
        "commence_time": "2030-01-01T20:00:00Z",
        "home_team": "A",
        "away_team": "B",
    }
    out = op.parse_list(op.OddsEvent, [good, {"id": "x"}, "basura", {**good, "id": "../../etc"}])
    assert [e.id for e in out] == [EID]
    with pytest.raises(ValueError):
        op.parse_list(op.OddsEvent, {"message": "no es una lista"})


def score(completed: bool, scores: list | None) -> op.ScoreEvent:  # type: ignore[type-arg]
    return op.ScoreEvent.model_validate(
        {"id": EID, "sport_key": "soccer_epl", "commence_time": "2030-01-01T20:00:00Z", "completed": completed,
         "home_team": "Prueba Local", "away_team": "Prueba Visita", "scores": scores}
    )  # fmt: skip


def test_marcador_final_solo_si_el_proveedor_lo_da_por_terminado() -> None:
    final = [{"name": "Prueba Local", "score": "2"}, {"name": "Prueba Visita", "score": "1"}]
    assert op.final_score(score(True, final)) == (2, 1)
    assert op.final_score(score(False, final)) is None  # en juego
    assert op.final_score(score(True, None)) is None
    assert op.final_score(score(True, [{"name": "Prueba Local", "score": "2"}])) is None
    assert (
        op.final_score(score(True, [{"name": "Prueba Local", "score": "x"}, {"name": "Prueba Visita", "score": "1"}]))
        is None
    )
    assert (
        op.final_score(score(True, [{"name": "Otro", "score": "1"}, {"name": "Prueba Visita", "score": "1"}])) is None
    )
    assert op.as_utc(datetime(2030, 1, 1)).tzinfo == UTC  # noqa: DTZ001


def test_reglas_del_boleto() -> None:
    game = FootballGame()
    assert (outcome_of(2, 1), outcome_of(0, 0), outcome_of(1, 3)) == ("home", "draw", "away")
    assert gross_payout(333, 215, True) == 715  # 333 × 2.15 = 715.95 -> 715 (hacia abajo)
    assert gross_payout(333, 215, False) == 0
    params = game.parse_params(
        {"event_id": EID, "selection": "draw", "odds_id": "00000000-0000-4000-8000-000000000000", "odds_x100": 340}
    )
    assert isinstance(params, TicketParams)
    ev = game.evaluate(params, {"event_id": EID, "home_score": 1, "away_score": 1})
    assert ev.outcome == "win" and game.payout(100, params, ev) == 340
    ev = game.evaluate(params, {"event_id": EID, "home_score": 2, "away_score": 1})
    assert ev.outcome == "lose" and game.payout(100, params, ev) == 0
    with pytest.raises(ValueError):
        game.evaluate(params, {"event_id": "f" * 32, "home_score": 1, "away_score": 1})  # otro partido
    for bad in ({"odds_x100": 100}, {"odds_x100": 5001}, {"selection": "x"}, {"odds_x100": "340"}, {"extra": 1}):
        with pytest.raises(ValueError):
            game.parse_params(
                {
                    "event_id": EID,
                    "selection": "home",
                    "odds_id": "00000000-0000-4000-8000-000000000000",
                    "odds_x100": 200,
                    **bad,
                }
            )
    with pytest.raises(NotImplementedError):
        game.draw(params, None)  # type: ignore[arg-type]
    assert game.managed and game.spec.min_bet == 10 and game.spec.max_bet == 5000
