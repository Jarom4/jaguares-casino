"""Segundo factor TOTP (RFC 6238) y códigos de recuperación. El secreto se guarda cifrado (AES-256-GCM)."""

import secrets
import time
import uuid
from datetime import UTC, datetime

import pyotp
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.crypto import constant_time_equals, decrypt, encrypt, hmac_sha256
from app.core.errors import AppError
from app.modules.auth.models import MfaCredential, RecoveryCode, WebauthnCredential

ISSUER = "Jaguares Casino"
STEP = 30
RECOVERY_CODES = 10


def _now() -> datetime:
    return datetime.now(UTC)


def _aad(user_id: uuid.UUID) -> bytes:
    return b"totp:" + user_id.bytes


async def get_credential(db: AsyncSession, user_id: uuid.UUID) -> MfaCredential | None:
    return (
        await db.execute(select(MfaCredential).where(MfaCredential.user_id == user_id, MfaCredential.type == "totp"))
    ).scalar_one_or_none()


async def totp_enrolled(db: AsyncSession, user_id: uuid.UUID) -> bool:
    cred = await get_credential(db, user_id)
    return cred is not None and cred.confirmed_at is not None


async def webauthn_count(db: AsyncSession, user_id: uuid.UUID) -> int:
    rows = await db.execute(
        select(WebauthnCredential.id).where(
            WebauthnCredential.user_id == user_id, WebauthnCredential.revoked_at.is_(None)
        )
    )
    return len(rows.all())


async def is_enrolled(db: AsyncSession, user_id: uuid.UUID) -> bool:
    """Tiene al menos un segundo factor activo: TOTP confirmado o alguna llave WebAuthn sin revocar."""
    return await totp_enrolled(db, user_id) or await webauthn_count(db, user_id) > 0


async def issue_recovery_codes_if_missing(db: AsyncSession, user_id: uuid.UUID) -> list[str]:
    """Entrega 10 códigos de recuperación (una sola vez) SOLO si la persona no tiene ninguno sin usar.
    Al añadir un segundo método no se invalidan los códigos ya entregados."""
    if await unused_recovery_codes(db, user_id) > 0:
        return []
    codes = new_recovery_codes()
    for c in codes:
        db.add(RecoveryCode(user_id=user_id, code_hash=_code_digest(c)))
    await db.flush()
    return codes


async def begin_enrollment(db: AsyncSession, user_id: uuid.UUID, email: str) -> tuple[str, str]:
    """Genera (o regenera, si aún no se confirmó) el secreto. Devuelve (secreto base32, URI otpauth)."""
    cred = await get_credential(db, user_id)
    if cred is not None and cred.confirmed_at is not None:
        raise AppError(409, "mfa_already_enrolled", "El segundo factor ya está configurado.")
    secret = pyotp.random_base32()
    blob = encrypt(secret.encode("ascii"), aad=_aad(user_id))
    if cred is None:
        db.add(MfaCredential(user_id=user_id, type="totp", secret_enc=blob))
    else:
        cred.secret_enc = blob
        cred.last_counter = None
    await db.flush()
    uri = pyotp.TOTP(secret, interval=STEP).provisioning_uri(name=email, issuer_name=ISSUER)
    return secret, uri


async def _check_code(db: AsyncSession, cred: MfaCredential, code: str) -> bool:
    """Valida el código en la ventana ±1 paso y marca el contador usado (no se puede reutilizar un código)."""
    code = code.strip().replace(" ", "")
    if not (code.isdigit() and len(code) == 6):
        return False
    secret = decrypt(cred.secret_enc, aad=_aad(cred.user_id)).decode("ascii")
    totp = pyotp.TOTP(secret, interval=STEP)
    now_counter = int(time.time() // STEP)
    for counter in (now_counter - 1, now_counter, now_counter + 1):
        expected = totp.at(counter * STEP)
        if constant_time_equals(expected, code):
            # Actualización condicional atómica: solo avanza si el contador es mayor al último usado.
            result = await db.execute(
                update(MfaCredential)
                .where(
                    MfaCredential.id == cred.id,
                    (MfaCredential.last_counter.is_(None)) | (MfaCredential.last_counter < counter),
                )
                .values(last_counter=counter, last_used_at=_now())
            )
            if int(result.rowcount or 0) == 1:  # type: ignore[attr-defined]
                cred.last_counter = counter
                return True
            return False
    return False


def new_recovery_codes() -> list[str]:
    return [f"{secrets.token_hex(3)}-{secrets.token_hex(3)}-{secrets.token_hex(2)}" for _ in range(RECOVERY_CODES)]


def _code_digest(code: str) -> bytes:
    normalized = code.strip().lower().replace("-", "").replace(" ", "")
    return bytes.fromhex(hmac_sha256(normalized, purpose="recovery"))


async def confirm_enrollment(db: AsyncSession, user_id: uuid.UUID, code: str) -> list[str]:
    cred = await get_credential(db, user_id)
    if cred is None:
        raise AppError(409, "mfa_not_started", "Primero inicia la configuración del segundo factor.")
    if cred.confirmed_at is not None:
        raise AppError(409, "mfa_already_enrolled", "El segundo factor ya está configurado.")
    if not await _check_code(db, cred, code):
        raise AppError(422, "mfa_invalid_code", "El código no es válido.")
    cred.confirmed_at = _now()
    await db.flush()
    return await issue_recovery_codes_if_missing(db, user_id)


async def verify_second_factor(db: AsyncSession, user_id: uuid.UUID, code: str) -> str | None:
    """Devuelve 'totp' o 'recovery' si el código es válido, o None."""
    cred = await get_credential(db, user_id)
    if cred is not None and cred.confirmed_at is not None and await _check_code(db, cred, code):
        return "totp"
    # Los códigos de recuperación sirven con cualquier método (TOTP o solo WebAuthn).
    result = await db.execute(
        update(RecoveryCode)
        .where(
            RecoveryCode.user_id == user_id,
            RecoveryCode.code_hash == _code_digest(code),
            RecoveryCode.used_at.is_(None),
        )
        .values(used_at=_now())
    )
    if int(result.rowcount or 0) == 1:  # type: ignore[attr-defined]
        return "recovery"
    return None


async def unused_recovery_codes(db: AsyncSession, user_id: uuid.UUID) -> int:
    rows = await db.execute(
        select(RecoveryCode.id).where(RecoveryCode.user_id == user_id, RecoveryCode.used_at.is_(None))
    )
    return len(rows.all())
