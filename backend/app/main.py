"""VOGEL CASINO - backend (H1: identidad y autenticación)."""

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.api.health import router as health_router
from app.api.v1.adjustments import router as adjustments_router
from app.api.v1.admin import router as admin_router
from app.api.v1.admin_panel import router as admin_panel_router
from app.api.v1.arcade import router as arcade_router
from app.api.v1.auth import router as auth_router
from app.api.v1.games import router as games_router
from app.api.v1.pagos import router as pagos_router
from app.api.v1.me import router as me_router
from app.api.v1.sports import router as sports_router
from app.api.v1.wallet import router as wallet_router
from app.core.config import get_settings
from app.core.errors import AppError, install_error_handlers
from app.core.logging import configure_logging
from app.modules.security.csrf import check_origin

configure_logging()
log = logging.getLogger("vogel.http")


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Al arrancar se publican (de forma idempotente e inmutable) los juegos de producción."""
    from app.modules.game_engine.bootstrap import publish_builtin_games  # noqa: PLC0415

    try:
        published = await publish_builtin_games()
        log.info("juegos_publicados", extra={"event": "games_published", "games": published})
    except Exception:  # noqa: BLE001 - la falta de base de datos al arrancar no debe impedir que el proceso levante
        log.exception("publicacion_de_juegos_fallida")
    task = asyncio.create_task(_sports_settler()) if get_settings().app_env != "test" else None
    yield
    if task is not None:
        task.cancel()


async def _sports_settler() -> None:
    """Fase 2: liquida cada minuto los boletos de partidos con resultado y reembolsa los anulados o vencidos (una
    réplica del backend; cada boleto se liquida una sola vez: la ronda se bloquea y la base exige el pago exacto)."""
    from app.modules.game_engine.engine import get_engine  # noqa: PLC0415
    from app.modules.sports.service import SportsBook  # noqa: PLC0415

    while True:
        await asyncio.sleep(get_settings().sports_settle_interval_seconds)
        try:
            done = await SportsBook(get_engine()).settle_due()
            if any(done.values()):
                log.info("boletos_liquidados", extra={"event": "sports_settled", **done})
        except Exception:  # noqa: BLE001 - la base caída no detiene el backend; se reintenta
            log.exception("liquidacion_deportiva_fallida")


# Sin documentación interactiva expuesta (reduce superficie de ataque).
app = FastAPI(title="Jaguares Casino", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
install_error_handlers(app)

API_HEADERS = {
    "Cache-Control": "no-store",
    "Pragma": "no-cache",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Cross-Origin-Resource-Policy": "same-origin",
    "Referrer-Policy": "no-referrer",
}


@app.middleware("http")
async def security_middleware(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
    request.state.request_id = uuid.uuid4().hex
    started = time.perf_counter()
    if request.url.path.startswith("/api/"):
        try:
            check_origin(request)  # CSRF: Origin estricto en toda mutación
        except AppError as exc:
            response: Response = JSONResponse(
                {"error": {"code": exc.code, "message": exc.message, "request_id": request.state.request_id}},
                status_code=exc.status_code,
            )
        else:
            response = await call_next(request)
    else:
        response = await call_next(request)
    if request.url.path.startswith("/api/"):
        for k, v in API_HEADERS.items():
            response.headers[k] = v
    response.headers["X-Request-ID"] = request.state.request_id
    # Registro mínimo: método, ruta SIN parámetros, estado y duración. Nunca cabeceras, cookies ni cuerpos.
    log.info(
        "http",
        extra={
            "event": "http",
            "request_id": request.state.request_id,
            "path": request.url.path,
            "status": response.status_code,
            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
        },
    )
    return response


app.include_router(health_router)
app.include_router(auth_router)
app.include_router(me_router)
app.include_router(admin_router)
app.include_router(adjustments_router)
app.include_router(wallet_router)
app.include_router(games_router)
app.include_router(arcade_router)
app.include_router(admin_panel_router)
app.include_router(sports_router)
app.include_router(pagos_router)
