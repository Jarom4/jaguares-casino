"""D-06 · Persistencia del compromiso: crear, consumir números de ronda, cifrar/descifrar y revelar semillas.

Todas las funciones se llaman DENTRO de una transacción del motor que ya tiene bloqueado el monedero del jugador (eso
serializa creación, asignación de `nonce` y revelación para ese jugador). La semilla en claro solo existe en memoria
durante la ronda; en la base de datos se guarda cifrada (AES-256-GCM, clave fuera de la base de datos) hasta que se revela.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import crypto
from app.modules.game_engine.errors import FairnessUnavailable, SeedHasOpenRounds
from app.modules.game_engine.fairness import SEED_BYTES, commitment_of, new_seed
from app.modules.game_engine.models import FairnessSeed

MAX_ROUNDS_PER_SEED = 1000  # rotación automática: una semilla no vive indefinidamente


def _aad(seed_id: uuid.UUID, user_id: uuid.UUID) -> bytes:
    return f"vogel-seed-v1:{seed_id}:{user_id}".encode()


@dataclass(frozen=True)
class SeedView:
    seed_index: int
    state: str
    commitment: str  # hex
    next_nonce: int
    created_at: datetime
    revealed_at: datetime | None
    revealed_seed: str | None  # hex; solo si ya fue revelada


def view_of(row: FairnessSeed) -> SeedView:
    return SeedView(
        seed_index=row.seed_index,
        state=row.state,
        commitment=bytes(row.commitment).hex(),
        next_nonce=row.next_nonce,
        created_at=row.created_at,
        revealed_at=row.revealed_at,
        revealed_seed=bytes(row.revealed_seed).hex() if row.revealed_seed is not None else None,
    )


async def get_active(db: AsyncSession, user_id: uuid.UUID, *, lock: bool = False) -> FairnessSeed | None:
    q = select(FairnessSeed).where(FairnessSeed.user_id == user_id, FairnessSeed.state == "ACTIVE")
    if lock:
        q = q.with_for_update()
    return (await db.execute(q.execution_options(populate_existing=True))).scalar_one_or_none()


async def create(db: AsyncSession, user_id: uuid.UUID, index: int, source: Any) -> FairnessSeed:
    """Genera la semilla (solo el servidor, CSPRNG del sistema), publica su compromiso y la guarda CIFRADA."""
    seed = new_seed(source)
    seed_id = uuid.uuid4()
    row = FairnessSeed(
        id=seed_id,
        user_id=user_id,
        seed_index=index,
        state="ACTIVE",
        commitment=commitment_of(seed),
        seed_sealed=crypto.encrypt(seed, aad=_aad(seed_id, user_id)),
        revealed_seed=None,
        next_nonce=0,
    )
    db.add(row)
    await db.flush()
    await db.refresh(row)
    return row


def unseal_bytes(sealed: bytes | None, seed_id: uuid.UUID, user_id: uuid.UUID, commitment: bytes) -> bytes:
    """Descifra una semilla ACTIVA y comprueba que sigue coincidiendo con el compromiso publicado."""
    if sealed is None:
        raise FairnessUnavailable("la semilla no esta activa")
    try:
        seed = crypto.decrypt(bytes(sealed), aad=_aad(seed_id, user_id))
    except Exception as exc:  # noqa: BLE001 - clave distinta, dato alterado, etc.
        raise FairnessUnavailable("no se pudo abrir la semilla comprometida") from exc
    if len(seed) != SEED_BYTES or commitment_of(seed) != bytes(commitment):
        raise FairnessUnavailable("la semilla no coincide con su compromiso")
    return seed


def unseal(row: FairnessSeed) -> bytes:
    if row.state != "ACTIVE":
        raise FairnessUnavailable("la semilla no esta activa")
    return unseal_bytes(row.seed_sealed, row.id, row.user_id, row.commitment)


async def take_nonce(db: AsyncSession, seed_id: uuid.UUID) -> int:
    """Asigna el siguiente número de ronda (consecutivo, decidido por el servidor)."""
    nonce = (
        await db.execute(
            update(FairnessSeed)
            .where(FairnessSeed.id == seed_id, FairnessSeed.state == "ACTIVE")
            .values(next_nonce=FairnessSeed.next_nonce + 1)
            .returning(FairnessSeed.next_nonce - 1)
            .execution_options(synchronize_session=False)
        )
    ).scalar_one()
    return int(nonce)


async def open_rounds(db: AsyncSession, seed_id: uuid.UUID) -> int:
    return int(
        (
            await db.execute(
                text(
                    "SELECT count(*) FROM game_rounds WHERE fairness_seed_id = :s "
                    "AND state NOT IN ('SETTLED','REFUNDED','FAILED')"
                ),
                {"s": seed_id},
            )
        ).scalar_one()
    )


async def reveal_and_replace(db: AsyncSession, user_id: uuid.UUID, source: Any) -> tuple[FairnessSeed, FairnessSeed]:
    """Revela la semilla activa (solo si NO hay rondas abiertas con ella) y compromete otra nueva. Devuelve (revelada, nueva)."""
    current = await get_active(db, user_id, lock=True)
    if current is None:
        raise FairnessUnavailable("no hay semilla activa")
    if await open_rounds(db, current.id):
        raise SeedHasOpenRounds("hay rondas abiertas con esta semilla: no es seguro revelarla todavia")
    seed = unseal(current)
    await db.execute(
        update(FairnessSeed)
        .where(FairnessSeed.id == current.id)
        .values(state="REVEALED", seed_sealed=None, revealed_seed=seed, revealed_at=func.clock_timestamp())
        .execution_options(synchronize_session=False)
    )
    await db.refresh(current)
    fresh = await create(db, user_id, current.seed_index + 1, source)
    return current, fresh
