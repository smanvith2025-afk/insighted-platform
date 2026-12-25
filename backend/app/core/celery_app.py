"""Celery worker and Beat scheduler configuration (JSON-only, UTC)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from celery import Celery
from celery.schedules import crontab
from kombu import Connection

from app.core.config import settings

celery_app = Celery(
    "insighted",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend,
    include=[
        "app.modules.auth_profiles.tasks",
        "app.modules.pricing.tasks",
        "app.modules.notifications.tasks",
        "app.modules.discovery.open_world.tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    result_serializer="json",
    accept_content=["json"],
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    broker_connection_retry_on_startup=True,
    result_expires=3600,
    task_routes={
        "app.modules.pricing.tasks.*": {"queue": "pricing_sync"},
        "app.modules.discovery.open_world.tasks.run_open_world_discovery_job": {
            "queue": "open_world_discovery"
        },
        "app.modules.discovery.open_world.tasks.extract_candidate_browser": {
            "queue": "discovery_browser"
        },
        "app.modules.discovery.open_world.tasks.cleanup_expired_discovery_artifacts": {
            "queue": "open_world_discovery"
        },
        "app.modules.discovery.open_world.tasks.enrich_variant_research_task": {
            "queue": "open_world_discovery"
        },
        "app.modules.discovery.open_world.tasks.backfill_incomplete_laptops_task": {
            "queue": "open_world_discovery"
        },
    },
    beat_schedule={
        "insighted-heartbeat-every-5-min": {
            "task": "app.core.celery_app.heartbeat",
            "schedule": 300.0,
        },
        "s1-purge-expired-verification-docs-daily": {
            "task": "app.modules.auth_profiles.tasks.purge_expired_verification_docs",
            "schedule": crontab(hour=2, minute=30),
        },
        "s4-provider-sync-dispatch-hourly": {
            "task": "app.modules.pricing.tasks.scheduled_provider_sync_dispatch",
            "schedule": crontab(minute=15),
        },
        "s4-sweep-expired-offers-15m": {
            "task": "app.modules.pricing.tasks.sweep_expired_offers",
            "schedule": 900.0,
        },
        "s12-evaluate-price-alerts-30m": {
            "task": "app.modules.notifications.tasks.evaluate_price_alerts",
            "schedule": 1800.0,
        },
        "s3-cleanup-discovery-artifacts-daily": {
            "task": "app.modules.discovery.open_world.tasks.cleanup_expired_discovery_artifacts",
            "schedule": crontab(hour=3, minute=15),
        },
    },
)


@celery_app.task(name="app.core.celery_app.ping")
def ping() -> dict[str, str]:
    """Baseline verification task proving worker round-trip via Redis."""
    return {
        "status": "pong",
        "timestamp": datetime.now(UTC).isoformat(),
    }


@celery_app.task(name="app.core.celery_app.heartbeat")
def heartbeat() -> dict[str, str]:
    """Scheduled Beat heartbeat task (Phase 2 foundation)."""
    return {
        "status": "heartbeat_ok",
        "timestamp": datetime.now(UTC).isoformat(),
    }


def check_celery_broker() -> tuple[bool, str | None]:
    """Verify Celery broker connectivity with a short timeout."""
    try:
        with Connection(settings.celery_broker_url, connect_timeout=2) as conn:
            conn.ensure_connection(max_retries=1)
        return True, None
    except Exception as exc:  # pragma: no cover - verified in readiness tests
        return False, type(exc).__name__


def inspect_active_workers(timeout: float = 1.5) -> dict[str, Any]:
    """Best-effort check for online Celery workers without blocking readiness."""
    try:
        replies = celery_app.control.ping(timeout=timeout)
        return {"online_workers": len(replies or [])}
    except Exception:
        return {"online_workers": 0}
