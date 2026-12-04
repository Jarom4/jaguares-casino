"""R1 · Firmas de las operaciones administrativas. Módulo PURO (sin base de datos).

Cada administrador tiene un par de claves Ed25519. La PRIVADA la guarda él, cifrada con su frase de paso, y nunca llega
al backend. Se firma la huella SHA-256 de EXACTAMENTE lo que se revisa, con el propósito ('request' | 'approval') dentro
del mensaje: la firma de una solicitud no sirve como aprobación ni para otra solicitud.
"""

import hashlib
import json
import uuid

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    PrivateFormat,
    PublicFormat,
    load_pem_private_key,
)

PURPOSES = ("request", "approval")
MIN_PASSPHRASE = 12


def payload_hash(
    request_id: uuid.UUID, kind: str, target_user: uuid.UUID, amount: int, target_tx: uuid.UUID | None, reason: str,
    requested_by: uuid.UUID,
) -> bytes:  # fmt: skip
    """Huella de EXACTAMENTE lo que revisa cada persona que firma."""
    data = {
        "id": str(request_id), "kind": kind, "target_user": str(target_user), "amount": amount,
        "target_tx": str(target_tx) if target_tx else None, "reason": reason, "requested_by": str(requested_by),
    }  # fmt: skip
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()).digest()


def message(purpose: str, digest: bytes) -> bytes:
    if purpose not in PURPOSES or len(digest) != 32:
        raise ValueError("proposito o huella no validos")
    return b"vogel-admin-v1|" + purpose.encode("ascii") + b"|" + digest.hex().encode("ascii")


def public_bytes(key: Ed25519PrivateKey) -> bytes:
    return key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)


def is_valid(public_key: bytes, signature: bytes, data: bytes) -> bool:
    try:
        Ed25519PublicKey.from_public_bytes(public_key).verify(signature, data)
    except (InvalidSignature, ValueError):
        return False
    return True


def new_private_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


def to_pem(key: Ed25519PrivateKey, passphrase: str) -> bytes:
    if len(passphrase) < MIN_PASSPHRASE:
        raise ValueError(f"la frase de paso necesita al menos {MIN_PASSPHRASE} caracteres")
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, BestAvailableEncryption(passphrase.encode("utf-8")))


def from_pem(pem: bytes, passphrase: str) -> Ed25519PrivateKey:
    key = load_pem_private_key(pem, password=passphrase.encode("utf-8"))
    if not isinstance(key, Ed25519PrivateKey):
        raise ValueError("la clave no es Ed25519")
    return key
