"""S10 Pydantic v2 schemas for EMI Calculator, Semester Budgets & Shopping Planner (Phase 4C-D)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

EmiModeLiteral = Literal["zero_interest", "standard_reducing_balance"]
PlannerBucketLiteral = Literal["priced", "unpriced", "unlinked_to_catalog", "owned_excluded"]
WatchlistSortLiteral = Literal["created_at_desc", "delta_asc"]


class EmiMonthRowDTO(BaseModel):
    month: int
    opening_balance_inr: Decimal
    payment_inr: Decimal
    principal_inr: Decimal
    interest_inr: Decimal
    closing_balance_inr: Decimal


class EmiCalculationResponseDTO(BaseModel):
    emi_mode: EmiModeLiteral
    item_price_inr: Decimal
    down_payment_inr: Decimal
    financed_principal_inr: Decimal
    annual_rate_pct: Decimal
    tenure_months: int
    monthly_emi_inr: Decimal
    total_interest_inr: Decimal
    processing_fee_inr: Decimal
    fee_gst_pct: Decimal
    fee_gst_inr: Decimal
    total_fees_with_gst_inr: Decimal
    total_payable_inr: Decimal
    effective_cost_vs_cash_inr: Decimal
    effective_annualized_cost_pct: Decimal
    schedule_preview: list[EmiMonthRowDTO]
    disclaimer: str


class SemesterBudgetUpsertRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    total_cap_inr: Decimal = Field(ge=0, le=Decimal("9999999999.99"))
    category_allocations: dict[str, Decimal] = Field(default_factory=dict)


class SemesterBudgetDTO(BaseModel):
    id: uuid.UUID
    semester_number: int
    total_cap_inr: Decimal
    currency: str = "INR"
    category_allocations: dict[str, Decimal] = Field(default_factory=dict)


class PlannerItemDTO(BaseModel):
    checklist_item_id: uuid.UUID
    academic_resource_id: uuid.UUID
    course_id: uuid.UUID
    subject_code: str
    subject_title: str
    title: str
    resource_category: str
    requirement_level: str
    checklist_status: str
    bucket: PlannerBucketLiteral
    product_id: uuid.UUID | None = None
    selected_variant_id: uuid.UUID | None = None
    selected_offer_id: uuid.UUID | None = None
    seller_name: str | None = None
    comparable_total_inr: Decimal | None = None
    base_known_cost_inr: Decimal | None = None
    shipping_unknown: bool | None = None
    tax_status: str | None = None
    price_state: str | None = None
    freshness_tier: str | None = None
    note: str | None = None


class ShoppingPlanResponseDTO(BaseModel):
    semester_number: int
    budget_cap_inr: Decimal | None = None
    total_confirmed_tac_inr: Decimal
    total_unconfirmed_shipping_base_inr: Decimal
    remaining_budget_inr: Decimal | None = None
    over_budget: bool
    items_priced: list[PlannerItemDTO]
    items_unpriced: list[PlannerItemDTO]
    items_unlinked_to_catalog: list[PlannerItemDTO]
    items_owned_excluded: int
    warnings: list[str]


class WatchlistCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_id: uuid.UUID
    target_budget_inr: Decimal | None = None
    notes: str | None = Field(default=None, max_length=300)


class WatchlistUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_budget_inr: Decimal | None = None
    notes: str | None = Field(default=None, max_length=300)


class WatchlistItemDTO(BaseModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    product_id: uuid.UUID
    product_title: str
    variant_label: str
    product_is_active: bool
    target_budget_inr: Decimal | None = None
    notes: str | None = None
    best_offer_id: uuid.UUID | None = None
    seller_name: str | None = None
    comparable_total_inr: Decimal | None = None
    base_known_cost_inr: Decimal | None = None
    shipping_unknown: bool | None = None
    tax_status: str | None = None
    price_state: str | None = None
    freshness_tier: str | None = None
    source_type: str | None = None
    last_verified_at: datetime | None = None
    target_delta_inr: Decimal | None = None
    created_at: datetime
    updated_at: datetime
