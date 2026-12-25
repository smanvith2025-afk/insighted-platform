"""S11 Student Marketplace & Ecosystem ORM models (#36-#41, #63-#66)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import DATERANGE, JSONB, TSTZRANGE, ExcludeConstraint
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.ids import new_uuid7


class MarketplaceListing(Base):
    __tablename__ = "marketplace_listings"
    __table_args__ = (
        CheckConstraint(
            "listing_type IN ('sale_used','exchange','share','rental','subscription_box_preview')",
            name="valid_listing_type",
        ),
        CheckConstraint("condition_grade IN ('A','B','C','D')", name="valid_condition_grade"),
        CheckConstraint(
            "warranty_status IN ('active','expired','none','unknown')",
            name="ck_listings_valid_warranty_status",
        ),
        CheckConstraint(
            "moderation_status IN ('pending_review','approved','flagged','removed')",
            name="ck_listings_valid_moderation_status",
        ),
        CheckConstraint(
            "status IN ('available','active','reserved','sold','deactivated','removed')",
            name="ck_listings_valid_status",
        ),
        Index("ix_listings_college_type_status", "college_id", "listing_type", "status"),
        Index("ix_listings_category_price", "category_id", "price_inr"),
        Index("ix_listings_dedup_hash", "dedup_hash"),
        Index("ix_listings_moderation_status", "moderation_status"),
        Index("ix_listings_variant_id", "variant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    seller_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    college_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="SET NULL")
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_categories.id", ondelete="RESTRICT"),
        nullable=False,
    )
    listing_type: Mapped[str] = mapped_column(String(32), nullable=False)
    condition_grade: Mapped[str] = mapped_column(CHAR(1), nullable=False)
    condition_checklist: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    price_inr: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    desired_trade_category: Mapped[str | None] = mapped_column(String(120))
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    model_number: Mapped[str | None] = mapped_column(String(120))
    brand_name: Mapped[str | None] = mapped_column(String(120))
    defects_notes: Mapped[str | None] = mapped_column(Text)
    purchase_date: Mapped[date | None] = mapped_column(Date)
    warranty_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="unknown")
    warranty_evidence_note: Mapped[str | None] = mapped_column(String(300))
    coarse_location: Mapped[str | None] = mapped_column(String(160))
    image_keys: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    moderation_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="approved"
    )
    suspicion_flags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    dedup_hash: Mapped[str | None] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="active")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class MarketplaceSavedListing(Base):
    __tablename__ = "marketplace_saved_listings"
    __table_args__ = (
        UniqueConstraint("user_id", "listing_id", name="uq_saved_listing_user_item"),
        Index("ix_saved_listings_user", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    listing_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("marketplace_listings.id", ondelete="CASCADE"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MarketplaceInquiry(Base):
    __tablename__ = "marketplace_inquiries"
    __table_args__ = (
        CheckConstraint("status IN ('open','replied','closed')", name="ck_inquiries_valid_status"),
        Index("ix_inquiries_listing", "listing_id", "created_at"),
        Index("ix_inquiries_recipient", "recipient_user_id"),
        Index("ix_inquiries_sender", "sender_user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    listing_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("marketplace_listings.id", ondelete="CASCADE"),
        nullable=False,
    )
    sender_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    recipient_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="open")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MarketplaceReport(Base):
    __tablename__ = "marketplace_reports"
    __table_args__ = (
        CheckConstraint(
            "reason_code IN ('prohibited_item','fraud_or_scam','counterfeit','misrepresented_condition',"
            "'duplicate_spam','harassment','other')",
            name="ck_reports_valid_reason",
        ),
        CheckConstraint(
            "status IN ('open','reviewed_action_taken','dismissed')",
            name="ck_reports_valid_status",
        ),
        Index("ix_reports_status_created", "status", "created_at"),
        Index("ix_reports_listing", "listing_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    listing_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("marketplace_listings.id", ondelete="CASCADE"),
        nullable=False,
    )
    reporter_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    reason_code: Mapped[str] = mapped_column(String(48), nullable=False)
    details: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="open")
    resolved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    resolution_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Rental(Base):
    __tablename__ = "rentals"
    __table_args__ = (
        Index("ix_rentals_available_range", "available_range", postgresql_using="gist"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    listing_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("marketplace_listings.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    hourly_rate_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    daily_rate_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    weekly_rate_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    semester_rate_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    deposit_inr: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    available_range: Mapped[Any] = mapped_column(DATERANGE, nullable=False)
    terms_text: Mapped[str | None] = mapped_column(Text)
    cancellation_hours_notice: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="24"
    )
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class RentalBooking(Base):
    __tablename__ = "rental_bookings"
    __table_args__ = (
        CheckConstraint(
            "rate_basis IN ('hourly','daily','weekly','semester')",
            name="ck_rental_bookings_valid_rate_basis",
        ),
        CheckConstraint(
            "status IN ('requested','approved','rejected','active','return_requested',"
            "'returned','cancelled','disputed')",
            name="ck_rental_bookings_valid_status",
        ),
        CheckConstraint(
            "quoted_total_inr >= 0 AND deposit_inr >= 0",
            name="ck_rental_bookings_non_negative_amounts",
        ),
        ExcludeConstraint(
            ("rental_id", "="),
            ("slot_range", "&&"),
            where="status IN ('requested','approved','active','return_requested')",
            using="gist",
            name="ex_rental_bookings_no_overlap",
        ),
        Index("ix_rental_bookings_renter", "renter_user_id", "status"),
        Index("ix_rental_bookings_owner", "owner_user_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    rental_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("rentals.id", ondelete="CASCADE"), nullable=False
    )
    listing_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("marketplace_listings.id", ondelete="CASCADE"),
        nullable=False,
    )
    renter_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    owner_user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    slot_range: Mapped[Any] = mapped_column(TSTZRANGE, nullable=False)
    rate_basis: Mapped[str] = mapped_column(String(16), nullable=False)
    quoted_total_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    deposit_inr: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="requested")
    pickup_condition_note: Mapped[str | None] = mapped_column(Text)
    return_condition_note: Mapped[str | None] = mapped_column(Text)
    dispute_reason: Mapped[str | None] = mapped_column(Text)
    cancelled_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class GroupBuy(Base):
    __tablename__ = "group_buys"
    __table_args__ = (
        CheckConstraint("moq > 0", name="positive_moq"),
        CheckConstraint("max_participants >= moq", name="valid_max_participants"),
        CheckConstraint(
            "status IN ('recruiting','open','target_reached','quote_requested',"
            "'quote_received','cancelled','completed')",
            name="ck_group_buys_valid_status",
        ),
        Index("ix_group_buys_college_status_deadline", "college_id", "status", "deadline_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="RESTRICT"),
        nullable=True,
    )
    college_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False
    )
    creator_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(
        String(220), nullable=False, server_default="Student Group Purchase"
    )
    description: Mapped[str | None] = mapped_column(Text)
    bom_items_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    moq: Mapped[int] = mapped_column(Integer, nullable=False)
    max_participants: Mapped[int] = mapped_column(Integer, nullable=False)
    tier_price_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    estimated_unit_price_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    confirmed_quote_price_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    quote_seller_name: Mapped[str | None] = mapped_column(String(180))
    quote_provenance_note: Mapped[str | None] = mapped_column(Text)
    max_contribution_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    invite_code: Mapped[str | None] = mapped_column(String(32), unique=True)
    price_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    deadline_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="recruiting")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class GroupBuyPledge(Base):
    __tablename__ = "group_buy_pledges"
    __table_args__ = (
        UniqueConstraint("group_buy_id", "user_id", name="uq_group_buy_pledges_member"),
        CheckConstraint("quantity >= 1", name="ck_group_buy_pledges_positive_qty"),
        CheckConstraint("status IN ('active','withdrawn')", name="ck_group_buy_pledges_valid_status"),
        Index("ix_group_buy_pledges_buy", "group_buy_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    group_buy_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("group_buys.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False, server_default="1")
    max_budget_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="active")
    pledged_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class LabAsset(Base):
    __tablename__ = "lab_assets"
    __table_args__ = (
        CheckConstraint(
            "operating_condition IN ('operational','limited','maintenance','out_of_service')",
            name="ck_lab_assets_valid_operating_condition",
        ),
        CheckConstraint(
            "maintenance_status IN ('clear','scheduled','in_maintenance')",
            name="ck_lab_assets_valid_maintenance_status",
        ),
        Index("ix_lab_assets_college_active", "college_id", "is_active"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    college_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="SET NULL")
    )
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    category: Mapped[str] = mapped_column(String(80), nullable=False, server_default="instrument")
    asset_type: Mapped[str] = mapped_column(String(80), nullable=False)
    manufacturer: Mapped[str | None] = mapped_column(String(120))
    model_number: Mapped[str | None] = mapped_column(String(120))
    specifications_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    location: Mapped[str | None] = mapped_column(String(160))
    operating_condition: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="operational"
    )
    maintenance_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="clear"
    )
    usage_requirements: Mapped[str | None] = mapped_column(Text)
    safety_prerequisites: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    booking_restrictions: Mapped[str | None] = mapped_column(Text)
    max_weekly_hours_per_student: Mapped[int] = mapped_column(
        SmallInteger, nullable=False, server_default="4"
    )
    requires_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )


class EquipmentBooking(Base):
    __tablename__ = "equipment_bookings"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending','approved','rejected','cancelled','completed')",
            name="valid_status",
        ),
        ExcludeConstraint(
            ("lab_asset_id", "="),
            ("slot_range", "&&"),
            where="status IN ('pending','approved')",
            using="gist",
            name="ex_equipment_bookings_no_overlap",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    college_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False
    )
    lab_asset_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("lab_assets.id", ondelete="CASCADE"), nullable=False
    )
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    slot_range: Mapped[Any] = mapped_column(TSTZRANGE, nullable=False)
    purpose: Mapped[str | None] = mapped_column(Text)
    safety_acknowledged: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    safety_acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    staff_notes: Mapped[str | None] = mapped_column(Text)
    is_maintenance_block: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="pending")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
