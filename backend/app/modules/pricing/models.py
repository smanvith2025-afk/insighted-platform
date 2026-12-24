"""S4 Seller & Price Intelligence ORM models (#18 sellers, #19 offers, #20 price_history, #35 discounts)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    CHAR,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.ids import new_uuid7


class Seller(Base):
    __tablename__ = "sellers"
    __table_args__ = (
        CheckConstraint(
            "seller_type IN ('retailer','distributor','campus_store','manufacturer','peer')",
            name="valid_seller_type",
        ),
        Index("ix_sellers_type_domain", "seller_type", "domain"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    seller_type: Mapped[str] = mapped_column(String(32), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(180))
    college_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("colleges.id", ondelete="SET NULL")
    )
    reliability_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    return_policy_days: Mapped[int | None] = mapped_column(Integer)


class Offer(Base):
    __tablename__ = "offers"
    __table_args__ = (
        UniqueConstraint("variant_id", "seller_id", "offer_url_hash", name="uq_offers_unique_url"),
        CheckConstraint("current_price >= 0", name="non_negative_price"),
        CheckConstraint(
            "price_state IN ('live','cached','community_verified','unavailable')",
            name="valid_price_state",
        ),
        CheckConstraint(
            "freshness_tier IN ('live_lt_15m','recent_24h','aging_7d','stale_gt_7d','unavailable')",
            name="valid_freshness_tier",
        ),
        CheckConstraint(
            "availability IN ('in_stock','limited_stock','out_of_stock','pre_order','discontinued','unknown')",
            name="valid_availability",
        ),
        Index(
            "ix_offers_variant_avail_state_price",
            "variant_id",
            "availability",
            "price_state",
            "current_price",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    variant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    seller_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False
    )
    provenance_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("source_provenance.id", ondelete="RESTRICT"),
        nullable=False,
    )
    offer_url_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    seller_url: Mapped[str] = mapped_column(Text, nullable=False)
    current_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    mrp: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    shipping_charge: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    other_charges: Mapped[Decimal] = mapped_column(
        Numeric(12, 2), nullable=False, server_default="0.00"
    )
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, server_default="INR")
    availability: Mapped[str] = mapped_column(String(32), nullable=False, server_default="unknown")
    price_state: Mapped[str] = mapped_column(String(32), nullable=False)
    freshness_tier: Mapped[str] = mapped_column(String(32), nullable=False)
    confirmation_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class PriceHistory(Base):
    """Append-only immutable price observation ledger."""

    __tablename__ = "price_history"
    __table_args__ = (
        CheckConstraint("amount >= 0", name="non_negative_amount"),
        CheckConstraint(
            "price_state IN ('live','cached','community_verified','unavailable')",
            name="valid_price_state",
        ),
        CheckConstraint(
            "freshness_tier IN ('live_lt_15m','recent_24h','aging_7d','stale_gt_7d','unavailable')",
            name="valid_freshness_tier",
        ),
        Index("ix_price_history_observed_brin", "observed_at", postgresql_using="brin"),
        Index("ix_price_history_variant_observed", "variant_id", "observed_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    variant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    seller_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False
    )
    provenance_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("source_provenance.id", ondelete="RESTRICT"),
        nullable=False,
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    shipping_charge: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, server_default="INR")
    availability: Mapped[str] = mapped_column(String(32), nullable=False, server_default="unknown")
    price_state: Mapped[str] = mapped_column(String(32), nullable=False)
    freshness_tier: Mapped[str] = mapped_column(String(32), nullable=False)
    product_url: Mapped[str] = mapped_column(Text, nullable=False)
    observed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Discount(Base):
    __tablename__ = "discounts"
    __table_args__ = (
        Index("ix_discounts_expires_verification", "expires_at", "requires_college_verification"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    brand_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="SET NULL")
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="SET NULL")
    )
    provenance_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("source_provenance.id", ondelete="RESTRICT"),
        nullable=False,
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    discount_type: Mapped[str] = mapped_column(String(64), nullable=False)
    value_text: Mapped[str] = mapped_column(String(160), nullable=False)
    requires_college_verification: Mapped[bool] = mapped_column(
        Boolean, nullable=False, server_default="false"
    )
    region: Mapped[str] = mapped_column(String(16), nullable=False, server_default="IN")
    official_url: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
