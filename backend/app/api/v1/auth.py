"""Endpoints públicos de autenticación (/api/v1/auth)."""

from typing import Any

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import SESSION_COOKIE, Auth, current_auth_any_level, get_ctx, mutating_auth_any_level
from app.api.schemas import (
    CodeIn,
    EmailIn,
    LoginIn,
    LoginOut,
    Message,
    RegisterIn,
    RegisterOut,
    ResetIn,
    TokenIn,
    WebauthnCredentialIn,
)
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_session
from app.modules.auth import service, sessions
from app.modules.auth.models import LEVEL_FULL, LEVEL_MFA_PENDING
from app.modules.auth.service import Ctx, LoginResult
from app.modules.security.csrf import csrf_token_for

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])


def set_session_cookie(response: Response, result: LoginResult) -> None:
    s = get_settings()
    max_age = int((result.session.expires_at - result.session.created_at).total_seconds())
    response.set_cookie(
        SESSION_COOKIE,
        result.token,
        max_age=max_age,
        path="/",
        secure=s.cookie_secure,
        httponly=True,
        samesite="lax",
    )


def clear_session_cookie(response: Response) -> None:
    response.set_cookie(
        SESSION_COOKIE, "", max_age=0, path="/", secure=get_settings().cookie_secure, httponly=True, samesite="lax"
    )


def _login_out(result: LoginResult) -> LoginOut:
    return LoginOut(state=result.state, csrf_token=csrf_token_for(str(result.session.id)))


@router.post("/register", status_code=202, response_model=RegisterOut, response_model_exclude_none=True)
async def register(
    body: RegisterIn,
    request: Request,
    response: Response,
    ctx: Ctx = Depends(get_ctx),
    db: AsyncSession = Depends(get_session),
) -> RegisterOut:
    result = await service.register(
        db, ctx, email_raw=body.email, alias_raw=body.alias, password=body.password, age_confirmed=body.age_confirmed
    )
    if result is not None:  # registro inmediato: la cuenta queda creada y con la sesión iniciada
        old = request.cookies.get(SESSION_COOKIE)
        if old:  # rotación: la sesión anterior de este navegador (si la había) deja de servir
            prev = await sessions.find_active(db, old)
            if prev is not None:
                await sessions.revoke(db, prev.id, "replaced_by_login")
                await db.commit()
        set_session_cookie(response, result)
        response.status_code = 201
        return RegisterOut(
            message="Cuenta creada. ¡Bienvenido!", state="ok", csrf_token=csrf_token_for(str(result.session.id))
        )
    # Con verificación: misma respuesta exista o no el correo (no se puede enumerar cuentas).
    return RegisterOut(message="Si los datos son válidos, te enviamos un correo para verificar tu cuenta.")


@router.post("/verify-email", response_model=Message)
async def verify_email(body: TokenIn, ctx: Ctx = Depends(get_ctx), db: AsyncSession = Depends(get_session)) -> Message:
    await service.verify_email(db, ctx, token=body.token)
    return Message(message="Correo verificado. Ya puedes iniciar sesión.")


@router.post("/resend-verification", status_code=202, response_model=Message)
async def resend_verification(
    body: EmailIn, ctx: Ctx = Depends(get_ctx), db: AsyncSession = Depends(get_session)
) -> Message:
    await service.resend_verification(db, ctx, email_raw=body.email)
    return Message(message=service.VERIFY_NOTICE)


@router.post("/login", response_model=LoginOut)
async def login(
    body: LoginIn,
    request: Request,
    response: Response,
    ctx: Ctx = Depends(get_ctx),
    db: AsyncSession = Depends(get_session),
) -> LoginOut:
    result = await service.login(
        db, ctx, email_raw=body.email, password=body.password, previous_token=request.cookies.get(SESSION_COOKIE)
    )
    set_session_cookie(response, result)
    return _login_out(result)


@router.post("/logout", response_model=Message)
async def logout(
    response: Response,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth_any_level),
    db: AsyncSession = Depends(get_session),
) -> Message:
    await service.logout(db, ctx, session=auth.session)
    clear_session_cookie(response)
    return Message(message="Sesión cerrada.")


@router.post("/forgot-password", status_code=202, response_model=Message)
async def forgot_password(
    body: EmailIn, ctx: Ctx = Depends(get_ctx), db: AsyncSession = Depends(get_session)
) -> Message:
    await service.forgot_password(db, ctx, email_raw=body.email)
    return Message(message=service.VERIFY_NOTICE)


@router.post("/reset-password", response_model=Message)
async def reset_password(
    body: ResetIn, ctx: Ctx = Depends(get_ctx), db: AsyncSession = Depends(get_session)
) -> Message:
    await service.reset_password(db, ctx, token=body.token, new_password=body.new_password)
    return Message(message="Contraseña actualizada. Inicia sesión con la nueva contraseña.")


@router.post("/mfa/verify", response_model=LoginOut)
async def mfa_verify(
    body: CodeIn,
    response: Response,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth_any_level),
    db: AsyncSession = Depends(get_session),
) -> LoginOut:
    if auth.session.auth_level != LEVEL_MFA_PENDING:
        raise AppError(409, "mfa_not_pending", "No hay una verificación en dos pasos pendiente.")
    result = await service.mfa_verify_login(db, ctx, session=auth.session, user=auth.user, code=body.code)
    set_session_cookie(response, result)
    return _login_out(result)


@router.get("/session-state", response_model=Message)
async def session_state(_: Auth = Depends(current_auth_any_level)) -> Message:
    return Message(message="ok")


@router.post("/mfa/webauthn/options")
async def webauthn_options(
    auth: Auth = Depends(mutating_auth_any_level), db: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """Desafío de autenticación con llave de seguridad. Sesión pendiente (login) o completa (reconfirmación)."""
    if auth.session.auth_level not in (LEVEL_MFA_PENDING, LEVEL_FULL):
        raise AppError(409, "mfa_not_pending", "No hay una verificación en dos pasos pendiente.")
    return await service.webauthn_auth_options(db, session=auth.session, user=auth.user)


@router.post("/mfa/webauthn/verify", response_model=LoginOut)
async def webauthn_verify(
    body: WebauthnCredentialIn,
    response: Response,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth_any_level),
    db: AsyncSession = Depends(get_session),
) -> LoginOut:
    if auth.session.auth_level not in (LEVEL_MFA_PENDING, LEVEL_FULL):
        raise AppError(409, "mfa_not_pending", "No hay una verificación en dos pasos pendiente.")
    result = await service.webauthn_auth_finish(
        db, ctx, session=auth.session, user=auth.user, credential=body.credential
    )
    if result is None:  # reconfirmación (step-up): la misma sesión sigue vigente
        return LoginOut(state="ok", csrf_token=csrf_token_for(str(auth.session.id)))
    set_session_cookie(response, result)
    return _login_out(result)
