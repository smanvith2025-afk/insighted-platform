"""S5 API router — Review Intelligence, Student Experiences & Heuristic Authenticity Audit."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.core.security import require_verified_student
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.auth_profiles.models import User
from app.modules.reviews import service
from app.modules.reviews.schemas import (
    ReviewAuthenticityAuditRequest,
    StudentExperienceCreateRequest,
)

DESCRIPTOR = ModuleDescriptor(
    code="S5",
    name="Review Intelligence",
    package="reviews",
    target_phase=5,
    status="implemented",
    summary=(
        "Compliant reviews, verified student durability experiences, "
        "and calibrated LightGBM + TreeSHAP auditing."
    ),
)

router = build_module_router(DESCRIPTOR, prefix="/reviews")


def _envelope(data: Any, request: Request) -> dict[str, Any]:
    return {
        "data": data,
        "meta": {
            "request_id": getattr(request.state, "request_id", None),
            "currency": "INR",
            "generated_at": datetime.now(UTC).isoformat(),
        },
    }


@router.get(
    "/variants/{variant_id}",
    summary="Get stored reviews, authenticity assessments, and verified student experiences for a variant",
    dependencies=[Depends(rate_limit_ip("reviews_variant_get", 60, 60))],
)
async def get_variant_reviews(
    variant_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    summary = await service.get_variant_reviews_summary(db, variant_id)
    return _envelope(summary.model_dump(mode="json"), request)


@router.post(
    "/variants/{variant_id}/experiences",
    status_code=status.HTTP_201_CREATED,
    summary="Submit a verified-student durability & endorsement experience",
    dependencies=[Depends(rate_limit_ip("reviews_exp_create", 15, 3600, fail_closed_on_outage=True))],
)
async def create_student_experience(
    variant_id: uuid.UUID,
    payload: StudentExperienceCreateRequest,
    request: Request,
    student_user: User = Depends(require_verified_student),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    created = await service.submit_student_experience(
        db,
        variant_id=variant_id,
        student_user=student_user,
        payload=payload,
    )
    return _envelope(created.model_dump(mode="json"), request)


@router.post(
    "/variants/{variant_id}/research",
    summary="Research live owner discussions & independent professional reviews for a variant",
    dependencies=[Depends(rate_limit_ip("reviews_research", 15, 60))],
)
async def research_variant_reviews(
    variant_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    from app.modules.reviews.collector import collect_reviews_for_variant

    outcome = await collect_reviews_for_variant(db, variant_id)
    await db.commit()
    summary = await service.get_variant_reviews_summary(db, variant_id)
    data = summary.model_dump(mode="json")
    data["research_outcome"] = outcome
    return _envelope(data, request)


@router.post(
    "/audit-text",
    summary="Run calibrated LightGBM + exact TreeSHAP authenticity audit (with transparent heuristic fallback)",
    dependencies=[Depends(rate_limit_ip("reviews_audit_text", 30, 60))],
)
async def audit_review_text(
    payload: ReviewAuthenticityAuditRequest,
    request: Request,
) -> dict[str, Any]:
    audit = service.audit_review_text_ml_or_fallback(payload)
    return _envelope(audit.model_dump(mode="json"), request)
