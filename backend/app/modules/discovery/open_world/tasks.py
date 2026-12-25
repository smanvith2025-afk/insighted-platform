"""Celery background tasks for Open-World Product Discovery."""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete

from app.core.celery_app import celery_app
from app.core.database import async_session_factory
from app.modules.discovery.open_world.browser_worker import BrowserExtractionError, browser_pool
from app.modules.discovery.open_world.models import DiscoveryCandidate, DiscoveryJob, DiscoverySource
from app.modules.discovery.open_world.orchestrator import run_discovery_search


@celery_app.task(
    name="app.modules.discovery.open_world.tasks.run_open_world_discovery_job",
    soft_time_limit=90,
    time_limit=120,
)
def run_open_world_discovery_job(job_id: str) -> dict[str, Any]:
    """Execute a queued Open-World Discovery job asynchronously on `open_world_discovery` queue."""
    try:
        parsed_id = uuid.UUID(job_id)
    except ValueError:
        return {"status": "failed", "error": "invalid_job_id"}

    async def _exec() -> dict[str, Any]:
        async with async_session_factory() as db:
            job = await db.get(DiscoveryJob, parsed_id)
            if job is None:
                return {"status": "failed", "error": "job_not_found"}
            res = await run_discovery_search(
                db,
                raw_query=job.raw_query,
                category=job.category_slug,
                market=job.market,
                trigger_external=True,
                requested_by_user_id=job.requested_by_user_id,
                bypass_cache=True,
            )
            await db.commit()
            return {"status": res["status"], "job_id": res["job_id"]}

    return asyncio.run(_exec())


@celery_app.task(
    name="app.modules.discovery.open_world.tasks.extract_candidate_browser",
    soft_time_limit=30,
    time_limit=45,
)
def extract_candidate_browser(url: str, source_key: str) -> dict[str, Any]:
    """Isolated Playwright render task routed to `discovery_browser` queue."""

    async def _exec() -> dict[str, Any]:
        from sqlalchemy import select

        async with async_session_factory() as db:
            src = (
                await db.execute(select(DiscoverySource).where(DiscoverySource.source_key == source_key))
            ).scalar_one_or_none()
            if src is None or src.permission_status != "permitted" or not src.allowed_hosts:
                return {"status": "access_prohibited", "reason": "source_not_permitted"}
            try:
                res = await browser_pool.fetch_rendered_html(
                    url,
                    allowed_hosts=tuple(src.allowed_hosts),
                )
                return {
                    "status": "succeeded",
                    "final_url": res.final_url,
                    "status_code": res.status_code,
                    "elapsed_ms": res.elapsed_ms,
                    "html_bytes": len(res.html.encode("utf-8")),
                }
            except BrowserExtractionError as exc:
                return {"status": exc.classification, "reason": str(exc)}

    return asyncio.run(_exec())


@celery_app.task(name="app.modules.discovery.open_world.tasks.cleanup_expired_discovery_artifacts")
def cleanup_expired_discovery_artifacts(retention_days: int = 30) -> dict[str, int]:
    """Remove old failed/rejected transient candidates while preserving canonical products."""

    async def _exec() -> dict[str, int]:
        cutoff = datetime.now(UTC) - timedelta(days=retention_days)
        async with async_session_factory() as db:
            res = await db.execute(
                delete(DiscoveryCandidate).where(
                    DiscoveryCandidate.lifecycle_state.in_(("rejected", "failed")),
                    DiscoveryCandidate.created_at < cutoff,
                )
            )
            await db.commit()
            return {"deleted_candidates": int(res.rowcount or 0)}  # type: ignore[attr-defined]

    return asyncio.run(_exec())
