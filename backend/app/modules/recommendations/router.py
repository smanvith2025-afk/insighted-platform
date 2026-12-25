"""S8 API router (Unified recommendations consuming seeded & open-world variants)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.recommendations.service import recommend_products

DESCRIPTOR = ModuleDescriptor(
    code="S8",
    name="Recommendation & Ranking",
    package="recommendations",
    target_phase=7,
    status="open_world_integrated",
    summary=(
        "Configurable MCDA ranking, unified seeded + open-world-discovered products, "
        "and price-independent verified recommendation eligibility."
    ),
)

router = build_module_router(DESCRIPTOR, prefix="/recommendations")


@router.get(
    "/products",
    summary="Unified product recommendations (includes verified open-world discoveries without prices)",
    dependencies=[Depends(rate_limit_ip("recommendations_products", 60, 60))],
)
async def get_recommended_products(
    request: Request,
    q: str | None = Query(default=None, max_length=200),
    category_slug: str | None = Query(default=None, max_length=120),
    brand: str | None = Query(default=None, max_length=120),
    max_budget_inr: Decimal | None = Query(default=None, gt=0),
    include_unpriced: bool = Query(default=True),
    limit: int = Query(default=20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await recommend_products(
        db,
        q=q,
        category_slug=category_slug,
        brand=brand,
        max_budget_inr=max_budget_inr,
        include_unpriced=include_unpriced,
        limit=limit,
    )
    return {
        "data": items,
        "meta": {
            "request_id": getattr(request.state, "request_id", None),
            "total": len(items),
            "currency": "INR",
            "generated_at": datetime.now(UTC).isoformat(),
        },
    }
