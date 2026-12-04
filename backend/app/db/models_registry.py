"""Importa todos los modelos para que queden registrados en `Base.metadata` (Alembic y pruebas)."""

from app.modules.audit import models as _audit
from app.modules.auth import models as _auth
from app.modules.game_engine import models as _game_engine
from app.modules.security import models as _security
from app.modules.users import models as _users
from app.modules.wallet import models as _wallet

__all__ = ["_audit", "_auth", "_game_engine", "_security", "_users", "_wallet"]
