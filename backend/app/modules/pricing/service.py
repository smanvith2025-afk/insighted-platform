"""S4 Phase 4B domain service: provider admin, resilience orchestration, sync & partner import."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import time
import uuid
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, Overflow
from typing import Any
from urllib.parse import urlsplit

import httpx
import structlog
from fastapi import HTTPException, status
from redis.exceptions import RedisError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.logging import scrub_text_secrets, scrub_url_secrets
from app.core.rate_limit import enforce_rate_limit
from app.core.redis import get_redis
from app.core.safe_http import (
    DnsResolver,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUpstreamError,
    SafeHttpError,
    SsrfBlockedError,
)
from app.core.security import hash_ip
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery.identity import sanitize_text
from app.modules.pricing import fx as fx_service
from app.modules.pricing import history as history_service
from app.modules.pricing import repository as repo
from app.modules.pricing.comparison import (
    CachedOfferSnapshot,
    compute_next_freshness_transition_at,
    evaluate_variant_comparison,
)
from app.modules.pricing.ingestion import ingest_provider_item
from app.modules.pricing.models import (
    FxRateSnapshot,
    Offer,
    OfferConfirmation,
    OfferConflictLog,
    ProviderConfig,
    ProviderSyncRun,
)
from app.modules.pricing.normalizer import (
    COMMUNITY_EXPIRY_DAYS,
    CROSS_SOURCE_PRICE_DISAGREEMENT_THRESHOLD,
    PRICE_JUMP_ANOMALY_THRESHOLD,
    NormalizedOfferInput,
    OfferNormalizationError,
    UpsertOfferResult,
    compute_cost_breakdown,
    compute_discount,
    compute_effective_price_state,
    compute_offer_url_hash,
    normalize_and_upsert_offer,
)
from app.modules.pricing.providers.base import (
    MalformedProviderResponseError,
    ProviderCredentialsMissingError,
    ProviderDisabledError,
    ProviderHealthStatus,
    UnsupportedOperationError,
    safe_external_https_url,
)
from app.modules.pricing.providers.partner_csv import MAX_PARTNER_FEED_BYTES, parse_partner_feed
from app.modules.pricing.providers.registry import (
    IMPLEMENTED_TIER1_KEYS,
    build_provider_adapter,
    is_credentials_configured,
)
from app.modules.pricing.resilience import (
    ProviderCircuitOpenError,
    ProviderQuotaExhaustedError,
    ProviderResilienceGuard,
)
from app.modules.pricing.schemas import (
    CommunityOfferReportRequest,
    CommunityOfferReportResponseDTO,
    ComparisonResponseDTO,
    FxRateSnapshotCreateRequest,
    FxRateSnapshotDTO,
    HistoryRangeLiteral,
    HistoryRecordKindLiteral,
    ItemConditionLiteral,
    OfferDTO,
    OfferFxSnapshotDTO,
    OfferSellerDTO,
    PartnerImportResponseDTO,
    PartnerRowErrorDTO,
    PriceHistoryCorrectionRequest,
    PriceHistoryResponseDTO,
    PriceHistoryRetractionRequest,
    PriceHistorySummaryDTO,
    PricePointDTO,
    ProviderConfigAdminDTO,
    ProviderConfigUpdateRequest,
    ProviderSyncRunDTO,
    SyncTriggerResponseDTO,
    TaxStatusLiteral,
    TriggerSyncRequest,
)
from app.modules.specifications.models import SourceProvenance

logger = structlog.get_logger(__name__)


def _known_provider_secrets() -> tuple[str, ...]:
    return (
        settings.digikey_client_secret,
        settings.digikey_client_id,
        settings.mouser_api_key,
        settings.element14_api_key,
    )


def _sanitize_error_summary(exc_or_msg: Exception | str) -> str:
    raw = str(exc_or_msg)
    cleaned = scrub_text_secrets(scrub_url_secrets(raw), _known_provider_secrets())
    return cleaned[:490]


def _sync_run_to_dto(run: ProviderSyncRun, provider_key: str) -> ProviderSyncRunDTO:
    return ProviderSyncRunDTO(
        id=run.id,
        provider_key=provider_key,
        trigger_type=run.trigger_type,
        triggered_by_id=run.triggered_by_id,
        status=run.status,
        started_at=run.started_at,
        finished_at=run.finished_at,
        duration_ms=run.duration_ms,
        requests_made=run.requests_made,
        quota_consumed=run.quota_consumed,
        items_fetched=run.items_fetched,
        items_exact_matched=run.items_exact_matched,
        items_quarantined=run.items_quarantined,
        items_rejected=run.items_rejected,
        offers_updated=run.offers_updated,
        history_points_added=run.history_points_added,
        conflicts_logged=run.conflicts_logged,
        error_summary=run.error_summary,
        celery_task_id=run.celery_task_id,
    )


async def _config_to_dto(
    cfg: ProviderConfig,
    resilience: ProviderResilienceGuard,
) -> ProviderConfigAdminDTO:
    tel = await resilience.get_telemetry(
        cfg.provider_key,
        rpm_limit=cfg.rpm_limit,
        daily_quota_limit=cfg.daily_quota_limit,
    )
    return ProviderConfigAdminDTO(
        id=cfg.id,
        provider_key=cfg.provider_key,
        display_name=cfg.display_name,
        provider_tier=cfg.provider_tier,
        source_type=cfg.source_type,
        is_enabled=cfg.is_enabled,
        requires_paid_approval=cfg.requires_paid_approval,
        credentials_env_prefix=cfg.credentials_env_prefix,
        credentials_configured=is_credentials_configured(cfg),
        base_url=cfg.base_url,
        allowed_hosts=list(cfg.allowed_hosts or []),
        rpm_limit=cfg.rpm_limit,
        rpm_used=tel.rpm_used,
        daily_quota_limit=cfg.daily_quota_limit,
        daily_quota_cap=tel.daily_quota_cap,
        daily_quota_used=tel.daily_quota_used,
        live_ttl_minutes=cfg.live_ttl_minutes,
        sync_interval_minutes=cfg.sync_interval_minutes,
        circuit_state=tel.circuit_state,
        circuit_opened_at=cfg.circuit_opened_at,
        last_success_at=cfg.last_success_at,
        last_error_at=cfg.last_error_at,
        last_error_code=cfg.last_error_code,
        updated_at=cfg.updated_at,
    )


async def admin_list_providers(
    db: AsyncSession,
    *,
    provider_tier: str | None = None,
    is_enabled: bool | None = None,
    resilience: ProviderResilienceGuard | None = None,
) -> list[ProviderConfigAdminDTO]:
    guard = resilience or ProviderResilienceGuard()
    configs = await repo.list_provider_configs(db, provider_tier=provider_tier, is_enabled=is_enabled)
    return [await _config_to_dto(cfg, guard) for cfg in configs]


async def admin_get_provider_health(
    db: AsyncSession,
    provider_key: str,
    *,
    resilience: ProviderResilienceGuard | None = None,
) -> ProviderHealthStatus:
    cfg = await repo.get_provider_config_by_key(db, provider_key)
    if cfg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider '{provider_key}' not found.",
        )
    adapter = build_provider_adapter(cfg, resilience=resilience or ProviderResilienceGuard())
    return await adapter.health_check(probe=False)


async def admin_update_provider_config(
    db: AsyncSession,
    *,
    admin_user: User,
    provider_key: str,
    payload: ProviderConfigUpdateRequest,
    client_ip: str | None,
    resilience: ProviderResilienceGuard | None = None,
) -> ProviderConfigAdminDTO:
    guard = resilience or ProviderResilienceGuard()
    cfg = await repo.get_provider_config_by_key(db, provider_key)
    if cfg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider '{provider_key}' not found.",
        )

    if payload.is_enabled is True:
        # B-07: Strictly reject enabling ANY stub without an active adapter in Phase 4B,
        # including Tier-2 affiliate stubs, Tier-3 paid stubs (even with approval + env vars),
        # and Phase 4C community_report.
        if cfg.provider_key not in IMPLEMENTED_TIER1_KEYS:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Provider '{cfg.provider_key}' (tier={cfg.provider_tier}) is a disabled stub "
                    "without an active adapter in Phase 4B and cannot be enabled."
                ),
            )
        if not is_credentials_configured(cfg):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Required environment credentials are missing for provider '{cfg.provider_key}'. "
                    "Configure env vars before enabling."
                ),
            )

    changed: dict[str, Any] = {}
    if payload.is_enabled is not None and payload.is_enabled != cfg.is_enabled:
        changed["is_enabled"] = {"from": cfg.is_enabled, "to": payload.is_enabled}
        cfg.is_enabled = payload.is_enabled
    if payload.rpm_limit is not None and payload.rpm_limit != cfg.rpm_limit:
        changed["rpm_limit"] = {"from": cfg.rpm_limit, "to": payload.rpm_limit}
        cfg.rpm_limit = payload.rpm_limit
    if payload.daily_quota_limit is not None and payload.daily_quota_limit != cfg.daily_quota_limit:
        changed["daily_quota_limit"] = {"from": cfg.daily_quota_limit, "to": payload.daily_quota_limit}
        cfg.daily_quota_limit = payload.daily_quota_limit
    if payload.live_ttl_minutes is not None and payload.live_ttl_minutes != cfg.live_ttl_minutes:
        changed["live_ttl_minutes"] = {"from": cfg.live_ttl_minutes, "to": payload.live_ttl_minutes}
        cfg.live_ttl_minutes = payload.live_ttl_minutes
    if payload.sync_interval_minutes is not None and payload.sync_interval_minutes != cfg.sync_interval_minutes:
        changed["sync_interval_minutes"] = {
            "from": cfg.sync_interval_minutes,
            "to": payload.sync_interval_minutes,
        }
        cfg.sync_interval_minutes = payload.sync_interval_minutes

    if payload.reset_circuit_breaker:
        await guard.reset_circuit(cfg.provider_key)
        cfg.circuit_state = "closed"
        cfg.circuit_opened_at = None
        changed["reset_circuit_breaker"] = True

    now = datetime.now(UTC)
    cfg.updated_by_id = admin_user.id
    cfg.updated_at = now
    db.add(
        AuditLog(
            actor_user_id=admin_user.id,
            action="provider.config_updated",
            resource_type="provider_config",
            resource_id=str(cfg.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={"provider_key": cfg.provider_key, "changes": changed},
        )
    )
    await db.commit()
    await db.refresh(cfg)
    # CB-04: Invalidate affected compare/offer caches strictly when live_ttl_minutes actually changed.
    if "live_ttl_minutes" in changed:
        try:
            affected_variant_ids = await repo.list_active_variant_ids_for_provider(db, cfg.id)
            if affected_variant_ids:
                await invalidate_variant_pricing_caches(affected_variant_ids)
        except Exception as exc:  # pragma: no cover - best effort cache invalidation
            logger.warning(
                "provider_ttl_cache_invalidate_failed",
                provider_key=cfg.provider_key,
                error=type(exc).__name__,
            )
    return await _config_to_dto(cfg, guard)


async def admin_trigger_sync(
    db: AsyncSession,
    *,
    admin_user: User,
    provider_key: str,
    payload: TriggerSyncRequest,
    client_ip: str | None,
    resilience: ProviderResilienceGuard | None = None,
) -> SyncTriggerResponseDTO:
    guard = resilience or ProviderResilienceGuard()
    # B-02: Lock provider_configs row with SELECT ... FOR UPDATE to serialize overlap checks.
    cfg = await repo.get_provider_config_by_key(db, provider_key, for_update=True)
    if cfg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider '{provider_key}' not found.",
        )
    if not cfg.is_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Provider '{provider_key}' is disabled.",
        )
    if cfg.provider_key == "partner_csv":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Use /api/v1/admin/providers/partner-csv/import to ingest partner feeds.",
        )
    if not is_credentials_configured(cfg):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Credentials missing for provider '{provider_key}'.",
        )
    cb_state = await guard.check_circuit(cfg.provider_key)
    if cb_state == "open":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Circuit breaker is open for provider '{provider_key}'.",
        )
    active = await repo.get_active_sync_run_for_provider(db, cfg.id)
    if active is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"An overlapping sync run ({active.id}) is already running for '{provider_key}'.",
        )
    if not payload.query and not payload.identifiers:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide either 'query' or at least one identifier to sync.",
        )

    pre_task_id = str(new_uuid7())
    run = ProviderSyncRun(
        provider_config_id=cfg.id,
        trigger_type="admin_manual",
        triggered_by_id=admin_user.id,
        status="running",
        started_at=datetime.now(UTC),
        celery_task_id=pre_task_id,
    )
    db.add(run)
    await db.flush()
    run_id = run.id
    provider_key_val = cfg.provider_key

    db.add(
        AuditLog(
            actor_user_id=admin_user.id,
            action="provider.sync_triggered",
            resource_type="provider_sync_run",
            resource_id=str(run_id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "provider_key": provider_key_val,
                "celery_task_id": pre_task_id,
                "max_pages": payload.max_pages,
                "identifier_count": len(payload.identifiers),
            },
        )
    )
    # B-02: Commit ProviderSyncRun BEFORE enqueueing Celery task so worker always sees the row.
    await db.commit()

    from app.modules.pricing.tasks import run_provider_sync

    id_pairs = [[item.id_type, item.value] for item in payload.identifiers]
    try:
        async_res = run_provider_sync.apply_async(
            kwargs={
                "sync_run_id": str(run_id),
                "provider_key": provider_key_val,
                "query": payload.query,
                "identifiers": id_pairs or None,
                "max_pages": payload.max_pages,
                "page_size": payload.page_size,
            },
            task_id=pre_task_id,
            queue="pricing_sync",
        )
    except Exception as exc:
        failed_run = await repo.get_sync_run_by_id(db, run_id)
        if failed_run is not None:
            failed_run.status = "failed"
            failed_run.finished_at = datetime.now(UTC)
            failed_run.error_summary = _sanitize_error_summary(
                f"Failed to publish Celery task: {type(exc).__name__}"
            )
            await db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Failed to enqueue provider sync task. Please retry shortly.",
        ) from exc

    published_id = str(async_res.id) if async_res is not None and async_res.id else pre_task_id
    if published_id != pre_task_id:
        persisted = await repo.get_sync_run_by_id(db, run_id)
        if persisted is not None:
            persisted.celery_task_id = published_id
            await db.commit()

    return SyncTriggerResponseDTO(
        sync_run_id=run_id,
        provider_key=provider_key_val,
        celery_task_id=published_id,
        status="running",
    )


async def admin_list_sync_runs(
    db: AsyncSession,
    *,
    provider_key: str | None = None,
    status_filter: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[ProviderSyncRunDTO], int]:
    rows, total = await repo.list_sync_runs(
        db, provider_key=provider_key, status_filter=status_filter, page=page, page_size=page_size
    )
    return [_sync_run_to_dto(run, pkey) for run, pkey in rows], total


async def admin_cancel_sync_run(
    db: AsyncSession,
    *,
    admin_user: User,
    sync_run_id: uuid.UUID,
    client_ip: str | None,
    resilience: ProviderResilienceGuard | None = None,
) -> ProviderSyncRunDTO:
    guard = resilience or ProviderResilienceGuard()
    run = await repo.get_sync_run_by_id(db, sync_run_id)
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Sync run not found.")
    if run.status != "running":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel sync run in status '{run.status}'.",
        )
    await guard.request_sync_cancel(str(run.id))
    cfg = await db.get(ProviderConfig, run.provider_config_id)
    db.add(
        AuditLog(
            actor_user_id=admin_user.id,
            action="provider.sync_cancel_requested",
            resource_type="provider_sync_run",
            resource_id=str(run.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={"provider_key": cfg.provider_key if cfg else None},
        )
    )
    await db.commit()
    return _sync_run_to_dto(run, cfg.provider_key if cfg else "unknown")


async def execute_provider_sync_run(
    db: AsyncSession,
    *,
    sync_run_id: uuid.UUID,
    provider_key: str,
    query: str | None = None,
    identifiers: list[tuple[str, str]] | None = None,
    max_pages: int = 1,
    page_size: int = 20,
    is_final_attempt: bool = True,
    resilience: ProviderResilienceGuard | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
) -> ProviderSyncRun:
    """Execute one provider sync batch safely (shared by Celery task and tests)."""
    guard = resilience or ProviderResilienceGuard()
    start_ts = time.monotonic()
    cfg = await repo.get_provider_config_by_key(db, provider_key)
    run = await repo.get_sync_run_by_id(db, sync_run_id)
    if cfg is None or run is None:
        raise ValueError("ProviderConfig or ProviderSyncRun not found.")

    # Reset transient retry metadata cleanly at start of every attempt (B-03).
    run.status = "running"
    run.finished_at = None
    run.error_summary = None

    def _finalize(
        final_status: str,
        *,
        error_code: str | None = None,
        error_summary: str | None = None,
    ) -> None:
        now = datetime.now(UTC)
        run.status = final_status
        run.finished_at = now
        run.duration_ms = int((time.monotonic() - start_ts) * 1000)
        run.error_summary = _sanitize_error_summary(error_summary) if error_summary else None
        if final_status in {"succeeded", "partial"}:
            cfg.last_success_at = now
        elif final_status in {"failed", "rate_limited", "circuit_open"}:
            cfg.last_error_at = now
            cfg.last_error_code = error_code or final_status

    if not cfg.is_enabled:
        _finalize("failed", error_code="provider_disabled", error_summary="Provider is disabled.")
        await db.commit()
        return run

    adapter = build_provider_adapter(cfg, resilience=guard, transport=transport, resolver=resolver)
    if not adapter.credentials_configured():
        _finalize(
            "failed",
            error_code="credentials_missing",
            error_summary="Required environment credentials are missing.",
        )
        await db.commit()
        return run

    # B-04: Exclusive SET NX probe lock when circuit is half_open.
    probe_token: str | None = None
    try:
        probe_token = await guard.acquire_half_open_probe_lock(cfg.provider_key)
    except ProviderCircuitOpenError as exc:
        cfg.circuit_state = "open" if await guard.check_circuit(cfg.provider_key) == "open" else "half_open"
        _finalize("circuit_open", error_code="circuit_open", error_summary=str(exc))
        await db.commit()
        return run

    cfg.circuit_state = "half_open" if probe_token else "closed"
    items_to_ingest = []
    requests_made = 0
    quota_consumed = 0
    cancelled = False
    try:
        if query:
            for page in range(1, max(1, min(max_pages, 5)) + 1):
                if await guard.is_sync_cancelled(str(run.id)):
                    cancelled = True
                    break
                result = await adapter.search(query, page=page, page_size=page_size)
                requests_made += result.requests_made
                quota_consumed += (
                    result.quota_consumed if result.quota_consumed is not None else result.requests_made
                )
                items_to_ingest.extend(result.items)
                if not result.has_more:
                    break
        elif identifiers:
            for id_type, value in identifiers[:50]:
                if await guard.is_sync_cancelled(str(run.id)):
                    cancelled = True
                    break
                fetched = await adapter.fetch_by_identifier(id_type, value)
                requests_made += 1
                quota_consumed += 1
                if fetched is not None:
                    items_to_ingest.append(fetched)
        else:
            _finalize("failed", error_code="invalid_request", error_summary="No query or identifiers provided.")
            await db.commit()
            return run

        await guard.record_success(cfg.provider_key)
        cfg.circuit_state = "closed"
        cfg.circuit_opened_at = None

        exact_cnt = 0
        quarantine_cnt = 0
        conflict_cnt = 0
        for item in items_to_ingest:
            # B-12: Check cooperative cancellation during per-item ingestion loop.
            if await guard.is_sync_cancelled(str(run.id)):
                cancelled = True
                break
            ing = await ingest_provider_item(
                db,
                provider=cfg,
                item=item,
                actor_user_id=run.triggered_by_id,
                dry_run=False,
            )
            if ing.match_status == "exact_match":
                exact_cnt += 1
            elif ing.match_status in {"quarantined", "probable_match", "insufficient_evidence"}:
                quarantine_cnt += 1
            if ing.conflict_logged:
                conflict_cnt += 1

        run.requests_made = requests_made
        run.quota_consumed = quota_consumed
        run.items_fetched = len(items_to_ingest)
        run.items_exact_matched = exact_cnt
        run.items_quarantined = quarantine_cnt
        run.conflicts_logged = conflict_cnt
        if cancelled:
            _finalize("partial", error_code="cancelled", error_summary="Sync cancelled by admin.")
        else:
            _finalize("succeeded")
        await db.commit()
        return run

    except ProviderAuthError as exc:
        await guard.trip_circuit_open(cfg.provider_key, reason="auth_error")
        cfg.circuit_state = "open"
        cfg.circuit_opened_at = datetime.now(UTC)
        run.requests_made = requests_made + 1
        run.quota_consumed = quota_consumed + 1
        _finalize("failed", error_code=exc.code, error_summary=str(exc))
        await db.commit()
        raise
    except ProviderCircuitOpenError as exc:
        cfg.circuit_state = "open"
        _finalize("circuit_open", error_code="circuit_open", error_summary=str(exc))
        await db.commit()
        return run
    except ProviderQuotaExhaustedError as exc:
        run.requests_made = requests_made
        run.quota_consumed = quota_consumed
        _finalize("rate_limited", error_code="quota_exhausted", error_summary=str(exc))
        await db.commit()
        return run
    except ProviderRateLimitError as exc:
        # B-10: Do NOT increment HTTP request/quota counts for local Redis throttles.
        if not exc.is_local_throttle:
            requests_made += 1
            quota_consumed += 1
        run.requests_made = requests_made
        run.quota_consumed = quota_consumed
        if is_final_attempt:
            _finalize("rate_limited", error_code=exc.code, error_summary=str(exc))
        else:
            run.status = "running"
            run.error_summary = _sanitize_error_summary("Transient rate limit; retry scheduled.")
        await db.commit()
        raise
    except (ProviderTimeoutError, ProviderUpstreamError) as exc:
        new_state = await guard.record_transient_failure(cfg.provider_key)
        cfg.circuit_state = new_state
        if new_state == "open":
            cfg.circuit_opened_at = datetime.now(UTC)
        run.requests_made = requests_made + 1
        run.quota_consumed = quota_consumed + 1
        if is_final_attempt or not exc.retryable:
            _finalize("failed", error_code=exc.code, error_summary=str(exc))
        else:
            run.status = "running"
            run.error_summary = _sanitize_error_summary(f"Transient failure ({exc.code}); retry scheduled.")
        await db.commit()
        raise
    except (
        SsrfBlockedError,
        MalformedProviderResponseError,
        UnsupportedOperationError,
        ProviderDisabledError,
        ProviderCredentialsMissingError,
        SafeHttpError,
    ) as exc:
        code = getattr(exc, "code", type(exc).__name__)
        _finalize("failed", error_code=code, error_summary=str(exc))
        await db.commit()
        raise
    except Exception as exc:
        # B-03: Never leave a sync run stranded in status="running" on unexpected exceptions.
        await db.rollback()
        err_run = await repo.get_sync_run_by_id(db, sync_run_id)
        err_cfg = await repo.get_provider_config_by_key(db, provider_key)
        if err_run is not None:
            now = datetime.now(UTC)
            err_run.status = "failed"
            err_run.finished_at = now
            err_run.duration_ms = int((time.monotonic() - start_ts) * 1000)
            err_run.error_summary = _sanitize_error_summary(f"Unexpected error: {type(exc).__name__}")
            if err_cfg is not None:
                err_cfg.last_error_at = now
                err_cfg.last_error_code = "unexpected_error"
            await db.commit()
        raise
    finally:
        await guard.release_half_open_probe_lock(cfg.provider_key, probe_token)


async def admin_import_partner_feed(
    db: AsyncSession,
    *,
    admin_user: User,
    content: bytes,
    filename: str,
    seller_name: str,
    seller_domain: str | None,
    dry_run: bool,
    client_ip: str | None,
) -> PartnerImportResponseDTO:
    """Validate and atomically ingest an authorized campus store CSV/JSON feed."""
    if len(content) > MAX_PARTNER_FEED_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Feed exceeds maximum allowed size of {MAX_PARTNER_FEED_BYTES} bytes.",
        )

    cfg = await repo.get_provider_config_by_key(db, "partner_csv")
    if cfg is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Provider config 'partner_csv' not found.",
        )

    # B-05: Dry-run preview is read-only & allowed while disabled; live imports REQUIRE is_enabled=True.
    if not dry_run and not cfg.is_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provider 'partner_csv' is disabled. Enable it before executing a live import.",
        )

    parsed = parse_partner_feed(
        content,
        filename=filename,
        default_seller_name=seller_name,
        default_seller_domain=seller_domain,
    )
    row_errors = [
        PartnerRowErrorDTO(row_number=e.row_number, field=e.field, message=e.message) for e in parsed.errors
    ]

    exact_cnt = 0
    quarantine_cnt = 0
    replayed_cnt = 0
    conflicts_cnt = 0

    if dry_run:
        for item in parsed.items:
            ing = await ingest_provider_item(
                db, provider=cfg, item=item, actor_user_id=admin_user.id, client_ip=client_ip, dry_run=True
            )
            if ing.idempotent_replay:
                replayed_cnt += 1
            elif ing.match_status == "exact_match":
                exact_cnt += 1
            else:
                quarantine_cnt += 1
        return PartnerImportResponseDTO(
            dry_run=True,
            sync_run_id=None,
            rows_total=parsed.rows_total,
            rows_exact_matched=exact_cnt,
            rows_quarantined=quarantine_cnt,
            rows_replayed=replayed_cnt,
            rows_rejected=len(row_errors),
            validation_errors=row_errors,
        )

    if row_errors:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail={
                "message": "Partner feed failed validation; no rows were imported.",
                "errors": [e.model_dump() for e in row_errors[:25]],
            },
        )

    start_ts = time.monotonic()
    run = ProviderSyncRun(
        provider_config_id=cfg.id,
        trigger_type="import_csv",
        triggered_by_id=admin_user.id,
        status="running",
        started_at=datetime.now(UTC),
    )
    db.add(run)
    await db.flush()

    for item in parsed.items:
        ing = await ingest_provider_item(
            db, provider=cfg, item=item, actor_user_id=admin_user.id, client_ip=client_ip, dry_run=False
        )
        if ing.idempotent_replay:
            replayed_cnt += 1
        elif ing.match_status == "exact_match":
            exact_cnt += 1
        else:
            quarantine_cnt += 1
        if ing.conflict_logged:
            conflicts_cnt += 1

    now = datetime.now(UTC)
    run.status = "succeeded"
    run.finished_at = now
    run.duration_ms = int((time.monotonic() - start_ts) * 1000)
    run.items_fetched = len(parsed.items)
    run.items_exact_matched = exact_cnt
    run.items_quarantined = quarantine_cnt
    run.conflicts_logged = conflicts_cnt
    cfg.last_success_at = now
    db.add(
        AuditLog(
            actor_user_id=admin_user.id,
            action="provider.partner_csv_imported",
            resource_type="provider_sync_run",
            resource_id=str(run.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "rows_total": parsed.rows_total,
                "rows_exact_matched": exact_cnt,
                "rows_quarantined": quarantine_cnt,
                "rows_replayed": replayed_cnt,
            },
        )
    )
    await db.commit()
    return PartnerImportResponseDTO(
        dry_run=False,
        sync_run_id=run.id,
        rows_total=parsed.rows_total,
        rows_exact_matched=exact_cnt,
        rows_quarantined=quarantine_cnt,
        rows_replayed=replayed_cnt,
        rows_rejected=0,
        validation_errors=[],
    )


# ---------------------------------------------------------------------------
# Phase 4C-A: Offers, Community Reports, Admin FX & Expiry Sweep
# ---------------------------------------------------------------------------

_FRESHNESS_RANK: dict[str, int] = {
    "live_lt_15m": 4,
    "recent_24h": 3,
    "aging_7d": 2,
    "stale_gt_7d": 1,
    "unavailable": 0,
}


def _to_tax_status(raw: str | None) -> TaxStatusLiteral:
    if raw == "included":
        return "included"
    if raw == "excluded":
        return "excluded"
    return "unknown"


def _to_item_condition(raw: str | None) -> ItemConditionLiteral:
    if raw == "refurbished":
        return "refurbished"
    if raw == "used":
        return "used"
    return "new"


COMPARE_CACHE_TTL_LIVE_SECONDS = 60
COMPARE_CACHE_TTL_CACHED_SECONDS = 300
COMPARE_STAMPEDE_LOCK_TTL_SECONDS = 3
COMPARE_STAMPEDE_POLL_ATTEMPTS = 3
COMPARE_STAMPEDE_POLL_INTERVAL_SECONDS = 0.05
_COMPARE_LOCK_RELEASE_LUA = (
    "if redis.call('GET', KEYS[1]) == ARGV[1] then return redis.call('DEL', KEYS[1]) else return 0 end"
)


def _compare_cache_key(
    variant_id: uuid.UUID,
    *,
    budget_cap_inr: Decimal | None,
    include_stale: bool,
    allow_unconfirmed_shipping: bool,
    trusted_indian_only: bool = False,
) -> tuple[str, str]:
    canonical = json.dumps(
        {
            "budget_cap_inr": str(budget_cap_inr) if budget_cap_inr is not None else None,
            "include_stale": bool(include_stale),
            "allow_unconfirmed_shipping": bool(allow_unconfirmed_shipping),
            "trusted_indian_only": bool(trusted_indian_only),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    params_hash = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    return f"cache:compare:{variant_id}:{params_hash}", params_hash


async def _filter_trusted_indian_joined_rows(
    db: AsyncSession,
    variant_id: uuid.UUID,
    joined_rows: list[Any],
) -> tuple[list[Any], uuid.UUID | None]:
    """Filter joined `(offer, seller, prov, cfg)` rows using the exact same rules as discovery cards.

    Excludes international references (Notebookcheck EUR/USD), untrusted sellers,
    flagged anomalies, implausible laptop prices, and consensus outliers when 2+
    distinct trusted sellers agree within 1.35x.
    Returns `(filtered_rows, canonical_best_offer_id)`.
    """
    from app.modules.discovery.models import Product, ProductCategory, ProductVariant
    from app.modules.discovery.open_world.notebookcheck_price import (
        find_verified_price_consensus,
        is_international_reference_offer,
        is_plausible_laptop_price_inr,
        select_best_offer_with_provenance,
    )
    from app.modules.discovery.open_world.source_trust import classify_source_trust
    from app.modules.specifications.models import ProductSpecification

    row_ctx = (
        await db.execute(
            select(Product.title, ProductVariant.variant_label, ProductCategory.slug)
            .join(ProductVariant, ProductVariant.product_id == Product.id)
            .join(ProductCategory, ProductCategory.id == Product.category_id)
            .where(ProductVariant.id == variant_id)
        )
    ).first()
    product_ctx = ""
    if row_ctx and row_ctx[2] == "laptops-workstations":
        sp_rows = (
            await db.execute(
                select(ProductSpecification).where(ProductSpecification.variant_id == variant_id)
            )
        ).scalars().all()
        product_ctx = f"{row_ctx[0]} {row_ctx[1]} " + " ".join(
            (sp.value_text or f"{sp.value_numeric} {sp.unit or ''}".strip()) for sp in sp_rows
        )

    tuples_all = [
        (offer, seller.name, seller.seller_type, seller.domain)
        for offer, seller, _prov, _cfg in joined_rows
        if offer.is_active and not offer.anomaly_flagged
    ]
    best_offer, best_prov, _ = select_best_offer_with_provenance(
        tuples_all,
        exclude_international_references=True,
        exclude_untrusted_sellers=True,
        require_multi_source=False,
        min_sources=2,
        max_spread_ratio=Decimal("1.35"),
        product_context=product_ctx,
    )
    if best_offer is None:
        return [], None

    row_by_offer_id = {offer.id: r for r in joined_rows for offer in (r[0],)}
    valid_tuples = [
        (off, sname, stype, sdom)
        for off, sname, stype, sdom in tuples_all
        if not is_international_reference_offer(off, sname)
        and classify_source_trust(
            url=off.seller_url,
            seller_name=sname,
            seller_type=stype,
            seller_domain=sdom,
            price_state=off.price_state,
        )["source_trust_tier"]
        != "untrusted"
        and (
            off.price_state == "community_verified"
            or not product_ctx
            or is_plausible_laptop_price_inr(off.current_price, title=product_ctx)
        )
    ]
    if best_prov.get("is_multi_source_verified"):
        cons_alt, _, _ = find_verified_price_consensus(
            [o for o in valid_tuples if o[0].price_state != "community_verified"],
            max_spread_ratio=Decimal("1.35"),
            min_sources=2,
        )
        comm_rows = [o for o in valid_tuples if o[0].price_state == "community_verified"]
        valid_tuples = [*cons_alt, *comm_rows]

    filtered = [row_by_offer_id[off.id] for off, _, _, _ in valid_tuples if off.id in row_by_offer_id]
    return filtered, best_offer.id


async def invalidate_variant_pricing_caches(variant_ids: set[uuid.UUID]) -> None:
    """Best-effort Redis invalidation for base and parameterized offer/compare keys."""
    if not variant_ids:
        return
    try:
        redis = get_redis()
        keys: set[str] = set()
        for vid in variant_ids:
            keys.add(f"cache:offers:{vid}")
            keys.add(f"cache:compare:{vid}")
            async for k in redis.scan_iter(match=f"cache:compare:{vid}:*"):
                keys.add(str(k))
            async for k in redis.scan_iter(match=f"cache:offers:{vid}:*"):
                keys.add(str(k))
        if keys:
            key_list = list(keys)
            for idx in range(0, len(key_list), 200):
                await redis.delete(*key_list[idx : idx + 200])
    except Exception as exc:  # pragma: no cover - best effort cache invalidation
        logger.warning("pricing_cache_invalidate_failed", error=type(exc).__name__)


async def upsert_normalized_offer(
    db: AsyncSession,
    payload: NormalizedOfferInput,
    *,
    now: datetime | None = None,
) -> UpsertOfferResult:
    """Commit a normalized offer upsert and invalidate variant pricing caches post-commit."""
    try:
        result = await normalize_and_upsert_offer(db, payload, now=now)
        await db.commit()
    except Exception:
        await db.rollback()
        raise
    await invalidate_variant_pricing_caches({result.offer.variant_id})
    return result


def _determine_compare_ttl(comparison: ComparisonResponseDTO) -> int:
    has_live = any(
        o.price_state == "live" or o.freshness_tier == "live_lt_15m"
        for o in comparison.active_new_offers
    )
    return COMPARE_CACHE_TTL_LIVE_SECONDS if has_live else COMPARE_CACHE_TTL_CACHED_SECONDS


async def _resolve_cached_compare_envelope(
    cached_raw: str,
    *,
    redis: Any,
    redis_available: bool,
    cache_key: str,
    variant_id: uuid.UUID,
    budget_q: Decimal | None,
    include_stale: bool,
    allow_unconfirmed_shipping: bool,
    ref_now: datetime,
) -> ComparisonResponseDTO | None:
    """Deserialize cached comparison, recomputing dynamically if a freshness boundary was crossed."""
    try:
        envelope = json.loads(cached_raw)
        transition_raw = envelope.get("next_freshness_transition_at")
        transition_dt = datetime.fromisoformat(transition_raw) if transition_raw else None
        if transition_dt is not None and transition_dt.tzinfo is None:
            transition_dt = transition_dt.replace(tzinfo=UTC)
        if transition_dt is None or ref_now < transition_dt:
            return ComparisonResponseDTO.model_validate(envelope["comparison"])

        cached_snaps = [
            CachedOfferSnapshot.model_validate(item) for item in envelope.get("snapshots", [])
        ]
        recomputed = evaluate_variant_comparison(
            variant_id,
            cached_snaps,
            budget_cap_inr=budget_q,
            include_stale=include_stale,
            allow_unconfirmed_shipping=allow_unconfirmed_shipping,
            now=ref_now,
        )
        next_transition = compute_next_freshness_transition_at(cached_snaps, ref_now)
        ttl = _determine_compare_ttl(recomputed)
        if redis is not None and redis_available:
            try:
                await redis.set(
                    cache_key,
                    json.dumps(
                        {
                            "comparison": recomputed.model_dump(mode="json"),
                            "snapshots": [s.model_dump(mode="json") for s in cached_snaps],
                            "next_freshness_transition_at": (
                                next_transition.isoformat() if next_transition else None
                            ),
                        }
                    ),
                    ex=ttl,
                )
            except RedisError as exc:
                logger.warning(
                    "pricing_cache_unavailable",
                    variant_id=str(variant_id),
                    operation="refresh",
                    error=type(exc).__name__,
                )
        return recomputed
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning(
            "pricing_cache_corrupt",
            variant_id=str(variant_id),
            error=type(exc).__name__,
        )
        return None


async def compare_variant_offers(
    db: AsyncSession,
    variant_id: uuid.UUID,
    *,
    budget_cap_inr: Decimal | None = None,
    include_stale: bool = False,
    allow_unconfirmed_shipping: bool = False,
    trusted_indian_only: bool = False,
    now: datetime | None = None,
) -> tuple[ComparisonResponseDTO, str]:
    """Compute deterministic four-winner comparison with Redis cache and freshness re-evaluation."""
    budget_q: Decimal | None = None
    if budget_cap_inr is not None:
        try:
            checked_budget = fx_service.ensure_finite_decimal(
                budget_cap_inr,
                "budget_cap_inr",
                allow_zero=False,
                max_value=fx_service.MAX_INR_AMOUNT,
            )
            budget_q = fx_service.quantize_inr(checked_budget, allow_zero=False)
        except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid budget_cap_inr: {exc}",
            ) from exc

    # Always verify active, non-soft-deleted product before serving even cached entries.
    variant = await repo.get_active_variant_with_product(db, variant_id)
    if variant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product variant not found.",
        )

    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    cache_key, params_hash = _compare_cache_key(
        variant_id,
        budget_cap_inr=budget_q,
        include_stale=include_stale,
        allow_unconfirmed_shipping=allow_unconfirmed_shipping,
        trusted_indian_only=trusted_indian_only,
    )
    lock_key = f"lock:compare:{variant_id}:{params_hash}"

    redis_available = True
    redis: Any = None
    try:
        redis = get_redis()
        cached_raw = await redis.get(cache_key)
    except RedisError as exc:
        redis_available = False
        cached_raw = None
        logger.warning(
            "pricing_cache_unavailable",
            variant_id=str(variant_id),
            operation="get",
            error=type(exc).__name__,
        )

    if cached_raw:
        resolved = await _resolve_cached_compare_envelope(
            cached_raw,
            redis=redis,
            redis_available=redis_available,
            cache_key=cache_key,
            variant_id=variant_id,
            budget_q=budget_q,
            include_stale=include_stale,
            allow_unconfirmed_shipping=allow_unconfirmed_shipping,
            ref_now=ref_now,
        )
        if resolved is not None:
            return resolved, "hit"

    # CB-03: Stampede coalescing with unique lock token, bounded waiter polling, and NX fallback write.
    lock_acquired = False
    lock_token = str(new_uuid7())
    if redis is not None and redis_available:
        try:
            lock_acquired = bool(
                await redis.set(lock_key, lock_token, nx=True, ex=COMPARE_STAMPEDE_LOCK_TTL_SECONDS)
            )
        except RedisError:
            redis_available = False

    if redis is not None and redis_available and not lock_acquired:
        for _ in range(COMPARE_STAMPEDE_POLL_ATTEMPTS):
            await asyncio.sleep(COMPARE_STAMPEDE_POLL_INTERVAL_SECONDS)
            try:
                polled_raw = await redis.get(cache_key)
            except RedisError as exc:
                redis_available = False
                logger.warning(
                    "pricing_cache_unavailable",
                    variant_id=str(variant_id),
                    operation="poll",
                    error=type(exc).__name__,
                )
                break
            if polled_raw:
                resolved = await _resolve_cached_compare_envelope(
                    polled_raw,
                    redis=redis,
                    redis_available=redis_available,
                    cache_key=cache_key,
                    variant_id=variant_id,
                    budget_q=budget_q,
                    include_stale=include_stale,
                    allow_unconfirmed_shipping=allow_unconfirmed_shipping,
                    ref_now=ref_now,
                )
                if resolved is not None:
                    return resolved, "hit"

    try:
        joined_rows = await repo.list_offers_for_variant_joined(
            db,
            variant_id,
            condition="all",
            include_unavailable=False,
        )
        if trusted_indian_only:
            joined_rows, _best_id = await _filter_trusted_indian_joined_rows(
                db, variant_id, list(joined_rows)
            )
        snapshots = [
            CachedOfferSnapshot(
                id=offer.id,
                variant_id=offer.variant_id,
                seller_id=seller.id,
                seller_name=seller.name,
                seller_type=seller.seller_type,
                seller_domain=seller.domain,
                reliability_score=seller.reliability_score,
                reliability_evidence_basis=seller.reliability_evidence_basis,
                return_policy_days=seller.return_policy_days,
                current_price=offer.current_price,
                mrp=offer.mrp,
                shipping_charge=offer.shipping_charge,
                platform_fee=offer.platform_fee,
                other_charges=offer.other_charges,
                native_price=offer.native_price,
                native_currency=offer.native_currency,
                fx_rate_to_inr=offer.fx_rate_to_inr,
                fx_source=offer.fx_source,
                fx_observed_at=offer.fx_observed_at,
                tax_status=offer.tax_status,
                item_condition=offer.item_condition,
                availability=offer.availability,
                stock_quantity=offer.stock_quantity,
                is_active=offer.is_active,
                anomaly_flagged=offer.anomaly_flagged,
                seller_url=offer.seller_url,
                confirmation_count=offer.confirmation_count,
                last_verified_at=offer.last_verified_at,
                expires_at=offer.expires_at,
                source_type=prov.source_type,
                provider_live_ttl_minutes=(
                    provider_cfg.live_ttl_minutes if provider_cfg is not None else None
                ),
            )
            for offer, seller, prov, provider_cfg in joined_rows
        ]
        comparison = evaluate_variant_comparison(
            variant_id,
            snapshots,
            budget_cap_inr=budget_q,
            include_stale=include_stale,
            allow_unconfirmed_shipping=allow_unconfirmed_shipping,
            now=ref_now,
        )
        ttl = _determine_compare_ttl(comparison)
        next_transition = compute_next_freshness_transition_at(snapshots, ref_now)

        if redis is not None and redis_available:
            payload_str = json.dumps(
                {
                    "comparison": comparison.model_dump(mode="json"),
                    "snapshots": [s.model_dump(mode="json") for s in snapshots],
                    "next_freshness_transition_at": (
                        next_transition.isoformat() if next_transition else None
                    ),
                }
            )
            try:
                if lock_acquired:
                    await redis.set(cache_key, payload_str, ex=ttl)
                else:
                    # Waiter fallback MUST NOT overwrite an entry another worker already populated.
                    await redis.set(cache_key, payload_str, nx=True, ex=ttl)
            except RedisError as exc:
                redis_available = False
                logger.warning(
                    "pricing_cache_unavailable",
                    variant_id=str(variant_id),
                    operation="set",
                    error=type(exc).__name__,
                )

        return comparison, ("miss" if redis_available else "bypass")
    finally:
        if lock_acquired and redis is not None:
            with contextlib.suppress(RedisError):
                await redis.eval(_COMPARE_LOCK_RELEASE_LUA, 1, lock_key, lock_token)


async def list_variant_offers(
    db: AsyncSession,
    variant_id: uuid.UUID,
    *,
    condition: str = "new",
    include_unavailable: bool = False,
    include_stale: bool = False,
    trusted_indian_only: bool = False,
    sort: str = "tac_asc",
    page: int = 1,
    page_size: int = 20,
    now: datetime | None = None,
) -> tuple[list[OfferDTO], int, list[str]]:
    """Return normalized offers for an exact variant with dynamic freshness and honest shipping flags."""
    variant = await repo.get_active_variant_with_product(db, variant_id)
    if variant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product variant not found.",
        )

    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    joined_rows = await repo.list_offers_for_variant_joined(
        db,
        variant_id,
        condition=condition,
        include_unavailable=include_unavailable,
    )
    canonical_best_id: uuid.UUID | None = None
    if trusted_indian_only:
        joined_rows, canonical_best_id = await _filter_trusted_indian_joined_rows(
            db, variant_id, list(joined_rows)
        )

    dtos: list[OfferDTO] = []
    has_unknown_shipping = False
    has_anomaly = False
    has_community = False

    for offer, seller, prov, provider_cfg in joined_rows:
        live_ttl = provider_cfg.live_ttl_minutes if provider_cfg is not None else None
        eff_state, eff_tier = compute_effective_price_state(
            last_verified_at=offer.last_verified_at,
            expires_at=offer.expires_at,
            availability=offer.availability,
            is_active=offer.is_active,
            source_type=prov.source_type,
            live_ttl_minutes=live_ttl,
            now=ref_now,
        )
        if not include_unavailable and eff_state == "unavailable":
            continue
        if not include_stale and eff_tier == "stale_gt_7d":
            continue

        tax_status = _to_tax_status(offer.tax_status)
        breakdown = compute_cost_breakdown(
            current_price_inr=offer.current_price,
            shipping_charge_inr=offer.shipping_charge,
            platform_fee_inr=offer.platform_fee,
            other_charges_inr=offer.other_charges,
            tax_status=tax_status,
        )
        discount = compute_discount(offer.current_price, offer.mrp)
        if breakdown.shipping_unknown:
            has_unknown_shipping = True
        if offer.anomaly_flagged:
            has_anomaly = True
        if eff_state == "community_verified":
            has_community = True

        fx_dto: OfferFxSnapshotDTO | None = None
        if (
            offer.native_currency
            and offer.native_currency != "INR"
            and offer.fx_rate_to_inr is not None
            and offer.fx_source is not None
            and offer.fx_observed_at is not None
        ):
            fx_dto = OfferFxSnapshotDTO(
                rate=offer.fx_rate_to_inr,
                source_name=offer.fx_source,
                observed_at=offer.fx_observed_at,
            )

        dtos.append(
            OfferDTO(
                id=offer.id,
                variant_id=offer.variant_id,
                seller=OfferSellerDTO(
                    id=seller.id,
                    name=seller.name,
                    seller_type=seller.seller_type,
                    domain=seller.domain,
                    reliability_score=seller.reliability_score,
                    reliability_evidence_basis=seller.reliability_evidence_basis,
                    return_policy_days=seller.return_policy_days,
                ),
                current_price_inr=breakdown.current_price_inr,
                native_price=offer.native_price,
                native_currency=offer.native_currency,
                fx_snapshot=fx_dto,
                mrp_inr=offer.mrp,
                discount_amount_inr=discount.discount_amount_inr,
                discount_pct=discount.discount_pct,
                shipping_charge_inr=breakdown.shipping_charge_inr,
                shipping_unknown=breakdown.shipping_unknown,
                platform_fee_inr=breakdown.platform_fee_inr,
                other_charges_inr=breakdown.other_charges_inr,
                tax_status=tax_status,
                base_known_cost_inr=breakdown.base_known_cost_inr,
                comparable_total_inr=breakdown.comparable_total_inr,
                item_condition=_to_item_condition(offer.item_condition),
                availability=offer.availability,
                stock_quantity=offer.stock_quantity,
                price_state=eff_state,
                freshness_tier=eff_tier,
                anomaly_flagged=offer.anomaly_flagged,
                source_type=prov.source_type,
                seller_url=offer.seller_url,
                confirmation_count=offer.confirmation_count,
                last_verified_at=offer.last_verified_at,
                expires_at=offer.expires_at,
            )
        )

    # Deterministic sort allowlist
    if sort == "tac_asc":
        # When trusted_indian_only=True, place the canonical discovery winner first so
        # `offers[0]` matches the main discovery card price 1-for-1.
        dtos.sort(
            key=lambda d: (
                0 if (canonical_best_id is not None and d.id == canonical_best_id) else 1,
                d.comparable_total_inr is None,
                d.comparable_total_inr if d.comparable_total_inr is not None else d.base_known_cost_inr,
                d.base_known_cost_inr,
                str(d.id),
            )
        )
    elif sort == "base_price_asc":
        dtos.sort(key=lambda d: (d.base_known_cost_inr, d.current_price_inr, str(d.id)))
    elif sort == "reliability_desc":
        dtos.sort(
            key=lambda d: (
                d.seller.reliability_score is None,
                -(d.seller.reliability_score if d.seller.reliability_score is not None else Decimal("0")),
                d.base_known_cost_inr,
                str(d.id),
            )
        )
    elif sort == "freshness_desc":
        dtos.sort(
            key=lambda d: (
                -_FRESHNESS_RANK.get(d.freshness_tier, 0),
                -d.last_verified_at.timestamp(),
                str(d.id),
            )
        )

    total = len(dtos)
    start = (page - 1) * page_size
    paged = dtos[start : start + page_size]

    notices: list[str] = []
    if has_unknown_shipping:
        notices.append(
            "One or more offers have unknown shipping; comparable_total_inr is null "
            "and they rank after confirmed totals."
        )
    if has_anomaly:
        notices.append("One or more offers are flagged for a >45% price jump within 24h pending review.")
    if has_community:
        notices.append(
            "Community-verified offers are student-submitted and strictly segregated from official API offers."
        )
    if not dtos:
        notices.append("No live or eligible offers recorded for this variant yet.")

    return paged, total, notices


async def submit_community_offer_report(
    db: AsyncSession,
    *,
    student_user: User,
    payload: CommunityOfferReportRequest,
    client_ip: str | None = None,
) -> CommunityOfferReportResponseDTO:
    """Accept a verified-student community price report with DB-enforced per-user confirmation dedup.

    Security & Integrity Invariants:
    - Never fetches `payload.seller_url`.
    - Enforces active, non-soft-deleted parent Product (C-03).
    - Uses segregated `sha256("community:" + canonical_url)` hash so official offers are never overwritten.
    - Enforces one confirmation per `(offer_id, user_id)` via `offer_confirmations` (C-01).
    - Conflicting prices (>5% divergence) NEVER increment `confirmation_count` and log `price_disagreement`.
    - Serializes concurrent first-inserts via PostgreSQL advisory locking (C-04).
    """
    # Fail-closed per-user quotas: 5/min and 10/day
    await enforce_rate_limit(
        scope="community_report_min",
        identifier=str(student_user.id),
        limit=5,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    await enforce_rate_limit(
        scope="community_report_day",
        identifier=str(student_user.id),
        limit=10,
        window_seconds=86400,
        fail_closed_on_outage=True,
    )

    safe_url = safe_external_https_url(payload.seller_url)
    if safe_url is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="seller_url must be a valid public HTTPS URL without credentials or private host/IP.",
        )

    variant = await repo.get_active_variant_with_product(db, payload.variant_id)
    if variant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product variant not found.",
        )

    try:
        observed_q = fx_service.quantize_inr(
            fx_service.ensure_finite_decimal(
                payload.observed_price_inr, "observed_price_inr", allow_zero=False
            ),
            allow_zero=False,
        )
        mrp_q: Decimal | None = None
        if payload.mrp_inr is not None:
            mrp_q = fx_service.quantize_inr(
                fx_service.ensure_finite_decimal(payload.mrp_inr, "mrp_inr", allow_zero=False),
                allow_zero=False,
            )
        ship_q: Decimal | None = None
        if payload.shipping_charge_inr is not None:
            ship_q = fx_service.quantize_inr(
                fx_service.ensure_finite_decimal(
                    payload.shipping_charge_inr, "shipping_charge_inr", allow_zero=True
                ),
                allow_zero=True,
            )
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=str(exc)) from exc

    clean_seller_name = sanitize_text(payload.seller_name, max_len=180)
    if len(clean_seller_name) < 2:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="seller_name contains insufficient valid text.",
        )
    clean_note = sanitize_text(payload.note, max_len=240) if payload.note else None

    hostname = (urlsplit(safe_url).hostname or "").lower().rstrip(".") or None
    seller = await repo.get_or_create_seller_by_name_domain(
        db,
        name=clean_seller_name,
        domain=hostname,
        seller_type="retailer",
    )

    now = datetime.now(UTC)
    segregated_hash = compute_offer_url_hash(safe_url, namespace_prefix="community:")

    # Serialize concurrent community submissions targeting the same segregated offer key (C-04).
    await repo.acquire_advisory_xact_lock(
        db, "offer", str(variant.id), str(seller.id), segregated_hash, payload.item_condition
    )
    existing = (
        await db.execute(
            select(Offer)
            .where(
                Offer.variant_id == variant.id,
                Offer.seller_id == seller.id,
                Offer.offer_url_hash == segregated_hash,
                Offer.item_condition == payload.item_condition,
            )
            .with_for_update()
        )
    ).scalar_one_or_none()

    first_conflict_id: uuid.UUID | None = None
    duplicate_confirmation = False
    offer_id: uuid.UUID
    final_confirmation_count: int
    final_anomaly_flagged: bool
    conflict_count = 0

    if existing is None:
        prov = SourceProvenance(
            source_type="community_verified",
            provider_name="student_community_report",
            external_ref=str(student_user.id),
            source_url=safe_url,
            fetched_at=now,
            normalization_version="v2_4ca",
        )
        db.add(prov)
        await db.flush()
        try:
            res = await normalize_and_upsert_offer(
                db,
                NormalizedOfferInput(
                    variant_id=variant.id,
                    seller_id=seller.id,
                    provenance_id=prov.id,
                    source_type="community_verified",
                    seller_url=safe_url,
                    current_price=observed_q,
                    currency="INR",
                    mrp=mrp_q,
                    shipping_charge=ship_q,
                    platform_fee=Decimal("0.00"),
                    other_charges=Decimal("0.00"),
                    tax_status=payload.tax_status,
                    item_condition=payload.item_condition,
                    availability=payload.availability,
                    delivery_note=clean_note,
                    observed_at=now,
                    is_community=True,
                    url_hash_override=segregated_hash,
                ),
                now=now,
            )
        except OfferNormalizationError as exc:
            await db.rollback()
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

        conf_stmt = (
            pg_insert(OfferConfirmation)
            .values(
                id=new_uuid7(),
                offer_id=res.offer.id,
                user_id=student_user.id,
                provenance_id=prov.id,
                reported_price_inr=res.offer.current_price,
            )
            .on_conflict_do_nothing(index_elements=["offer_id", "user_id"])
        )
        await db.execute(conf_stmt)
        res.offer.confirmation_count = int(
            (
                await db.execute(
                    select(func.count(OfferConfirmation.id)).where(
                        OfferConfirmation.offer_id == res.offer.id
                    )
                )
            ).scalar_one()
        )
        offer_id = res.offer.id
        final_confirmation_count = res.offer.confirmation_count
        final_anomaly_flagged = res.offer.anomaly_flagged
        conflict_count = len(res.conflict_log_ids)
        first_conflict_id = res.conflict_log_ids[0] if res.conflict_log_ids else None
    else:
        offer_id = existing.id
        if existing.current_price > Decimal("0"):
            denom = max(existing.current_price, observed_q)
            diff_ratio = abs(observed_q - existing.current_price) / denom
        else:
            diff_ratio = Decimal("1")

        if diff_ratio <= CROSS_SOURCE_PRICE_DISAGREEMENT_THRESHOLD:
            # Agreeing price (<= 5%): confirm strictly once per (offer_id, user_id).
            already_confirmed = (
                await db.execute(
                    select(OfferConfirmation.id).where(
                        OfferConfirmation.offer_id == existing.id,
                        OfferConfirmation.user_id == student_user.id,
                    )
                )
            ).scalar_one_or_none()
            if already_confirmed is not None:
                duplicate_confirmation = True
            else:
                prov = SourceProvenance(
                    source_type="community_verified",
                    provider_name="student_community_report",
                    external_ref=str(student_user.id),
                    source_url=safe_url,
                    fetched_at=now,
                    normalization_version="v2_4ca",
                )
                db.add(prov)
                await db.flush()
                inserted_id = (
                    await db.execute(
                        pg_insert(OfferConfirmation)
                        .values(
                            id=new_uuid7(),
                            offer_id=existing.id,
                            user_id=student_user.id,
                            provenance_id=prov.id,
                            reported_price_inr=observed_q,
                        )
                        .on_conflict_do_nothing(index_elements=["offer_id", "user_id"])
                        .returning(OfferConfirmation.id)
                    )
                ).scalar_one_or_none()
                if inserted_id is None:
                    duplicate_confirmation = True
                else:
                    existing.confirmation_count = int(
                        (
                            await db.execute(
                                select(func.count(OfferConfirmation.id)).where(
                                    OfferConfirmation.offer_id == existing.id
                                )
                            )
                        ).scalar_one()
                    )
                    existing_ts = (
                        existing.last_verified_at
                        if existing.last_verified_at.tzinfo
                        else existing.last_verified_at.replace(tzinfo=UTC)
                    )
                    if now >= existing_ts:
                        existing.last_verified_at = now
                        existing.expires_at = now + timedelta(days=COMMUNITY_EXPIRY_DAYS)
                    existing.is_active = True
                    existing.price_state = "community_verified"
                    existing.freshness_tier = "live_lt_15m"
                    await db.flush()
            final_confirmation_count = existing.confirmation_count
            final_anomaly_flagged = existing.anomaly_flagged
        else:
            # Conflicting price (> 5%): NEVER inflate confirmation_count or overwrite existing price.
            prov = SourceProvenance(
                source_type="community_verified",
                provider_name="student_community_report",
                external_ref=str(student_user.id),
                source_url=safe_url,
                fetched_at=now,
                normalization_version="v2_4ca",
            )
            db.add(prov)
            await db.flush()
            pct_quant = Decimal("0.01")
            diff_pct = (diff_ratio * Decimal("100")).quantize(pct_quant, rounding=ROUND_HALF_UP)
            disagreement = OfferConflictLog(
                variant_id=variant.id,
                offer_id=existing.id,
                conflict_type="price_disagreement",
                source_a_provenance_id=existing.provenance_id,
                source_b_provenance_id=prov.id,
                value_a={
                    "offer_id": str(existing.id),
                    "current_price_inr": str(existing.current_price),
                    "availability": existing.availability,
                },
                value_b={
                    "reported_by_user_id": str(student_user.id),
                    "reported_price_inr": str(observed_q),
                    "availability": payload.availability,
                },
                delta_pct=diff_pct,
                resolution_rule="community_price_disagreement_pending_review",
                resolved_status="pending_review",
            )
            db.add(disagreement)
            conflict_count = 1
            if existing.current_price > Decimal("0"):
                prev_ts = (
                    existing.last_verified_at
                    if existing.last_verified_at.tzinfo
                    else existing.last_verified_at.replace(tzinfo=UTC)
                )
                jump_ratio = abs(observed_q - existing.current_price) / existing.current_price
                if abs(now - prev_ts) <= timedelta(hours=24) and jump_ratio > PRICE_JUMP_ANOMALY_THRESHOLD:
                    existing.anomaly_flagged = True
                    jump_pct = (jump_ratio * Decimal("100")).quantize(pct_quant, rounding=ROUND_HALF_UP)
                    db.add(
                        OfferConflictLog(
                            variant_id=variant.id,
                            offer_id=existing.id,
                            conflict_type="price_jump_anomaly",
                            source_a_provenance_id=existing.provenance_id,
                            source_b_provenance_id=prov.id,
                            value_a={"current_price_inr": str(existing.current_price)},
                            value_b={
                                "reported_by_user_id": str(student_user.id),
                                "reported_price_inr": str(observed_q),
                            },
                            delta_pct=jump_pct,
                            resolution_rule="flag_anomaly_pending_review",
                            resolved_status="pending_review",
                        )
                    )
                    conflict_count += 1
            await db.flush()
            first_conflict_id = disagreement.id
            final_confirmation_count = existing.confirmation_count
            final_anomaly_flagged = existing.anomaly_flagged

    db.add(
        AuditLog(
            actor_user_id=student_user.id,
            action="offer.community_report_submitted",
            resource_type="offer",
            resource_id=str(offer_id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "variant_id": str(variant.id),
                "seller_id": str(seller.id),
                "price_inr": str(observed_q),
                "item_condition": payload.item_condition,
                "duplicate_confirmation": duplicate_confirmation,
                "anomaly_flagged": final_anomaly_flagged,
                "conflict_count": conflict_count,
            },
        )
    )
    await db.commit()
    await invalidate_variant_pricing_caches({variant.id})

    return CommunityOfferReportResponseDTO(
        offer_id=offer_id,
        price_state="community_verified",
        confirmation_count=final_confirmation_count,
        anomaly_flagged=final_anomaly_flagged,
        conflict_log_id=first_conflict_id,
    )


def _fx_to_dto(snap: FxRateSnapshot) -> FxRateSnapshotDTO:
    return FxRateSnapshotDTO(
        id=snap.id,
        base_currency=snap.base_currency,
        quote_currency=snap.quote_currency,
        rate=snap.rate,
        source_name=snap.source_name,
        source_url=snap.source_url,
        observed_at=snap.observed_at,
        expires_at=snap.expires_at,
        is_verified=snap.is_verified,
        created_by_id=snap.created_by_id,
        created_at=snap.created_at,
    )


async def admin_create_fx_rate(
    db: AsyncSession,
    *,
    admin_user: User,
    payload: FxRateSnapshotCreateRequest,
    client_ip: str | None = None,
) -> FxRateSnapshotDTO:
    # Account-scoped fail-closed limit complementing the router's IP-level layer (C-08).
    await enforce_rate_limit(
        scope="admin_fx_rates_create_user",
        identifier=str(admin_user.id),
        limit=20,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    scrubbed_url: str | None = None
    if payload.source_url:
        scrubbed_url = safe_external_https_url(payload.source_url)
        if scrubbed_url is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="source_url must be a valid public HTTPS URL without credentials or private host/IP.",
            )
    try:
        snap = await fx_service.admin_create_fx_snapshot(
            db,
            admin_user=admin_user,
            base_currency=payload.base_currency,
            quote_currency=payload.quote_currency,
            rate=payload.rate,
            source_name=sanitize_text(payload.source_name, max_len=64),
            source_url=scrubbed_url,
            observed_at=payload.observed_at,
            expires_at=payload.expires_at,
            is_verified=payload.is_verified,
            client_ip=client_ip,
        )
    except fx_service.FxDuplicateError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return _fx_to_dto(snap)


async def admin_list_fx_rates(
    db: AsyncSession,
    *,
    base_currency: str | None = None,
    is_verified: bool | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[FxRateSnapshotDTO], int]:
    try:
        rows, total = await fx_service.admin_list_fx_snapshots(
            db,
            base_currency=base_currency,
            is_verified=is_verified,
            page=page,
            page_size=page_size,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    return [_fx_to_dto(r) for r in rows], total


async def sweep_expired_offers_batch(
    db: AsyncSession,
    *,
    batch_size: int = 500,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Transaction-safe, idempotent expiry sweep using FOR UPDATE SKIP LOCKED.

    Marks expired active offers inactive/unavailable. NEVER deletes or modifies `price_history`.
    """
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    expired_rows = await repo.lock_expired_active_offers(db, now=ref_now, batch_size=batch_size)
    if not expired_rows:
        await db.rollback()
        return {"expired_count": 0, "variants_invalidated": 0}

    affected_variants: set[uuid.UUID] = set()
    for offer in expired_rows:
        offer.is_active = False
        offer.price_state = "unavailable"
        offer.freshness_tier = "unavailable"
        affected_variants.add(offer.variant_id)

    await db.commit()
    await invalidate_variant_pricing_caches(affected_variants)
    return {
        "expired_count": len(expired_rows),
        "variants_invalidated": len(affected_variants),
    }


async def sweep_expired_offers_drain(
    *,
    batch_size: int = 500,
    max_batches: int = 20,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Drain expired offers across bounded per-batch transactions (C-09)."""
    safe_batch = max(1, min(batch_size, 500))
    safe_max_batches = max(1, min(max_batches, 100))
    total_expired = 0
    total_variants = 0
    batches_processed = 0
    truncated = False

    for _ in range(safe_max_batches):
        async with async_session_factory() as session:
            res = await sweep_expired_offers_batch(session, batch_size=safe_batch, now=now)
        count = int(res["expired_count"])
        if count == 0:
            break
        batches_processed += 1
        total_expired += count
        total_variants += int(res["variants_invalidated"])
        if count < safe_batch:
            break
    else:
        truncated = True

    return {
        "expired_count": total_expired,
        "variants_invalidated": total_variants,
        "batches_processed": batches_processed,
        "truncated": truncated,
    }


# ---------------------------------------------------------------------------
# Phase 4C-C: Immutable Price History, Corrections, Retractions & Trends
# ---------------------------------------------------------------------------

_HISTORY_RANGE_DAYS: dict[HistoryRangeLiteral, int | None] = {
    "30d": 30,
    "90d": 90,
    "180d": 180,
    "all": None,
}


def _to_record_kind(raw: str) -> HistoryRecordKindLiteral:
    if raw == "correction":
        return "correction"
    if raw == "retraction":
        return "retraction"
    return "observation"


def _computed_point_to_dto(pt: history_service.ComputedPricePoint) -> PricePointDTO:
    return PricePointDTO(
        id=pt.id,
        observed_at=pt.observed_at,
        record_kind=_to_record_kind(pt.record_kind),
        effective_status=pt.effective_status,
        supersedes_history_id=pt.supersedes_history_id,
        superseded_by_id=pt.superseded_by_id,
        amount_inr=pt.amount_inr,
        mrp_inr=pt.mrp_inr,
        native_amount=pt.native_amount,
        native_currency=pt.native_currency,
        fx_rate_to_inr=pt.fx_rate_to_inr,
        fx_observed_at=pt.fx_observed_at,
        shipping_charge_inr=pt.shipping_charge_inr,
        other_charges_inr=pt.other_charges_inr,
        tax_status=_to_tax_status(pt.tax_status),
        availability=pt.availability,
        price_state=pt.price_state,
        freshness_tier=pt.freshness_tier,
        source_type=pt.source_type,
        seller_id=pt.seller_id,
        provenance_id=pt.provenance_id,
        normalization_version=pt.normalization_version,
        gap_after=pt.gap_after,
    )


async def get_variant_price_history(
    db: AsyncSession,
    variant_id: uuid.UUID,
    *,
    range_key: HistoryRangeLiteral = "90d",
    condition: ItemConditionLiteral = "new",
    seller_id: uuid.UUID | None = None,
    source_type: str | None = None,
    start_date: datetime | None = None,
    end_date: datetime | None = None,
    include_superseded: bool = False,
    page: int = 1,
    page_size: int = 500,
    now: datetime | None = None,
) -> tuple[PriceHistoryResponseDTO, int]:
    """Return immutable price history, honest gap flags, and trend stats for an exact variant."""
    variant = await repo.get_active_variant_with_product(db, variant_id)
    if variant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Product variant not found.",
        )

    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    eff_start = start_date
    if eff_start is not None and eff_start.tzinfo is None:
        eff_start = eff_start.replace(tzinfo=UTC)
    eff_end = end_date
    if eff_end is not None and eff_end.tzinfo is None:
        eff_end = eff_end.replace(tzinfo=UTC)

    # CC-04: Anchor default range window to end_date (when supplied) before validating bounds.
    if eff_start is None:
        days = _HISTORY_RANGE_DAYS.get(range_key)
        if days is not None:
            anchor = eff_end if eff_end is not None else ref_now
            eff_start = anchor - timedelta(days=days)

    if eff_start is not None and eff_end is not None and eff_start > eff_end:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="start_date cannot be after end_date.",
        )

    rows = await repo.list_price_history_for_variant(
        db,
        variant_id,
        condition=condition,
        seller_id=seller_id,
        start_at=eff_start,
        end_at=eff_end,
    )
    # Always fetch ALL lineage edges across window boundaries so out-of-window corrections apply.
    edges = await repo.list_superseding_history_edges(db, variant_id, condition=condition)

    clean_source_type = source_type.strip() if source_type and source_type.strip() else None
    extra_notices: list[str] = []
    effective_rows = rows
    if clean_source_type is None and rows:
        indian_rows = [r for r in rows if r[1] != "open_spec_catalog"]
        intl_rows = [r for r in rows if r[1] == "open_spec_catalog"]
        if indian_rows and intl_rows:
            effective_rows = indian_rows
            extra_notices.append(
                f"{len(intl_rows)} converted international reference observation(s) "
                "kept separate from Indian retailer price history "
                "(filter source_type=open_spec_catalog to view them separately)."
            )
        elif intl_rows and not indian_rows:
            effective_rows = intl_rows
            extra_notices.append(
                "Showing converted international reference price observation(s) "
                "(Notebookcheck + Frankfurter FX) — not Indian retailer price history."
            )

    analytics = history_service.compute_price_history_analytics(
        effective_rows,
        edges,
        source_type_filter=clean_source_type,
        include_superseded=include_superseded,
        page=page,
        page_size=page_size,
    )

    resp = PriceHistoryResponseDTO(
        variant_id=variant_id,
        range=range_key,
        condition=condition,
        series=[_computed_point_to_dto(pt) for pt in analytics.series],
        summary=PriceHistorySummaryDTO(
            observation_count=analytics.summary.observation_count,
            distinct_days=analytics.summary.distinct_days,
            first_observed_at=analytics.summary.first_observed_at,
            last_observed_at=analytics.summary.last_observed_at,
            min_observed_inr=analytics.summary.min_observed_inr,
            max_observed_inr=analytics.summary.max_observed_inr,
            median_observed_inr=analytics.summary.median_observed_inr,
            trend_direction=analytics.summary.trend_direction,
            price_percentile=analytics.summary.price_percentile,
            insufficient_data_reason=analytics.summary.insufficient_data_reason,
        ),
        has_sufficient_data=analytics.has_sufficient_data,
        downsampled=analytics.downsampled,
        gap_notice=analytics.gap_notice,
        notices=[*analytics.notices, *extra_notices],
    )
    return resp, analytics.total_series_points


async def admin_correct_price_history(
    db: AsyncSession,
    *,
    admin_user: User,
    history_id: uuid.UUID,
    payload: PriceHistoryCorrectionRequest,
    client_ip: str | None = None,
) -> PricePointDTO:
    """Append an immutable correction row superseding a historical observation (platform_admin)."""
    await enforce_rate_limit(
        scope="admin_history_correct_user",
        identifier=str(admin_user.id),
        limit=20,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    preserve_shipping = "shipping_charge_inr" not in payload.model_fields_set
    preserve_mrp = "mrp_inr" not in payload.model_fields_set
    try:
        created = await history_service.append_history_correction(
            db,
            target_history_id=history_id,
            actor_user_id=admin_user.id,
            amount_inr=payload.amount_inr,
            reason=payload.reason,
            shipping_charge_inr=payload.shipping_charge_inr,
            preserve_shipping=preserve_shipping,
            other_charges_inr=payload.other_charges_inr,
            mrp_inr=payload.mrp_inr,
            preserve_mrp=preserve_mrp,
            tax_status=payload.tax_status,
            availability=payload.availability,
            observed_at=payload.observed_at,
            native_amount=payload.native_amount,
            native_currency=payload.native_currency,
            fx_rate_to_inr=payload.fx_rate_to_inr,
            fx_observed_at=payload.fx_observed_at,
            clear_fx=payload.clear_fx,
            client_ip=client_ip,
        )
        prov_src = (
            await db.execute(
                select(SourceProvenance.source_type).where(SourceProvenance.id == created.provenance_id)
            )
        ).scalar_one_or_none()
        await db.commit()
    except history_service.PriceHistoryNotFoundError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except history_service.PriceHistoryConflictError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (
        history_service.PriceHistoryCycleError,
        history_service.PriceHistoryValidationError,
    ) as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return PricePointDTO(
        id=created.id,
        observed_at=created.observed_at,
        record_kind=_to_record_kind(created.record_kind),
        effective_status="active",
        supersedes_history_id=created.supersedes_history_id,
        superseded_by_id=None,
        amount_inr=fx_service.quantize_inr(created.amount),
        mrp_inr=fx_service.quantize_inr(created.mrp) if created.mrp is not None else None,
        native_amount=(
            fx_service.quantize_inr(created.native_amount) if created.native_amount is not None else None
        ),
        native_currency=created.native_currency,
        fx_rate_to_inr=created.fx_rate_to_inr,
        fx_observed_at=created.fx_observed_at,
        shipping_charge_inr=(
            fx_service.quantize_inr(created.shipping_charge)
            if created.shipping_charge is not None
            else None
        ),
        other_charges_inr=fx_service.quantize_inr(created.other_charges),
        tax_status=_to_tax_status(created.tax_status),
        availability=created.availability,
        price_state=created.price_state,
        freshness_tier=created.freshness_tier,
        source_type=str(prov_src or "admin_curated"),
        seller_id=created.seller_id,
        provenance_id=created.provenance_id,
        normalization_version=created.normalization_version,
        gap_after=False,
    )


async def admin_retract_price_history(
    db: AsyncSession,
    *,
    admin_user: User,
    history_id: uuid.UUID,
    payload: PriceHistoryRetractionRequest,
    client_ip: str | None = None,
) -> PricePointDTO:
    """Append an immutable retraction marker superseding a historical observation (platform_admin)."""
    await enforce_rate_limit(
        scope="admin_history_retract_user",
        identifier=str(admin_user.id),
        limit=20,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    try:
        created = await history_service.append_history_retraction(
            db,
            target_history_id=history_id,
            actor_user_id=admin_user.id,
            reason=payload.reason,
            client_ip=client_ip,
        )
        prov_src = (
            await db.execute(
                select(SourceProvenance.source_type).where(SourceProvenance.id == created.provenance_id)
            )
        ).scalar_one_or_none()
        await db.commit()
    except history_service.PriceHistoryNotFoundError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except history_service.PriceHistoryConflictError as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except (
        history_service.PriceHistoryCycleError,
        history_service.PriceHistoryValidationError,
    ) as exc:
        await db.rollback()
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    return PricePointDTO(
        id=created.id,
        observed_at=created.observed_at,
        record_kind=_to_record_kind(created.record_kind),
        effective_status="retraction",
        supersedes_history_id=created.supersedes_history_id,
        superseded_by_id=None,
        amount_inr=fx_service.quantize_inr(created.amount),
        mrp_inr=fx_service.quantize_inr(created.mrp) if created.mrp is not None else None,
        native_amount=(
            fx_service.quantize_inr(created.native_amount) if created.native_amount is not None else None
        ),
        native_currency=created.native_currency,
        fx_rate_to_inr=created.fx_rate_to_inr,
        fx_observed_at=created.fx_observed_at,
        shipping_charge_inr=(
            fx_service.quantize_inr(created.shipping_charge)
            if created.shipping_charge is not None
            else None
        ),
        other_charges_inr=fx_service.quantize_inr(created.other_charges),
        tax_status=_to_tax_status(created.tax_status),
        availability=created.availability,
        price_state=created.price_state,
        freshness_tier=created.freshness_tier,
        source_type=str(prov_src or "admin_curated"),
        seller_id=created.seller_id,
        provenance_id=created.provenance_id,
        normalization_version=created.normalization_version,
        gap_after=False,
    )
