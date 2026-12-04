"""Protección CSRF: (1) verificación estricta de Origin en toda mutación y (2) token por sesión.

El token es HMAC(clave de la aplicación, id de sesión): no se guarda, no se puede adivinar y muere con la sesión.
Además la cookie de sesión es SameSite=Lax y no hay CORS (mismo origen).
"""

from fastapi import Request

from app.core.config import get_settings
from app.core.crypto import constant_time_equals, hmac_sha256
from app.core.errors import AppError
from app.modules.security.netinfo import is_lan_request

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def csrf_token_for(session_id: str) -> str:
    return hmac_sha256(session_id, purpose="csrf")


def check_origin(request: Request) -> None:
    """Exige que el Origin sea EXACTAMENTE el del canal por el que entró la mutación: localhost solo acepta el origen
    público y el puerto de la red local solo el suyo (con la LAN apagada no se acepta nada que llegue por ahí)."""
    # El aviso de Mercado Pago llega sin Origin ni sesión; no mueve nada por sí mismo (vuelve a consultar el pago).
    if request.method in SAFE_METHODS or request.url.path == "/api/pagos/webhook":
        return
    origin = request.headers.get("origin")
    settings = get_settings()
    expected = settings.lan_origin if is_lan_request(request) else settings.public_origin
    if origin is None or not expected or origin != expected:
        raise AppError(403, "csrf_origin", "Solicitud rechazada por seguridad (origen no permitido).")


def verify_csrf_token(session_id: str, presented: str | None) -> None:
    if not presented or not constant_time_equals(presented, csrf_token_for(session_id)):
        raise AppError(403, "csrf_token", "Solicitud rechazada por seguridad (token inválido).")
