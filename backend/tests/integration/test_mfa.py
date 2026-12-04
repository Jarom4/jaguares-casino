"""MFA (TOTP + códigos de recuperación): alta, verificación, reutilización y cifrado en reposo."""

import httpx
import pyotp

from tests.conftest import admin_with_mfa, create_admin, csrf, db_scalar, get_cookie, login


def _codigo_siguiente(secret: str) -> str:
    """Código del paso de tiempo siguiente: el actual ya lo consumió el alta (no se puede reutilizar)."""
    import time

    return pyotp.TOTP(secret).at(int(time.time()) + 30)


async def test_alta_de_mfa_del_administrador(client: httpx.AsyncClient) -> None:
    email, _ = await create_admin()
    data = await login(client, email)
    assert data["state"] == "mfa_enroll_required"
    r = await client.post("/api/v1/me/mfa/totp/enroll", headers=csrf(data))
    secret = r.json()["secret"]
    assert r.status_code == 200 and r.json()["qr_data_uri"].startswith("data:image/svg+xml;base64,")
    # Código incorrecto: no se confirma ni se sube de nivel.
    r = await client.post("/api/v1/me/mfa/totp/confirm", json={"code": "000000"}, headers=csrf(data))
    assert r.status_code == 422 and r.json()["error"]["code"] == "mfa_invalid_code"
    assert (await client.get("/api/v1/admin/users")).status_code == 403
    anterior = get_cookie(client)
    r = await client.post("/api/v1/me/mfa/totp/confirm", json={"code": pyotp.TOTP(secret).now()}, headers=csrf(data))
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 10
    # La sesión se rotó y ahora tiene todos los permisos de administrador.
    assert get_cookie(client) != anterior
    assert (await client.get("/api/v1/admin/users")).status_code == 200
    assert (await client.get("/api/v1/me")).json()["mfa"] == {
        "enrolled": True,
        "required": True,
        "totp": True,
        "webauthn": 0,
        "recovery_codes_left": 10,
    }
    # Repetir el alta con el factor ya activo se rechaza.
    again = await client.post("/api/v1/me/mfa/totp/enroll", headers={"X-CSRF-Token": r.json()["csrf_token"]})
    assert again.status_code == 409


async def test_login_de_administrador_exige_segundo_factor(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_mfa(client)
    async with make_client() as c2:
        data = await login(c2, adm["email"])
        assert data["state"] == "mfa_required"
        assert (await c2.get("/api/v1/admin/users")).status_code == 403  # contraseña sola no basta
        mala = await c2.post("/api/v1/auth/mfa/verify", json={"code": "123456"}, headers=csrf(data))
        assert mala.status_code == 401 and mala.json()["error"]["code"] == "mfa_invalid_code"
        antes = get_cookie(c2)
        ok = await c2.post(
            "/api/v1/auth/mfa/verify", json={"code": _codigo_siguiente(adm["secret"])}, headers=csrf(data)
        )
        assert ok.status_code == 200 and ok.json()["state"] == "ok"
        assert get_cookie(c2) != antes  # rotación
        assert (await c2.get("/api/v1/admin/users")).status_code == 200


async def test_un_codigo_totp_no_se_puede_reutilizar(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_mfa(client)  # el alta ya consumió el código del paso actual
    async with make_client() as c2:
        data = await login(c2, adm["email"])
        # Mismo código del mismo paso de tiempo que ya se usó en el alta: debe rechazarse.
        r = await c2.post("/api/v1/auth/mfa/verify", json={"code": pyotp.TOTP(adm["secret"]).now()}, headers=csrf(data))
        assert r.status_code == 401
        # Un código del paso siguiente (todavía válido por la tolerancia de ±1) sí es aceptado, una sola vez.
        import time

        siguiente = pyotp.TOTP(adm["secret"]).at(int(time.time()) + 30)
        assert (
            await c2.post("/api/v1/auth/mfa/verify", json={"code": siguiente}, headers=csrf(data))
        ).status_code == 200
        async with make_client() as c3:
            d3 = await login(c3, adm["email"])
            assert (
                await c3.post("/api/v1/auth/mfa/verify", json={"code": siguiente}, headers=csrf(d3))
            ).status_code == 401


async def test_codigo_de_recuperacion_funciona_una_sola_vez(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_mfa(client)
    codigo = adm["recovery_codes"][0]
    async with make_client() as c2:
        d = await login(c2, adm["email"])
        r = await c2.post("/api/v1/auth/mfa/verify", json={"code": codigo}, headers=csrf(d))
        assert r.status_code == 200
        assert (await c2.get("/api/v1/me")).json()["mfa"]["recovery_codes_left"] == 9
    async with make_client() as c3:
        d = await login(c3, adm["email"])
        r = await c3.post("/api/v1/auth/mfa/verify", json={"code": codigo}, headers=csrf(d))
        assert r.status_code == 401  # ya usado


async def test_limite_de_intentos_del_segundo_factor(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_mfa(client)
    async with make_client() as c2:
        d = await login(c2, adm["email"])
        codes = [
            (await c2.post("/api/v1/auth/mfa/verify", json={"code": "111111"}, headers=csrf(d))).status_code
            for _ in range(10)
        ]
        assert codes[:7].count(401) >= 6 and 429 in codes  # tras 8 intentos se limita


async def test_secreto_totp_cifrado_y_codigos_hasheados(client: httpx.AsyncClient) -> None:
    adm = await admin_with_mfa(client)
    blob = await db_scalar(
        "SELECT encode(secret_enc, 'escape') FROM mfa_credentials WHERE user_id = (SELECT id FROM users WHERE email = :e)",
        e=adm["email"],
    )
    assert adm["secret"] not in blob  # AES-GCM: el secreto base32 no aparece en claro
    rows = await db_scalar(
        "SELECT string_agg(encode(code_hash, 'hex'), ',') FROM recovery_codes WHERE user_id = (SELECT id FROM users WHERE email = :e)",
        e=adm["email"],
    )
    assert all(c.replace("-", "") not in rows for c in adm["recovery_codes"])
