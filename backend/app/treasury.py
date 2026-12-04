"""R1 · TESORERÍA: el ÚNICO sitio que ejecuta ajustes y reversiones, y el que crea las anclas de integridad.

Se ejecuta aparte de la aplicación (`docker compose --profile tools run --rm treasury ...`), con el rol de base de datos
`vc_treasurer`, cuya contraseña el backend no recibe. La aplicación web NO importa este módulo (lo exige import-linter).

  keygen          Crea un par de claves Ed25519 (de un administrador o del ancla), cifrado con tu frase de paso.
  sign            Revisas una solicitud y la firmas. Con las dos firmas (solicitante y otro administrador) se ejecuta.
  anchor          Verifica el ledger y la auditoría y, si están bien, guarda un ancla firmada fuera de la base.
  verify-anchors  Comprueba que nada de lo anclado haya sido reescrito o borrado.

La frase de paso se pide por teclado (o `VC_KEY_PASSPHRASE` en automatizaciones de PRUEBA); nunca se imprime.
"""

import argparse
import asyncio
import getpass
import os
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.integrity import anchors, signatures
from app.modules.wallet import ledger
from app.modules.wallet.errors import (
    BusinessRejection,
    CapExceeded,
    InsufficientFunds,
    LedgerRejected,
    NotEligible,
)
from app.modules.wallet.ledger import LedgerRequest, Posting
from app.modules.wallet.verify import verify_ledger

_BUSINESS = (InsufficientFunds, CapExceeded, NotEligible, LedgerRejected, BusinessRejection)


_REQUEST = text("SELECT * FROM admin_requests WHERE id = :i")
_LOCKED_REQUEST = text("SELECT * FROM admin_requests WHERE id = :i FOR UPDATE")


class TreasuryError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"{code}: {message}")
        self.code = code


async def _request(db: AsyncSession, rid: uuid.UUID, *, lock: bool = False) -> Any:
    query = _LOCKED_REQUEST if lock else _REQUEST
    row = (await db.execute(query, {"i": rid})).first()
    if row is None:
        raise TreasuryError("not_found", "la solicitud no existe")
    return row


def _digest_of(row: Any) -> bytes:
    digest = signatures.payload_hash(
        row.id, row.kind, row.target_user, row.amount, row.target_tx, row.reason, row.requested_by
    )
    if digest != bytes(row.payload_hash):
        raise TreasuryError("payload_mismatch", "los datos de la solicitud no coinciden con su huella")
    return digest


async def describe(maker: async_sessionmaker[AsyncSession], rid: uuid.UUID) -> dict[str, Any]:
    """Lo que ve quien va a firmar, leído directamente de la base (no de lo que muestre la web)."""
    async with maker() as db:
        row = await _request(db, rid)
        digest = _digest_of(row)
        people = {}
        for label, uid in (("destinatario", row.target_user), ("solicitante", row.requested_by)):
            found = (
                await db.execute(
                    text(
                        "SELECT u.email, p.alias FROM users u LEFT JOIN profiles p ON p.user_id = u.id WHERE u.id = :u"
                    ),
                    {"u": uid},
                )
            ).first()
            people[label] = f"{found[1] or '-'} <{found[0]}> ({uid})" if found else str(uid)
        signed = [
            r[0]
            for r in (
                await db.execute(text("SELECT purpose FROM admin_signatures WHERE request_id = :i"), {"i": rid})
            ).all()
        ]
    return {
        "id": str(rid), "tipo": row.kind, "importe": row.amount, "movimiento_a_revertir": str(row.target_tx or "-"),
        "motivo": row.reason, "estado": row.status, "huella": digest.hex(), "firmas": sorted(signed), **people,
    }  # fmt: skip


async def _signer_of(db: AsyncSession, public_key: bytes) -> tuple[uuid.UUID, uuid.UUID]:
    row = (
        await db.execute(
            text("SELECT id, user_id FROM admin_signing_keys WHERE public_key = :k AND revoked_at IS NULL"),
            {"k": public_key},
        )
    ).first()
    if row is None:
        raise TreasuryError("unknown_key", "esa clave no está registrada o fue revocada")
    if not (await db.execute(text("SELECT is_active_admin(:u)"), {"u": row[1]})).scalar_one():
        raise TreasuryError("not_admin", "el dueño de la clave no es un administrador activo")
    return row[0], row[1]


async def _verify_stored(db: AsyncSession, rid: uuid.UUID, digest: bytes, purpose: str, person: uuid.UUID) -> None:
    row = (
        await db.execute(
            text(
                "SELECT s.signature, k.public_key, k.user_id, k.revoked_at FROM admin_signatures s "
                "JOIN admin_signing_keys k ON k.id = s.key_id WHERE s.request_id = :i AND s.purpose = :p"
            ),
            {"i": rid, "p": purpose},
        )
    ).first()
    if (
        row is None
        or row.user_id != person
        or row.revoked_at is not None
        or not signatures.is_valid(bytes(row.public_key), bytes(row.signature), signatures.message(purpose, digest))
    ):
        raise TreasuryError("bad_signature", f"la firma de {purpose} no es auténtica")


async def _execute(db: AsyncSession, row: Any, approver: uuid.UUID, digest: bytes) -> uuid.UUID:
    await _verify_stored(db, row.id, digest, "request", row.requested_by)
    await _verify_stored(db, row.id, digest, "approval", approver)
    for person in (row.requested_by, approver):
        if not (await db.execute(text("SELECT is_active_admin(:u)"), {"u": person})).scalar_one():
            raise TreasuryError("not_admin", "quien firmó ya no es administrador activo")
    if row.kind == "adjust":
        result = await ledger.post(
            db,
            LedgerRequest(
                user_id=row.target_user, type="admin_adjust", idempotency_key=f"admreq:{row.id}",
                postings=(Posting("issuance", -row.amount), Posting("player_available", row.amount)),
                actor_type="admin", actor_id=str(approver), note=row.reason,
            ),
        )  # fmt: skip
    else:
        result = await ledger.reverse(
            db, user_id=row.target_user, tx_id=row.target_tx, idempotency_key=f"admreq:{row.id}",
            actor_type="admin", actor_id=str(approver), reason=row.reason,
        )  # fmt: skip
    await db.execute(
        text(
            "UPDATE admin_requests SET status = 'executed', decided_by = :a, decided_at = clock_timestamp(), "
            "executed_tx_id = :tx WHERE id = :i"
        ),
        {"a": approver, "tx": result.tx_id, "i": row.id},
    )
    await audit.append(
        db, stream_id="admin", actor_type="admin", actor_id=str(approver), action="admin.adjustment_executed",
        entity_type="admin_request", entity_id=str(row.id),
        data={"reviewed_digest": digest.hex(), "tx_id": str(result.tx_id), "requested_by": str(row.requested_by),
              "available_after": result.available, "signed": True},
    )  # fmt: skip
    return result.tx_id


async def sign(
    maker: async_sessionmaker[AsyncSession],
    rid: uuid.UUID,
    key: Ed25519PrivateKey,
    *,
    reviewed_hash: str | None = None,
) -> str:
    """Firma la solicitud con `key`. Devuelve 'signed' (falta la otra persona), 'executed' o 'already_executed'.
    Si la billetera no permite el movimiento, la solicitud queda 'failed' y se lanza TreasuryError."""
    public = signatures.public_bytes(key)
    try:
        async with maker() as db:
            target = (await _request(db, rid)).target_user
            await ledger.lock_wallet(db, target)  # mismo orden de bloqueo que el resto de la billetera
            row = await _request(db, rid, lock=True)
            digest = _digest_of(row)
            if reviewed_hash is not None and reviewed_hash.lower() != digest.hex():
                raise TreasuryError("payload_mismatch", "lo que revisaste no coincide con la solicitud")
            key_id, signer = await _signer_of(db, public)
            purpose = "request" if signer == row.requested_by else "approval"
            if purpose == "approval" and signer == row.target_user:
                raise TreasuryError("own_account", "no puedes aprobar un ajuste sobre tu propia cuenta")
            if row.status != "pending":
                if row.status == "executed" and signer in (row.requested_by, row.decided_by):
                    return "already_executed"
                raise TreasuryError("already_decided", "la solicitud ya está cerrada")
            existing = (
                await db.execute(
                    text("SELECT signer FROM admin_signatures WHERE request_id = :i AND purpose = :p"),
                    {"i": rid, "p": purpose},
                )
            ).first()
            if existing is None:
                await db.execute(
                    text(
                        "INSERT INTO admin_signatures (request_id, purpose, signer, key_id, signature) "
                        "VALUES (:i, :p, :s, :k, :sig)"
                    ),
                    {"i": rid, "p": purpose, "s": signer, "k": key_id,
                     "sig": key.sign(signatures.message(purpose, digest))},
                )  # fmt: skip
                await audit.append(
                    db, stream_id="admin", actor_type="admin", actor_id=str(signer),
                    action="admin.adjustment_signed", entity_type="admin_request", entity_id=str(rid),
                    data={"purpose": purpose, "reviewed_digest": digest.hex()},
                )  # fmt: skip
            elif existing[0] != signer:
                raise TreasuryError("already_signed", "esa solicitud ya tiene la firma de otra persona para ese papel")
            present = {
                r.purpose: r.signer
                for r in (
                    await db.execute(
                        text("SELECT purpose, signer FROM admin_signatures WHERE request_id = :i"), {"i": rid}
                    )
                ).all()
            }
            if "request" not in present or "approval" not in present:
                await db.commit()
                return "signed"
            await _execute(db, row, present["approval"], digest)
            await db.commit()
            return "executed"
    except _BUSINESS as exc:
        await _mark_failed(maker, rid, public, f"{type(exc).__name__}: {exc}"[:300])
        raise TreasuryError(
            "execution_failed", "la billetera rechazó la operación; la solicitud quedó fallida"
        ) from exc


async def _mark_failed(maker: async_sessionmaker[AsyncSession], rid: uuid.UUID, public: bytes, reason: str) -> None:
    async with maker() as db:
        row = await _request(db, rid, lock=True)
        _key_id, signer = await _signer_of(db, public)
        if row.status != "pending":
            return
        decider = signer
        if signer == row.requested_by:
            found = (
                await db.execute(
                    text("SELECT signer FROM admin_signatures WHERE request_id = :i AND purpose = 'approval'"),
                    {"i": rid},
                )
            ).first()
            if found is None:
                return
            decider = found[0]
        await db.execute(
            text(
                "UPDATE admin_requests SET status = 'failed', decided_by = :a, decided_at = clock_timestamp(), "
                "failure_reason = :f WHERE id = :i"
            ),
            {"a": decider, "f": reason, "i": rid},
        )
        await audit.append(
            db, stream_id="admin", actor_type="admin", actor_id=str(decider), action="admin.adjustment_failed",
            entity_type="admin_request", entity_id=str(rid), data={"reason": reason},
        )  # fmt: skip
        await db.commit()


async def create_anchor(maker: async_sessionmaker[AsyncSession], folder: Path, key: Ed25519PrivateKey) -> Path:
    """Solo se ancla un estado SANO: primero se verifican el ledger, la auditoría y las anclas anteriores."""
    async with maker() as db:
        report = await verify_ledger(db)
    if not report.ok:
        raise TreasuryError("unhealthy", f"el ledger tiene {len(report.findings)} hallazgo(s): no se ancla")
    async with maker() as db:
        if any(not r.ok for r in await audit.verify_all(db)):
            raise TreasuryError("unhealthy", "la auditoría no verifica: no se ancla")
    if anchors.anchor_files(folder):
        async with maker() as db:
            problems = await anchors.verify_anchors(db, folder, signatures.public_bytes(key))
        if problems:
            raise TreasuryError("unhealthy", f"las anclas anteriores no verifican: {problems[0]}")
    async with maker() as db:
        await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
        body = await anchors.snapshot(db)
    return anchors.write_anchor(folder, body, key, datetime.now(UTC).isoformat(timespec="seconds"))


# ------------------------------------------------------------------------------------------------ línea de comandos
def _passphrase(confirm: bool = False) -> str:
    value = os.environ.get("VC_KEY_PASSPHRASE")
    if value:
        return value
    value = getpass.getpass("Frase de paso de la clave: ")
    if confirm and value != getpass.getpass("Repítela: "):
        raise TreasuryError("passphrase", "las frases no coinciden")
    return value


def _load_key(path: Path) -> Ed25519PrivateKey:
    try:
        return signatures.from_pem(path.read_bytes(), _passphrase())
    except (OSError, ValueError, TypeError) as exc:
        raise TreasuryError("key", "no se pudo abrir la clave (ruta o frase de paso incorrecta)") from exc


async def _run(args: argparse.Namespace) -> int:
    keys = Path(args.keys)
    if args.cmd == "keygen":
        path = keys / f"{args.name}.pem"
        if path.exists():
            raise TreasuryError("exists", f"ya existe {path.name}: no se sobrescribe una clave")
        key = signatures.new_private_key()
        keys.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(signatures.to_pem(key, _passphrase(confirm=True)))
        public = signatures.public_bytes(key).hex()
        (keys / f"{args.name}.pub").write_text(public + "\n", encoding="ascii")
        print(f"Clave creada: {path.name}\nClave pública: {public}")
        return 0
    maker = get_sessionmaker()
    if args.cmd == "sign":
        rid = uuid.UUID(args.request)
        shown = await describe(maker, rid)
        for name, value in shown.items():
            print(f"  {name}: {value}")
        if not args.yes:
            expected = f"APROBAR {shown['huella'][:8]}"
            if input(f"Escribe «{expected}» para firmar: ").strip() != expected:
                print("No se firmó nada.")
                return 2
        key = _load_key(keys / f"{args.key}.pem")
        outcome = await sign(maker, rid, key, reviewed_hash=shown["huella"])
        print({"signed": "Firmada. Falta la firma de la otra persona.",
               "executed": "Firmada y EJECUTADA.",
               "already_executed": "Ya estaba ejecutada."}[outcome])  # fmt: skip
        return 0
    folder = Path(args.anchors)
    if args.cmd == "anchor":
        path = await create_anchor(maker, folder, _load_key(keys / "anchor.pem"))
        print(f"Ancla creada: {path.name}. Cópiala (y anchor.pub) a un sitio fuera de este equipo.")
        return 0
    anchor_public = bytes.fromhex((keys / "anchor.pub").read_text(encoding="ascii").strip())
    async with maker() as db:
        problems = await anchors.verify_anchors(db, folder, anchor_public)
    for problem in problems[:50]:
        print(f"MAL {problem}")
    print("Anclas: OK" if not problems else f"Anclas: {len(problems)} hallazgo(s)")
    return 0 if not problems else 1


def main() -> int:
    parser = argparse.ArgumentParser(prog="app.treasury")
    parser.add_argument("--keys", default="/keys")
    parser.add_argument("--anchors", default="/anchors")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("keygen")
    p.add_argument("--name", required=True, help="nombre del archivo de la clave (usa 'anchor' para el ancla)")
    p = sub.add_parser("sign")
    p.add_argument("--request", required=True)
    p.add_argument("--key", required=True, help="nombre de tu clave")
    p.add_argument("--yes", action="store_true", help="solo automatizaciones de PRUEBA")
    sub.add_parser("anchor")
    sub.add_parser("verify-anchors")
    args = parser.parse_args()
    for value in (getattr(args, "name", None), getattr(args, "key", None)):
        if value is not None and not value.replace("-", "").replace("_", "").isalnum():
            print("Nombre de clave no válido.", file=sys.stderr)
            return 2
    try:
        return asyncio.run(_run(args))
    except TreasuryError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
