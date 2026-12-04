"""Entorno de Alembic. Las migraciones se ejecutan con el rol `vc_migrator` (dueño del esquema),
nunca con el rol de la aplicación. La contraseña viene de un archivo de secretos."""

import asyncio
import os

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from app.db import models_registry  # noqa: F401  (registra todos los modelos en Base.metadata)
from app.db.base import Base
from app.db.session import build_url

config = context.config
target_metadata = Base.metadata

MIGRATOR_USER = os.environ.get("MIGRATION_DB_USER", "vc_migrator")
MIGRATOR_PW_FILE = os.environ.get("MIGRATION_DB_PASSWORD_FILE", "/run/secrets/vc_migrator_password")


def do_run_migrations(connection):  # type: ignore[no-untyped-def]
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    engine = create_async_engine(build_url(user=MIGRATOR_USER, password_file=MIGRATOR_PW_FILE))
    async with engine.connect() as connection:
        await connection.run_sync(do_run_migrations)
    await engine.dispose()


def run_migrations_online() -> None:
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    raise SystemExit("Las migraciones sin conexion no estan soportadas (necesitan el rol vc_migrator).")
run_migrations_online()
