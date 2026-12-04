"""DOBLE APROBACIÓN de las operaciones administrativas que mueven créditos (cierra H2-10; endurecida en R1).

Desde la web un administrador SOLICITA (motivo obligatorio), cancela lo suyo o RECHAZA lo ajeno. La web NO aprueba ni
ejecuta (R1): el solicitante y OTRO administrador firman la huella de los datos con sus claves privadas en la tesorería
(`app.treasury`), el único rol al que PostgreSQL deja asentar un ajuste o una reversión (migraciones 0009 y 0012).
"""

import uuid
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.errors import AppError
from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.integrity.signatures import payload_hash
from app.modules.users.models import User
from app.modules.wallet.constants import REVERSIBLE_TYPES

MAX_AMOUNT = 1_000_000
REASON_MIN, REASON_MAX = 10, 500


def _err(status: int, code: str, message: str) -> AppError:
    return AppError(status, code, message)


# Una sola consulta literal y constante: lo variable viaja SIEMPRE como parámetro enlazado.
_QUERY = """
SELECT q.id, q.kind, q.target_user, q.amount, q.target_tx, q.reason, q.requested_by, q.payload_hash, q.created_at,
       q.status, q.decided_by, q.decided_at, q.decision_note, q.executed_tx_id, q.failure_reason,
       pt.alias AS target_alias, ut.email AS target_email, pr.alias AS requester_alias, ur.email AS requester_email,
       pd.alias AS decider_alias, ud.email AS decider_email,
       ARRAY(SELECT sg.purpose FROM admin_signatures sg WHERE sg.request_id = q.id ORDER BY sg.purpose DESC) AS signed
FROM admin_requests q
JOIN users ut ON ut.id = q.target_user LEFT JOIN profiles pt ON pt.user_id = q.target_user
JOIN users ur ON ur.id = q.requested_by LEFT JOIN profiles pr ON pr.user_id = q.requested_by
LEFT JOIN users ud ON ud.id = q.decided_by LEFT JOIN profiles pd ON pd.user_id = q.decided_by
WHERE (CAST(:i AS uuid) IS NULL OR q.id = CAST(:i AS uuid))
  AND (CAST(:s AS text) IS NULL OR q.status = CAST(:s AS text))
ORDER BY q.created_at DESC
LIMIT :n
"""


def _view(r: Any, viewer: uuid.UUID) -> dict[str, Any]:
    def person(uid: uuid.UUID | None, alias: str | None, email: str | None) -> dict[str, Any] | None:
        return None if uid is None else {"id": str(uid), "alias": alias, "email": email}

    return {
        "id": str(r.id), "kind": r.kind, "amount": r.amount, "target_tx": str(r.target_tx) if r.target_tx else None,
        "reason": r.reason, "status": r.status, "created_at": r.created_at, "decided_at": r.decided_at,
        "decision_note": r.decision_note, "failure_reason": r.failure_reason,
        "executed_tx_id": str(r.executed_tx_id) if r.executed_tx_id else None,
        "payload_hash": bytes(r.payload_hash).hex(),
        "target": person(r.target_user, r.target_alias, r.target_email),
        "requested_by": person(r.requested_by, r.requester_alias, r.requester_email),
        "decided_by": person(r.decided_by, r.decider_alias, r.decider_email),
        "signatures": list(r.signed),
        "can_decide": r.status == "pending" and r.requested_by != viewer,
        "can_cancel": r.status == "pending" and r.requested_by == viewer,
    }  # fmt: skip


class AdminRequests:
    def __init__(self, maker: async_sessionmaker[AsyncSession] | None = None) -> None:
        self._maker = maker

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._maker or get_sessionmaker()

    # ------------------------------------------------------------------------------------------ lecturas
    async def get(self, db: AsyncSession, viewer: uuid.UUID, rid: uuid.UUID) -> dict[str, Any]:
        row = (await db.execute(text(_QUERY), {"i": rid, "s": None, "n": 1})).first()
        if row is None:
            raise _err(404, "not_found", "Recurso no encontrado.")
        out = _view(row, viewer)
        events = await db.execute(
            text(
                "SELECT action, actor_id, ts, data FROM audit_log "
                "WHERE entity_type = 'admin_request' AND entity_id = :i ORDER BY id"
            ),
            {"i": str(rid)},
        )
        out["audit"] = [{"action": e[0], "actor_id": e[1], "at": e[2], "data": e[3]} for e in events.all()]
        return out

    async def list(
        self, db: AsyncSession, viewer: uuid.UUID, status: str | None, limit: int = 50
    ) -> list[dict[str, Any]]:
        rows = await db.execute(
            text(_QUERY),
            {"i": None, "s": status, "n": max(1, min(limit, 100))},
        )
        return [_view(r, viewer) for r in rows.all()]

    async def user_ledger(self, db: AsyncSession, user_id: uuid.UUID) -> dict[str, Any]:
        """Saldo y últimos movimientos del usuario (para decidir qué ajustar o revertir)."""
        wallet = (
            await db.execute(
                text("SELECT available, reserved, surplus FROM wallets WHERE user_id = :u AND kind = 'player'"),
                {"u": user_id},
            )
        ).first()
        if wallet is None:
            raise _err(404, "wallet_not_found", "Ese usuario no tiene billetera de jugador.")
        rows = await db.execute(
            text(
                "SELECT t.id, t.type, t.created_at, "
                "COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_available'), 0), "
                "COALESCE(sum(e.amount) FILTER (WHERE a.kind = 'player_surplus'), 0), "
                "EXISTS (SELECT 1 FROM ledger_transactions v WHERE v.reverses_tx_id = t.id) "
                "FROM ledger_transactions t JOIN ledger_entries e ON e.tx_id = t.id "
                "JOIN ledger_accounts a ON a.id = e.account_id WHERE t.stream_id = :u "
                "GROUP BY t.id ORDER BY t.stream_seq DESC LIMIT 25"
            ),
            {"u": user_id},
        )
        return {
            "available": wallet[0],
            "reserved": wallet[1],
            "surplus": wallet[2],
            "transactions": [
                {"id": str(r[0]), "type": r[1], "created_at": r[2], "available": int(r[3]), "surplus": int(r[4]),
                 "reversible": r[1] in REVERSIBLE_TYPES and not r[5]}
                for r in rows.all()
            ],
        }  # fmt: skip

    # ------------------------------------------------------------------------------------------ solicitar
    async def create(
        self, *, requester: uuid.UUID, kind: str, target_user: uuid.UUID, amount: int | None,
        target_tx: uuid.UUID | None, reason: str, request_key: str, ip: str | None = None,
        request_id: str | None = None,
    ) -> tuple[uuid.UUID, bool]:  # fmt: skip
        """Devuelve (id, repetida). Repetir con la misma clave y los mismos datos no crea otra solicitud."""
        reason = " ".join(reason.split())
        if not REASON_MIN <= len(reason) <= REASON_MAX:
            raise _err(422, "reason_required", f"El motivo es obligatorio ({REASON_MIN} a {REASON_MAX} caracteres).")
        if kind not in ("adjust", "reversal"):
            raise _err(422, "invalid_request", "Tipo de solicitud no válido.")
        if target_user == requester:
            raise _err(422, "own_account", "No puedes pedir ajustes sobre tu propia cuenta.")
        if kind == "adjust":
            if target_tx is not None or amount is None or isinstance(amount, bool) or not 0 < abs(amount) <= MAX_AMOUNT:
                raise _err(422, "invalid_amount", "El importe debe ser un entero distinto de cero (máximo 1,000,000).")
        elif amount is not None or target_tx is None:
            raise _err(422, "invalid_request", "Una reversión indica solo la transacción a revertir.")
        async with self._sessions()() as db:
            # solicitudes simultáneas con la misma clave se atienden EN FILA: la segunda ve la ya creada (no un error)
            await db.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"),
                {"k": f"admin_request:{requester}:{request_key}"},
            )
            existing = (
                await db.execute(
                    text("SELECT id, kind, target_user, amount, target_tx, reason FROM admin_requests "
                         "WHERE requested_by = :u AND request_key = :k"),
                    {"u": requester, "k": request_key},
                )
            ).first()  # fmt: skip
            if existing is not None:
                same = (existing[1], existing[2], existing[4], existing[5]) == (kind, target_user, target_tx, reason)
                if not same or (kind == "adjust" and existing[3] != amount):
                    raise _err(409, "idempotency_conflict", "Esa clave ya se usó con otra solicitud.")
                return existing[0], True
            exists = (await db.execute(select(User.id).where(User.id == target_user))).first()
            has_wallet = (
                await db.execute(
                    text("SELECT 1 FROM wallets WHERE user_id = :u AND kind = 'player'"), {"u": target_user}
                )
            ).first()
            if exists is None or has_wallet is None:
                raise _err(404, "wallet_not_found", "Ese usuario no tiene billetera de jugador.")
            if kind == "reversal":
                amount = await self._reversal_amount(db, target_user, target_tx)
            rid = uuid.uuid4()
            value = int(amount or 0)
            digest = payload_hash(rid, kind, target_user, value, target_tx, reason, requester)
            await db.execute(
                text(
                    "INSERT INTO admin_requests (id, kind, target_user, amount, target_tx, reason, requested_by, "
                    "request_key, payload_hash) VALUES (:i, :k, :t, :a, :tx, :r, :by, :key, :h)"
                ),
                {"i": rid, "k": kind, "t": target_user, "a": value, "tx": target_tx, "r": reason, "by": requester,
                 "key": request_key, "h": digest},
            )  # fmt: skip
            await self._audit(
                db, requester, "admin.adjustment_requested", rid, ip, request_id,
                {"kind": kind, "target_user": str(target_user), "amount": value,
                 "target_tx": str(target_tx) if target_tx else None, "reason": reason, "reviewed_digest": digest.hex()},
            )  # fmt: skip
            await db.commit()
            return rid, False

    async def _reversal_amount(self, db: AsyncSession, user: uuid.UUID, tx: uuid.UUID | None) -> int:
        row = (
            await db.execute(
                text("SELECT type FROM ledger_transactions WHERE id = :t AND stream_id = :u"), {"t": tx, "u": user}
            )
        ).first()
        if row is None:
            raise _err(404, "transaction_not_found", "Esa transacción no es de ese usuario.")
        if row[0] not in REVERSIBLE_TYPES:
            raise _err(422, "not_reversible", "Ese tipo de movimiento no se puede revertir.")
        used = (
            await db.execute(
                text("SELECT 1 FROM ledger_transactions WHERE reverses_tx_id = :t UNION ALL "
                     "SELECT 1 FROM admin_requests WHERE target_tx = :t AND status = 'pending' LIMIT 1"),
                {"t": tx},
            )
        ).first()  # fmt: skip
        if used:
            raise _err(409, "already_reversed", "Ya está revertida o tiene una reversión pendiente.")
        moved = (
            await db.execute(
                text(
                    "SELECT COALESCE(sum(e.amount), 0) FROM ledger_entries e "
                    "JOIN ledger_accounts a ON a.id = e.account_id "
                    "WHERE e.tx_id = :t AND a.kind IN ('player_available', 'player_surplus')"
                ),
                {"t": tx},
            )
        ).scalar_one()
        return -int(moved)

    # ------------------------------------------------------------------------------------------ decidir
    async def _locked(self, db: AsyncSession, rid: uuid.UUID) -> Any:
        return (await db.execute(text("SELECT * FROM admin_requests WHERE id = :i FOR UPDATE"), {"i": rid})).first()

    def _check_reviewed(self, row: Any, presented: str) -> None:
        """La decisión va ligada a los datos exactos que vio quien decide."""
        stored = bytes(row.payload_hash)
        now = payload_hash(row.id, row.kind, row.target_user, row.amount, row.target_tx, row.reason, row.requested_by)
        if now != stored or presented.lower() != stored.hex():
            raise _err(409, "payload_mismatch", "Los datos revisados no coinciden con la solicitud. Vuelve a abrirla.")

    async def _check_decision(self, db: AsyncSession, row: Any, actor: uuid.UUID, presented: str) -> None:
        if row.requested_by == actor:
            raise _err(403, "self_approval", "Quien crea una solicitud no puede aprobarla ni rechazarla.")
        if not (await db.execute(text("SELECT is_active_admin(:u)"), {"u": actor})).scalar_one():
            raise _err(403, "forbidden", "No tienes permiso para esta acción.")
        self._check_reviewed(row, presented)

    async def reject(
        self, *, actor: uuid.UUID, rid: uuid.UUID, reviewed_hash: str, note: str, ip: str | None = None,
        request_id: str | None = None,
    ) -> None:  # fmt: skip
        note = " ".join(note.split())
        if not REASON_MIN <= len(note) <= REASON_MAX:
            raise _err(422, "reason_required", "Explica por qué la rechazas (10 a 500 caracteres).")
        async with self._sessions()() as db:
            row = await self._locked(db, rid)
            if row is None:
                raise _err(404, "not_found", "Recurso no encontrado.")
            if row.status != "pending":
                raise _err(409, "already_decided", "La solicitud ya está cerrada.")
            await self._check_decision(db, row, actor, reviewed_hash)
            await db.execute(
                text(
                    "UPDATE admin_requests SET status = 'rejected', decided_by = :a, decided_at = clock_timestamp(), "
                    "decision_note = :n WHERE id = :i"
                ),
                {"a": actor, "n": note, "i": rid},
            )
            await self._audit(db, actor, "admin.adjustment_rejected", rid, ip, request_id, {"note": note})
            await db.commit()

    async def cancel(
        self, *, actor: uuid.UUID, rid: uuid.UUID, ip: str | None = None, request_id: str | None = None
    ) -> None:
        async with self._sessions()() as db:
            row = await self._locked(db, rid)
            if row is None:
                raise _err(404, "not_found", "Recurso no encontrado.")
            if row.status != "pending":
                raise _err(409, "already_decided", "La solicitud ya está cerrada.")
            if row.requested_by != actor:
                raise _err(403, "forbidden", "Solo quien la creó puede cancelarla.")
            await db.execute(
                text(
                    "UPDATE admin_requests SET status = 'cancelled', decided_by = :a, decided_at = clock_timestamp() "
                    "WHERE id = :i"
                ),
                {"a": actor, "i": rid},
            )
            await self._audit(db, actor, "admin.adjustment_cancelled", rid, ip, request_id, {})
            await db.commit()

    async def _audit(
        self, db: AsyncSession, actor: uuid.UUID, action: str, rid: uuid.UUID, ip: str | None, request_id: str | None,
        data: dict[str, Any],
    ) -> None:  # fmt: skip
        await audit.append(
            db, stream_id="admin", actor_type="admin", actor_id=str(actor), action=action,
            entity_type="admin_request", entity_id=str(rid), ip=ip, request_id=request_id, data=data,
        )  # fmt: skip
