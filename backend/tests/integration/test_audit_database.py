"""Auditoría encadenada e inmutable, privilegios de los roles de base de datos, registros y límites de Redis."""

import logging

import httpx
import pytest
from redis.exceptions import RedisError
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from tests.conftest import STRONG_PW, admin_with_mfa, db_exec, db_scalar, login, player, register_verified, role_engine


async def test_la_auditoria_registra_eventos_y_la_cadena_es_valida(client: httpx.AsyncClient) -> None:
    p = await player(client)
    await client.post("/api/v1/auth/logout", headers=p["csrf"])
    async with get_sessionmaker()() as db:
        results = await audit.verify_all(db)
    assert results and all(r.ok for r in results)
    acciones = await db_scalar(
        "SELECT string_agg(action, ',' ORDER BY stream_seq) FROM audit_log WHERE stream_id = "
        "'user:' || (SELECT id::text FROM users WHERE email = :e)",
        e=p["email"],
    )
    assert acciones.split(",") == ["auth.register", "auth.email_verified", "auth.login", "auth.logout"]


async def test_login_fallido_se_audita_sin_datos_sensibles(client: httpx.AsyncClient) -> None:
    email, _ = await register_verified(client)
    await client.post("/api/v1/auth/login", json={"email": email, "password": "intento-incorrecto-99"})
    await client.post("/api/v1/auth/login", json={"email": "nadie@example.com", "password": "intento-incorrecto-99"})
    volcado = await db_scalar("SELECT string_agg(data::text || coalesce(actor_id,'') || action, ' ') FROM audit_log")
    assert "intento-incorrecto-99" not in volcado and STRONG_PW not in volcado and email not in volcado
    assert await db_scalar("SELECT count(*) FROM audit_log WHERE action = 'auth.login_failed'") == 2


async def test_la_aplicacion_no_puede_modificar_ni_borrar_la_auditoria(client: httpx.AsyncClient) -> None:
    await player(client)
    for sql in (
        "UPDATE audit_log SET action = 'x'",
        "DELETE FROM audit_log",
        "TRUNCATE audit_log",
        "UPDATE audit_checkpoints SET heads = '{}'",
    ):
        with pytest.raises(DBAPIError):
            await db_exec(sql)


async def test_ni_el_dueno_puede_alterar_la_auditoria_sin_romper_el_disparador(client: httpx.AsyncClient) -> None:
    await player(client)
    eng = role_engine("vc_migrator", "/run/secrets/vc_migrator_password")
    try:
        async with eng.connect() as conn:
            with pytest.raises(DBAPIError, match="solo anexado|append-only"):
                await conn.execute(text("UPDATE audit_log SET action = 'x'"))
    finally:
        await eng.dispose()


async def test_el_verificador_detecta_manipulaciones(client: httpx.AsyncClient) -> None:
    """Si alguien con privilegios altos desactivara el disparador y alterara un evento, la cadena lo delata."""
    await player(client)
    eng = role_engine("vc_migrator", "/run/secrets/vc_migrator_password")
    try:
        async with eng.begin() as conn:
            await conn.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_inmutable"))
            try:
                await conn.execute(
                    text(
                        "UPDATE audit_log SET data = '{\"manipulado\": true}' WHERE stream_seq = 2 AND stream_id LIKE 'user:%'"
                    )
                )
            finally:
                await conn.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_inmutable"))
        async with get_sessionmaker()() as db:
            results = await audit.verify_all(db)
        malos = [r for r in results if not r.ok]
        assert malos and malos[0].reason == "contenido alterado" and malos[0].first_bad_seq == 2
    finally:
        await eng.dispose()


async def test_puntos_de_control_detectan_cambios_en_cadenas(client: httpx.AsyncClient) -> None:
    await player(client)
    async with get_sessionmaker()() as db:
        await audit.create_checkpoint(db)
        await db.commit()
        ok, reason = await audit.verify_checkpoints(db)
    assert ok, reason
    eng = role_engine("vc_migrator", "/run/secrets/vc_migrator_password")
    try:
        async with eng.begin() as conn:
            await conn.execute(text("ALTER TABLE audit_log DISABLE TRIGGER audit_log_inmutable"))
            try:
                await conn.execute(
                    text(
                        "UPDATE audit_log SET hash = '\\x00' || substr(hash, 2) WHERE id = (SELECT max(id) FROM audit_log WHERE stream_id LIKE 'user:%')"
                    )
                )
            finally:
                await conn.execute(text("ALTER TABLE audit_log ENABLE TRIGGER audit_log_inmutable"))
        async with get_sessionmaker()() as db:
            ok, _ = await audit.verify_checkpoints(db)
        assert not ok
    finally:
        await eng.dispose()


async def test_endpoint_admin_verifica_la_auditoria(client: httpx.AsyncClient) -> None:
    await admin_with_mfa(client)
    r = await client.get("/api/v1/admin/audit/verify")
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["streams"]


async def test_rol_de_solo_lectura_no_ve_secretos() -> None:
    eng = role_engine("vc_readonly", "/run/secrets/vc_readonly_password")
    try:
        async with eng.connect() as conn:
            await conn.execute(text("SELECT id, email, status FROM users LIMIT 1"))  # columnas permitidas
        for sql in (
            "SELECT password_hash FROM users",
            "SELECT * FROM users",
            "SELECT token_hash FROM sessions",
            "SELECT token_hash FROM email_tokens",
            "SELECT secret_enc FROM mfa_credentials",
            "SELECT code_hash FROM recovery_codes",
        ):
            async with eng.connect() as conn:
                with pytest.raises(DBAPIError, match="permission denied"):
                    await conn.execute(text(sql))
        async with eng.connect() as conn:
            with pytest.raises(DBAPIError):
                await conn.execute(text("INSERT INTO roles (name) VALUES ('hacker')"))
    finally:
        await eng.dispose()


async def test_rol_de_la_aplicacion_no_tiene_ddl_ni_delete() -> None:
    for sql in (
        "DROP TABLE users",
        "CREATE TABLE x (i int)",
        "DELETE FROM users",
        "ALTER TABLE users ADD COLUMN x int",
    ):
        with pytest.raises(DBAPIError):
            await db_exec(sql)


async def test_el_log_no_contiene_contrasenas_ni_tokens(
    client: httpx.AsyncClient, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    email, _ = await register_verified(client)
    await client.post("/api/v1/auth/login", json={"email": email, "password": "clave-incorrecta-xyz-12345"})
    await login(client, email)
    texto = "\n".join(r.getMessage() + str(getattr(r, "path", "")) for r in caplog.records)
    assert "clave-incorrecta-xyz-12345" not in texto and STRONG_PW not in texto
    assert "__Host-vc_session" not in texto


async def test_si_redis_falla_las_rutas_de_autenticacion_se_cierran(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.modules.security import redis_client

    async def _boom(*_a: object, **_k: object) -> None:
        raise RedisError("caido")

    redis = redis_client.get_redis()
    monkeypatch.setattr(redis, "eval", _boom)
    r = await client.post("/api/v1/auth/login", json={"email": "a@example.com", "password": STRONG_PW})
    assert r.status_code == 503 and r.json()["error"]["code"] == "service_unavailable"


async def test_cabeceras_de_seguridad_de_la_api(client: httpx.AsyncClient) -> None:
    r = await client.get("/api/health")
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    assert r.headers["x-request-id"]
    r = await client.get("/api/v1/me")
    assert r.status_code == 401 and "traceback" not in r.text.lower()


async def test_errores_internos_no_filtran_detalles(client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch) -> None:
    from app.modules.auth import service

    async def _explota(*_a: object, **_k: object) -> None:
        raise RuntimeError("clave=SECRETO-INTERNO host=10.0.0.9")

    monkeypatch.setattr(service, "verify_email", _explota)
    from httpx import ASGITransport

    from app.main import app

    async with httpx.AsyncClient(
        transport=ASGITransport(app=app, client=("10.88.0.1", 1), raise_app_exceptions=False),
        base_url="https://localhost:8443",
        headers={"Origin": "https://localhost:8443"},
    ) as c:
        r = await c.post("/api/v1/auth/verify-email", json={"token": "x" * 30})
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error"
    assert "SECRETO-INTERNO" not in r.text and "10.0.0.9" not in r.text
