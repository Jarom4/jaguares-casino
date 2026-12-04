"""Casos de uso de identidad: registro, verificación, inicio/cierre de sesión, recuperación, perfil, MFA.

Principios: respuestas uniformes (sin enumerar cuentas), tokens de un solo uso con caducidad, hashes de contraseña
Argon2id, límites de intentos con Redis, y un evento de auditoría en la MISMA transacción de cada acción.
"""

import contextlib
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from email_validator import EmailNotValidError, validate_email
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.crypto import new_token, token_hash
from app.core.errors import AppError
from app.modules.audit import service as audit
from app.modules.auth import mfa, passwords, sessions, webauthn_service
from app.modules.auth.models import LEVEL_FULL, LEVEL_MFA_ENROLL, LEVEL_MFA_PENDING, AuthSession, EmailToken
from app.modules.mailer import service as mailer
from app.modules.security import ratelimit
from app.modules.security.models import UserRole
from app.modules.security.rbac import ROLE_ADMIN, ROLE_PLAYER, load_roles, requires_mfa
from app.modules.users.models import Profile, User
from app.modules.wallet import ledger as wallet_ledger
from app.modules.wallet.errors import NotEligible

ALIAS_RE = re.compile(r"^[A-Za-z0-9_-]{3,24}$")
RESERVED_ALIASES = {"admin", "administrador", "root", "system", "sistema", "vogel", "soporte", "support", "moderador"}
AVATARS = {"grafito", "cian", "cobre", "plata"}
VERIFY_NOTICE = "Si el correo es válido, te enviamos un mensaje con las instrucciones."


@dataclass(frozen=True)
class Ctx:
    """Contexto de la petición (para auditoría y límites)."""

    ip: str
    user_agent: str
    request_id: str

    @property
    def rl_ip(self) -> str:
        """IP normalizada para los límites (IPv6 por /64) y sin guardarse en claro en Redis."""
        return ratelimit.key_part(ratelimit.ip_bucket(self.ip))


def _now() -> datetime:
    return datetime.now(UTC)


def _stream(user_id: uuid.UUID | None) -> str:
    # Los eventos sin usuario (intentos contra cuentas inexistentes) van a un flujo compartido.
    return f"user:{user_id}" if user_id else "anon-auth"


async def _audit(
    db: AsyncSession,
    ctx: Ctx,
    action: str,
    *,
    user_id: uuid.UUID | None,
    data: dict[str, Any] | None = None,
    actor_type: str = "user",
) -> None:
    await audit.append(
        db,
        stream_id=_stream(user_id),
        actor_type=actor_type if user_id else "anonymous",
        actor_id=str(user_id) if user_id else None,
        action=action,
        entity_type="user" if user_id else None,
        entity_id=str(user_id) if user_id else None,
        ip=ctx.ip,
        request_id=ctx.request_id,
        data=data,
    )


def normalize_email(raw: str) -> str:
    try:
        info = validate_email(raw.strip(), check_deliverability=False, allow_smtputf8=True)
    except EmailNotValidError as exc:
        raise AppError(422, "invalid_email", "El correo no es válido.") from exc
    email = info.normalized.lower()
    if len(email) > 254:
        raise AppError(422, "invalid_email", "El correo no es válido.")
    return email


def validate_alias(alias: str) -> str:
    alias = alias.strip()
    if not ALIAS_RE.match(alias) or alias.lower() in RESERVED_ALIASES:
        raise AppError(
            422, "invalid_alias", "El alias debe tener 3 a 24 caracteres (letras, números, guion o guion bajo)."
        )
    return alias


async def _get_user_by_email(db: AsyncSession, email: str) -> User | None:
    return (await db.execute(select(User).where(User.email == email))).scalar_one_or_none()


async def _issue_email_token(db: AsyncSession, user_id: uuid.UUID, purpose: str, ttl_seconds: int) -> str:
    # Los tokens anteriores del mismo propósito dejan de servir (el último correo es el válido).
    await db.execute(
        update(EmailToken)
        .where(EmailToken.user_id == user_id, EmailToken.purpose == purpose, EmailToken.used_at.is_(None))
        .values(used_at=_now())
    )
    token = new_token(32)
    db.add(
        EmailToken(
            user_id=user_id,
            purpose=purpose,
            token_hash=token_hash(token),
            expires_at=_now() + timedelta(seconds=ttl_seconds),
        )
    )
    await db.flush()
    return token


async def _consume_token(db: AsyncSession, token: str, purpose: str) -> uuid.UUID:
    """Consume un token de un solo uso de forma atómica. Mensaje único para inválido/caducado/usado."""
    row = (
        await db.execute(
            update(EmailToken)
            .where(
                EmailToken.token_hash == token_hash(token),
                EmailToken.purpose == purpose,
                EmailToken.used_at.is_(None),
                EmailToken.expires_at > _now(),
            )
            .values(used_at=_now())
            .returning(EmailToken.user_id)
        )
    ).first()
    if row is None:
        raise AppError(400, "invalid_token", "El enlace no es válido o ya caducó.")
    return row[0]


# ----------------------------------------------------------------------------------------------- registro
async def register(
    db: AsyncSession, ctx: Ctx, *, email_raw: str, alias_raw: str, password: str, age_confirmed: bool
) -> "LoginResult | None":
    """Crea la cuenta. Sin verificación de correo (configuración por defecto) la cuenta queda activa, recibe el saldo
    inicial en la MISMA transacción y se devuelve la sesión ya iniciada. Con verificación, devuelve None y envía el
    enlace."""
    await ratelimit.hit(f"register:ip:{ctx.rl_ip}", limit=10, window_seconds=3600)
    email = normalize_email(email_raw)
    # Tope por correo: evita inundar a un tercero con avisos de "ya existe una cuenta" (mismo límite exista o no).
    await ratelimit.hit(f"register:mail:{ratelimit.key_part(email)}", limit=3, window_seconds=3600)
    alias = validate_alias(alias_raw)
    if not age_confirmed:
        raise AppError(422, "age_required", "Debes declarar que eres mayor de 18 años.")
    passwords.enforce_policy(password, email=email, alias=alias)
    # El hash se calcula SIEMPRE (exista o no el correo): el tiempo de respuesta no revela cuentas.
    pw_hash = await passwords.hash_password(password)
    instant = not get_settings().email_verification_required

    existing = await _get_user_by_email(db, email)
    if existing is not None:
        await _audit(db, ctx, "auth.register_duplicate_email", user_id=existing.id)
        await db.commit()
        if instant:
            # Sin correo de por medio no hay forma de avisar en privado: se dice abiertamente
            # (decisión del propietario).
            raise AppError(409, "email_taken", "Ese correo ya tiene una cuenta. Inicia sesión.")
        subject, body = mailer.already_registered_mail()
        await mailer.send_mail(email, subject, body)
        return None
    if (await db.execute(select(Profile.user_id).where(Profile.alias == alias))).first():
        raise AppError(409, "alias_taken", "Ese alias ya está en uso.")

    now = _now()
    user = User(email=email, password_hash=pw_hash, status="active" if instant else "pending", age_confirmed_at=now)
    email_code = ""  # enlace de verificación (solo si no es registro inmediato)
    try:
        db.add(user)
        await db.flush()
        db.add(Profile(user_id=user.id, alias=alias))
        db.add(UserRole(user_id=user.id, role=ROLE_PLAYER))
        await _audit(db, ctx, "auth.register", user_id=user.id, data={"age_declared": True, "instant": instant})
        if instant:
            await db.flush()
            await wallet_ledger.grant_signup(
                db, user.id, request_id=ctx.request_id, ip=ctx.ip, require_verified_email=False
            )
            session_token, row = await sessions.create_session(
                db, user_id=user.id, auth_level=LEVEL_FULL, is_admin=False, ip=ctx.ip, user_agent=ctx.user_agent
            )
            user.last_login_at = now
            await _audit(db, ctx, "auth.login", user_id=user.id, data={"level": LEVEL_FULL, "via": "register"})
        else:
            email_code = await _issue_email_token(db, user.id, "verify_email", get_settings().email_token_ttl_seconds)
        await db.commit()
    except IntegrityError:
        # Carrera: otro registro ganó (mismo correo o alias).
        await db.rollback()
        if instant:
            raise AppError(409, "email_or_alias_taken", "Ese correo o alias ya está en uso.") from None
        return None
    if instant:
        return LoginResult(token=session_token, session=row, state="ok")
    link = f"{get_settings().public_origin}/verificar-correo#token={email_code}"
    subject, body = mailer.verification_mail(link)
    await mailer.send_mail(email, subject, body)
    return None


async def verify_email(db: AsyncSession, ctx: Ctx, *, token: str) -> None:
    await ratelimit.hit(f"verify:ip:{ctx.rl_ip}", limit=20, window_seconds=900)
    user_id = await _consume_token(db, token, "verify_email")
    await db.execute(
        update(User)
        .where(User.id == user_id)
        .values(email_verified_at=_now(), status="active")
        .execution_options(synchronize_session=False)
    )
    await _audit(db, ctx, "auth.email_verified", user_id=user_id)
    # H2: saldo inicial (una sola vez) en la MISMA transacción que la verificación: o se confirma todo o nada.
    # Los administradores y los bots no reciben billetera de jugador automáticamente (NotEligible).
    with contextlib.suppress(NotEligible):
        await wallet_ledger.grant_signup(db, user_id, request_id=ctx.request_id, ip=ctx.ip)
    await db.commit()


async def resend_verification(db: AsyncSession, ctx: Ctx, *, email_raw: str) -> None:
    email = normalize_email(email_raw)
    await ratelimit.hit(f"resend:ip:{ctx.rl_ip}", limit=10, window_seconds=3600)
    await ratelimit.hit(f"resend:mail:{ratelimit.key_part(email)}", limit=3, window_seconds=3600)
    user = await _get_user_by_email(db, email)
    if user is not None and user.status == "pending":
        token = await _issue_email_token(db, user.id, "verify_email", get_settings().email_token_ttl_seconds)
        await _audit(db, ctx, "auth.verification_resent", user_id=user.id)
        await db.commit()
        subject, body = mailer.verification_mail(f"{get_settings().public_origin}/verificar-correo#token={token}")
        await mailer.send_mail(email, subject, body)


# ----------------------------------------------------------------------------------------------- login
@dataclass
class LoginResult:
    token: str
    session: AuthSession
    state: str  # ok | mfa_required | mfa_enroll_required


async def login(
    db: AsyncSession, ctx: Ctx, *, email_raw: str, password: str, previous_token: str | None
) -> LoginResult:
    # Se entra con el correo o con el alias (usuario). Los contadores de intentos son POR CUENTA: con alias o con correo
    # se suman en la misma clave, así que alternar entre ambos no da intentos extra.
    ident = email_raw.strip()
    user: User | None
    if "@" in ident:
        email = normalize_email(ident)
        user = await _get_user_by_email(db, email)
    else:
        user = (
            await db.execute(select(User).join(Profile, Profile.user_id == User.id).where(Profile.alias == ident))
        ).scalar_one_or_none()
        email = user.email if user is not None else f"alias:{ident.lower()}"
    acct = ratelimit.key_part(email)  # el correo ya está normalizado: variantes de mayúsculas/Unicode comparten claves
    ai_key = f"login:ai:{acct}:{ctx.rl_ip}"  # cuenta + IP
    acct_key = f"login:acct:{acct}"  # cuenta (todas las IP)
    ipf_key = f"login:ipf:{ctx.rl_ip}"  # IP (todas las cuentas)
    await ratelimit.hit(f"login:ip:{ctx.rl_ip}", limit=120, window_seconds=300)  # tope general de peticiones
    await ratelimit.ensure_not_blocked(ai_key, acct_key, ipf_key)

    ok = False
    if user is None:
        await passwords.dummy_verify(password)
    else:
        ok = await passwords.verify_password(user.password_hash, password)

    if not ok:
        # Los tres contadores se actualizan SIEMPRE, exista o no la cuenta (no se puede distinguir desde fuera).
        locks = [
            await ratelimit.register_failure(ai_key, ratelimit.LOGIN_ACCOUNT_IP),
            await ratelimit.register_failure(acct_key, ratelimit.LOGIN_ACCOUNT),
            await ratelimit.register_failure(ipf_key, ratelimit.LOGIN_IP),
        ]
        lock = max(locks)
        if user is not None:
            await db.execute(
                update(User).where(User.id == user.id).values(failed_login_count=User.failed_login_count + 1)
            )
        await _audit(
            db,
            ctx,
            "auth.login_failed",
            user_id=user.id if user else None,
            data={"locked_seconds": lock} if lock else None,
        )
        await db.commit()
        if lock:
            raise AppError(
                429,
                "rate_limited",
                "Demasiados intentos. Espera un momento e inténtalo de nuevo.",
                headers={"Retry-After": str(lock)},
                extra={"retry_after": lock},
            )
        raise AppError(401, "invalid_credentials", "Usuario o contraseña incorrectos.")

    if user is None:  # inalcanzable (ok implica usuario), pero explícito y no depende de `assert`
        raise AppError(401, "invalid_credentials", "Usuario o contraseña incorrectos.")
    if user.status == "pending":
        if get_settings().email_verification_required:
            raise AppError(403, "email_not_verified", "Debes verificar tu correo antes de iniciar sesión.")
        # Cuentas creadas cuando aún se exigía verificar: se activan al entrar con su contraseña y reciben el
        # saldo inicial.
        user.status = "active"
        await db.flush()
        await _audit(db, ctx, "auth.activated_without_email", user_id=user.id)
        with contextlib.suppress(NotEligible):
            await wallet_ledger.grant_signup(
                db, user.id, request_id=ctx.request_id, ip=ctx.ip, require_verified_email=False
            )
    if user.status != "active":
        await _audit(db, ctx, "auth.login_denied_status", user_id=user.id, data={"status": user.status})
        await db.commit()
        raise AppError(401, "invalid_credentials", "Usuario o contraseña incorrectos.")

    await ratelimit.clear_failures(ai_key, acct_key)  # el contador de la IP (rociado) NO se borra por un acierto
    roles = await load_roles(db, user.id)
    is_admin = ROLE_ADMIN in roles
    if requires_mfa(roles):
        level = LEVEL_MFA_PENDING if await mfa.is_enrolled(db, user.id) else LEVEL_MFA_ENROLL
    elif await mfa.is_enrolled(db, user.id):
        level = LEVEL_MFA_PENDING
    else:
        level = LEVEL_FULL

    # Rotación: cualquier sesión previa de este navegador se revoca (no hay fijación de sesión).
    if previous_token:
        old = await sessions.find_active(db, previous_token)
        if old is not None:
            await sessions.revoke(db, old.id, "replaced_by_login")
    if passwords.needs_rehash(user.password_hash):
        user.password_hash = await passwords.hash_password(password)
    token, row = await sessions.create_session(
        db, user_id=user.id, auth_level=level, is_admin=is_admin, ip=ctx.ip, user_agent=ctx.user_agent
    )
    await db.execute(
        update(User).where(User.id == user.id).values(failed_login_count=0, locked_until=None, last_login_at=_now())
    )
    await _audit(db, ctx, "auth.login", user_id=user.id, data={"level": level})
    await db.commit()
    state = {LEVEL_FULL: "ok", LEVEL_MFA_PENDING: "mfa_required", LEVEL_MFA_ENROLL: "mfa_enroll_required"}[level]
    return LoginResult(token=token, session=row, state=state)


async def logout(db: AsyncSession, ctx: Ctx, *, session: AuthSession) -> None:
    await sessions.revoke(db, session.id, "logout")
    await _audit(db, ctx, "auth.logout", user_id=session.user_id)
    await db.commit()


# ----------------------------------------------------------------------------------------------- MFA
async def mfa_verify_login(db: AsyncSession, ctx: Ctx, *, session: AuthSession, user: User, code: str) -> LoginResult:
    """Segundo factor tras la contraseña. Rota el token de sesión al subir de nivel."""
    await ratelimit.hit(f"mfa:user:{user.id}", limit=8, window_seconds=300)
    method = await mfa.verify_second_factor(db, user.id, code)
    if method is None:
        await _audit(db, ctx, "auth.mfa_failed", user_id=user.id)
        await db.commit()
        raise AppError(401, "mfa_invalid_code", "El código no es válido.")
    roles = await load_roles(db, user.id)
    await sessions.revoke(db, session.id, "mfa_rotation")
    token, row = await sessions.create_session(
        db,
        user_id=user.id,
        auth_level=LEVEL_FULL,
        is_admin=ROLE_ADMIN in roles,
        ip=ctx.ip,
        user_agent=ctx.user_agent,
    )
    row.mfa_verified_at = _now()
    await _audit(db, ctx, "auth.mfa_verified", user_id=user.id, data={"method": method})
    await db.commit()
    return LoginResult(token=token, session=row, state="ok")


async def mfa_step_up(db: AsyncSession, ctx: Ctx, *, session: AuthSession, user: User, code: str) -> None:
    """Reautenticación con segundo factor para acciones sensibles: renueva `mfa_verified_at` sin rotar la sesión."""
    await ratelimit.hit(f"mfa:user:{user.id}", limit=8, window_seconds=300)
    method = await mfa.verify_second_factor(db, user.id, code)
    if method is None:
        await _audit(db, ctx, "auth.mfa_step_up_failed", user_id=user.id)
        await db.commit()
        raise AppError(401, "mfa_invalid_code", "El código no es válido.")
    await db.execute(update(AuthSession).where(AuthSession.id == session.id).values(mfa_verified_at=_now()))
    await _audit(db, ctx, "auth.mfa_step_up", user_id=user.id, data={"method": method})
    await db.commit()


async def mfa_begin(db: AsyncSession, ctx: Ctx, *, user: User) -> tuple[str, str]:
    secret, uri = await mfa.begin_enrollment(db, user.id, user.email)
    await _audit(db, ctx, "auth.mfa_enroll_started", user_id=user.id)
    await db.commit()
    return secret, uri


async def mfa_confirm(
    db: AsyncSession, ctx: Ctx, *, session: AuthSession, user: User, code: str
) -> tuple[list[str], LoginResult | None]:
    await ratelimit.hit(f"mfa:user:{user.id}", limit=8, window_seconds=300)
    codes = await mfa.confirm_enrollment(db, user.id, code)
    await _audit(db, ctx, "auth.mfa_enrolled", user_id=user.id)
    result: LoginResult | None = None
    if session.auth_level == LEVEL_MFA_ENROLL:
        roles = await load_roles(db, user.id)
        await sessions.revoke(db, session.id, "mfa_rotation")
        token, row = await sessions.create_session(
            db,
            user_id=user.id,
            auth_level=LEVEL_FULL,
            is_admin=ROLE_ADMIN in roles,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
        )
        row.mfa_verified_at = _now()
        result = LoginResult(token=token, session=row, state="ok")
    await db.commit()
    return codes, result


# ----------------------------------------------------------------------------------------------- WebAuthn
async def webauthn_register_options(db: AsyncSession, *, session: AuthSession, user: User) -> dict[str, Any]:
    await ratelimit.hit(f"wa:user:{user.id}", limit=10, window_seconds=300)
    alias = (await db.execute(select(Profile.alias).where(Profile.user_id == user.id))).scalar() or user.email
    return await webauthn_service.registration_options(
        db, user_id=user.id, email=user.email, alias=str(alias), session_id=session.id
    )


async def webauthn_register_finish(
    db: AsyncSession, ctx: Ctx, *, session: AuthSession, user: User, credential: dict[str, Any], name: str
) -> tuple[list[str], LoginResult | None]:
    """Registra una llave. Si la sesión era restringida (rol que exige MFA), sube a sesión completa y rota el token."""
    uid, sid = user.id, session.id  # el rollback de un fallo expira los objetos ORM: guardar antes los identificadores
    await ratelimit.hit(f"wa:user:{uid}", limit=10, window_seconds=300)
    try:
        row = await webauthn_service.finish_registration(
            db, user_id=uid, session_id=sid, credential=credential, name=name.strip()
        )
    except AppError as exc:
        await _audit(db, ctx, "auth.webauthn_register_failed", user_id=uid, data={"reason": exc.code})
        await db.commit()
        raise
    codes = await mfa.issue_recovery_codes_if_missing(db, user.id)
    await _audit(db, ctx, "auth.webauthn_registered", user_id=user.id, data={"credential": str(row.id)})
    result: LoginResult | None = None
    if session.auth_level == LEVEL_MFA_ENROLL:
        roles = await load_roles(db, user.id)
        await sessions.revoke(db, session.id, "mfa_rotation")
        token, new = await sessions.create_session(
            db,
            user_id=user.id,
            auth_level=LEVEL_FULL,
            is_admin=ROLE_ADMIN in roles,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
        )
        new.mfa_verified_at = _now()
        result = LoginResult(token=token, session=new, state="ok")
    await db.commit()
    return codes, result


async def webauthn_auth_options(db: AsyncSession, *, session: AuthSession, user: User) -> dict[str, Any]:
    await ratelimit.hit(f"wa:user:{user.id}", limit=10, window_seconds=300)
    return await webauthn_service.authentication_options(db, user_id=user.id, session_id=session.id)


async def webauthn_auth_finish(
    db: AsyncSession, ctx: Ctx, *, session: AuthSession, user: User, credential: dict[str, Any]
) -> LoginResult | None:
    """Segundo factor con WebAuthn. Sesión pendiente → sube a completa (rota el token). Sesión completa → step-up."""
    await ratelimit.hit(f"mfa:user:{user.id}", limit=8, window_seconds=300)
    try:
        row = await webauthn_service.finish_authentication(
            db, user_id=user.id, session_id=session.id, credential=credential
        )
    except AppError as exc:
        await _audit(db, ctx, "auth.webauthn_failed", user_id=user.id, data={"reason": exc.code})
        await db.commit()
        raise
    method = {"method": "webauthn", "credential": str(row.id)}
    if session.auth_level == LEVEL_MFA_PENDING:
        roles = await load_roles(db, user.id)
        await sessions.revoke(db, session.id, "mfa_rotation")
        token, new = await sessions.create_session(
            db,
            user_id=user.id,
            auth_level=LEVEL_FULL,
            is_admin=ROLE_ADMIN in roles,
            ip=ctx.ip,
            user_agent=ctx.user_agent,
        )
        new.mfa_verified_at = _now()
        await _audit(db, ctx, "auth.mfa_verified", user_id=user.id, data=method)
        await db.commit()
        return LoginResult(token=token, session=new, state="ok")
    await db.execute(update(AuthSession).where(AuthSession.id == session.id).values(mfa_verified_at=_now()))
    await _audit(db, ctx, "auth.mfa_step_up", user_id=user.id, data=method)
    await db.commit()
    return None


async def webauthn_revoke(db: AsyncSession, ctx: Ctx, *, user: User, roles: set[str], credential_pk: uuid.UUID) -> None:
    """Revoca una llave propia. A quien el rol obliga a tener MFA no se le puede quitar su ÚLTIMO factor."""
    if requires_mfa(roles):
        remaining = await mfa.webauthn_count(db, user.id) - 1
        if remaining < 1 and not await mfa.totp_enrolled(db, user.id):
            raise AppError(409, "last_factor", "No puedes quitar tu último método de verificación en dos pasos.")
    if not await webauthn_service.revoke(db, user_id=user.id, credential_pk=credential_pk):
        raise AppError(404, "not_found", "Recurso no encontrado.")
    await _audit(db, ctx, "auth.webauthn_revoked", user_id=user.id, data={"credential": str(credential_pk)})
    await db.commit()


# ----------------------------------------------------------------------------------------------- recuperación
async def forgot_password(db: AsyncSession, ctx: Ctx, *, email_raw: str) -> None:
    email = normalize_email(email_raw)
    await ratelimit.hit(f"forgot:ip:{ctx.rl_ip}", limit=10, window_seconds=3600)
    await ratelimit.hit(f"forgot:mail:{ratelimit.key_part(email)}", limit=3, window_seconds=3600)
    user = await _get_user_by_email(db, email)
    if user is not None and user.status == "active":
        token = await _issue_email_token(db, user.id, "reset_password", get_settings().reset_token_ttl_seconds)
        await _audit(db, ctx, "auth.reset_requested", user_id=user.id)
        await db.commit()
        subject, body = mailer.reset_mail(f"{get_settings().public_origin}/restablecer#token={token}")
        await mailer.send_mail(email, subject, body)


async def reset_password(db: AsyncSession, ctx: Ctx, *, token: str, new_password: str) -> None:
    await ratelimit.hit(f"reset:ip:{ctx.rl_ip}", limit=10, window_seconds=900)
    # Se valida la política ANTES de consumir el token: una contraseña débil no quema el enlace.
    row = (
        await db.execute(
            select(EmailToken).where(
                EmailToken.token_hash == token_hash(token),
                EmailToken.purpose == "reset_password",
                EmailToken.used_at.is_(None),
                EmailToken.expires_at > _now(),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise AppError(400, "invalid_token", "El enlace no es válido o ya caducó.")
    user = (await db.execute(select(User).where(User.id == row.user_id))).scalar_one()
    alias = (await db.execute(select(Profile.alias).where(Profile.user_id == user.id))).scalar()
    passwords.enforce_policy(new_password, email=user.email, alias=alias)
    pw_hash = await passwords.hash_password(new_password)
    user_id = await _consume_token(db, token, "reset_password")
    await db.execute(
        update(User)
        .where(User.id == user_id)
        .values(password_hash=pw_hash, password_changed_at=_now(), failed_login_count=0, locked_until=None)
    )
    revoked = await sessions.revoke_all_for_user(db, user_id, reason="password_reset")
    await _audit(db, ctx, "auth.password_reset", user_id=user_id, data={"sessions_revoked": revoked})
    await db.commit()
    subject, body = mailer.password_changed_mail()
    await mailer.send_mail(user.email, subject, body)


async def change_password(
    db: AsyncSession, ctx: Ctx, *, session: AuthSession, user: User, current: str, new: str
) -> int:
    await ratelimit.hit(f"chpw:user:{user.id}", limit=5, window_seconds=900)
    if not await passwords.verify_password(user.password_hash, current):
        await _audit(db, ctx, "auth.password_change_failed", user_id=user.id)
        await db.commit()
        raise AppError(401, "invalid_credentials", "La contraseña actual no es correcta.")
    alias = (await db.execute(select(Profile.alias).where(Profile.user_id == user.id))).scalar()
    passwords.enforce_policy(new, email=user.email, alias=alias)
    pw_hash = await passwords.hash_password(new)
    await db.execute(update(User).where(User.id == user.id).values(password_hash=pw_hash, password_changed_at=_now()))
    revoked = await sessions.revoke_all_for_user(db, user.id, reason="password_changed", except_id=session.id)
    await _audit(db, ctx, "auth.password_changed", user_id=user.id, data={"sessions_revoked": revoked})
    await db.commit()
    subject, body = mailer.password_changed_mail()
    await mailer.send_mail(user.email, subject, body)
    return revoked


# ----------------------------------------------------------------------------------------------- perfil y sesiones
async def update_profile(
    db: AsyncSession, ctx: Ctx, *, user: User, alias: str | None, avatar_key: str | None
) -> Profile:
    profile = (await db.execute(select(Profile).where(Profile.user_id == user.id))).scalar_one()
    changes: dict[str, str] = {}
    if alias is not None and alias != profile.alias:
        await ratelimit.hit(f"alias:user:{user.id}", limit=3, window_seconds=86400)
        new_alias = validate_alias(alias)
        taken = (
            await db.execute(select(Profile.user_id).where(Profile.alias == new_alias, Profile.user_id != user.id))
        ).first()
        if taken:
            raise AppError(409, "alias_taken", "Ese alias ya está en uso.")
        profile.alias = new_alias
        changes["alias"] = "changed"
    if avatar_key is not None and avatar_key != profile.avatar_key:
        if avatar_key not in AVATARS:
            raise AppError(422, "invalid_avatar", "Avatar no disponible.")
        profile.avatar_key = avatar_key
        changes["avatar"] = "changed"
    if changes:
        try:
            await _audit(db, ctx, "profile.updated", user_id=user.id, data=changes)
            await db.commit()
        except IntegrityError as exc:
            await db.rollback()
            raise AppError(409, "alias_taken", "Ese alias ya está en uso.") from exc
    return profile


async def revoke_own_session(db: AsyncSession, ctx: Ctx, *, user: User, session_id: uuid.UUID) -> None:
    """Solo se pueden cerrar las sesiones PROPIAS. Una sesión ajena responde igual que una inexistente (BOLA)."""
    row = (
        await db.execute(select(AuthSession).where(AuthSession.id == session_id, AuthSession.user_id == user.id))
    ).scalar_one_or_none()
    if row is None or row.revoked_at is not None:
        raise AppError(404, "not_found", "Recurso no encontrado.")
    await sessions.revoke(db, row.id, "user_revoked")
    await _audit(db, ctx, "session.revoked", user_id=user.id, data={"session": str(row.id)})
    await db.commit()


async def revoke_other_sessions(db: AsyncSession, ctx: Ctx, *, user: User, current: AuthSession) -> int:
    n = await sessions.revoke_all_for_user(db, user.id, reason="user_revoked_others", except_id=current.id)
    await _audit(db, ctx, "session.revoked_others", user_id=user.id, data={"count": n})
    await db.commit()
    return n
