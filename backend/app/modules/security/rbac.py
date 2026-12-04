"""RBAC deny-by-default. Roles y permisos se leen SIEMPRE de la base de datos, nunca de lo que envíe el cliente."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.security.models import RolePermission, UserRole

ROLE_ADMIN = "admin"
ROLE_PLAYER = "player"
MFA_REQUIRED_ROLES = {ROLE_ADMIN}


async def load_roles(db: AsyncSession, user_id: uuid.UUID) -> set[str]:
    rows = await db.execute(select(UserRole.role).where(UserRole.user_id == user_id))
    return set(rows.scalars().all())


async def load_permissions(db: AsyncSession, user_id: uuid.UUID) -> set[str]:
    rows = await db.execute(
        select(RolePermission.permission)
        .join(UserRole, UserRole.role == RolePermission.role)
        .where(UserRole.user_id == user_id)
    )
    return set(rows.scalars().all())


def requires_mfa(roles: set[str]) -> bool:
    return bool(roles & MFA_REQUIRED_ROLES)
