"""Registro, verificación de correo (Mailpit real), inicio de sesión y protección contra fuerza bruta."""

import httpx
import pytest

from tests.conftest import (
    STRONG_PW,
    db_scalar,
    login,
    mailpit_subjects,
    mailpit_token,
    register,
    register_verified,
    unique_alias,
    unique_email,
)


async def test_registro_verificacion_y_login(client: httpx.AsyncClient) -> None:
    email, _ = await register(client)
    # Sin verificar el correo no se puede iniciar sesión.
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    assert r.status_code == 403 and r.json()["error"]["code"] == "email_not_verified"

    token = await mailpit_token(email, expect_in_subject="Verifica")
    r = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert r.status_code == 200
    # El token es de un solo uso.
    r = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_token"

    r = await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    assert r.status_code == 200 and r.json()["state"] == "ok"
    cookie = r.headers["set-cookie"].lower()
    for flag in ("__host-vc_session=", "httponly", "secure", "samesite=lax", "path=/"):
        assert flag in cookie, cookie
    assert "domain=" not in cookie  # requisito del prefijo __Host-


async def test_registro_respuesta_uniforme_con_correo_existente(client: httpx.AsyncClient) -> None:
    email, _ = await register_verified(client)
    nuevo = await client.post(
        "/api/v1/auth/register",
        json={"email": unique_email(), "alias": unique_alias(), "password": STRONG_PW, "age_confirmed": True},
    )
    repetido = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "alias": unique_alias(), "password": STRONG_PW, "age_confirmed": True},
    )
    assert (nuevo.status_code, nuevo.json()) == (repetido.status_code, repetido.json())
    # La persona dueña del correo recibe un aviso, pero nunca un token nuevo.
    asuntos = await mailpit_subjects(email)
    assert len(asuntos) == 2, asuntos


async def test_alias_repetido_y_reservado(client: httpx.AsyncClient) -> None:
    _, alias = await register(client)
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": unique_email(), "alias": alias.upper(), "password": STRONG_PW, "age_confirmed": True},
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "alias_taken"
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": unique_email(), "alias": "admin", "password": STRONG_PW, "age_confirmed": True},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "invalid_alias"


@pytest.mark.parametrize(
    ("password", "reason"),
    [
        ("corta-123", "too_short"),
        ("passwordpassword", "repetitive"),
        ("aaaaaaaaaaaaaaaaaaaa", "repetitive"),
        ("abcdefghijklmnopqrstuvwxyz", "repetitive"),
    ],
)
async def test_politica_de_contrasenas(client: httpx.AsyncClient, password: str, reason: str) -> None:
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": unique_email(), "alias": unique_alias(), "password": password, "age_confirmed": True},
    )
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "weak_password" and r.json()["error"]["reason"] == reason


async def test_frase_larga_sin_reglas_de_composicion_es_valida(client: httpx.AsyncClient) -> None:
    # NIST 800-63B-4: la longitud importa; no se exigen mayúsculas, números ni símbolos.
    await register(client, password="mi gato come pescado los jueves por la tarde")


async def test_mayoria_de_edad_obligatoria_y_se_guarda(client: httpx.AsyncClient) -> None:
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": unique_email(), "alias": unique_alias(), "password": STRONG_PW, "age_confirmed": False},
    )
    assert r.status_code == 422 and r.json()["error"]["code"] == "age_required"
    email, _ = await register(client)
    assert await db_scalar("SELECT age_confirmed_at IS NOT NULL FROM users WHERE email = :e", e=email) is True


async def test_entradas_estrictas(client: httpx.AsyncClient) -> None:
    base = {"email": unique_email(), "alias": unique_alias(), "password": STRONG_PW, "age_confirmed": True}
    r = await client.post("/api/v1/auth/register", json={**base, "roles": ["admin"]})
    assert r.status_code == 422  # campos extra prohibidos (mass assignment)
    r = await client.post("/api/v1/auth/register", json={**base, "password": "x" * 300})
    assert r.status_code == 422
    r = await client.post("/api/v1/auth/login", content=b"no es json", headers={"Content-Type": "application/json"})
    assert r.status_code == 422
    # El error de validación nunca devuelve el valor recibido.
    r = await client.post("/api/v1/auth/login", json={"email": "x", "password": ["secreto-1234567890"]})
    assert r.status_code == 422 and "secreto-1234567890" not in r.text


async def test_login_mismo_error_para_usuario_inexistente_y_clave_incorrecta(client: httpx.AsyncClient) -> None:
    email, _ = await register_verified(client)
    mala = await client.post("/api/v1/auth/login", json={"email": email, "password": "otra-clave-incorrecta-1"})
    fantasma = await client.post(
        "/api/v1/auth/login", json={"email": unique_email("nadie"), "password": "otra-clave-incorrecta-1"}
    )
    assert mala.status_code == fantasma.status_code == 401
    a, b = mala.json()["error"], fantasma.json()["error"]
    assert (a["code"], a["message"]) == (b["code"], b["message"])


async def test_fuerza_bruta_bloquea_y_es_uniforme(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    email, _ = await register_verified(client)
    async with make_client() as atacante:
        for _ in range(4):
            r = await atacante.post("/api/v1/auth/login", json={"email": email, "password": "intento-incorrecto-99"})
            assert r.status_code == 401
        r = await atacante.post("/api/v1/auth/login", json={"email": email, "password": "intento-incorrecto-99"})
        assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
        # El bloqueo es por cuenta+IP: la persona legítima, desde otra IP, SÍ entra (ver test_ratelimit.py).
        async with make_client() as otra_ip:
            r = await otra_ip.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
            assert r.status_code == 200
        # Un correo inexistente se bloquea exactamente igual: no se puede distinguir.
        fantasma = unique_email("nadie")
        codes = [
            (
                await atacante.post("/api/v1/auth/login", json={"email": fantasma, "password": "intento-incorrecto-99"})
            ).status_code
            for _ in range(5)
        ]
        assert codes == [401, 401, 401, 401, 429]


async def test_limite_de_registros_por_ip(make_client) -> None:  # type: ignore[no-untyped-def]
    async with make_client("10.99.0.1") as c:
        codes = []
        for _ in range(11):
            r = await c.post(
                "/api/v1/auth/register",
                json={"email": unique_email(), "alias": unique_alias(), "password": STRONG_PW, "age_confirmed": True},
            )
            codes.append(r.status_code)
        assert codes[:10] == [202] * 10 and codes[10] == 429


async def test_login_exitoso_borra_el_contador_de_fallos(client: httpx.AsyncClient) -> None:
    email, _ = await register_verified(client)
    for _ in range(3):
        await client.post("/api/v1/auth/login", json={"email": email, "password": "intento-incorrecto-99"})
    await login(client, email)
    for _ in range(4):
        r = await client.post("/api/v1/auth/login", json={"email": email, "password": "intento-incorrecto-99"})
        assert r.status_code == 401
