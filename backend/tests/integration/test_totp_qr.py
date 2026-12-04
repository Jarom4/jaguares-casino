"""Código QR del TOTP: generado localmente, sin mostrar el secreto de más, con confirmación obligatoria."""

import base64

import httpx
import pyotp

from app.modules.auth.qr import totp_qr_svg
from tests.conftest import create_admin, csrf, db_scalar, login


async def test_qr_local_codifica_el_secreto_correcto_y_exige_confirmacion(client: httpx.AsyncClient) -> None:
    email, _ = await create_admin()
    data = await login(client, email)
    r = await client.post("/api/v1/me/mfa/totp/enroll", headers=csrf(data))
    assert r.status_code == 200
    body = r.json()
    assert set(body) == {"qr_data_uri", "secret"}  # ya no se devuelve la URI otpauth en texto
    prefijo = "data:image/svg+xml;base64,"
    assert body["qr_data_uri"].startswith(prefijo)
    svg = base64.b64decode(body["qr_data_uri"][len(prefijo) :])
    assert svg.startswith(b"<svg")
    # El QR es EXACTAMENTE el de la URI otpauth de este secreto y este correo (generado en el servidor, sin red).
    uri = pyotp.TOTP(body["secret"]).provisioning_uri(name=email, issuer_name="Jaguares Casino")
    assert svg == totp_qr_svg(uri)
    # Hasta confirmar con un código válido, el factor NO queda activo y la sesión no sube de nivel.
    assert (await client.get("/api/v1/admin/users")).status_code == 403
    assert await db_scalar("SELECT confirmed_at IS NULL FROM mfa_credentials") is True
    bad = await client.post("/api/v1/me/mfa/totp/confirm", json={"code": "000000"}, headers=csrf(data))
    assert bad.status_code == 422
    ok = await client.post(
        "/api/v1/me/mfa/totp/confirm", json={"code": pyotp.TOTP(body["secret"]).now()}, headers=csrf(data)
    )
    assert ok.status_code == 200 and len(ok.json()["recovery_codes"]) == 10
    assert (await client.get("/api/v1/admin/users")).status_code == 200


async def test_el_qr_no_se_entrega_sin_sesion_ni_csrf(client: httpx.AsyncClient) -> None:
    assert (await client.post("/api/v1/me/mfa/totp/enroll")).status_code == 401
    email, _ = await create_admin()
    await login(client, email)
    assert (await client.post("/api/v1/me/mfa/totp/enroll")).status_code == 403  # falta el token CSRF


async def test_el_secreto_no_aparece_en_auditoria_ni_en_la_base_en_claro(client: httpx.AsyncClient) -> None:
    email, _ = await create_admin()
    data = await login(client, email)
    secret = (await client.post("/api/v1/me/mfa/totp/enroll", headers=csrf(data))).json()["secret"]
    volcado = await db_scalar("SELECT coalesce(string_agg(data::text || action, ' '), '') FROM audit_log")
    assert secret not in volcado
    cifrado = await db_scalar("SELECT encode(secret_enc, 'escape') FROM mfa_credentials")
    assert secret not in cifrado
