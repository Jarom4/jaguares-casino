"""Tablas del motor de juegos (migración 0005). Las reglas de integridad viven en PostgreSQL; aquí solo el mapeo."""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, ForeignKey, Integer, LargeBinary, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

ROUND_STATES = ("CREATED", "VALIDATED", "RESERVED", "RUNNING", "SETTLED", "REFUNDED", "FAILED")
TERMINAL_STATES = ("SETTLED", "REFUNDED", "FAILED")
# Transiciones permitidas (la base de datos las exige también con el disparador game_rounds_guard).
TRANSITIONS: dict[str, tuple[str, ...]] = {
    "CREATED": ("VALIDATED", "FAILED"),
    "VALIDATED": ("RESERVED", "FAILED"),
    "RESERVED": ("RUNNING", "REFUNDED", "FAILED"),
    "RUNNING": ("SETTLED", "REFUNDED", "FAILED"),
    "SETTLED": (),
    "REFUNDED": (),
    "FAILED": (),
}


class GameVersion(Base):
    __tablename__ = "game_versions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    game_id: Mapped[str] = mapped_column(Text, nullable=False)
    variant_id: Mapped[str] = mapped_column(Text, nullable=False)
    game_version: Mapped[str] = mapped_column(Text, nullable=False)
    rules_version: Mapped[str] = mapped_column(Text, nullable=False)
    paytable_version: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    min_bet: Mapped[int] = mapped_column(BigInteger, nullable=False)
    max_bet: Mapped[int] = mapped_column(BigInteger, nullable=False)
    instant: Mapped[bool] = mapped_column(Boolean, nullable=False)
    spec: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    spec_hash: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GameCatalog(Base):
    __tablename__ = "game_catalog"

    game_id: Mapped[str] = mapped_column(Text, primary_key=True)
    variant_id: Mapped[str] = mapped_column(Text, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False)
    test_only: Mapped[bool] = mapped_column(Boolean, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GameRound(Base):
    __tablename__ = "game_rounds"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    game_version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("game_versions.id"), nullable=False
    )
    game_id: Mapped[str] = mapped_column(Text, nullable=False)
    variant_id: Mapped[str] = mapped_column(Text, nullable=False)
    rules_version: Mapped[str] = mapped_column(Text, nullable=False)
    paytable_version: Mapped[str] = mapped_column(Text, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    bet: Mapped[int] = mapped_column(BigInteger, nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    request_fingerprint: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    evaluation: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    payout: Mapped[int | None] = mapped_column(BigInteger)
    net: Mapped[int | None] = mapped_column(BigInteger)
    result_digest: Mapped[bytes | None] = mapped_column(LargeBinary)
    fairness_seed_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("fairness_seeds.id"))
    nonce: Mapped[int | None] = mapped_column(BigInteger)
    rng_trace: Mapped[list[list[int]] | None] = mapped_column(JSONB)
    wagered: Mapped[int | None] = mapped_column(BigInteger)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GameRoundEvent(Base):
    __tablename__ = "game_round_events"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    round_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("game_rounds.id"), nullable=False)
    from_state: Mapped[str | None] = mapped_column(Text)
    to_state: Mapped[str] = mapped_column(Text, nullable=False)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class FairnessSeed(Base):
    """Semilla del servidor con compromiso (migración 0006). `seed_sealed` solo existe mientras está ACTIVE."""

    __tablename__ = "fairness_seeds"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    seed_index: Mapped[int] = mapped_column(Integer, nullable=False)
    state: Mapped[str] = mapped_column(Text, nullable=False)
    commitment: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    seed_sealed: Mapped[bytes | None] = mapped_column(LargeBinary)
    revealed_seed: Mapped[bytes | None] = mapped_column(LargeBinary)
    next_nonce: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp()
    )
    revealed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class GameRoundWager(Base):
    """Apuesta ADICIONAL de una ronda interactiva (doblar/dividir), con su propia reserva en el ledger (migración 0007)."""

    __tablename__ = "game_round_wagers"

    reservation_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    round_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("game_rounds.id"), nullable=False)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    hand: Mapped[int] = mapped_column(Integer, nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp()
    )


class GameRoundAction(Base):
    """Decisión del jugador (append-only). La partida se reconstruye de la baraja comprometida y de estas acciones."""

    __tablename__ = "game_round_actions"

    round_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("game_rounds.id"), primary_key=True)
    seq: Mapped[int] = mapped_column(Integer, primary_key=True)
    action: Mapped[str] = mapped_column(Text, nullable=False)
    auto: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.clock_timestamp()
    )
