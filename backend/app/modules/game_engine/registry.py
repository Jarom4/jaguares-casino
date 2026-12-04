"""Registro de juegos versionados. Cada combinación (juego, variante, versión del juego, versión de reglas, versión de
la tabla de pagos) es INMUTABLE una vez registrada: si cambia una regla o un pago se registra una versión NUEVA.
El registro en memoria solo vive en el proceso; la publicación persistente e inmutable está en `game_versions` (0005)."""

from app.modules.game_engine.contract import Game, GameSpec, GameStatus


class RegistryError(Exception):
    pass


class GameRegistry:
    def __init__(self) -> None:
        self._games: dict[tuple[str, str, str, str, str], Game] = {}

    def register(self, game: Game) -> None:
        key = game.spec.key
        existing = self._games.get(key)
        if existing is not None:
            if existing.spec.spec_hash() != game.spec.spec_hash():
                raise RegistryError(
                    "esa versión ya está registrada con otra especificación: cambia la versión de reglas o de pagos"
                )
            return
        self._games[key] = game

    def get_exact(self, key: tuple[str, str, str, str, str]) -> Game | None:
        return self._games.get(key)

    def latest(self, game_id: str, variant_id: str) -> Game | None:
        """Última versión registrada (orden numérico X.Y.Z de juego, reglas y pagos) de una variante."""
        candidates = [g for g in self._games.values() if g.spec.game_id == game_id and g.spec.variant_id == variant_id]
        if not candidates:
            return None
        return max(
            candidates,
            key=lambda g: tuple(
                tuple(int(p) for p in v.split("."))
                for v in (g.spec.game_version, g.spec.rules_version, g.spec.paytable_version)
            ),
        )

    def all(self) -> list[Game]:
        return list(self._games.values())

    def public_catalog(self) -> list[GameSpec]:
        """Solo juegos DISPONIBLES: las herramientas de prueba (TEST_ONLY) y los desactivados nunca se listan."""
        return [g.spec for g in self._games.values() if g.spec.status == GameStatus.AVAILABLE]


_REGISTRY = GameRegistry()  # juegos de PRODUCCIÓN (H4: solo «Dados»); los juegos de prueba viven en tests/
_LOADED = False


def get_registry() -> GameRegistry:
    global _LOADED  # noqa: PLW0603
    if not _LOADED:
        from app.modules.games.builtin import register_builtin_games  # noqa: PLC0415 - import tardío: evita ciclos

        register_builtin_games(_REGISTRY)
        _LOADED = True
    return _REGISTRY
