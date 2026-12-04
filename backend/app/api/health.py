"""Comprobaciones de salud (H0). Sin lógica de negocio.

/api/health  -> el proceso responde (no toca dependencias).
/api/ready   -> PostgreSQL y Redis responden con las credenciales del servicio. Nunca devuelve
                detalles del error (no filtra hosts, usuarios ni mensajes internos).
"""

import asyncpg
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from redis.asyncio import Redis

from app.core.config import get_settings, read_secret

router = APIRouter(prefix="/api", tags=["health"])


async def check_postgres() -> None:
    s = get_settings()
    conn = await asyncpg.connect(
        host=s.db_host,
        port=s.db_port,
        user=s.db_user,
        password=read_secret(s.db_password_file),
        database=s.db_name,
        timeout=3,
    )
    try:
        await conn.fetchval("SELECT 1")
    finally:
        await conn.close()


async def check_redis() -> None:
    s = get_settings()
    client = Redis(
        host=s.redis_host,
        port=s.redis_port,
        password=read_secret(s.redis_password_file),
        socket_connect_timeout=3,
        socket_timeout=3,
    )
    try:
        await client.ping()
    finally:
        await client.aclose()


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/ready", response_model=None)
async def ready() -> JSONResponse | dict[str, str]:
    try:
        await check_postgres()
        await check_redis()
    except Exception:
        return JSONResponse({"status": "not_ready"}, status_code=503)
    return {"status": "ready"}
