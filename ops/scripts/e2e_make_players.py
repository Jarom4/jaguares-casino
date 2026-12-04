"""Crea jugadores de PRUEBA para el E2E de Dados directamente en la base de desarrollo (verificados, con su saldo inicial
por la vía contable normal). Existe porque el registro por la interfaz tiene un límite de 10 por hora y por IP (control de
seguridad que NO se debe debilitar) y la batería E2E ya lo agota. Imprime SOLO un JSON con correo y contraseña de cada uno.
Uso (dentro del contenedor backend):  E2E_PLAYER_COUNT=8 python - < ops/scripts/e2e_make_players.py
El jugador de saldo insuficiente lo prepara aparte `e2e_low_balance.py` (R1: exige dos firmas en la tesorería).
"""

import asyncio
import json
import os
import re
import secrets
from datetime import UTC, datetime

from app.db.session import get_sessionmaker
from app.modules.auth import passwords
from app.modules.security.models import UserRole
from app.modules.security.rbac import ROLE_PLAYER
from app.modules.users.models import Profile, User
from app.modules.wallet.ledger import grant_signup


async def make(i: int) -> dict[str, str]:
    email = f"e2e.dp{i}.{secrets.token_hex(4)}@example.com"
    alias = f"e2e_dp{i}_{secrets.token_hex(3)}"
    pw = re.sub(r"[^A-Za-z0-9]", "", secrets.token_urlsafe(18)) + " sin-simbolos-pero-larga"
    pw_hash = await passwords.hash_password(pw)
    now = datetime.now(UTC)
    async with get_sessionmaker()() as db:
        user = User(email=email, password_hash=pw_hash, status="active", email_verified_at=now, age_confirmed_at=now)
        db.add(user)
        await db.flush()
        db.add(Profile(user_id=user.id, alias=alias))
        if os.environ.get("E2E_WITH_ROLE") == "1":  # como una cuenta registrada de verdad (rol jugador)
            db.add(UserRole(user_id=user.id, role=ROLE_PLAYER))
        await grant_signup(db, user.id)
        await db.commit()
    return {"email": email, "password": pw}


async def main() -> None:
    n = int(os.environ.get("E2E_PLAYER_COUNT", "8"))
    out = [await make(i) for i in range(n)]
    print(json.dumps(out))


asyncio.run(main())
