"""S12 Celery background task for periodic price-alert evaluation (Phase 4C-E)."""

from __future__ import annotations

import asyncio
from typing import Any

import structlog
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy.exc import SQLAlchemyError

from app.core.celery_app import celery_app
from app.core.database import engine
from app.core.redis import close_redis
from app.modules.notifications.service import evaluate_all_due_price_alerts

logger = structlog.get_logger(__name__)

_RETRY_BACKOFF_SECONDS = (15.0, 60.0)


async def _evaluate_price_alerts_async(batch_size: int = 200, max_batches: int = 50) -> dict[str, Any]:
    try:
        return await evaluate_all_due_price_alerts(batch_size=batch_size, max_batches=max_batches)
    finally:
        await close_redis()
        await engine.dispose()


@celery_app.task(
    bind=True,
    name="app.modules.notifications.tasks.evaluate_price_alerts",
    max_retries=2,
    soft_time_limit=60,
    time_limit=90,
)
def evaluate_price_alerts(
    self: Any,
    batch_size: int = 200,
    max_batches: int = 50,
) -> dict[str, Any]:
    """Evaluate due active price alerts in bounded `SKIP LOCKED` batches (every 30m via Beat)."""
    try:
        return asyncio.run(
            _evaluate_price_alerts_async(batch_size=batch_size, max_batches=max_batches)
        )
    except SoftTimeLimitExceeded:
        logger.warning(
            "evaluate_price_alerts_soft_timeout",
            batch_size=batch_size,
            max_batches=max_batches,
        )
        return {
            "status": "soft_timeout",
            "note": "Committed batches preserved; remaining due alerts evaluated on next tick.",
        }
    except (SQLAlchemyError, OSError, TimeoutError) as exc:
        retries = int(getattr(self.request, "retries", 0) or 0)
        if retries >= int(self.max_retries):
            logger.warning(
                "evaluate_price_alerts_retries_exhausted",
                error_type=type(exc).__name__,
                retries=retries,
            )
            return {
                "status": "failed",
                "error_type": type(exc).__name__,
            }
        idx = min(retries, len(_RETRY_BACKOFF_SECONDS) - 1)
        countdown = _RETRY_BACKOFF_SECONDS[idx]
        logger.warning(
            "evaluate_price_alerts_retrying",
            error_type=type(exc).__name__,
            retry=retries + 1,
            countdown=countdown,
        )
        raise self.retry(exc=exc, countdown=countdown) from exc
