"""Límite de intentos con Redis. Falla CERRADO: si Redis no responde, se rechaza.

Diseño (proyecto local, sin infraestructura compleja) para el inicio de sesión: tres contadores de FALLOS independientes,
todos aplicados por igual a cuentas reales e inexistentes (no se puede distinguir):

  cuenta+IP   Un atacante no puede bloquear a la víctima desde otra IP, y la víctima no sufre por los intentos ajenos.
  cuenta      Adivinación distribuida (muchas IP contra una cuenta): tope global por cuenta, con espera progresiva.
  IP          Rociado de contraseñas (una IP contra muchas cuentas).

Las claves se construyen con identificadores NORMALIZADOS (correo en minúsculas y forma canónica; IPv6 agrupada por /64),
de modo que variar mayúsculas, formas Unicode o direcciones del mismo prefijo no reinicia los contadores. La cabecera
X-Forwarded-For solo se acepta de nuestro proxy (ver netinfo.client_ip).
"""

import hashlib
import ipaddress
from dataclasses import dataclass

from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.errors import AppError
from app.modules.security.redis_client import get_redis

# INCR + EXPIRE en una sola operación atómica; devuelve (contador, segundos restantes).
_HIT = """
local c = redis.call('INCR', KEYS[1])
if c == 1 then redis.call('EXPIRE', KEYS[1], ARGV[1]) end
local ttl = redis.call('TTL', KEYS[1])
if ttl < 0 then redis.call('EXPIRE', KEYS[1], ARGV[1]); ttl = tonumber(ARGV[1]) end
return {c, ttl}
"""


@dataclass(frozen=True)
class FailurePolicy:
    max_failures: int  # fallos dentro de la ventana que activan el bloqueo
    window_seconds: int  # vida del contador de fallos
    base_lock: int  # primer bloqueo (s); se duplica con cada fallo adicional
    max_lock: int  # tope del bloqueo (s)


LOGIN_ACCOUNT_IP = FailurePolicy(max_failures=5, window_seconds=900, base_lock=60, max_lock=3600)
LOGIN_ACCOUNT = FailurePolicy(max_failures=15, window_seconds=3600, base_lock=300, max_lock=3600)
LOGIN_IP = FailurePolicy(max_failures=25, window_seconds=600, base_lock=300, max_lock=1800)


def key_part(value: str) -> str:
    """Los identificadores (correos, IP) nunca se guardan en claro en Redis."""
    return hashlib.sha256(value.strip().lower().encode("utf-8")).hexdigest()[:32]


def ip_bucket(ip: str) -> str:
    """IPv4: la dirección. IPv6: el prefijo /64 (un cliente controla todo su /64: rotar dentro de él no evade el límite)."""
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped:
            return str(addr.ipv4_mapped)
        return str(ipaddress.ip_network(f"{addr}/64", strict=False).network_address) + "/64"
    return str(addr)


def _too_many(retry_after: int) -> AppError:
    return AppError(
        429,
        "rate_limited",
        "Demasiados intentos. Espera un momento e inténtalo de nuevo.",
        headers={"Retry-After": str(max(retry_after, 1))},
        extra={"retry_after": max(retry_after, 1)},
    )


def _unavailable() -> AppError:
    return AppError(503, "service_unavailable", "Servicio temporalmente no disponible.")


async def hit(key: str, *, limit: int, window_seconds: int) -> None:
    """Cuenta un intento (de cualquier resultado) y lanza 429 si se supera `limit` dentro de la ventana."""
    if not get_settings().rate_limit_enabled:
        return
    try:
        count, ttl = await get_redis().eval(_HIT, 1, f"rl:{key}", window_seconds)
    except RedisError as exc:
        raise _unavailable() from exc
    if int(count) > limit:
        raise _too_many(int(ttl))


async def ensure_not_blocked(*keys: str) -> None:
    """Si CUALQUIERA de las claves está bloqueada, rechaza con el mayor tiempo restante."""
    if not get_settings().rate_limit_enabled:
        return
    try:
        r = get_redis()
        remaining = max([max(int(await r.ttl(f"block:{k}")), 0) for k in keys] or [0])
    except RedisError as exc:
        raise _unavailable() from exc
    if remaining > 0:
        raise _too_many(remaining)


async def register_failure(key: str, policy: FailurePolicy) -> int:
    """Suma un fallo. Al llegar al máximo bloquea con espera progresiva (x2 por fallo adicional, con tope).
    Devuelve los segundos de bloqueo aplicados (0 si aún no se bloquea)."""
    try:
        r = get_redis()
        count = int(await r.incr(f"fail:{key}"))
        if count == 1:
            await r.expire(f"fail:{key}", policy.window_seconds)
        if count < policy.max_failures:
            return 0
        over = count - policy.max_failures
        lock = min(policy.base_lock << min(over, 20), policy.max_lock)
        await r.set(f"block:{key}", "1", ex=lock)
        return lock
    except RedisError as exc:
        raise _unavailable() from exc


async def clear_failures(*keys: str) -> None:
    try:
        r = get_redis()
        for k in keys:
            await r.delete(f"fail:{k}", f"block:{k}")
    except RedisError:
        # No bloquea el inicio de sesión correcto; los contadores caducan solos.
        return
