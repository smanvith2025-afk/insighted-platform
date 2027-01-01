"""S4 Provider Integration, Offers, Community Reports & Admin FX API routes (Phase 4B + 4C-A)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.core.security import (
    extract_client_ip,
    get_optional_current_user,
    require_roles,
    require_verified_student,
)
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.auth_profiles.models import User
from app.modules.pricing import service
from app.modules.pricing.providers.partner_csv import MAX_PARTNER_FEED_BYTES
from app.modules.pricing.schemas import (
    CommunityOfferReportRequest,
    FxRateSnapshotCreateRequest,
    HistoryRangeLiteral,
    ItemConditionLiteral,
    OfferConditionFilterLiteral,
    OfferSortLiteral,
    PriceHistoryCorrectionRequest,
    PriceHistoryRetractionRequest,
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
    status="checkpoint_4c_c",
    summary=(
        "SafeHttpClient SSRF guard, provider adapter framework, FX snapshot service, "
        "Decimal-only offer normalizer, four-winner comparison engine with Redis cache, "
        "append-only price history with immutable corrections/retractions and trend analytics, "
        "community reports, expiry sweep, and admin APIs."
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


# ---------------------------------------------------------------------------
# Phase 4C-A: Public Offers, Verified-Student Community Reports & Admin FX
# ---------------------------------------------------------------------------

variant_offers_router = APIRouter(
    prefix="/variants",
    tags=["S4: variant_offers"],
)


@variant_offers_router.get(
    "/{variant_id}/offers",
    summary="List normalized offers for a single exact product variant",
    dependencies=[Depends(rate_limit_ip("variant_offers_list", 40, 60))],
)
async def list_variant_offers(
    variant_id: uuid.UUID,
    request: Request,
    condition: OfferConditionFilterLiteral = Query(default="new"),
    include_unavailable: bool = Query(default=False),
    include_stale: bool = Query(default=False),
    trusted_indian_only: bool = Query(default=False),
    sort: OfferSortLiteral = Query(default="tac_asc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total, notices = await service.list_variant_offers(
        db,
        variant_id,
        condition=condition,
        include_unavailable=include_unavailable,
        include_stale=include_stale,
        trusted_indian_only=trusted_indian_only,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    meta: dict[str, Any] = _page_meta(page, page_size, total)
    meta["variant_id"] = str(variant_id)
    meta["notices"] = notices
    return _envelope([i.model_dump(mode="json") for i in items], request, meta)


@variant_offers_router.get(
    "/{variant_id}/compare",
    summary="Compare active offers for a single exact variant across four deterministic winners",
    dependencies=[Depends(rate_limit_ip("variant_compare", 40, 60))],
)
async def compare_variant_offers(
    variant_id: uuid.UUID,
    request: Request,
    budget_cap_inr: Decimal | None = Query(default=None),
    include_stale: bool = Query(default=False),
    allow_unconfirmed_shipping: bool = Query(default=False),
    trusted_indian_only: bool = Query(default=False),
    _optional_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    comparison, cache_status = await service.compare_variant_offers(
        db,
        variant_id,
        budget_cap_inr=budget_cap_inr,
        include_stale=include_stale,
        allow_unconfirmed_shipping=allow_unconfirmed_shipping,
        trusted_indian_only=trusted_indian_only,
    )
    return _envelope(comparison.model_dump(mode="json"), request, {"cache_status": cache_status})


@variant_offers_router.get(
    "/{variant_id}/price-history",
    summary="Retrieve append-only price history, gap flags, and trend stats for an exact variant",
    dependencies=[Depends(rate_limit_ip("variant_price_history", 60, 60))],
)
async def get_variant_price_history(
    variant_id: uuid.UUID,
    request: Request,
    range_key: HistoryRangeLiteral = Query(default="90d", alias="range"),
    condition: ItemConditionLiteral = Query(default="new"),
    seller_id: uuid.UUID | None = Query(default=None),
    source_type: str | None = Query(default=None, max_length=64),
    start_date: datetime | None = Query(default=None),
    end_date: datetime | None = Query(default=None),
    include_superseded: bool = Query(default=False),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=500, ge=1, le=500),
    _optional_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    history_resp, total_points = await service.get_variant_price_history(
        db,
        variant_id,
        range_key=range_key,
        condition=condition,
        seller_id=seller_id,
        source_type=source_type,
        start_date=start_date,
        end_date=end_date,
        include_superseded=include_superseded,
        page=page,
        page_size=page_size,
    )
    meta: dict[str, Any] = _page_meta(page, page_size, total_points)
    meta["total_series_points"] = total_points
    meta["variant_id"] = str(variant_id)
    return _envelope(history_resp.model_dump(mode="json"), request, meta)


offers_router = APIRouter(
    prefix="/offers",
    tags=["S4: offers"],
)


@offers_router.post(
    "/community-report",
    status_code=status.HTTP_201_CREATED,
    summary="Submit a verified-student community price report (never fetches submitted URL)",
    dependencies=[Depends(rate_limit_ip("community_report_ip", 20, 60, fail_closed_on_outage=True))],
)
async def submit_community_report(
    payload: CommunityOfferReportRequest,
    request: Request,
    student_user: User = Depends(require_verified_student),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await service.submit_community_offer_report(
        db,
        student_user=student_user,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(result.model_dump(mode="json"), request)


admin_pricing_router = APIRouter(
    prefix="/admin/pricing",
    tags=["S4: admin_pricing"],
)


@admin_pricing_router.get(
    "/fx-rates",
    summary="List auditable FX conversion rate snapshots (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_fx_rates_list", 60, 60, fail_closed_on_outage=True))],
)
async def list_fx_rates(
    request: Request,
    base_currency: str | None = Query(default=None, min_length=3, max_length=3),
    is_verified: bool | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=50),
    _admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.admin_list_fx_rates(
        db,
        base_currency=base_currency,
        is_verified=is_verified,
        page=page,
        page_size=page_size,
    )
    return _envelope([i.model_dump(mode="json") for i in items], request, _page_meta(page, page_size, total))


@admin_pricing_router.post(
    "/fx-rates",
    status_code=status.HTTP_201_CREATED,
    summary="Record an auditable FX conversion rate snapshot (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_fx_rates_create", 20, 60, fail_closed_on_outage=True))],
)
async def create_fx_rate(
    payload: FxRateSnapshotCreateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    created = await service.admin_create_fx_rate(
        db,
        admin_user=admin_user,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(created.model_dump(mode="json"), request)


@admin_pricing_router.post(
    "/price-history/{history_id}/correct",
    status_code=status.HTTP_201_CREATED,
    summary="Append an immutable correction superseding a historical observation (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_history_correct", 20, 60, fail_closed_on_outage=True))],
)
async def correct_price_history(
    history_id: uuid.UUID,
    payload: PriceHistoryCorrectionRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    created = await service.admin_correct_price_history(
        db,
        admin_user=admin_user,
        history_id=history_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(created.model_dump(mode="json"), request)


@admin_pricing_router.post(
    "/price-history/{history_id}/retract",
    status_code=status.HTTP_201_CREATED,
    summary="Append an immutable retraction superseding a historical observation (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_history_retract", 20, 60, fail_closed_on_outage=True))],
)
async def retract_price_history(
    history_id: uuid.UUID,
    payload: PriceHistoryRetractionRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    created = await service.admin_retract_price_history(
        db,
        admin_user=admin_user,
        history_id=history_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(created.model_dump(mode="json"), request)
