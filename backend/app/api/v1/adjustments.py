"""API de la doble aprobación (/api/v1/admin/adjustments): solicitar, consultar, rechazar y cancelar.
Todo exige sesión de administrador con segundo factor, el
permiso concedido en el servidor y, para crear o decidir, un segundo factor RECIENTE (step-up) y token CSRF."""

from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import Auth, get_ctx, parse_uuid, require_permission, require_recent_mfa
from app.core.errors import AppError
from app.db.session import get_session
from app.modules.admin_ops.service import AdminRequests
from app.modules.auth.service import Ctx
from app.modules.security import ratelimit

router = APIRouter(prefix="/api/v1/admin", tags=["admin"])


class CreateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["adjust", "reversal"]
    target_user: str = Field(min_length=36, max_length=36)
    amount: int | None = Field(default=None, strict=True)
    target_tx: str | None = Field(default=None, min_length=36, max_length=36)
    reason: str = Field(min_length=1, max_length=600)


class RejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    payload_hash: str = Field(pattern=r"^[0-9a-fA-F]{64}$")
    note: str = Field(min_length=1, max_length=600)


def requests() -> AdminRequests:
    return AdminRequests()


async def _limit(auth: Auth, op: str, limit: int = 60) -> None:
    await ratelimit.hit(f"admin:{op}:{auth.user.id}", limit=limit, window_seconds=60)


@router.get("/adjustments")
async def list_requests(
    status: Literal["pending", "executed", "rejected", "failed", "cancelled"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=100),
    auth: Auth = Depends(require_permission("admin.adjustments.read")),
    svc: AdminRequests = Depends(requests),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return {"items": await svc.list(db, auth.user.id, status, limit)}


@router.get("/adjustments/{request_id}")
async def get_request(
    request_id: str,
    auth: Auth = Depends(require_permission("admin.adjustments.read")),
    svc: AdminRequests = Depends(requests),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    return await svc.get(db, auth.user.id, parse_uuid(request_id))


@router.get("/users/{user_id}/wallet")
async def user_wallet(
    user_id: str,
    auth: Auth = Depends(require_permission("admin.adjustments.read")),
    svc: AdminRequests = Depends(requests),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _limit(auth, "wallet", 120)
    return await svc.user_ledger(db, parse_uuid(user_id))


@router.post("/adjustments")
async def create_request(
    body: CreateIn,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("admin.adjustments.create", mutating=True)),
    svc: AdminRequests = Depends(requests),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    require_recent_mfa(auth)
    await _limit(auth, "create", 20)
    if not idempotency_key or not 8 <= len(idempotency_key) <= 64:
        raise AppError(400, "idempotency_key_required", "Falta la cabecera Idempotency-Key.")
    rid, replayed = await svc.create(
        requester=auth.user.id, kind=body.kind, target_user=parse_uuid(body.target_user), amount=body.amount,
        target_tx=parse_uuid(body.target_tx) if body.target_tx else None, reason=body.reason,
        request_key=idempotency_key, ip=ctx.ip, request_id=ctx.request_id,
    )  # fmt: skip
    return {**await svc.get(db, auth.user.id, rid), "replayed": replayed}


@router.post("/adjustments/{request_id}/approve")
async def approve(
    request_id: str,
    auth: Auth = Depends(require_permission("admin.adjustments.approve", mutating=True)),
) -> dict[str, Any]:
    """R1: la web ya no aprueba ni ejecuta. Una sesión de la aplicación (o un backend comprometido) no basta para mover
    créditos: hacen falta las firmas de dos personas en la tesorería."""
    parse_uuid(request_id)
    raise AppError(
        409,
        "signature_required",
        "Las aprobaciones se firman fuera de la web: el solicitante y otro administrador firman con su clave.",
    )


@router.post("/adjustments/{request_id}/reject")
async def reject(
    request_id: str,
    body: RejectIn,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("admin.adjustments.approve", mutating=True)),
    svc: AdminRequests = Depends(requests),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    require_recent_mfa(auth)
    await _limit(auth, "decide", 30)
    rid = parse_uuid(request_id)
    await svc.reject(
        actor=auth.user.id,
        rid=rid,
        reviewed_hash=body.payload_hash,
        note=body.note,
        ip=ctx.ip,
        request_id=ctx.request_id,
    )
    return await svc.get(db, auth.user.id, rid)


@router.post("/adjustments/{request_id}/cancel")
async def cancel(
    request_id: str,
    ctx: Ctx = Depends(get_ctx),
    auth: Auth = Depends(require_permission("admin.adjustments.create", mutating=True)),
    svc: AdminRequests = Depends(requests),
    db: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    require_recent_mfa(auth)
    rid = parse_uuid(request_id)
    await svc.cancel(actor=auth.user.id, rid=rid, ip=ctx.ip, request_id=ctx.request_id)
    return await svc.get(db, auth.user.id, rid)
