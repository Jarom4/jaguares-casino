"""Fixtures de integración: base de datos REAL de pruebas (vogel_casino_test), Redis real (DB 15) y Mailpit real.

Se ejecutan dentro de Docker (`ops/scripts/test-backend.ps1`): no se simula ningún servicio.
"""

import asyncio
import itertools
import os
import re
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Callable
from typing import Any

import httpx
import pyotp
import pytest
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

# La mayoría de las pruebas ejercitan el flujo con enlace de verificación; el registro inmediato (la configuración del
# casino) tiene sus propias pruebas en test_registro_inmediato.py.
os.environ.setdefault("EMAIL_VERIFICATION_REQUIRED", "true")

from app.db.session import build_url, get_engine, get_sessionmaker  # noqa: E402
from app.main import app  # noqa: E402
from app.modules.security.redis_client import get_redis  # noqa: E402

ORIGIN = "https://localhost:8443"
MAILPIT = os.environ.get("MAILPIT_API", "http://mailpit:8025/mailpit")
STRONG_PW = "correcta-caballo-bateria-grapa-7"  # >= 15 caracteres, frase larga
_ip_counter = itertools.count(1)


# Las pruebas del ledger de H2 a H7 asientan `admin_adjust`/`reversal` DIRECTAMENTE: comprueban las reglas contables, no
# quién puede autorizarlas. Desde H8 la base exige una solicitud aprobada por dos administradores. SOLO en la base de
# PRUEBAS se instala este «aprobador automático», que crea esa solicitud (con dos administradores ficticios) justo antes
# de la comprobación real. Las pruebas de la doble aprobación lo DESACTIVAN (`strict_approval`) y se ejecutan contra la
# misma base que producción. Nunca se instala fuera de las pruebas.
# R1: además, los asientos que crea ese atajo no llevan firmas: se anotan en la lista de «asientos anteriores» para que
# el verificador siga siendo estricto con todo lo demás, y las dos protecciones de la tesorería quedan apagadas mientras
# el atajo está activo (`production_guards` las enciende).
_AUTO_APPROVE = """
CREATE OR REPLACE FUNCTION test_autoapprove() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE a uuid := '00000000-0000-4000-8000-0000000000a1'; b uuid := '00000000-0000-4000-8000-0000000000a2';
        q uuid := gen_random_uuid(); moved bigint; who uuid;
BEGIN
    IF NEW.type NOT IN ('admin_adjust','reversal') OR EXISTS (SELECT 1 FROM admin_requests WHERE executed_tx_id = NEW.id)
       OR NOT EXISTS (SELECT 1 FROM wallets WHERE user_id = NEW.stream_id) THEN
        RETURN NULL;
    END IF;
    FOREACH who IN ARRAY ARRAY[a, b] LOOP
        INSERT INTO users (id, email, password_hash, status, age_confirmed_at, email_verified_at)
            VALUES (who, who::text || '@prueba.invalid', 'x', 'active', now(), now())
            ON CONFLICT (id) DO NOTHING;
        INSERT INTO user_roles (user_id, role) VALUES (who, 'admin') ON CONFLICT DO NOTHING;
    END LOOP;
    SELECT COALESCE(sum(e.amount), 0) INTO moved FROM ledger_entries e JOIN ledger_accounts x ON x.id = e.account_id
        WHERE e.tx_id = NEW.id AND x.kind = 'player_available';
    IF NEW.type = 'admin_adjust' AND (moved = 0 OR abs(moved) > 1000000) THEN
        RETURN NULL;  -- asientos deliberadamente inválidos: los rechaza la regla que toque
    END IF;
    INSERT INTO admin_requests (id, kind, target_user, amount, target_tx, reason, requested_by, request_key, payload_hash)
        VALUES (q, CASE WHEN NEW.type = 'reversal' THEN 'reversal' ELSE 'adjust' END, NEW.stream_id, moved,
                NEW.reverses_tx_id, 'aprobacion automatica de pruebas', a, q::text, sha256(q::text::bytea));
    UPDATE admin_requests SET status = 'executed', decided_by = b, decided_at = clock_timestamp(), executed_tx_id = NEW.id
        WHERE id = q;
    INSERT INTO integrity_legacy_tx (tx_id, reason) VALUES (NEW.id, 'atajo de PRUEBAS: sin firmas') ON CONFLICT DO NOTHING;
    RETURN NULL;
END $$
"""
_AUTO_TRIGGER = (
    "CREATE CONSTRAINT TRIGGER aaa_test_autoapprove AFTER INSERT ON ledger_transactions "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION test_autoapprove()"
)


# Las pruebas contables de la billetera liquidan reservas sueltas, sin juego. R1 lo prohíbe: SOLO los módulos que lo piden
# (fixture `unlinked_settlements`) lo permiten, y cada asiento así queda anotado.
_UNLINKED = """
CREATE OR REPLACE FUNCTION test_mark_unlinked() RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    IF NEW.type = 'bet_settle' AND NOT EXISTS (SELECT 1 FROM game_rounds r WHERE r.id = NEW.reservation_id)
       AND NOT EXISTS (SELECT 1 FROM game_round_wagers w WHERE w.reservation_id = NEW.reservation_id) THEN
        INSERT INTO integrity_legacy_tx (tx_id, reason) VALUES (NEW.id, 'prueba contable: reserva sin juego') ON CONFLICT DO NOTHING;
    END IF;
    RETURN NULL;
END $$
"""
_UNLINKED_TRIGGER = (
    "CREATE CONSTRAINT TRIGGER aaa_test_unlinked AFTER INSERT ON ledger_transactions "
    "DEFERRABLE INITIALLY DEFERRED FOR EACH ROW EXECUTE FUNCTION test_mark_unlinked()"
)
# topes de los juegos SINTÉTICOS de las pruebas del motor (solo en la base de pruebas)
_TEST_GAMES = (
    "test_threshold",
    "test_wheel",
    "test_deferred",
    "test_broken",
    "test_badpayout",
    "test_whale",
    "test_adaptive",
    "test_blackjack",
    "test_open",
    "test_on",
    "test_off",
    "test_badsum",
    "test_negpay",
    "test_pasos",
)


async def _install_autoapprove() -> None:
    from tests.wallet_helpers import owner_engine

    engine = owner_engine()
    try:
        async with engine.begin() as conn:
            await conn.exec_driver_sql(_AUTO_APPROVE)
            await conn.exec_driver_sql("DROP TRIGGER IF EXISTS aaa_test_autoapprove ON ledger_transactions")
            await conn.exec_driver_sql(_AUTO_TRIGGER)
            await conn.exec_driver_sql(_UNLINKED)
            await conn.exec_driver_sql("DROP TRIGGER IF EXISTS aaa_test_unlinked ON ledger_transactions")
            await conn.exec_driver_sql(_UNLINKED_TRIGGER)
            await conn.exec_driver_sql("ALTER TABLE ledger_transactions DISABLE TRIGGER aaa_test_unlinked")
            await conn.exec_driver_sql(
                "ALTER TABLE ledger_transactions DISABLE TRIGGER ledger_admin_requires_treasurer"
            )
            await conn.exec_driver_sql("ALTER TABLE admin_requests DISABLE TRIGGER admin_requests_requires_signatures")
            for game in _TEST_GAMES:
                await conn.execute(
                    text("INSERT INTO game_payout_limits VALUES (:g, 1000000000, 100, NULL) ON CONFLICT DO NOTHING"),
                    {"g": game},
                )
    finally:
        await engine.dispose()


@pytest_asyncio.fixture
async def unlinked_settlements(_clean_state: None) -> AsyncIterator[None]:
    """Atajo EXPLÍCITO de las pruebas contables (billetera y ledger): liquidan reservas sin partida (ver arriba)."""
    from tests.wallet_helpers import unlinked_settlements_allowed

    async with unlinked_settlements_allowed():
        yield


@pytest.fixture(scope="session", autouse=True)
def _migrated_database() -> None:
    """Deja el esquema de pruebas limpio y migrado (como lo haría un despliegue real)."""
    assert os.environ.get("DB_NAME") == "vogel_casino_test", "Las pruebas SOLO pueden usar vogel_casino_test"
    for args in (["downgrade", "base"], ["upgrade", "head"]):
        r = subprocess.run([sys.executable, "-m", "alembic", *args], capture_output=True, text=True, check=False)  # noqa: S603
        assert r.returncode == 0, r.stderr[-2000:]
    asyncio.run(_install_autoapprove())


@pytest_asyncio.fixture(autouse=True)
async def _clean_state() -> AsyncIterator[None]:
    """Aislamiento entre pruebas: Redis, Mailpit y las tablas de la base de PRUEBAS quedan vacías."""
    await get_redis().flushdb()
    async with httpx.AsyncClient() as c:
        await c.delete(f"{MAILPIT}/api/v1/messages")
    eng = role_engine("vc_migrator", "/run/secrets/vc_migrator_password")
    try:
        async with eng.begin() as conn:
            immutable = (
                "admin_signatures",
                "admin_signing_keys",
                "audit_log",
                "audit_checkpoints",
                "admin_requests",
                "poker_actions",
                "poker_hands",
                "poker_sessions",
                "mp_actions",
                "mp_hands",
                "mp_seats",
                "mp_tables",
                "sports_slip_legs",
                "sports_tickets",
                "sports_event_voids",
                "sports_odds",
                "sports_totals",
                "sports_events",
                "game_round_events",
                "game_round_actions",
                "game_round_wagers",
                "game_rounds",
                "fairness_seeds",
                "game_catalog",
                "game_versions",
                "ledger_entries",
                "ledger_transactions",
                "ledger_accounts",
                "wallets",
                "payment_deposits",
                "chip_purchases",
            )
            for t in (
                immutable
            ):  # los disparadores de inmutabilidad se suspenden SOLO aquí (base de pruebas, dueño del esquema)
                await conn.execute(text(f"ALTER TABLE {t} DISABLE TRIGGER USER"))
            for stmt in (
                "DELETE FROM admin_signatures",
                "DELETE FROM admin_signing_keys",
                "DELETE FROM integrity_legacy_tx",
                "DELETE FROM admin_requests",
                "DELETE FROM poker_actions",
                "DELETE FROM poker_hands",
                "DELETE FROM poker_sessions",
                "DELETE FROM mp_actions",
                "DELETE FROM mp_hands",
                "DELETE FROM mp_seats",
                "DELETE FROM mp_tables",
                "DELETE FROM sports_slip_legs",
                "DELETE FROM sports_tickets",
                "DELETE FROM sports_event_voids",
                "DELETE FROM sports_odds",
                "DELETE FROM sports_totals",
                "DELETE FROM sports_events",
                "DELETE FROM sports_sync_log",
                "DELETE FROM sports_sync_requests",
                "DELETE FROM sports_leagues WHERE sport_key NOT IN ('soccer_mexico_ligamx', 'soccer_epl', 'soccer_spain_la_liga')",
                "UPDATE sports_leagues SET enabled = true",
                "DELETE FROM game_round_events",
                "DELETE FROM game_round_actions",
                "DELETE FROM game_round_wagers",
                "DELETE FROM game_rounds",
                "DELETE FROM fairness_seeds",
                "DELETE FROM game_catalog",
                "DELETE FROM game_versions",
                "DELETE FROM payment_deposits",
                "DELETE FROM chip_purchases",
                "DELETE FROM ledger_entries",
                "DELETE FROM ledger_transactions",
                "DELETE FROM wallets",
                "DELETE FROM ledger_accounts WHERE user_id IS NOT NULL",  # las cuentas de sistema se conservan
                "TRUNCATE audit_checkpoints, audit_log, recovery_codes, mfa_credentials, webauthn_credentials, "
                "email_tokens, sessions, profiles, user_roles RESTART IDENTITY",
                "DELETE FROM users",
            ):
                await conn.execute(text(stmt))
            for t in immutable:
                await conn.execute(text(f"ALTER TABLE {t} ENABLE TRIGGER USER"))
            for stmt in (
                "ALTER TABLE ledger_transactions DISABLE TRIGGER aaa_test_unlinked",
                "ALTER TABLE ledger_transactions DISABLE TRIGGER ledger_admin_requires_treasurer",
                "ALTER TABLE admin_requests DISABLE TRIGGER admin_requests_requires_signatures",
            ):
                await conn.execute(text(stmt))
    finally:
        await eng.dispose()
    yield
    # PostgreSQL de pruebas admite 50 conexiones: se libera el grupo global tras cada prueba para que las de
    # concurrencia (40+ conexiones) no compitan con conexiones inactivas heredadas de pruebas anteriores.
    await get_engine().dispose()


COOKIE_NAME = "__Host-vc_session"
# httpx guarda las cookies de "localhost" bajo el dominio "localhost.local"
COOKIE_DOMAIN = "localhost.local"


def get_cookie(client: httpx.AsyncClient) -> str:
    for c in client.cookies.jar:
        if c.name == COOKIE_NAME and c.value:
            return str(c.value)
    raise AssertionError("no hay cookie de sesión")


def set_cookie(client: httpx.AsyncClient, value: str) -> None:
    client.cookies.set(COOKIE_NAME, value, domain=COOKIE_DOMAIN, path="/")


async def mailpit_subjects(email: str) -> list[str]:
    async with httpx.AsyncClient() as c:
        r = await c.get(f"{MAILPIT}/api/v1/search", params={"query": f'to:"{email}"'})
        return [m["Subject"] for m in r.json()["messages"]]


def _new_ip() -> str:
    n = next(_ip_counter)
    return f"10.77.{(n // 250) % 250}.{n % 250 + 1}"


@pytest.fixture
def make_client() -> Callable[..., httpx.AsyncClient]:
    """Fabrica clientes HTTP contra la app (en proceso) con su propia IP y cookie jar."""

    def _make(ip: str | None = None, *, with_origin: bool = True) -> httpx.AsyncClient:
        headers = {"Origin": ORIGIN} if with_origin else {}
        transport = ASGITransport(app=app, client=(ip or _new_ip(), 40000))
        return httpx.AsyncClient(transport=transport, base_url=ORIGIN, headers=headers)

    return _make


@pytest_asyncio.fixture
async def client(make_client: Callable[..., httpx.AsyncClient]) -> AsyncIterator[httpx.AsyncClient]:
    async with make_client() as c:
        yield c


def unique_email(prefix: str = "u") -> str:
    return f"{prefix}.{uuid.uuid4().hex[:10]}@example.com"


def unique_alias(prefix: str = "jugador") -> str:
    return f"{prefix}{uuid.uuid4().hex[:8]}"


async def mailpit_token(email: str, *, expect_in_subject: str | None = None) -> str:
    """Lee de Mailpit el último mensaje para `email` y extrae el token del enlace (fragmento #token=)."""
    async with httpx.AsyncClient() as c:
        r = await c.get(f"{MAILPIT}/api/v1/search", params={"query": f'to:"{email}"'})
        r.raise_for_status()
        msgs = r.json()["messages"]
        assert msgs, f"No llegó ningún correo a {email}"
        for m in msgs:  # el más reciente primero
            if expect_in_subject and expect_in_subject not in m["Subject"]:
                continue
            detail = (await c.get(f"{MAILPIT}/api/v1/message/{m['ID']}")).json()
            found = re.search(r"#token=([A-Za-z0-9_\-]+)", detail["Text"])
            if found:
                return found.group(1)
    raise AssertionError("No se encontró un token en los correos")


async def mailpit_count(email: str) -> int:
    async with httpx.AsyncClient() as c:
        r = await c.get(f"{MAILPIT}/api/v1/search", params={"query": f'to:"{email}"'})
        return int(r.json()["total"])


async def register(
    client: httpx.AsyncClient, email: str | None = None, alias: str | None = None, password: str = STRONG_PW
) -> tuple[str, str]:
    email = email or unique_email()
    alias = alias or unique_alias()
    r = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "alias": alias, "password": password, "age_confirmed": True},
    )
    assert r.status_code == 202, r.text
    return email, alias


async def register_verified(
    client: httpx.AsyncClient, email: str | None = None, alias: str | None = None, password: str = STRONG_PW
) -> tuple[str, str]:
    email, alias = await register(client, email, alias, password)
    token = await mailpit_token(email, expect_in_subject="Verifica")
    r = await client.post("/api/v1/auth/verify-email", json={"token": token})
    assert r.status_code == 200, r.text
    return email, alias


async def login(client: httpx.AsyncClient, email: str, password: str = STRONG_PW) -> dict[str, Any]:
    r = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200, r.text
    return dict(r.json())


def csrf(data: dict[str, Any]) -> dict[str, str]:
    return {"X-CSRF-Token": data["csrf_token"]}


async def player(client: httpx.AsyncClient) -> dict[str, Any]:
    """Crea un jugador verificado con sesión iniciada. Devuelve correo, alias y cabecera CSRF."""
    email, alias = await register_verified(client)
    data = await login(client, email)
    assert data["state"] == "ok"
    return {"email": email, "alias": alias, "csrf": csrf(data)}


async def create_admin(
    email: str | None = None, alias: str | None = None, password: str = STRONG_PW
) -> tuple[str, str]:
    from app.cli import create_admin as _create

    email = email or unique_email("admin")
    alias = alias or unique_alias("admin_")
    # R1: solo fuera de la aplicación (rol migrador), como el servicio `admin-cli`
    engine = role_engine("vc_migrator", "/run/secrets/vc_migrator_password")
    try:
        await _create(email, alias, password, maker=async_sessionmaker(engine, expire_on_commit=False))
    finally:
        await engine.dispose()
    return email, alias


async def admin_with_mfa(client: httpx.AsyncClient) -> dict[str, Any]:
    """Crea un administrador, completa el alta del segundo factor y deja la sesión completa."""
    email, alias = await create_admin()
    data = await login(client, email)
    assert data["state"] == "mfa_enroll_required"
    r = await client.post("/api/v1/me/mfa/totp/enroll", headers=csrf(data))
    assert r.status_code == 200, r.text
    secret = r.json()["secret"]
    r = await client.post("/api/v1/me/mfa/totp/confirm", json={"code": pyotp.TOTP(secret).now()}, headers=csrf(data))
    assert r.status_code == 200, r.text
    body = r.json()
    return {
        "email": email,
        "alias": alias,
        "secret": secret,
        "recovery_codes": body["recovery_codes"],
        "csrf": {"X-CSRF-Token": body["csrf_token"]},
    }


async def db_exec(sql: str, **params: Any) -> Any:
    """Ejecuta SQL con el rol de la aplicación (vc_app)."""
    async with get_sessionmaker()() as s:
        res = await s.execute(text(sql), params)
        await s.commit()
        return res


async def db_scalar(sql: str, **params: Any) -> Any:
    async with get_sessionmaker()() as s:
        return (await s.execute(text(sql), params)).scalar()


def role_engine(user: str, password_file: str) -> Any:
    return create_async_engine(build_url(user=user, password_file=password_file), poolclass=NullPool)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"
