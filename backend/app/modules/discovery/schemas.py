"""Pydantic v2 schemas for S3 Product Discovery, Spec Comparison, Identity & Quarantine (4A)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

SortOption = Literal["relevance", "title_asc", "title_desc", "newest"]
QuarantineAction = Literal["approve_merge", "create_new_variant", "reject"]
MappingStatusFilter = Literal["exact_match", "probable_match", "quarantined", "rejected", "insufficient_evidence"]


class CategoryDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    parent_id: uuid.UUID | None
    slug: str
    name: str
    spec_schema_json: dict[str, Any]
    product_count: int = 0


class BrandDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    slug: str | None
    official_url: str | None
    support_url: str | None


class SpecificationDTO(BaseModel):
    attr_key: str
    value_numeric: Decimal | None
    unit: str | None
    value_text: str | None
    value_bool: bool | None
    is_verified: bool
    source_type: str | None = None


class VariantDTO(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    product_id: uuid.UUID
    sku_fingerprint: str
    variant_label: str
    differentiators: dict[str, Any]
    mpn_or_isbn: str | None
    gtin: str | None
    model_number: str | None
    region_code: str
    generation_year: int | None = None
    identity_status: str = "verified"
    primary_image_url: str | None = None
    is_demo_seed: bool
    specifications: list[SpecificationDTO] = Field(default_factory=list)
    price_inr: Decimal | None = None
    price_provenance: dict[str, Any] | None = None
    secondary_price_reference: dict[str, Any] | None = None
    all_price_sources: list[dict[str, Any]] = Field(default_factory=list)


class ProductSearchCardDTO(BaseModel):
    id: uuid.UUID
    slug: str
    title: str
    family_slug: str | None = None
    family_name: str | None = None
    description: str | None
    category_slug: str
    category_name: str
    brand_name: str | None
    variant_count: int
    default_variant_id: uuid.UUID | None
    is_demo_seed: bool
    relevance_score: float | None = None


class ParsedFilterEchoDTO(BaseModel):
    raw_query: str
    search_text: str
    category_hint: str | None
    min_price_hint_inr: Decimal | None
    max_price_hint_inr: Decimal | None
    exam_allowed_hint: bool | None
    notes: list[str]


class ProductSearchResponseDTO(BaseModel):
    items: list[ProductSearchCardDTO]
    parsed_filters: ParsedFilterEchoDTO
    facets: dict[str, list[dict[str, Any]]]
    data_notices: list[str]


class ProductDetailDTO(BaseModel):
    id: uuid.UUID
    slug: str
    title: str
    family_slug: str | None = None
    family_name: str | None = None
    description: str | None
    is_active: bool
    is_demo_seed: bool
    created_at: datetime
    category: CategoryDTO
    brand: BrandDTO | None
    variants: list[VariantDTO]
    available_differentiators: dict[str, list[str]]
    data_notices: list[str]


class CompareSpecValueDTO(BaseModel):
    variant_id: uuid.UUID
    display_value: str
    is_verified: bool
    source_type: str | None


class CompareSpecRowDTO(BaseModel):
    attr_key: str
    label: str
    unit: str | None
    values: list[CompareSpecValueDTO]
    all_equal: bool


class CompareSpecsResponseDTO(BaseModel):
    variants: list[dict[str, Any]]
    attribute_rows: list[CompareSpecRowDTO]
    unverified_warnings: list[str]


class ResolveCandidateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_key: str = Field(min_length=2, max_length=64)
    seller_name: str = Field(min_length=2, max_length=180)
    seller_type: Literal["retailer", "distributor", "campus_store", "manufacturer", "peer"] = "distributor"
    seller_domain: str | None = Field(default=None, max_length=180)
    external_item_id: str = Field(min_length=1, max_length=160)
    external_url: str | None = Field(default=None, max_length=1000)
    raw_title: str = Field(min_length=2, max_length=500)
    brand_name: str | None = Field(default=None, max_length=160)
    category_slug: str | None = Field(default=None, max_length=120)
    mpn: str | None = Field(default=None, max_length=120)
    isbn: str | None = Field(default=None, max_length=32)
    gtin: str | None = Field(default=None, max_length=32)
    model_number: str | None = Field(default=None, max_length=120)
    region_code: str = Field(default="IN", max_length=16)
    differentiators: dict[str, Any] = Field(default_factory=dict)

    @field_validator("external_url")
    @classmethod
    def validate_url_scheme(cls, value: str | None) -> str | None:
        if value is None:
            return None
        stripped = value.strip()
        if not stripped:
            return None
        if not stripped.startswith(("https://", "http://")):
            raise ValueError("external_url must use https:// or http:// scheme.")
        return stripped


class SellerProductMappingDTO(BaseModel):
    id: uuid.UUID
    provider_config_id: uuid.UUID
    provider_key: str
    seller_id: uuid.UUID
    seller_name: str
    external_item_id: str
    external_url: str | None
    canonical_variant_id: uuid.UUID | None
    candidate_variant_id: uuid.UUID | None
    match_status: str
    match_confidence: Decimal | None
    match_signals: dict[str, Any]
    raw_title: str
    raw_identifiers: dict[str, Any]
    raw_payload_hash: str
    review_notes: str | None
    reviewed_by_id: uuid.UUID | None
    reviewed_at: datetime | None
    last_seen_at: datetime
    created_at: datetime
    updated_at: datetime


class ResolveCandidateResponseDTO(BaseModel):
    mapping: SellerProductMappingDTO
    classification: str
    idempotent_replay: bool
    conflict_logged: bool
    conflict_log_id: uuid.UUID | None = None


class ResolveQuarantineRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    action: QuarantineAction
    target_variant_id: uuid.UUID | None = None
    new_variant_label: str | None = Field(default=None, min_length=2, max_length=255)
    new_product_id: uuid.UUID | None = None
    force_override: bool = False
    review_notes: str | None = Field(default=None, max_length=1000)


class OfferConflictLogDTO(BaseModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    offer_id: uuid.UUID | None
    conflict_type: str
    source_a_provenance_id: uuid.UUID | None
    source_b_provenance_id: uuid.UUID | None
    value_a: dict[str, Any]
    value_b: dict[str, Any]
    delta_pct: Decimal | None
    resolution_rule: str
    resolved_status: str
    resolved_by_id: uuid.UUID | None
    resolved_at: datetime | None
    detected_at: datetime


class ResolveConflictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    resolved_status: Literal["confirmed", "dismissed"]
    resolution_note: str | None = Field(default=None, max_length=500)
    clear_offer_anomaly: bool = False


class DataQualitySummaryDTO(BaseModel):
    measured_at: datetime
    measurement_basis: str
    products_total: int
    products_demo_seed: int
    products_open_world: int
    variants_total: int
    variants_demo_seed: int
    variants_open_world: int
    variants_with_model_number: int
    variants_with_mpn_or_isbn: int
    variants_with_gtin: int
    specifications_total: int
    specifications_verified: int
    specifications_conflicted: int
    mappings_by_status: dict[str, int]
    conflicts_by_status: dict[str, int]
    conflicts_pending_by_type: dict[str, int]
    active_offers_total: int
    active_offers_anomaly_flagged: int
    active_offers_by_price_state: dict[str, int]
    reviews_total: int
    review_assessments_by_label: dict[str, int]
    student_experiences_total: int
