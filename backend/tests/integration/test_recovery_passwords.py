"""Recuperación de acceso, cambio de contraseña y reenvío de verificación (tokens de un solo uso)."""

import httpx

from tests.conftest import (
    STRONG_PW,
    csrf,
    db_exec,
    db_scalar,
    login,
    mailpit_count,
    mailpit_token,
    player,
    register,
    register_verified,
    unique_email,
)

NUEVA = "otra-frase-larga-y-distinta-2026"


async def test_olvide_mi_contrasena_respuesta_identica_exista_o_no(client: httpx.AsyncClient) -> None:
    email, _ = await register_verified(client)
    existente = await client.post("/api/v1/auth/forgot-password", json={"email": email})
    inexistente = await client.post("/api/v1/auth/forgot-password", json={"email": unique_email("nadie")})
    assert (
        (existente.status_code, existente.json())
        == (inexistente.status_code, inexistente.json())
        == (202, existente.json())
    )
    assert await mailpit_token(email, expect_in_subject="Restablece")  # solo la cuenta real recibe correo


async def test_restablecer_contrasena_un_solo_uso_y_revoca_sesiones(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    email, _ = await register_verified(client)
    await login(client, email)  # sesión abierta antes del restablecimiento
    async with make_client() as otro:
        await otro.post("/api/v1/auth/forgot-password", json={"email": email})
        token = await mailpit_token(email, expect_in_subject="Restablece")
        # Una contraseña débil NO consume el enlace.
        r = await otro.post("/api/v1/auth/reset-password", json={"token": token, "new_password": "corta"})
        assert r.status_code == 422
        r = await otro.post("/api/v1/auth/reset-password", json={"token": token, "new_password": NUEVA})
        assert r.status_code == 200
        r = await otro.post("/api/v1/auth/reset-password", json={"token": token, "new_password": NUEVA + "x"})
        assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_token"
    assert (await client.get("/api/v1/me")).status_code == 401  # todas las sesiones se cerraron
    assert (await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})).status_code == 401
    assert (await client.post("/api/v1/auth/login", json={"email": email, "password": NUEVA})).status_code == 200


async def test_token_de_restablecimiento_caducado(client: httpx.AsyncClient) -> None:
    email, _ = await register_verified(client)
    await client.post("/api/v1/auth/forgot-password", json={"email": email})
    token = await mailpit_token(email, expect_in_subject="Restablece")
    await db_exec("UPDATE email_tokens SET expires_at = now() - interval '1 second' WHERE purpose = 'reset_password'")
    r = await client.post("/api/v1/auth/reset-password", json={"token": token, "new_password": NUEVA})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_token"


async def test_token_de_verificacion_no_sirve_para_restablecer(client: httpx.AsyncClient) -> None:
    email, _ = await register(client)
    token = await mailpit_token(email, expect_in_subject="Verifica")
    r = await client.post("/api/v1/auth/reset-password", json={"token": token, "new_password": NUEVA})
    assert r.status_code == 400  # el propósito del token importa


async def test_tokens_nunca_se_guardan_en_claro(client: httpx.AsyncClient) -> None:
    email, _ = await register(client)
    token = await mailpit_token(email, expect_in_subject="Verifica")
    guardado = await db_scalar("SELECT string_agg(encode(token_hash, 'hex'), ',') FROM email_tokens")
    assert token not in guardado


async def test_reenvio_de_verificacion_uniforme_y_limitado(client: httpx.AsyncClient) -> None:
    email, _ = await register(client)
    r1 = await client.post("/api/v1/auth/resend-verification", json={"email": email})
    r2 = await client.post("/api/v1/auth/resend-verification", json={"email": unique_email("nadie")})
    assert (r1.status_code, r1.json()) == (r2.status_code, r2.json())
    # El token anterior queda invalidado por el nuevo.
    assert await mailpit_count(email) == 2
    codes = [
        (await client.post("/api/v1/auth/resend-verification", json={"email": email})).status_code for _ in range(3)
    ]
    assert 429 in codes


async def test_cambiar_contrasena(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    p = await player(client)
    async with make_client() as segundo:
        await login(segundo, p["email"])
        r = await client.post(
            "/api/v1/me/password",
            json={"current_password": "no-es-la-actual-1234567", "new_password": NUEVA},
            headers=p["csrf"],
        )
        assert r.status_code == 401
        r = await client.post(
            "/api/v1/me/password", json={"current_password": STRONG_PW, "new_password": "corta"}, headers=p["csrf"]
        )
        assert r.status_code == 422
        r = await client.post(
            "/api/v1/me/password", json={"current_password": STRONG_PW, "new_password": NUEVA}, headers=p["csrf"]
        )
        assert r.status_code == 200
        assert (await segundo.get("/api/v1/me")).status_code == 401  # las otras sesiones se cierran
        assert (await client.get("/api/v1/me")).status_code == 200  # la actual continúa
    assert (
        await client.post("/api/v1/auth/login", json={"email": p["email"], "password": STRONG_PW})
    ).status_code == 401
    _ = csrf


async def test_la_contrasena_se_guarda_con_argon2id(client: httpx.AsyncClient) -> None:
    p = await player(client)
    h = await db_scalar("SELECT password_hash FROM users WHERE email = :e", e=p["email"])
    assert h.startswith("$argon2id$") and STRONG_PW not in h
