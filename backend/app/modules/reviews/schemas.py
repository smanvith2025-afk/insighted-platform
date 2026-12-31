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
    source_url: str | None = Field(default=None, max_length=2000)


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
    is_commercialized: bool = False
    commercialized_category: Literal[
        "sponsored", "affiliate", "incentivized", "promotional_spam", "genuine"
    ] = "genuine"
    commercialized_signals: list[str] = Field(default_factory=list)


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
    config_match_level: str = "exact_configuration"
    source_url: str | None = None
    reviewed_at: datetime
    assessment_label: AuthenticityLabelLiteral | None = None
    assessment_confidence: Decimal | None = None
    assessment_disclaimer: str | None = None
    shap_drivers: list[dict[str, Any]] = Field(default_factory=list)
    is_commercialized: bool = False
    commercialized_category: str = "genuine"
    commercialized_signals: list[str] = Field(default_factory=list)


class ProfessionalReviewDTO(BaseModel):
    id: uuid.UUID
    publication: str
    author: str | None = None
    headline: str
    summary: str | None = None
    review_url: str
    score_value: Decimal | None = None
    score_scale: Decimal | None = None
    pros: list[str] = Field(default_factory=list)
    cons: list[str] = Field(default_factory=list)
    config_match_level: str = "exact_configuration"
    published_at: datetime | None = None


class BenchmarkDTO(BaseModel):
    id: uuid.UUID
    category: str
    metric_name: str
    value_numeric: Decimal | None = None
    value_text: str | None = None
    unit: str | None = None
    test_methodology: str | None = None
    is_independently_measured: bool = True
    source_name: str
    source_url: str
    measured_at: datetime | None = None


class TopicSentimentDTO(BaseModel):
    topic: str
    positive_count: int
    negative_count: int
    mixed_count: int
    recurring_praise: list[str] = Field(default_factory=list)
    recurring_complaints: list[str] = Field(default_factory=list)
    sample_excerpts: list[dict[str, Any]] = Field(default_factory=list)
    config_match_level: str = "exact_configuration"


class BrandReliabilityDTO(BaseModel):
    brand_id: uuid.UUID
    category_id: uuid.UUID
    sample_size: int
    reliability_band: str
    failure_rate_ci: dict[str, Any]
    updated_at: datetime


class VariantReviewsSummaryDTO(BaseModel):
    variant_id: uuid.UUID
    research_status: Literal["researched", "not_yet_researched"] = "not_yet_researched"
    coverage_state: Literal[
        "extracted_exact", "extracted_family_only", "no_reviews_found", "unresolved_identity"
    ] = "no_reviews_found"
    review_count: int
    total_reviews_collected: int = 0
    deduplicated_review_count: int = 0
    exact_config_review_count: int = 0
    family_level_review_count: int = 0
    category_counts: dict[str, int] = Field(default_factory=dict)
    match_level_counts: dict[str, int] = Field(default_factory=dict)
    source_names: list[str] = Field(default_factory=list)
    recurring_strengths: list[str] = Field(default_factory=list)
    recurring_complaints: list[str] = Field(default_factory=list)
    conflicting_findings: list[dict[str, Any]] = Field(default_factory=list)
    student_experience_count: int
    endorsement_counts: dict[str, int]
    authenticity_distribution: dict[str, int]
    source_coverage: dict[str, int]
    failure_reports_count: int
    common_failure_components: dict[str, int]
    average_months_owned: Decimal | None
    reviews: list[ReviewItemDTO]
    professional_reviews: list[ProfessionalReviewDTO] = Field(default_factory=list)
    benchmarks: list[BenchmarkDTO] = Field(default_factory=list)
    topic_sentiments: list[TopicSentimentDTO] = Field(default_factory=list)
    student_experiences: list[StudentExperienceDTO]
    brand_reliability: BrandReliabilityDTO | None = None
    trust_notice: str
    genuine_only_enforced: bool = True
    commercialized_filtered_count: int = 0
    suspicious_filtered_count: int = 0
    filtered_review_reasons: list[str] = Field(default_factory=list)
