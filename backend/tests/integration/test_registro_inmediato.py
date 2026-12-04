"""Registro inmediato (configuración del casino desde la Fase 3): sin correo de verificación, la cuenta queda activa, con
el saldo inicial y la sesión iniciada. Entrada con alias o correo; al salir hay que volver a escribir usuario y contraseña."""

from collections.abc import Iterator

import httpx
import pytest

from app.core.config import get_settings
from tests.conftest import STRONG_PW, db_scalar, unique_alias, unique_email


@pytest.fixture(autouse=True)
def sin_verificacion() -> Iterator[None]:
    s = get_settings()
    antes = s.email_verification_required
    object.__setattr__(s, "email_verification_required", False)
    yield
    object.__setattr__(s, "email_verification_required", antes)


async def _registrar(client: httpx.AsyncClient, email: str, alias: str, password: str = STRONG_PW) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/register",
        json={"email": email, "alias": alias, "password": password, "age_confirmed": True},
    )


async def test_registro_crea_cuenta_activa_con_saldo_y_sesion(client: httpx.AsyncClient) -> None:
    email, alias = unique_email(), unique_alias()
    r = await _registrar(client, email, alias)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["state"] == "ok" and body["csrf_token"]
    assert "__host-vc_session=" in r.headers["set-cookie"].lower()
    me = (await client.get("/api/v1/me")).json()
    assert me["alias"] == alias and me["email_verified"] is False
    assert (await client.get("/api/v1/wallet")).json()["available"] == 10_000
    assert await db_scalar("SELECT status FROM users WHERE email = :e", e=email) == "active"
    # el saldo inicial se entrega UNA sola vez
    n = await db_scalar(
        "SELECT count(*) FROM ledger_transactions t JOIN users u ON u.id = t.stream_id "
        "WHERE u.email = :e AND t.type = 'signup_grant'",
        e=email,
    )
    assert n == 1


async def test_salir_y_volver_a_entrar_con_alias_o_correo(make_client) -> None:  # type: ignore[no-untyped-def]
    email, alias = unique_email(), unique_alias()
    async with make_client() as c:
        r = await _registrar(c, email, alias)
        csrf = {"X-CSRF-Token": r.json()["csrf_token"]}
        assert (await c.post("/api/v1/auth/logout", headers=csrf)).status_code == 200
        # tras salir, la sesión ya no sirve: hay que volver a escribir usuario y contraseña
        assert (await c.get("/api/v1/me")).status_code == 401
        r = await c.post("/api/v1/auth/login", json={"email": alias.upper(), "password": STRONG_PW})
        assert r.status_code == 200 and r.json()["state"] == "ok"
        assert (await c.get("/api/v1/me")).json()["alias"] == alias
    async with make_client() as c:
        r = await c.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
        assert r.status_code == 200 and r.json()["state"] == "ok"


async def test_mismo_error_para_alias_inexistente_y_clave_incorrecta(make_client) -> None:  # type: ignore[no-untyped-def]
    email, alias = unique_email(), unique_alias()
    async with make_client() as c:
        await _registrar(c, email, alias)
    async with make_client() as c:
        a = await c.post("/api/v1/auth/login", json={"email": alias, "password": "otra-frase-equivocada-123"})
        b = await c.post("/api/v1/auth/login", json={"email": unique_alias(), "password": "otra-frase-equivocada-123"})
        assert a.status_code == b.status_code == 401
        ea, eb = a.json()["error"], b.json()["error"]
        assert (ea["code"], ea["message"]) == (eb["code"], eb["message"])


async def test_alternar_alias_y_correo_no_da_intentos_extra(make_client) -> None:  # type: ignore[no-untyped-def]
    email, alias = unique_email(), unique_alias()
    async with make_client() as c:
        await _registrar(c, email, alias)
    codes = []
    for i in range(18):  # el tope por cuenta es 15 fallos
        async with make_client() as c:  # IP distinta en cada intento: solo cuenta el contador de la cuenta
            ident = alias if i % 2 else email
            r = await c.post("/api/v1/auth/login", json={"email": ident, "password": "otra-frase-equivocada-123"})
            codes.append(r.status_code)
    assert 429 in codes, codes


async def test_correo_y_alias_repetidos(client: httpx.AsyncClient) -> None:
    email, alias = unique_email(), unique_alias()
    assert (await _registrar(client, email, alias)).status_code == 201
    r = await _registrar(client, email, unique_alias())
    assert r.status_code == 409 and r.json()["error"]["code"] == "email_taken"
    r = await _registrar(client, unique_email(), alias)
    assert r.status_code == 409 and r.json()["error"]["code"] == "alias_taken"


async def test_cuenta_pendiente_antigua_se_activa_al_entrar(make_client) -> None:  # type: ignore[no-untyped-def]
    email, alias = unique_email(), unique_alias()
    object.__setattr__(get_settings(), "email_verification_required", True)
    async with make_client() as c:
        assert (await _registrar(c, email, alias)).status_code == 202  # cuenta pendiente, como antes
    object.__setattr__(get_settings(), "email_verification_required", False)
    async with make_client() as c:
        r = await c.post("/api/v1/auth/login", json={"email": alias, "password": STRONG_PW})
        assert r.status_code == 200 and r.json()["state"] == "ok"
        assert (await c.get("/api/v1/wallet")).json()["available"] == 10_000
