"""R1 · Anclas: fotografías FIRMADAS del ledger y la auditoría, guardadas como archivos FUERA de la base de datos.

Las huellas del ledger y de la auditoría no llevan clave: quien pueda escribir en la base podría reescribir una cadena
entera y volver a calcularlas. Un ancla se firma con una clave que ni la aplicación ni la base tienen. Después, cualquier
movimiento anterior reescrito o borrado deja de coincidir.

Alcance honesto: protege lo que existía al crear la ÚLTIMA ancla. Lo ocurrido después queda cubierto por la siguiente.
Si se borran las anclas más recientes no se nota desde aquí: hay que copiarlas a otro sitio.
"""

import hashlib
import json
import re
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.integrity import signatures

VERSION = 1
_NAME = re.compile(r"^anchor-(\d{6})\.json$")

_HEADS = {
    "ledger": (
        "SELECT DISTINCT ON (stream_id) stream_id::text, stream_seq, encode(hash,'hex') FROM ledger_transactions "
        "ORDER BY stream_id, stream_seq DESC"
    ),
    "audit": (
        "SELECT DISTINCT ON (stream_id) stream_id, stream_seq, encode(hash,'hex') FROM audit_log "
        "ORDER BY stream_id, stream_seq DESC"
    ),
}
_ROWS = {
    "ledger": "SELECT stream_id::text, stream_seq, encode(hash,'hex') FROM ledger_transactions",
    "audit": "SELECT stream_id, stream_seq, encode(hash,'hex') FROM audit_log",
}
_SETS = {
    "keys": "SELECT concat_ws('|', id, user_id, encode(public_key,'hex')) FROM admin_signing_keys",
    "signatures": "SELECT concat_ws('|', request_id, purpose, signer, key_id, encode(signature,'hex')) FROM admin_signatures",
    "legacy": "SELECT tx_id::text FROM integrity_legacy_tx",
    "limits": "SELECT concat_ws('|', game_id, max_bet, max_wagered_factor, coalesce(max_return_x100, -1)) FROM game_payout_limits",
}
_FROZEN = ("legacy", "limits")  # no pueden cambiar entre un ancla y la base


def _canonical(data: Any) -> bytes:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


async def snapshot(db: AsyncSession) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, sql in _HEADS.items():
        out[name] = {r[0]: [r[1], r[2]] for r in (await db.execute(text(sql))).all()}
    for name, sql in _SETS.items():
        out[name] = sorted(r[0] for r in (await db.execute(text(sql))).all())
    return out


def anchor_files(folder: Path) -> list[Path]:
    return sorted((p for p in folder.glob("anchor-*.json") if _NAME.match(p.name)), key=lambda p: p.name)


def write_anchor(folder: Path, body: dict[str, Any], key: Ed25519PrivateKey, created_at: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    existing = anchor_files(folder)
    number = int(_NAME.match(existing[-1].name).group(1)) + 1 if existing else 1  # type: ignore[union-attr]
    previous = hashlib.sha256(existing[-1].read_bytes()).hexdigest() if existing else ""
    full = {**body, "version": VERSION, "number": number, "previous": previous, "created_at": created_at}
    document = {"body": full, "signature": key.sign(_canonical(full)).hex()}
    path = folder / f"anchor-{number:06d}.json"
    with path.open("xb") as handle:  # nunca sobrescribe un ancla
        handle.write(_canonical(document))
    return path


async def verify_anchors(db: AsyncSession, folder: Path, public_key: bytes) -> list[str]:
    """Problemas encontrados (lista vacía = todo lo anclado sigue intacto)."""
    files = anchor_files(folder)
    if not files:
        return ["no hay ninguna ancla: no se puede comprobar que el historial no se haya reescrito"]
    problems: list[str] = []
    rows = {name: {(r[0], r[1]): r[2] for r in (await db.execute(text(sql))).all()} for name, sql in _ROWS.items()}
    now = await snapshot(db)
    previous = ""
    for expected, path in enumerate(files, start=1):
        raw = path.read_bytes()
        try:
            document = json.loads(raw)
            body, signature = document["body"], bytes.fromhex(document["signature"])
        except (ValueError, KeyError, TypeError):
            problems.append(f"{path.name}: archivo ilegible o alterado")
            previous = hashlib.sha256(raw).hexdigest()
            continue
        if not signatures.is_valid(public_key, signature, _canonical(body)):
            problems.append(f"{path.name}: la firma del ancla NO es auténtica")
            previous = hashlib.sha256(raw).hexdigest()
            continue
        if body.get("number") != expected or body.get("previous") != previous:
            problems.append(f"{path.name}: la secuencia de anclas está rota (falta o sobra alguna)")
        previous = hashlib.sha256(raw).hexdigest()
        for name in _ROWS:
            for stream, (seq, digest) in body[name].items():
                found = rows[name].get((stream, seq))
                if found is None:
                    problems.append(f"{path.name}: {name} {stream}#{seq} fue BORRADO")
                elif found != digest:
                    problems.append(f"{path.name}: {name} {stream}#{seq} fue REESCRITO")
        for name in _SETS:
            anchored, current = set(body[name]), set(now[name])
            if anchored - current:
                problems.append(f"{path.name}: faltan o cambiaron elementos de «{name}»")
            if name in _FROZEN and current - anchored:
                problems.append(f"{path.name}: se añadieron elementos a «{name}»")
    return problems
