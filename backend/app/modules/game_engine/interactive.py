"""Rondas INTERACTIVAS (H5 · Blackjack) sobre el motor de H3, sin duplicar nada de su economía.

Cómo encaja con H3
------------------
* La ronda es una fila de `game_rounds` (misma máquina de estados protegida por PostgreSQL, misma idempotencia, misma
  auditoría). Mientras el jugador decide permanece en `RESERVED`; al terminar pasa `RUNNING → SETTLED`.
* La baraja es una función pura de la semilla comprometida y del número de ronda (D-06): `shoe = shuffle(SeededEntropy(seed,
  nonce))`. NO se guarda ninguna carta ni estado del generador: el estado de la partida se RECONSTRUYE en cada petición
  con la baraja y la lista de acciones (`game_round_actions`, append-only). El cliente solo ve las cartas ya repartidas.
* El ledger admite UN asiento por transacción de PostgreSQL (H2). Por eso cada apuesta (la inicial y cada doble/división) tiene
  su PROPIA reserva y cada reserva/liquidación va en su propia transacción:
      repartir   : [ronda + reserva inicial]                               (1 transacción)
      doblar/dividir: [acción + reserva de la apuesta adicional]           (1 transacción)
      liquidar   : [resultado → RUNNING + liquidar 1.ª adicional], …, [liquidar la inicial con el pago TOTAL → SETTLED]
  La liquidación es REANUDABLE e idempotente: si el proceso muere a mitad, la ronda queda en RUNNING con el resultado ya fijado
  y cualquier reintento, la consulta de la partida o la recuperación la completan. NUNCA se reembolsa una partida con decisiones.
* Abandono: una partida inactiva NO se reembolsa (sería «cancelar si voy perdiendo»): se juega por el jugador (se planta) y se
  liquida con normalidad.
"""

import json
import uuid
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import func, insert, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.game_engine import fairness_service as fs
from app.modules.game_engine.contract import InteractiveGame, InteractiveState
from app.modules.game_engine.engine import (
    KEY_RE,
    BetRequest,
    Engine,
    canonical,
    request_fingerprint,
    round_digest,
    round_id_for,
)
from app.modules.game_engine.errors import (
    FairnessUnavailable,
    GameUnavailable,
    IllegalAction,
    InvalidBet,
    OpenRoundExists,
    RoundNotFound,
    RoundStateError,
)
from app.modules.game_engine.fairness import SeededEntropy, TracedRng
from app.modules.game_engine.models import FairnessSeed, GameRound, GameVersion
from app.modules.wallet import ledger, service
from app.modules.wallet.errors import (
    BusinessRejection,
    IdempotencyConflict,
    InsufficientFunds,
    NotEligible,
)
from app.modules.wallet.service import OpMeta

OPEN_STATES = ("RESERVED", "RUNNING")
# decisiones que exigen una apuesta adicional -> su coste en múltiplos de la apuesta inicial
EXTRA_COST = {"DOUBLE": 1, "SPLIT": 1, "CALL": 2}


@dataclass(frozen=True)
class InteractiveView:
    id: uuid.UUID
    game_id: str
    variant_id: str
    state: str  # estado de PostgreSQL: RESERVED (en curso) | RUNNING (liquidando) | SETTLED | REFUNDED | FAILED
    phase: str  # player_turn | finished | cancelled
    step: int  # número de decisiones ya aplicadas (el cliente envía el siguiente)
    bet: int
    wagered: int
    legal: list[str]  # acciones disponibles AHORA (reglas + saldo)
    view: dict[str, Any]  # lo que el jugador puede ver (nunca cartas ocultas ni futuras)
    payout: int | None
    net: int | None
    created_at: datetime
    resolved_at: datetime | None
    replayed: bool
    fairness_commitment: str | None
    nonce: int | None
    seed_revealed: bool
    game_version: str
    rules_version: str
    paytable_version: str


def _outcome_label(net: int) -> str:
    return "win" if net > 0 else ("lose" if net < 0 else "push")


class InteractiveRounds:
    """Orquesta las rondas con decisiones usando los mecanismos del `Engine` (billetera, semilla, auditoría, estados)."""

    def __init__(self, engine: Engine) -> None:
        self.e = engine

    # ------------------------------------------------------------------------------------------ utilidades
    def _game(self, row: GameRound, gv: str) -> InteractiveGame:
        game = self.e.registry.get_exact((row.game_id, row.variant_id, gv, row.rules_version, row.paytable_version))
        if game is None or not isinstance(game, InteractiveGame):
            raise GameUnavailable("la version exacta de esta ronda no esta disponible")
        return game

    async def _version(self, db: AsyncSession, row: GameRound) -> GameVersion:
        return (await db.execute(select(GameVersion).where(GameVersion.id == row.game_version_id))).scalar_one()

    async def _actions(self, db: AsyncSession, rid: uuid.UUID) -> list[str]:
        rows = (
            await db.execute(text("SELECT action FROM game_round_actions WHERE round_id = :r ORDER BY seq"), {"r": rid})
        ).all()
        return [r[0] for r in rows]

    async def _wagers(self, db: AsyncSession, rid: uuid.UUID) -> list[uuid.UUID]:
        rows = (
            await db.execute(
                text("SELECT reservation_id FROM game_round_wagers WHERE round_id = :r ORDER BY seq"), {"r": rid}
            )
        ).all()
        return [r[0] for r in rows]

    async def _build(
        self, db: AsyncSession, row: GameRound
    ) -> tuple[InteractiveGame, Any, list[tuple[int, int]], InteractiveState]:
        """Reconstruye la partida: baraja desde la semilla comprometida + acciones guardadas."""
        gv = await self._version(db, row)
        game = self._game(row, gv.game_version)
        if game.spec.spec_hash() != bytes(gv.spec_hash):
            raise GameUnavailable("la especificacion publicada no coincide con el codigo")
        if row.fairness_seed_id is None or row.nonce is None:
            raise FairnessUnavailable("la ronda no tiene semilla comprometida")
        seed_row = (
            await db.execute(
                select(FairnessSeed)
                .where(FairnessSeed.id == row.fairness_seed_id)
                .execution_options(populate_existing=True)
            )
        ).scalar_one()
        params = game.parse_params(dict(row.params))
        rng = TracedRng(SeededEntropy(fs.unseal(seed_row), row.nonce))
        shoe = game.new_shoe(params, rng)
        actions = await self._actions(db, row.id)
        state = game.replay(params, shoe, row.bet, actions)
        return game, params, list(rng.trace), state

    async def _available(self, db: AsyncSession, user_id: uuid.UUID) -> int:
        return int(
            (await db.execute(text("SELECT available FROM wallets WHERE user_id = :u"), {"u": user_id})).scalar_one()
        )

    async def _fresh(self, db: AsyncSession, rid: uuid.UUID) -> GameRound:
        return (
            await db.execute(select(GameRound).where(GameRound.id == rid).execution_options(populate_existing=True))
        ).scalar_one()

    # ------------------------------------------------------------------------------------------ vista
    async def view_of(self, db: AsyncSession, row: GameRound, *, replayed: bool = False) -> InteractiveView:
        gv = await self._version(db, row)
        commitment: str | None = None
        revealed = False
        if row.fairness_seed_id is not None:
            c, seed_state = (
                await db.execute(
                    select(FairnessSeed.commitment, FairnessSeed.state).where(FairnessSeed.id == row.fairness_seed_id)
                )
            ).one()
            commitment, revealed = bytes(c).hex(), seed_state == "REVEALED"
        n_actions = len(await self._actions(db, row.id))
        wagered = int(row.wagered) if row.wagered is not None else row.bet
        legal: list[str] = []
        if row.state == "RESERVED":
            _game, _params, _trace, state = await self._build(db, row)
            public = state.public_view()
            wagered = state.total_wagered()
            phase = "finished" if state.finished else "player_turn"  # terminada pero con la liquidación pendiente
            legal = list(state.legal_actions)
            if any(a in EXTRA_COST for a in legal):  # sin saldo para la apuesta adicional: la decisión no se ofrece
                available = await self._available(db, row.user_id)
                legal = [a for a in legal if EXTRA_COST.get(a, 0) * row.bet <= available]
        elif row.state in ("RUNNING", "SETTLED") and row.result is not None:
            public = dict(row.result)
            public["phase"] = "finished"
            phase = "finished"
        else:
            public = {"phase": "cancelled"}
            phase = "cancelled"
        settled = row.state == "SETTLED"
        return InteractiveView(
            id=row.id, game_id=row.game_id, variant_id=row.variant_id, state=row.state, phase=phase, step=n_actions, bet=row.bet,
            wagered=wagered, legal=legal, view=public, payout=row.payout if settled else None, net=row.net if settled else None,
            created_at=row.created_at, resolved_at=row.resolved_at, replayed=replayed, fairness_commitment=commitment, nonce=row.nonce,
            seed_revealed=revealed, game_version=gv.game_version, rules_version=row.rules_version, paytable_version=row.paytable_version,
        )  # fmt: skip

    async def get(self, db: AsyncSession, user_id: uuid.UUID, round_id: uuid.UUID) -> InteractiveView:
        row = (
            await db.execute(select(GameRound).where(GameRound.id == round_id, GameRound.user_id == user_id))
        ).scalar_one_or_none()
        if row is None:
            raise RoundNotFound("la ronda no existe")
        if row.state in OPEN_STATES:
            await self._finish_if_needed(
                row.id, OpMeta(actor_type="system", actor_id="engine")
            )  # completa una liquidación a medias
            row = await self._fresh(db, row.id)
        return await self.view_of(db, row)

    async def _view_in_new_session(self, rid: uuid.UUID, *, replayed: bool = False) -> InteractiveView:
        async with self.e._sessions()() as db:  # noqa: SLF001
            return await self.view_of(db, await self._fresh(db, rid), replayed=replayed)

    async def resume(self, user_id: uuid.UUID, game_id: str, idle_seconds: int) -> InteractiveView | None:
        """Partida abierta del jugador (para recuperarla tras cerrar el navegador). Si estuvo inactiva demasiado, se juega por él."""
        async with self.e._sessions()() as db:  # noqa: SLF001
            row = (
                await db.execute(
                    select(GameRound.id, GameRound.created_at).where(
                        GameRound.user_id == user_id, GameRound.game_id == game_id, GameRound.state.in_(OPEN_STATES)
                    )
                )
            ).first()
            if row is None:
                return None
            idle = (
                await db.execute(
                    text(
                        "SELECT GREATEST(:c, COALESCE((SELECT max(created_at) FROM game_round_actions WHERE round_id = :r), :c)) "
                        "< clock_timestamp() - make_interval(secs => :s)"
                    ),
                    {"c": row[1], "r": row[0], "s": idle_seconds},
                )
            ).scalar_one()
        if idle:
            await self.expire(row[0])
        else:
            await self._finish_if_needed(row[0], OpMeta(actor_type="system", actor_id="engine"))
        async with self.e._sessions()() as db:  # noqa: SLF001
            current = (
                await db.execute(
                    select(GameRound).where(
                        GameRound.user_id == user_id, GameRound.game_id == game_id, GameRound.state == "RESERVED"
                    )
                )
            ).scalar_one_or_none()
            return await self.view_of(db, current) if current is not None else None

    # ------------------------------------------------------------------------------------------ A) repartir
    async def start(
        self, user_id: uuid.UUID, request: BetRequest, key: str, meta: OpMeta | None = None
    ) -> InteractiveView:
        meta = meta or OpMeta(actor_type="player", actor_id=str(user_id))
        if not KEY_RE.fullmatch(key):
            raise InvalidBet("clave de idempotencia no valida", code="idempotency_key_invalid")
        try:
            rid, replayed = await self.e._transact(lambda db: self._start_tx(db, user_id, request, key, meta))  # noqa: SLF001
        except (InsufficientFunds, BusinessRejection, NotEligible, InvalidBet, GameUnavailable, OpenRoundExists) as exc:
            await self.e._audit_rejection(user_id, getattr(exc, "code", type(exc).__name__), meta, request.game_id)  # noqa: SLF001
            raise
        await self._finish_if_needed(
            rid, meta
        )  # Blackjack natural o del crupier: se liquida de inmediato (otra transacción)
        return await self._view_in_new_session(rid, replayed=replayed)

    async def _start_tx(
        self, db: AsyncSession, user_id: uuid.UUID, req: BetRequest, key: str, meta: OpMeta
    ) -> tuple[uuid.UUID, bool]:
        e = self.e
        await ledger.lock_wallet(db, user_id)
        game = e.registry.latest(req.game_id, req.variant_id)
        if game is None or not isinstance(game, InteractiveGame):
            raise GameUnavailable("juego o variante desconocidos")
        if not e.fair:
            raise GameUnavailable("este juego exige el compromiso de semilla (D-06)")
        try:
            parsed = game.parse_params(req.params)
        except (ValidationError, ValueError) as exc:
            raise InvalidBet("parametros de apuesta no validos") from exc
        normalized = parsed.model_dump(mode="json")
        fingerprint = request_fingerprint(req.game_id, req.variant_id, req.bet, normalized)
        existing = (
            await db.execute(select(GameRound).where(GameRound.user_id == user_id, GameRound.idempotency_key == key))
        ).scalar_one_or_none()
        if existing is not None:
            if bytes(existing.request_fingerprint) != fingerprint:
                raise IdempotencyConflict("la clave ya se uso con otra apuesta")
            return existing.id, True
        gv, _cat = await e._published(db, game)  # noqa: SLF001
        if not game.spec.min_bet <= req.bet <= game.spec.max_bet:
            raise InvalidBet(
                f"la apuesta debe estar entre {game.spec.min_bet} y {game.spec.max_bet}", code="bet_out_of_range"
            )
        try:
            game.validate_bet(req.bet)
        except ValueError as exc:
            raise InvalidBet(str(exc), code="bet_invalid") from exc
        open_id = (
            await db.execute(
                select(GameRound.id).where(
                    GameRound.user_id == user_id,
                    GameRound.game_id == game.spec.game_id,
                    GameRound.state.in_(OPEN_STATES),
                )
            )
        ).scalar_one_or_none()
        if open_id is not None:
            raise OpenRoundExists("ya tienes una partida abierta", round_id=str(open_id))
        required = game.required_balance(req.bet)
        if required > req.bet and await self._available(db, user_id) < required:
            raise InsufficientFunds(f"para este juego necesitas {required} creditos disponibles")
        rid = round_id_for(user_id, key)
        seed = await e._ensure_seed(db, user_id, meta)  # noqa: SLF001
        nonce = await fs.take_nonce(db, seed.id)
        await db.execute(
            insert(GameRound).values(
                fairness_seed_id=seed.id, nonce=nonce, id=rid, user_id=user_id, game_version_id=gv.id, game_id=gv.game_id,
                variant_id=gv.variant_id, rules_version=gv.rules_version, paytable_version=gv.paytable_version, state="CREATED",
                bet=req.bet, params=normalized, idempotency_key=key, request_fingerprint=fingerprint,
            )
        )  # fmt: skip
        await e._set_state(db, rid, "VALIDATED")  # noqa: SLF001
        await ledger.post(db, service.build_reserve(user_id, req.bet, rid, key=f"reserve:{rid}", meta=meta))
        await e._set_state(db, rid, "RESERVED")  # noqa: SLF001
        await e._audit(  # noqa: SLF001
            db, user_id, "game.round_reserved", rid, meta,
            {"round_id": str(rid), "game_id": gv.game_id, "variant_id": gv.variant_id, "game_version": gv.game_version,
             "rules_version": gv.rules_version, "paytable_version": gv.paytable_version, "bet": req.bet},
        )  # fmt: skip
        await self._build(
            db, await self._fresh(db, rid)
        )  # comprueba aquí (misma transacción) que la semilla se puede abrir
        return rid, False

    # ------------------------------------------------------------------------------------------ B) decidir
    async def act(
        self, user_id: uuid.UUID, round_id: uuid.UUID, action: str, step: int, meta: OpMeta | None = None
    ) -> InteractiveView:
        meta = meta or OpMeta(actor_type="player", actor_id=str(user_id))
        replayed = await self.e._transact(
            lambda db: self._act_tx(db, user_id, round_id, action, step, meta, auto=False)
        )  # noqa: SLF001
        await self._finish_if_needed(
            round_id, meta
        )  # si la partida quedó determinada, se liquida (otras transacciones)
        return replace(await self._view_in_new_session(round_id), replayed=replayed)

    async def _act_tx(
        self, db: AsyncSession, user_id: uuid.UUID, rid: uuid.UUID, action: str, step: int, meta: OpMeta, *, auto: bool
    ) -> bool:
        """Registra UNA decisión (y su apuesta adicional, si la hay). Devuelve True si era una repetición."""
        await ledger.lock_wallet(db, user_id)
        row = (
            await db.execute(
                select(GameRound)
                .where(GameRound.id == rid, GameRound.user_id == user_id)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if row is None:
            raise RoundNotFound("la ronda no existe")  # una partida ajena se trata IGUAL que una inexistente (BOLA)
        done = await self._actions(db, rid)
        if step < len(done):  # petición repetida: misma acción = mismo resultado; otra distinta = conflicto
            if done[step] == action:
                return True
            raise RoundStateError("esa decision ya se aplico con otra accion", code="action_conflict")
        if row.state != "RESERVED":
            raise RoundStateError("la partida ya termino", code="round_finished")
        if step > len(done):
            raise RoundStateError("el numero de paso no corresponde", code="step_mismatch")
        _game, _params, _trace, state = await self._build(db, row)
        if not state.accepts(action, auto=auto):
            raise IllegalAction("esa accion no esta permitida ahora")
        before = len(state.wagers)
        state.apply(action)
        persisted = await self._wagers(db, rid)
        for index, (kind, hand, amount) in enumerate(
            state.wagers[before:], start=1
        ):  # 0 ó 1: un asiento por transacción
            seq = len(persisted) + index
            res_id = uuid.uuid5(rid, f"wager:{seq}")
            await ledger.post(
                db, service.build_reserve(user_id, amount, res_id, key=f"reserve:{res_id}", meta=meta)
            )  # sin saldo: nada se aplica
            await db.execute(
                text(
                    "INSERT INTO game_round_wagers (reservation_id, round_id, seq, kind, hand, amount) VALUES (:res, :r, :s, :k, :h, :a)"
                ),
                {"res": res_id, "r": rid, "s": seq, "k": kind, "h": hand, "a": amount},
            )
        await db.execute(
            text("INSERT INTO game_round_actions (round_id, seq, action, auto) VALUES (:r, :s, :a, :auto)"),
            {"r": rid, "s": len(done), "a": action, "auto": auto},
        )
        await self.e._audit(  # noqa: SLF001
            db,
            user_id,
            "game.round_action",
            rid,
            meta,
            {"round_id": str(rid), "step": len(done), "action": action, "auto": auto},
        )
        return False

    # ------------------------------------------------------------------------------------------ C) liquidar (por pasos, reanudable)
    async def _finish_if_needed(self, rid: uuid.UUID, meta: OpMeta) -> None:
        """Si la partida está determinada (todas las manos resueltas) o la liquidación quedó a medias, la completa."""
        async with self.e._sessions()() as db:  # noqa: SLF001
            row = (await db.execute(select(GameRound).where(GameRound.id == rid))).scalar_one_or_none()
            if row is None or row.state not in OPEN_STATES:
                return
            owner = row.user_id
            if row.state == "RESERVED":
                _g, _p, _t, state = await self._build(db, row)
                if not state.finished:
                    return
        for _ in range(12):  # como mucho: 3 apuestas adicionales + la inicial (+ margen)
            if await self.e._transact(lambda db: self._settle_step(db, owner, rid, meta)):  # noqa: SLF001
                return
        raise RoundStateError("la liquidacion no termino", code="settlement_incomplete")

    async def _settle_step(self, db: AsyncSession, owner: uuid.UUID, rid: uuid.UUID, meta: OpMeta) -> bool:
        """UNA transacción de la liquidación. Devuelve True cuando la ronda queda SETTLED."""
        e = self.e
        await ledger.lock_wallet(db, owner)
        row = (
            await db.execute(
                select(GameRound).where(GameRound.id == rid).with_for_update().execution_options(populate_existing=True)
            )
        ).scalar_one()
        if row.state == "SETTLED":
            return True
        if row.state not in OPEN_STATES:
            raise RoundStateError("la ronda no se puede liquidar", code="round_finished")
        gv = await self._version(db, row)
        payout = row.payout
        if row.state == "RESERVED":  # primer paso: se fija el resultado (una sola vez) y empieza la liquidación
            game, _params, trace, state = await self._build(db, row)
            if not state.finished:
                raise RoundStateError("la partida no ha terminado", code="round_open")
            raw = json.loads(canonical(state.transcript()))
            payout = state.gross_payout()
            wagered = state.total_wagered()
            net = payout - wagered
            evaluation = {"outcome": _outcome_label(net), "details": state.evaluation_details(raw)}
            digest = round_digest(rid, bytes(gv.spec_hash), row.bet, dict(row.params), raw, evaluation, payout)
            await e._set_state(  # noqa: SLF001
                db, rid, "RUNNING", result=raw, evaluation=evaluation, payout=payout, net=net, result_digest=digest,
                rng_trace=[[n, v] for n, v in trace], wagered=wagered,
            )  # fmt: skip
        wagers = await self._wagers(db, rid)
        closed = {
            r[0]
            for r in (
                await db.execute(
                    text(
                        "SELECT reservation_id FROM ledger_transactions WHERE reservation_id = ANY(:rs) AND type = 'bet_settle'"
                    ),
                    {"rs": [rid, *wagers]},
                )
            ).all()
        }
        pending = [w for w in wagers if w not in closed]
        if pending:  # primero las apuestas adicionales (pago 0): una por transacción
            await ledger.post(db, service.build_settle(owner, pending[0], 0, key=f"settle:{pending[0]}", meta=meta))
            return False
        if payout is None:
            raise RoundStateError("la ronda no tiene pago", code="round_open")
        await ledger.post(
            db, service.build_settle(owner, rid, payout, key=f"settle:{rid}", meta=meta)
        )  # la inicial, con el pago TOTAL
        await e._set_state(db, rid, "SETTLED", resolved_at=func.clock_timestamp())  # noqa: SLF001
        fresh = await self._fresh(db, rid)
        await e._audit(  # noqa: SLF001
            db, owner, "game.round_settled", rid, meta,
            {"round_id": str(rid), "game_id": row.game_id, "game_version": gv.game_version, "bet": row.bet,
             "wagered": fresh.wagered, "payout": payout, "net": fresh.net,
             "outcome": (fresh.evaluation or {}).get("outcome"), "result_digest": bytes(fresh.result_digest or b"").hex()},
        )  # fmt: skip
        return True

    # ------------------------------------------------------------------------------------------ D) abandono
    async def expire(self, round_id: uuid.UUID) -> InteractiveView | None:
        """Juega por el jugador (la acción de abandono del juego) y liquida: un abandono NUNCA cancela una pérdida."""
        async with self.e._sessions()() as db:  # noqa: SLF001
            row = (
                await db.execute(
                    select(GameRound.user_id, GameRound.state, GameRound.game_id, GameRound.variant_id).where(
                        GameRound.id == round_id
                    )
                )
            ).first()
        if row is None:
            raise RoundNotFound("la ronda no existe")
        owner, state0, game_id, variant_id = row
        meta = OpMeta(actor_type="system", actor_id="engine")
        if state0 not in OPEN_STATES:
            return None
        latest = self.e.registry.latest(game_id, variant_id)
        if isinstance(latest, InteractiveGame) and latest.timed:
            from app.modules.crash.service import CrashService  # noqa: PLC0415 - import tardío: evita ciclos

            await CrashService(self.e).expire(round_id)  # solo se cierra si el reloj del servidor ya lo determinó
            return await self._view_in_new_session(round_id)

        async def play_for_the_player(db: AsyncSession) -> None:
            for _ in range(8):  # como mucho una por mano
                current = await self._fresh(db, round_id)
                if current.state != "RESERVED":
                    return
                _g, _p, _t, state = await self._build(db, current)
                action = state.abandon_action()
                if state.finished or action is None:
                    return
                await self._act_tx(db, owner, round_id, action, len(await self._actions(db, round_id)), meta, auto=True)

        if state0 == "RESERVED":
            await self.e._transact(play_for_the_player)  # noqa: SLF001
        await self._finish_if_needed(round_id, meta)
        return await self._view_in_new_session(round_id)
