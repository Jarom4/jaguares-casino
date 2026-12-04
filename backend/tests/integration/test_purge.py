"""Purga de sesiones y tokens caducados con el rol de BD de mínimo privilegio `vc_maintenance`."""

import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cli import purge_expired
from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from tests.conftest import db_exec, db_scalar, login, player, register_verified, role_engine

MAINT_PW = "/run/secrets/vc_maintenance_password"


def maint_maker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(role_engine("vc_maintenance", MAINT_PW), expire_on_commit=False)


async def _insert_session(user_id: str, *, expires: str, idle: str, revoked: str | None) -> str:
    sid = str(uuid.uuid4())
    await db_exec(
        "INSERT INTO sessions (id, user_id, token_hash, auth_level, created_at, last_seen_at, idle_expires_at, "
        f"expires_at, revoked_at) VALUES (:id, :u, decode(:h, 'hex'), 'full', now() - interval '30 days', now(), "
        f"now() + interval '{idle}', now() + interval '{expires}', "
        + ("now() + interval '" + revoked + "'" if revoked else "NULL")
        + ")",  # noqa: S608 - intervalos fijos de la propia prueba
        id=sid,
        u=user_id,
        h=uuid.uuid4().hex + uuid.uuid4().hex,
    )
    return sid


async def _insert_token(user_id: str, *, expires: str, used: str | None) -> str:
    tid = str(uuid.uuid4())
    await db_exec(
        "INSERT INTO email_tokens (id, user_id, purpose, token_hash, created_at, expires_at, used_at) VALUES "
        f"(:id, :u, 'reset_password', decode(:h, 'hex'), now() - interval '30 days', now() + interval '{expires}', "
        + ("now() + interval '" + used + "'" if used else "NULL")
        + ")",  # noqa: S608
        id=tid,
        u=user_id,
        h=uuid.uuid4().hex + uuid.uuid4().hex,
    )
    return tid


async def test_la_purga_borra_solo_lo_caducado(client: httpx.AsyncClient) -> None:
    p = await player(client)  # sesión VIGENTE real + token de verificación ya usado
    uid = await db_scalar("SELECT id::text FROM users WHERE email = :e", e=p["email"])
    vigente_real = await db_scalar(
        "SELECT id::text FROM sessions WHERE user_id = CAST(:u AS uuid) AND revoked_at IS NULL", u=uid
    )

    # Sesiones: caducada (absoluta), caducada (inactiva), revocada, y dos vigentes (una con revocación futura imposible).
    s_abs = await _insert_session(uid, expires="-2 days", idle="+1 hour", revoked=None)
    s_idle = await _insert_session(uid, expires="+5 days", idle="-2 days", revoked=None)
    s_rev = await _insert_session(uid, expires="+5 days", idle="+1 hour", revoked="-2 days")
    s_ok = await _insert_session(uid, expires="+5 days", idle="+1 hour", revoked=None)
    # Tokens: caducado, usado hace tiempo, vigente sin usar, vigente.
    t_exp = await _insert_token(uid, expires="-2 days", used=None)
    t_used = await _insert_token(uid, expires="+1 hour", used="-2 days")
    t_ok = await _insert_token(uid, expires="+1 hour", used=None)

    antes_usuarios = await db_scalar("SELECT count(*) FROM users")
    antes_audit = await db_scalar("SELECT count(*) FROM audit_log")
    counts = await purge_expired(0, maint_maker())

    # tokens: caducado + usado hace tiempo + el de verificación de correo del jugador (ya usado) = 3; el vigente se conserva
    assert counts == {"sessions": 3, "email_tokens": 3}
    quedan_s = set((await db_scalar("SELECT string_agg(id::text, ',') FROM sessions")).split(","))
    assert quedan_s == {vigente_real, s_ok}
    assert s_abs not in quedan_s and s_idle not in quedan_s and s_rev not in quedan_s
    quedan_t = set(
        (await db_scalar("SELECT string_agg(id::text, ',') FROM email_tokens WHERE purpose = 'reset_password'")).split(
            ","
        )
    )
    assert quedan_t == {t_ok} and t_exp not in quedan_t and t_used not in quedan_t
    # La sesión vigente real sigue funcionando.
    assert (await client.get("/api/v1/me")).status_code == 200
    # No se tocó nada más: mismos usuarios; la auditoría solo ganó UN evento (el de la purga).
    assert await db_scalar("SELECT count(*) FROM users") == antes_usuarios
    assert await db_scalar("SELECT count(*) FROM audit_log") == antes_audit + 1
    ev = await db_scalar("SELECT data::text FROM audit_log WHERE action = 'maintenance.purge'")
    assert '"sessions": 3' in ev and '"mail_links": 3' in ev
    async with get_sessionmaker()() as db:
        assert all(r.ok for r in await audit.verify_all(db))  # la cadena sigue íntegra


async def test_la_retencion_conserva_lo_reciente(client: httpx.AsyncClient) -> None:
    p = await player(client)
    uid = await db_scalar("SELECT id::text FROM users WHERE email = :e", e=p["email"])
    reciente = await _insert_session(uid, expires="-1 day", idle="-1 day", revoked=None)
    antigua = await _insert_session(uid, expires="-8 days", idle="-8 days", revoked=None)
    counts = await purge_expired(7, maint_maker())
    assert counts["sessions"] == 1
    quedan = (await db_scalar("SELECT string_agg(id::text, ',') FROM sessions")).split(",")
    assert reciente in quedan and antigua not in quedan


async def test_purga_repetida_no_falla_y_se_registra_cada_vez(client: httpx.AsyncClient) -> None:
    await player(client)
    primera = await purge_expired(0, maint_maker())
    segunda = await purge_expired(0, maint_maker())
    assert primera == {"sessions": 0, "email_tokens": 1}  # solo el token de verificación ya usado
    assert segunda == {"sessions": 0, "email_tokens": 0}  # nada más que borrar; no falla
    assert await db_scalar("SELECT count(*) FROM audit_log WHERE action = 'maintenance.purge'") == 2


async def test_retencion_negativa_se_rechaza() -> None:
    with pytest.raises(ValueError):
        await purge_expired(-1, maint_maker())


# ----------------------------------------------------------------------------------------------- privilegios
@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM users",
        "DELETE FROM audit_log",
        "DELETE FROM mfa_credentials",
        "DELETE FROM recovery_codes",
        "DELETE FROM webauthn_credentials",
        "DELETE FROM profiles",
        "UPDATE sessions SET revoked_at = now()",
        "UPDATE users SET status = 'closed'",
        "UPDATE audit_log SET action = 'x'",
        "INSERT INTO users (email, password_hash, age_confirmed_at) VALUES ('x@y.z', 'h', now())",
        "INSERT INTO roles (name) VALUES ('x')",
        "SELECT password_hash FROM users",
        "SELECT secret_enc FROM mfa_credentials",
        "DROP TABLE sessions",
        "TRUNCATE sessions",
    ],
)
async def test_el_rol_de_mantenimiento_no_puede_hacer_nada_mas(sql: str) -> None:
    eng = role_engine("vc_maintenance", MAINT_PW)
    try:
        async with eng.connect() as conn:
            with pytest.raises(DBAPIError):
                await conn.execute(text(sql))
    finally:
        await eng.dispose()


async def test_la_aplicacion_sigue_sin_poder_borrar_sesiones_ni_tokens() -> None:
    for sql in ("DELETE FROM sessions", "DELETE FROM email_tokens", "TRUNCATE sessions"):
        with pytest.raises(DBAPIError):
            await db_exec(sql)


async def test_el_rol_de_mantenimiento_tiene_limites_de_conexion() -> None:
    eng = role_engine("vc_maintenance", MAINT_PW)
    try:
        async with eng.connect() as conn:
            fila = (
                await conn.execute(
                    text(
                        "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolconnlimit FROM pg_roles WHERE rolname = 'vc_maintenance'"
                    )
                )
            ).one()
        assert tuple(fila) == (False, False, False, False, 2)
    finally:
        await eng.dispose()
    _ = (login, register_verified)
