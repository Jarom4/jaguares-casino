"""Administración mínima de H1: listar usuarios, revocar sesiones de un usuario y verificar la auditoría.
Todo exige permisos concedidos en el servidor, sesión con segundo factor y, para acciones sensibles, MFA reciente."""

import base64
import json
import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy import or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Auth, get_ctx, parse_uuid, require_permission, require_recent_mfa
from app.api.schemas import AdminUserOut, AdminUsersOut, AuditStreamOut, AuditVerifyOut, Message
from app.core.errors import AppError
from app.db.session import get_session
from app.modules.audit import service as audit
from app.modules.auth import mfa, sessions
from app.modules.auth.service import Ctx
from app.modules.security.models import UserRole
from app.modules.users.models import Profile, User

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


def _encode_cursor(created_at: datetime, user_id: uuid.UUID) -> str:
    raw = json.dumps({"t": created_at.isoformat(), "i": str(user_id)}).encode()
    return base64.urlsafe_b64encode(raw).decode()


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    try:
        d = json.loads(base64.urlsafe_b64decode(cursor.encode()))
        return datetime.fromisoformat(d["t"]), uuid.UUID(d["i"])
    except Exception as exc:  # noqa: BLE001
        raise AppError(422, "invalid_cursor", "Cursor no válido.") from exc


@router.get("/users", response_model=AdminUsersOut)
async def list_users(
    limit: int = Query(default=25, ge=1, le=100),
    cursor: str | None = Query(default=None, max_length=300),
    q: str | None = Query(default=None, min_length=2, max_length=80),
    auth: Auth = Depends(require_permission("admin.users.read")),
    ctx: Ctx = Depends(get_ctx),
    db: AsyncSession = Depends(get_session),
) -> AdminUsersOut:
    stmt = select(User, Profile.alias).outerjoin(Profile, Profile.user_id == User.id)
    if q:  # búsqueda por correo o alias (texto literal: se escapan los comodines de LIKE)
        pattern = "%" + q.replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
        stmt = stmt.where(or_(User.email.ilike(pattern, escape="\\"), Profile.alias.ilike(pattern, escape="\\")))
    if cursor:
        t, i = _decode_cursor(cursor)
        stmt = stmt.where(tuple_(User.created_at, User.id) > tuple_(t, i))
    rows = (await db.execute(stmt.order_by(User.created_at, User.id).limit(limit + 1))).all()
    page = rows[:limit]
    users: list[AdminUserOut] = []
    for user, alias in page:
        roles = (await db.execute(select(UserRole.role).where(UserRole.user_id == user.id))).scalars().all()
        users.append(
            AdminUserOut(
                id=str(user.id),
                email=user.email,
                alias=alias,
                status=user.status,
                roles=sorted(roles),
                email_verified=user.email_verified_at is not None,
                mfa_enrolled=await mfa.is_enrolled(db, user.id),
                created_at=user.created_at,
                last_login_at=user.last_login_at,
            )
        )
    nxt = _encode_cursor(page[-1][0].created_at, page[-1][0].id) if len(rows) > limit and page else None
    await audit.append(
        db,
        stream_id="admin",
        actor_type="admin",
        actor_id=str(auth.user.id),
        action="admin.users_listed",
        ip=ctx.ip,
        request_id=ctx.request_id,
        data={"count": len(users)},
    )
    await db.commit()
    return AdminUsersOut(users=users, next_cursor=nxt)


@router.post("/users/{user_id}/sessions/revoke", response_model=Message)
async def revoke_user_sessions(
    user_id: str,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("admin.sessions.revoke", mutating=True)),
    db: AsyncSession = Depends(get_session),
) -> Message:
    require_recent_mfa(auth)
    target = parse_uuid(user_id)
    exists = (await db.execute(select(User.id).where(User.id == target))).first()
    if exists is None:
        raise AppError(404, "not_found", "Recurso no encontrado.")
    n = await sessions.revoke_all_for_user(db, target, reason="admin_revoked")
    await audit.append(
        db,
        stream_id="admin",
        actor_type="admin",
        actor_id=str(auth.user.id),
        action="admin.sessions_revoked",
        entity_type="user",
        entity_id=str(target),
        ip=ctx.ip,
        request_id=ctx.request_id,
        data={"count": n},
    )
    await audit.append(
        db,
        stream_id=f"user:{target}",
        actor_type="admin",
        actor_id=str(auth.user.id),
        action="session.revoked_by_admin",
        entity_type="user",
        entity_id=str(target),
        ip=ctx.ip,
        request_id=ctx.request_id,
        data={"count": n},
    )
    await db.commit()
    return Message(message=f"Se revocaron {n} sesión(es).")


@router.get("/audit/verify", response_model=AuditVerifyOut)
async def verify_audit(
    auth: Auth = Depends(require_permission("admin.audit.read")), db: AsyncSession = Depends(get_session)
) -> AuditVerifyOut:
    results = await audit.verify_all(db)
    cp_ok, cp_reason = await audit.verify_checkpoints(db)
    return AuditVerifyOut(
        ok=all(r.ok for r in results) and cp_ok,
        streams=[
            AuditStreamOut(
                stream_id=r.stream_id, ok=r.ok, events=r.events, first_bad_seq=r.first_bad_seq, reason=r.reason
            )
            for r in results
        ],
        checkpoints_ok=cp_ok,
        checkpoints_reason=cp_reason,
    )
