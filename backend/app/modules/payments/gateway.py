"""Cliente de la pasarela interna de pagos de PRUEBA (`app.payments_gateway`, servicio `payments`).

El backend no tiene salida a internet ni la clave de Stripe: todo pasa por esta llamada HTTP en la red interna `pay`,
autenticada con un token compartido. Las funciones son síncronas (biblioteca estándar); el servicio las ejecuta en un
hilo para no bloquear el bucle de eventos.
"""

import http.client
import json
import urllib.parse
from pathlib import Path
from typing import Any

from app.core.config import get_settings

TIMEOUT = 25
MAX_BODY = 64 * 1024


class GatewayError(Exception):
    """La pasarela no pudo atender (sin configurar, Stripe caído o respuesta inválida). `code` es estable."""

    def __init__(self, code: str, status: int = 502) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


def _token() -> str:
    try:
        return Path(get_settings().payments_token_file).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _call(method: str, path: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    token = _token()
    if not token:
        raise GatewayError("not_configured", 503)
    base = urllib.parse.urlsplit(get_settings().payments_url)
    body = json.dumps(payload).encode() if payload is not None else None
    headers = {"X-Internal-Token": token, "Accept": "application/json"}
    if body is not None:
        headers["Content-Type"] = "application/json"
    conn = http.client.HTTPConnection(base.hostname or "payments", base.port or 80, timeout=TIMEOUT)
    try:
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read(MAX_BODY + 1)
    except (OSError, http.client.HTTPException) as exc:
        raise GatewayError("gateway_unreachable", 503) from exc
    finally:
        conn.close()
    try:
        data = json.loads(raw) if len(raw) <= MAX_BODY else None
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise GatewayError("gateway_bad_response")
    if resp.status != 200:  # noqa: PLR2004
        code = str(data.get("error") or "gateway_error")
        raise GatewayError(code, 503 if code in {"not_configured", "live_key_refused"} else 502)
    return data


def health() -> dict[str, Any]:
    return _call("GET", "/health")


def create_checkout(*, deposit_id: str, user_id: str, amount_mxn: int, origin: str) -> dict[str, Any]:
    return _call(
        "POST",
        "/checkout",
        {"deposit_id": deposit_id, "user_id": user_id, "amount_mxn": amount_mxn, "origin": origin},
    )


def get_checkout(session_id: str) -> dict[str, Any]:
    return _call("GET", f"/checkout/{urllib.parse.quote(session_id, safe='')}")


# ------------------------------------------------------------------------------------------------ Mercado Pago
def mp_create_preference(
    *, purchase_id: str, amount_mxn: int, chips: int, back_url: str, notification_url: str | None, auto_return: bool
) -> dict[str, Any]:
    return _call(
        "POST",
        "/mp/preference",
        {
            "purchase_id": purchase_id, "amount_mxn": amount_mxn, "chips": chips, "back_url": back_url,
            "notification_url": notification_url, "auto_return": auto_return,
        },
    )  # fmt: skip


def mp_get_payment(payment_id: str) -> dict[str, Any]:
    return _call("GET", f"/mp/payment/{urllib.parse.quote(payment_id, safe='')}")


def mp_search(purchase_id: str) -> list[dict[str, Any]]:
    return list(_call("GET", f"/mp/payments?ref={urllib.parse.quote(purchase_id, safe='')}")["results"])


def mp_refund(*, payment_id: str, purchase_id: str) -> dict[str, Any]:
    return _call("POST", "/mp/refund", {"payment_id": payment_id, "purchase_id": purchase_id})
