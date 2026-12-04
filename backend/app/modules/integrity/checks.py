"""R1 · Comprobaciones de integridad (SOLO LECTURA) que usan los verificadores.

No se fían de las protecciones de la base: vuelven a comprobar, desde los datos, que cada premio tenga partida, que ningún
pago supere el tope de su juego, que cada ajuste o reversión tenga dos firmas auténticas y que las protecciones sigan
puestas. Los topes de referencia están AQUÍ (en el código), así que alterar la tabla de la base no ciega al verificador.
"""

import uuid
from collections.abc import Callable

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.integrity import signatures

Add = Callable[[str, str, str], None]

# juego -> (apuesta máxima, total apostado máximo como múltiplo de la apuesta, pago máximo x100 sobre lo apostado)
LIMITS: dict[str, tuple[int, int, int | None]] = {
    "dados": (5_000, 1, 3_492),
    "ruleta": (1_000_000, 1, 3_600),
    "baccarat": (15_000, 1, 900),
    "blackjack": (5_000, 8, 250),
    "poker": (5_000, 1, None),
    "poker_mesas": (5_000, 1, None),
    "crash": (5_000, 1, 100_000),
    "casino_holdem": (5_000, 3, 3_500),
    "futbol_1x2": (5_000, 1, 5_000),
    "futbol_boleto": (5_000, 1, 100_000),
    "mines": (5_000, 1, 1_252_350),
    "plinko": (5_000, 1, 89_490),
    "slots": (5_000, 1, 3_880_000),
}

GUARD_TRIGGERS: tuple[tuple[str, str], ...] = (
    ("ledger_transactions", "ledger_transactions_check"),
    ("ledger_transactions", "ledger_transactions_inmutable"),
    ("ledger_transactions", "ledger_game_link"),
    ("ledger_transactions", "zz_ledger_admin_requires_approval"),
    ("ledger_transactions", "ledger_settlement_requires_game"),
    ("ledger_transactions", "ledger_admin_requires_treasurer"),
    ("ledger_entries", "ledger_entries_inmutable"),
    ("ledger_entries", "ledger_entries_apply"),
    ("wallets", "wallets_guard"),
    ("audit_log", "audit_log_inmutable"),
    ("game_rounds", "game_rounds_guard"),
    ("game_rounds", "game_rounds_ledger_check"),
    ("game_rounds", "game_rounds_limits"),
    ("game_rounds", "game_rounds_retired"),
    ("game_round_wagers", "game_round_wagers_limits"),
    ("poker_hands", "poker_hands_chips"),
    ("admin_requests", "admin_requests_guard"),
    ("admin_requests", "admin_requests_requires_signatures"),
    ("admin_signatures", "admin_signatures_guard"),
    ("admin_signatures", "admin_signatures_inmutable"),
    ("admin_signing_keys", "admin_signing_keys_guard"),
    ("user_roles", "user_roles_guard"),
    # Fase 2: apuestas deportivas
    ("game_rounds", "game_rounds_sports"),
    ("sports_events", "sports_events_guard"),
    ("sports_events", "sports_events_sin_vaciar"),
    ("sports_odds", "sports_odds_inmutable"),
    ("sports_odds", "sports_odds_sin_vaciar"),
    ("sports_tickets", "sports_ticket_guard"),
    ("sports_tickets", "sports_tickets_inmutable"),
    ("sports_tickets", "sports_tickets_sin_vaciar"),
    ("sports_event_voids", "sports_event_voids_guard"),
    ("sports_event_voids", "sports_event_voids_inmutable"),
    ("sports_event_voids", "sports_event_voids_sin_vaciar"),
    # boletos de varias selecciones (parlay) y cuotas de goles
    ("game_rounds", "game_rounds_slips"),
    ("sports_events", "sports_events_slip_guard"),
    ("sports_totals", "sports_totals_inmutable"),
    ("sports_totals", "sports_totals_sin_vaciar"),
    ("sports_slip_legs", "sports_slip_leg_guard"),
    ("sports_slip_legs", "sports_slip_legs_inmutable"),
    ("sports_slip_legs", "sports_slip_legs_sin_vaciar"),
)

# (tabla, privilegio) que el rol de la aplicación NO puede tener
FORBIDDEN_PRIVILEGES: tuple[tuple[str, str], ...] = (
    *(
        (t, p)
        for t in (
            "roles",
            "permissions",
            "role_permissions",
            "game_payout_limits",
            "admin_signing_keys",
            "admin_signatures",
            "integrity_legacy_tx",
        )
        for p in ("INSERT", "UPDATE", "DELETE", "TRUNCATE")
    ),
    *(  # mesas retiradas (Fase 1): solo quedan para consultar y verificar su historial
        (t, p)
        for t in ("poker_sessions", "poker_hands", "poker_actions", "mp_tables", "mp_seats", "mp_hands", "mp_actions")
        for p in ("INSERT", "UPDATE", "DELETE", "TRUNCATE")
    ),
    ("ledger_transactions", "UPDATE"),
    ("ledger_transactions", "DELETE"),
    ("ledger_entries", "UPDATE"),
    ("ledger_entries", "DELETE"),
    ("audit_log", "UPDATE"),
    ("audit_log", "DELETE"),
    ("user_roles", "UPDATE"),
    *(  # Fase 2: partidos, cuotas y resultados solo los escribe vc_sports
        (t, p)
        for t in ("sports_events", "sports_odds", "sports_totals", "sports_sync_log")
        for p in ("INSERT", "UPDATE", "DELETE", "TRUNCATE")
    ),
    *(
        (t, p)
        for t in ("sports_tickets", "sports_slip_legs", "sports_event_voids")
        for p in ("UPDATE", "DELETE", "TRUNCATE")
    ),
)


async def check_guards(db: AsyncSession, add: Add) -> None:
    """Las protecciones siguen puestas y activas, y la aplicación no ganó privilegios."""
    present = {
        (r[0], r[1]): r[2]
        for r in (
            await db.execute(
                text(
                    "SELECT c.relname, t.tgname, t.tgenabled::text FROM pg_trigger t JOIN pg_class c ON c.oid = t.tgrelid "
                    "WHERE NOT t.tgisinternal AND c.relnamespace = 'public'::regnamespace"
                )
            )
        ).all()
    }
    for table, name in GUARD_TRIGGERS:
        state = present.get((table, name))
        if state is None:
            add("proteccion", f"{table}.{name}", "falta el disparador de protección")
        elif state != "O":
            add("proteccion", f"{table}.{name}", f"el disparador no está activo (estado {state})")
    for table, privilege in FORBIDDEN_PRIVILEGES:
        has = (
            await db.execute(text("SELECT has_table_privilege('vc_app', :t, :p)"), {"t": table, "p": privilege})
        ).scalar_one()
        if has:
            add("privilegios", table, f"vc_app tiene {privilege}")
    if (
        await db.execute(text("SELECT has_column_privilege('vc_app','admin_requests','executed_tx_id','UPDATE')"))
    ).scalar_one():
        add("privilegios", "admin_requests.executed_tx_id", "vc_app puede marcar el asiento ejecutado")
    for role in ("vc_treasurer", "vc_migrator", "vc_ledger_definer"):
        if (await db.execute(text("SELECT pg_has_role('vc_app', :r, 'MEMBER')"), {"r": role})).scalar_one():
            add("privilegios", "vc_app", f"puede asumir el rol {role}")
    rows = (
        await db.execute(text("SELECT game_id, max_bet, max_wagered_factor, max_return_x100 FROM game_payout_limits"))
    ).all()
    stored = {r[0]: (r[1], r[2], r[3]) for r in rows}
    for game, expected in LIMITS.items():
        if stored.get(game) != expected:
            add("topes", game, f"el tope guardado {stored.get(game)} no es el de referencia {expected}")


async def check_settlements(db: AsyncSession, add: Add) -> None:
    """Cada premio tiene su partida y ningún pago supera el tope de su juego."""
    orphans = await db.execute(
        text(
            "SELECT t.id, t.stream_id FROM ledger_transactions t WHERE t.type = 'bet_settle' "
            "AND NOT EXISTS (SELECT 1 FROM game_rounds r WHERE r.id = t.reservation_id AND r.user_id = t.stream_id) "
            "AND NOT EXISTS (SELECT 1 FROM game_round_wagers w JOIN game_rounds r ON r.id = w.round_id "
            "                WHERE w.reservation_id = t.reservation_id AND r.user_id = t.stream_id) "
            "AND NOT EXISTS (SELECT 1 FROM integrity_legacy_tx l WHERE l.tx_id = t.id)"
        )
    )
    for tx_id, owner in orphans.all():
        add("premio_sin_partida", f"wallet:{owner}/{tx_id}", "liquidación sin ronda de juego que la respalde")
    # lo acreditado por cada ronda, leído del LEDGER (no de lo que diga la ronda)
    rounds = await db.execute(
        text(
            "WITH res AS (SELECT r.id AS round_id, r.id AS reservation_id FROM game_rounds r "
            "             UNION ALL SELECT w.round_id, w.reservation_id FROM game_round_wagers w), "
            "money AS (SELECT res.round_id, "
            "  COALESCE(sum(e.amount) FILTER (WHERE t.type = 'bet_place' AND a.kind = 'player_reserved'), 0) AS staked, "
            "  COALESCE(sum(e.amount) FILTER (WHERE t.type = 'bet_settle' AND a.kind IN ('player_available','player_surplus')), 0) AS paid "
            "  FROM res JOIN ledger_transactions t ON t.reservation_id = res.reservation_id "
            "  JOIN ledger_entries e ON e.tx_id = t.id JOIN ledger_accounts a ON a.id = e.account_id GROUP BY res.round_id) "
            "SELECT r.id, r.game_id, r.state, r.bet, r.payout, m.staked, m.paid, l.max_bet, l.max_wagered_factor, l.max_return_x100 "
            "FROM money m JOIN game_rounds r ON r.id = m.round_id LEFT JOIN game_payout_limits l ON l.game_id = r.game_id"
        )
    )
    for rid, game, state, bet, payout, staked, paid, db_bet, db_factor, db_return in rounds.all():
        limit = LIMITS.get(game) or ((db_bet, db_factor, db_return) if db_bet is not None else None)
        subject = f"round:{rid}"
        if limit is None:
            add("topes", subject, f"el juego {game} no tiene topes registrados")
            continue
        max_bet, factor, max_return = limit
        if bet > max_bet:
            add("tope_de_apuesta", subject, f"apuesta {bet} mayor que el tope de {game}")
        if staked > bet * factor:
            add("tope_de_apuesta", subject, f"reservado {staked} mayor que lo que permite {game}")
        if max_return is not None and paid * 100 > staked * max_return:
            add("tope_de_pago", subject, f"acreditado {paid} sobre {staked} supera el tope de {game}")
        if state == "SETTLED" and paid != payout:
            add("pago", subject, f"acreditado {paid} distinto del pago de la ronda {payout}")


async def check_approvals(db: AsyncSession, add: Add) -> int:
    """Cada ajuste o reversión posterior a R1: solicitud ejecutada, dos personas y dos firmas Ed25519 auténticas sobre
    exactamente lo asentado. Devuelve cuántos asientos anteriores a R1 (sin firmas) hay."""
    legacy = int(
        (
            await db.execute(
                text(
                    "SELECT count(*) FROM integrity_legacy_tx l JOIN ledger_transactions t ON t.id = l.tx_id "
                    "WHERE t.type IN ('admin_adjust','reversal')"
                )
            )
        ).scalar_one()
    )
    txs = (
        await db.execute(
            text(
                "SELECT t.id, t.type, t.stream_id, t.reverses_tx_id, t.created_at, "
                "(SELECT COALESCE(sum(e.amount), 0) FROM ledger_entries e JOIN ledger_accounts a ON a.id = e.account_id "
                " WHERE e.tx_id = t.id AND a.kind = 'player_available') "
                "FROM ledger_transactions t WHERE t.type IN ('admin_adjust','reversal') "
                "AND NOT EXISTS (SELECT 1 FROM integrity_legacy_tx l WHERE l.tx_id = t.id)"
            )
        )
    ).all()
    for tx_id, kind, owner, reverses, _created, moved in txs:
        subject = f"wallet:{owner}/{tx_id}"
        q = (
            await db.execute(
                text(
                    "SELECT id, kind, target_user, amount, target_tx, reason, requested_by, decided_by, status, payload_hash "
                    "FROM admin_requests WHERE executed_tx_id = :t"
                ),
                {"t": tx_id},
            )
        ).first()
        if q is None or q.status != "executed":
            add("aprobacion_no_autentica", subject, "no hay una solicitud ejecutada que lo respalde")
            continue
        digest = signatures.payload_hash(q.id, q.kind, q.target_user, q.amount, q.target_tx, q.reason, q.requested_by)
        if digest != bytes(q.payload_hash):
            add("aprobacion_no_autentica", subject, "la solicitud cambió después de crearse (huella distinta)")
            continue
        matches = q.target_user == owner and (
            (kind == "admin_adjust" and q.kind == "adjust" and moved == q.amount)
            or (kind == "reversal" and q.kind == "reversal" and q.target_tx == reverses)
        )
        if not matches:
            add("aprobacion_no_autentica", subject, "el asiento no coincide con lo firmado")
        found = {
            r.purpose: r
            for r in (
                await db.execute(
                    text(
                        "SELECT s.purpose, s.signer, s.signature, s.signed_at, k.public_key, k.user_id, k.revoked_at, k.id AS key_id "
                        "FROM admin_signatures s JOIN admin_signing_keys k ON k.id = s.key_id WHERE s.request_id = :i"
                    ),
                    {"i": q.id},
                )
            ).all()
        }
        expected: dict[str, uuid.UUID] = {"request": q.requested_by, "approval": q.decided_by}
        if q.decided_by == q.requested_by:
            add("aprobacion_no_autentica", subject, "la misma persona solicitó y aprobó")
        for purpose, person in expected.items():
            s = found.get(purpose)
            if s is None:
                add("aprobacion_no_autentica", subject, f"falta la firma de {purpose}")
            elif s.signer != person or s.user_id != person:
                add("aprobacion_no_autentica", subject, f"la firma de {purpose} no es de quien consta en la solicitud")
            elif s.revoked_at is not None and s.revoked_at <= s.signed_at:
                add("aprobacion_no_autentica", subject, f"la firma de {purpose} usa una clave ya revocada")
            elif not signatures.is_valid(bytes(s.public_key), bytes(s.signature), signatures.message(purpose, digest)):
                add("aprobacion_no_autentica", subject, f"la firma de {purpose} NO es auténtica")
        if len({s.key_id for s in found.values()}) < len(found):
            add("aprobacion_no_autentica", subject, "las dos firmas usan la misma clave")
    dangling = await db.execute(
        text(
            "SELECT id FROM admin_requests q WHERE status = 'executed' "
            "AND NOT EXISTS (SELECT 1 FROM ledger_transactions t WHERE t.id = q.executed_tx_id)"
        )
    )
    for (rid,) in dangling.all():
        add("aprobacion_no_autentica", f"admin_request:{rid}", "figura como ejecutada pero su asiento no existe")
    return legacy
