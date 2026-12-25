"""Pydantic v2 DTOs for Phase 8 Student Ecosystem (Marketplace, Rentals, Labs, Group Purchases)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# Module A — Student Marketplace
# ---------------------------------------------------------------------------

ListingType = Literal["sale_used", "exchange", "share", "rental"]
ConditionGrade = Literal["A", "B", "C", "D"]
WarrantyStatus = Literal["active", "expired", "none", "unknown"]
ListingStatus = Literal["available", "active", "reserved", "sold", "deactivated", "removed"]
ModerationStatus = Literal["pending_review", "approved", "flagged", "removed"]
ReportReason = Literal[
    "prohibited_item",
    "fraud_or_scam",
    "counterfeit",
    "misrepresented_condition",
    "duplicate_spam",
    "harassment",
    "other",
]


class ListingCreateRequest(BaseModel):
    title: str = Field(min_length=4, max_length=220)
    description: str | None = Field(default=None, max_length=3000)
    category_id: uuid.UUID
    college_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    listing_type: Literal["sale_used", "exchange", "share"] = "sale_used"
    condition_grade: ConditionGrade
    condition_checklist: dict[str, Any] = Field(default_factory=dict)
    price_inr: Decimal = Field(ge=Decimal("0"), le=Decimal("9999999.99"))
    desired_trade_category: str | None = Field(default=None, max_length=120)
    brand_name: str | None = Field(default=None, max_length=120)
    model_number: str | None = Field(default=None, max_length=120)
    defects_notes: str | None = Field(default=None, max_length=1500)
    purchase_date: date | None = None
    warranty_status: WarrantyStatus = "unknown"
    warranty_evidence_note: str | None = Field(default=None, max_length=300)
    coarse_location: str | None = Field(default=None, max_length=160)


class ListingUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=4, max_length=220)
    description: str | None = Field(default=None, max_length=3000)
    condition_grade: ConditionGrade | None = None
    price_inr: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("9999999.99"))
    defects_notes: str | None = Field(default=None, max_length=1500)
    warranty_status: WarrantyStatus | None = None
    warranty_evidence_note: str | None = Field(default=None, max_length=300)
    coarse_location: str | None = Field(default=None, max_length=160)
    status: Literal["available", "active", "reserved", "sold", "deactivated"] | None = None


class MarketplaceListingDTO(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    listing_type: str
    condition_grade: str
    condition_checklist: dict[str, Any]
    price_inr: Decimal
    price_source_label: str = "student_listed"
    desired_trade_category: str | None
    brand_name: str | None
    model_number: str | None
    defects_notes: str | None
    purchase_date: date | None
    warranty_status: str
    warranty_evidence_note: str | None
    coarse_location: str | None
    image_urls: list[str]
    status: str
    moderation_status: str
    suspicion_flags: list[str]
    college_id: uuid.UUID
    college_name: str | None = None
    category_id: uuid.UUID
    category_name: str | None = None
    variant_id: uuid.UUID | None
    product_slug: str | None = None
    product_title: str | None = None
    retail_price_inr: Decimal | None = None
    retail_price_state: str = "unavailable"
    seller_user_id: uuid.UUID
    seller_display_name: str
    seller_verification_status: str
    is_saved: bool = False
    is_owner: bool = False
    created_at: datetime
    updated_at: datetime
    custodial_notice: str


class InquiryCreateRequest(BaseModel):
    message: str = Field(min_length=4, max_length=1200)


class InquiryDTO(BaseModel):
    id: uuid.UUID
    listing_id: uuid.UUID
    listing_title: str
    sender_display_name: str
    recipient_display_name: str
    is_sender: bool
    message: str
    status: str
    created_at: datetime


class ReportCreateRequest(BaseModel):
    reason_code: ReportReason
    details: str | None = Field(default=None, max_length=1200)


class ReportDTO(BaseModel):
    id: uuid.UUID
    listing_id: uuid.UUID
    listing_title: str
    listing_moderation_status: str
    reason_code: str
    details: str | None
    status: str
    resolution_note: str | None
    created_at: datetime
    resolved_at: datetime | None


class ModerationDecisionRequest(BaseModel):
    action: Literal["approve", "flag", "remove"]
    resolution_note: str | None = Field(default=None, max_length=800)


# ---------------------------------------------------------------------------
# Module B — Equipment Rentals
# ---------------------------------------------------------------------------

RateBasis = Literal["hourly", "daily", "weekly", "semester"]
RentalBookingStatus = Literal[
    "requested",
    "approved",
    "rejected",
    "active",
    "return_requested",
    "returned",
    "cancelled",
    "disputed",
]


class RentalCreateRequest(BaseModel):
    title: str = Field(min_length=4, max_length=220)
    description: str | None = Field(default=None, max_length=3000)
    category_id: uuid.UUID
    college_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    condition_grade: ConditionGrade = "B"
    brand_name: str | None = Field(default=None, max_length=120)
    model_number: str | None = Field(default=None, max_length=120)
    coarse_location: str | None = Field(default=None, max_length=160)
    hourly_rate_inr: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("999999.99"))
    daily_rate_inr: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("999999.99"))
    weekly_rate_inr: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("999999.99"))
    semester_rate_inr: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("999999.99"))
    deposit_inr: Decimal = Field(default=Decimal("0"), ge=Decimal("0"), le=Decimal("999999.99"))
    available_from: date
    available_until: date
    terms_text: str | None = Field(default=None, max_length=2000)
    cancellation_hours_notice: int = Field(default=24, ge=0, le=168)


class RentalDTO(BaseModel):
    id: uuid.UUID
    listing_id: uuid.UUID
    title: str
    description: str | None
    condition_grade: str
    brand_name: str | None
    model_number: str | None
    coarse_location: str | None
    college_id: uuid.UUID
    college_name: str | None = None
    category_id: uuid.UUID
    category_name: str | None = None
    variant_id: uuid.UUID | None
    product_slug: str | None = None
    retail_price_inr: Decimal | None = None
    retail_price_state: str = "unavailable"
    hourly_rate_inr: Decimal | None
    daily_rate_inr: Decimal | None
    weekly_rate_inr: Decimal | None
    semester_rate_inr: Decimal | None
    deposit_inr: Decimal
    available_from: date
    available_until: date
    terms_text: str | None
    cancellation_hours_notice: int
    is_available: bool
    owner_user_id: uuid.UUID
    owner_display_name: str
    owner_verification_status: str
    is_owner: bool = False
    custodial_notice: str


class RentalUpdateRequest(BaseModel):
    is_available: bool | None = None
    daily_rate_inr: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("999999.99"))
    weekly_rate_inr: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("999999.99"))
    terms_text: str | None = Field(default=None, max_length=2000)


class RentalBookingCreateRequest(BaseModel):
    start_at: datetime
    end_at: datetime
    rate_basis: RateBasis


class RentalBookingTransitionRequest(BaseModel):
    target_status: Literal[
        "approved",
        "rejected",
        "active",
        "return_requested",
        "returned",
        "cancelled",
        "disputed",
    ]
    note: str | None = Field(default=None, max_length=1000)


class RentalBookingDTO(BaseModel):
    id: uuid.UUID
    rental_id: uuid.UUID
    listing_id: uuid.UUID
    listing_title: str
    renter_display_name: str
    owner_display_name: str
    is_renter: bool
    is_owner: bool
    start_at: datetime
    end_at: datetime
    rate_basis: str
    quoted_total_inr: Decimal
    deposit_inr: Decimal
    status: str
    pickup_condition_note: str | None
    return_condition_note: str | None
    dispute_reason: str | None
    cancelled_reason: str | None
    created_at: datetime
    custodial_notice: str


# ---------------------------------------------------------------------------
# Module C — Laboratory Equipment Directory & Booking
# ---------------------------------------------------------------------------

OperatingCondition = Literal["operational", "limited", "maintenance", "out_of_service"]
MaintenanceStatus = Literal["clear", "scheduled", "in_maintenance"]


class LabEquipmentCreateRequest(BaseModel):
    college_id: uuid.UUID
    variant_id: uuid.UUID | None = None
    name: str = Field(min_length=3, max_length=180)
    category: str = Field(default="instrument", max_length=80)
    asset_type: str = Field(min_length=2, max_length=80)
    manufacturer: str | None = Field(default=None, max_length=120)
    model_number: str | None = Field(default=None, max_length=120)
    specifications_json: dict[str, Any] = Field(default_factory=dict)
    location: str | None = Field(default=None, max_length=160)
    operating_condition: OperatingCondition = "operational"
    maintenance_status: MaintenanceStatus = "clear"
    usage_requirements: str | None = Field(default=None, max_length=1500)
    safety_prerequisites: list[str] = Field(default_factory=list)
    booking_restrictions: str | None = Field(default=None, max_length=1000)
    max_weekly_hours_per_student: int = Field(default=4, ge=1, le=40)
    requires_approval: bool = True
    is_active: bool = True


class LabEquipmentUpdateRequest(BaseModel):
    operating_condition: OperatingCondition | None = None
    maintenance_status: MaintenanceStatus | None = None
    location: str | None = Field(default=None, max_length=160)
    usage_requirements: str | None = Field(default=None, max_length=1500)
    safety_prerequisites: list[str] | None = None
    booking_restrictions: str | None = Field(default=None, max_length=1000)
    max_weekly_hours_per_student: int | None = Field(default=None, ge=1, le=40)
    requires_approval: bool | None = None
    is_active: bool | None = None


class LabEquipmentDTO(BaseModel):
    id: uuid.UUID
    college_id: uuid.UUID
    college_name: str | None = None
    variant_id: uuid.UUID | None
    product_slug: str | None = None
    name: str
    category: str
    asset_type: str
    manufacturer: str | None
    model_number: str | None
    specifications_json: dict[str, Any]
    location: str | None
    operating_condition: str
    maintenance_status: str
    usage_requirements: str | None
    safety_prerequisites: list[str]
    booking_restrictions: str | None
    max_weekly_hours_per_student: int
    requires_approval: bool
    is_active: bool


class LabBookingCreateRequest(BaseModel):
    start_at: datetime
    end_at: datetime
    purpose: str = Field(min_length=5, max_length=1000)
    safety_acknowledged: bool = False


class LabMaintenanceBlockRequest(BaseModel):
    start_at: datetime
    end_at: datetime
    reason: str = Field(min_length=3, max_length=500)


class LabBookingDecisionRequest(BaseModel):
    decision: Literal["approve", "reject", "complete"]
    staff_notes: str | None = Field(default=None, max_length=800)


class LabBookingDTO(BaseModel):
    id: uuid.UUID
    lab_asset_id: uuid.UUID
    lab_asset_name: str
    college_id: uuid.UUID
    requester_display_name: str
    start_at: datetime
    end_at: datetime
    purpose: str | None
    safety_acknowledged: bool
    safety_acknowledged_at: datetime | None
    staff_notes: str | None
    is_maintenance_block: bool
    status: str
    created_at: datetime


# ---------------------------------------------------------------------------
# Module D — Student Group Purchases
# ---------------------------------------------------------------------------

GroupStatus = Literal[
    "recruiting",
    "open",
    "target_reached",
    "quote_requested",
    "quote_received",
    "cancelled",
    "completed",
]


class BomGroupItemInput(BaseModel):
    variant_id: uuid.UUID | None = None
    title: str = Field(min_length=2, max_length=220)
    model_number: str | None = Field(default=None, max_length=120)
    quantity: int = Field(default=1, ge=1, le=500)
    unit_price_inr: Decimal | None = Field(default=None, ge=Decimal("0"))
    slot_role: str | None = Field(default=None, max_length=80)
    auto_added_accessory: bool = False


class GroupBuyCreateRequest(BaseModel):
    college_id: uuid.UUID
    title: str = Field(min_length=4, max_length=220)
    description: str | None = Field(default=None, max_length=2000)
    variant_id: uuid.UUID | None = None
    bom_items: list[BomGroupItemInput] = Field(default_factory=list)
    moq: int = Field(ge=2, le=500)
    max_participants: int = Field(ge=2, le=500)
    estimated_unit_price_inr: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("9999999.99")
    )
    max_contribution_inr: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("9999999.99")
    )
    deadline_at: datetime
    creator_quantity: int = Field(default=1, ge=1, le=50)
    auto_join_creator: bool = True


class GroupJoinRequest(BaseModel):
    quantity: int = Field(default=1, ge=1, le=50)
    max_budget_inr: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("9999999.99"))


class GroupTransitionRequest(BaseModel):
    target_status: Literal["quote_requested", "quote_received", "cancelled", "completed"]
    confirmed_quote_price_inr: Decimal | None = Field(
        default=None, ge=Decimal("0"), le=Decimal("9999999.99")
    )
    quote_seller_name: str | None = Field(default=None, max_length=180)
    quote_provenance_note: str | None = Field(default=None, max_length=1000)


class GroupBuyDTO(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None
    college_id: uuid.UUID
    college_name: str | None = None
    variant_id: uuid.UUID | None
    product_slug: str | None = None
    product_title: str | None = None
    model_number: str | None = None
    retail_price_inr: Decimal | None = None
    retail_price_state: str = "unavailable"
    bom_items: list[dict[str, Any]]
    moq: int
    max_participants: int
    participant_count: int
    total_pledged_quantity: int
    progress_pct: float
    estimated_unit_price_inr: Decimal | None
    confirmed_quote_price_inr: Decimal | None
    price_confirmed: bool
    quote_seller_name: str | None
    quote_provenance_note: str | None
    max_contribution_inr: Decimal | None
    invite_code: str | None
    deadline_at: datetime
    status: str
    is_creator: bool = False
    is_member: bool = False
    my_pledge_quantity: int | None = None
    custodial_notice: str
