"""Panel de administración (Fase 2): ficha de usuario, suspensión, control de juegos, reportes, monitoreo y módulo
deportivo. Todo exige un permiso concedido en el servidor y sesión con segundo factor; las acciones que cambian algo
exigen además el segundo factor RECIENTE y quedan en la auditoría.

Lo que este panel NO puede hacer (por diseño): crear créditos, cambiar pagos o topes, crear administradores, ni
escribir partidos, cuotas o resultados."""

import uuid
from datetime import datetime
from typing import Any, Literal, cast

from fastapi import APIRouter, Depends, Path, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Auth, get_ctx, parse_uuid, require_permission, require_recent_mfa
from app.api.v1.sports import jsonable
from app.core.errors import AppError
from app.db.session import get_session
from app.modules.audit import service as audit
from app.modules.auth import mfa, sessions
from app.modules.auth.service import Ctx
from app.modules.game_engine.contract import GameStatus
from app.modules.game_engine.engine import Engine, get_engine
from app.modules.games.futbol.game import EVENT_ID_PATTERN
from app.modules.security.models import UserRole
from app.modules.security.rbac import ROLE_ADMIN
from app.modules.security.redis_client import get_redis
from app.modules.sports import service as sports
from app.modules.sports.service import SportsBook
from app.modules.users.models import Profile, User
from app.modules.wallet import service as wallet
from app.modules.wallet.errors import WalletNotFound

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class ReasonIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=300)


class EnabledIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    reason: str = Field(default="", max_length=300)


class SyncIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["events", "odds", "scores"]


async def _audit(db: AsyncSession, auth: Auth, ctx: Ctx, action: str, entity_type: str, entity_id: str,
                 data: dict[str, Any], *, user_stream: uuid.UUID | None = None) -> None:  # fmt: skip
    await audit.append(
        db, stream_id="admin", actor_type="admin", actor_id=str(auth.user.id), action=action,
        entity_type=entity_type, entity_id=entity_id, ip=ctx.ip, request_id=ctx.request_id, data=data,
    )  # fmt: skip
    if user_stream is not None:
        await audit.append(
            db, stream_id=f"user:{user_stream}", actor_type="admin", actor_id=str(auth.user.id), action=action,
            entity_type=entity_type, entity_id=entity_id, ip=ctx.ip, request_id=ctx.request_id, data=data,
        )  # fmt: skip


# ---------------------------------------------------------------------------------------------- usuarios
@router.get("/users/{user_id}")
async def user_detail(
    user_id: str,
    auth: Auth = Depends(require_permission("admin.users.read")),
    ctx: Ctx = Depends(get_ctx),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    uid = parse_uuid(user_id)
    row = (
        await db.execute(select(User, Profile).outerjoin(Profile, Profile.user_id == User.id).where(User.id == uid))
    ).first()
    if row is None:
        raise AppError(404, "not_found", "Recurso no encontrado.")
    user, profile = row
    roles = sorted((await db.execute(select(UserRole.role).where(UserRole.user_id == uid))).scalars().all())
    try:
        w = await wallet.get_view(db, uid)
        wallet_out: dict[str, Any] | None = {
            "available": w.available, "reserved": w.reserved, "surplus": w.surplus, "net_worth": w.net_worth,
            "open_reservations": w.open_reservations,
        }  # fmt: skip
    except WalletNotFound:
        wallet_out = None
    by_game = (
        await db.execute(
            text(
                "SELECT game_id, count(*) AS rounds, COALESCE(sum(COALESCE(wagered, bet)), 0) AS wagered, "
                "COALESCE(sum(payout), 0) AS paid, max(created_at) AS last_at FROM game_rounds "
                "WHERE user_id = :u AND state = 'SETTLED' GROUP BY game_id ORDER BY rounds DESC"
            ),
            {"u": uid},
        )
    ).all()
    recent = (
        await db.execute(
            text(
                "SELECT id, game_id, state, bet, COALESCE(wagered, bet) AS wagered, payout, created_at FROM game_rounds "
                "WHERE user_id = :u ORDER BY created_at DESC LIMIT 15"
            ),
            {"u": uid},
        )
    ).all()
    events = (
        await db.execute(
            text(
                "SELECT action, actor_type, ts AS created_at, ip FROM audit_log WHERE stream_id = :s "
                "ORDER BY id DESC LIMIT 15"
            ),
            {"s": f"user:{uid}"},
        )
    ).all()
    active_sessions = (
        await db.execute(
            text(
                "SELECT count(*) FROM sessions WHERE user_id = :u AND revoked_at IS NULL AND expires_at > now() AND idle_expires_at > now()"
            ),
            {"u": uid},
        )
    ).scalar_one()
    await _audit(db, auth, ctx, "admin.user_viewed", "user", str(uid), {})
    await db.commit()
    return cast(dict[str, Any], jsonable(
        {
            "id": str(user.id), "email": user.email, "alias": profile.alias if profile else None, "status": user.status,
            "roles": roles, "email_verified": user.email_verified_at is not None,
            "mfa_enrolled": await mfa.is_enrolled(db, uid), "created_at": user.created_at,
            "last_login_at": user.last_login_at, "failed_login_count": user.failed_login_count,
            "active_sessions": active_sessions, "wallet": wallet_out,
            "games": [dict(r._mapping) for r in by_game],
            "recent_rounds": [{**dict(r._mapping), "id": str(r.id)} for r in recent],
            "events": [{**dict(r._mapping), "ip": str(r.ip) if r.ip else None} for r in events],
        }
    ))  # fmt: skip


async def _target_player(db: AsyncSession, auth: Auth, user_id: str) -> User:
    uid = parse_uuid(user_id)
    user = (await db.execute(select(User).where(User.id == uid).with_for_update())).scalar_one_or_none()
    if user is None:
        raise AppError(404, "not_found", "Recurso no encontrado.")
    if user.id == auth.user.id:
        raise AppError(409, "cannot_target_self", "No puedes suspender ni reactivar tu propia cuenta.")
    roles = set((await db.execute(select(UserRole.role).where(UserRole.user_id == uid))).scalars().all())
    if ROLE_ADMIN in roles:
        raise AppError(409, "cannot_target_admin", "Las cuentas de administración no se suspenden desde el panel.")
    return user


@router.post("/users/{user_id}/suspend")
async def suspend_user(
    user_id: str,
    body: ReasonIn,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("admin.users.suspend", mutating=True)),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    require_recent_mfa(auth)
    user = await _target_player(db, auth, user_id)
    if user.status != "active":
        raise AppError(409, "invalid_status", "Solo se suspende una cuenta activa.")
    user.status = "suspended"
    n = await sessions.revoke_all_for_user(db, user.id, reason="admin_suspended")
    await _audit(db, auth, ctx, "admin.user_suspended", "user", str(user.id),
                 {"reason": body.reason, "sessions_revoked": n}, user_stream=user.id)  # fmt: skip
    await db.commit()
    return {"status": "suspended", "sessions_revoked": n}


@router.post("/users/{user_id}/reactivate")
async def reactivate_user(
    user_id: str,
    body: ReasonIn,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("admin.users.suspend", mutating=True)),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    require_recent_mfa(auth)
    user = await _target_player(db, auth, user_id)
    if user.status != "suspended":
        raise AppError(409, "invalid_status", "Solo se reactiva una cuenta suspendida.")
    user.status = "active"
    await _audit(db, auth, ctx, "admin.user_reactivated", "user", str(user.id), {"reason": body.reason},
                 user_stream=user.id)  # fmt: skip
    await db.commit()
    return {"status": "active"}


# ---------------------------------------------------------------------------------------------- juegos
_GAME_STATS = """
SELECT game_id, count(*) AS rounds, COALESCE(sum(COALESCE(wagered, bet)), 0) AS wagered,
       COALESCE(sum(payout), 0) AS paid, count(DISTINCT user_id) AS players
FROM game_rounds WHERE state = 'SETTLED' AND resolved_at > clock_timestamp() - make_interval(days => :d)
GROUP BY game_id
"""


@router.get("/games")
async def games(
    auth: Auth = Depends(require_permission("admin.reports.read")),
    engine: Engine = Depends(get_engine),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    catalog = {
        (r.game_id, r.variant_id): r
        for r in (await db.execute(text("SELECT game_id, variant_id, enabled, updated_at FROM game_catalog"))).all()
    }
    d1 = {r.game_id: dict(r._mapping) for r in (await db.execute(text(_GAME_STATS), {"d": 1})).all()}
    d30 = {r.game_id: dict(r._mapping) for r in (await db.execute(text(_GAME_STATS), {"d": 30})).all()}
    opened = {
        r[0]: r[1]
        for r in (
            await db.execute(
                text("SELECT game_id, count(*) FROM game_rounds WHERE state IN ('RESERVED','RUNNING') GROUP BY 1")
            )
        ).all()
    }
    items = []
    for game in engine.registry.all():
        s = game.spec
        if s.status != GameStatus.AVAILABLE:
            continue
        cat = catalog.get((s.game_id, s.variant_id))
        items.append(
            {
                "game_id": s.game_id, "variant_id": s.variant_id, "name": s.name, "version": s.game_version,
                "min_bet": s.min_bet, "max_bet": s.max_bet, "enabled": bool(cat and cat.enabled),
                "updated_at": cat.updated_at if cat else None, "kind": "sports" if game.managed else "casino",
                "open_rounds": opened.get(s.game_id, 0), "last_24h": d1.get(s.game_id), "last_30d": d30.get(s.game_id),
            }
        )  # fmt: skip
    return cast(dict[str, Any], jsonable({"items": items}))


@router.post("/games/{game_id}/enabled")
async def set_game_enabled(
    body: EnabledIn,
    game_id: str = Path(pattern=r"^[a-z][a-z0-9_]{2,31}$"),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("admin.games.manage", mutating=True)),
    engine: Engine = Depends(get_engine),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    require_recent_mfa(auth)
    targets = [g for g in engine.registry.all() if g.spec.game_id == game_id and g.spec.status == GameStatus.AVAILABLE]
    if not targets:
        raise AppError(404, "not_found", "Ese juego no existe o está retirado.")
    for g in targets:
        await engine.set_enabled(db, g.spec.game_id, g.spec.variant_id, body.enabled)
    await _audit(db, auth, ctx, "admin.game_enabled" if body.enabled else "admin.game_paused", "game", game_id,
                 {"reason": body.reason})  # fmt: skip
    await db.commit()
    return {"game_id": game_id, "enabled": body.enabled}


# ---------------------------------------------------------------------------------------------- reportes
@router.get("/reports")
async def reports(
    days: int = Query(default=30, ge=1, le=365),
    auth: Auth = Depends(require_permission("admin.reports.read")),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    daily = (
        await db.execute(
            text(
                "SELECT date_trunc('day', resolved_at)::date AS day, game_id, count(*) AS rounds, "
                "COALESCE(sum(COALESCE(wagered, bet)), 0) AS wagered, COALESCE(sum(payout), 0) AS paid "
                "FROM game_rounds WHERE state = 'SETTLED' AND resolved_at > clock_timestamp() - make_interval(days => :d) "
                "GROUP BY 1, 2 ORDER BY 1, 2"
            ),
            {"d": days},
        )
    ).all()
    by_game = (await db.execute(text(_GAME_STATS), {"d": days})).all()
    users = (
        await db.execute(
            text(
                "SELECT count(*) FILTER (WHERE NOT is_bot) AS total, "
                "count(*) FILTER (WHERE NOT is_bot AND created_at > clock_timestamp() - make_interval(days => :d)) AS new, "
                "count(*) FILTER (WHERE status = 'suspended') AS suspended, "
                "count(*) FILTER (WHERE status = 'active' AND NOT is_bot) AS active FROM users"
            ),
            {"d": days},
        )
    ).one()
    players = (
        await db.execute(
            text(
                "SELECT count(DISTINCT user_id) FROM game_rounds WHERE created_at > clock_timestamp() - make_interval(days => :d)"
            ),
            {"d": days},
        )
    ).scalar_one()
    top = (
        await db.execute(
            text(
                "SELECT p.alias, count(*) AS rounds, COALESCE(sum(COALESCE(g.wagered, g.bet)), 0) AS wagered, "
                "COALESCE(sum(g.payout), 0) - COALESCE(sum(COALESCE(g.wagered, g.bet)), 0) AS net "
                "FROM game_rounds g LEFT JOIN profiles p ON p.user_id = g.user_id WHERE g.state = 'SETTLED' "
                "AND g.resolved_at > clock_timestamp() - make_interval(days => :d) GROUP BY p.alias ORDER BY wagered DESC LIMIT 10"
            ),
            {"d": days},
        )
    ).all()
    return cast(
        dict[str, Any],
        jsonable(
            {
                "days": days,
                "daily": [dict(r._mapping) for r in daily],
                "by_game": [dict(r._mapping) for r in by_game],
                "users": {**dict(users._mapping), "players": players},
                "top_players": [dict(r._mapping) for r in top],
            }
        ),
    )


# ---------------------------------------------------------------------------------------------- monitoreo
@router.get("/monitor")
async def monitor(
    auth: Auth = Depends(require_permission("admin.reports.read")),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    now = (await db.execute(text("SELECT clock_timestamp()"))).scalar_one()
    revision = (await db.execute(text("SELECT version_num FROM alembic_version"))).scalar_one_or_none()
    try:
        redis_ok = bool(await get_redis().ping())
    except Exception:  # noqa: BLE001
        redis_ok = False
    open_rounds = (
        await db.execute(
            text(
                "SELECT game_id, count(*) AS n, count(*) FILTER (WHERE created_at < clock_timestamp() - interval '15 minutes') AS old "
                "FROM game_rounds WHERE state NOT IN ('SETTLED','REFUNDED','FAILED') GROUP BY game_id ORDER BY game_id"
            )
        )
    ).all()
    counts = (
        await db.execute(
            text(
                "SELECT (SELECT count(*) FROM sessions WHERE revoked_at IS NULL AND expires_at > now() AND idle_expires_at > now()) AS sessions, "
                "(SELECT count(*) FROM admin_requests WHERE status = 'pending') AS pending_adjustments, "
                "(SELECT count(*) FROM game_rounds WHERE created_at > clock_timestamp() - interval '1 hour') AS rounds_1h, "
                "(SELECT count(*) FROM audit_log WHERE action LIKE 'auth.login_failed%' "
                " AND ts > clock_timestamp() - interval '1 hour') AS failed_logins_1h, "
                "(SELECT count(*) FROM user_roles WHERE role = 'admin') AS admins"
            )
        )
    ).one()
    admin_events = (
        await db.execute(
            text(
                "SELECT action, actor_id, entity_type, entity_id, ts AS created_at FROM audit_log WHERE stream_id = 'admin' "
                "AND action NOT IN ('admin.users_listed', 'admin.user_viewed') ORDER BY id DESC LIMIT 20"
            )
        )
    ).all()
    return cast(
        dict[str, Any],
        jsonable(
            {
                "server_time": now,
                "database": {"ok": True, "revision": revision},
                "redis": {"ok": redis_ok},
                "open_rounds": [dict(r._mapping) for r in open_rounds],
                "counts": dict(counts._mapping),
                "sports": await sports.provider_status(db),
                "admin_events": [dict(r._mapping) for r in admin_events],
            }
        ),
    )


# ---------------------------------------------------------------------------------------------- deportes
@router.get("/sports")
async def sports_overview(
    auth: Auth = Depends(require_permission("admin.sports.manage")), db: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    return cast(dict[str, Any], jsonable(await sports.admin_overview(db)))


@router.post("/sports/leagues/{sport_key}")
async def set_league(
    body: EnabledIn,
    sport_key: str = Path(pattern=r"^soccer_[a-z0-9_]{2,60}$"),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("admin.sports.manage", mutating=True)),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if await sports.set_league(db, sport_key, body.enabled) == 0:
        raise AppError(404, "not_found", "Liga no encontrada.")
    await _audit(db, auth, ctx, "admin.sports_league_enabled" if body.enabled else "admin.sports_league_paused",
                 "league", sport_key, {"reason": body.reason})  # fmt: skip
    await db.commit()
    return {"sport_key": sport_key, "enabled": body.enabled}


@router.post("/sports/events/{event_id}/void")
async def void_event(
    body: ReasonIn,
    event_id: str = Path(pattern=EVENT_ID_PATTERN),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("admin.sports.manage", mutating=True)),
    engine: Engine = Depends(get_engine),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    require_recent_mfa(auth)
    status = (
        await db.execute(text("SELECT status FROM sports_events WHERE id = :e"), {"e": event_id})
    ).scalar_one_or_none()
    if status is None:
        raise AppError(404, "not_found", "Partido no encontrado.")
    if status == "completed":
        raise AppError(409, "event_completed", "Un partido con resultado no se anula.")
    exists = (await db.execute(text("SELECT 1 FROM sports_event_voids WHERE event_id = :e"), {"e": event_id})).first()
    if exists:
        raise AppError(409, "already_void", "El partido ya está anulado.")
    await sports.void_event(db, event_id, auth.user.id, body.reason)
    await _audit(db, auth, ctx, "admin.sports_event_voided", "sports_event", event_id, {"reason": body.reason})
    await db.commit()
    done = await SportsBook(engine).settle_due()
    return {"event_id": event_id, "voided": True, "refunded": done["refunded"]}


@router.post("/sports/sync")
async def request_sync(
    body: SyncIn,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("admin.sports.manage", mutating=True)),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    pending = (
        await db.execute(text("SELECT count(*) FROM sports_sync_requests WHERE handled_at IS NULL"))
    ).scalar_one()
    if pending >= 5:
        raise AppError(429, "too_many_requests", "Ya hay solicitudes de sincronización pendientes.")
    await sports.request_sync(db, auth.user.id, body.kind)
    await _audit(db, auth, ctx, "admin.sports_sync_requested", "sports", body.kind, {})
    await db.commit()
    return {"requested": body.kind, "at": datetime.now().isoformat()}  # noqa: DTZ005
