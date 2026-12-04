"""Utilidades de las pruebas de integración de H10."""

import importlib.util
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.db.session import get_sessionmaker
from app.modules.game_engine.bootstrap import publish_builtin_games
from app.modules.game_engine.engine import get_engine
from app.modules.game_engine.verify import verify_rounds
from app.modules.wallet import ledger
from app.modules.wallet.verify import verify_ledger
from tests.conftest import player
from tests.wallet_helpers import fund, user_id_of

G = "/api/v1/games"


def tool(name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, Path(__file__).resolve().parents[1] / "tools" / f"{name}.py")
    if spec is None or spec.loader is None:
        raise RuntimeError("verificador no encontrado")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def hdr(p: dict, key: str | None = None) -> dict[str, str]:  # type: ignore[type-arg]
    return {**p["csrf"], "Idempotency-Key": key or f"k-{uuid.uuid4().hex[:20]}"}


async def ready(client: httpx.AsyncClient, extra: int = 0) -> dict:  # type: ignore[type-arg]
    await publish_builtin_games()
    p = await player(client)
    p["uid"] = await user_id_of(p["email"])
    if extra:
        await fund(p["uid"], extra)
    return p


async def consistent() -> None:
    async with get_sessionmaker()() as db:
        report = await verify_ledger(db)
        assert report.ok, report
    async with get_sessionmaker()() as db:
        rounds = await verify_rounds(db, get_engine().registry, require_fairness=True)
        assert rounds.ok, rounds.findings


async def inner_state(rid: str | uuid.UUID) -> Any:
    """SOLO para pruebas: estado interno del servidor (minas o punto de caída) que el cliente jamás recibe."""
    engine = get_engine()
    from sqlalchemy import select

    from app.modules.game_engine.models import GameRound

    async with get_sessionmaker()() as db:
        row = (await db.execute(select(GameRound).where(GameRound.id == uuid.UUID(str(rid))))).scalar_one()
        return (await engine.interactive._build(db, row))[3]  # noqa: SLF001


def break_settlement(monkeypatch: pytest.MonkeyPatch):  # type: ignore[no-untyped-def]
    """Simula una caída justo al liquidar; devuelve la función que «repara» el servicio."""
    real = ledger.post

    async def broken(db, req):  # type: ignore[no-untyped-def]
        if req.type == "bet_settle":
            raise RuntimeError("caida simulada durante la liquidacion")
        return await real(db, req)

    monkeypatch.setattr(ledger, "post", broken)
    return lambda: monkeypatch.setattr(ledger, "post", real)
