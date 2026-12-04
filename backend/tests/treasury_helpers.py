"""R1 · Ayudas de prueba para firmar como lo harían dos personas: claves reales Ed25519, registro de la clave pública con
el rol migrador y firma en la tesorería con el rol `vc_treasurer`. Sin atajos."""

import contextlib
import uuid
from collections.abc import AsyncIterator
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app import treasury
from app.cli import enroll_key
from app.modules.integrity import signatures
from tests.conftest import role_engine
from tests.wallet_helpers import owner_engine


@contextlib.asynccontextmanager
async def sessions_as(role: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = role_engine(role, f"/run/secrets/{role}_password")
    try:
        yield async_sessionmaker(engine, expire_on_commit=False)
    finally:
        await engine.dispose()


async def email_of(user_id: uuid.UUID) -> str:
    engine = owner_engine()
    try:
        async with engine.connect() as conn:
            return str((await conn.execute(text("SELECT email FROM users WHERE id = :u"), {"u": user_id})).scalar_one())
    finally:
        await engine.dispose()


async def new_key(user_id: uuid.UUID) -> tuple[Ed25519PrivateKey, uuid.UUID]:
    """Clave nueva para un administrador, registrada como en producción (fuera de la aplicación)."""
    key = signatures.new_private_key()
    async with sessions_as("vc_migrator") as maker:
        key_id = await enroll_key(await email_of(user_id), signatures.public_bytes(key).hex(), "prueba", maker=maker)
    return key, key_id


async def sign(request_id: Any, key: Ed25519PrivateKey, **kwargs: Any) -> str:
    async with sessions_as("vc_treasurer") as maker:
        return await treasury.sign(maker, uuid.UUID(str(request_id)), key, **kwargs)
