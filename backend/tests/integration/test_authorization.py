"""Autorización: RBAC deny-by-default, IDOR/BOLA, escalamiento de privilegios y asignación masiva."""

import uuid

import httpx
import pytest

from tests.conftest import admin_with_mfa, create_admin, csrf, db_scalar, login, player

ENDPOINTS_PROTEGIDOS = [
    ("GET", "/api/v1/me"),
    ("GET", "/api/v1/me/sessions"),
    ("PATCH", "/api/v1/me/profile"),
    ("POST", "/api/v1/me/password"),
    ("POST", "/api/v1/me/sessions/revoke-others"),
    ("DELETE", f"/api/v1/me/sessions/{uuid.uuid4()}"),
    ("POST", "/api/v1/me/mfa/totp/enroll"),
    ("POST", "/api/v1/auth/logout"),
    ("GET", "/api/v1/admin/users"),
    ("POST", f"/api/v1/admin/users/{uuid.uuid4()}/sessions/revoke"),
    ("GET", "/api/v1/admin/audit/verify"),
]


@pytest.mark.parametrize(("metodo", "ruta"), ENDPOINTS_PROTEGIDOS)
async def test_anonimo_recibe_401_en_cada_endpoint_protegido(client: httpx.AsyncClient, metodo: str, ruta: str) -> None:
    r = await client.request(metodo, ruta, json={} if metodo in ("POST", "PATCH") else None)
    assert r.status_code == 401, (metodo, ruta, r.text)
    assert r.json()["error"]["code"] == "unauthenticated"


@pytest.mark.parametrize(
    ("metodo", "ruta"),
    [
        ("GET", "/api/v1/admin/users"),
        ("POST", f"/api/v1/admin/users/{uuid.uuid4()}/sessions/revoke"),
        ("GET", "/api/v1/admin/audit/verify"),
    ],
)
async def test_jugador_no_accede_a_administracion(client: httpx.AsyncClient, metodo: str, ruta: str) -> None:
    p = await player(client)
    r = await client.request(metodo, ruta, headers=p["csrf"])
    assert r.status_code == 403 and r.json()["error"]["code"] == "forbidden"


async def test_el_cliente_no_puede_declararse_administrador(client: httpx.AsyncClient) -> None:
    p = await player(client)
    # Cabeceras y campos inventados se ignoran / se rechazan: los roles salen SOLO de la base de datos.
    r = await client.get("/api/v1/admin/users", headers={"X-Role": "admin", "X-User-Role": "admin", **p["csrf"]})
    assert r.status_code == 403
    r = await client.patch("/api/v1/me/profile", json={"roles": ["admin"]}, headers=p["csrf"])
    assert r.status_code == 422
    r = await client.patch(
        "/api/v1/me/profile", json={"status": "active", "user_id": str(uuid.uuid4())}, headers=p["csrf"]
    )
    assert r.status_code == 422
    assert "admin" not in (await client.get("/api/v1/me")).json()["roles"]
    assert (
        await db_scalar(
            "SELECT count(*) FROM user_roles ur JOIN users u ON u.id = ur.user_id WHERE u.email = :e AND ur.role = 'admin'",
            e=p["email"],
        )
        == 0
    )


async def test_bola_no_se_puede_cerrar_la_sesion_de_otro(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    a = await player(client)
    async with make_client() as c2:
        b = await player(c2)
        id_b = await db_scalar(
            "SELECT s.id::text FROM sessions s JOIN users u ON u.id = s.user_id WHERE u.email = :e", e=b["email"]
        )
        r = await client.delete(f"/api/v1/me/sessions/{id_b}", headers=a["csrf"])
        assert r.status_code == 404
        inexistente = await client.delete(f"/api/v1/me/sessions/{uuid.uuid4()}", headers=a["csrf"])
        malformado = await client.delete("/api/v1/me/sessions/no-es-un-uuid", headers=a["csrf"])
        # Ajeno, inexistente y malformado son indistinguibles.
        assert r.status_code == inexistente.status_code == malformado.status_code == 404
        assert r.json()["error"]["code"] == inexistente.json()["error"]["code"] == "not_found"
        assert (await c2.get("/api/v1/me")).status_code == 200  # la sesión de B sigue viva
        # El listado solo muestra las propias.
        propias = (await client.get("/api/v1/me/sessions")).json()
        assert id_b not in {s["id"] for s in propias}


async def test_me_siempre_devuelve_la_identidad_de_la_sesion(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    a = await player(client)
    async with make_client() as c2:
        b = await player(c2)
        # Parámetros de consulta o cabeceras con el identificador de otro usuario no cambian nada.
        id_b = await db_scalar("SELECT id::text FROM users WHERE email = :e", e=b["email"])
        r = await client.get(f"/api/v1/me?user_id={id_b}", headers={"X-User-Id": id_b})
        assert r.json()["email"] == a["email"] and r.json()["id"] != id_b


async def test_actualizar_perfil(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    a = await player(client)
    async with make_client() as c2:
        b = await player(c2)
    r = await client.patch("/api/v1/me/profile", json={"alias": b["alias"]}, headers=a["csrf"])
    assert r.status_code == 409
    r = await client.patch("/api/v1/me/profile", json={"avatar_key": "inexistente"}, headers=a["csrf"])
    assert r.status_code == 422
    r = await client.patch(
        "/api/v1/me/profile", json={"avatar_key": "cobre", "alias": "Nuevo_Alias_1"}, headers=a["csrf"]
    )
    assert r.status_code == 200 and r.json()["avatar_key"] == "cobre" and r.json()["alias"] == "Nuevo_Alias_1"


async def test_admin_sin_segundo_factor_no_tiene_permisos(client: httpx.AsyncClient) -> None:
    email, _ = await create_admin()
    data = await login(client, email)
    assert data["state"] == "mfa_enroll_required"
    # Sesión restringida: puede ver quién es, pero nada de administración ni de sesiones.
    me = await client.get("/api/v1/me")
    assert me.status_code == 200 and me.json()["permissions"] == [] and me.json()["auth_level"] == "mfa_enroll_required"
    for ruta in ("/api/v1/admin/users", "/api/v1/admin/audit/verify", "/api/v1/me/sessions"):
        r = await client.get(ruta)
        assert r.status_code == 403 and r.json()["error"]["code"] == "mfa_required", ruta


async def test_administrador_con_mfa_lista_usuarios_y_pagina(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    for _ in range(3):
        async with make_client() as c:
            await player(c)
    adm = await admin_with_mfa(client)
    r = await client.get("/api/v1/admin/users?limit=2")
    assert r.status_code == 200
    cuerpo = r.json()
    assert len(cuerpo["users"]) == 2 and cuerpo["next_cursor"]
    assert all("password" not in str(u).lower() for u in cuerpo["users"])
    r2 = await client.get(f"/api/v1/admin/users?limit=100&cursor={cuerpo['next_cursor']}")
    assert r2.status_code == 200 and r2.json()["users"]
    assert (await client.get("/api/v1/admin/users?limit=0")).status_code == 422
    assert (await client.get("/api/v1/admin/users?cursor=basura")).status_code == 422
    assert "admin" in (await client.get("/api/v1/me")).json()["roles"]
    _ = adm


async def test_revocar_sesiones_de_un_usuario_exige_mfa_reciente(client: httpx.AsyncClient, make_client) -> None:  # type: ignore[no-untyped-def]
    async with make_client() as victima_client:
        v = await player(victima_client)
        adm = await admin_with_mfa(client)
        id_v = await db_scalar("SELECT id::text FROM users WHERE email = :e", e=v["email"])
        # MFA caducado (step-up): se pide confirmar de nuevo.
        from tests.conftest import db_exec

        await db_exec(
            "UPDATE sessions SET mfa_verified_at = now() - interval '11 minutes' "
            "WHERE user_id = (SELECT id FROM users WHERE email = :e) AND revoked_at IS NULL",
            e=adm["email"],
        )
        r = await client.post(f"/api/v1/admin/users/{id_v}/sessions/revoke", headers=adm["csrf"])
        assert r.status_code == 403 and r.json()["error"]["code"] == "mfa_step_up_required"
        assert (await victima_client.get("/api/v1/me")).status_code == 200
        # Reconfirmar el segundo factor por la vía real (código de recuperación): primero uno falso, luego el bueno.
        r = await client.post("/api/v1/me/mfa/step-up", json={"code": "000000"}, headers=adm["csrf"])
        assert r.status_code == 401
        r = await client.post("/api/v1/me/mfa/step-up", json={"code": adm["recovery_codes"][0]}, headers=adm["csrf"])
        assert r.status_code == 200, r.text
        r = await client.post(f"/api/v1/admin/users/{id_v}/sessions/revoke", headers=adm["csrf"])
        assert r.status_code == 200
        assert (await victima_client.get("/api/v1/me")).status_code == 401
        assert (
            await client.post(f"/api/v1/admin/users/{uuid.uuid4()}/sessions/revoke", headers=adm["csrf"])
        ).status_code == 404
        assert (await client.post("/api/v1/admin/users/x/sessions/revoke", headers=adm["csrf"])).status_code == 404
    _ = csrf
