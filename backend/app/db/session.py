"""Motor y sesiones asíncronas. Se usa el rol `vc_app` (sin DDL; privilegios por tabla)."""

from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import get_settings, read_secret


def build_url(*, user: str | None = None, password_file: str | None = None) -> URL:
    s = get_settings()
    return URL.create(
        "postgresql+asyncpg",
        username=user or s.db_user,
        password=read_secret(password_file or s.db_password_file),
        host=s.db_host,
        port=s.db_port,
        database=s.db_name,
    )


@lru_cache
def get_engine() -> AsyncEngine:
    return create_async_engine(
        build_url(),
        pool_size=8,
        max_overflow=8,  # 16 como máximo (PostgreSQL local admite 50 conexiones en total)
        pool_pre_ping=True,
        pool_timeout=5,
    )


@lru_cache
def get_sessionmaker() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_sessionmaker()() as session:
        yield session
