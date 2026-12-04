"""Motor de rondas (H3): apuesta -> reserva -> resultado -> pago -> liquidación, con máquina de estados, idempotencia,
auditoría y recuperación. Los créditos SOLO se mueven a través de la interfaz de H2 (`wallet.ledger.post` con las
solicitudes de `wallet.service.build_*`): el motor no escribe en `ledger_*` ni en `wallets` (hay una prueba estática y la
base de datos lo impone).

Flujo (cada paso numerado es UNA transacción de PostgreSQL):
  A) place_bet : [bloquea monedero] idempotencia -> versión publicada y habilitada -> validar parámetros y límites ->
                 ronda CREATED -> VALIDATED -> reserva en el ledger -> RESERVED -> auditoría -> COMMIT
  B) resolve   : [bloquea monedero y ronda] RESERVED -> RUNNING (resultado + evaluación + pago, escritos UNA vez) ->
                 liquidación en el ledger -> SETTLED -> auditoría -> COMMIT
  C) refund    : RESERVED -> REFUNDED (o FAILED si el juego falló): la reserva vuelve íntegra al disponible
El resultado se genera DENTRO de la transacción B y solo se devuelve tras el COMMIT: si algo falla antes, no existe
ningún resultado que pueda conocerse ni descartarse (no se puede «cancelar si pierdo»).
"""

import hashlib
import json
import logging
import re
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import func, insert, select, text, update
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.session import get_sessionmaker
from app.modules.audit import service as audit
from app.modules.game_engine import fairness_service as fs
from app.modules.game_engine.contract import Evaluation, Game, GameStatus, InteractiveGame
from app.modules.game_engine.errors import (
    FairnessUnavailable,
    GameExecutionError,
    GameUnavailable,
    InvalidBet,
    RoundNotFound,
    RoundStateError,
)
from app.modules.game_engine.fairness import SCHEME, SeededEntropy, TracedRng
from app.modules.game_engine.models import TERMINAL_STATES, FairnessSeed, GameCatalog, GameRound, GameVersion
from app.modules.game_engine.registry import GameRegistry, RegistryError, get_registry
from app.modules.game_engine.rng import OsEntropy, SecureRng, production_rng
from app.modules.wallet import ledger, service
from app.modules.wallet.errors import (
    BusinessRejection,
    IdempotencyConflict,
    InsufficientFunds,
    LedgerRejected,
    NotEligible,
    WalletBusy,
    WalletNotFound,
)
from app.modules.wallet.service import OpMeta

if TYPE_CHECKING:
    from app.modules.game_engine.interactive import InteractiveRounds

log = logging.getLogger("vogel.games")
T = TypeVar("T")

ROUND_NAMESPACE = uuid.UUID("5d0f4a8e-5b1c-4a47-9b0e-6a1f7c2d9e31")  # fijo: los id de ronda son deterministas
KEY_RE = re.compile(r"^[A-Za-z0-9_.:-]{8,64}$")
MAX_PAYOUT = 2**61  # tope técnico del pago bruto (la billetera exige además <= INT64_MAX // 4)


class BetRequest(BaseModel):
    """Solicitud del jugador. Solo INTENCIONES: ni versiones, ni probabilidades, ni pagos, ni resultados."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    game_id: str = Field(min_length=3, max_length=32)
    variant_id: str = Field(min_length=3, max_length=32)
    bet: int = Field(ge=1, le=2**53)
    params: dict[str, Any] = Field(default_factory=dict)


@dataclass(frozen=True)
class RoundView:
    id: uuid.UUID
    state: str
    game_id: str
    variant_id: str
    game_version: str
    rules_version: str
    paytable_version: str
    bet: int
    outcome: str | None
    result: dict[str, Any] | None
    payout: int | None
    net: int | None
    created_at: datetime
    resolved_at: datetime | None
    replayed: bool = False
    fairness_commitment: str | None = None  # compromiso (hex) de la semilla de la ronda
    nonce: int | None = None
    seed_revealed: bool = (
        False  # la semilla de la ronda ya fue revelada: la ronda es verificable de forma independiente
    )
    params: dict[str, Any] | None = None  # la selección que hizo el propio jugador
    wagered: int | None = None  # total apostado (apuesta inicial + adicionales); None = solo la apuesta inicial


def canonical(payload: Any) -> bytes:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode(
        "utf-8"
    )


def round_id_for(user_id: uuid.UUID, key: str) -> uuid.UUID:
    return uuid.uuid5(ROUND_NAMESPACE, f"{user_id}:{key}")


def request_fingerprint(game_id: str, variant_id: str, bet: int, params: dict[str, Any]) -> bytes:
    return hashlib.sha256(canonical({"g": game_id, "v": variant_id, "bet": bet, "p": params})).digest()


def round_digest(
    round_id: uuid.UUID,
    spec_hash: bytes,
    bet: int,
    params: dict[str, Any],
    result: dict[str, Any],
    evaluation: dict[str, Any],
    payout: int,
) -> bytes:
    """Huella del resultado: ata la ronda a la versión exacta del juego y a lo que ocurrió (tamper-evidence)."""
    return hashlib.sha256(
        canonical(
            {
                "round": str(round_id),
                "spec": spec_hash.hex(),
                "bet": bet,
                "params": params,
                "result": result,
                "evaluation": evaluation,
                "payout": payout,
            }  # fmt: skip
        )
    ).digest()


class Engine:
    def __init__(
        self,
        registry: GameRegistry,
        rng: SecureRng,
        *,
        allow_test_only: bool = False,
        maker: async_sessionmaker[AsyncSession] | None = None,
        fairness: bool = False,
        max_rounds_per_seed: int = fs.MAX_ROUNDS_PER_SEED,
    ) -> None:
        self._registry = registry
        self._rng = rng
        self._fair = fairness  # D-06: resultados derivados de la semilla comprometida (siempre activo en producción)
        self._max_seed_rounds = max_rounds_per_seed
        self._seed_entropy = OsEntropy()  # las semillas SOLO salen de os.urandom
        self._allow_test_only = allow_test_only
        self._maker = maker

    @property
    def rng(self) -> SecureRng:
        return self._rng

    @property
    def fair(self) -> bool:
        return self._fair

    @property
    def interactive(self) -> "InteractiveRounds":
        from app.modules.game_engine.interactive import InteractiveRounds  # noqa: PLC0415 - evita el ciclo de importación

        return InteractiveRounds(self)

    @property
    def registry(self) -> GameRegistry:
        return self._registry

    def _sessions(self) -> async_sessionmaker[AsyncSession]:
        return self._maker or get_sessionmaker()

    # ------------------------------------------------------------------------------------------ infraestructura
    async def _transact(self, fn: Callable[[AsyncSession], Awaitable[T]], *, retries: int = 3) -> T:
        """Ejecuta `fn` en una transacción y la confirma; reintenta (todo es idempotente) interbloqueos y esperas."""
        last: Exception | None = None
        for attempt in range(retries + 1):
            async with self._sessions()() as db:
                try:
                    result = await fn(db)
                    await db.commit()  # aquí se comprueban las restricciones diferidas (ledger y rondas)
                    return result
                except DBAPIError as exc:
                    await db.rollback()
                    state = ledger.sqlstate(exc)
                    if state in ledger.RETRYABLE_STATES:
                        last = exc
                        log.warning("juego_reintento", extra={"event": state, "attempt": attempt})
                        continue
                    if state in ledger.REJECTION_STATES:
                        raise LedgerRejected(ledger.message_of(exc), code=f"db_{state}") from exc
                    raise
                except Exception:
                    await db.rollback()
                    raise
        raise WalletBusy("el motor esta ocupado; reintenta con la misma clave") from last

    async def _audit(
        self, db: AsyncSession, user_id: uuid.UUID, action: str, round_id: uuid.UUID, meta: OpMeta, data: dict[str, Any]
    ) -> None:
        await audit.append(
            db,
            stream_id=f"rounds:{user_id}",
            actor_type=meta.actor_type,
            actor_id=meta.actor_id,
            action=action,
            entity_type="game_round",
            entity_id=str(round_id),
            ip=meta.ip,
            request_id=meta.request_id,
            data=data,
        )

    async def _audit_rejection(self, user_id: uuid.UUID, reason: str, meta: OpMeta, game_id: str) -> None:
        try:
            async with self._sessions()() as db:
                await audit.append(
                    db, stream_id=f"rounds:{user_id}", actor_type=meta.actor_type, actor_id=meta.actor_id,
                    action="game.bet_rejected", entity_type="game", entity_id=game_id, ip=meta.ip,
                    request_id=meta.request_id, data={"reason": reason},
                )  # fmt: skip
                await db.commit()
        except Exception:  # noqa: BLE001 - la auditoría del rechazo nunca convierte un rechazo en un fallo
            log.exception("juego_auditoria_de_rechazo_fallida")

    # ------------------------------------------------------------------------------------------ publicación (versionado)
    async def publish(self, db: AsyncSession, game: Game, *, enabled: bool = False) -> uuid.UUID:
        """Publica de forma INMUTABLE la especificación exacta. Idempotente; si la versión ya existe con otro contenido,
        falla: hay que crear una versión nueva (reglas o tabla de pagos)."""
        spec = game.spec
        digest = spec.spec_hash()
        values = {
            "game_id": spec.game_id, "variant_id": spec.variant_id, "game_version": spec.game_version,
            "rules_version": spec.rules_version, "paytable_version": spec.paytable_version, "name": spec.name,
            "min_bet": spec.min_bet, "max_bet": spec.max_bet, "instant": spec.instant,
            "spec": json.loads(spec.canonical_json()), "spec_hash": digest,
        }  # fmt: skip
        await db.execute(text(_PUBLISH_SQL), {**values, "spec": canonical(values["spec"]).decode()})
        row = (
            await db.execute(
                select(GameVersion).where(
                    GameVersion.game_id == spec.game_id,
                    GameVersion.variant_id == spec.variant_id,
                    GameVersion.game_version == spec.game_version,
                    GameVersion.rules_version == spec.rules_version,
                    GameVersion.paytable_version == spec.paytable_version,
                )
            )  # fmt: skip
        ).scalar_one()
        if bytes(row.spec_hash) != digest:
            raise RegistryError("esa version ya esta publicada con otra especificacion: crea una version nueva")
        await db.execute(
            text(
                "INSERT INTO game_catalog (game_id, variant_id, enabled, test_only) VALUES (:g, :v, :e, :t) "
                "ON CONFLICT (game_id, variant_id) DO NOTHING"
            ),
            {"g": spec.game_id, "v": spec.variant_id, "e": enabled, "t": spec.status == GameStatus.TEST_ONLY},
        )
        return row.id

    async def set_enabled(self, db: AsyncSession, game_id: str, variant_id: str, enabled: bool) -> None:
        await db.execute(
            update(GameCatalog)
            .where(GameCatalog.game_id == game_id, GameCatalog.variant_id == variant_id)
            .values(enabled=enabled, updated_at=func.now())
        )

    # ------------------------------------------------------------------------------------------ A) apostar
    async def place_bet(
        self, user_id: uuid.UUID, request: BetRequest, idempotency_key: str, meta: OpMeta | None = None
    ) -> RoundView:
        meta = meta or OpMeta(actor_type="player", actor_id=str(user_id))
        if not KEY_RE.fullmatch(idempotency_key):
            raise InvalidBet("clave de idempotencia no valida", code="idempotency_key_invalid")
        try:
            return await self._transact(lambda db: self._place_tx(db, user_id, request, idempotency_key, meta))
        except (InsufficientFunds, BusinessRejection, NotEligible, InvalidBet, GameUnavailable) as exc:
            await self._audit_rejection(user_id, getattr(exc, "code", type(exc).__name__), meta, request.game_id)
            raise

    async def _published(self, db: AsyncSession, game: Game) -> tuple[GameVersion, GameCatalog]:
        s = game.spec
        row = (
            await db.execute(
                select(GameVersion, GameCatalog)
                .join(
                    GameCatalog,
                    (GameCatalog.game_id == GameVersion.game_id) & (GameCatalog.variant_id == GameVersion.variant_id),
                )
                .where(
                    GameVersion.game_id == s.game_id,
                    GameVersion.variant_id == s.variant_id,
                    GameVersion.game_version == s.game_version,
                    GameVersion.rules_version == s.rules_version,
                    GameVersion.paytable_version == s.paytable_version,
                )
            )  # fmt: skip
        ).first()
        if row is None:
            raise GameUnavailable("el juego no esta publicado")
        gv, cat = row
        if bytes(gv.spec_hash) != s.spec_hash():
            raise GameUnavailable("la especificacion publicada no coincide con el codigo: se rechaza la ronda")
        if not cat.enabled or s.status == GameStatus.DISABLED:
            raise GameUnavailable("el juego no esta disponible")
        if s.status == GameStatus.TEST_ONLY and not (self._allow_test_only and cat.test_only):
            raise GameUnavailable("el juego no esta disponible")
        return gv, cat

    async def _place_tx(
        self, db: AsyncSession, user_id: uuid.UUID, req: BetRequest, key: str, meta: OpMeta
    ) -> RoundView:
        await ledger.lock_wallet(db, user_id)  # serializa al jugador; si no hay billetera -> WalletNotFound
        game = self._registry.latest(req.game_id, req.variant_id)
        if game is None:
            raise GameUnavailable("juego o variante desconocidos")
        if game.managed:
            raise InvalidBet("este juego se juega en sus mesas", code="interactive_game")
        if game.interactive:
            raise InvalidBet("este juego se juega por pasos", code="interactive_game")
        try:
            parsed = game.parse_params(req.params)
        except ValidationError as exc:
            raise InvalidBet("parametros de apuesta no validos") from exc
        except ValueError as exc:
            raise InvalidBet("parametros de apuesta no validos") from exc
        normalized = parsed.model_dump(mode="json")
        fingerprint = request_fingerprint(req.game_id, req.variant_id, req.bet, normalized)
        existing = (
            await db.execute(select(GameRound).where(GameRound.user_id == user_id, GameRound.idempotency_key == key))
        ).scalar_one_or_none()
        if existing is not None:
            if bytes(existing.request_fingerprint) != fingerprint:
                raise IdempotencyConflict("la clave ya se uso con otra apuesta")
            return await self._view(db, existing, replayed=True)
        gv, _cat = await self._published(db, game)
        if not game.spec.min_bet <= req.bet <= game.spec.max_bet:
            raise InvalidBet(
                f"la apuesta debe estar entre {game.spec.min_bet} y {game.spec.max_bet}", code="bet_out_of_range"
            )
        try:
            game.validate_stake(req.bet, parsed)
        except ValueError as exc:
            raise InvalidBet(str(exc), code="bet_invalid") from exc
        rid = round_id_for(user_id, key)
        seed_id: uuid.UUID | None = None
        nonce: int | None = None
        if self._fair:
            seed = await self._ensure_seed(db, user_id, meta)
            seed_id, nonce = seed.id, await fs.take_nonce(db, seed.id)
        await db.execute(
            insert(GameRound).values(
                fairness_seed_id=seed_id, nonce=nonce,
                id=rid, user_id=user_id, game_version_id=gv.id, game_id=gv.game_id, variant_id=gv.variant_id,
                rules_version=gv.rules_version, paytable_version=gv.paytable_version, state="CREATED", bet=req.bet,
                params=normalized, idempotency_key=key, request_fingerprint=fingerprint,
            )
        )  # fmt: skip
        await self._set_state(db, rid, "VALIDATED")
        await ledger.post(db, service.build_reserve(user_id, req.bet, rid, key=f"reserve:{rid}", meta=meta))
        await self._set_state(db, rid, "RESERVED")
        await self._audit(
            db, user_id, "game.round_reserved", rid, meta,
            {"round_id": str(rid), "game_id": gv.game_id, "variant_id": gv.variant_id, "game_version": gv.game_version,
             "rules_version": gv.rules_version, "paytable_version": gv.paytable_version, "bet": req.bet},
        )  # fmt: skip
        row = (await db.execute(select(GameRound).where(GameRound.id == rid))).scalar_one()
        return await self._view(db, row)

    async def _set_state(self, db: AsyncSession, rid: uuid.UUID, state: str, **values: Any) -> None:
        await db.execute(
            update(GameRound).where(GameRound.id == rid).values(state=state, updated_at=func.clock_timestamp(), **values)
            .execution_options(synchronize_session=False)
        )  # fmt: skip

    # ------------------------------------------------------------------------------------------ B) resolver y liquidar
    async def resolve(
        self, round_id: uuid.UUID, *, user_id: uuid.UUID | None = None, meta: OpMeta | None = None
    ) -> RoundView:
        owner = await self._owner(round_id, user_id)
        meta = meta or OpMeta(actor_type="system" if user_id is None else "player", actor_id=str(owner))
        try:
            return await self._transact(lambda db: self._resolve_tx(db, owner, round_id, meta))
        except GameExecutionError as exc:
            await self.refund(round_id, user_id=None, reason=exc.code, failed=True)  # sin créditos atrapados
            raise

    async def _owner(self, round_id: uuid.UUID, user_id: uuid.UUID | None) -> uuid.UUID:
        async with self._sessions()() as db:
            owner = (await db.execute(select(GameRound.user_id).where(GameRound.id == round_id))).scalar_one_or_none()
        if owner is None or (user_id is not None and owner != user_id):
            raise RoundNotFound("la ronda no existe")  # una ronda ajena se trata IGUAL que una inexistente (BOLA)
        return owner

    async def _resolve_tx(self, db: AsyncSession, owner: uuid.UUID, rid: uuid.UUID, meta: OpMeta) -> RoundView:
        await ledger.lock_wallet(db, owner)
        row = (
            await db.execute(
                select(GameRound).where(GameRound.id == rid).with_for_update().execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if row is None or row.user_id != owner:
            raise RoundNotFound("la ronda no existe")
        if row.state in TERMINAL_STATES:
            return await self._view(db, row, replayed=True)  # una ronda cerrada NUNCA se liquida otra vez
        if row.state != "RESERVED":
            raise RoundStateError(f"la ronda esta en {row.state} y no se puede resolver")
        gv = (await db.execute(select(GameVersion).where(GameVersion.id == row.game_version_id))).scalar_one()
        game = self._registry.get_exact(
            (gv.game_id, gv.variant_id, gv.game_version, gv.rules_version, gv.paytable_version)
        )
        if game is None or game.spec.spec_hash() != bytes(gv.spec_hash):
            raise GameUnavailable("la version exacta de esta ronda no esta disponible para resolverla")
        rng: SecureRng = self._rng
        trace: list[list[int]] | None = None
        if row.fairness_seed_id is not None and row.nonce is not None:
            seed_row = (
                await db.execute(
                    select(FairnessSeed)
                    .where(FairnessSeed.id == row.fairness_seed_id)
                    .execution_options(populate_existing=True)
                )
            ).scalar_one()
            rng = TracedRng(SeededEntropy(fs.unseal(seed_row), row.nonce))  # FairnessUnavailable -> se falla cerrado
        elif self._fair:
            raise FairnessUnavailable("la ronda no tiene semilla comprometida")
        try:  # el código del juego es la única parte «externa» del motor: cualquier fallo = reembolso + FAILED
            params = game.parse_params(dict(row.params))
            raw = json.loads(canonical(game.draw(params, rng)))
            evaluation = game.evaluate(params, raw)
            gross = game.payout(row.bet, params, evaluation)
            eval_json = json.loads(canonical(evaluation.model_dump(mode="json")))
            if isinstance(gross, bool) or not isinstance(gross, int) or not 0 <= gross <= MAX_PAYOUT:
                raise ValueError("pago bruto invalido")
        except Exception as exc:  # noqa: BLE001
            raise GameExecutionError("el juego produjo un resultado invalido") from exc
        net = gross - row.bet
        if isinstance(rng, TracedRng):
            trace = [[n, v] for n, v in rng.trace]
        digest = round_digest(rid, bytes(gv.spec_hash), row.bet, dict(row.params), raw, eval_json, gross)
        await self._set_state(
            db,
            rid,
            "RUNNING",
            result=raw,
            evaluation=eval_json,
            payout=gross,
            net=net,
            result_digest=digest,
            **({"rng_trace": trace} if trace is not None else {}),  # None se guardaría como JSON null, no como NULL
        )
        await ledger.post(db, service.build_settle(owner, rid, gross, key=f"settle:{rid}", meta=meta))
        await self._set_state(db, rid, "SETTLED", resolved_at=func.clock_timestamp())
        await self._audit(
            db, owner, "game.round_settled", rid, meta,
            {"round_id": str(rid), "game_id": gv.game_id, "game_version": gv.game_version, "bet": row.bet,
             "payout": gross, "net": net, "outcome": evaluation.outcome, "result_digest": digest.hex()},
        )  # fmt: skip
        fresh = (
            await db.execute(select(GameRound).where(GameRound.id == rid).execution_options(populate_existing=True))
        ).scalar_one()
        return await self._view(db, fresh)

    async def play(
        self, user_id: uuid.UUID, request: BetRequest, idempotency_key: str, meta: OpMeta | None = None
    ) -> RoundView:
        """Apostar y, si el juego es instantáneo, resolver. El resultado solo se entrega tras confirmar la liquidación."""
        placed = await self.place_bet(user_id, request, idempotency_key, meta)
        if placed.state != "RESERVED":
            return placed  # reintento de una ronda ya resuelta (SETTLED/REFUNDED/FAILED)
        game = self._registry.latest(request.game_id, request.variant_id)
        if game is None or not game.spec.instant:
            return placed
        return await self.resolve(placed.id, user_id=user_id, meta=meta)

    # ------------------------------------------------------------------------------------------ C) reembolsar / fallar
    async def refund(
        self, round_id: uuid.UUID, *, user_id: uuid.UUID | None = None, reason: str = "cancelled", failed: bool = False
    ) -> RoundView:
        owner = await self._owner(round_id, user_id)
        meta = OpMeta(actor_type="system", actor_id="engine")
        return await self._transact(lambda db: self._refund_tx(db, owner, round_id, reason, failed, meta))

    async def _refund_tx(
        self, db: AsyncSession, owner: uuid.UUID, rid: uuid.UUID, reason: str, failed: bool, meta: OpMeta
    ) -> RoundView:
        await ledger.lock_wallet(db, owner)
        row = (
            await db.execute(
                select(GameRound).where(GameRound.id == rid).with_for_update().execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()
        if row is None or row.user_id != owner:
            raise RoundNotFound("la ronda no existe")
        if row.state in TERMINAL_STATES:
            return await self._view(db, row, replayed=True)
        if row.game_id == "poker_mesas" and row.state == "RESERVED":
            raise RoundStateError("un asiento en una mesa no se reembolsa: se liquida", code="interactive_round")
        stepped = (
            await db.execute(
                text(
                    "SELECT 1 FROM game_round_actions WHERE round_id = :r UNION ALL SELECT 1 FROM game_round_wagers WHERE round_id = :r LIMIT 1"
                ),
                {"r": rid},
            )
        ).first()
        if (
            row.game_id == "poker"
            and (await db.execute(text("SELECT 1 FROM poker_hands WHERE round_id = :r LIMIT 1"), {"r": rid})).first()
        ):
            raise RoundStateError("una mesa de poker jugada no se reembolsa: se cierra", code="interactive_round")
        if stepped:  # una partida con decisiones o apuestas adicionales jamás se reembolsa: se completa (no se puede «cancelar si pierdo»)
            raise RoundStateError("las partidas por pasos no se reembolsan: se completan", code="interactive_round")
        has_reservation = (
            await db.execute(
                text("SELECT 1 FROM ledger_transactions WHERE type = 'bet_place' AND reservation_id = :r"), {"r": rid}
            )
        ).first()
        if has_reservation:
            await ledger.post(db, service.build_refund(owner, rid, key=f"refund:{rid}", meta=meta))
        # Una ronda que nunca llegó a reservar no puede "reembolsarse": se marca FAILED (sin créditos comprometidos).
        final = "FAILED" if failed or row.state in ("CREATED", "VALIDATED") else "REFUNDED"
        values: dict[str, Any] = {"resolved_at": func.clock_timestamp()}
        if final == "FAILED":
            values["failure_reason"] = reason[:200]
        await self._set_state(db, rid, final, **values)
        await self._audit(
            db, owner, "game.round_failed" if final == "FAILED" else "game.round_refunded", rid, meta,
            {"round_id": str(rid), "bet": row.bet, "reason": reason[:200]},
        )  # fmt: skip
        fresh = (
            await db.execute(select(GameRound).where(GameRound.id == rid).execution_options(populate_existing=True))
        ).scalar_one()
        return await self._view(db, fresh)

    async def recover_stuck(self, older_than_seconds: int) -> dict[str, int]:
        """Reembolsa las rondas abiertas con créditos reservados que superaron el plazo. Idempotente y seguro: el
        resultado se genera y se liquida en la MISMA transacción, así que una ronda abierta nunca tiene resultado."""
        async with self._sessions()() as db:
            ids = [
                (r[0], r[1:])
                for r in (
                    await db.execute(
                        text(
                            "SELECT r.id, r.game_id, r.variant_id, g.game_version, r.rules_version, r.paytable_version "
                            "FROM game_rounds r JOIN game_versions g ON g.id = r.game_version_id "
                            "WHERE r.state NOT IN ('SETTLED','REFUNDED','FAILED') "
                            "AND GREATEST(r.created_at, COALESCE((SELECT max(a.created_at) FROM game_round_actions a WHERE a.round_id = r.id), r.created_at), COALESCE((SELECT max(ph.last_action_at) FROM poker_hands ph WHERE ph.round_id = r.id), r.created_at), "
                            "COALESCE((SELECT GREATEST(ms.last_seen_at, mt.activity_at) FROM mp_seats ms JOIN mp_tables mt ON mt.id = ms.table_id WHERE ms.round_id = r.id), r.created_at)) "
                            "< clock_timestamp() - make_interval(secs => :s) ORDER BY r.created_at"
                        ),
                        {"s": older_than_seconds},
                    )
                ).all()
            ]
        done = {"refunded": 0, "failed": 0, "skipped": 0, "resolved": 0}
        for rid, key in ids:
            try:
                found = self.registry.get_exact(tuple(key))
                if found is not None and getattr(found, "external_result", False):
                    done["skipped"] += 1  # boleto deportivo: espera el resultado real (lo cierra el servicio deportivo)
                    continue
                if found is not None and found.managed:  # mesa retirada: nunca se liquida ni reembolsa sola
                    log.warning("ronda_retirada_abierta", extra={"event": "retired_round_open", "round": str(rid)})
                    done["skipped"] += 1
                    continue
                if isinstance(found, InteractiveGame):
                    await self.interactive.expire(rid)  # se juega por el jugador (se planta): jamás un reembolso
                    done["resolved"] += 1
                    continue
                view = await self.refund(rid, reason="timeout")
                done["failed" if view.state == "FAILED" else "refunded"] += 1
            except (RoundNotFound, WalletNotFound):
                done["skipped"] += 1
        return done

    # ------------------------------------------------------------------------------------------ D-06: compromiso y revelación
    async def _ensure_seed(self, db: AsyncSession, user_id: uuid.UUID, meta: OpMeta) -> FairnessSeed:
        """Semilla ACTIVA del jugador (la crea y publica su compromiso si no existe). Requiere el monedero bloqueado."""
        seed = await fs.get_active(db, user_id, lock=True)
        if seed is None:
            seed = await fs.create(db, user_id, 1, self._seed_entropy)
            await self._audit_seed(db, user_id, "fairness.committed", seed, meta)
        elif seed.next_nonce >= self._max_seed_rounds and not await fs.open_rounds(db, seed.id):
            revealed, seed = await fs.reveal_and_replace(db, user_id, self._seed_entropy)
            await self._audit_seed(db, user_id, "fairness.revealed", revealed, meta)
            await self._audit_seed(db, user_id, "fairness.committed", seed, meta)
        return seed

    async def _audit_seed(
        self, db: AsyncSession, user_id: uuid.UUID, action: str, seed: FairnessSeed, meta: OpMeta
    ) -> None:
        await audit.append(
            db, stream_id=f"rounds:{user_id}", actor_type=meta.actor_type, actor_id=meta.actor_id, action=action,
            entity_type="fairness_seed", entity_id=str(seed.id), ip=meta.ip, request_id=meta.request_id,
            data={"seed_index": seed.seed_index, "commitment": bytes(seed.commitment).hex(), "scheme": SCHEME},
        )  # fmt: skip

    async def commit_seed(self, user_id: uuid.UUID, meta: OpMeta | None = None) -> fs.SeedView:
        """Publica (si hace falta) y devuelve el compromiso vigente. Idempotente."""
        meta = meta or OpMeta(actor_type="player", actor_id=str(user_id))

        async def op(db: AsyncSession) -> fs.SeedView:
            await ledger.lock_wallet(db, user_id)
            return fs.view_of(await self._ensure_seed(db, user_id, meta))

        return await self._transact(op)

    async def rotate_seed(self, user_id: uuid.UUID, meta: OpMeta | None = None) -> tuple[fs.SeedView, fs.SeedView]:
        """Revela la semilla activa y compromete una nueva. Falla (sin efectos) si hay rondas abiertas con ella."""
        meta = meta or OpMeta(actor_type="player", actor_id=str(user_id))

        async def op(db: AsyncSession) -> tuple[fs.SeedView, fs.SeedView]:
            await ledger.lock_wallet(db, user_id)
            if await fs.get_active(db, user_id, lock=True) is None:
                first = await fs.create(db, user_id, 1, self._seed_entropy)
                await self._audit_seed(db, user_id, "fairness.committed", first, meta)
            revealed, fresh = await fs.reveal_and_replace(db, user_id, self._seed_entropy)
            await self._audit_seed(db, user_id, "fairness.revealed", revealed, meta)
            await self._audit_seed(db, user_id, "fairness.committed", fresh, meta)
            return fs.view_of(revealed), fs.view_of(fresh)

        return await self._transact(op)

    async def seeds(self, db: AsyncSession, user_id: uuid.UUID, limit: int = 20) -> list[fs.SeedView]:
        rows = (
            (
                await db.execute(
                    select(FairnessSeed)
                    .where(FairnessSeed.user_id == user_id)
                    .order_by(FairnessSeed.seed_index.desc())
                    .limit(max(1, min(limit, 50)))
                )
            )
            .scalars()
            .all()
        )
        return [fs.view_of(r) for r in rows]

    async def round_proof(self, db: AsyncSession, user_id: uuid.UUID, round_id: uuid.UUID) -> dict[str, Any]:
        """Paquete de verificación de UNA ronda. La semilla y la traza solo se entregan cuando la semilla ya fue revelada."""
        row = (
            await db.execute(select(GameRound).where(GameRound.id == round_id, GameRound.user_id == user_id))
        ).scalar_one_or_none()
        if row is None or row.fairness_seed_id is None:
            raise RoundNotFound("la ronda no existe")
        seed = (await db.execute(select(FairnessSeed).where(FairnessSeed.id == row.fairness_seed_id))).scalar_one()
        view = await self._view(db, row)
        proof: dict[str, Any] = {
            "scheme": SCHEME, "status": "revealed" if seed.state == "REVEALED" and row.state in TERMINAL_STATES else "committed",
            "round_id": str(row.id), "state": row.state, "seed_index": seed.seed_index, "commitment": bytes(seed.commitment).hex(),
            "nonce": row.nonce, "game_id": row.game_id, "variant_id": row.variant_id, "game_version": view.game_version,
            "rules_version": row.rules_version, "paytable_version": row.paytable_version, "bet": row.bet,
            "params": dict(row.params), "result": dict(row.result) if row.result is not None else None,
            "payout": row.payout, "seed": None, "rng_trace": None, "actions": None, "wagered": row.wagered,
        }  # fmt: skip
        if row.state in TERMINAL_STATES and row.result is not None and row.wagered is not None:  # solo rondas por pasos
            acts = (
                await db.execute(
                    text("SELECT action FROM game_round_actions WHERE round_id = :r ORDER BY seq"), {"r": row.id}
                )
            ).all()
            proof["actions"] = [a[0] for a in acts]
        if proof["status"] == "revealed" and seed.revealed_seed is not None and row.rng_trace is not None:
            proof["seed"] = bytes(seed.revealed_seed).hex()
            proof["rng_trace"] = [list(t) for t in row.rng_trace]
        return proof

    # ------------------------------------------------------------------------------------------ lecturas
    async def _view(self, db: AsyncSession, row: GameRound, *, replayed: bool = False) -> RoundView:
        gv = (
            await db.execute(select(GameVersion.game_version).where(GameVersion.id == row.game_version_id))
        ).scalar_one()
        public: dict[str, Any] | None = None
        outcome: str | None = None
        if row.result is not None and row.evaluation is not None:
            outcome = str(row.evaluation.get("outcome"))
            game = self._registry.get_exact((row.game_id, row.variant_id, gv, row.rules_version, row.paytable_version))
            if game is not None:
                public = game.public_view(dict(row.result), Evaluation(**row.evaluation))
            else:
                public = {"outcome": outcome, "result": dict(row.result)}
        commitment: str | None = None
        revealed = False
        if row.fairness_seed_id is not None:
            c, seed_state = (
                await db.execute(
                    select(FairnessSeed.commitment, FairnessSeed.state).where(FairnessSeed.id == row.fairness_seed_id)
                )
            ).one()
            commitment = bytes(c).hex()
            revealed = seed_state == "REVEALED"
        return RoundView(
            fairness_commitment=commitment, nonce=row.nonce, seed_revealed=revealed, params=dict(row.params), wagered=row.wagered,
            id=row.id, state=row.state, game_id=row.game_id, variant_id=row.variant_id, game_version=gv,
            rules_version=row.rules_version, paytable_version=row.paytable_version, bet=row.bet, outcome=outcome,
            result=public if row.state == "SETTLED" else None, payout=row.payout if row.state == "SETTLED" else None,
            net=row.net if row.state == "SETTLED" else None, created_at=row.created_at, resolved_at=row.resolved_at,
            replayed=replayed,
        )  # fmt: skip

    async def get_round(self, db: AsyncSession, user_id: uuid.UUID, round_id: uuid.UUID) -> RoundView:
        row = (
            await db.execute(select(GameRound).where(GameRound.id == round_id, GameRound.user_id == user_id))
        ).scalar_one_or_none()
        if row is None:
            raise RoundNotFound("la ronda no existe")
        return await self._view(db, row)

    async def history(
        self,
        db: AsyncSession,
        user_id: uuid.UUID,
        *,
        before: tuple[datetime, uuid.UUID] | None = None,
        limit: int = 20,
        game_id: str | None = None,
    ) -> list[RoundView]:
        limit = max(1, min(limit, 50))
        q = select(GameRound).where(GameRound.user_id == user_id)
        if game_id is not None:
            q = q.where(GameRound.game_id == game_id)
        if before is not None:
            q = q.where(
                (GameRound.created_at < before[0]) | ((GameRound.created_at == before[0]) & (GameRound.id < before[1]))
            )
        rows = (
            (await db.execute(q.order_by(GameRound.created_at.desc(), GameRound.id.desc()).limit(limit)))
            .scalars()
            .all()
        )
        return [await self._view(db, r) for r in rows]

    async def stats(self, db: AsyncSession, user_id: uuid.UUID, game_id: str) -> dict[str, int]:
        """Estadísticas personales DERIVADAS de las rondas reales (solo lectura; nunca de valores guardados aparte).
        Victoria = neto > 0, derrota = neto < 0, empate = neto 0; el total apostado incluye dobles y divisiones."""
        row = (
            await db.execute(
                text(
                    "SELECT count(*) FILTER (WHERE state = 'SETTLED'), "
                    "count(*) FILTER (WHERE state = 'SETTLED' AND net > 0), "
                    "count(*) FILTER (WHERE state = 'SETTLED' AND net < 0), "
                    "COALESCE(sum(COALESCE(wagered, bet)) FILTER (WHERE state = 'SETTLED'), 0), "
                    "COALESCE(sum(payout) FILTER (WHERE state = 'SETTLED'), 0), "
                    "COALESCE(sum(-net) FILTER (WHERE state = 'SETTLED' AND net < 0), 0), "
                    "COALESCE(sum(net) FILTER (WHERE state = 'SETTLED'), 0), "
                    "count(*) FILTER (WHERE state IN ('REFUNDED', 'FAILED')), "
                    "count(*) FILTER (WHERE state = 'SETTLED' AND net = 0) "
                    "FROM game_rounds WHERE user_id = :u AND game_id = :g"
                ),
                {"u": user_id, "g": game_id},
            )
        ).one()
        return {
            "played": int(row[0]), "wins": int(row[1]), "losses": int(row[2]), "total_bet": int(row[3]),
            "total_paid": int(row[4]), "total_lost": int(row[5]), "net": int(row[6]), "not_played": int(row[7]),
            "pushes": int(row[8]),
        }  # fmt: skip

    async def enabled_games(self, db: AsyncSession) -> set[tuple[str, str]]:
        """Variantes publicadas, habilitadas por el propietario y que no son herramientas de prueba."""
        rows = (
            await db.execute(text("SELECT game_id, variant_id FROM game_catalog WHERE enabled AND NOT test_only"))
        ).all()
        return {(r[0], r[1]) for r in rows}


_PUBLISH_SQL = (
    "INSERT INTO game_versions (game_id, variant_id, game_version, rules_version, paytable_version, name, min_bet, "
    "max_bet, instant, spec, spec_hash) VALUES (:game_id, :variant_id, :game_version, :rules_version, "
    ":paytable_version, :name, :min_bet, :max_bet, :instant, CAST(:spec AS jsonb), :spec_hash) "
    "ON CONFLICT (game_id, variant_id, game_version, rules_version, paytable_version) DO NOTHING"
)

_ENGINE: Engine | None = None


def get_engine() -> Engine:
    """Motor de PRODUCCIÓN: registro real, RNG criptográfico del sistema y juegos de prueba bloqueados."""
    global _ENGINE  # noqa: PLW0603
    if _ENGINE is None:
        _ENGINE = Engine(get_registry(), production_rng(), allow_test_only=False, fairness=True)
    return _ENGINE
