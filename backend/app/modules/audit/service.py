"""Auditoría encadenada por flujo.

Cada evento guarda el hash del anterior DE SU FLUJO (no hay una cadena global que serialice todo el sistema).
Un punto de control periódico firma los extremos de todas las cadenas. La inmutabilidad se refuerza en la base de
datos: el rol de la aplicación solo tiene INSERT/SELECT y un disparador impide UPDATE/DELETE/TRUNCATE.
Los datos del evento NUNCA incluyen contraseñas, tokens ni códigos.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.audit.models import AuditCheckpoint, AuditLog

GENESIS = b"\x00" * 32
_FORBIDDEN_KEYS = ("password", "token", "secret", "code", "hash", "cookie")


def _clean(data: dict[str, Any] | None) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in (data or {}).items():
        if any(bad in k.lower() for bad in _FORBIDDEN_KEYS):
            raise ValueError(f"campo prohibido en auditoria: {k}")
        out[k] = v
    return out


def _canonical(payload: dict[str, Any]) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def _entry_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "stream_id": row["stream_id"],
        "stream_seq": row["stream_seq"],
        "ts": row["ts"],
        "actor_type": row["actor_type"],
        "actor_id": row["actor_id"],
        "action": row["action"],
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "ip": row["ip"],
        "request_id": row["request_id"],
        "data": row["data"],
    }


def compute_hash(prev_hash: bytes, row: dict[str, Any]) -> bytes:
    return hashlib.sha256(prev_hash + _canonical(_entry_payload(row))).digest()


def _ts_iso(ts: datetime) -> str:
    return ts.astimezone(UTC).isoformat(timespec="microseconds")


async def append(
    db: AsyncSession,
    *,
    stream_id: str,
    actor_type: str,
    action: str,
    actor_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    ip: str | None = None,
    request_id: str | None = None,
    data: dict[str, Any] | None = None,
) -> None:
    """Añade un evento al flujo. Debe llamarse dentro de la misma transacción que la acción auditada."""
    # Bloqueo por flujo (se libera al terminar la transacción): garantiza una secuencia sin huecos ni duplicados.
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:s, 0))"), {"s": stream_id})
    last = (
        await db.execute(
            select(AuditLog.stream_seq, AuditLog.hash)
            .where(AuditLog.stream_id == stream_id)
            .order_by(AuditLog.stream_seq.desc())
            .limit(1)
        )
    ).first()
    seq = (last[0] + 1) if last else 1
    prev = last[1] if last else GENESIS
    now = datetime.now(UTC)
    row = {
        "stream_id": stream_id,
        "stream_seq": seq,
        "ts": _ts_iso(now),
        "actor_type": actor_type,
        "actor_id": actor_id,
        "action": action,
        "entity_type": entity_type,
        "entity_id": entity_id,
        "ip": ip,
        "request_id": request_id,
        "data": _clean(data),
    }
    db.add(
        AuditLog(
            ts=now,
            prev_hash=prev,
            hash=compute_hash(prev, row),
            **{k: v for k, v in row.items() if k != "ts"},
        )
    )
    await db.flush()


@dataclass
class StreamResult:
    stream_id: str
    ok: bool
    events: int
    first_bad_seq: int | None = None
    reason: str | None = None


async def verify_stream(db: AsyncSession, stream_id: str) -> StreamResult:
    rows = (
        (await db.execute(select(AuditLog).where(AuditLog.stream_id == stream_id).order_by(AuditLog.stream_seq)))
        .scalars()
        .all()
    )
    prev = GENESIS
    expected_seq = 1
    for r in rows:
        if r.stream_seq != expected_seq:
            return StreamResult(stream_id, False, len(rows), r.stream_seq, "hueco en la secuencia")
        if r.prev_hash != prev:
            return StreamResult(stream_id, False, len(rows), r.stream_seq, "enlace roto")
        row = {
            "stream_id": r.stream_id,
            "stream_seq": r.stream_seq,
            "ts": _ts_iso(r.ts),
            "actor_type": r.actor_type,
            "actor_id": r.actor_id,
            "action": r.action,
            "entity_type": r.entity_type,
            "entity_id": r.entity_id,
            "ip": r.ip,
            "request_id": r.request_id,
            "data": r.data,
        }
        if compute_hash(prev, row) != r.hash:
            return StreamResult(stream_id, False, len(rows), r.stream_seq, "contenido alterado")
        prev = r.hash
        expected_seq += 1
    return StreamResult(stream_id, True, len(rows))


async def verify_all(db: AsyncSession) -> list[StreamResult]:
    streams = (await db.execute(select(AuditLog.stream_id).distinct())).scalars().all()
    return [await verify_stream(db, s) for s in sorted(streams)]


async def create_checkpoint(db: AsyncSession) -> AuditCheckpoint:
    """Firma los extremos de todas las cadenas encadenándolos con el punto de control anterior."""
    await db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended('audit-checkpoint', 0))"))
    heads_rows = (
        await db.execute(
            text(
                "SELECT DISTINCT ON (stream_id) stream_id, stream_seq, encode(hash, 'hex') "
                "FROM audit_log ORDER BY stream_id, stream_seq DESC"
            )
        )
    ).all()
    heads = {r[0]: {"seq": r[1], "hash": r[2]} for r in heads_rows}
    last = (await db.execute(select(AuditCheckpoint.hash).order_by(AuditCheckpoint.id.desc()).limit(1))).scalar()
    prev = last or GENESIS
    cp = AuditCheckpoint(heads=heads, prev_hash=prev, hash=hashlib.sha256(prev + _canonical(heads)).digest())
    db.add(cp)
    await db.flush()
    return cp


async def verify_checkpoints(db: AsyncSession) -> tuple[bool, str | None]:
    cps = (await db.execute(select(AuditCheckpoint).order_by(AuditCheckpoint.id))).scalars().all()
    prev = GENESIS
    for cp in cps:
        if cp.prev_hash != prev or hashlib.sha256(prev + _canonical(cp.heads)).digest() != cp.hash:
            return False, f"punto de control {cp.id} alterado"
        for stream, head in cp.heads.items():
            row = (
                await db.execute(
                    select(AuditLog.hash).where(AuditLog.stream_id == stream, AuditLog.stream_seq == head["seq"])
                )
            ).scalar()
            if row is None or row.hex() != head["hash"]:
                return False, f"flujo {stream} no coincide con el punto de control {cp.id}"
        prev = cp.hash
    return True, None
