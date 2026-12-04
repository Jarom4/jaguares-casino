"""Reglas económicas puras (sin base de datos): holgura, premios, liberación, bono y recarga."""

import random
from datetime import UTC, datetime, timedelta

import pytest

from app.modules.wallet import economy

CAP = 1_000_000
NOW = datetime(2026, 11, 24, 12, 0, tzinfo=UTC)


def h(hours: float) -> timedelta:
    return timedelta(hours=hours)


# ------------------------------------------------------------------------------------------------ holgura y premios
def test_holgura_y_patrimonio() -> None:
    assert economy.headroom(900_000, 100_000) == 0
    assert economy.headroom(0, 0) == CAP
    assert economy.net_worth(1, 2, 3) == 6  # el excedente cuenta para el patrimonio


@pytest.mark.parametrize(
    "prize,headroom,expected",
    [
        (0, 100, (0, 0)),
        (50, 100, (50, 0)),  # cabe entero
        (100, 100, (100, 0)),  # justo en el límite
        (101, 100, (100, 1)),  # uno por encima
        (300_000, 100_000, (100_000, 200_000)),  # ejemplo de docs/08 §4
        (5_000_000, 0, (0, 5_000_000)),  # sin holgura: todo al excedente (excedente grande)
        (7, 0, (0, 7)),
    ],
)
def test_el_premio_se_acredita_integro(prize: int, headroom: int, expected: tuple[int, int]) -> None:
    to_a, to_s = economy.split_prize(prize, headroom)
    assert (to_a, to_s) == expected and to_a + to_s == prize


def test_premios_y_holguras_negativos_se_rechazan() -> None:
    with pytest.raises(ValueError, match="negativos"):
        economy.split_prize(-1, 10)
    with pytest.raises(ValueError, match="negativos"):
        economy.split_prize(1, -10)


def test_propiedad_el_premio_nunca_se_pierde_ni_supera_la_holgura() -> None:
    rng = random.Random(7)
    for _ in range(5_000):
        prize = rng.choice([0, 1, rng.randint(0, 3_000_000)])
        hol = rng.choice([0, rng.randint(0, CAP)])
        a, s = economy.split_prize(prize, hol)
        assert a + s == prize and 0 <= a <= hol and s >= 0 and (s == 0 or a == hol)


@pytest.mark.parametrize(
    "surplus,available,reserved,expected",
    [
        (200_000, 999_000, 0, 1_000),  # liberación parcial
        (500, 100, 0, 500),  # liberación total (cabe todo el excedente)
        (200_000, 1_000_000, 0, 0),  # sin holgura
        (0, 0, 0, 0),  # sin excedente
        (10**9, 0, 0, CAP),  # excedente enorme: máximo la holgura
        (300_000, 800_000, 100_000, 100_000),  # el reservado también ocupa el tope
    ],
)
def test_maximo_liberable(surplus: int, available: int, reserved: int, expected: int) -> None:
    assert economy.max_release(surplus, available, reserved) == expected


def test_propiedad_liberar_nunca_supera_el_tope_ni_el_excedente() -> None:
    rng = random.Random(11)
    for _ in range(5_000):
        a = rng.randint(0, CAP)
        r = rng.randint(0, CAP - a)
        s = rng.randint(0, 5_000_000)
        x = economy.max_release(s, a, r)
        assert 0 <= x <= s and a + r + x <= CAP and (x == s or a + r + x == CAP)


# ------------------------------------------------------------------------------------------------ bono diario
def test_bono_primera_concesion() -> None:
    assert economy.bonus_status(None, NOW, 10_000, 0) == economy.BonusStatus(True, None, None)


def test_bono_enfriamiento_de_24_horas() -> None:
    last = NOW - h(23.9)
    st = economy.bonus_status(last, NOW, 10_000, 0)
    assert (st.eligible, st.reason, st.available_at) == (False, "cooldown", last + h(24))
    assert economy.bonus_status(NOW - h(24), NOW, 10_000, 0).eligible is True  # exactamente 24 h
    assert economy.bonus_status(NOW - h(30), NOW, 10_000, 0).eligible is True


@pytest.mark.parametrize(
    "a,r,eligible", [(999_000, 0, True), (999_001, 0, False), (500_000, 499_500, False), (1_000_000, 0, False)]
)
def test_bono_exige_holgura_de_1000(a: int, r: int, eligible: bool) -> None:
    st = economy.bonus_status(None, NOW, a, r)
    assert st.eligible is eligible and (eligible or st.reason == "no_headroom")


def test_sin_holgura_el_bono_no_gasta_enfriamiento() -> None:
    """El estado es puro: un rechazo no devuelve ningún `último cobro` nuevo, así que el enfriamiento no cambia."""
    st = economy.bonus_status(None, NOW, 1_000_000, 0)
    assert st.eligible is False and st.available_at is None  # no hay cuenta atrás: no se consumió nada


# ------------------------------------------------------------------------------------------------ recarga
def rs(
    a: int = 0, r: int = 0, s: int = 0, open_res: int = 0, topups: list[datetime] | None = None
) -> economy.RechargeStatus:
    return economy.recharge_status(a, r, s, open_res, topups or [], NOW)


def test_recarga_solo_con_patrimonio_cero_y_sin_apuestas_abiertas() -> None:
    assert rs().eligible is True
    assert rs(a=1).reason == "has_funds"
    assert rs(r=1).reason == "has_funds"
    assert rs(s=1).reason == "has_funds"  # con excedente no hay recarga
    assert rs(open_res=1).reason == "open_bets"


def test_recarga_enfriamiento_de_12_horas() -> None:
    st = rs(topups=[NOW - h(11.9)])
    assert (st.eligible, st.reason, st.available_at) == (False, "cooldown", NOW - h(11.9) + h(12))
    assert rs(topups=[NOW - h(12)]).eligible is True


def test_recarga_maximo_tres_por_siete_dias_moviles() -> None:
    t = [NOW - h(13), NOW - h(30), NOW - h(60)]  # tres en la ventana, ya pasó el enfriamiento de 12 h
    st = rs(topups=t)
    assert (st.eligible, st.reason, st.used_in_window) == (False, "weekly_limit", 3)
    assert st.available_at == (NOW - h(60)) + timedelta(days=7)  # cuando sale la más antigua de las tres
    # la ventana es MÓVIL: pasado ese momento vuelve a estar disponible
    later = (NOW - h(60)) + timedelta(days=7) + timedelta(seconds=1)
    assert economy.recharge_status(0, 0, 0, 0, t, later).eligible is True
    # dos en la ventana: aún caben
    assert rs(topups=t[:2]).eligible is True
    # una de hace 8 días no cuenta
    assert rs(topups=[NOW - timedelta(days=8), NOW - h(13), NOW - h(30)]).eligible is True


def test_recarga_limite_semanal_y_enfriamiento_toman_la_fecha_mas_tardia() -> None:
    t = [NOW - h(1), NOW - h(30), NOW - h(60)]
    st = rs(topups=t)
    assert st.reason == "weekly_limit" and st.available_at == (NOW - h(60)) + timedelta(days=7)


def test_rechazos_de_recarga_no_modifican_el_estado() -> None:
    topups = [NOW - h(1)]
    before = list(topups)
    assert rs(a=5, topups=topups).eligible is False
    assert topups == before  # un rechazo no añade ninguna recarga: no consume límites
