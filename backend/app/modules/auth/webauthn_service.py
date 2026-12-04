"""WebAuthn (llaves de seguridad y passkeys) como segundo factor, con `py_webauthn`.

Garantías:
- El desafío (challenge) es aleatorio, de un solo uso (GETDEL atómico en Redis), caduca en 120 s y queda ligado a la
  SESIÓN y al USUARIO que lo pidió: no se puede reutilizar, ni usar desde otra sesión u otro usuario.
- `expected_origin` es el origen público exacto y `expected_rp_id` el host (localhost): un origen ajeno falla.
- Solo se guarda la clave PÚBLICA, el identificador de la credencial y el contador de firmas (detección de clonado).
- Una credencial solo sirve para el usuario dueño (la búsqueda filtra por `user_id`) y mientras no esté revocada.
"""

import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from redis.exceptions import RedisError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from webauthn import (
    generate_authentication_options,
    generate_registration_options,
    options_to_json,
    verify_authentication_response,
    verify_registration_response,
)
from webauthn.helpers import base64url_to_bytes, bytes_to_base64url
from webauthn.helpers.structs import (
    AuthenticatorSelectionCriteria,
    AuthenticatorTransport,
    PublicKeyCredentialDescriptor,
    ResidentKeyRequirement,
    UserVerificationRequirement,
)

from app.core.config import get_settings
from app.core.errors import AppError
from app.modules.auth.models import WebauthnCredential
from app.modules.security.redis_client import get_redis

log = logging.getLogger("vogel.webauthn")

_VALID_TRANSPORTS = {t.value for t in AuthenticatorTransport}


def _now() -> datetime:
    return datetime.now(UTC)


def _challenge_error() -> AppError:
    return AppError(400, "webauthn_challenge", "La solicitud expiró o ya se usó. Inténtalo de nuevo.")


def _invalid() -> AppError:
    return AppError(422, "webauthn_invalid", "No se pudo verificar la llave de seguridad.")


async def _put_challenge(purpose: str, session_id: uuid.UUID, challenge: bytes, user_id: uuid.UUID) -> None:
    payload = json.dumps({"c": bytes_to_base64url(challenge), "u": str(user_id)})
    try:
        await get_redis().set(f"wa:{purpose}:{session_id}", payload, ex=get_settings().webauthn_challenge_ttl_seconds)
    except RedisError as exc:
        raise AppError(503, "service_unavailable", "Servicio temporalmente no disponible.") from exc


async def _take_challenge(purpose: str, session_id: uuid.UUID, user_id: uuid.UUID) -> bytes:
    """Consume el desafío (se borra al leerlo): un segundo intento con el mismo desafío siempre falla."""
    try:
        raw = await get_redis().getdel(f"wa:{purpose}:{session_id}")
    except RedisError as exc:
        raise AppError(503, "service_unavailable", "Servicio temporalmente no disponible.") from exc
    if not raw:
        raise _challenge_error()
    data = json.loads(raw)
    if data.get("u") != str(user_id):
        raise _challenge_error()
    return base64url_to_bytes(data["c"])


async def active_credentials(db: AsyncSession, user_id: uuid.UUID) -> list[WebauthnCredential]:
    rows = await db.execute(
        select(WebauthnCredential)
        .where(WebauthnCredential.user_id == user_id, WebauthnCredential.revoked_at.is_(None))
        .order_by(WebauthnCredential.created_at)
    )
    return list(rows.scalars().all())


def _descriptor(c: WebauthnCredential) -> PublicKeyCredentialDescriptor:
    transports = [AuthenticatorTransport(t) for t in c.transports if t in _VALID_TRANSPORTS]
    return PublicKeyCredentialDescriptor(id=c.credential_id, transports=transports or None)


# ----------------------------------------------------------------------------------------------- registro
async def registration_options(
    db: AsyncSession, *, user_id: uuid.UUID, email: str, alias: str, session_id: uuid.UUID
) -> dict[str, Any]:
    s = get_settings()
    existing = await active_credentials(db, user_id)
    options = generate_registration_options(
        rp_id=s.webauthn_rp_id,
        rp_name=s.webauthn_rp_name,
        user_id=user_id.bytes,
        user_name=email,
        user_display_name=alias,
        authenticator_selection=AuthenticatorSelectionCriteria(
            resident_key=ResidentKeyRequirement.DISCOURAGED,
            user_verification=UserVerificationRequirement.PREFERRED,
        ),
        exclude_credentials=[_descriptor(c) for c in existing],
    )
    await _put_challenge("register", session_id, options.challenge, user_id)
    result: dict[str, Any] = json.loads(options_to_json(options))
    return result


async def finish_registration(
    db: AsyncSession, *, user_id: uuid.UUID, session_id: uuid.UUID, credential: dict[str, Any], name: str
) -> WebauthnCredential:
    s = get_settings()
    challenge = await _take_challenge("register", session_id, user_id)
    try:
        verified = verify_registration_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=s.webauthn_rp_id,
            expected_origin=s.public_origin,
            require_user_presence=True,
            require_user_verification=False,
        )
    except Exception as exc:  # noqa: BLE001 - cualquier fallo de verificación se rechaza (falla cerrado)
        log.warning("webauthn_registro_rechazado", extra={"event": type(exc).__name__})
        raise _invalid() from exc

    raw_transports = credential.get("response", {}).get("transports") or []
    transports = [t for t in raw_transports if isinstance(t, str) and t in _VALID_TRANSPORTS]
    row = WebauthnCredential(
        user_id=user_id,
        credential_id=verified.credential_id,
        public_key=verified.credential_public_key,
        sign_count=verified.sign_count,
        transports=transports,
        name=name,
        aaguid=str(verified.aaguid) if verified.aaguid else None,
        user_verified=bool(verified.user_verified),
        device_type=str(getattr(verified.credential_device_type, "value", verified.credential_device_type)),
        backed_up=bool(verified.credential_backed_up),
    )
    try:
        db.add(row)
        await db.flush()
    except IntegrityError as exc:  # la misma credencial ya está registrada (por este u otro usuario)
        await db.rollback()
        raise AppError(409, "webauthn_duplicate", "Esa llave ya está registrada.") from exc
    return row


# ----------------------------------------------------------------------------------------------- autenticación
async def authentication_options(db: AsyncSession, *, user_id: uuid.UUID, session_id: uuid.UUID) -> dict[str, Any]:
    s = get_settings()
    creds = await active_credentials(db, user_id)
    if not creds:
        raise AppError(409, "webauthn_no_credentials", "No tienes llaves de seguridad registradas.")
    options = generate_authentication_options(
        rp_id=s.webauthn_rp_id,
        allow_credentials=[_descriptor(c) for c in creds],
        user_verification=UserVerificationRequirement.PREFERRED,
    )
    await _put_challenge("authenticate", session_id, options.challenge, user_id)
    result: dict[str, Any] = json.loads(options_to_json(options))
    return result


async def finish_authentication(
    db: AsyncSession, *, user_id: uuid.UUID, session_id: uuid.UUID, credential: dict[str, Any]
) -> WebauthnCredential:
    s = get_settings()
    challenge = await _take_challenge("authenticate", session_id, user_id)  # se consume pase lo que pase
    try:
        cred_id = base64url_to_bytes(str(credential.get("rawId") or credential.get("id") or ""))
    except Exception as exc:  # noqa: BLE001
        raise _invalid() from exc
    row = (
        await db.execute(
            select(WebauthnCredential).where(
                WebauthnCredential.credential_id == cred_id,
                WebauthnCredential.user_id == user_id,  # una credencial ajena no sirve
                WebauthnCredential.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise _invalid()
    try:
        verified = verify_authentication_response(
            credential=credential,
            expected_challenge=challenge,
            expected_rp_id=s.webauthn_rp_id,
            expected_origin=s.public_origin,
            credential_public_key=row.public_key,
            credential_current_sign_count=row.sign_count,
            require_user_verification=False,
        )
    except Exception as exc:  # noqa: BLE001 - incluye contador de firmas que no avanza (posible clonado)
        log.warning("webauthn_autenticacion_rechazada", extra={"event": type(exc).__name__})
        raise _invalid() from exc
    # Actualización condicional: si dos solicitudes compiten, solo una avanza el contador.
    result = await db.execute(
        update(WebauthnCredential)
        .where(WebauthnCredential.id == row.id, WebauthnCredential.sign_count == row.sign_count)
        .values(sign_count=verified.new_sign_count, last_used_at=_now())
    )
    if int(result.rowcount or 0) != 1:  # type: ignore[attr-defined]
        raise _invalid()
    return row


# ----------------------------------------------------------------------------------------------- gestión
async def revoke(db: AsyncSession, *, user_id: uuid.UUID, credential_pk: uuid.UUID) -> bool:
    """Revoca una credencial PROPIA. False si no existe, es ajena o ya estaba revocada (indistinguibles)."""
    result = await db.execute(
        update(WebauthnCredential)
        .where(
            WebauthnCredential.id == credential_pk,
            WebauthnCredential.user_id == user_id,
            WebauthnCredential.revoked_at.is_(None),
        )
        .values(revoked_at=_now())
    )
    return int(result.rowcount or 0) == 1  # type: ignore[attr-defined]
