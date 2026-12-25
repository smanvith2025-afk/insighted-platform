"""Celery background tasks for Open-World Product Discovery.

Lifecycle design for Celery prefork workers:
- Each forked worker child process owns one dedicated asyncio event loop, one dedicated
  async SQLAlchemy engine/sessionmaker (isolated from `app.core.database.engine` which
  other modules dispose after `asyncio.run()`), and process/loop-affine Playwright state.
- `worker_process_init` resets any inherited parent-process references without closing
  parent sockets/FDs, then creates a fresh event loop for the child process.
- Sequential tasks execute on that same loop via `loop.run_until_complete(...)` so
  asyncpg pooled connections and the lazy Chromium browser singleton never cross event
  loops. Unhandled task exceptions propagate without closing the loop.
- `worker_process_shutdown` closes the browser pool, async Redis client, and worker
  SQLAlchemy engine on the owning loop before shutting down async generators and closing
  the loop.
"""

from __future__ import annotations

import asyncio
import contextlib
import os
import uuid
from collections.abc import Callable, Coroutine
from datetime import UTC, datetime, timedelta
from typing import Any, TypeVar

import structlog
from celery.exceptions import SoftTimeLimitExceeded
from celery.signals import worker_process_init, worker_process_shutdown
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.redis import close_redis, reset_redis_after_fork
from app.modules.discovery.open_world.browser_worker import (
    BrowserExtractionError,
    BrowserExtractionPool,
    browser_pool,
)
from app.modules.discovery.open_world.models import DiscoveryCandidate, DiscoveryJob, DiscoverySource
from app.modules.discovery.open_world.orchestrator import run_discovery_search

logger = structlog.get_logger(__name__)

_T = TypeVar("_T")
_DEFAULT_SHUTDOWN_TIMEOUT_SECONDS = 3.0


def _create_worker_engine() -> AsyncEngine:
    """Create a dedicated async SQLAlchemy engine owned by the Celery worker event loop."""
    return create_async_engine(
        settings.database_url,
        echo=settings.app_debug,
        pool_pre_ping=True,
        pool_size=2,
        max_overflow=2,
    )


class WorkerEventLoopRuntime:
    """Process-scoped event-loop, DB-pool, and browser-pool runtime for Celery prefork workers."""

    def __init__(
        self,
        *,
        browser_pool_instance: BrowserExtractionPool | None = None,
        engine_factory: Callable[[], AsyncEngine] | None = None,
        shutdown_timeout_seconds: float = _DEFAULT_SHUTDOWN_TIMEOUT_SECONDS,
    ) -> None:
        self._browser_pool = browser_pool_instance or browser_pool
        self._engine_factory = engine_factory or _create_worker_engine
        self._shutdown_timeout_seconds = shutdown_timeout_seconds
        self._loop: asyncio.AbstractEventLoop | None = None
        self._pid: int | None = None
        self._engine: AsyncEngine | None = None
        self._session_factory: async_sessionmaker[AsyncSession] | None = None

    @property
    def loop(self) -> asyncio.AbstractEventLoop | None:
        return self._loop

    @property
    def pid(self) -> int | None:
        return self._pid

    @property
    def engine(self) -> AsyncEngine | None:
        return self._engine

    @property
    def browser_pool(self) -> BrowserExtractionPool:
        return self._browser_pool

    def reset_after_fork(self) -> None:
        """Drop inherited parent-process async state without closing parent sockets or loop."""
        if self._engine is not None:
            with contextlib.suppress(Exception):
                self._engine.sync_engine.dispose(close=False)
        self._engine = None
        self._session_factory = None
        self._loop = None
        self._pid = os.getpid()
        reset_redis_after_fork()
        self._browser_pool.reset_after_fork()

    def initialize_worker_process(self) -> asyncio.AbstractEventLoop:
        """Initialize clean worker-process-local event loop on Celery `worker_process_init`."""
        current_pid = os.getpid()
        if self._pid == current_pid and (
            self._loop is not None or self._engine is not None or self._browser_pool.bound_loop is not None
        ):
            self.shutdown()
        else:
            self.reset_after_fork()
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        self._pid = current_pid
        logger.info("owd_worker_loop_initialized", pid=self._pid)
        return loop

    def ensure_loop(self) -> asyncio.AbstractEventLoop:
        """Return the active event loop for the current process, lazily creating one if needed."""
        current_pid = os.getpid()
        if self._pid is not None and self._pid != current_pid:
            self.reset_after_fork()
        if self._loop is None or self._loop.is_closed():
            if self._engine is not None:
                with contextlib.suppress(Exception):
                    self._engine.sync_engine.dispose(close=False)
                self._engine = None
                self._session_factory = None
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            self._loop = loop
            self._pid = current_pid
        return self._loop

    def get_session_factory(self) -> async_sessionmaker[AsyncSession]:
        """Return the sessionmaker bound to the current worker process's event loop."""
        self.ensure_loop()
        if self._engine is None or self._session_factory is None:
            self._engine = self._engine_factory()
            self._session_factory = async_sessionmaker(
                bind=self._engine,
                class_=AsyncSession,
                expire_on_commit=False,
                autoflush=False,
            )
        return self._session_factory

    def run(self, coro: Coroutine[Any, Any, _T]) -> _T:
        """Execute a coroutine on the worker-process event loop without closing the loop."""
        loop = self.ensure_loop()
        asyncio.set_event_loop(loop)
        return loop.run_until_complete(coro)

    def shutdown(self) -> None:
        """Close browser pool, Redis client, worker DB engine, and event loop on worker exit."""
        if self._pid is not None and self._pid != os.getpid():
            self.reset_after_fork()
            return
        loop = self._loop
        if loop is not None and not loop.is_closed():
            asyncio.set_event_loop(loop)

            async def _teardown() -> None:
                try:
                    await self._browser_pool.close()
                except Exception as exc:
                    logger.warning("owd_worker_browser_close_failed", error_type=type(exc).__name__)
                try:
                    await close_redis()
                except Exception as exc:
                    logger.warning("owd_worker_redis_close_failed", error_type=type(exc).__name__)
                if self._engine is not None:
                    try:
                        await asyncio.wait_for(
                            self._engine.dispose(),
                            timeout=self._shutdown_timeout_seconds,
                        )
                    except Exception as exc:
                        logger.warning("owd_worker_engine_dispose_failed", error_type=type(exc).__name__)

            try:
                loop.run_until_complete(_teardown())
                pending = [t for t in asyncio.all_tasks(loop) if not t.done()]
                for task in pending:
                    task.cancel()
                if pending:
                    with contextlib.suppress(TimeoutError, Exception):
                        loop.run_until_complete(
                            asyncio.wait_for(
                                asyncio.gather(*pending, return_exceptions=True),
                                timeout=self._shutdown_timeout_seconds,
                            )
                        )
                with contextlib.suppress(TimeoutError, Exception):
                    loop.run_until_complete(
                        asyncio.wait_for(
                            loop.shutdown_asyncgens(),
                            timeout=self._shutdown_timeout_seconds,
                        )
                    )
                with contextlib.suppress(TimeoutError, Exception):
                    loop.run_until_complete(
                        asyncio.wait_for(
                            loop.shutdown_default_executor(),
                            timeout=self._shutdown_timeout_seconds,
                        )
                    )
            finally:
                loop.close()
                asyncio.set_event_loop(None)
        else:
            if self._engine is not None:
                with contextlib.suppress(Exception):
                    self._engine.sync_engine.dispose(close=False)
            self._browser_pool.reset_after_fork()

        self._loop = None
        self._pid = None
        self._engine = None
        self._session_factory = None
        logger.info("owd_worker_loop_shutdown", pid=os.getpid())


worker_runtime = WorkerEventLoopRuntime()


@worker_process_init.connect
def _on_worker_process_init(**_kwargs: Any) -> None:
    worker_runtime.initialize_worker_process()


@worker_process_shutdown.connect
def _on_worker_process_shutdown(**_kwargs: Any) -> None:
    worker_runtime.shutdown()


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
        session_factory = worker_runtime.get_session_factory()
        try:
            async with session_factory() as db:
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
        finally:
            await close_redis()

    return worker_runtime.run(_exec())


@celery_app.task(
    name="app.modules.discovery.open_world.tasks.extract_candidate_browser",
    soft_time_limit=30,
    time_limit=45,
)
def extract_candidate_browser(url: str, source_key: str) -> dict[str, Any]:
    """Isolated Playwright render task routed to `discovery_browser` queue."""

    async def _exec() -> dict[str, Any]:
        # Release the PostgreSQL connection immediately after reading source metadata
        # so the DB pool is never held open across a 30-45s browser render.
        session_factory = worker_runtime.get_session_factory()
        async with session_factory() as db:
            src = (
                await db.execute(select(DiscoverySource).where(DiscoverySource.source_key == source_key))
            ).scalar_one_or_none()
            allowed_hosts = (
                tuple(src.allowed_hosts)
                if src is not None and src.permission_status == "permitted" and src.allowed_hosts
                else ()
            )
        if not allowed_hosts:
            return {"status": "access_prohibited", "reason": "source_not_permitted"}
        try:
            res = await worker_runtime.browser_pool.fetch_rendered_html(
                url,
                allowed_hosts=allowed_hosts,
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

    try:
        return worker_runtime.run(_exec())
    except SoftTimeLimitExceeded:
        logger.warning(
            "extract_candidate_browser_soft_timeout",
            url=url,
            source_key=source_key,
            pid=os.getpid(),
        )
        raise


@celery_app.task(name="app.modules.discovery.open_world.tasks.cleanup_expired_discovery_artifacts")
def cleanup_expired_discovery_artifacts(retention_days: int = 30) -> dict[str, int]:
    """Remove old failed/rejected transient candidates while preserving canonical products."""

    async def _exec() -> dict[str, int]:
        cutoff = datetime.now(UTC) - timedelta(days=retention_days)
        session_factory = worker_runtime.get_session_factory()
        async with session_factory() as db:
            res = await db.execute(
                delete(DiscoveryCandidate).where(
                    DiscoveryCandidate.lifecycle_state.in_(("rejected", "failed")),
                    DiscoveryCandidate.created_at < cutoff,
                )
            )
            await db.commit()
            return {"deleted_candidates": int(res.rowcount or 0)}  # type: ignore[attr-defined]

    return worker_runtime.run(_exec())


@celery_app.task(
    name="app.modules.discovery.open_world.tasks.enrich_variant_intelligence_task",
    soft_time_limit=60,
    time_limit=75,
)
def enrich_variant_intelligence_task(variant_id_str: str) -> dict[str, Any]:
    """Asynchronously collect live owner/professional reviews & topic sentiment for a variant."""

    async def _exec() -> dict[str, Any]:
        from app.modules.reviews.collector import collect_reviews_for_variant

        vid = uuid.UUID(variant_id_str)
        session_factory = worker_runtime.get_session_factory()
        async with session_factory() as db:
            outcome = await collect_reviews_for_variant(db, vid)
            await db.commit()
            return outcome

    return worker_runtime.run(_exec())


@celery_app.task(
    name="app.modules.discovery.open_world.tasks.enrich_variant_research_task",
    soft_time_limit=90,
    time_limit=110,
)
def enrich_variant_research_task(variant_id_str: str) -> dict[str, Any]:
    """Run configuration-safe spec enrichment + multi-source review research for a variant."""

    async def _exec() -> dict[str, Any]:
        from app.modules.reviews.collector import collect_reviews_for_variant
        from app.modules.specifications.enrichment import enrich_variant_specifications

        vid = uuid.UUID(variant_id_str)
        session_factory = worker_runtime.get_session_factory()
        async with session_factory() as db:
            spec_res = await enrich_variant_specifications(db, vid)
            rev_res = await collect_reviews_for_variant(db, vid)
            await db.commit()
            return {"variant_id": variant_id_str, "specifications": spec_res, "reviews": rev_res}

    return worker_runtime.run(_exec())


@celery_app.task(
    name="app.modules.discovery.open_world.tasks.backfill_incomplete_laptops_task",
    soft_time_limit=240,
    time_limit=280,
)
def backfill_incomplete_laptops_task(limit: int = 10) -> dict[str, Any]:
    """Incrementally enrich active laptop variants with fewest specs/reviews."""

    async def _exec() -> dict[str, Any]:
        from sqlalchemy import func

        from app.modules.discovery.models import Product, ProductCategory, ProductVariant
        from app.modules.reviews.collector import collect_reviews_for_variant
        from app.modules.specifications.enrichment import enrich_variant_specifications
        from app.modules.specifications.models import ProductSpecification

        session_factory = worker_runtime.get_session_factory()
        async with session_factory() as db:
            rows = (
                await db.execute(
                    select(ProductVariant.id, func.count(ProductSpecification.id).label("sc"))
                    .join(Product, Product.id == ProductVariant.product_id)
                    .join(ProductCategory, ProductCategory.id == Product.category_id)
                    .outerjoin(ProductSpecification, ProductSpecification.variant_id == ProductVariant.id)
                    .where(
                        Product.is_active.is_(True),
                        Product.deleted_at.is_(None),
                        ProductCategory.slug == "laptops-workstations",
                    )
                    .group_by(ProductVariant.id)
                    .order_by(func.count(ProductSpecification.id).asc())
                    .limit(max(1, min(limit, 30)))
                )
            ).all()
            enriched_specs = 0
            added_revs = 0
            for vid, _sc in rows:
                s_res = await enrich_variant_specifications(db, vid)
                r_res = await collect_reviews_for_variant(db, vid)
                enriched_specs += int(s_res.get("added_specs") or 0)
                added_revs += int(r_res.get("added_reviews") or 0) + int(r_res.get("added_pro_reviews") or 0)
            await db.commit()
            return {"variants_processed": len(rows), "added_specs": enriched_specs, "added_reviews": added_revs}

    return worker_runtime.run(_exec())
