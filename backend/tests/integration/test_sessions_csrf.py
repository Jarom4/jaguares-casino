"""Sesiones (rotación, revocación, caducidad) y protección CSRF / Origin."""

import httpx
import pytest

from tests.conftest import ORIGIN, STRONG_PW, csrf, db_exec, get_cookie, login, player, register_verified, set_cookie

_token = get_cookie


async def _replay(make_client, token: str, path: str = "/api/v1/me") -> int:  # type: ignore[no-untyped-def]
    """Reutiliza un token capturado desde otro cliente (otro navegador / otra IP)."""
    async with make_client() as other:
        set_cookie(other, token)
        return (await other.get(path)).status_code


async def test_logout_revoca_y_el_token_robado_no_sirve(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    p = await player(client)
    token = _token(client)
    assert await _replay(make_client, token) == 200  # mientras está viva, el token funciona
    r = await client.post("/api/v1/auth/logout", headers=p["csrf"])
    assert r.status_code == 200
    assert await _replay(make_client, token) == 401  # revocado en el servidor
    assert (await client.get("/api/v1/me")).status_code == 401


async def test_login_rota_la_sesion_previa(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    email, _ = await register_verified(client)
    await login(client, email)
    viejo = _token(client)
    await login(client, email)
    nuevo = _token(client)
    assert viejo != nuevo
    assert await _replay(make_client, viejo) == 401  # sin fijación de sesión
    assert await _replay(make_client, nuevo) == 200


@pytest.mark.parametrize("columna", ["idle_expires_at", "expires_at"])
async def test_caducidad_inactiva_y_absoluta(client: httpx.AsyncClient, columna: str) -> None:
    p = await player(client)
    await db_exec(
        f"UPDATE sessions SET {columna} = now() - interval '1 second' "  # noqa: S608 - columna fija del parametrize
        "WHERE user_id = (SELECT id FROM users WHERE email = :e)",
        e=p["email"],
    )
    r = await client.get("/api/v1/me")
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"


async def test_token_no_se_guarda_en_claro(client: httpx.AsyncClient) -> None:
    p = await player(client)
    token = _token(client)
    from tests.conftest import db_scalar

    stored = await db_scalar(
        "SELECT encode(token_hash, 'hex') FROM sessions WHERE user_id = (SELECT id FROM users WHERE email = :e)",
        e=p["email"],
    )
    assert stored and token not in stored and len(stored) == 64  # solo el SHA-256


async def test_listar_y_cerrar_otras_sesiones(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    email, _ = await register_verified(client)
    d1 = await login(client, email)
    async with make_client() as segundo:
        d2 = await login(segundo, email)
        r = await client.get("/api/v1/me/sessions")
        assert r.status_code == 200 and len(r.json()) == 2
        assert sum(1 for s in r.json() if s["current"]) == 1
        r = await client.post("/api/v1/me/sessions/revoke-others", headers=csrf(d1))
        assert r.status_code == 200
        assert (await segundo.get("/api/v1/me")).status_code == 401  # revocada de inmediato
        assert (await client.get("/api/v1/me")).status_code == 200
    _ = d2


# ----------------------------------------------------------------------------------------------- CSRF
async def test_csrf_origin_obligatorio_en_mutaciones(make_client) -> None:  # type: ignore[no-untyped-def]
    cuerpo = {"email": "a@example.com", "password": STRONG_PW}
    async with make_client(with_origin=False) as sin_origin:
        r = await sin_origin.post("/api/v1/auth/login", json=cuerpo)
        assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_origin"
    async with make_client() as c:
        for origen in ("https://evil.example", "http://localhost:8443", "https://localhost:8443.evil.example", "null"):
            r = await c.post("/api/v1/auth/login", json=cuerpo, headers={"Origin": origen})
            assert r.status_code == 403, origen
        # Las lecturas (GET) no exigen Origin
        assert (await c.get("/api/health")).status_code == 200


async def test_csrf_token_por_sesion(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    a = await player(client)
    cambio = {"current_password": STRONG_PW, "new_password": "una-contrasena-nueva-muy-larga-1"}
    r = await client.post("/api/v1/me/password", json=cambio)  # sin token
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_token"
    r = await client.post("/api/v1/me/password", json=cambio, headers={"X-CSRF-Token": "x" * 64})
    assert r.status_code == 403
    # Un token válido de OTRA sesión tampoco sirve.
    async with make_client() as c2:
        b = await player(c2)
        r = await client.post("/api/v1/me/password", json=cambio, headers=b["csrf"])
        assert r.status_code == 403
    # El token propio sí funciona.
    r = await client.post("/api/v1/me/password", json=cambio, headers=a["csrf"])
    assert r.status_code == 200, r.text


async def test_csrf_origin_cross_site_con_cookie_valida_es_rechazado(client: httpx.AsyncClient) -> None:
    p = await player(client)
    # Simula un formulario de otro sitio: el navegador enviaría la cookie, pero Origin sería el del atacante.
    r = await client.post("/api/v1/auth/logout", headers={**p["csrf"], "Origin": "https://evil.example"})
    assert r.status_code == 403
    assert (await client.get("/api/v1/me")).status_code == 200  # la sesión sigue intacta


async def test_origen_publico_configurado() -> None:
    from app.core.config import get_settings

    assert get_settings().public_origin == ORIGIN
