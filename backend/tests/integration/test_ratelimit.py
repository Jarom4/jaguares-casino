"""Límites de intentos combinados (cuenta+IP, cuenta, IP, operación) y resistencia a evadirlos."""

import httpx
import pytest

from tests.conftest import STRONG_PW, register_verified, unique_email

BAD = "intento-incorrecto-99"


async def _fail(c: httpx.AsyncClient, email: str) -> httpx.Response:
    return await c.post("/api/v1/auth/login", json={"email": email, "password": BAD})


async def test_los_fallos_de_una_ip_no_bloquean_a_la_victima_desde_otra(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    email, _ = await register_verified(client)
    async with make_client("10.50.0.1") as atacante:
        codigos = [(await _fail(atacante, email)).status_code for _ in range(5)]
        assert codigos == [401, 401, 401, 401, 429]  # cuenta+IP bloqueada para el atacante
        r = await _fail(atacante, email)
        assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    # La persona legítima, desde su propia IP, entra con normalidad: el atacante no puede bloquearla con un solo origen.
    async with make_client("10.50.0.2") as legitima:
        r = await legitima.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
        assert r.status_code == 200


async def test_adivinacion_distribuida_activa_el_tope_por_cuenta(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    email, _ = await register_verified(client)
    codigos = []
    for i in range(18):  # 4 fallos por IP (bajo el límite cuenta+IP), muchas IP distintas
        async with make_client(f"10.51.{i // 4}.{i % 4 + 1}") as c:
            codigos.append((await _fail(c, email)).status_code)
    assert 429 in codigos and codigos.index(429) >= 14  # el tope de la cuenta (15 fallos) se activa
    # Con el tope activo ni la contraseña correcta entra desde una IP nueva (protección frente a adivinación distribuida).
    async with make_client("10.51.99.9") as nueva:
        r = await nueva.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
        assert r.status_code == 429


async def test_rociado_de_contrasenas_desde_una_ip_se_corta(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    victima, _ = await register_verified(client)
    async with make_client("10.52.0.1") as atacante:
        codigos = [(await _fail(atacante, unique_email("x"))).status_code for _ in range(27)]  # 27 cuentas distintas
        assert codigos[:24].count(401) == 24 and 429 in codigos[24:]
        # Bloqueada la IP, tampoco puede probar contra una cuenta real.
        r = await atacante.post("/api/v1/auth/login", json={"email": victima, "password": STRONG_PW})
        assert r.status_code == 429


@pytest.mark.parametrize(
    "variante",
    [lambda e: e.upper(), lambda e: " " + e + " ", lambda e: e.title()],
)
async def test_variar_el_identificador_no_reinicia_el_contador(
    client: httpx.AsyncClient, make_client, variante
) -> None:  # type: ignore[no-untyped-def]
    email, _ = await register_verified(client)
    async with make_client("10.53.0.1") as atacante:
        for i in range(4):
            await _fail(atacante, variante(email) if i % 2 else email)
        r = await _fail(atacante, variante(email))
        assert r.status_code == 429  # mayúsculas y espacios comparten el mismo contador


async def test_cuentas_inexistentes_se_limitan_igual_que_las_reales(make_client) -> None:  # type: ignore[no-untyped-def]
    fantasma = unique_email("nadie")
    async with make_client("10.54.0.1") as c:
        assert [(await _fail(c, fantasma)).status_code for _ in range(5)] == [401, 401, 401, 401, 429]


async def test_ipv6_del_mismo_prefijo_comparte_contador(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    email, _ = await register_verified(client)
    codigos = []
    for i in range(5):  # cinco direcciones distintas del mismo /64
        async with make_client(f"2001:db8:1:2::{i + 1}") as c:
            codigos.append((await _fail(c, email)).status_code)
    assert codigos == [401, 401, 401, 401, 429]


async def test_cabecera_xff_de_un_cliente_directo_no_evade_el_limite(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    email, _ = await register_verified(client)
    # Origen NO confiable (IP pública): la cabecera X-Forwarded-For se ignora y no sirve para rotar de identidad.
    async with make_client("8.8.8.8") as c:
        codigos = []
        for i in range(5):
            r = await c.post(
                "/api/v1/auth/login",
                json={"email": email, "password": BAD},
                headers={"X-Forwarded-For": f"203.0.113.{i + 1}"},
            )
            codigos.append(r.status_code)
        assert codigos == [401, 401, 401, 401, 429]


async def test_un_acierto_limpia_cuenta_e_ip_pero_no_el_rociado(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    email, _ = await register_verified(client)
    async with make_client("10.55.0.1") as c:
        for _ in range(3):
            await _fail(c, email)
        assert (await c.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})).status_code == 200
        # El contador cuenta+IP se reinició: otros 4 fallos no bloquean.
        assert [(await _fail(c, email)).status_code for _ in range(4)] == [401] * 4


async def test_limites_por_operacion_y_por_correo(make_client) -> None:  # type: ignore[no-untyped-def]
    victima = unique_email("v")
    codigos = []
    for i in range(5):  # varias IP distintas contra el MISMO correo: el tope por correo corta el envío de avisos
        async with make_client(f"10.56.0.{i + 1}") as c:
            r = await c.post(
                "/api/v1/auth/register",
                json={"email": victima, "alias": f"alias{i}x{i}y", "password": STRONG_PW, "age_confirmed": True},
            )
            codigos.append(r.status_code)
    assert codigos[:3] == [202, 202, 202] and codigos[3:] == [429, 429]
