"""S3 Product Discovery, Variant Spec Comparison & Admin Data-Quality API routes (4A)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.core.security import extract_client_ip, require_roles
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.auth_profiles.models import User
from app.modules.discovery import service
from app.modules.discovery.comparison import CompareFullRequest
from app.modules.discovery.schemas import (
    MappingStatusFilter,
    ResolveCandidateRequest,
    ResolveConflictRequest,
    ResolveQuarantineRequest,
    SortOption,
)

DESCRIPTOR = ModuleDescriptor(
    code="S3",
    name="Product Discovery",
    package="discovery",
    target_phase=4,
    status="checkpoint_4a",
    summary=(
        "Product catalog, variants, categories, deterministic identity resolution, "
        "deduplication, quarantine workflow, and hybrid PostgreSQL search."
    ),
)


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


# Keeps GET /api/v1/discover/status registered
router = build_module_router(DESCRIPTOR, prefix="/discover")

# ---------------------------------------------------------------------------
# Public Catalog & Search Routes (/api/v1/products, /api/v1/variants)
# ---------------------------------------------------------------------------
products_router = APIRouter(prefix="/products", tags=["S3: products"])


@products_router.get(
    "/search",
    summary="Search product catalog using PostgreSQL tsvector + pg_trgm",
    dependencies=[Depends(rate_limit_ip("products_search", 60, 60))],
)
async def search_products(
    request: Request,
    q: str | None = Query(default=None, max_length=200),
    category_slug: str | None = Query(default=None, max_length=120),
    brand_slug: str | None = Query(default=None, max_length=160),
    include_demo: bool = Query(default=True),
    sort: SortOption = Query(default="relevance"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result, total = await service.search_catalog(
        db,
        q=q,
        category_slug=category_slug,
        brand_slug=brand_slug,
        include_demo=include_demo,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return _envelope(result.model_dump(mode="json"), request, _page_meta(page, page_size, total))


@products_router.get(
    "/categories",
    summary="List product categories with product counts",
    dependencies=[Depends(rate_limit_ip("products_categories", 120, 60))],
)
async def list_categories(
    request: Request,
    parent_id: uuid.UUID | None = Query(default=None),
    include_demo: bool = Query(default=True),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.browse_categories(db, parent_id=parent_id, include_demo=include_demo)
    return _envelope([i.model_dump(mode="json") for i in items], request)


@products_router.get(
    "/brands",
    summary="List engineering brands with optional trigram search",
    dependencies=[Depends(rate_limit_ip("products_brands", 120, 60))],
)
async def list_brands(
    request: Request,
    q: str | None = Query(default=None, max_length=120),
    category_slug: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=30, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.browse_brands(
        db, q=q, category_slug=category_slug, page=page, page_size=page_size
    )
    return _envelope([i.model_dump(mode="json") for i in items], request, _page_meta(page, page_size, total))


@products_router.get(
    "/{product_id_or_slug}",
    summary="Get product detail with canonical variants (public, no quarantine data)",
    dependencies=[Depends(rate_limit_ip("products_detail", 60, 60))],
)
async def get_product_detail(
    product_id_or_slug: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    detail = await service.get_product_detail(db, product_id_or_slug)
    return _envelope(detail.model_dump(mode="json"), request)


@products_router.get(
    "/{product_id}/variants",
    summary="List canonical variants for a product",
    dependencies=[Depends(rate_limit_ip("products_variants", 60, 60))],
)
async def list_variants(
    product_id: uuid.UUID,
    request: Request,
    include_specs: bool = Query(default=True),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    variants = await service.list_product_variants(db, product_id, include_specs=include_specs)
    return _envelope([v.model_dump(mode="json") for v in variants], request)


variants_router = APIRouter(prefix="/variants", tags=["S3/S6: variants"])


@variants_router.get(
    "/compare-specs",
    summary="Side-by-side specification comparison across 2 to 4 variants",
    dependencies=[Depends(rate_limit_ip("variants_compare_specs", 40, 60))],
)
async def compare_specs(
    request: Request,
    ids: str = Query(..., description="Comma-separated list of 2 to 4 variant UUIDs."),
    diff_only: bool = Query(default=False),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    raw_ids = [part.strip() for part in ids.split(",") if part.strip()]
    parsed_ids: list[uuid.UUID] = []
    for raw_id in raw_ids:
        try:
            parsed_ids.append(uuid.UUID(raw_id))
        except ValueError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid variant UUID: {raw_id}",
            ) from exc
    result = await service.compare_variant_specs(db, parsed_ids, diff_only=diff_only)
    return _envelope(result.model_dump(mode="json"), request)


@variants_router.post(
    "/compare-full",
    summary="Fair, research-triggered side-by-side comparison across specs, prices, reviews & verdict",
    dependencies=[Depends(rate_limit_ip("variants_compare_full", 20, 60))],
)
async def compare_full(
    payload: CompareFullRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    from app.modules.discovery.comparison import build_fair_comparison

    result = await build_fair_comparison(
        db,
        variant_ids=payload.variant_ids,
        workload=payload.workload,
        query=payload.query,
        budget_cap_inr=payload.budget_cap_inr,
        auto_research=payload.auto_research,
        diff_only=payload.diff_only,
    )
    if "error" in result:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=result["error"])
    return _envelope(result, request)


# ---------------------------------------------------------------------------
# Admin-Only Identity & Quarantine Routes (/api/v1/admin/data-quality)
# ---------------------------------------------------------------------------
admin_data_quality_router = APIRouter(
    prefix="/admin/data-quality",
    tags=["S3: admin_data_quality"],
)


@admin_data_quality_router.get(
    "/summary",
    summary="Direct measured data-quality, identity, pricing, and review telemetry (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_dq_summary", 60, 60, fail_closed_on_outage=True))],
)
async def get_data_quality_summary(
    request: Request,
    _admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    summary = await service.admin_get_data_quality_summary(db)
    return _envelope(summary.model_dump(mode="json"), request)


@admin_data_quality_router.post(
    "/identity/resolve-candidate",
    status_code=status.HTTP_201_CREATED,
    summary="Resolve an external candidate identity (platform_admin only, zero outbound calls)",
    dependencies=[Depends(rate_limit_ip("admin_identity_resolve", 30, 60, fail_closed_on_outage=True))],
)
async def resolve_candidate(
    payload: ResolveCandidateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_resolve_candidate_identity(
        db, admin_user=admin_user, payload=payload, client_ip=extract_client_ip(request)
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_data_quality_router.get(
    "/quarantine",
    summary="List quarantined/ambiguous seller product mappings (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_quarantine_list", 60, 60, fail_closed_on_outage=True))],
)
async def list_quarantine(
    request: Request,
    match_status: MappingStatusFilter | None = Query(default=None),
    provider_key: str | None = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=50),
    _admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.admin_list_quarantine(
        db,
        match_status=match_status,
        provider_key=provider_key,
        page=page,
        page_size=page_size,
    )
    return _envelope([i.model_dump(mode="json") for i in items], request, _page_meta(page, page_size, total))


@admin_data_quality_router.get(
    "/quarantine/{mapping_id}",
    summary="Inspect a single quarantined mapping (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_quarantine_get", 60, 60, fail_closed_on_outage=True))],
)
async def get_quarantine_item(
    mapping_id: uuid.UUID,
    request: Request,
    _admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    item = await service.admin_get_quarantine_mapping(db, mapping_id)
    return _envelope(item.model_dump(mode="json"), request)


@admin_data_quality_router.post(
    "/quarantine/{mapping_id}/resolve",
    summary="Resolve a quarantined mapping (approve_merge, create_new_variant, or reject)",
    dependencies=[Depends(rate_limit_ip("admin_quarantine_resolve", 30, 60, fail_closed_on_outage=True))],
)
async def resolve_quarantine_item(
    mapping_id: uuid.UUID,
    payload: ResolveQuarantineRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    item = await service.admin_resolve_quarantine(
        db,
        admin_user=admin_user,
        mapping_id=mapping_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(item.model_dump(mode="json"), request)


@admin_data_quality_router.get(
    "/conflicts",
    summary="List identity and offer conflict audit logs (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_conflicts_list", 60, 60, fail_closed_on_outage=True))],
)
async def list_conflicts(
    request: Request,
    conflict_type: str | None = Query(default=None, max_length=32),
    resolved_status: str | None = Query(default=None, max_length=24),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=50),
    _admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.admin_list_conflicts(
        db,
        conflict_type=conflict_type,
        resolved_status=resolved_status,
        page=page,
        page_size=page_size,
    )
    return _envelope([i.model_dump(mode="json") for i in items], request, _page_meta(page, page_size, total))


@admin_data_quality_router.post(
    "/conflicts/{conflict_id}/resolve",
    summary="Resolve a pending conflict or price-jump anomaly (platform_admin only)",
    dependencies=[Depends(rate_limit_ip("admin_conflict_resolve", 30, 60, fail_closed_on_outage=True))],
)
async def resolve_conflict(
    conflict_id: uuid.UUID,
    payload: ResolveConflictRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    resolved = await service.admin_resolve_conflict(
        db,
        admin_user=admin_user,
        conflict_id=conflict_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(resolved.model_dump(mode="json"), request)
