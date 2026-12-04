"""Registro en JSON con redacción de datos sensibles. Nunca se registran contraseñas, tokens ni cookies."""

import json
import logging
import re
import sys
from datetime import UTC, datetime

_SENSITIVE_KEYS = re.compile(r"(pass|token|secret|cookie|authorization|code|hash|key)", re.IGNORECASE)
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")


def _redact(value: object) -> object:
    if isinstance(value, dict):
        return {k: ("[REDACTADO]" if _SENSITIVE_KEYS.search(str(k)) else _redact(v)) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, str):
        return _EMAIL_RE.sub("[correo]", value)
    return value


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "ts": datetime.now(UTC).isoformat(timespec="milliseconds"),
            "level": record.levelname,
            "logger": record.name,
            "msg": _redact(record.getMessage()),
        }
        for key in ("request_id", "event", "path", "status", "duration_ms"):
            if hasattr(record, key):
                payload[key] = _redact(getattr(record, key))
        if record.exc_info and record.exc_info[0] is not None:
            # Solo el tipo de excepción: el mensaje puede contener datos de la petición.
            payload["exc_type"] = record.exc_info[0].__name__
        return json.dumps(payload, ensure_ascii=False)


def configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(logging.INFO)
    # Los registros de acceso de uvicorn incluyen la ruta completa: se desactivan (Caddy ya registra accesos).
    logging.getLogger("uvicorn.access").disabled = True
