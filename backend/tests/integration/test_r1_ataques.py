"""R1 · ATAQUES con el rol de la APLICACIÓN (`vc_app`), el que tendría un backend comprometido. Cada prueba describe lo
que NO debe poder hacerse y se ejecuta con las protecciones como en producción (sin atajos de pruebas).

Estas pruebas se escribieron antes de la corrección: contra el código anterior fallan porque el ataque funciona."""

import uuid
from collections.abc import AsyncIterator

import pytest
import pytest_asyncio
from sqlalchemy import text

from app.db.session import get_sessionmaker
from app.modules.wallet import service
from tests.wallet_helpers import balances, count, make_user, production_guards


@pytest_asyncio.fixture(autouse=True)
async def _como_en_produccion() -> AsyncIterator[None]:
    async with production_guards():
        yield


async def app_sql(*statements: str, **params: object) -> None:
    """Ejecuta SQL en UNA transacción con el rol de la aplicación."""
    async with get_sessionmaker()() as db:
        assert (await db.execute(text("SELECT current_user"))).scalar_one() == "vc_app"
        for statement in statements:
            await db.execute(text(statement), params)
        await db.commit()


async def player_with_credits() -> uuid.UUID:
    user = await make_user()
    from app.modules.wallet.ledger import grant_signup

    async with get_sessionmaker()() as db:
        await grant_signup(db, user)
        await db.commit()
    return user


# ------------------------------------------------------------------------------------------------ R-01 créditos
async def test_ataque_no_se_puede_pagar_un_premio_sin_ninguna_partida() -> None:
    victim = await player_with_credits()
    reservation = uuid.uuid4()
    await service.reserve(victim, 1, reservation)
    with pytest.raises(Exception, match="partida"):
        await service.settle(reservation, 50_000_000)
    assert (await balances(victim))[:3] == (9_999, 1, 0)


async def test_ataque_ni_siquiera_un_premio_de_cero_o_igual_a_lo_reservado_sin_partida() -> None:
    victim = await player_with_credits()
    for payout in (0, 100):
        reservation = uuid.uuid4()
        await service.reserve(victim, 100, reservation)
        with pytest.raises(Exception, match="partida"):
            await service.settle(reservation, payout)


# ------------------------------------------------------------------------------------------------ R-02 aprobaciones
async def test_ataque_la_aplicacion_no_puede_crear_administradores() -> None:
    user = await make_user(wallet=False)
    with pytest.raises(Exception, match="administrador|permission denied"):
        await app_sql("INSERT INTO user_roles (user_id, role) VALUES (:u, 'admin')", u=user)
    assert await count("SELECT count(*) FROM user_roles WHERE role = 'admin'") == 0


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO roles (name, description) VALUES ('superjugador', 'x')",
        "INSERT INTO permissions (name, description) VALUES ('admin.todo', 'x')",
        "INSERT INTO role_permissions (role, permission) VALUES ('player', 'admin.adjustments.approve')",
    ],
)
async def test_ataque_la_aplicacion_no_puede_ampliar_permisos(sql: str) -> None:
    with pytest.raises(Exception, match="permission denied"):
        await app_sql(sql)


async def test_ataque_la_aplicacion_no_puede_ejecutar_un_ajuste_ni_con_administradores_reales() -> None:
    """Aunque existan dos administradores legítimos, el rol de la aplicación no puede firmar por ellos ni mover nada."""
    a, b = await make_user(admin=True, wallet=False), await make_user(admin=True, wallet=False)
    victim = await player_with_credits()
    rid = uuid.uuid4()
    await app_sql(
        "INSERT INTO admin_requests (id, kind, target_user, amount, reason, requested_by, request_key, payload_hash) "
        "VALUES (:i, 'adjust', :t, 500, 'ataque desde el rol de la aplicacion', :a, :k, :h)",
        i=rid, t=victim, a=a, k=f"ataque-{uuid.uuid4().hex}", h=bytes(32),
    )  # fmt: skip
    from app.modules.wallet import ledger
    from app.modules.wallet.ledger import LedgerRequest, Posting

    with pytest.raises(Exception, match="tesorer|segundo administrador|permission denied"):
        async with get_sessionmaker()() as db:
            await ledger.lock_wallet(db, victim)
            result = await ledger.post(
                db,
                LedgerRequest(
                    user_id=victim, type="admin_adjust", idempotency_key=f"ataque-{uuid.uuid4().hex}",
                    postings=(Posting("issuance", -500), Posting("player_available", 500)),
                    actor_type="admin", actor_id=str(b),
                ),
            )  # fmt: skip
            await db.execute(
                text(
                    "UPDATE admin_requests SET status = 'executed', decided_by = :b, decided_at = clock_timestamp(), "
                    "executed_tx_id = :t WHERE id = :i"
                ),
                {"b": b, "t": result.tx_id, "i": rid},
            )
            await db.commit()
    assert (await balances(victim))[:3] == (10_000, 0, 0)
