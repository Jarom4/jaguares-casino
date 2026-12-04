"""SOLO PRUEBAS E2E. Deja con 50 créditos a un jugador de prueba (`e2e.*`) por el camino REAL de R1: dos administradores
de prueba con sus claves, solicitud y las dos firmas en la tesorería. Se ejecuta en el contenedor `tests` (es el único
que tiene a la vez las credenciales de migrador, aplicación y tesorería, y solo existe en el equipo de desarrollo).
Las claves privadas viven en memoria y se descartan; las dos cuentas se cierran al limpiar los datos E2E.
"""

import asyncio
import os
import secrets
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app import cli, treasury
from app.db.session import build_url, get_sessionmaker
from app.modules.admin_ops.service import AdminRequests
from app.modules.integrity import signatures


def sessions(role: str) -> async_sessionmaker:  # type: ignore[type-arg]
    engine = create_async_engine(build_url(user=role, password_file=f"/run/secrets/{role}_password"), pool_size=2)
    return async_sessionmaker(engine, expire_on_commit=False)


async def main() -> None:
    email = os.environ["E2E_LOW_EMAIL"]
    if not email.startswith("e2e.") or not email.endswith("@example.com"):
        raise SystemExit("solo jugadores de prueba e2e.*@example.com")
    owner, treasurer = sessions("vc_migrator"), sessions("vc_treasurer")
    async with get_sessionmaker()() as db:
        target: uuid.UUID = (await db.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email})).scalar_one()
    password = secrets.token_urlsafe(18) + " sin-simbolos-pero-larga"
    people = []
    for k in range(2):
        tag = secrets.token_hex(4)
        admin_email = f"e2e.ap{k}.{tag}@example.com"
        uid = await cli.create_admin(admin_email, f"e2e_ap{k}_{tag[:6]}", password, maker=owner)
        key = signatures.new_private_key()
        await cli.enroll_key(admin_email, signatures.public_bytes(key).hex(), "E2E", maker=owner)
        people.append((uid, key))
    rid, _ = await AdminRequests().create(
        requester=people[0][0], kind="adjust", target_user=target, amount=-9_950, target_tx=None,
        reason="Saldo bajo para la prueba E2E de saldo insuficiente", request_key=f"e2e-low-{target}",
    )  # fmt: skip
    outcomes = [await treasury.sign(treasurer, rid, key) for _uid, key in people]
    assert outcomes == ["signed", "executed"], outcomes
    print("OK")


asyncio.run(main())
