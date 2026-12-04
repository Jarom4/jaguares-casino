"""Endpoints del usuario autenticado (/api/v1/me). Todo se resuelve con la identidad de la SESIÓN: nunca se acepta
un identificador de usuario enviado por el cliente (protección frente a IDOR/BOLA)."""

from typing import Any

from fastapi import APIRouter, Depends, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    Auth,
    current_auth_any_level,
    get_ctx,
    mutating_auth,
    mutating_auth_any_level,
    parse_uuid,
    require_permission,
    require_recent_mfa,
)
from app.api.schemas import (
    ChangePasswordIn,
    CodeIn,
    ConfirmOut,
    EnrollOut,
    MeOut,
    Message,
    MfaStatus,
    ProfileIn,
    SessionInfo,
    WebauthnCredentialOut,
    WebauthnRegisterIn,
)
from app.api.v1.auth import set_session_cookie
from app.core.errors import AppError
from app.db.session import get_session
from app.modules.auth import mfa, service, sessions, webauthn_service
from app.modules.auth.models import LEVEL_FULL, LEVEL_MFA_ENROLL
from app.modules.auth.qr import totp_qr_data_uri
from app.modules.auth.service import Ctx
from app.modules.security.csrf import csrf_token_for
from app.modules.security.rbac import requires_mfa
from app.modules.users.models import Profile

router = APIRouter(prefix="/api/v1/me", tags=["me"])


async def _me(auth: Auth, db: AsyncSession) -> MeOut:
    profile = (await db.execute(select(Profile).where(Profile.user_id == auth.user.id))).scalar_one()
    return MeOut(
        id=str(auth.user.id),
        email=auth.user.email,
        alias=profile.alias,
        avatar_key=profile.avatar_key,
        status=auth.user.status,
        roles=sorted(auth.roles),
        permissions=sorted(auth.permissions),
        email_verified=auth.user.email_verified_at is not None,
        age_confirmed_at=auth.user.age_confirmed_at,
        mfa=MfaStatus(
            enrolled=await mfa.is_enrolled(db, auth.user.id),
            required=requires_mfa(auth.roles),
            totp=await mfa.totp_enrolled(db, auth.user.id),
            webauthn=await mfa.webauthn_count(db, auth.user.id),
            recovery_codes_left=await mfa.unused_recovery_codes(db, auth.user.id),
        ),
        auth_level=auth.session.auth_level,
        session_expires_at=auth.session.expires_at,
        csrf_token=csrf_token_for(str(auth.session.id)),
    )


@router.get("", response_model=MeOut)
async def me(auth: Auth = Depends(current_auth_any_level), db: AsyncSession = Depends(get_session)) -> MeOut:
    return await _me(auth, db)


@router.patch("/profile", response_model=MeOut)
async def update_profile(
    body: ProfileIn,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("self.profile", mutating=True)),
    db: AsyncSession = Depends(get_session),
) -> MeOut:
    await service.update_profile(db, ctx, user=auth.user, alias=body.alias, avatar_key=body.avatar_key)
    return await _me(auth, db)


@router.post("/password", response_model=Message)
async def change_password(
    body: ChangePasswordIn,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    db: AsyncSession = Depends(get_session),
) -> Message:
    revoked = await service.change_password(
        db, ctx, session=auth.session, user=auth.user, current=body.current_password, new=body.new_password
    )
    return Message(message=f"Contraseña actualizada. Se cerraron {revoked} sesión(es) en otros dispositivos.")


@router.get("/sessions", response_model=list[SessionInfo])
async def list_sessions(
    auth: Auth = Depends(require_permission("self.sessions")), db: AsyncSession = Depends(get_session)
) -> list[SessionInfo]:
    rows = await sessions.list_for_user(db, auth.user.id)
    return [
        SessionInfo(
            id=str(r.id),
            current=r.id == auth.session.id,
            created_at=r.created_at,
            last_seen_at=r.last_seen_at,
            expires_at=r.expires_at,
            ip=r.ip,
            user_agent=r.user_agent,
            auth_level=r.auth_level,
        )
        for r in rows
    ]


@router.post("/sessions/revoke-others", response_model=Message)
async def revoke_others(
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("self.sessions", mutating=True)),
    db: AsyncSession = Depends(get_session),
) -> Message:
    n = await service.revoke_other_sessions(db, ctx, user=auth.user, current=auth.session)
    return Message(message=f"Se cerraron {n} sesión(es).")


@router.delete("/sessions/{session_id}", response_model=Message)
async def revoke_session(
    session_id: str,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("self.sessions", mutating=True)),
    db: AsyncSession = Depends(get_session),
) -> Message:
    await service.revoke_own_session(db, ctx, user=auth.user, session_id=parse_uuid(session_id))
    return Message(message="Sesión cerrada.")


@router.post("/mfa/step-up", response_model=Message)
async def mfa_step_up(
    body: CodeIn,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    db: AsyncSession = Depends(get_session),
) -> Message:
    await service.mfa_step_up(db, ctx, session=auth.session, user=auth.user, code=body.code)
    return Message(message="Verificación reciente confirmada.")


_ENROLL_LEVELS = (LEVEL_FULL, LEVEL_MFA_ENROLL)


async def _require_enroll_allowed(auth: Auth, db: AsyncSession) -> None:
    """Permitido con sesión completa o con la sesión restringida de quien DEBE configurar su segundo factor.
    Añadir un método a una cuenta que YA tiene segundo factor exige reconfirmarlo (step-up): una sesión robada no
    puede añadir sus propias llaves."""
    if auth.session.auth_level not in _ENROLL_LEVELS:
        raise AppError(403, "mfa_required", "Completa la verificación en dos pasos para continuar.")
    if auth.session.auth_level == LEVEL_FULL and await mfa.is_enrolled(db, auth.user.id):
        require_recent_mfa(auth)


def _confirm_out(codes: list[str], result: Any, response: Response) -> ConfirmOut:
    if result is not None:
        set_session_cookie(response, result)
        return ConfirmOut(recovery_codes=codes, csrf_token=csrf_token_for(str(result.session.id)), state="ok")
    return ConfirmOut(recovery_codes=codes, csrf_token=None, state="ok")


@router.post("/mfa/totp/enroll", response_model=EnrollOut)
async def mfa_enroll(
    ctx: Ctx = Depends(get_ctx), auth: Auth = Depends(mutating_auth_any_level), db: AsyncSession = Depends(get_session)
) -> EnrollOut:
    await _require_enroll_allowed(auth, db)
    secret, uri = await service.mfa_begin(db, ctx, user=auth.user)
    return EnrollOut(qr_data_uri=totp_qr_data_uri(uri), secret=secret)


@router.post("/mfa/totp/confirm", response_model=ConfirmOut)
async def mfa_confirm(
    body: CodeIn,
    response: Response,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth_any_level),
    db: AsyncSession = Depends(get_session),
) -> ConfirmOut:
    await _require_enroll_allowed(auth, db)
    codes, result = await service.mfa_confirm(db, ctx, session=auth.session, user=auth.user, code=body.code)
    return _confirm_out(codes, result, response)


@router.post("/mfa/webauthn/register/options")
async def webauthn_register_options(
    auth: Auth = Depends(mutating_auth_any_level), db: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    await _require_enroll_allowed(auth, db)
    return await service.webauthn_register_options(db, session=auth.session, user=auth.user)


@router.post("/mfa/webauthn/register/verify", response_model=ConfirmOut)
async def webauthn_register_verify(
    body: WebauthnRegisterIn,
    response: Response,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth_any_level),
    db: AsyncSession = Depends(get_session),
) -> ConfirmOut:
    await _require_enroll_allowed(auth, db)
    codes, result = await service.webauthn_register_finish(
        db, ctx, session=auth.session, user=auth.user, credential=body.credential, name=body.name
    )
    return _confirm_out(codes, result, response)


@router.get("/mfa/webauthn/credentials", response_model=list[WebauthnCredentialOut])
async def webauthn_list(
    auth: Auth = Depends(require_permission("self.mfa")), db: AsyncSession = Depends(get_session)
) -> list[WebauthnCredentialOut]:
    rows = await webauthn_service.active_credentials(db, auth.user.id)
    return [
        WebauthnCredentialOut(
            id=str(r.id),
            name=r.name,
            created_at=r.created_at,
            last_used_at=r.last_used_at,
            user_verified=r.user_verified,
            backed_up=r.backed_up,
            transports=list(r.transports),
        )
        for r in rows
    ]


@router.delete("/mfa/webauthn/credentials/{credential_id}", response_model=Message)
async def webauthn_revoke(
    credential_id: str,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("self.mfa", mutating=True)),
    db: AsyncSession = Depends(get_session),
) -> Message:
    require_recent_mfa(auth)  # quitar un factor es sensible
    await service.webauthn_revoke(db, ctx, user=auth.user, roles=auth.roles, credential_pk=parse_uuid(credential_id))
    return Message(message="Llave de seguridad revocada.")
