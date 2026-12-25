"""S4 Celery background tasks isolated on the `pricing_sync` queue (Phase 4B)."""

from __future__ import annotations

import asyncio
import random
import uuid
from datetime import UTC, datetime
from typing import Any

import structlog
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select

from app.core.celery_app import celery_app
from app.core.database import async_session_factory, engine
from app.core.redis import close_redis
from app.core.safe_http import (
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUpstreamError,
    SsrfBlockedError,
)
from app.modules.pricing.models import ProviderConfig, ProviderSyncRun
from app.modules.pricing.providers.base import (
    MalformedProviderResponseError,
    ProviderCredentialsMissingError,
    ProviderDisabledError,
    UnsupportedOperationError,
)
from app.modules.pricing.service import execute_provider_sync_run, sweep_expired_offers_drain

logger = structlog.get_logger(__name__)

_BACKOFF_SCHEDULE_SECONDS = (2.0, 8.0, 30.0)


def _compute_retry_countdown(retries_so_far: int, exc: Exception) -> float:
    if isinstance(exc, ProviderRateLimitError) and exc.retry_after_seconds is not None:
        return max(1.0, min(exc.retry_after_seconds, 60.0))
    idx = min(max(0, retries_so_far), len(_BACKOFF_SCHEDULE_SECONDS) - 1)
    return _BACKOFF_SCHEDULE_SECONDS[idx] + random.uniform(0.0, 1.0)


async def _run_sync_async(
    *,
    sync_run_id: uuid.UUID,
    provider_key: str,
    query: str | None,
    identifiers: list[tuple[str, str]] | None,
    max_pages: int,
    page_size: int,
    is_final_attempt: bool,
) -> dict[str, Any]:
    try:
        async with async_session_factory() as session:
            run = await execute_provider_sync_run(
                session,
                sync_run_id=sync_run_id,
                provider_key=provider_key,
                query=query,
                identifiers=identifiers,
                max_pages=max_pages,
                page_size=page_size,
                is_final_attempt=is_final_attempt,
            )
            return {
                "sync_run_id": str(run.id),
                "provider_key": provider_key,
                "status": run.status,
                "items_fetched": run.items_fetched,
                "items_exact_matched": run.items_exact_matched,
                "items_quarantined": run.items_quarantined,
                "conflicts_logged": run.conflicts_logged,
            }
    finally:
        await close_redis()
        await engine.dispose()


async def _mark_terminal_failed(sync_run_id: uuid.UUID, summary: str) -> None:
    try:
        async with async_session_factory() as session:
            run = await session.get(ProviderSyncRun, sync_run_id)
            if run is not None and run.status == "running":
                run.status = "failed"
                run.finished_at = datetime.now(UTC)
                run.error_summary = summary[:490]
                await session.commit()
    finally:
        await engine.dispose()


@celery_app.task(
    bind=True,
    name="app.modules.pricing.tasks.run_provider_sync",
    max_retries=3,
    soft_time_limit=120,
    time_limit=150,
)
def run_provider_sync(
    self: Any,
    *,
    sync_run_id: str,
    provider_key: str,
    query: str | None = None,
    identifiers: list[list[str]] | None = None,
    max_pages: int = 1,
    page_size: int = 20,
) -> dict[str, Any]:
    """Execute one provider sync batch with strict retry policy and safe timeout handling."""
    run_uuid = uuid.UUID(sync_run_id)
    id_tuples = [(pair[0], pair[1]) for pair in (identifiers or []) if len(pair) == 2]
    is_final_attempt = self.request.retries >= self.max_retries
    try:
        return asyncio.run(
            _run_sync_async(
                sync_run_id=run_uuid,
                provider_key=provider_key,
                query=query,
                identifiers=id_tuples or None,
                max_pages=max_pages,
                page_size=page_size,
                is_final_attempt=is_final_attempt,
            )
        )
    except SoftTimeLimitExceeded:
        asyncio.run(_mark_terminal_failed(run_uuid, "Sync exceeded soft time limit."))
        logger.warning("provider_sync_soft_timeout", provider_key=provider_key, sync_run_id=sync_run_id)
        return {"sync_run_id": sync_run_id, "provider_key": provider_key, "status": "failed"}
    except (
        ProviderAuthError,
        ProviderDisabledError,
        ProviderCredentialsMissingError,
        SsrfBlockedError,
        MalformedProviderResponseError,
        UnsupportedOperationError,
    ) as exc:
        logger.warning(
            "provider_sync_non_retryable_failure",
            provider_key=provider_key,
            sync_run_id=sync_run_id,
            error_code=getattr(exc, "code", type(exc).__name__),
        )
        return {"sync_run_id": sync_run_id, "provider_key": provider_key, "status": "failed"}
    except (ProviderRateLimitError, ProviderTimeoutError, ProviderUpstreamError) as exc:
        if isinstance(exc, ProviderUpstreamError) and not exc.retryable:
            return {"sync_run_id": sync_run_id, "provider_key": provider_key, "status": "failed"}
        if is_final_attempt:
            logger.warning(
                "provider_sync_retries_exhausted",
                provider_key=provider_key,
                sync_run_id=sync_run_id,
                error_code=getattr(exc, "code", type(exc).__name__),
            )
            return {"sync_run_id": sync_run_id, "provider_key": provider_key, "status": "failed"}
        countdown = _compute_retry_countdown(self.request.retries, exc)
        raise self.retry(exc=exc, countdown=countdown) from exc
    except Exception as exc:
        asyncio.run(_mark_terminal_failed(run_uuid, f"Unexpected worker error: {type(exc).__name__}"))
        logger.warning(
            "provider_sync_unexpected_failure",
            provider_key=provider_key,
            sync_run_id=sync_run_id,
            error_type=type(exc).__name__,
        )
        return {"sync_run_id": sync_run_id, "provider_key": provider_key, "status": "failed"}


async def _dispatch_scheduled_async() -> dict[str, Any]:
    """Check enabled providers with sync schedules (no-op while all providers are disabled)."""
    try:
        async with async_session_factory() as session:
            enabled = (
                (
                    await session.execute(
                        select(ProviderConfig).where(
                            ProviderConfig.is_enabled.is_(True),
                            ProviderConfig.sync_interval_minutes.is_not(None),
                        )
                    )
                )
                .scalars()
                .all()
            )
            return {
                "dispatched": 0,
                "eligible_providers": [p.provider_key for p in enabled],
                "note": "Catalog sync scheduling awaits target-list policy in Phase 4C.",
            }
    finally:
        await engine.dispose()


@celery_app.task(
    name="app.modules.pricing.tasks.scheduled_provider_sync_dispatch",
)
def scheduled_provider_sync_dispatch() -> dict[str, Any]:
    """Periodic Beat dispatcher (safe no-op while providers remain disabled)."""
    return asyncio.run(_dispatch_scheduled_async())


async def _sweep_expired_offers_async(batch_size: int = 500, max_batches: int = 20) -> dict[str, Any]:
    try:
        return await sweep_expired_offers_drain(batch_size=batch_size, max_batches=max_batches)
    finally:
        await close_redis()
        await engine.dispose()


@celery_app.task(
    name="app.modules.pricing.tasks.sweep_expired_offers",
    soft_time_limit=60,
    time_limit=90,
)
def sweep_expired_offers(batch_size: int = 500, max_batches: int = 20) -> dict[str, Any]:
    """Periodic idempotent sweep draining expired active offers in bounded batches (C-09)."""
    try:
        return asyncio.run(_sweep_expired_offers_async(batch_size=batch_size, max_batches=max_batches))
    except SoftTimeLimitExceeded:
        logger.warning(
            "sweep_expired_offers_soft_timeout",
            batch_size=batch_size,
            max_batches=max_batches,
        )
        return {"status": "soft_timeout", "note": "Committed batches preserved; remaining rows drain next tick."}
