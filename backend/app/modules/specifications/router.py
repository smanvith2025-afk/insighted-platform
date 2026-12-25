"""S6 API router — Product Specifications, Completeness & Automatic Enrichment."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.discovery.models import ProductVariant
from app.modules.specifications.enrichment import (
    assess_spec_completeness,
    enrich_variant_specifications,
)
from app.modules.specifications.models import ProductSpecification

DESCRIPTOR = ModuleDescriptor(
    code="S6",
    name="Product Specification Management",
    package="specifications",
    target_phase=4,
    status="implemented",
    summary="Canonical SI attributes, field-level provenance, completeness scoring, and automatic enrichment.",
)

router = build_module_router(DESCRIPTOR, prefix="/specs")


@router.get(
    "/variants/{variant_id}/completeness",
    summary="Assess critical and extended specification completeness for a variant",
    dependencies=[Depends(rate_limit_ip("specs_completeness", 60, 60))],
)
async def get_variant_spec_completeness(
    variant_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    variant = await db.get(ProductVariant, variant_id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found.")
    rows = list(
        (await db.execute(select(ProductSpecification).where(ProductSpecification.variant_id == variant_id)))
        .scalars()
        .all()
    )
    return {
        "data": assess_spec_completeness(rows),
        "meta": {
            "request_id": getattr(request.state, "request_id", None),
            "generated_at": datetime.now(UTC).isoformat(),
        },
    }


@router.post(
    "/variants/{variant_id}/enrich",
    summary="Enrich missing specifications from permitted free sources with field-level provenance",
    dependencies=[Depends(rate_limit_ip("specs_enrich", 15, 60))],
)
async def enrich_variant_specs(
    variant_id: uuid.UUID,
    request: Request,
    force: bool = False,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    outcome = await enrich_variant_specifications(db, variant_id, force=force)
    if outcome["status"] == "not_found":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found.")
    await db.commit()
    return {
        "data": outcome,
        "meta": {
            "request_id": getattr(request.state, "request_id", None),
            "generated_at": datetime.now(UTC).isoformat(),
        },
    }
