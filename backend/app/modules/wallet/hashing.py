"""Huella de solicitud y cadena de hashes del ledger (una cadena POR MONEDERO, como la auditoría).

El hash de cada transacción cubre el hash anterior, la cabecera y todas sus entradas ordenadas. La forma canónica es
JSON con claves ordenadas, igual que la auditoría de H1.
"""

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

GENESIS = b"\x00" * 32


def canonical(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def iso(ts: datetime) -> str:
    return ts.astimezone(UTC).isoformat(timespec="microseconds")


def request_fingerprint(
    *,
    user_id: uuid.UUID,
    tx_type: str,
    postings: list[tuple[str, int]],
    reservation_id: uuid.UUID | None,
    reverses_tx_id: uuid.UUID | None,
    params: dict[str, Any] | None = None,
) -> bytes:
    """SHA-256 de la operación SOLICITADA (no incluye hora ni identificadores generados)."""
    return hashlib.sha256(
        canonical(
            {
                "user": str(user_id),
                "type": tx_type,
                "postings": [[a, n] for a, n in postings],
                "reservation": str(reservation_id) if reservation_id else None,
                "reverses": str(reverses_tx_id) if reverses_tx_id else None,
                "params": params,
            }
        )
    ).digest()


def header_payload(
    *,
    tx_id: uuid.UUID,
    stream_id: uuid.UUID,
    stream_seq: int,
    tx_type: str,
    idempotency_key: str,
    fingerprint: bytes,
    reservation_id: uuid.UUID | None,
    reverses_tx_id: uuid.UUID | None,
    actor_type: str,
    actor_id: str | None,
    after: tuple[int, int, int],
    created_at: datetime,
    result: dict[str, Any],
    entries: list[tuple[int, uuid.UUID, int]],
) -> dict[str, Any]:
    return {
        "id": str(tx_id),
        "stream_id": str(stream_id),
        "stream_seq": stream_seq,
        "type": tx_type,
        "idempotency_key": idempotency_key,
        "fingerprint": fingerprint.hex(),
        "reservation_id": str(reservation_id) if reservation_id else None,
        "reverses_tx_id": str(reverses_tx_id) if reverses_tx_id else None,
        "actor_type": actor_type,
        "actor_id": actor_id,
        "after": {"available": after[0], "reserved": after[1], "surplus": after[2]},
        "created_at": iso(created_at),
        "result": result,
        "entries": [{"seq": s, "account_id": str(a), "amount": m} for s, a, m in sorted(entries)],
    }


def tx_hash(prev_hash: bytes, payload: dict[str, Any]) -> bytes:
    return hashlib.sha256(prev_hash + canonical(payload)).digest()


def new_tx_id() -> uuid.UUID:
    """UUID v7 (ordenable por tiempo; Python 3.14)."""
    value: uuid.UUID = uuid.uuid7()  # type: ignore[attr-defined,unused-ignore]
    return value
