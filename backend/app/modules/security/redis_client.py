"""Cliente Redis compartido (datos desechables: límites de intentos)."""

from functools import lru_cache

from redis.asyncio import Redis

from app.core.config import get_settings, read_secret


@lru_cache
def get_redis() -> Redis:
    s = get_settings()
    return Redis(
        host=s.redis_host,
        port=s.redis_port,
        db=s.redis_db,
        password=read_secret(s.redis_password_file),
        socket_connect_timeout=2,
        socket_timeout=2,
        decode_responses=True,
    )
