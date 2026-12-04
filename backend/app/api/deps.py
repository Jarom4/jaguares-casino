"""Dependencias de FastAPI: contexto de petición, sesión autenticada, CSRF y permisos (deny-by-default)."""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_session
from app.modules.auth import sessions
from app.modules.auth.models import LEVEL_FULL, AuthSession
from app.modules.auth.service import Ctx
from app.modules.security.csrf import verify_csrf_token
from app.modules.security.netinfo import client_ip, is_lan_request, is_public_request, user_agent
from app.modules.security.rbac import ROLE_ADMIN, load_permissions, load_roles
from app.modules.users.models import User

SESSION_COOKIE = "__Host-vc_session"


def get_ctx(request: Request) -> Ctx:
    return Ctx(
        ip=client_ip(request), user_agent=user_agent(request), request_id=getattr(request.state, "request_id", "")
    )


@dataclass
class Auth:
    user: User
    session: AuthSession
    roles: set[str]
    permissions: set[str]
    token: str

    @property
    def is_admin(self) -> bool:
        return ROLE_ADMIN in self.roles


def _unauthenticated() -> AppError:
    return AppError(401, "unauthenticated", "Necesitas iniciar sesión.")


async def _resolve(request: Request, db: AsyncSession) -> Auth:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        raise _unauthenticated()
    row = await sessions.find_active(db, token)
    if row is None:
        raise _unauthenticated()
    user = (await db.execute(select(User).where(User.id == row.user_id))).scalar_one_or_none()
    if user is None or user.status != "active":
        raise _unauthenticated()
    roles = await load_roles(db, user.id)
    if ROLE_ADMIN in roles and is_lan_request(request):  # la administración solo se usa desde la propia computadora
        raise AppError(
            403, "admin_local_only", "La cuenta de administración solo puede usarse en la computadora del casino."
        )
    s = get_settings()
    # Fase 3: por Internet la administración está apagada salvo que el despliegue la active de forma explícita
    # (ADMIN_FROM_INTERNET=true). Aun así exige segundo factor, paso reciente para lo sensible y doble firma fuera
    # de la web.
    if ROLE_ADMIN in roles and is_public_request(request) and not s.admin_from_internet:
        raise AppError(403, "admin_internet_off", "La administración por Internet está desactivada en este casino.")
    idle = s.admin_session_idle_seconds if ROLE_ADMIN in roles else s.session_idle_seconds
    await sessions.touch(db, row, idle_seconds=idle)
    await db.commit()
    # Una sesión que aún no completó el segundo factor no recibe permisos.
    perms = await load_permissions(db, user.id) if row.auth_level == LEVEL_FULL else set()
    return Auth(user=user, session=row, roles=roles, permissions=perms, token=token)


async def current_auth_any_level(request: Request, db: AsyncSession = Depends(get_session)) -> Auth:
    """Sesión válida de cualquier nivel (se usa en /me y en los pasos del segundo factor)."""
    return await _resolve(request, db)


async def current_auth(request: Request, db: AsyncSession = Depends(get_session)) -> Auth:
    auth = await _resolve(request, db)
    if auth.session.auth_level != LEVEL_FULL:
        raise AppError(403, "mfa_required", "Completa la verificación en dos pasos para continuar.")
    return auth


def csrf_protected(auth: Auth, request: Request) -> None:
    verify_csrf_token(str(auth.session.id), request.headers.get("x-csrf-token"))


async def mutating_auth_any_level(request: Request, auth: Auth = Depends(current_auth_any_level)) -> Auth:
    csrf_protected(auth, request)
    return auth


async def mutating_auth(request: Request, auth: Auth = Depends(current_auth)) -> Auth:
    csrf_protected(auth, request)
    return auth


def require_permission(name: str, *, mutating: bool = False) -> Callable[..., Awaitable[Auth]]:
    """Fabrica una dependencia que exige un permiso concedido por el servidor (nunca por el cliente)."""

    async def _dep(request: Request, auth: Auth = Depends(current_auth)) -> Auth:
        if mutating:
            csrf_protected(auth, request)
        if name not in auth.permissions:
            raise AppError(403, "forbidden", "No tienes permiso para esta acción.")
        return auth

    return _dep


def require_recent_mfa(auth: Auth) -> None:
    """Acciones sensibles de administración: el segundo factor debe ser reciente (step-up)."""
    limit = timedelta(seconds=get_settings().admin_stepup_seconds)
    verified = auth.session.mfa_verified_at
    if verified is None or datetime.now(UTC) - verified > limit:
        raise AppError(403, "mfa_step_up_required", "Confirma de nuevo tu segundo factor para esta acción.")


def parse_uuid(value: str) -> uuid.UUID:
    try:
        return uuid.UUID(value)
    except ValueError as exc:
        # Un identificador mal formado se trata igual que uno inexistente.
        raise AppError(404, "not_found", "Recurso no encontrado.") from exc
