"""S4 Pydantic v2 DTO schemas for Phase 4B provider management & Phase 4C-A offers/FX."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ProviderTierLiteral = Literal["tier1_free", "tier2_affiliate", "tier3_paid"]
SyncStatusLiteral = Literal["running", "succeeded", "partial", "failed", "rate_limited", "circuit_open"]
IdentifierTypeLiteral = Literal["mpn", "isbn", "sku", "part_number"]
TaxStatusLiteral = Literal["included", "excluded", "unknown"]
ItemConditionLiteral = Literal["new", "refurbished", "used"]
OfferConditionFilterLiteral = Literal["new", "refurbished", "used", "all"]
OfferSortLiteral = Literal["tac_asc", "base_price_asc", "reliability_desc", "freshness_desc"]
CommunityAvailabilityLiteral = Literal["in_stock", "limited_stock", "out_of_stock"]


class IdentifierLookupItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id_type: IdentifierTypeLiteral
    value: str = Field(min_length=1, max_length=120)


class ProviderConfigAdminDTO(BaseModel):
    id: uuid.UUID
    provider_key: str
    display_name: str
    provider_tier: str
    source_type: str
    is_enabled: bool
    requires_paid_approval: bool
    credentials_env_prefix: str | None
    credentials_configured: bool
    base_url: str | None
    allowed_hosts: list[str]
    rpm_limit: int | None
    rpm_used: int = 0
    daily_quota_limit: int | None
    daily_quota_cap: int | None = None
    daily_quota_used: int = 0
    live_ttl_minutes: int
    sync_interval_minutes: int | None
    circuit_state: str
    circuit_opened_at: datetime | None
    last_success_at: datetime | None
    last_error_at: datetime | None
    last_error_code: str | None
    updated_at: datetime


class ProviderConfigUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_enabled: bool | None = None
    rpm_limit: int | None = Field(default=None, ge=1, le=10000)
    daily_quota_limit: int | None = Field(default=None, ge=1, le=1000000)
    live_ttl_minutes: int | None = Field(default=None, ge=0, le=10080)
    sync_interval_minutes: int | None = Field(default=None, ge=15, le=43200)
    reset_circuit_breaker: bool = False
    paid_approval_confirmed: bool = False


class TriggerSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, min_length=1, max_length=200)
    identifiers: list[IdentifierLookupItem] = Field(default_factory=list, max_length=50)
    max_pages: int = Field(default=1, ge=1, le=5)
    page_size: int = Field(default=20, ge=1, le=50)


class SyncTriggerResponseDTO(BaseModel):
    sync_run_id: uuid.UUID
    provider_key: str
    celery_task_id: str | None
    status: str


class ProviderSyncRunDTO(BaseModel):
    id: uuid.UUID
    provider_key: str
    trigger_type: str
    triggered_by_id: uuid.UUID | None
    status: str
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int | None
    requests_made: int
    quota_consumed: int
    items_fetched: int
    items_exact_matched: int
    items_quarantined: int
    items_rejected: int
    offers_updated: int
    history_points_added: int
    conflicts_logged: int
    error_summary: str | None
    celery_task_id: str | None


class PartnerRowErrorDTO(BaseModel):
    row_number: int
    field: str
    message: str


class PartnerImportResponseDTO(BaseModel):
    dry_run: bool
    sync_run_id: uuid.UUID | None
    rows_total: int
    rows_exact_matched: int
    rows_quarantined: int
    rows_replayed: int
    rows_rejected: int
    validation_errors: list[PartnerRowErrorDTO]


# ---------------------------------------------------------------------------
# Phase 4C-A: Offers, Community Reports & FX Snapshots
# ---------------------------------------------------------------------------


class OfferSellerDTO(BaseModel):
    id: uuid.UUID
    name: str
    seller_type: str
    domain: str | None
    reliability_score: Decimal | None
    reliability_evidence_basis: str | None
    return_policy_days: int | None


class OfferFxSnapshotDTO(BaseModel):
    rate: Decimal
    source_name: str
    observed_at: datetime
    disclaimer: str = "Converted using dated verified FX snapshot; actual settlement rate may differ."


class OfferDTO(BaseModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    seller: OfferSellerDTO
    current_price_inr: Decimal
    native_price: Decimal | None
    native_currency: str | None
    fx_snapshot: OfferFxSnapshotDTO | None
    mrp_inr: Decimal | None
    discount_amount_inr: Decimal | None
    discount_pct: Decimal | None
    shipping_charge_inr: Decimal | None
    shipping_unknown: bool
    platform_fee_inr: Decimal
    other_charges_inr: Decimal
    tax_status: TaxStatusLiteral
    base_known_cost_inr: Decimal
    comparable_total_inr: Decimal | None
    item_condition: ItemConditionLiteral
    availability: str
    stock_quantity: int | None
    price_state: str
    freshness_tier: str
    anomaly_flagged: bool
    source_type: str
    seller_url: str
    confirmation_count: int
    last_verified_at: datetime
    expires_at: datetime | None


class CommunityOfferReportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_id: uuid.UUID
    seller_name: str = Field(min_length=2, max_length=180)
    seller_url: str = Field(min_length=8, max_length=2048)
    observed_price_inr: Decimal = Field(gt=0, le=Decimal("10000000.00"))
    mrp_inr: Decimal | None = Field(default=None, gt=0, le=Decimal("10000000.00"))
    shipping_charge_inr: Decimal | None = Field(default=None, ge=0, le=Decimal("100000.00"))
    tax_status: TaxStatusLiteral = "unknown"
    item_condition: ItemConditionLiteral = "new"
    availability: CommunityAvailabilityLiteral = "in_stock"
    note: str | None = Field(default=None, max_length=240)


class CommunityOfferReportResponseDTO(BaseModel):
    offer_id: uuid.UUID
    price_state: Literal["community_verified"] = "community_verified"
    confirmation_count: int
    anomaly_flagged: bool
    conflict_log_id: uuid.UUID | None


class FxRateSnapshotCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    base_currency: str = Field(min_length=3, max_length=3)
    quote_currency: str = Field(default="INR", min_length=3, max_length=3)
    rate: Decimal = Field(gt=0, le=Decimal("999999.999999"))
    source_name: str = Field(min_length=2, max_length=64)
    source_url: str | None = Field(default=None, max_length=2048)
    observed_at: datetime
    expires_at: datetime
    is_verified: bool = False


class FxRateSnapshotDTO(BaseModel):
    id: uuid.UUID
    base_currency: str
    quote_currency: str
    rate: Decimal
    source_name: str
    source_url: str | None
    observed_at: datetime
    expires_at: datetime
    is_verified: bool
    created_by_id: uuid.UUID | None
    created_at: datetime


# ---------------------------------------------------------------------------
# Phase 4C-B: Deterministic Four-Winner Comparison & Ranking
# ---------------------------------------------------------------------------

WinnerCategoryLiteral = Literal["cheapest", "best_value", "most_reliable", "within_budget"]


class WinnerExplanationDTO(BaseModel):
    winner_category: WinnerCategoryLiteral
    offer_id: uuid.UUID
    seller_id: uuid.UUID
    seller_name: str
    comparable_total_inr: Decimal | None
    base_known_cost_inr: Decimal
    tax_status: TaxStatusLiteral
    shipping_unknown: bool
    evidence_used: list[str]
    included_criteria: list[str]
    missing_criteria: list[str]
    evidence_coverage_pct: int
    effective_weights: dict[str, Decimal]
    component_scores: dict[str, Decimal]
    best_value_score: Decimal | None = None
    score_int: int | None
    reliability_score: Decimal | None
    reliability_evidence_basis: str | None
    budget_cap_inr: Decimal | None = None
    budget_headroom_inr: Decimal | None = None
    tie_broken: bool = False
    tie_break_criterion: str | None = None
    limitations: list[str] = Field(default_factory=list)
    summary: str


class ComparisonWinnerDTO(BaseModel):
    offer: OfferDTO
    best_value_score: Decimal | None = None
    score_int: int | None = None
    evidence_coverage_pct: int
    effective_weights: dict[str, Decimal] = Field(default_factory=dict)
    component_scores: dict[str, Decimal] = Field(default_factory=dict)
    included_criteria: list[str] = Field(default_factory=list)
    missing_criteria: list[str] = Field(default_factory=list)
    ineligible_reason: str | None = None
    explanation: WinnerExplanationDTO


class ComparisonWinnersDTO(BaseModel):
    cheapest: ComparisonWinnerDTO | None = None
    best_value: ComparisonWinnerDTO | None = None
    most_reliable: ComparisonWinnerDTO | None = None
    within_budget: ComparisonWinnerDTO | None = None


class ComparisonResponseDTO(BaseModel):
    variant_id: uuid.UUID
    winners: ComparisonWinnersDTO
    lowest_base_price_unconfirmed_shipping: OfferDTO | None = None
    ineligible_reasons: dict[str, str] = Field(default_factory=dict)
    active_new_offers: list[OfferDTO] = Field(default_factory=list)
    refurbished_and_used: list[OfferDTO] = Field(default_factory=list)
    stale_offers: list[OfferDTO] = Field(default_factory=list)
    excluded_anomaly_offers: list[OfferDTO] = Field(default_factory=list)
    weights_used: dict[str, Decimal]
    notices: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Phase 4C-C: Immutable Price History, Corrections, Retractions & Trends
# ---------------------------------------------------------------------------

HistoryRangeLiteral = Literal["30d", "90d", "180d", "all"]
HistoryRecordKindLiteral = Literal["observation", "correction", "retraction"]
HistoryEffectiveStatusLiteral = Literal["active", "corrected", "retracted", "retraction"]
TrendDirectionLiteral = Literal["falling", "rising", "stable"]


class PricePointDTO(BaseModel):
    id: uuid.UUID
    observed_at: datetime
    record_kind: HistoryRecordKindLiteral
    effective_status: HistoryEffectiveStatusLiteral
    supersedes_history_id: uuid.UUID | None = None
    superseded_by_id: uuid.UUID | None = None
    amount_inr: Decimal
    mrp_inr: Decimal | None = None
    native_amount: Decimal | None = None
    native_currency: str | None = None
    fx_rate_to_inr: Decimal | None = None
    fx_observed_at: datetime | None = None
    shipping_charge_inr: Decimal | None = None
    other_charges_inr: Decimal
    tax_status: TaxStatusLiteral
    availability: str
    price_state: str
    freshness_tier: str
    source_type: str
    seller_id: uuid.UUID
    provenance_id: uuid.UUID
    normalization_version: str
    gap_after: bool = False


class PriceHistorySummaryDTO(BaseModel):
    observation_count: int
    distinct_days: int
    first_observed_at: datetime | None = None
    last_observed_at: datetime | None = None
    min_observed_inr: Decimal | None = None
    max_observed_inr: Decimal | None = None
    median_observed_inr: Decimal | None = None
    trend_direction: TrendDirectionLiteral | None = None
    price_percentile: int | None = None
    insufficient_data_reason: str | None = None


class PriceHistoryResponseDTO(BaseModel):
    variant_id: uuid.UUID
    range: HistoryRangeLiteral
    condition: ItemConditionLiteral
    series: list[PricePointDTO]
    summary: PriceHistorySummaryDTO
    has_sufficient_data: bool
    downsampled: bool
    gap_notice: str | None = None
    notices: list[str] = Field(default_factory=list)


class PriceHistoryCorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    amount_inr: Decimal = Field(ge=0, le=Decimal("9999999999.99"))
    reason: str = Field(min_length=3, max_length=500)
    shipping_charge_inr: Decimal | None = Field(default=None, ge=0, le=Decimal("9999999999.99"))
    other_charges_inr: Decimal | None = Field(default=None, ge=0, le=Decimal("9999999999.99"))
    mrp_inr: Decimal | None = Field(default=None, ge=0, le=Decimal("9999999999.99"))
    tax_status: TaxStatusLiteral | None = None
    availability: str | None = Field(default=None, min_length=1, max_length=32)
    observed_at: datetime | None = None
    native_amount: Decimal | None = Field(default=None, ge=0, le=Decimal("9999999999.99"))
    native_currency: str | None = Field(default=None, min_length=3, max_length=3)
    fx_rate_to_inr: Decimal | None = Field(default=None, gt=0, le=Decimal("999999.999999"))
    fx_observed_at: datetime | None = None
    clear_fx: bool = False


class PriceHistoryRetractionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=500)
