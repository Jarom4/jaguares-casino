"""Protocolo TEMPORAL de Crash (H10). La economía, la semilla, las acciones y la liquidación son las del motor
interactivo de H3; este módulo solo decide CUÁNDO, con un único reloj: el de PostgreSQL.

Línea de tiempo de una ronda
    t0 = created_at de la ronda (transacción de la apuesta)
    t0 .. t0+3 s            cuenta atrás (todavía no se puede cobrar)
    despegue = t0+3 s       el multiplicador es M(ms desde el despegue)
    cierre = despegue + at  `at` lo fija el punto de caída (o el auto-cobro, o el tope), decidido antes de apostar

Cobro. El instante que cuenta es `recv`: la LLEGADA de la solicitud al servidor, expresada en el reloj de PostgreSQL
(hora de la base menos lo que el propio servidor lleva con la solicitud, medido con su cronómetro monótono). Así, una
demora dentro del servidor (autenticación, límite de peticiones, esperar una conexión) no convierte en tardío un cobro
que llegó a tiempo. Mientras un cobro recibido está en curso, el cierre automático de esa ronda espera. Esto vale para
UNA réplica del backend (la del despliegue actual). Si recv < cierre, el cobro vale al multiplicador M(recv −
despegue). Si recv ≥ cierre y la ronda caía, el cobro llega tarde y se rechaza. Si el cierre era un auto-cobro o el
tope, se aplica ese. El navegador nunca envía el multiplicador ni la hora.

Registro. Una caída (o un auto-cobro) solo se REGISTRA pasados 2 s del cierre (`GRACE_MS`), para que un cobro recibido
a tiempo pero todavía en cola no pierda frente a una consulta posterior. Todo sale de la base de datos: un reinicio del
servidor no cambia ningún resultado. Perder la conexión no cancela la ronda: se cierra sola según estas reglas.
"""

import contextlib
import uuid
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta
from time import monotonic
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.game_engine.engine import BetRequest, Engine
from app.modules.game_engine.errors import RoundNotFound, RoundStateError
from app.modules.game_engine.interactive import OPEN_STATES
from app.modules.game_engine.models import GameRound
from app.modules.games.crash import game as crash
from app.modules.wallet import ledger
from app.modules.wallet.service import OpMeta

_SYSTEM = OpMeta(actor_type="system", actor_id="engine")
_IN_FLIGHT: Counter[uuid.UUID] = Counter()  # cobros recibidos que aún no terminan (una sola réplica)


@contextlib.contextmanager
def cashout_in_flight(rid: uuid.UUID) -> Iterator[float]:
    """Marca que llegó un cobro de esta ronda y entrega el instante monótono de llegada. No decide nada: solo hace que
    el cierre automático espere a que el cobro se atienda."""
    arrived = monotonic()
    _IN_FLIGHT[rid] += 1
    try:
        yield arrived
    finally:
        _IN_FLIGHT[rid] -= 1
        if _IN_FLIGHT[rid] <= 0:
            del _IN_FLIGHT[rid]


@dataclass(frozen=True)
class CrashView:
    id: uuid.UUID
    state: str
    phase: str  # countdown | flying | closing | finished | cancelled
    bet: int
    auto_cashout_x100: int | None
    elapsed_ms: int  # desde el despegue según el servidor (negativo durante la cuenta atrás)
    multiplier_x100: int | None  # el actual, solo en vuelo
    crash_x100: int | None  # NUNCA antes de que la ronda haya caído o esté cerrada
    cashed_x100: int | None
    close: str | None
    payout: int | None
    net: int | None
    created_at: datetime
    replayed: bool
    fairness_commitment: str | None
    nonce: int | None
    seed_revealed: bool


class CrashService:
    def __init__(self, engine: Engine) -> None:
        self.e = engine
        self.rounds = engine.interactive

    async def _clock(self) -> datetime:
        async with self.e._sessions()() as db:  # noqa: SLF001
            now: datetime = (await db.execute(text("SELECT clock_timestamp()"))).scalar_one()
        return now

    @staticmethod
    def _elapsed_ms(row: GameRound, at: datetime) -> int:
        delta = at - row.created_at
        return (delta.days * 86_400 + delta.seconds) * 1000 + delta.microseconds // 1000 - crash.COUNTDOWN_MS

    async def _row(
        self, db: AsyncSession, user_id: uuid.UUID | None, rid: uuid.UUID, *, lock: bool = False
    ) -> GameRound:
        q = select(GameRound).where(GameRound.id == rid, GameRound.game_id == crash.GAME_ID)
        if user_id is not None:
            q = q.where(GameRound.user_id == user_id)
        if lock:
            q = q.with_for_update()
        row = (await db.execute(q.execution_options(populate_existing=True))).scalar_one_or_none()
        if row is None:
            raise RoundNotFound("la ronda no existe")  # ajena o inexistente: la misma respuesta
        return row

    async def _crash_state(self, db: AsyncSession, row: GameRound) -> crash.CrashState:
        _game, _params, _trace, state = await self.rounds._build(db, row)  # noqa: SLF001
        if not isinstance(state, crash.CrashState):
            raise RoundNotFound("la ronda no existe")
        return state

    # ------------------------------------------------------------------------------------------ apostar
    async def start(
        self, user_id: uuid.UUID, bet: int, auto_cashout_x100: int | None, key: str, meta: OpMeta
    ) -> CrashView:
        request = BetRequest(
            game_id=crash.GAME_ID, variant_id=crash.VARIANT_ID, bet=bet,
            params={"auto_cashout_x100": auto_cashout_x100},
        )  # fmt: skip
        started = await self.rounds.start(user_id, request, key, meta)
        return await self.state(user_id, started.id, replayed=started.replayed)

    # ------------------------------------------------------------------------------------------ cierre por reloj
    async def settle_if_due(self, rid: uuid.UUID) -> None:
        """Registra el cierre automático si ya pasó (cierre + margen) y completa la liquidación. Idempotente."""
        now = await self._clock()
        async with self.e._sessions()() as db:  # noqa: SLF001
            row = await self._row(db, None, rid)
            owner, state_name = row.user_id, row.state
        if state_name not in OPEN_STATES:
            return

        async def close_round(db: AsyncSession) -> None:
            await ledger.lock_wallet(db, owner)
            current = await self._row(db, owner, rid, lock=True)
            if current.state != "RESERVED":
                return
            state = await self._crash_state(db, current)
            if state.finished or _IN_FLIGHT[rid]:  # un cobro ya recibido se atiende antes de cerrar solos
                return
            action, at = crash.closing(state.x, state.auto)
            if self._elapsed_ms(current, now) >= at + crash.GRACE_MS:
                await self.rounds._act_tx(db, owner, rid, action, 0, _SYSTEM, auto=True)  # noqa: SLF001

        if state_name == "RESERVED":
            await self.e._transact(close_round)  # noqa: SLF001
        await self.rounds._finish_if_needed(rid, _SYSTEM)  # noqa: SLF001

    async def expire(self, rid: uuid.UUID) -> None:
        await self.settle_if_due(rid)

    # ------------------------------------------------------------------------------------------ cobrar
    async def cashout(
        self, user_id: uuid.UUID, rid: uuid.UUID, meta: OpMeta, arrived: float | None = None
    ) -> CrashView:
        """`arrived`: instante monótono de LLEGADA de la solicitud (lo pone el servidor, jamás el cliente)."""
        arrived = monotonic() if arrived is None else arrived
        now = await self._clock()  # puede esperar una conexión libre: esa espera se descuenta a continuación
        received = now - timedelta(seconds=max(0.0, monotonic() - arrived))  # ANTES de esperar bloqueos

        async def op(db: AsyncSession) -> bool:
            await ledger.lock_wallet(db, user_id)
            row = await self._row(db, user_id, rid, lock=True)
            if await self.rounds._actions(db, rid):  # noqa: SLF001
                return True  # ya cerrada: la repetición devuelve el MISMO resultado, no cobra otra vez
            if row.state != "RESERVED":
                raise RoundStateError("la ronda ya termino", code="round_finished")
            state = await self._crash_state(db, row)
            elapsed = self._elapsed_ms(row, received)
            action, at = crash.closing(state.x, state.auto)
            if elapsed >= at:
                if action == "CRASH":
                    raise RoundStateError("el cobro llego despues de la caida", code="too_late")
            else:
                current = crash.multiplier_at(elapsed) if elapsed >= 0 else 0
                if current < crash.MIN_CASHOUT:
                    raise RoundStateError("todavia no se puede cobrar", code="too_early")
                action = f"CASHOUT:{current}"
            await self.rounds._act_tx(db, user_id, rid, action, 0, meta, auto=False)  # noqa: SLF001
            return False

        replayed = await self.e._transact(op)  # noqa: SLF001
        await self.rounds._finish_if_needed(rid, meta)  # noqa: SLF001
        return await self.state(user_id, rid, replayed=replayed)

    # ------------------------------------------------------------------------------------------ consultar
    async def state(self, user_id: uuid.UUID, rid: uuid.UUID, *, replayed: bool = False) -> CrashView:
        async with self.e._sessions()() as db:  # noqa: SLF001
            await self._row(db, user_id, rid)  # propiedad ANTES de tocar nada
        await self.settle_if_due(rid)
        now = await self._clock()
        async with self.e._sessions()() as db:  # noqa: SLF001
            row = await self._row(db, user_id, rid)
            base = await self.rounds.view_of(db, row)
            elapsed = self._elapsed_ms(row, now)
            phase, current, x, cashed, close = "cancelled", None, None, None, None
            auto = row.params.get("auto_cashout_x100")
            if row.state in ("RUNNING", "SETTLED") and row.result is not None:
                result: dict[str, Any] = dict(row.result)
                phase, x = "finished", result["crash_x100"]
                cashed, close = result["cashed_x100"], result["close"]
            elif row.state == "RESERVED":
                state = await self._crash_state(db, row)
                action, at = crash.closing(state.x, state.auto)
                if elapsed < 0:
                    phase = "countdown"
                elif elapsed < at:
                    phase, current = "flying", crash.multiplier_at(elapsed)
                else:  # determinada, a la espera del margen de registro
                    phase = "closing"
                    if action == "CRASH":
                        x = state.x  # ya cayó: ningún cobro recibido desde ahora puede valer
        settled = row.state == "SETTLED"
        return CrashView(
            id=rid, state=row.state, phase=phase, bet=row.bet, auto_cashout_x100=auto, elapsed_ms=elapsed,
            multiplier_x100=current, crash_x100=x, cashed_x100=cashed, close=close,
            payout=row.payout if settled else None, net=row.net if settled else None, created_at=row.created_at,
            replayed=replayed, fairness_commitment=base.fairness_commitment, nonce=base.nonce,
            seed_revealed=base.seed_revealed,
        )  # fmt: skip

    async def active(self, user_id: uuid.UUID) -> CrashView | None:
        async with self.e._sessions()() as db:  # noqa: SLF001
            rid = (
                await db.execute(
                    select(GameRound.id).where(
                        GameRound.user_id == user_id,
                        GameRound.game_id == crash.GAME_ID,
                        GameRound.state.in_(OPEN_STATES),
                    )
                )
            ).scalar_one_or_none()
        return None if rid is None else await self.state(user_id, rid)
