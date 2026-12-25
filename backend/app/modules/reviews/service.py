"""S5 Review Intelligence core service (zero fabricated reviews; explainable heuristic audit)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth_profiles.models import StudentProfile, User
from app.modules.discovery.identity import sanitize_text
from app.modules.discovery.models import Product, ProductVariant
from app.modules.reviews.models import (
    BrandReliabilityStat,
    Review,
    ReviewAuthenticityAssessment,
    ReviewSource,
    StudentExperience,
)
from app.modules.reviews.schemas import (
    AuthenticityDriverDTO,
    BrandReliabilityDTO,
    ReviewAuthenticityAuditDTO,
    ReviewAuthenticityAuditRequest,
    ReviewItemDTO,
    StudentExperienceCreateRequest,
    StudentExperienceDTO,
    VariantReviewsSummaryDTO,
)

_HYPE_PHRASES = (
    "best product ever",
    "must buy",
    "life changing",
    "mind blowing",
    "100% recommend",
    "buy without thinking",
    "paisa vasool",
    "awesome product",
    "superb quality",
    "nice product",
    "very good product",
)

_SPECIFIC_TECHNICAL_TERMS = (
    "battery",
    "thermal",
    "fan",
    "hinge",
    "screen",
    "display",
    "keyboard",
    "port",
    "charger",
    "usb",
    "hdmi",
    "ram",
    "ssd",
    "bios",
    "driver",
    "linux",
    "ubuntu",
    "matlab",
    "cad",
    "solidworks",
    "voltage",
    "accuracy",
    "calibration",
    "probe",
    "warranty",
    "service center",
    "months",
    "weeks",
    "semester",
    "lab",
)

_AUDIT_DISCLAIMER = (
    "Heuristic advisory signal only (not a trained LightGBM/SHAP model and not definitive proof "
    "of review authenticity). Always weigh multiple independent sources."
)


def audit_review_text_heuristic(payload: ReviewAuthenticityAuditRequest) -> ReviewAuthenticityAuditDTO:
    """Deterministic, transparent heuristic audit of user-pasted review text."""
    text = f"{payload.title or ''} {payload.body}".strip()
    lowered = text.lower()
    words = re.findall(r"[a-zA-Z0-9]+", lowered)
    word_count = len(words)
    drivers: list[AuthenticityDriverDTO] = []

    if word_count < 8:
        drivers.append(
            AuthenticityDriverDTO(
                feature="review_length",
                impact="neutral",
                detail=f"Only {word_count} words provided; insufficient detail for an authenticity signal.",
            )
        )
        return ReviewAuthenticityAuditDTO(
            label="insufficient_evidence",
            confidence=Decimal("0.300"),
            model_version="heuristic-v1-transparent",
            drivers=drivers,
            disclaimer=_AUDIT_DISCLAIMER,
            assessed_at=datetime.now(UTC),
        )

    score = Decimal("0.500")

    specific_hits = [term for term in _SPECIFIC_TECHNICAL_TERMS if term in lowered]
    if specific_hits:
        boost = min(Decimal("0.220"), Decimal("0.045") * len(specific_hits))
        score += boost
        drivers.append(
            AuthenticityDriverDTO(
                feature="technical_specificity",
                impact="positive",
                detail=f"Mentions concrete usage/hardware attributes: {', '.join(specific_hits[:6])}.",
            )
        )

    hype_hits = [p for p in _HYPE_PHRASES if p in lowered]
    if hype_hits:
        penalty = min(Decimal("0.300"), Decimal("0.110") * len(hype_hits))
        score -= penalty
        drivers.append(
            AuthenticityDriverDTO(
                feature="generic_promotional_phrases",
                impact="negative",
                detail=f"Contains generic hype phrasing: {', '.join(hype_hits[:4])}.",
            )
        )

    # Balanced sentiment (both praise and caveat markers) correlates with genuine experience
    has_caveat = bool(re.search(r"\b(but|however|although|except|con|downside|issue|minor|weak)\b", lowered))
    if has_caveat:
        score += Decimal("0.100")
        drivers.append(
            AuthenticityDriverDTO(
                feature="balanced_tradeoff_language",
                impact="positive",
                detail="Includes nuance or tradeoff commentary alongside evaluation.",
            )
        )

    # Excessive exclamation marks or shouting uppercase ratio
    excl_count = text.count("!")
    if excl_count >= 4:
        score -= Decimal("0.120")
        drivers.append(
            AuthenticityDriverDTO(
                feature="excessive_exclamation",
                impact="negative",
                detail=f"Uses {excl_count} exclamation marks, common in promotional reviews.",
            )
        )

    alpha_chars = [c for c in text if c.isalpha()]
    if alpha_chars:
        upper_ratio = sum(1 for c in alpha_chars if c.isupper()) / len(alpha_chars)
        if upper_ratio > 0.35:
            score -= Decimal("0.100")
            drivers.append(
                AuthenticityDriverDTO(
                    feature="excessive_uppercase",
                    impact="negative",
                    detail=f"Uppercase ratio is {round(upper_ratio * 100)}%, suggesting shouting/spam style.",
                )
            )

    if payload.verified_purchase:
        score += Decimal("0.120")
        drivers.append(
            AuthenticityDriverDTO(
                feature="verified_purchase_flag",
                impact="positive",
                detail="Caller indicated a verified purchase context (self-reported unless platform-verified).",
            )
        )

    if word_count >= 35:
        score += Decimal("0.070")
        drivers.append(
            AuthenticityDriverDTO(
                feature="detail_depth",
                impact="positive",
                detail=f"Contains {word_count} words of descriptive context.",
            )
        )

    if payload.rating == 5 and hype_hits and not specific_hits:
        score -= Decimal("0.100")
        drivers.append(
            AuthenticityDriverDTO(
                feature="five_star_without_specifics",
                impact="negative",
                detail="5-star rating paired with generic praise and zero technical details.",
            )
        )

    score = max(Decimal("0.050"), min(Decimal("0.950"), score)).quantize(Decimal("0.001"))

    if score >= Decimal("0.620"):
        label = "likely_genuine"
        confidence = score
    elif score <= Decimal("0.380"):
        label = "suspicious"
        confidence = (Decimal("1.000") - score).quantize(Decimal("0.001"))
    else:
        label = "insufficient_evidence"
        confidence = Decimal("0.500")

    return ReviewAuthenticityAuditDTO(
        label=label,  # type: ignore[arg-type]
        confidence=confidence,
        model_version="heuristic-v1-transparent",
        drivers=drivers,
        disclaimer=_AUDIT_DISCLAIMER,
        assessed_at=datetime.now(UTC),
    )


async def get_variant_reviews_summary(
    db: AsyncSession,
    variant_id: uuid.UUID,
) -> VariantReviewsSummaryDTO:
    """Retrieve stored reviews, authenticity assessments, student experiences, and reliability stats."""
    variant = await db.get(ProductVariant, variant_id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found.")
    product = await db.get(Product, variant.product_id)

    review_rows = (
        await db.execute(
            select(Review, ReviewSource, ReviewAuthenticityAssessment)
            .join(ReviewSource, Review.source_id == ReviewSource.id)
            .outerjoin(
                ReviewAuthenticityAssessment,
                ReviewAuthenticityAssessment.review_id == Review.id,
            )
            .where(Review.variant_id == variant_id)
            .order_by(Review.reviewed_at.desc())
            .limit(50)
        )
    ).all()

    reviews = [
        ReviewItemDTO(
            id=r.id,
            source_type=src.source_type,
            base_trust_weight=src.base_trust_weight,
            rating=r.rating,
            title=r.title,
            body=r.body,
            verified_purchase=r.verified_purchase,
            reviewed_at=r.reviewed_at,
            assessment_label=assess.label if assess is not None else None,  # type: ignore[arg-type]
            assessment_confidence=assess.confidence if assess is not None else None,
            assessment_disclaimer=assess.disclaimer if assess is not None else None,
        )
        for r, src, assess in review_rows
    ]

    exp_rows = (
        (
            await db.execute(
                select(StudentExperience)
                .where(StudentExperience.variant_id == variant_id)
                .order_by(StudentExperience.created_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )

    endorsement_counts: dict[str, int] = {"recommended": 0, "conditional": 0, "avoid": 0}
    failure_count = 0
    total_months = 0
    experiences: list[StudentExperienceDTO] = []
    for e in exp_rows:
        endorsement_counts[e.endorsement_type] = endorsement_counts.get(e.endorsement_type, 0) + 1
        if e.failure_occurred:
            failure_count += 1
        total_months += e.months_owned
        experiences.append(
            StudentExperienceDTO(
                id=e.id,
                variant_id=e.variant_id,
                semester_used=e.semester_used,
                months_owned=e.months_owned,
                condition_now=e.condition_now,
                failure_occurred=e.failure_occurred,
                failure_component=e.failure_component,
                endorsement_type=e.endorsement_type,  # type: ignore[arg-type]
                pros=e.pros,
                cons=e.cons,
                created_at=e.created_at,
            )
        )

    avg_months = (
        (Decimal(total_months) / Decimal(len(exp_rows))).quantize(Decimal("0.1"))
        if exp_rows
        else None
    )

    brand_rel: BrandReliabilityDTO | None = None
    if product is not None and product.brand_id is not None:
        rel_row = (
            await db.execute(
                select(BrandReliabilityStat).where(
                    BrandReliabilityStat.brand_id == product.brand_id,
                    BrandReliabilityStat.category_id == product.category_id,
                )
            )
        ).scalar_one_or_none()
        if rel_row is not None:
            brand_rel = BrandReliabilityDTO(
                brand_id=rel_row.brand_id,
                category_id=rel_row.category_id,
                sample_size=rel_row.sample_size,
                reliability_band=rel_row.reliability_band,
                failure_rate_ci=dict(rel_row.failure_rate_ci or {}),
                updated_at=rel_row.updated_at,
            )

    return VariantReviewsSummaryDTO(
        variant_id=variant_id,
        review_count=len(reviews),
        student_experience_count=len(experiences),
        endorsement_counts=endorsement_counts,
        failure_reports_count=failure_count,
        average_months_owned=avg_months,
        reviews=reviews,
        student_experiences=experiences,
        brand_reliability=brand_rel,
        trust_notice=(
            "InsightEd never scrapes unauthorized reviews or fabricates student experiences. "
            "Counts reflect only verified submissions stored in the database."
        ),
    )


async def submit_student_experience(
    db: AsyncSession,
    *,
    variant_id: uuid.UUID,
    student_user: User,
    payload: StudentExperienceCreateRequest,
) -> StudentExperienceDTO:
    """Persist a verified student durability & endorsement report (sanitized plain text)."""
    variant = await db.get(ProductVariant, variant_id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found.")

    profile = (
        await db.execute(select(StudentProfile).where(StudentProfile.user_id == student_user.id))
    ).scalar_one_or_none()

    exp_kwargs: dict[str, Any] = {
        "variant_id": variant_id,
        "user_id": student_user.id,
        "branch_id": profile.branch_id if profile is not None else None,
        "semester_used": payload.semester_used,
        "months_owned": payload.months_owned,
        "condition_now": sanitize_text(payload.condition_now, max_len=64),
        "failure_occurred": payload.failure_occurred,
        "failure_component": (
            sanitize_text(payload.failure_component, max_len=160) if payload.failure_component else None
        ),
        "endorsement_type": payload.endorsement_type,
        "pros": sanitize_text(payload.pros, max_len=1000) if payload.pros else None,
        "cons": sanitize_text(payload.cons, max_len=1000) if payload.cons else None,
    }
    record = StudentExperience(**exp_kwargs)
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return StudentExperienceDTO(
        id=record.id,
        variant_id=record.variant_id,
        semester_used=record.semester_used,
        months_owned=record.months_owned,
        condition_now=record.condition_now,
        failure_occurred=record.failure_occurred,
        failure_component=record.failure_component,
        endorsement_type=record.endorsement_type,  # type: ignore[arg-type]
        pros=record.pros,
        cons=record.cons,
        created_at=record.created_at,
    )
