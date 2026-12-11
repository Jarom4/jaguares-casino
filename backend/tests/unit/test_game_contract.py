"""Contrato de juegos, versionado inmutable, registro y máquina de estados (parte pura)."""

import inspect
import itertools

import pytest
from pydantic import ValidationError

from app.modules.game_engine.contract import Game, GameSpec, GameStatus
from app.modules.game_engine.models import ROUND_STATES, TERMINAL_STATES, TRANSITIONS
from app.modules.game_engine.registry import GameRegistry, RegistryError, get_registry
from tests.synthetic_games import UniformThreshold, Wheel


def spec(**kw: object) -> GameSpec:
    base: dict[str, object] = dict(
        game_id="abcgame", name="X", game_version="1.0.0", variant_id="var1", rules_version="1.0.0", paytable_version="1.0.0",
        min_bet=1, max_bet=10,
    )  # fmt: skip
    base.update(kw)
    return GameSpec(**base)  # type: ignore[arg-type]


# ------------------------------------------------------------------------------------------------ especificación
@pytest.mark.parametrize(
    "bad",
    [
        {"game_id": "A"},
        {"game_id": "ab"},
        {"game_id": "x-y"},
        {"variant_id": "1abc"},
        {"game_version": "1.0"},
        {"rules_version": "v1"},
        {"paytable_version": "1.0.0.0"},
        {"min_bet": 0},
        {"min_bet": 5, "max_bet": 4},
        {"unknown": 1},
    ],
)
def test_especificaciones_invalidas_se_rechazan(bad: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        spec(**bad)


def test_la_especificacion_es_inmutable() -> None:
    s = spec()
    with pytest.raises(ValidationError):
        s.min_bet = 99  # type: ignore[misc]


def test_el_hash_cambia_con_cualquier_regla_o_pago_pero_no_con_la_disponibilidad() -> None:
    base = spec(math={"table": [1, 2]}).spec_hash()
    assert spec(math={"table": [1, 2]}).spec_hash() == base  # estable
    assert spec(math={"table": [1, 3]}).spec_hash() != base  # tabla de pagos
    assert spec(math={"table": [1, 2]}, max_bet=11).spec_hash() != base  # límites
    assert spec(math={"table": [1, 2]}, rules_version="1.0.1").spec_hash() != base  # reglas
    assert (
        spec(math={"table": [1, 2]}, status=GameStatus.AVAILABLE).spec_hash() == base
    )  # la disponibilidad es mutable y aparte


def test_clave_de_version() -> None:
    assert spec().key == ("abcgame", "var1", "1.0.0", "1.0.0", "1.0.0")


# ------------------------------------------------------------------------------------------------ registro
def test_una_version_publicada_no_se_puede_redefinir() -> None:
    reg = GameRegistry()
    reg.register(UniformThreshold())
    reg.register(UniformThreshold())  # idéntica: idempotente
    changed = UniformThreshold()
    changed.spec = changed.spec.model_copy(update={"max_bet": 999})
    with pytest.raises(RegistryError, match="crea una versión|cambia la versión"):
        reg.register(changed)


def test_nuevas_versiones_conviven_y_se_elige_la_ultima() -> None:
    reg = GameRegistry()
    reg.register(Wheel(paytable="1.0.0"))
    reg.register(Wheel(paytable="1.1.0", big=(6, 1)))
    reg.register(Wheel(paytable="1.10.0", big=(7, 1)))  # 1.10.0 > 1.9.0 (orden NUMÉRICO, no de texto)
    reg.register(Wheel(paytable="1.9.0", big=(6, 1)))
    assert reg.latest("test_wheel", "w100").spec.paytable_version == "1.10.0"  # type: ignore[union-attr]
    assert (
        reg.get_exact(("test_wheel", "w100", "1.0.0", "1.0.0", "1.0.0")) is not None
    )  # las anteriores siguen disponibles
    assert len(reg.all()) == 4


def test_el_catalogo_publico_nunca_lista_herramientas_de_prueba_ni_desactivados() -> None:
    reg = GameRegistry()
    reg.register(UniformThreshold())  # TEST_ONLY
    reg.register(UniformThreshold(status=GameStatus.DISABLED, game_id="test_off"))
    assert reg.public_catalog() == []
    reg.register(UniformThreshold(status=GameStatus.AVAILABLE, game_id="test_on"))
    assert [s.game_id for s in reg.public_catalog()] == ["test_on"]


def test_el_registro_de_produccion_solo_contiene_los_juegos_reales_y_ninguna_herramienta_de_prueba() -> None:
    """Fase 1: el casino ofrece SEIS juegos; lo retirado queda desactivado, solo para su historial. Nada de tests/ (juegos sintéticos) puede estar en producción."""
    games = get_registry().all()
    assert [(g.spec.game_id, g.spec.variant_id, g.spec.status) for g in games] == [
        ("dados", "suma_2d6", GameStatus.AVAILABLE),
        ("blackjack", "bj6_s17", GameStatus.DISABLED),
        ("blackjack", "bj6_s17_value_split", GameStatus.AVAILABLE),
        ("ruleta", "europea_0", GameStatus.AVAILABLE),
        ("baccarat", "punto_banco_8", GameStatus.AVAILABLE),
        ("casino_holdem", "holdem_casa", GameStatus.AVAILABLE),  # Póker: contra la casa
        ("crash", "curva_v1", GameStatus.AVAILABLE),
        ("futbol_1x2", "partido_1x2", GameStatus.AVAILABLE),  # Fase 2: apuestas deportivas
        ("futbol_boleto", "boleto", GameStatus.AVAILABLE),  # sencilla o parlay (1.0.0)
        ("futbol_boleto", "boleto", GameStatus.AVAILABLE),  # 1.1.0: + combo del mismo partido
        # retirados (Fase 1): registrados DESACTIVADOS, solo para su historial
        ("slots", "vogel_5x3_20", GameStatus.DISABLED),
        ("plinko", "tablero_v1", GameStatus.DISABLED),
        ("mines", "campo_25", GameStatus.DISABLED),
        ("poker", "holdem_nl_bots", GameStatus.DISABLED),
        ("poker", "holdem_nl_bots", GameStatus.DISABLED),
        ("poker_mesas", "holdem_nl_humanos", GameStatus.DISABLED),
    ]
    assert [s.game_id for s in get_registry().public_catalog()] == [
        "dados",
        "blackjack",
        "ruleta",
        "baccarat",
        "casino_holdem",
        "crash",
        "futbol_1x2",
        "futbol_boleto",
        "futbol_boleto",  # versiones 1.0.0 y 1.1.0
    ]
    assert all(not g.spec.game_id.startswith("test_") for g in games)


# ------------------------------------------------------------------------------------------------ contrato
def test_la_firma_de_draw_no_recibe_nada_del_jugador() -> None:
    """Imparcialidad por construcción: el único paso aleatorio recibe SOLO los parámetros de la apuesta y el RNG."""
    assert list(inspect.signature(Game.draw).parameters) == ["self", "params", "rng"]
    assert list(inspect.signature(Game.evaluate).parameters) == ["self", "params", "raw"]
    assert list(inspect.signature(Game.payout).parameters) == ["self", "bet", "params", "evaluation"]
    for name in ("user", "balance", "wallet", "history", "player", "streak"):
        for fn in (Game.draw, Game.evaluate, Game.payout, Game.outcomes, Game.parse_params):
            assert name not in inspect.signature(fn).parameters


def test_los_metodos_abstractos_obligan_a_implementar_el_contrato() -> None:
    class Incomplete(Game):
        pass

    with pytest.raises(TypeError):
        Incomplete()  # type: ignore[abstract]


def test_parametros_estrictos_rechazan_campos_extra_y_fuera_de_rango() -> None:
    g = UniformThreshold()
    for bad in ({"target": 0}, {"target": 100}, {"target": "5"}, {"target": 5, "win": True}, {}):
        with pytest.raises(ValidationError):
            g.parse_params(bad)
    assert g.parse_params({"target": 50}).model_dump() == {"target": 50}


# ------------------------------------------------------------------------------------------------ máquina de estados
def test_transiciones_validas_e_invalidas() -> None:
    assert set(TRANSITIONS) == set(ROUND_STATES)
    assert all(TRANSITIONS[s] == () for s in TERMINAL_STATES)  # los finales no avanzan
    valid = {(a, b) for a, bs in TRANSITIONS.items() for b in bs}
    assert valid == {
        ("CREATED", "VALIDATED"), ("CREATED", "FAILED"), ("VALIDATED", "RESERVED"), ("VALIDATED", "FAILED"),
        ("RESERVED", "RUNNING"), ("RESERVED", "REFUNDED"), ("RESERVED", "FAILED"),
        ("RUNNING", "SETTLED"), ("RUNNING", "REFUNDED"), ("RUNNING", "FAILED"),
    }  # fmt: skip
    invalid = [p for p in itertools.product(ROUND_STATES, repeat=2) if p not in valid]
    assert (
        ("SETTLED", "SETTLED") in invalid and ("SETTLED", "RUNNING") in invalid and ("REFUNDED", "RESERVED") in invalid
    )
    assert ("RESERVED", "SETTLED") in invalid  # no se puede liquidar sin pasar por RUNNING (resultado)
    assert ("CREATED", "RESERVED") in invalid  # no se reserva sin validar
