"""Errores de aplicación con respuestas uniformes que no revelan detalles internos."""

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import TimeoutError as PoolTimeoutError
from starlette.exceptions import HTTPException as StarletteHTTPException

log = logging.getLogger("vogel.errors")


class AppError(Exception):
    """Error controlado: código estable para el cliente + mensaje genérico en español."""

    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        headers: dict[str, str] | None = None,
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.headers = headers or {}
        self.extra = extra or {}


def _body(request: Request, code: str, message: str, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    err: dict[str, Any] = {
        "code": code,
        "message": message,
        "request_id": getattr(request.state, "request_id", None),
    }
    if extra:
        err.update(extra)
    return {"error": err}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            _body(request, exc.code, exc.message, exc.extra),
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Solo ubicación y tipo del fallo: nunca el valor recibido (podría ser una contraseña).
        fields = [
            {"field": ".".join(str(p) for p in e.get("loc", ())[1:]), "type": e.get("type", "invalid")}
            for e in exc.errors()
        ]
        return JSONResponse(
            _body(request, "invalid_request", "Los datos enviados no son válidos.", {"fields": fields}),
            status_code=422,
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "http_error")
        message = {404: "Recurso no encontrado.", 405: "Método no permitido."}.get(
            exc.status_code, "No se pudo completar la solicitud."
        )
        return JSONResponse(_body(request, code, message), status_code=exc.status_code)

    @app.exception_handler(PoolTimeoutError)
    async def _busy(request: Request, exc: PoolTimeoutError) -> JSONResponse:
        # Todas las conexiones a la base de datos están ocupadas: se pide reintentar (nada se aplicó a medias).
        log.warning("base_de_datos_ocupada", extra={"request_id": getattr(request.state, "request_id", None)})
        return JSONResponse(
            _body(request, "service_busy", "El servidor está ocupado. Reintenta con la misma clave en un instante."),
            status_code=503,
            headers={"Retry-After": "1"},
        )

    @app.exception_handler(Exception)
    async def _unhandled(request: Request, exc: Exception) -> JSONResponse:
        # El detalle se registra en el servidor (sin datos de la petición); el cliente solo ve un identificador.
        log.error("error_no_controlado", exc_info=exc, extra={"request_id": getattr(request.state, "request_id", None)})
        return JSONResponse(
            _body(request, "internal_error", "Ocurrió un error interno. Inténtalo de nuevo."),
            status_code=500,
        )
