"""S5 Pydantic v2 DTO schemas for Review Intelligence, ML Authenticity & TreeSHAP."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

EndorsementLiteral = Literal["recommended", "conditional", "avoid"]
AuthenticityLabelLiteral = Literal["likely_genuine", "suspicious", "insufficient_evidence"]


class AuthenticityDriverDTO(BaseModel):
    feature: str
    impact: Literal["positive", "negative", "neutral"]
    detail: str
    shap_value: float | None = None


class ReviewAuthenticityAuditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=300)
    body: str = Field(min_length=1, max_length=5000)
    rating: int | None = Field(default=None, ge=1, le=5)
    verified_purchase: bool = False


class ReviewAuthenticityAuditDTO(BaseModel):
    label: AuthenticityLabelLiteral
    confidence: Decimal
    suspicious_probability: float | None = None
    model_version: str
    explanation_method: Literal["treeshap", "heuristic"] = "heuristic"
    drivers: list[AuthenticityDriverDTO]
    unavailable_signals: list[str] = Field(default_factory=list)
    disclaimer: str
    assessed_at: datetime


class StudentExperienceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    months_owned: int = Field(ge=0, le=120)
    condition_now: str = Field(min_length=2, max_length=64)
    failure_occurred: bool = False
    failure_component: str | None = Field(default=None, max_length=160)
    endorsement_type: EndorsementLiteral
    semester_used: int | None = Field(default=None, ge=1, le=10)
    pros: str | None = Field(default=None, max_length=1000)
    cons: str | None = Field(default=None, max_length=1000)


class StudentExperienceDTO(BaseModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    semester_used: int | None
    months_owned: int
    condition_now: str
    failure_occurred: bool
    failure_component: str | None
    endorsement_type: EndorsementLiteral
    pros: str | None
    cons: str | None
    created_at: datetime


class ReviewItemDTO(BaseModel):
    id: uuid.UUID
    source_type: str
    base_trust_weight: Decimal
    rating: int
    title: str | None
    body: str
    verified_purchase: bool
    reviewed_at: datetime
    assessment_label: AuthenticityLabelLiteral | None = None
    assessment_confidence: Decimal | None = None
    assessment_disclaimer: str | None = None


class BrandReliabilityDTO(BaseModel):
    brand_id: uuid.UUID
    category_id: uuid.UUID
    sample_size: int
    reliability_band: str
    failure_rate_ci: dict[str, Any]
    updated_at: datetime


class VariantReviewsSummaryDTO(BaseModel):
    variant_id: uuid.UUID
    review_count: int
    student_experience_count: int
    endorsement_counts: dict[str, int]
    authenticity_distribution: dict[str, int]
    source_coverage: dict[str, int]
    failure_reports_count: int
    common_failure_components: dict[str, int]
    average_months_owned: Decimal | None
    reviews: list[ReviewItemDTO]
    student_experiences: list[StudentExperienceDTO]
    brand_reliability: BrandReliabilityDTO | None = None
    trust_notice: str
