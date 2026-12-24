"""S4 Provider Integration & Admin API routes (Phase 4B)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.core.security import extract_client_ip, require_roles
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.auth_profiles.models import User
from app.modules.pricing import service
from app.modules.pricing.providers.partner_csv import MAX_PARTNER_FEED_BYTES
from app.modules.pricing.schemas import (
    ProviderConfigUpdateRequest,
    ProviderTierLiteral,
    SyncStatusLiteral,
    TriggerSyncRequest,
)

DESCRIPTOR = ModuleDescriptor(
    code="S4",
    name="Seller & Price Intelligence",
    package="pricing",
    target_phase=4,
    status="checkpoint_4b",
    summary=(
        "SafeHttpClient SSRF guard, provider adapter framework, resilience layer, "
        "Tier-1 authorized adapters, Celery pricing_sync jobs, and admin provider APIs."
    ),
)

router = build_module_router(DESCRIPTOR, prefix="/pricing")


def _envelope(data: Any, request: Request, extra_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "request_id": getattr(request.state, "request_id", None),
        "currency": "INR",
        "generated_at": datetime.now(UTC).isoformat(),
    }
    if extra_meta:
        meta.update(extra_meta)
    return {"data": data, "meta": meta}


def _page_meta(page: int, page_size: int, total: int) -> dict[str, int]:
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": max(1, math.ceil(total / page_size)) if total > 0 else 1,
    }


admin_providers_router = APIRouter(
    prefix="/admin/providers",
    tags=["S4: admin_providers"],
)


@admin_providers_router.get(
    "",
    summary="List all provider configurations with quota and circuit telemetry (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_providers_list", 60, 60, fail_closed_on_outage=True))],
)
async def list_providers(
    request: Request,
    provider_tier: ProviderTierLiteral | None = Query(default=None),
    is_enabled: bool | None = Query(default=None),
    _admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.admin_list_providers(db, provider_tier=provider_tier, is_enabled=is_enabled)
    return _envelope([i.model_dump(mode="json") for i in items], request)


@admin_providers_router.get(
    "/sync-runs",
    summary="List provider sync execution history (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_providers_runs", 60, 60, fail_closed_on_outage=True))],
)
async def list_sync_runs(
    request: Request,
    provider_key: str | None = Query(default=None, max_length=64),
    status_filter: SyncStatusLiteral | None = Query(default=None, alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=50),
    _admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.admin_list_sync_runs(
        db, provider_key=provider_key, status_filter=status_filter, page=page, page_size=page_size
    )
    return _envelope([i.model_dump(mode="json") for i in items], request, _page_meta(page, page_size, total))


@admin_providers_router.post(
    "/sync-runs/{sync_run_id}/cancel",
    summary="Request cooperative cancellation of a running sync job (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_providers_cancel", 30, 60, fail_closed_on_outage=True))],
)
async def cancel_sync_run(
    sync_run_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await service.admin_cancel_sync_run(
        db,
        admin_user=admin_user,
        sync_run_id=sync_run_id,
        client_ip=extract_client_ip(request),
    )
    return _envelope(result.model_dump(mode="json"), request)


@admin_providers_router.post(
    "/partner-csv/import",
    summary="Validate and import an authorized campus store CSV/JSON feed (max 5 MB, platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_partner_csv_import", 10, 3600, fail_closed_on_outage=True))],
)
async def import_partner_feed(
    request: Request,
    file: UploadFile = File(...),
    seller_name: str = Form(..., min_length=2, max_length=180),
    seller_domain: str | None = Form(default=None, max_length=180),
    dry_run: bool = Form(default=True),
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    raw_bytes = await file.read(MAX_PARTNER_FEED_BYTES + 1)
    if len(raw_bytes) > MAX_PARTNER_FEED_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Feed exceeds maximum allowed size of {MAX_PARTNER_FEED_BYTES} bytes.",
        )
    result = await service.admin_import_partner_feed(
        db,
        admin_user=admin_user,
        content=raw_bytes,
        filename=file.filename or "partner_feed.csv",
        seller_name=seller_name,
        seller_domain=seller_domain,
        dry_run=dry_run,
        client_ip=extract_client_ip(request),
    )
    return _envelope(result.model_dump(mode="json"), request)


@admin_providers_router.get(
    "/{provider_key}/health",
    summary="Inspect provider health, credential presence, and circuit state (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_providers_health", 60, 60, fail_closed_on_outage=True))],
)
async def get_provider_health(
    provider_key: str,
    request: Request,
    _admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    health = await service.admin_get_provider_health(db, provider_key)
    return _envelope(health.model_dump(mode="json"), request)


@admin_providers_router.patch(
    "/{provider_key}",
    summary="Update provider configuration, quotas, or circuit breaker (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_providers_update", 30, 60, fail_closed_on_outage=True))],
)
async def update_provider_config(
    provider_key: str,
    payload: ProviderConfigUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    updated = await service.admin_update_provider_config(
        db,
        admin_user=admin_user,
        provider_key=provider_key,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(updated.model_dump(mode="json"), request)


@admin_providers_router.post(
    "/{provider_key}/sync",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Trigger an asynchronous provider sync job on pricing_sync queue (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_providers_sync", 10, 60, fail_closed_on_outage=True))],
)
async def trigger_provider_sync(
    provider_key: str,
    payload: TriggerSyncRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    queued = await service.admin_trigger_sync(
        db,
        admin_user=admin_user,
        provider_key=provider_key,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(queued.model_dump(mode="json"), request)
