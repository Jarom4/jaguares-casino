"""Sesiones de servidor: token opaco aleatorio (solo su SHA-256 en la base de datos), caducidad inactiva y absoluta,
rotación y revocación inmediata."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import new_token, token_hash
from app.modules.auth.models import LEVEL_FULL, AuthSession


def _now() -> datetime:
    return datetime.now(UTC)


async def create_session(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    auth_level: str,
    is_admin: bool,
    ip: str | None,
    user_agent: str | None,
) -> tuple[str, AuthSession]:
    s = get_settings()
    idle = s.admin_session_idle_seconds if is_admin else s.session_idle_seconds
    absolute = s.admin_session_absolute_seconds if is_admin else s.session_absolute_seconds
    token = new_token(32)
    now = _now()
    row = AuthSession(
        user_id=user_id,
        token_hash=token_hash(token),
        auth_level=auth_level,
        mfa_verified_at=now if auth_level == LEVEL_FULL and is_admin else None,
        created_at=now,
        last_seen_at=now,
        idle_expires_at=now + timedelta(seconds=idle),
        expires_at=now + timedelta(seconds=absolute),
        ip=ip,
        user_agent=user_agent,
    )
    db.add(row)
    await db.flush()
    return token, row


async def find_active(db: AsyncSession, token: str, *, is_admin_lookup: bool = False) -> AuthSession | None:
    """Devuelve la sesión si el token es válido, no está revocada y no ha caducado (inactividad o absoluta)."""
    row = (
        await db.execute(select(AuthSession).where(AuthSession.token_hash == token_hash(token)))
    ).scalar_one_or_none()
    if row is None or row.revoked_at is not None:
        return None
    now = _now()
    if row.expires_at <= now or row.idle_expires_at <= now:
        return None
    return row


async def touch(db: AsyncSession, row: AuthSession, *, idle_seconds: int) -> None:
    """Renueva la caducidad por inactividad, como máximo una vez por intervalo (limita escrituras)."""
    s = get_settings()
    now = _now()
    if (now - row.last_seen_at).total_seconds() < s.session_touch_interval_seconds:
        return
    new_idle = min(now + timedelta(seconds=idle_seconds), row.expires_at)
    await db.execute(
        update(AuthSession).where(AuthSession.id == row.id).values(last_seen_at=now, idle_expires_at=new_idle)
    )
    row.last_seen_at = now
    row.idle_expires_at = new_idle


async def revoke(db: AsyncSession, session_id: uuid.UUID, reason: str) -> None:
    await db.execute(
        update(AuthSession)
        .where(AuthSession.id == session_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=_now(), revoke_reason=reason)
    )


async def revoke_all_for_user(
    db: AsyncSession, user_id: uuid.UUID, *, reason: str, except_id: uuid.UUID | None = None
) -> int:
    stmt = (
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=_now(), revoke_reason=reason)
    )
    if except_id is not None:
        stmt = stmt.where(AuthSession.id != except_id)
    result = await db.execute(stmt)
    return int(result.rowcount or 0)  # type: ignore[attr-defined]


async def list_for_user(db: AsyncSession, user_id: uuid.UUID) -> list[AuthSession]:
    now = _now()
    rows = await db.execute(
        select(AuthSession)
        .where(
            AuthSession.user_id == user_id,
            AuthSession.revoked_at.is_(None),
            AuthSession.expires_at > now,
            AuthSession.idle_expires_at > now,
        )
        .order_by(AuthSession.created_at.desc())
    )
    return list(rows.scalars().all())
