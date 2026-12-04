"""Publicación de los juegos de producción al arrancar: idempotente e INMUTABLE (misma especificación -> sin cambios; otra
especificación con la misma versión -> error y el juego queda NO disponible, nunca se sobrescribe)."""

import logging

from app.db.session import get_sessionmaker
from app.modules.game_engine.contract import GameStatus
from app.modules.game_engine.engine import get_engine

log = logging.getLogger("vogel.games")


async def publish_builtin_games() -> list[str]:
    engine = get_engine()
    published: list[str] = []
    for game in engine.registry.all():
        if game.spec.status != GameStatus.AVAILABLE:
            continue
        try:
            async with get_sessionmaker()() as db:
                await engine.publish(db, game, enabled=True)
                await db.commit()
            published.append(game.spec.game_id)
        except Exception:  # noqa: BLE001 - un juego que no se puede publicar queda fuera; el casino sigue en marcha
            log.exception("juego_no_publicado", extra={"event": "game_publish_failed", "game": game.spec.game_id})
    return published
