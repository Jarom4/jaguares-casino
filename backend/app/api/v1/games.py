"""Motor de juegos (/api/v1/games): catálogo, creación de rondas y consulta. El cliente solo envía INTENCIONES (juego,
variante, importe y parámetros de la apuesta) y consulta resultados AUTORIZADOS; nunca decide ni modifica nada.
El jugador siempre sale de la sesión (sin IDOR/BOLA); las rondas ajenas se tratan como inexistentes."""

import base64
import binascii
import uuid
from datetime import datetime
from typing import Any, Literal, NoReturn

from fastapi import APIRouter, Depends, Header, Path, Query
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Auth, current_auth, get_ctx, mutating_auth, parse_uuid
from app.api.v1.wallet import _raise as _raise_wallet
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import get_session
from app.modules.auth.service import Ctx
from app.modules.game_engine.contract import GameStatus
from app.modules.game_engine.engine import BetRequest, Engine, RoundView, get_engine
from app.modules.game_engine.errors import GameEngineError, OpenRoundExists
from app.modules.game_engine.interactive import InteractiveView
from app.modules.security import ratelimit
from app.modules.wallet.errors import LedgerError
from app.modules.wallet.service import OpMeta

router = APIRouter(prefix="/api/v1/games", tags=["games"])


class RoundFairness(BaseModel):
    commitment: str
    nonce: int
    seed_revealed: bool = False


class RoundOut(BaseModel):
    id: str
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
    replayed: bool
    fairness: RoundFairness | None = None
    params: dict[str, Any] | None = None
    wagered: int | None = None


class RoundsOut(BaseModel):
    items: list[RoundOut]
    next_before: str | None


class SeedOut(BaseModel):
    scheme: str
    seed_index: int
    state: str
    commitment: str
    next_nonce: int
    created_at: datetime
    revealed_at: datetime | None
    revealed_seed: str | None


class RotateOut(BaseModel):
    revealed: SeedOut
    active: SeedOut


class SeedsOut(BaseModel):
    items: list[SeedOut]


class ProofOut(BaseModel):
    scheme: str
    status: str
    round_id: str
    state: str
    seed_index: int
    commitment: str
    nonce: int
    game_id: str
    variant_id: str
    game_version: str
    rules_version: str
    paytable_version: str
    bet: int
    params: dict[str, Any]
    result: dict[str, Any] | None
    payout: int | None
    seed: str | None
    rng_trace: list[list[int]] | None
    actions: list[str] | None = None
    wagered: int | None = None


class CatalogItem(BaseModel):
    game_id: str
    variant_id: str
    name: str
    game_version: str
    rules_version: str
    paytable_version: str
    min_bet: int
    max_bet: int
    instant: bool
    description: str
    info: dict[str, Any] = Field(default_factory=dict)


class BetIn(BaseModel):
    model_config = {"extra": "forbid"}
    variant_id: str = Field(min_length=3, max_length=32, pattern=r"^[a-z][a-z0-9_]{2,31}$")
    bet: int = Field(strict=True, ge=1, le=2**53)
    params: dict[str, Any] = Field(default_factory=dict, max_length=16)


def _out(v: RoundView) -> RoundOut:
    return RoundOut(
        id=str(v.id), state=v.state, game_id=v.game_id, variant_id=v.variant_id, game_version=v.game_version,
        rules_version=v.rules_version, paytable_version=v.paytable_version, bet=v.bet, outcome=v.outcome,
        result=v.result, payout=v.payout, net=v.net, created_at=v.created_at, resolved_at=v.resolved_at, replayed=v.replayed,
        params=v.params, wagered=v.wagered,
        fairness=RoundFairness(commitment=v.fairness_commitment, nonce=v.nonce, seed_revealed=v.seed_revealed)
        if v.fairness_commitment is not None and v.nonce is not None else None,
    )  # fmt: skip


def _raise(exc: Exception) -> NoReturn:
    if isinstance(exc, OpenRoundExists):
        raise AppError(409, exc.code, _public_message(exc), extra={"round_id": exc.round_id}) from exc
    if isinstance(exc, GameEngineError):
        raise AppError(
            exc.status if exc.status in (503,) or exc.status < 500 else 500, exc.code, _public_message(exc)
        ) from exc
    if isinstance(exc, LedgerError):
        _raise_wallet(exc)
    raise exc


def _public_message(exc: GameEngineError) -> str:
    # Mensajes genéricos y estables: nada interno (rutas, SQL, estados del generador, etc.).
    return {
        "game_unavailable": "Ese juego no está disponible.",
        "invalid_bet": "La apuesta no es válida.",
        "bet_out_of_range": "El importe de la apuesta está fuera de los límites del juego.",
        "idempotency_key_invalid": "La clave de idempotencia no es válida.",
        "round_not_found": "Ronda no encontrada.",
        "round_state_invalid": "La ronda no admite esa operación en su estado actual.",
        "game_failed": "La ronda no pudo completarse; tu apuesta fue devuelta.",
        "illegal_action": "Esa decisión no está permitida ahora.",
        "action_conflict": "Esa decisión ya se aplicó con otra acción.",
        "round_finished": "La partida ya terminó.",
        "step_mismatch": "El paso no corresponde al estado actual de la partida.",
        "open_round_exists": "Ya tienes una partida abierta: termínala antes de repartir otra.",
        "bet_invalid": "El importe de la apuesta no es válido para este juego (revisa el múltiplo permitido).",
        "interactive_game": "Este juego se juega por pasos.",
        "fairness_unavailable": "La verificación de resultados no está disponible; reintenta más tarde.",
        "seed_has_open_rounds": "Hay rondas abiertas con la semilla actual; vuelve a intentarlo al terminarlas.",
    }.get(exc.code, "No se pudo completar la operación.")


def _key(key: str | None) -> str:
    if not key:
        raise AppError(400, "idempotency_key_required", "Falta la cabecera Idempotency-Key.")
    return key


async def _limit(auth: Auth, op: str, limit: int, window: int) -> None:
    await ratelimit.hit(f"games:{op}:{auth.user.id}", limit=limit, window_seconds=window)


@router.get("", response_model=list[CatalogItem])
async def catalog(
    auth: Auth = Depends(current_auth), engine: Engine = Depends(get_engine), db: AsyncSession = Depends(get_session)
) -> list[CatalogItem]:
    """Solo juegos DISPONIBLES y HABILITADOS (las herramientas de prueba y los desactivados nunca se listan)."""
    await _limit(auth, "read", 240, 60)
    enabled = await engine.enabled_games(db)
    out: list[CatalogItem] = []
    for game in engine.registry.all():
        s = game.spec
        if s.status != GameStatus.AVAILABLE or game.managed or (s.game_id, s.variant_id) not in enabled:
            continue  # las apuestas deportivas (managed) tienen su propio módulo
        info = game.public_info()
        out.append(
            CatalogItem(
            game_id=s.game_id, variant_id=s.variant_id, name=s.name, game_version=s.game_version,
            rules_version=s.rules_version, paytable_version=s.paytable_version, min_bet=s.min_bet, max_bet=s.max_bet,
            instant=s.instant, description=s.description, info=info,
            )
        )  # fmt: skip
    return out


@router.post("/{game_id}/rounds", response_model=RoundOut)
async def create_round(
    body: BetIn,
    game_id: str = Path(min_length=3, max_length=32, pattern=r"^[a-z][a-z0-9_]{2,31}$"),
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    engine: Engine = Depends(get_engine),
) -> RoundOut:
    """Apuesta y, si el juego es instantáneo, resultado autorizado en la misma respuesta (tras confirmar la liquidación)."""
    await _limit(auth, "bet", 60, 60)
    key = _key(idempotency_key)
    meta = OpMeta(ip=ctx.ip, request_id=ctx.request_id, actor_type="player", actor_id=str(auth.user.id))
    try:
        view = await engine.play(
            auth.user.id,
            BetRequest(game_id=game_id, variant_id=body.variant_id, bet=body.bet, params=body.params),
            key,
            meta,
        )
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return _out(view)


@router.get("/rounds", response_model=RoundsOut)
async def my_rounds(
    limit: int = Query(default=20, ge=1, le=50),
    before: str | None = Query(default=None, max_length=120),
    game_id: str | None = Query(default=None, pattern=r"^[a-z][a-z0-9_]{2,31}$"),
    auth: Auth = Depends(current_auth),
    engine: Engine = Depends(get_engine),
    db: AsyncSession = Depends(get_session),
) -> RoundsOut:
    await _limit(auth, "read", 240, 60)
    cursor: tuple[datetime, uuid.UUID] | None = None
    if before:
        try:
            ts, rid = base64.urlsafe_b64decode(before.encode()).decode().split("|")
            cursor = (datetime.fromisoformat(ts), uuid.UUID(rid))
        except (ValueError, binascii.Error, UnicodeDecodeError) as exc:
            raise AppError(422, "invalid_request", "Solicitud no válida.") from exc
    views = await engine.history(db, auth.user.id, before=cursor, limit=limit, game_id=game_id)
    nxt = None
    if len(views) == limit:
        last = views[-1]
        nxt = base64.urlsafe_b64encode(f"{last.created_at.isoformat()}|{last.id}".encode()).decode()
    return RoundsOut(items=[_out(v) for v in views], next_before=nxt)


class StatsOut(BaseModel):
    played: int
    wins: int
    losses: int
    total_bet: int
    total_paid: int
    total_lost: int
    net: int
    not_played: int
    pushes: int = 0


@router.get("/{game_id}/stats", response_model=StatsOut)
async def my_stats(
    game_id: str = Path(min_length=3, max_length=32, pattern=r"^[a-z][a-z0-9_]{2,31}$"),
    auth: Auth = Depends(current_auth),
    engine: Engine = Depends(get_engine),
    db: AsyncSession = Depends(get_session),
) -> StatsOut:
    """Estadísticas personales de un juego, calculadas en cada consulta a partir de las rondas reales."""
    await _limit(auth, "read", 240, 60)
    return StatsOut(**await engine.stats(db, auth.user.id, game_id))


@router.get("/rounds/{round_id}", response_model=RoundOut)
async def get_round(
    round_id: str,
    auth: Auth = Depends(current_auth),
    engine: Engine = Depends(get_engine),
    db: AsyncSession = Depends(get_session),
) -> RoundOut:
    await _limit(auth, "read", 240, 60)
    try:
        view = await engine.get_round(db, auth.user.id, parse_uuid(round_id))
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return _out(view)


# ------------------------------------------------------------------------------------------------ D-06: compromiso y revelación
def _seed_out(v: Any) -> SeedOut:
    return SeedOut(
        scheme="vogel-rng-v1", seed_index=v.seed_index, state=v.state, commitment=v.commitment, next_nonce=v.next_nonce,
        created_at=v.created_at, revealed_at=v.revealed_at, revealed_seed=v.revealed_seed,
    )  # fmt: skip


def _meta(ctx: Ctx, auth: Auth) -> OpMeta:
    return OpMeta(ip=ctx.ip, request_id=ctx.request_id, actor_type="player", actor_id=str(auth.user.id))


@router.post("/fairness/commit", response_model=SeedOut)
async def commit_seed(
    ctx: Ctx = Depends(get_ctx), auth: Auth = Depends(mutating_auth), engine: Engine = Depends(get_engine)
) -> SeedOut:
    """Publica (si no existe) y devuelve el compromiso de la semilla del servidor. La semilla NUNCA se envía mientras está activa."""
    await _limit(auth, "fairness", 30, 60)
    try:
        return _seed_out(await engine.commit_seed(auth.user.id, _meta(ctx, auth)))
    except Exception as exc:  # noqa: BLE001
        _raise(exc)


@router.post("/fairness/rotate", response_model=RotateOut)
async def rotate_seed(
    ctx: Ctx = Depends(get_ctx), auth: Auth = Depends(mutating_auth), engine: Engine = Depends(get_engine)
) -> RotateOut:
    """Revela la semilla actual (si no hay rondas abiertas con ella) y compromete otra nueva."""
    await _limit(auth, "fairness", 30, 60)
    try:
        revealed, active = await engine.rotate_seed(auth.user.id, _meta(ctx, auth))
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return RotateOut(revealed=_seed_out(revealed), active=_seed_out(active))


@router.get("/fairness/seeds", response_model=SeedsOut)
async def my_seeds(
    limit: int = Query(default=20, ge=1, le=50),
    auth: Auth = Depends(current_auth),
    engine: Engine = Depends(get_engine),
    db: AsyncSession = Depends(get_session),
) -> SeedsOut:
    await _limit(auth, "read", 240, 60)
    return SeedsOut(items=[_seed_out(v) for v in await engine.seeds(db, auth.user.id, limit)])


@router.get("/fairness/rounds/{round_id}", response_model=ProofOut)
async def round_proof(
    round_id: str,
    auth: Auth = Depends(current_auth),
    engine: Engine = Depends(get_engine),
    db: AsyncSession = Depends(get_session),
) -> ProofOut:
    """Paquete de verificación de la ronda. `seed` y `rng_trace` solo aparecen cuando la semilla ya fue revelada."""
    await _limit(auth, "read", 240, 60)
    try:
        return ProofOut(**await engine.round_proof(db, auth.user.id, parse_uuid(round_id)))
    except Exception as exc:  # noqa: BLE001
        _raise(exc)


# ------------------------------------------------------------------------------------------------ juegos por pasos (Blackjack)
class HandBetIn(BaseModel):
    """Repartir: solo el importe. Las cartas, el orden de la baraja y las reglas los decide el servidor."""

    model_config = {"extra": "forbid"}
    variant_id: str = Field(min_length=3, max_length=32, pattern=r"^[a-z][a-z0-9_]{2,31}$")
    bet: int = Field(strict=True, ge=1, le=2**53)


class ActionIn(BaseModel):
    """Una decisión del jugador. `step` = número de decisiones ya aplicadas (evita repetir o saltarse pasos)."""

    model_config = {"extra": "forbid"}
    action: Literal["HIT", "STAND", "DOUBLE", "SPLIT", "CALL", "FOLD"]
    step: int = Field(strict=True, ge=0, le=200)


class HandRoundOut(BaseModel):
    id: str
    game_id: str
    variant_id: str
    state: str
    phase: str
    step: int
    bet: int
    wagered: int
    legal: list[str]
    view: dict[str, Any]
    payout: int | None
    net: int | None
    created_at: datetime
    resolved_at: datetime | None
    replayed: bool
    fairness: RoundFairness | None = None
    game_version: str
    rules_version: str
    paytable_version: str


class ActiveHandOut(BaseModel):
    round: HandRoundOut | None


def _hand_out(v: InteractiveView) -> HandRoundOut:
    return HandRoundOut(
        id=str(v.id), game_id=v.game_id, variant_id=v.variant_id, state=v.state, phase=v.phase, step=v.step, bet=v.bet,
        wagered=v.wagered, legal=v.legal, view=v.view, payout=v.payout, net=v.net, created_at=v.created_at,
        resolved_at=v.resolved_at, replayed=v.replayed, game_version=v.game_version, rules_version=v.rules_version,
        paytable_version=v.paytable_version,
        fairness=RoundFairness(commitment=v.fairness_commitment, nonce=v.nonce, seed_revealed=v.seed_revealed)
        if v.fairness_commitment is not None and v.nonce is not None else None,
    )  # fmt: skip


GAME_PATH = Path(min_length=3, max_length=32, pattern=r"^[a-z][a-z0-9_]{2,31}$")


@router.post("/{game_id}/hands", response_model=HandRoundOut)
async def deal_hand(
    body: HandBetIn,
    game_id: str = GAME_PATH,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    engine: Engine = Depends(get_engine),
) -> HandRoundOut:
    """Reparte una partida (reserva la apuesta, baraja con el CSPRNG y reparte). Puede terminar al instante (Blackjack)."""
    await _limit(auth, "bet", 60, 60)
    key = _key(idempotency_key)
    try:
        view = await engine.interactive.start(
            auth.user.id,
            BetRequest(game_id=game_id, variant_id=body.variant_id, bet=body.bet, params={}),
            key,
            _meta(ctx, auth),
        )
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return _hand_out(view)


@router.post("/hands/{round_id}/actions", response_model=HandRoundOut)
async def hand_action(
    body: ActionIn,
    round_id: str,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(mutating_auth),
    engine: Engine = Depends(get_engine),
) -> HandRoundOut:
    """Aplica una decisión (pedir, plantarse, doblar, dividir). Idempotente por paso; la partida ajena es inexistente."""
    await _limit(auth, "act", 240, 60)
    try:
        view = await engine.interactive.act(
            auth.user.id, parse_uuid(round_id), body.action, body.step, _meta(ctx, auth)
        )
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return _hand_out(view)


@router.get("/{game_id}/hands/active", response_model=ActiveHandOut)
async def active_hand(
    game_id: str = GAME_PATH, auth: Auth = Depends(current_auth), engine: Engine = Depends(get_engine)
) -> ActiveHandOut:
    """Recupera la partida abierta (p. ej. tras cerrar el navegador). Si estuvo inactiva demasiado, se juega por el jugador."""
    await _limit(auth, "read", 240, 60)
    try:
        view = await engine.interactive.resume(auth.user.id, game_id, get_settings().game_idle_timeout_seconds)
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return ActiveHandOut(round=_hand_out(view) if view is not None else None)


@router.get("/hands/{round_id}", response_model=HandRoundOut)
async def get_hand(
    round_id: str,
    auth: Auth = Depends(current_auth),
    engine: Engine = Depends(get_engine),
    db: AsyncSession = Depends(get_session),
) -> HandRoundOut:
    await _limit(auth, "read", 240, 60)
    try:
        view = await engine.interactive.get(db, auth.user.id, parse_uuid(round_id))
    except Exception as exc:  # noqa: BLE001
        _raise(exc)
    return _hand_out(view)
