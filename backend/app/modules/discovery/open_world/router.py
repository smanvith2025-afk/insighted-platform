"""Real-time Open-World Product Discovery API routes (`/api/v1/discovery/*`)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.modules.discovery.models import Brand, Product, ProductVariant
from app.modules.discovery.open_world.models import DiscoveryCandidate, DiscoveryJob, DiscoverySource
from app.modules.discovery.open_world.orchestrator import (
    get_job_results,
    get_observability_metrics,
    run_discovery_search,
)
from app.modules.discovery.open_world.source_registry import seed_discovery_sources, serialize_source_dto
from app.modules.pricing.models import Offer

router = APIRouter(prefix="/discovery", tags=["S3: open_world_discovery"])


def _envelope(data: Any, request: Request, extra_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "request_id": getattr(request.state, "request_id", None),
        "currency": "INR",
        "generated_at": datetime.now(UTC).isoformat(),
    }
    if extra_meta:
        meta.update(extra_meta)
    return {"data": data, "meta": meta}


class DiscoverySearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(default="", max_length=300)
    category: str | None = Field(default=None, max_length=120)
    budget_min_inr: Decimal | None = Field(default=None, ge=0)
    budget_max_inr: Decimal | None = Field(default=None, gt=0)
    currency: str = Field(default="INR", min_length=3, max_length=3)
    market: str = Field(default="IN", min_length=2, max_length=8)
    features: list[str] = Field(default_factory=list, max_length=12)
    sort: Literal["relevance", "price_asc", "performance", "portability"] = "relevance"
    filters: dict[str, Any] | None = None
    trigger_external: bool = True
    live_search: bool = True
    wait_seconds: float = Field(default=5.0, ge=0.0, le=12.0)


@router.post(
    "/search",
    summary="Real-time unified in-catalogue + out-of-catalogue product discovery",
    dependencies=[Depends(rate_limit_ip("owd_search", 30, 60))],
)
async def discovery_search(
    payload: DiscoverySearchRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    if not payload.query.strip() and not (payload.category or "").strip() and not payload.features:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Provide a search description, category, or at least one feature preference.",
        )
    if (
        payload.budget_min_inr is not None
        and payload.budget_max_inr is not None
        and payload.budget_min_inr > payload.budget_max_inr
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="budget_min_inr must not exceed budget_max_inr.",
        )
    result = await run_discovery_search(
        db,
        raw_query=payload.query,
        category=payload.category,
        budget_min_inr=payload.budget_min_inr,
        budget_max_inr=payload.budget_max_inr,
        currency=payload.currency,
        market=payload.market,
        filters=payload.filters,
        features=payload.features,
        sort=payload.sort,
        trigger_external=payload.trigger_external,
        bypass_cache=payload.live_search,
        per_source_timeout_seconds=max(4.0, payload.wait_seconds * 1.5),
    )
    await db.commit()
    return _envelope(result, request)


@router.get(
    "/jobs/{job_id}",
    summary="Inspect open-world discovery job status and source outcomes",
    dependencies=[Depends(rate_limit_ip("owd_job_status", 60, 60))],
)
async def get_discovery_job(
    job_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    job = await db.get(DiscoveryJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Discovery job not found.")
    failures = [
        s
        for s in (job.sources_attempted_json or [])
        if s.get("status") not in {"succeeded", "no_product_exists"}
    ]
    data = {
        "job_id": str(job.id),
        "raw_query": job.raw_query,
        "status": job.status,
        "cache_hit": job.cache_hit,
        "coverage_assessment": job.coverage_assessment_json,
        "sources_attempted": job.sources_attempted_json,
        "local_match_count": job.local_match_count,
        "candidates_discovered": job.candidates_discovered,
        "candidates_verified": job.candidates_verified,
        "candidates_quarantined": job.candidates_quarantined,
        "candidates_rejected": job.candidates_rejected,
        "canonical_products_created": job.canonical_products_created,
        "canonical_variants_matched": job.canonical_variants_matched,
        "offers_enriched": job.offers_enriched,
        "estimated_cost_usd": str(job.estimated_cost_usd),
        "failures": failures,
        "started_at": job.started_at.isoformat() if job.started_at else None,
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
    }
    return _envelope(data, request)


@router.get(
    "/jobs/{job_id}/results",
    summary="Get unified verified product results for a discovery job",
    dependencies=[Depends(rate_limit_ip("owd_job_results", 60, 60))],
)
async def get_discovery_job_results(
    job_id: uuid.UUID,
    request: Request,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    job = await db.get(DiscoveryJob, job_id)
    if job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Discovery job not found.")
    items, total = await get_job_results(db, job, page=page, page_size=page_size)
    meta = {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": max(1, math.ceil(total / page_size)) if total > 0 else 1,
    }
    return _envelope(items, request, meta)


@router.get(
    "/sources",
    summary="List discovery source capability profiles and operational states",
    dependencies=[Depends(rate_limit_ip("owd_sources", 60, 60))],
)
async def list_discovery_sources(
    request: Request,
    category: str | None = Query(default=None, max_length=40),
    activation_status: str | None = Query(default=None, max_length=32),
    permission_status: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await seed_discovery_sources(db)
    await db.commit()
    stmt = select(DiscoverySource).order_by(DiscoverySource.source_category, DiscoverySource.source_key)
    if category:
        stmt = stmt.where(DiscoverySource.source_category == category)
    if activation_status:
        stmt = stmt.where(DiscoverySource.activation_status == activation_status)
    if permission_status:
        stmt = stmt.where(DiscoverySource.permission_status == permission_status)
    rows = (await db.execute(stmt)).scalars().all()
    total = len(rows)
    start = (page - 1) * page_size
    page_rows = rows[start : start + page_size]
    return _envelope(
        [serialize_source_dto(r) for r in page_rows],
        request,
        {
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": max(1, math.ceil(total / page_size)) if total > 0 else 1,
        },
    )


@router.get(
    "/coverage",
    summary="Return measurable open-world discovery coverage and operational metrics",
    dependencies=[Depends(rate_limit_ip("owd_coverage", 60, 60))],
)
async def get_discovery_coverage(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await seed_discovery_sources(db)
    await db.commit()

    total_products = int((await db.execute(select(func.count(Product.id)))).scalar_one())
    demo_products = int(
        (await db.execute(select(func.count(Product.id)).where(Product.is_demo_seed.is_(True)))).scalar_one()
    )
    owd_products = total_products - demo_products
    total_variants = int((await db.execute(select(func.count(ProductVariant.id)))).scalar_one())
    owd_variants = int(
        (
            await db.execute(select(func.count(ProductVariant.id)).where(ProductVariant.is_demo_seed.is_(False)))
        ).scalar_one()
    )
    quarantined_cands = int(
        (
            await db.execute(
                select(func.count(DiscoveryCandidate.id)).where(
                    DiscoveryCandidate.lifecycle_state == "quarantined"
                )
            )
        ).scalar_one()
    )
    source_counts_raw = (
        await db.execute(
            select(DiscoverySource.activation_status, func.count(DiscoverySource.id)).group_by(
                DiscoverySource.activation_status
            )
        )
    ).all()
    source_counts = {str(k): int(v) for k, v in source_counts_raw}

    brand_rows = (
        await db.execute(
            select(Brand.name, func.count(Product.id))
            .join(Product, Product.brand_id == Brand.id)
            .where(Product.is_demo_seed.is_(False))
            .group_by(Brand.name)
        )
    ).all()
    owd_brands = {str(name): int(cnt) for name, cnt in brand_rows}

    # Price tier distribution (zero artificial 2L cap!)
    offer_prices = (
        await db.execute(
            select(Offer.current_price).where(Offer.is_active.is_(True), Offer.anomaly_flagged.is_(False))
        )
    ).scalars().all()
    tiers = {"under_55k": 0, "55k_to_85k": 0, "85k_to_200k": 0, "above_200k": 0}
    for price in offer_prices:
        if price < Decimal("55000"):
            tiers["under_55k"] += 1
        elif price < Decimal("85000"):
            tiers["55k_to_85k"] += 1
        elif price < Decimal("200000"):
            tiers["85k_to_200k"] += 1
        else:
            tiers["above_200k"] += 1

    obs_metrics = await get_observability_metrics()
    return _envelope(
        {
            "canonical_products_total": total_products,
            "canonical_products_demo_seed": demo_products,
            "canonical_products_open_world": owd_products,
            "canonical_variants_total": total_variants,
            "canonical_variants_open_world": owd_variants,
            "quarantined_candidates": quarantined_cands,
            "sources_by_activation_status": source_counts,
            "open_world_brand_coverage": owd_brands,
            "active_offer_price_tiers_inr": tiers,
            "observability_metrics": obs_metrics,
        },
        request,
    )
