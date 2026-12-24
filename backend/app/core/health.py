"""Container liveness and dependency readiness endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Response, status

from app.core.celery_app import check_celery_broker
from app.core.config import settings
from app.core.database import check_db_connection, get_alembic_revision
from app.core.redis import check_redis_connection

router = APIRouter(tags=["health"])


@router.get("/health/live", summary="Liveness probe")
async def health_live() -> dict[str, Any]:
    """Process liveness check (never touches external dependencies)."""
    return {
        "status": "alive",
        "service": "insighted-api",
        "environment": settings.app_env,
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.get("/health/ready", summary="Readiness probe")
async def health_ready(response: Response) -> dict[str, Any]:
    """Dependency readiness check verifying PostgreSQL 16, Redis 7, and Celery broker."""
    db_ok, db_err = await check_db_connection()
    redis_ok, redis_err = await check_redis_connection()
    broker_ok, broker_err = check_celery_broker()
    revision = await get_alembic_revision() if db_ok else None

    all_ready = db_ok and redis_ok and broker_ok
    if not all_ready:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE

    return {
        "status": "ready" if all_ready else "degraded",
        "service": "insighted-api",
        "environment": settings.app_env,
        "timestamp": datetime.now(UTC).isoformat(),
        "checks": {
            "postgres": {
                "status": "ok" if db_ok else "error",
                "error": db_err,
                "alembic_revision": revision,
            },
            "redis": {
                "status": "ok" if redis_ok else "error",
                "error": redis_err,
            },
            "celery_broker": {
                "status": "ok" if broker_ok else "error",
                "error": broker_err,
            },
        },
    }
