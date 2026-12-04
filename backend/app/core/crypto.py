"""Primitivas criptográficas pequeñas: tokens opacos, HMAC y cifrado autenticado (AES-256-GCM)."""

import hashlib
import hmac
import os
import secrets
from functools import lru_cache

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import get_settings, read_secret


def new_token(nbytes: int = 32) -> str:
    """Token opaco aleatorio de 256 bits, apto para URL (RNG criptográfico del sistema)."""
    return secrets.token_urlsafe(nbytes)


def token_hash(token: str) -> bytes:
    """Solo el SHA-256 del token se guarda en la base de datos (los tokens son de alta entropía)."""
    return hashlib.sha256(token.encode("utf-8")).digest()


@lru_cache
def _secret_key() -> bytes:
    return bytes.fromhex(read_secret(get_settings().app_secret_key_file))


@lru_cache
def _enc_key() -> bytes:
    return bytes.fromhex(read_secret(get_settings().app_encryption_key_file))


def hmac_sha256(data: str, *, purpose: str) -> str:
    """HMAC con separación de usos: la misma clave nunca firma dos propósitos sin etiqueta."""
    return hmac.new(_secret_key(), f"{purpose}:{data}".encode(), hashlib.sha256).hexdigest()


def constant_time_equals(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode("utf-8"), b.encode("utf-8"))


def encrypt(plaintext: bytes, *, aad: bytes) -> bytes:
    nonce = os.urandom(12)
    return nonce + AESGCM(_enc_key()).encrypt(nonce, plaintext, aad)


def decrypt(blob: bytes, *, aad: bytes) -> bytes:
    return AESGCM(_enc_key()).decrypt(blob[:12], blob[12:], aad)
