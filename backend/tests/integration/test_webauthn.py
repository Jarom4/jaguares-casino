"""WebAuthn como segundo factor, probado con un autenticador de SOFTWARE (no una llave física) en el backend real."""

from typing import Any

import httpx
import pyotp
import pytest

from app.modules.security.redis_client import get_redis
from tests.conftest import (
    create_admin,
    csrf,
    db_exec,
    db_scalar,
    get_cookie,
    login,
    player,
)
from tests.software_authenticator import SoftwareAuthenticator

REG_OPTS = "/api/v1/me/mfa/webauthn/register/options"
REG_VERIFY = "/api/v1/me/mfa/webauthn/register/verify"
AUTH_OPTS = "/api/v1/auth/mfa/webauthn/options"
AUTH_VERIFY = "/api/v1/auth/mfa/webauthn/verify"
CREDS = "/api/v1/me/mfa/webauthn/credentials"


async def enroll(
    client: httpx.AsyncClient, hdr: dict[str, str], authn: SoftwareAuthenticator, name: str = "Llave de prueba"
) -> httpx.Response:
    opts = await client.post(REG_OPTS, headers=hdr)
    assert opts.status_code == 200, opts.text
    return await client.post(REG_VERIFY, json={"credential": authn.create(opts.json()), "name": name}, headers=hdr)


async def admin_with_key(client: httpx.AsyncClient) -> dict[str, Any]:
    """Administrador cuyo PRIMER (y único) factor es una llave WebAuthn."""
    email, _ = await create_admin()
    data = await login(client, email)
    assert data["state"] == "mfa_enroll_required"
    authn = SoftwareAuthenticator()
    r = await enroll(client, csrf(data), authn)
    assert r.status_code == 200, r.text
    body = r.json()
    return {
        "email": email,
        "authn": authn,
        "csrf": {"X-CSRF-Token": body["csrf_token"]},
        "recovery_codes": body["recovery_codes"],
    }


async def webauthn_login(
    client: httpx.AsyncClient, email: str, authn: SoftwareAuthenticator, **kw: Any
) -> httpx.Response:
    data = await login(client, email)
    assert data["state"] == "mfa_required"
    opts = await client.post(AUTH_OPTS, headers=csrf(data))
    assert opts.status_code == 200, opts.text
    return await client.post(AUTH_VERIFY, json={"credential": authn.get(opts.json(), **kw)}, headers=csrf(data))


# ----------------------------------------------------------------------------------------------- registro
async def test_admin_registra_llave_como_primer_factor(client: httpx.AsyncClient) -> None:
    anterior = None
    email, _ = await create_admin()
    data = await login(client, email)
    anterior = get_cookie(client)
    authn = SoftwareAuthenticator()
    r = await enroll(client, csrf(data), authn, "Mi llave")
    assert r.status_code == 200, r.text
    assert len(r.json()["recovery_codes"]) == 10  # primer factor => se entregan los códigos de recuperación
    assert get_cookie(client) != anterior  # la sesión restringida se rotó a sesión completa
    assert (await client.get("/api/v1/admin/users")).status_code == 200
    me = (await client.get("/api/v1/me")).json()
    assert me["mfa"]["enrolled"] is True and me["mfa"]["webauthn"] == 1 and me["mfa"]["totp"] is False
    lista = (await client.get(CREDS)).json()
    assert [c["name"] for c in lista] == ["Mi llave"]


async def test_solo_se_guarda_la_clave_publica(client: httpx.AsyncClient) -> None:
    adm = await admin_with_key(client)
    pub = await db_scalar(
        "SELECT encode(public_key, 'hex') FROM webauthn_credentials WHERE user_id = (SELECT id FROM users WHERE email = :e)",
        e=adm["email"],
    )
    priv = adm["authn"].key.private_numbers().private_value.to_bytes(32, "big").hex()
    assert pub and priv not in pub  # la clave privada nunca sale del autenticador
    cid = await db_scalar(
        "SELECT encode(credential_id, 'hex') FROM webauthn_credentials WHERE user_id = (SELECT id FROM users WHERE email = :e)",
        e=adm["email"],
    )
    assert cid == adm["authn"].credential_id.hex()


async def test_login_con_llave_sube_a_sesion_completa_y_rota(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as c2:
        data = await login(c2, adm["email"])
        assert (await c2.get("/api/v1/admin/users")).status_code == 403  # la contraseña sola no basta
        antes = get_cookie(c2)
        opts = await c2.post(AUTH_OPTS, headers=csrf(data))
        assert opts.json()["allowCredentials"][0]["id"]
        r = await c2.post(AUTH_VERIFY, json={"credential": adm["authn"].get(opts.json())}, headers=csrf(data))
        assert r.status_code == 200 and r.json()["state"] == "ok"
        assert get_cookie(c2) != antes
        assert (await c2.get("/api/v1/admin/users")).status_code == 200


# ----------------------------------------------------------------------------------------------- desafíos
async def test_el_desafio_es_de_un_solo_uso(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as c2:
        data = await login(c2, adm["email"])
        opts = (await c2.post(AUTH_OPTS, headers=csrf(data))).json()
        credencial = adm["authn"].get(opts)
        assert (await c2.post(AUTH_VERIFY, json={"credential": credencial}, headers=csrf(data))).status_code == 200
    # Repetir EXACTAMENTE la misma aserción (replay) desde una sesión pendiente nueva: no hay desafío que consumir.
    async with make_client() as c3:
        d3 = await login(c3, adm["email"])
        assert (await c3.post(AUTH_VERIFY, json={"credential": credencial}, headers=csrf(d3))).status_code == 400
        # Y con desafío emitido, la aserción vieja (firmó otro desafío) tampoco sirve.
        await c3.post(AUTH_OPTS, headers=csrf(d3))
        r = await c3.post(AUTH_VERIFY, json={"credential": credencial}, headers=csrf(d3))
        assert r.status_code == 422 and r.json()["error"]["code"] == "webauthn_invalid"


async def test_el_desafio_esta_ligado_a_la_sesion(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as a, make_client() as b:
        da = await login(a, adm["email"])
        db_ = await login(b, adm["email"])
        opts = (await a.post(AUTH_OPTS, headers=csrf(da))).json()
        cred = adm["authn"].get(opts)
        # La sesión B no pidió ese desafío: se rechaza aunque la firma sea válida.
        r = await b.post(AUTH_VERIFY, json={"credential": cred}, headers=csrf(db_))
        assert r.status_code == 400 and r.json()["error"]["code"] == "webauthn_challenge"
        # Y en la sesión A el desafío sigue intacto (B no lo consumió).
        assert (await a.post(AUTH_VERIFY, json={"credential": cred}, headers=csrf(da))).status_code == 200


async def test_el_desafio_caduca(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as c2:
        data = await login(c2, adm["email"])
        opts = (await c2.post(AUTH_OPTS, headers=csrf(data))).json()
        await get_redis().flushdb()  # equivale a que el TTL de 120 s haya vencido
        r = await c2.post(AUTH_VERIFY, json={"credential": adm["authn"].get(opts)}, headers=csrf(data))
        assert r.status_code == 400 and r.json()["error"]["code"] == "webauthn_challenge"


async def test_desafio_distinto_se_rechaza(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as c2:
        data = await login(c2, adm["email"])
        opts = (await c2.post(AUTH_OPTS, headers=csrf(data))).json()
        falso = adm["authn"].get(opts, challenge="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")
        r = await c2.post(AUTH_VERIFY, json={"credential": falso}, headers=csrf(data))
        assert r.status_code == 422


# ----------------------------------------------------------------------------------------------- origen y RP ID
@pytest.mark.parametrize(
    "extra",
    [
        {"origin": "https://evil.example"},
        {"origin": "http://localhost:8443"},
        {"origin": "https://localhost:8443.evil.example"},
        {"rp_id": "evil.example"},
    ],
)
async def test_origen_o_rp_id_ajenos_se_rechazan(client: httpx.AsyncClient, make_client, extra: dict[str, str]) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as c2:
        r = await webauthn_login(c2, adm["email"], adm["authn"], **extra)
        assert r.status_code == 422 and r.json()["error"]["code"] == "webauthn_invalid"
        assert (await c2.get("/api/v1/admin/users")).status_code == 403  # sigue sin acceso


async def test_registro_con_origen_ajeno_se_rechaza(client: httpx.AsyncClient) -> None:
    email, _ = await create_admin()
    data = await login(client, email)
    opts = (await client.post(REG_OPTS, headers=csrf(data))).json()
    cred = SoftwareAuthenticator().create(opts, origin="https://evil.example")
    r = await client.post(REG_VERIFY, json={"credential": cred, "name": "x"}, headers=csrf(data))
    assert r.status_code == 422
    assert await db_scalar("SELECT count(*) FROM webauthn_credentials") == 0


# ----------------------------------------------------------------------------------------------- credenciales ajenas y clonadas
async def test_la_llave_de_otro_usuario_no_sirve(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as cb:
        pb = await player(cb)
        ajena = SoftwareAuthenticator()
        assert (await enroll(cb, pb["csrf"], ajena)).status_code == 200
    async with make_client() as c2:
        r = await webauthn_login(c2, adm["email"], ajena)  # la llave de B presentada en la sesión de A
        assert r.status_code == 422


async def test_llave_no_registrada_se_rechaza(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as c2:
        r = await webauthn_login(c2, adm["email"], SoftwareAuthenticator())
        assert r.status_code == 422


async def test_contador_que_no_avanza_indica_clonado(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as c2:
        assert (await webauthn_login(c2, adm["email"], adm["authn"])).status_code == 200  # contador 1
    async with make_client() as c3:
        r = await webauthn_login(c3, adm["email"], adm["authn"], counter_step=0)  # repite el contador
        assert r.status_code == 422
    async with make_client() as c4:
        assert (
            await webauthn_login(c4, adm["email"], adm["authn"])
        ).status_code == 200  # el contador real sigue sirviendo
    assert await db_scalar("SELECT sign_count FROM webauthn_credentials") == 2


async def test_misma_credencial_no_se_registra_dos_veces(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as cb:
        pb = await player(cb)
        r = await enroll(cb, pb["csrf"], adm["authn"])  # mismo credential_id que ya existe
        assert r.status_code == 409 and r.json()["error"]["code"] == "webauthn_duplicate"


# ----------------------------------------------------------------------------------------------- acceso y CSRF
async def test_endpoints_exigen_sesion_y_csrf(client: httpx.AsyncClient) -> None:
    for ruta in (REG_OPTS, REG_VERIFY, AUTH_OPTS, AUTH_VERIFY):
        r = await client.post(ruta, json={"credential": {}, "name": "x"})
        assert r.status_code == 401, ruta
    assert (await client.get(CREDS)).status_code == 401
    email, _ = await create_admin()
    await login(client, email)
    r = await client.post(REG_OPTS)  # sesión válida pero sin token CSRF
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf_token"


async def test_no_se_pueden_pedir_desafios_con_sesion_restringida_de_registro(client: httpx.AsyncClient) -> None:
    email, _ = await create_admin()
    data = await login(client, email)  # mfa_enroll_required: no hay llaves que autenticar
    r = await client.post(AUTH_OPTS, headers=csrf(data))
    assert r.status_code == 409 and r.json()["error"]["code"] == "mfa_not_pending"


# ----------------------------------------------------------------------------------------------- gestión
async def test_lista_y_revocacion_con_ultimo_factor_protegido(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    cid = (await client.get(CREDS)).json()[0]["id"]
    # Es su ÚLTIMO factor y el rol exige MFA: no se puede revocar.
    r = await client.delete(f"{CREDS}/{cid}", headers=adm["csrf"])
    assert r.status_code == 409 and r.json()["error"]["code"] == "last_factor"
    # Añade una segunda llave (sesión con MFA reciente) y entonces sí puede revocar la primera.
    segunda = SoftwareAuthenticator()
    assert (await enroll(client, adm["csrf"], segunda, "Respaldo")).status_code == 200
    assert (await client.delete(f"{CREDS}/{cid}", headers=adm["csrf"])).status_code == 200
    assert [c["name"] for c in (await client.get(CREDS)).json()] == ["Respaldo"]
    # La llave revocada deja de servir.
    async with make_client() as c2:
        r = await webauthn_login(c2, adm["email"], adm["authn"])
        assert r.status_code == 422
    async with make_client() as c3:
        assert (await webauthn_login(c3, adm["email"], segunda)).status_code == 200


async def test_nadie_revoca_la_llave_de_otro(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    cid = (await client.get(CREDS)).json()[0]["id"]
    async with make_client() as cb:
        pb = await player(cb)
        # Un jugador (sin MFA reciente) tampoco puede: antes de llegar a la llave se le pide reconfirmar.
        r = await cb.delete(f"{CREDS}/{cid}", headers=pb["csrf"])
        assert r.status_code in (403, 404)
        await db_exec(
            "UPDATE sessions SET mfa_verified_at = now() WHERE user_id = (SELECT id FROM users WHERE email = :e)",
            e=pb["email"],
        )
        r = await cb.delete(f"{CREDS}/{cid}", headers=pb["csrf"])
        assert r.status_code == 404  # llave ajena = inexistente
    assert len((await client.get(CREDS)).json()) == 1 and adm


async def test_agregar_una_llave_exige_mfa_reciente(client: httpx.AsyncClient) -> None:
    adm = await admin_with_key(client)
    await db_exec(
        "UPDATE sessions SET mfa_verified_at = now() - interval '11 minutes' "
        "WHERE user_id = (SELECT id FROM users WHERE email = :e) AND revoked_at IS NULL",
        e=adm["email"],
    )
    r = await client.post(REG_OPTS, headers=adm["csrf"])
    assert r.status_code == 403 and r.json()["error"]["code"] == "mfa_step_up_required"
    # Reconfirma con la propia llave (reautenticación en la misma sesión) y entonces se permite.
    opts = (await client.post(AUTH_OPTS, headers=adm["csrf"])).json()
    ok = await client.post(AUTH_VERIFY, json={"credential": adm["authn"].get(opts)}, headers=adm["csrf"])
    assert ok.status_code == 200
    assert (await client.post(REG_OPTS, headers=adm["csrf"])).status_code == 200


# ----------------------------------------------------------------------------------------------- integración con TOTP y recuperación
async def test_codigos_de_recuperacion_funcionan_con_solo_webauthn(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    async with make_client() as c2:
        data = await login(c2, adm["email"])
        r = await c2.post("/api/v1/auth/mfa/verify", json={"code": adm["recovery_codes"][0]}, headers=csrf(data))
        assert r.status_code == 200 and r.json()["state"] == "ok"
    async with make_client() as c3:
        data = await login(c3, adm["email"])
        again = await c3.post("/api/v1/auth/mfa/verify", json={"code": adm["recovery_codes"][0]}, headers=csrf(data))
        assert again.status_code == 401  # un solo uso


async def test_totp_sigue_disponible_junto_a_la_llave(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    adm = await admin_with_key(client)
    r = await client.post("/api/v1/me/mfa/totp/enroll", headers=adm["csrf"])
    assert r.status_code == 200 and r.json()["qr_data_uri"].startswith("data:image/svg+xml;base64,")
    secret = r.json()["secret"]
    r = await client.post("/api/v1/me/mfa/totp/confirm", json={"code": pyotp.TOTP(secret).now()}, headers=adm["csrf"])
    assert r.status_code == 200
    assert r.json()["recovery_codes"] == []  # ya tenía códigos de recuperación: no se invalidan ni se reemplazan
    me = (await client.get("/api/v1/me")).json()
    assert me["mfa"]["totp"] is True and me["mfa"]["webauthn"] == 1 and me["mfa"]["recovery_codes_left"] == 10
    # El código TOTP funciona en el login (paso de tiempo siguiente: el actual lo gastó la confirmación).
    import time

    siguiente = pyotp.TOTP(secret).at(int(time.time()) + 30)
    async with make_client() as c2:
        data = await login(c2, adm["email"])
        ok = await c2.post("/api/v1/auth/mfa/verify", json={"code": siguiente}, headers=csrf(data))
        assert ok.status_code == 200
    # Con TOTP activo, la llave deja de ser el último factor y puede revocarse.
    cid = (await client.get(CREDS)).json()[0]["id"]
    assert (await client.delete(f"{CREDS}/{cid}", headers=adm["csrf"])).status_code == 200


async def test_jugador_puede_activar_llave_de_forma_voluntaria(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    p = await player(client)
    authn = SoftwareAuthenticator()
    r = await enroll(client, p["csrf"], authn)
    assert r.status_code == 200 and len(r.json()["recovery_codes"]) == 10
    async with make_client() as c2:
        data = await login(c2, p["email"])
        assert data["state"] == "mfa_required"  # ahora su cuenta exige el segundo factor
    # Auditoría de los eventos (sin credenciales ni desafíos en los datos)
    acciones = await db_scalar(
        "SELECT string_agg(action, ',' ORDER BY id) FROM audit_log WHERE action LIKE 'auth.webauthn%'"
    )
    assert "auth.webauthn_registered" in acciones
    datos = await db_scalar("SELECT string_agg(data::text, ' ') FROM audit_log WHERE action LIKE 'auth.webauthn%'")
    assert "challenge" not in datos.lower() and "publicKey".lower() not in datos.lower()
