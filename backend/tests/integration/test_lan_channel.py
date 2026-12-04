"""H6 · Modo de red local: origen EXACTO por canal, administración solo local y configuración que solo admite IP privadas."""

import httpx
import pytest
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from tests.conftest import ORIGIN, admin_with_mfa, player

LAN = "https://192.168.100.4:8443"
VIA_LAN = {"X-Vogel-Channel": "lan"}
URL = "/api/v1/games/fairness/commit"


@pytest.fixture
def lan_on(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(get_settings(), "lan_origin", LAN)


@pytest.mark.parametrize(
    "value",
    [
        "http://192.168.1.2:8443",
        "https://8.8.8.8:8443",
        "https://100.64.0.1:8443",
        "https://169.254.1.1:8443",
        "https://127.0.0.1:8443",
        "https://192.168.1.2",
        "https://casino.example.com:8443",
        "https://192.168.1.2:8443/",
        "https://0.0.0.0:8443",
        "https://172.32.0.1:8443",
    ],
)
def test_lan_origin_solo_admite_https_y_direcciones_privadas(value: str) -> None:
    with pytest.raises((ValidationError, ValueError)):
        Settings(lan_origin=value)


@pytest.mark.parametrize(
    "value", ["", "https://10.0.0.5:8443", "https://172.20.1.1:8443", "https://192.168.100.4:8443"]
)
def test_lan_origin_valido(value: str) -> None:
    assert Settings(lan_origin=value).lan_origin == value


async def test_modo_lan_apagado_rechaza_toda_mutacion_que_llegue_por_la_red(client: httpx.AsyncClient) -> None:
    p = await player(client)
    for origin in (ORIGIN, LAN):
        r = await client.post(URL, headers={**p["csrf"], **VIA_LAN, "Origin": origin})
        assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_origin", origin


async def test_cada_canal_solo_acepta_su_propio_origen(client: httpx.AsyncClient, lan_on: None) -> None:
    p = await player(client)
    ok = await client.post(URL, headers={**p["csrf"], **VIA_LAN, "Origin": LAN})
    assert ok.status_code == 200, ok.text
    local = await client.post(URL, headers={**p["csrf"], "X-Vogel-Channel": "local", "Origin": ORIGIN})
    assert local.status_code == 200, local.text
    for headers in (
        {**VIA_LAN, "Origin": ORIGIN},
        {"X-Vogel-Channel": "local", "Origin": LAN},
        {"Origin": LAN},
        {**VIA_LAN, "Origin": "https://192.168.100.5:8443"},
        {**VIA_LAN, "Origin": "http://192.168.100.4:8443"},
        {**VIA_LAN, "Origin": "https://evil.example"},
        {**VIA_LAN, "Origin": "null"},
        {"X-Vogel-Channel": "cualquier-cosa", "Origin": ORIGIN},
    ):
        r = await client.post(URL, headers={**p["csrf"], **headers})
        assert r.status_code == 403, headers
    # el token CSRF se sigue exigiendo por la red local
    assert (await client.post(URL, headers={**VIA_LAN, "Origin": LAN})).status_code == 403


async def test_la_cuenta_de_administracion_no_funciona_desde_la_red_local(
    client: httpx.AsyncClient, lan_on: None
) -> None:
    await admin_with_mfa(client)
    assert (await client.get("/api/v1/me")).status_code == 200
    for path in ("/api/v1/me", "/api/v1/admin/users", "/api/v1/wallet"):
        r = await client.get(path, headers=VIA_LAN)
        assert r.status_code == 403 and r.json()["error"]["code"] == "admin_local_only", path


# --- Fase 3 · canal de Internet (Caddy de producción marca X-Vogel-Channel: public)
VIA_INTERNET = {"X-Vogel-Channel": "public"}


async def test_por_internet_solo_se_acepta_el_origen_publico(client: httpx.AsyncClient) -> None:
    p = await player(client)
    ok = await client.post(URL, headers={**p["csrf"], **VIA_INTERNET, "Origin": ORIGIN})
    assert ok.status_code == 200, ok.text
    for origin in (LAN, "https://evil.example", "null"):
        r = await client.post(URL, headers={**p["csrf"], **VIA_INTERNET, "Origin": origin})
        assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_origin", origin


async def test_por_internet_la_administracion_esta_apagada_por_defecto(client: httpx.AsyncClient) -> None:
    await admin_with_mfa(client)
    for path in ("/api/v1/me", "/api/v1/admin/users"):
        r = await client.get(path, headers=VIA_INTERNET)
        assert r.status_code == 403 and r.json()["error"]["code"] == "admin_internet_off", path


async def test_por_internet_la_administracion_se_activa_solo_de_forma_explicita(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(get_settings(), "admin_from_internet", True)
    await admin_with_mfa(client)
    assert (await client.get("/api/v1/admin/users", headers=VIA_INTERNET)).status_code == 200
    # la red local sigue sin poder usar la administración aunque Internet esté activada
    r = await client.get("/api/v1/admin/users", headers=VIA_LAN)
    assert r.status_code == 403 and r.json()["error"]["code"] == "admin_local_only"


async def test_un_jugador_usa_el_casino_por_internet(client: httpx.AsyncClient) -> None:
    await player(client)
    assert (await client.get("/api/v1/wallet", headers=VIA_INTERNET)).status_code == 200
