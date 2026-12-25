"""InsightEd FastAPI application entrypoint (Phase 2 Foundation)."""

from __future__ import annotations

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from app import models as _models  # noqa: F401 - register all SQLAlchemy models
from app.core.config import settings
from app.core.database import engine
from app.core.errors import register_error_handlers
from app.core.health import router as health_router
from app.core.ids import new_uuid7
from app.core.logging import configure_logging
from app.core.metrics import record_http_request
from app.core.metrics import router as metrics_router
from app.core.redis import close_redis
from app.modules import api_v1_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Configure structured logging on startup and close pools cleanly on shutdown."""
    configure_logging(settings.log_level)
    yield
    await close_redis()
    await engine.dispose()


def create_app() -> FastAPI:
    """Construct and configure the FastAPI modular monolith application."""
    application = FastAPI(
        title=f"{settings.app_name} API",
        version="0.1.0",
        description="InsightEd modular monolith API (Phase 2 Foundation — 13 logical modules).",
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )

    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @application.middleware("http")
    async def attach_request_id(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        req_id = request.headers.get("X-Request-ID") or f"req_{new_uuid7().hex}"
        request.state.request_id = req_id
        t0 = time.perf_counter()
        response = await call_next(request)
        duration = time.perf_counter() - t0
        route = request.scope.get("route")
        route_path = getattr(route, "path", request.url.path)
        record_http_request(
            method=request.method,
            path=route_path,
            status_code=response.status_code,
            duration_seconds=duration,
        )
        response.headers["X-Request-ID"] = req_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        return response

    register_error_handlers(application)
    application.include_router(health_router)
    application.include_router(metrics_router)
    application.include_router(api_v1_router, prefix=settings.api_v1_prefix)
    return application


app = create_app()
