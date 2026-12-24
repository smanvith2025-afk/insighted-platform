"""S4 Phase 4B domain service: provider admin, resilience orchestration, sync & partner import."""

from __future__ import annotations

import time
import uuid
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.ids import new_uuid7
from app.core.logging import scrub_text_secrets, scrub_url_secrets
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
from app.modules.pricing import repository as repo
from app.modules.pricing.ingestion import ingest_provider_item
from app.modules.pricing.models import ProviderConfig, ProviderSyncRun
from app.modules.pricing.providers.base import (
    MalformedProviderResponseError,
    ProviderCredentialsMissingError,
    ProviderDisabledError,
    ProviderHealthStatus,
    UnsupportedOperationError,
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
    PartnerImportResponseDTO,
    PartnerRowErrorDTO,
    ProviderConfigAdminDTO,
    ProviderConfigUpdateRequest,
    ProviderSyncRunDTO,
    SyncTriggerResponseDTO,
    TriggerSyncRequest,
)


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
