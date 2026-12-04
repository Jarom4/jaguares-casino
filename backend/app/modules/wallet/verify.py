"""Verificación de integridad del ledger (solo lectura): cadena de hashes, reconstrucción de saldos, identidad global
y 1:1 con la auditoría. Se ejecuta sobre una instantánea REPEATABLE READ de solo lectura.

`verify_ledger` NO repara nada: informa. Una discrepancia se investiga con el procedimiento de docs/15 §12.2.
"""

import uuid
from dataclasses import dataclass, field

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.integrity import checks
from app.modules.wallet import hashing
from app.modules.wallet.constants import FUNDS_CAP

PLAYER_KINDS = {"player_available": 0, "player_reserved": 1, "player_surplus": 2}


@dataclass
class Finding:
    check: str
    subject: str
    detail: str


@dataclass
class LedgerReport:
    wallets: int = 0
    transactions: int = 0
    entries: int = 0
    legacy_admin: int = 0  # ajustes y reversiones anteriores a R1 (sin firmas)
    findings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.findings

    def add(self, check: str, subject: str, detail: str) -> None:
        self.findings.append(Finding(check, subject, detail))


async def verify_ledger(db: AsyncSession, *, user_id: uuid.UUID | None = None) -> LedgerReport:
    """Todas las comprobaciones. Con `user_id` solo se revisa ese monedero (las globales se omiten)."""
    await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    report = LedgerReport()
    users = (
        [user_id]
        if user_id
        else [r[0] for r in (await db.execute(text("SELECT user_id FROM wallets ORDER BY user_id"))).all()]
    )
    for uid in users:
        await _verify_wallet(db, uid, report)
    if user_id is None:
        await _verify_global(db, report)
    return report


async def _verify_wallet(db: AsyncSession, uid: uuid.UUID, report: LedgerReport) -> None:
    report.wallets += 1
    subject = f"wallet:{uid}"
    w = (
        await db.execute(
            text("SELECT available, reserved, surplus, version, kind FROM wallets WHERE user_id = :u"), {"u": uid}
        )
    ).one_or_none()
    if w is None:
        report.add("monedero", subject, "el monedero no existe")
        return
    txs = (
        await db.execute(
            text(
                "SELECT id, stream_seq, type, idempotency_key, request_fingerprint, reservation_id, reverses_tx_id, "
                "actor_type, actor_id, after_available, after_reserved, after_surplus, result, created_at, "
                "prev_hash, hash FROM ledger_transactions WHERE stream_id = :u ORDER BY stream_seq"
            ),
            {"u": uid},
        )
    ).all()
    entries_by_tx: dict[uuid.UUID, list[tuple[int, uuid.UUID, str, int]]] = {}
    rows = (
        await db.execute(
            text(
                "SELECT e.tx_id, e.seq, e.account_id, a.kind, e.amount FROM ledger_entries e "
                "JOIN ledger_transactions t ON t.id = e.tx_id JOIN ledger_accounts a ON a.id = e.account_id "
                "WHERE t.stream_id = :u ORDER BY e.tx_id, e.seq"
            ),
            {"u": uid},
        )
    ).all()
    for tx_id, seq, account_id, kind, amount in rows:
        entries_by_tx.setdefault(tx_id, []).append((seq, account_id, kind, amount))
        report.entries += 1

    running = [0, 0, 0]
    prev = hashing.GENESIS
    last_ts = None
    open_reservations: dict[uuid.UUID, int] = {}
    for expected_seq, t in enumerate(txs, start=1):
        report.transactions += 1
        sub = f"{subject}#{t.stream_seq}"
        ents = entries_by_tx.get(t.id, [])
        if t.stream_seq != expected_seq:
            report.add("secuencia", sub, f"se esperaba {expected_seq}")
        if t.prev_hash != prev:
            report.add("cadena", sub, "enlace roto")
        payload = hashing.header_payload(
            tx_id=t.id,
            stream_id=uid,
            stream_seq=t.stream_seq,
            tx_type=t.type,
            idempotency_key=t.idempotency_key,
            fingerprint=bytes(t.request_fingerprint),
            reservation_id=t.reservation_id,
            reverses_tx_id=t.reverses_tx_id,
            actor_type=t.actor_type,
            actor_id=t.actor_id,
            after=(t.after_available, t.after_reserved, t.after_surplus),
            created_at=t.created_at,
            result=t.result,
            entries=[(s, a, m) for s, a, _k, m in ents],
        )
        if hashing.tx_hash(bytes(t.prev_hash), payload) != bytes(t.hash):
            report.add("cadena", sub, "contenido alterado (el hash no coincide)")
        prev = bytes(t.hash)
        if last_ts is not None and t.created_at < last_ts:
            report.add("tiempo", sub, "la fecha retrocede dentro del monedero")
        last_ts = t.created_at
        if sum(m for *_x, m in ents) != 0:
            report.add("doble_entrada", sub, "la suma de las entradas no es cero")
        for _s, _a, kind, amount in ents:
            if kind in PLAYER_KINDS:
                running[PLAYER_KINDS[kind]] += amount
        if tuple(running) != (t.after_available, t.after_reserved, t.after_surplus):
            report.add("saldo_declarado", sub, f"los saldos reconstruidos {tuple(running)} difieren de los declarados")
            running = [t.after_available, t.after_reserved, t.after_surplus]  # no encadenar el error
        if running[0] + running[1] > FUNDS_CAP or min(running) < 0:
            report.add("limites", sub, "saldo negativo o tope superado")
        if t.type == "bet_place":
            open_reservations[t.reservation_id] = sum(m for _s, _a, k, m in ents if k == "player_reserved")
        elif t.type in ("bet_settle", "refund"):
            open_reservations.pop(t.reservation_id, None)

    if txs and prev != bytes(txs[-1].hash):
        report.add("cadena", subject, "cabeza inconsistente")
    if tuple(running) != (w.available, w.reserved, w.surplus):
        report.add(
            "monedero_vs_ledger",
            subject,
            f"el monedero {(w.available, w.reserved, w.surplus)} no coincide con el ledger {tuple(running)}",
        )
    if w.version != len(txs):
        report.add("version", subject, f"version {w.version} distinta de {len(txs)} transacciones")
    if w.reserved != sum(open_reservations.values()):
        report.add("reservas", subject, "reservado distinto de la suma de reservas abiertas")
    audits = (
        await db.execute(
            text("SELECT entity_id FROM audit_log WHERE stream_id = :s AND entity_type = 'ledger_tx'"),
            {"s": f"wallet:{uid}"},
        )
    ).all()
    audited = {r[0] for r in audits}
    expected = {str(t.id) for t in txs}
    for missing in sorted(expected - audited):
        report.add("auditoria", f"{subject}/{missing}", "transaccion sin evento de auditoria")
    for extra in sorted(audited - expected):
        report.add("auditoria", f"{subject}/{extra}", "evento de auditoria sin transaccion")


async def _verify_global(db: AsyncSession, report: LedgerReport) -> None:
    await checks.check_settlements(db, report.add)  # R1: premio = partida, dentro del tope de su juego
    report.legacy_admin = await checks.check_approvals(db, report.add)  # R1: dos firmas auténticas
    total = (await db.execute(text("SELECT COALESCE(sum(amount), 0) FROM ledger_entries"))).scalar_one()
    if total != 0:
        report.add("identidad_global", "ledger", f"la suma de todas las entradas es {total}, no 0")
    # identidad por economia: jugadores humanos / bots de simulacion
    for economy, wallet_kind, system in (
        ("humanos", "player", ("house", "issuance")),
        ("bots", "sim_bot", ("bot_house", "bot_issuance")),
    ):
        s = (
            await db.execute(
                text(
                    "SELECT COALESCE(sum(e.amount), 0) FROM ledger_entries e JOIN ledger_accounts a ON a.id = e.account_id "
                    "LEFT JOIN wallets w ON w.user_id = a.user_id "
                    "WHERE a.kind = ANY(:sys) OR (a.user_id IS NOT NULL AND w.kind = :wk)"
                ),
                {"sys": list(system), "wk": wallet_kind},
            )
        ).scalar_one()
        if s != 0:
            report.add("identidad_economia", economy, f"la suma de la economia {economy} es {s}, no 0")
    orphans = (
        await db.execute(
            text(
                "SELECT l.entity_id FROM audit_log l WHERE l.entity_type = 'ledger_tx' "
                "AND NOT EXISTS (SELECT 1 FROM ledger_transactions t WHERE t.id::text = l.entity_id)"
            )
        )
    ).all()
    for (entity_id,) in orphans:
        report.add("auditoria", f"ledger_tx/{entity_id}", "evento de auditoria sin transaccion")
    # transacciones de monederos que ni siquiera existen o con entradas huérfanas
    dangling = (
        await db.execute(
            text(
                "SELECT t.id FROM ledger_transactions t WHERE NOT EXISTS "
                "(SELECT 1 FROM ledger_entries e WHERE e.tx_id = t.id)"
            )
        )
    ).all()
    for (tx,) in dangling:
        report.add("doble_entrada", f"tx:{tx}", "transaccion sin entradas")
