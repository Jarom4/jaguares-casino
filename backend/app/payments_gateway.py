"""PASARELA DE PAGOS DE PRUEBA: el ÚNICO proceso que habla con Stripe, y SOLO en modo prueba.

Se ejecuta aparte (servicio `payments` de Compose), con salida a internet y la clave secreta de Stripe; el backend no
tiene ninguna de las dos cosas. El backend le habla por una red interna propia (`pay`) con un token compartido.

Garantías:
  * Solo acepta claves `sk_test_...`. Con una clave real (`sk_live_`, `rk_live_`...) se niega a arrancar los pagos:
    así nunca se cobra dinero de verdad (el casino no tiene permiso de juego; ADR-0012).
  * Rechaza cualquier respuesta de Stripe con `livemode: true`.
  * No guarda nada ni ve datos de tarjeta: el pago se captura en la página de Stripe (Checkout).
  * Sin dependencias fuera de la biblioteca estándar; no importa la base de datos, la billetera ni la API.

API interna (JSON, cabecera `X-Internal-Token`):
  GET  /health                     -> {"ok": true, "configured": bool}
  POST /checkout                   -> crea una sesión de Checkout: {"session_id", "url"}
  GET  /checkout/<cs_test_...>     -> estado de la sesión (lo justo para que el backend decida)

Mercado Pago (Checkout Pro, ADR-0014; token en la variable de entorno MP_ACCESS_TOKEN, solo en este proceso):
  POST /mp/preference              -> crea la preferencia: {"preference_id", "init_point", "sandbox_init_point"}
  GET  /mp/payment/<id>            -> un pago (lo justo para decidir)
  GET  /mp/payments?ref=<uuid>     -> pagos de una compra (external_reference)
  POST /mp/refund                  -> devolución TOTAL de un pago: {"status"}
"""

import hmac
import http.client
import http.server
import json
import logging
import os
import re
import ssl
import sys
import time
import urllib.parse
from pathlib import Path
from typing import Any

log = logging.getLogger("vogel.payments")

STRIPE_HOST = "api.stripe.com"
MAX_BODY = 64 * 1024
CURRENCY = "mxn"
MIN_MXN = 10
MAX_MXN = 5_000
SESSION_MINUTES = 35  # Stripe exige de 30 min a 24 h; vencida, el depósito deja de contar en el límite diario
_SESSION_ID = re.compile(r"^cs_test_[A-Za-z0-9]{10,200}$")
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
# Solo los orígenes propios del casino: localhost o una IPv4 privada de la red local (la valida el backend).
_ORIGIN = re.compile(
    r"^https://(localhost|10\.\d{1,3}\.\d{1,3}\.\d{1,3}|192\.168\.\d{1,3}\.\d{1,3}|172\.(1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}):\d{2,5}$"
)


MP_HOST = "api.mercadopago.com"
_MP_PAYMENT_ID = re.compile(r"^[0-9]{1,30}$")
_URL = re.compile(r"^https?://[A-Za-z0-9.\-]+(:\d{2,5})?(/[A-Za-z0-9/_\-.?=&]*)?$")


class GatewayError(Exception):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(code)
        self.status = status
        self.code = code


def _read(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def stripe_key() -> str:
    """La clave secreta de PRUEBA. Vacía -> 503 (sin configurar). Una clave real -> rechazo permanente."""
    key = _read(os.environ.get("STRIPE_SECRET_KEY_FILE", "/run/secrets/stripe_secret_key"))
    if not key:
        raise GatewayError(503, "not_configured")
    if not key.startswith("sk_test_"):
        log.error("payments: la clave de Stripe NO es de prueba; los pagos quedan desactivados")
        raise GatewayError(503, "live_key_refused")
    return key


def internal_token() -> str:
    return _read(os.environ.get("PAYMENTS_TOKEN_FILE", "/run/secrets/payments_internal_token"))


def _stripe(
    method: str, path: str, form: dict[str, str] | None = None, idempotency: str | None = None
) -> dict[str, Any]:
    key = stripe_key()
    body = urllib.parse.urlencode(form) if form else None
    headers = {
        "Authorization": f"Bearer {key}",
        "Accept": "application/json",
        "User-Agent": "vogel-casino-local/1.0",
        "Stripe-Version": "2024-06-20",
    }
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    if idempotency:
        headers["Idempotency-Key"] = idempotency
    conn = http.client.HTTPSConnection(STRIPE_HOST, 443, timeout=20, context=ssl.create_default_context())
    try:
        conn.request(method, path, body=body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read(MAX_BODY + 1)
    except (OSError, http.client.HTTPException) as exc:
        log.warning("payments: Stripe no responde (%s)", type(exc).__name__)
        raise GatewayError(502, "stripe_unreachable") from exc
    finally:
        conn.close()
    if len(raw) > MAX_BODY:
        raise GatewayError(502, "stripe_bad_response")
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise GatewayError(502, "stripe_bad_response") from exc
    if resp.status != 200:  # noqa: PLR2004
        err = data.get("error", {}) if isinstance(data, dict) else {}
        # Solo el tipo y el código: el mensaje de Stripe puede repetir datos de la solicitud.
        log.warning("payments: Stripe respondió %s (%s/%s)", resp.status, err.get("type"), err.get("code"))
        raise GatewayError(401 if resp.status == 401 else 502, "stripe_rejected")  # noqa: PLR2004
    if not isinstance(data, dict) or data.get("livemode") is not False:
        log.error("payments: Stripe devolvió un objeto en modo REAL; se descarta")
        raise GatewayError(502, "livemode_refused")
    return data


def create_checkout(payload: dict[str, Any]) -> dict[str, str]:
    deposit_id = str(payload.get("deposit_id", ""))
    user_id = str(payload.get("user_id", ""))
    amount = payload.get("amount_mxn")
    origin = str(payload.get("origin", ""))
    if not (_UUID.fullmatch(deposit_id) and _UUID.fullmatch(user_id) and _ORIGIN.fullmatch(origin)):
        raise GatewayError(400, "invalid_request")
    if not isinstance(amount, int) or isinstance(amount, bool) or not MIN_MXN <= amount <= MAX_MXN:
        raise GatewayError(400, "invalid_amount")
    back = f"{origin}/billetera?deposito={deposit_id}"
    form = {
        "mode": "payment",
        "payment_method_types[0]": "card",
        "line_items[0][quantity]": "1",
        "line_items[0][price_data][currency]": CURRENCY,
        "line_items[0][price_data][unit_amount]": str(amount * 100),
        "line_items[0][price_data][product_data][name]": "Depósito de PRUEBA · Jaguares Casino",
        "line_items[0][price_data][product_data][description]": "Modo prueba de Stripe: no se cobra dinero real.",
        "client_reference_id": user_id,
        "metadata[deposit_id]": deposit_id,
        "metadata[user_id]": user_id,
        "success_url": back,
        "cancel_url": f"{back}&cancelado=1",
        "locale": "es",
        "expires_at": str(int(time.time()) + SESSION_MINUTES * 60),
    }
    data = _stripe("POST", "/v1/checkout/sessions", form, idempotency=f"vc-deposit-{deposit_id}")
    sid, url = str(data.get("id", "")), str(data.get("url", ""))
    if not _SESSION_ID.fullmatch(sid) or not url.startswith("https://checkout.stripe.com/"):
        raise GatewayError(502, "stripe_bad_response")
    return {"session_id": sid, "url": url}


def get_checkout(session_id: str) -> dict[str, Any]:
    if not _SESSION_ID.fullmatch(session_id):
        raise GatewayError(400, "invalid_request")
    data = _stripe("GET", f"/v1/checkout/sessions/{session_id}")
    meta = data.get("metadata") or {}
    return {
        "id": data.get("id"),
        "status": data.get("status"),  # open | complete | expired
        "payment_status": data.get("payment_status"),  # paid | unpaid | no_payment_required
        "amount_total": data.get("amount_total"),
        "currency": data.get("currency"),
        "client_reference_id": data.get("client_reference_id"),
        "deposit_id": meta.get("deposit_id") if isinstance(meta, dict) else None,
        "livemode": data.get("livemode"),
    }


def configured() -> bool:
    try:
        stripe_key()
    except GatewayError:
        return False
    return True


# ------------------------------------------------------------------------------------------------ Mercado Pago
def mp_token() -> str:
    token = os.environ.get("MP_ACCESS_TOKEN", "").strip()
    if not token:
        raise GatewayError(503, "not_configured")
    return token


def mp_configured() -> bool:
    return bool(os.environ.get("MP_ACCESS_TOKEN", "").strip())


def _mp(method: str, path: str, body: dict[str, Any] | None = None, idempotency: str | None = None) -> Any:
    token = mp_token()
    headers = {"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": "vogel-casino/1.0"}
    raw_body = json.dumps(body).encode() if body is not None else None
    if raw_body is not None:
        headers["Content-Type"] = "application/json"
    if idempotency:
        headers["X-Idempotency-Key"] = idempotency
    conn = http.client.HTTPSConnection(MP_HOST, 443, timeout=20, context=ssl.create_default_context())
    try:
        conn.request(method, path, body=raw_body, headers=headers)
        resp = conn.getresponse()
        raw = resp.read(MAX_BODY + 1)
    except (OSError, http.client.HTTPException) as exc:
        log.warning("payments: Mercado Pago no responde (%s)", type(exc).__name__)
        raise GatewayError(502, "mp_unreachable") from exc
    finally:
        conn.close()
    if resp.status == 404:  # noqa: PLR2004 - pago inexistente (p. ej. un aviso falso)
        raise GatewayError(404, "mp_not_found")
    if resp.status not in (200, 201) or len(raw) > MAX_BODY:  # noqa: PLR2004
        log.warning("payments: Mercado Pago respondió %s", resp.status)
        raise GatewayError(401 if resp.status == 401 else 502, "mp_rejected")  # noqa: PLR2004
    try:
        return json.loads(raw)
    except ValueError as exc:
        raise GatewayError(502, "mp_bad_response") from exc


def _mp_payment(p: Any) -> dict[str, Any]:
    if not isinstance(p, dict):
        raise GatewayError(502, "mp_bad_response")
    return {
        "id": str(p.get("id")),
        "status": p.get("status"),
        "currency_id": p.get("currency_id"),
        "transaction_amount": p.get("transaction_amount"),
        "external_reference": p.get("external_reference"),
        "live_mode": p.get("live_mode"),
    }


def mp_create_preference(payload: dict[str, Any]) -> dict[str, str]:
    purchase_id = str(payload.get("purchase_id", ""))
    amount = payload.get("amount_mxn")
    chips = payload.get("chips")
    back = str(payload.get("back_url", ""))
    notify = payload.get("notification_url")
    if not (_UUID.fullmatch(purchase_id) and _URL.fullmatch(back) and len(back) <= 300):
        raise GatewayError(400, "invalid_request")
    if notify is not None and not (
        isinstance(notify, str) and notify.startswith("https://") and _URL.fullmatch(notify)
    ):
        raise GatewayError(400, "invalid_request")
    for v in (amount, chips):
        if not isinstance(v, int) or isinstance(v, bool) or v <= 0:
            raise GatewayError(400, "invalid_amount")
    body: dict[str, Any] = {
        "items": [{
            "id": f"fichas-{amount}",
            "title": f"{chips:,} fichas virtuales (sin valor en dinero)",
            "description": "Fichas para jugar. No se pueden retirar ni cambiar por dinero. Compra final.",
            "quantity": 1,
            "currency_id": "MXN",
            "unit_price": amount,
        }],
        "external_reference": purchase_id,
        "back_urls": {"success": back, "failure": back, "pending": back},
        "expires": True,
        "expiration_date_to": time.strftime("%Y-%m-%dT%H:%M:%S.000+00:00", time.gmtime(time.time() + 30 * 60)),
    }  # fmt: skip
    if payload.get("auto_return"):
        body["auto_return"] = "approved"
    if notify:
        body["notification_url"] = notify
    data = _mp("POST", "/checkout/preferences", body, idempotency=f"vc-purchase-{purchase_id}")
    if not isinstance(data, dict):
        raise GatewayError(502, "mp_bad_response")
    out = {k: str(data.get(k) or "") for k in ("id", "init_point", "sandbox_init_point")}
    for k in ("init_point", "sandbox_init_point"):
        if out[k] and not out[k].startswith(("https://www.mercadopago.com", "https://sandbox.mercadopago.com")):
            raise GatewayError(502, "mp_bad_response")
    return {
        "preference_id": out["id"],
        "init_point": out["init_point"],
        "sandbox_init_point": out["sandbox_init_point"],
    }


def mp_get_payment(payment_id: str) -> dict[str, Any]:
    if not _MP_PAYMENT_ID.fullmatch(payment_id):
        raise GatewayError(400, "invalid_request")
    return _mp_payment(_mp("GET", f"/v1/payments/{payment_id}"))


def mp_search(ref: str) -> dict[str, Any]:
    if not _UUID.fullmatch(ref):
        raise GatewayError(400, "invalid_request")
    q = urllib.parse.urlencode({"external_reference": ref, "sort": "date_created", "criteria": "desc", "limit": 20})
    data = _mp("GET", f"/v1/payments/search?{q}")
    results = data.get("results") if isinstance(data, dict) else None
    if not isinstance(results, list):
        raise GatewayError(502, "mp_bad_response")
    return {"results": [_mp_payment(p) for p in results]}


def mp_refund(payload: dict[str, Any]) -> dict[str, str]:
    """Devuelve el pago COMPLETO a la misma tarjeta (sin monto: Mercado Pago devuelve todo)."""
    payment_id = str(payload.get("payment_id", ""))
    purchase_id = str(payload.get("purchase_id", ""))
    if not (_MP_PAYMENT_ID.fullmatch(payment_id) and _UUID.fullmatch(purchase_id)):
        raise GatewayError(400, "invalid_request")
    data = _mp("POST", f"/v1/payments/{payment_id}/refunds", {}, idempotency=f"vc-refund-{purchase_id}")
    return {"status": str(data.get("status") if isinstance(data, dict) else "")}


class Handler(http.server.BaseHTTPRequestHandler):
    server_version = "vc-payments"
    timeout = 15  # sin conexiones colgadas indefinidamente
    sys_version = ""

    def log_message(self, fmt: str, *args: Any) -> None:  # sin rutas con identificadores en el registro
        return

    def _send(self, status: int, body: dict[str, Any]) -> None:
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _authorized(self) -> bool:
        expected = internal_token()
        given = self.headers.get("X-Internal-Token", "")
        return bool(expected) and hmac.compare_digest(given.encode(), expected.encode())

    def _handle(self, fn: Any) -> None:
        if not self._authorized():
            self._send(401, {"error": "unauthorized"})
            return
        try:
            self._send(200, fn())
        except GatewayError as exc:
            self._send(exc.status, {"error": exc.code})
        except Exception:  # noqa: BLE001
            log.exception("payments: error inesperado")
            self._send(500, {"error": "internal"})

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/health":
            self._handle(lambda: {"ok": True, "configured": configured(), "mp_configured": mp_configured()})
        elif path.startswith("/checkout/"):
            self._handle(lambda: get_checkout(path.removeprefix("/checkout/")))
        elif path.startswith("/mp/payment/"):
            self._handle(lambda: mp_get_payment(path.removeprefix("/mp/payment/")))
        elif path == "/mp/payments":
            ref = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get("ref", [""])[0]
            self._handle(lambda: mp_search(ref))
        else:
            self._send(404, {"error": "not_found"})

    def do_POST(self) -> None:  # noqa: N802
        routes = {"/checkout": create_checkout, "/mp/preference": mp_create_preference, "/mp/refund": mp_refund}
        if self.path not in routes:
            self._send(404, {"error": "not_found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length <= 0 or length > MAX_BODY:
            self._send(400, {"error": "invalid_request"})
            return
        try:
            payload = json.loads(self.rfile.read(length))
        except ValueError:
            self._send(400, {"error": "invalid_request"})
            return
        if not isinstance(payload, dict):
            self._send(400, {"error": "invalid_request"})
            return
        self._handle(lambda: routes[self.path](payload))


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stdout, format="%(levelname)s %(name)s %(message)s")
    port = int(os.environ.get("PAYMENTS_PORT", "8100"))
    if not internal_token():
        log.error("payments: falta el token interno; no se aceptan peticiones")
    log.info("payments: pasarela escuchando (stripe=%s, mercadopago=%s)", configured(), mp_configured())
    http.server.ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()  # noqa: S104 - solo red interna `pay`  # nosec B104


if __name__ == "__main__":
    main()
