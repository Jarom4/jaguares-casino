"""Verificación de las rondas (solo lectura): reconstruye lo ocurrido y lo compara con lo guardado.

Comprueba, por ronda: historial de estados válido, huella del resultado, evaluación y pago recalculados con la versión EXACTA
del juego, coherencia con el ledger (reserva, liquidación o reembolso con los importes exactos) y eventos de auditoría.
Detecta rondas abiertas que superaron el plazo. No repara nada: informa.
"""

import hashlib
import uuid
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.game_engine.contract import Evaluation, InteractiveGame
from app.modules.game_engine.engine import canonical, round_digest
from app.modules.game_engine.errors import FairnessUnavailable
from app.modules.game_engine.fairness import SeededEntropy, TracedRng, replay_trace
from app.modules.game_engine.fairness_service import unseal_bytes
from app.modules.game_engine.models import TERMINAL_STATES, TRANSITIONS
from app.modules.game_engine.registry import GameRegistry


@dataclass
class Finding:
    check: str
    subject: str
    detail: str


@dataclass
class RoundsReport:
    rounds: int = 0
    findings: list[Finding] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.findings

    def add(self, check: str, subject: str, detail: str) -> None:
        self.findings.append(Finding(check, subject, detail))


async def verify_rounds(
    db: AsyncSession, registry: GameRegistry, *, stale_after_seconds: int = 600, require_fairness: bool = False
) -> RoundsReport:
    await db.execute(text("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"))
    report = RoundsReport()
    seeds = {
        r[0]: r[1:]
        for r in (
            await db.execute(
                text(
                    "SELECT id, user_id, state, commitment, revealed_seed, seed_sealed, created_at FROM fairness_seeds"
                )
            )
        ).all()
    }
    rows = (
        await db.execute(
            text(
                "SELECT r.id, r.user_id, r.state, r.bet, r.params, r.result, r.evaluation, r.payout, r.net, r.result_digest, "
                "r.game_id, r.variant_id, r.rules_version, r.paytable_version, v.game_version, v.spec_hash, "
                "(r.state NOT IN ('SETTLED','REFUNDED','FAILED') AND GREATEST(r.created_at, COALESCE((SELECT max(a.created_at) FROM game_round_actions a WHERE a.round_id = r.id), r.created_at), COALESCE((SELECT max(ph.last_action_at) FROM poker_hands ph WHERE ph.round_id = r.id), r.created_at), "
                "COALESCE((SELECT GREATEST(ms.last_seen_at, mt.activity_at) FROM mp_seats ms JOIN mp_tables mt ON mt.id = ms.table_id WHERE ms.round_id = r.id), r.created_at)) < clock_timestamp() - make_interval(secs => :s)) "
                ", r.fairness_seed_id, r.nonce, r.rng_trace, r.created_at, r.wagered "
                "FROM game_rounds r JOIN game_versions v ON v.id = r.game_version_id ORDER BY r.created_at, r.id"
            ),
            {"s": stale_after_seconds},
        )
    ).all()
    for r in rows:
        (
            rid,
            uid,
            state,
            bet,
            params,
            result,
            evaluation,
            payout,
            net,
            digest,
            gid,
            vid,
            rules,
            pay,
            gver,
            spec_hash,
            stale,
            fseed,
            nonce,
            trace,
            _created,
            wagered,
        ) = r
        report.rounds += 1
        sub = f"round:{rid}"
        # 1) historial de estados
        events = [
            e[0:2]
            for e in (
                await db.execute(
                    text("SELECT from_state, to_state FROM game_round_events WHERE round_id = :r ORDER BY id"),
                    {"r": rid},
                )
            ).all()
        ]
        prev: str | None = None
        for frm, to in events:
            if (
                frm != prev
                or (frm is None and to != "CREATED")
                or (frm is not None and to not in TRANSITIONS.get(frm, ()))
            ):
                report.add("estados", sub, f"transicion invalida {frm} -> {to}")
            prev = to
        if prev != state:
            report.add("estados", sub, f"el historial termina en {prev} pero la ronda esta en {state}")
        if stale and gid == "futbol_1x2":  # un boleto espera su partido: solo está atascado si ya venció
            stale = bool(
                (
                    await db.execute(
                        text(
                            "SELECT e.commence_time < clock_timestamp() - interval '74 hours' FROM sports_tickets t "
                            "JOIN sports_events e ON e.id = t.event_id WHERE t.round_id = :r"
                        ),
                        {"r": rid},
                    )
                ).scalar_one_or_none()
            )
        elif stale and gid == "futbol_boleto":  # espera al ÚLTIMO de sus partidos
            stale = bool(
                (
                    await db.execute(
                        text(
                            "SELECT max(e.commence_time) < clock_timestamp() - interval '74 hours' FROM sports_slip_legs s "
                            "JOIN sports_events e ON e.id = s.event_id WHERE s.round_id = :r"
                        ),
                        {"r": rid},
                    )
                ).scalar_one_or_none()
            )
        if stale:
            report.add("ronda_abierta", sub, f"ronda en {state} con la reserva abierta mas alla del plazo")
        # 2) resultado: huella, evaluación y pago recalculados
        if result is not None:
            expected = round_digest(rid, bytes(spec_hash), bet, dict(params), dict(result), dict(evaluation), payout)
            if expected != bytes(digest):
                report.add("huella", sub, "la huella del resultado no coincide (resultado alterado)")
            if net != payout - (wagered if wagered is not None else bet):
                report.add("pago", sub, "la ganancia neta no es pago - total apostado")
            game = registry.get_exact((gid, vid, gver, rules, pay))
            if game is None or game.spec.spec_hash() != bytes(spec_hash):
                # R-05: sin el código de la versión exacta no se puede recalcular; callarlo daría un «OK» falso
                report.add("no_verificable", sub, "no hay codigo de la version exacta de esta ronda para recalcularla")
            elif not game.interactive and (not game.managed or getattr(game, "external_result", False)):
                try:
                    parsed = game.parse_params(dict(params))
                    again = game.evaluate(parsed, dict(result))
                    matches = again == Evaluation(**evaluation) and game.payout(bet, parsed, again) == payout
                except Exception:  # noqa: BLE001 - un dato guardado malformado se REPORTA; no tumba la verificacion
                    matches = False
                if not matches:
                    report.add("recalculo", sub, "recalcular con la version exacta del juego da otro resultado o pago")
        elif state in ("SETTLED", "RUNNING"):
            report.add("resultado", sub, "ronda liquidada sin resultado guardado")
        # 2b) D-06: compromiso, semilla y reproducción del resultado
        if gid == "poker_mesas":  # asiento en mesa compartida: cada mano usa su propia semilla comprometida
            from app.modules.history.human_tables import check_seat  # noqa: PLC0415 - import tardio: evita ciclos

            for problem in await check_seat(db, SimpleNamespace(id=rid, state=state, payout=payout)):
                report.add("mesa", sub, problem)
        elif gid == "futbol_1x2":  # boleto deportivo: el resultado es el del partido real que guardó vc_sports
            for problem in await _check_sports(db, rid, state, params, result):
                report.add("deportes", sub, problem)
        elif gid == "futbol_boleto":  # boleto de varias selecciones: cada una con el marcador real de su partido
            for problem in await _check_slip(db, rid, state, params, result):
                report.add("deportes", sub, problem)
        elif fseed is None:
            if require_fairness:
                report.add("equidad", sub, "la ronda no tiene semilla comprometida")
        elif gid == "poker":  # mesa por manos: cada mano se reconstruye desde la semilla (reglas incluidas)
            from app.modules.history.bot_tables import check_session  # noqa: PLC0415 - import tardio: evita ciclos

            seed_bytes = _seed_bytes(report, seeds.get(fseed), sub, uid, fseed)
            if seed_bytes is not None:
                for problem in await check_session(
                    db, SimpleNamespace(id=rid, bet=bet, nonce=nonce, state=state, payout=payout), seed_bytes
                ):
                    report.add("poker", sub, problem)
        else:
            ran_at = (
                await db.execute(
                    text("SELECT min(at) FROM game_round_events WHERE round_id = :r AND to_state = 'RUNNING'"),
                    {"r": rid},
                )
            ).scalar_one()
            acts = [
                a[0]
                for a in (
                    await db.execute(
                        text("SELECT action FROM game_round_actions WHERE round_id = :r ORDER BY seq"), {"r": rid}
                    )
                ).all()
            ]
            _check_fairness(
                report,
                registry,
                seeds.get(fseed),
                sub,
                uid,
                fseed,
                nonce,
                trace,
                ran_at,
                result,
                params,
                (gid, vid, gver, rules, pay),
                spec_hash,
                bet,
                acts,
            )
        # 3) ledger
        await _check_ledger(db, report, rid, uid, state, bet, wagered, payout, sub)
        # 4) auditoría
        wanted = {
            "RESERVED": "game.round_reserved",
            "SETTLED": "game.round_settled",
            "REFUNDED": "game.round_refunded",
            "FAILED": "game.round_failed",
        }
        for st in (["RESERVED"] if state != "FAILED" or events and any(e[1] == "RESERVED" for e in events) else []) + (
            [state] if state in TERMINAL_STATES else []
        ):
            action = wanted.get(st)
            if action is None:
                continue
            seen = (
                await db.execute(
                    text("SELECT count(*) FROM audit_log WHERE stream_id = :s AND action = :a AND entity_id = :e"),
                    {"s": f"rounds:{uid}", "a": action, "e": str(rid)},
                )
            ).scalar_one()
            if seen < 1:
                report.add("auditoria", sub, f"falta el evento {action}")
    return report


async def _check_sports(db: AsyncSession, rid: Any, state: str, params: Any, result: Any) -> list[str]:
    """Boleto deportivo: debe existir, coincidir con los parámetros de la ronda y, si se liquidó, con el marcador real."""
    row = (
        await db.execute(
            text(
                "SELECT t.event_id, t.selection, t.odds_x100, t.odds_id::text AS odds_id, e.status, e.home_score, "
                "e.away_score, o.event_id AS odds_event FROM sports_tickets t JOIN sports_events e ON e.id = t.event_id "
                "JOIN sports_odds o ON o.id = t.odds_id WHERE t.round_id = :r"
            ),
            {"r": rid},
        )
    ).first()
    if row is None:
        return [] if state == "FAILED" else ["la ronda no tiene boleto"]
    out: list[str] = []
    p = dict(params)
    if (p.get("event_id"), p.get("selection"), p.get("odds_x100"), p.get("odds_id")) != (
        row.event_id,
        row.selection,
        row.odds_x100,
        row.odds_id,
    ) or row.odds_event != row.event_id:
        out.append("el boleto no coincide con los parametros de la ronda")
    if result is not None:
        real = {"event_id": row.event_id, "home_score": row.home_score, "away_score": row.away_score}
        if row.status != "completed" or dict(result) != real:
            out.append("el resultado del boleto no es el marcador del partido")
    return out


async def _check_slip(db: AsyncSession, rid: Any, state: str, params: Any, result: Any) -> list[str]:
    """Boleto de varias selecciones: deben existir todas, coincidir con la ronda y, si se liquidó, con los marcadores."""
    rows = (
        await db.execute(
            text(
                "SELECT s.leg_no, s.event_id, s.market, s.selection, s.odds_x100, s.point_x100, "
                "coalesce(s.h2h_odds_id, s.totals_id)::text AS odds_id, e.status, e.home_score, e.away_score, "
                "coalesce(o.event_id, t.event_id) AS odds_event, s.totals_id::text AS combo_totals_id, "
                "t.event_id AS totals_event FROM sports_slip_legs s "
                "JOIN sports_events e ON e.id = s.event_id LEFT JOIN sports_odds o ON o.id = s.h2h_odds_id "
                "LEFT JOIN sports_totals t ON t.id = s.totals_id WHERE s.round_id = :r ORDER BY s.leg_no"
            ),
            {"r": rid},
        )
    ).all()
    if not rows:
        return [] if state == "FAILED" else ["la ronda no tiene selecciones"]
    out: list[str] = []
    legs = list(dict(params).get("legs") or [])
    mine = [
        {"event_id": r.event_id, "market": r.market, "selection": r.selection, "odds_id": r.odds_id,
         "odds_x100": r.odds_x100, "point_x100": r.point_x100,
         **({"totals_id": r.combo_totals_id} if r.market == "combo" else {})}
        for r in rows
    ]  # fmt: skip
    # 1.1.0 guarda `totals_id: null` en las selecciones que no son combo; 1.0.0 no tiene la clave
    stored = [{k: v for k, v in dict(x).items() if not (k == "totals_id" and v is None)} for x in legs]
    if stored != mine or any(
        r.odds_event != r.event_id or (r.market == "combo" and r.totals_event != r.event_id) for r in rows
    ):
        out.append("las selecciones no coinciden con los parametros de la ronda")
    if result is not None:
        got = list(dict(result).get("legs") or [])
        if len(got) != len(rows):
            out.append("el resultado no tiene una entrada por seleccion")
        for r, g in zip(rows, got, strict=False):
            g = dict(g)
            if g.get("void"):
                if r.status == "completed":
                    out.append("una seleccion con marcador se dio por anulada")
            elif r.status != "completed" or (g.get("event_id"), g.get("home_score"), g.get("away_score")) != (
                r.event_id,
                r.home_score,
                r.away_score,
            ):
                out.append("el resultado del boleto no es el marcador del partido")
    return out


async def _check_ledger(
    db: AsyncSession,
    report: RoundsReport,
    rid: uuid.UUID,
    uid: uuid.UUID,
    state: str,
    bet: int,
    wagered: int | None,
    payout: int | None,
    sub: str,
) -> None:
    """Cada apuesta (la inicial y las adicionales de las rondas interactivas) tiene su reserva; todas se cierran juntas."""
    extra = (
        await db.execute(
            text("SELECT reservation_id, amount FROM game_round_wagers WHERE round_id = :r ORDER BY seq"), {"r": rid}
        )
    ).all()
    reservations = [rid, *[e[0] for e in extra]]
    expected = bet + sum(int(e[1]) for e in extra)
    placed = (
        await db.execute(
            text(
                "SELECT COALESCE(sum(e.amount), 0), count(DISTINCT t.id) FROM ledger_transactions t JOIN ledger_entries e ON e.tx_id = t.id "
                "JOIN ledger_accounts a ON a.id = e.account_id AND a.kind = 'player_reserved' "
                "WHERE t.type = 'bet_place' AND t.reservation_id = ANY(:rs) AND t.stream_id = :u"
            ),
            {"rs": reservations, "u": uid},
        )
    ).one()
    closing = (
        await db.execute(
            text(
                "SELECT id, type FROM ledger_transactions WHERE reservation_id = ANY(:rs) AND type IN ('bet_settle','refund')"
            ),
            {"rs": reservations},
        )
    ).all()
    if placed[1] == 0:
        if state != "FAILED" or closing:
            report.add("ledger", sub, "la ronda no tiene reserva en el ledger")
        return
    if placed[1] != len(reservations):
        report.add("ledger", sub, "alguna apuesta (inicial o adicional) no tiene su reserva en el ledger")
    if int(placed[0]) != expected:
        report.add("ledger", sub, "el importe reservado no coincide con la apuesta total")
    if state == "SETTLED" and (wagered if wagered is not None else bet) != expected:
        report.add("ledger", sub, "el total apostado de la ronda no coincide con sus reservas")
    if state == "RESERVED":
        if closing:
            report.add("ledger", sub, "reserva cerrada en el ledger con la ronda abierta")
    elif state == "RUNNING":  # liquidación en curso: solo pueden estar liquidadas las apuestas ADICIONALES
        if any(c[1] == "refund" for c in closing) or len(closing) >= len(reservations):
            report.add("ledger", sub, "liquidacion inconsistente en una ronda aun abierta")
    elif state == "SETTLED":
        if len(closing) != len(reservations) or any(c[1] != "bet_settle" for c in closing):
            report.add("ledger", sub, "falta la liquidacion unica de cada reserva en el ledger")
        else:
            paid = (
                await db.execute(
                    text(
                        "SELECT COALESCE(sum(e.amount) FILTER (WHERE a.kind IN ('player_available','player_surplus')), 0) "
                        "FROM ledger_entries e JOIN ledger_accounts a ON a.id = e.account_id WHERE e.tx_id = ANY(:ts)"
                    ),
                    {"ts": [c[0] for c in closing]},
                )
            ).scalar_one()
            if int(paid) != payout:
                report.add("ledger", sub, "el premio acreditado no coincide con el pago de la ronda")
    elif len(closing) != len(reservations) or any(c[1] != "refund" for c in closing):
        report.add("ledger", sub, "falta el reembolso unico de cada reserva en el ledger")


def _seed_bytes(
    report: RoundsReport,
    seed_row: tuple | None,  # type: ignore[type-arg]
    sub: str,
    uid: uuid.UUID,
    seed_id: uuid.UUID,
) -> bytes | None:
    """La semilla (revelada o abierta con la clave), comprobada contra su compromiso."""
    if seed_row is None:
        report.add("equidad", sub, "la semilla de la ronda no existe")
        return None
    s_uid, s_state, commitment, revealed, sealed, _created = seed_row
    if s_uid != uid:
        report.add("equidad", sub, "la semilla pertenece a otro jugador")
        return None
    try:
        if s_state == "REVEALED":
            seed = bytes(revealed)
            if hashlib.sha256(seed).digest() != bytes(commitment):
                report.add("equidad", sub, "la semilla revelada no coincide con el compromiso")
                return None
            return seed
        return unseal_bytes(sealed, seed_id, uid, commitment)
    except FairnessUnavailable as exc:
        report.add("equidad", sub, f"no se puede comprobar la semilla activa: {exc}")
        return None


def _check_fairness(  # noqa: PLR0913
    report: RoundsReport,
    registry: GameRegistry,
    seed_row: tuple | None,  # type: ignore[type-arg]
    sub: str,
    uid: uuid.UUID,
    seed_id: uuid.UUID,
    nonce: int,
    trace: list | None,  # type: ignore[type-arg]
    ran_at: object,
    result: dict | None,  # type: ignore[type-arg]
    params: dict,  # type: ignore[type-arg]
    key: tuple[str, str, str, str, str],
    spec_hash: bytes,
    bet: int,
    actions: list[str],
) -> None:
    if seed_row is None:
        report.add("equidad", sub, "la semilla de la ronda no existe")
        return
    s_uid, s_state, commitment, revealed, sealed, s_created = seed_row
    if s_uid != uid:
        report.add("equidad", sub, "la semilla pertenece a otro jugador")
        return
    if result is not None and ran_at is not None and s_created > ran_at:
        report.add("equidad", sub, "el compromiso es POSTERIOR al momento en que se genero el resultado")
    try:
        if s_state == "REVEALED":
            seed = bytes(revealed)
            if hashlib.sha256(seed).digest() != bytes(commitment):
                report.add("equidad", sub, "la semilla revelada no coincide con el compromiso")
                return
        else:
            seed = unseal_bytes(sealed, seed_id, uid, commitment)
    except FairnessUnavailable as exc:
        report.add("equidad", sub, f"no se puede comprobar la semilla activa: {exc}")
        return
    if result is None:
        return
    if trace is None:
        report.add("equidad", sub, "la ronda con resultado no guarda la traza del RNG")
        return
    if not replay_trace(seed, nonce, trace):
        report.add("equidad", sub, "las extracciones registradas no se reproducen con la semilla y el numero de ronda")
        return
    game = registry.get_exact(key)
    if game is not None and game.spec.spec_hash() == bytes(spec_hash):
        rng = TracedRng(SeededEntropy(seed, nonce))
        try:
            parsed = game.parse_params(dict(params))
            if isinstance(game, InteractiveGame):  # baraja de la semilla + acciones guardadas -> misma partida
                again = canonical(game.replay(parsed, game.new_shoe(parsed, rng), bet, actions).transcript())
            else:
                again = canonical(game.draw(parsed, rng))
        except Exception:  # noqa: BLE001 - un juego defectuoso no debe tumbar la verificacion
            report.add("equidad", sub, "el juego fallo al reproducir la ronda con la semilla")
            return
        if again != canonical(dict(result)) or [list(t) for t in rng.trace] != [list(t) for t in trace]:
            report.add("equidad", sub, "volver a ejecutar el juego con la semilla da otro resultado")
