"""S4 Seller & Price Intelligence ORM models (#18-#20, #35, #52, #53, #56, #57, #58)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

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
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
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
        CheckConstraint(
            "reliability_score IS NULL OR (reliability_score >= 0 AND reliability_score <= 1)",
            name="reliability_range",
        ),
        CheckConstraint(
            "reliability_score IS NULL OR reliability_evidence_basis IS NOT NULL",
            name="reliability_requires_basis",
        ),
        Index("ix_sellers_type_domain", "seller_type", "domain"),
        # Migration 0006 adds functional unique index:
        # uq_sellers_norm_name_domain ON sellers (lower(name), coalesce(lower(domain), ''))
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    name: Mapped[str] = mapped_column(String(180), nullable=False)
    seller_type: Mapped[str] = mapped_column(String(32), nullable=False)
    domain: Mapped[str | None] = mapped_column(String(180))
    college_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("colleges.id", ondelete="SET NULL")
    )
    reliability_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    reliability_evidence_basis: Mapped[str | None] = mapped_column(String(120))
    reliability_verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    return_policy_days: Mapped[int | None] = mapped_column(Integer)


class Offer(Base):
    __tablename__ = "offers"
    __table_args__ = (
        UniqueConstraint(
            "variant_id", "seller_id", "offer_url_hash", "item_condition", name="uq_offers_unique_url_cond"
        ),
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
        CheckConstraint(
            "item_condition IN ('new','refurbished','used')",
            name="valid_item_condition",
        ),
        CheckConstraint("platform_fee >= 0", name="non_negative_platform_fee"),
        CheckConstraint("native_price IS NULL OR native_price >= 0", name="non_neg_native_price"),
        CheckConstraint("fx_rate_to_inr IS NULL OR fx_rate_to_inr > 0", name="pos_fx_rate"),
        CheckConstraint("stock_quantity IS NULL OR stock_quantity >= 0", name="non_neg_stock_qty"),
        CheckConstraint("tax_status IN ('included','excluded','unknown')", name="valid_tax_status"),
        Index(
            "ix_offers_variant_avail_state_price",
            "variant_id",
            "availability",
            "price_state",
            "current_price",
        ),
        Index(
            "ix_offers_variant_active_cond",
            "variant_id",
            "item_condition",
            "availability",
            postgresql_where=text("is_active = true"),
        ),
        Index(
            "ix_offers_sweep_active_expires",
            "expires_at",
            postgresql_where=text("is_active = true AND expires_at IS NOT NULL"),
        ),
        Index(
            "ix_offers_provider_config",
            "provider_config_id",
            postgresql_where=text("provider_config_id IS NOT NULL"),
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
    provider_config_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("provider_configs.id", ondelete="SET NULL"),
    )
    offer_url_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    seller_url: Mapped[str] = mapped_column(Text, nullable=False)
    current_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    mrp: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    shipping_charge: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    other_charges: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default="0.00")
    currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, server_default="INR")
    native_price: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    native_currency: Mapped[str | None] = mapped_column(CHAR(3))
    fx_rate_to_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    fx_source: Mapped[str | None] = mapped_column(String(64))
    fx_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    availability: Mapped[str] = mapped_column(String(32), nullable=False, server_default="unknown")
    stock_quantity: Mapped[int | None] = mapped_column(Integer)
    price_state: Mapped[str] = mapped_column(String(32), nullable=False)
    freshness_tier: Mapped[str] = mapped_column(String(32), nullable=False)
    confirmation_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_verified_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    item_condition: Mapped[str] = mapped_column(String(24), nullable=False, server_default="new")
    tax_included: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    tax_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="unknown")
    platform_fee: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default="0.00")
    delivery_note: Mapped[str | None] = mapped_column(String(255))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    anomaly_flagged: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    provider_offer_ref: Mapped[str | None] = mapped_column(String(255))
    normalization_version: Mapped[str] = mapped_column(String(32), nullable=False, server_default="v1")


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
        CheckConstraint(
            "item_condition IN ('new','refurbished','used')",
            name="valid_item_condition",
        ),
        CheckConstraint("mrp IS NULL OR mrp >= 0", name="non_negative_mrp"),
        CheckConstraint("other_charges >= 0", name="non_negative_other_charges"),
        CheckConstraint("record_kind IN ('observation','correction','retraction')", name="valid_record_kind"),
        CheckConstraint("native_amount IS NULL OR native_amount >= 0", name="non_neg_native_amount"),
        CheckConstraint("fx_rate_to_inr IS NULL OR fx_rate_to_inr > 0", name="pos_fx_rate"),
        CheckConstraint("tax_status IN ('included','excluded','unknown')", name="valid_tax_status"),
        CheckConstraint(
            "(record_kind = 'observation' AND supersedes_history_id IS NULL) "
            "OR (record_kind IN ('correction','retraction') AND supersedes_history_id IS NOT NULL)",
            name="correction_links_prior",
        ),
        Index("ix_price_history_observed_brin", "observed_at", postgresql_using="brin"),
        Index("ix_price_history_variant_observed", "variant_id", "observed_at"),
        Index(
            "uq_price_history_dedup",
            "variant_id",
            "seller_id",
            "observation_dedup_hash",
            unique=True,
            postgresql_where=text("observation_dedup_hash IS NOT NULL"),
        ),
        Index(
            "ix_price_history_variant_cond_observed",
            "variant_id",
            "item_condition",
            text("observed_at DESC"),
        ),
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
    item_condition: Mapped[str] = mapped_column(String(24), nullable=False, server_default="new")
    mrp: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    other_charges: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False, server_default="0.00")
    provider_response_ref: Mapped[str | None] = mapped_column(String(255))
    normalization_version: Mapped[str] = mapped_column(String(32), nullable=False, server_default="v1")
    observation_dedup_hash: Mapped[str | None] = mapped_column(CHAR(64))
    record_kind: Mapped[str] = mapped_column(String(16), nullable=False, server_default="observation")
    supersedes_history_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("price_history.id", ondelete="RESTRICT")
    )
    native_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    native_currency: Mapped[str | None] = mapped_column(CHAR(3))
    fx_rate_to_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    fx_observed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    tax_status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="unknown")


class Discount(Base):
    __tablename__ = "discounts"
    __table_args__ = (Index("ix_discounts_expires_verification", "expires_at", "requires_college_verification"),)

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
    requires_college_verification: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    region: Mapped[str] = mapped_column(String(16), nullable=False, server_default="IN")
    official_url: Mapped[str] = mapped_column(Text, nullable=False)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_verified_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ProviderConfig(Base):
    """Non-secret provider adapter registry (#52). Never store API keys or tokens here."""

    __tablename__ = "provider_configs"
    __table_args__ = (
        CheckConstraint(
            "provider_tier IN ('tier1_free','tier2_affiliate','tier3_paid')",
            name="ck_provider_configs_valid_tier",
        ),
        CheckConstraint(
            "circuit_state IN ('closed','open','half_open')",
            name="ck_provider_configs_valid_circuit_state",
        ),
        CheckConstraint("live_ttl_minutes >= 0", name="ck_provider_configs_non_neg_ttl"),
        CheckConstraint("rpm_limit IS NULL OR rpm_limit > 0", name="ck_provider_configs_pos_rpm"),
        CheckConstraint(
            "daily_quota_limit IS NULL OR daily_quota_limit > 0",
            name="ck_provider_configs_pos_daily_quota",
        ),
        CheckConstraint(
            "sync_interval_minutes IS NULL OR sync_interval_minutes > 0",
            name="ck_provider_configs_pos_sync_interval",
        ),
        Index(
            "ix_provider_configs_enabled",
            "is_enabled",
            postgresql_where=text("is_enabled = true"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    provider_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(120), nullable=False)
    provider_tier: Mapped[str] = mapped_column(String(24), nullable=False)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    requires_paid_approval: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    credentials_env_prefix: Mapped[str | None] = mapped_column(String(64))
    base_url: Mapped[str | None] = mapped_column(String(255))
    allowed_hosts: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    rpm_limit: Mapped[int | None] = mapped_column(Integer)
    daily_quota_limit: Mapped[int | None] = mapped_column(Integer)
    live_ttl_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="15")
    sync_interval_minutes: Mapped[int | None] = mapped_column(Integer)
    circuit_state: Mapped[str] = mapped_column(String(16), nullable=False, server_default="closed")
    circuit_opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error_code: Mapped[str | None] = mapped_column(String(64))
    updated_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ProviderSyncRun(Base):
    """Execution audit ledger for provider sync batches (#53)."""

    __tablename__ = "provider_sync_runs"
    __table_args__ = (
        CheckConstraint(
            "trigger_type IN ('scheduled','on_demand','admin_manual','import_csv')",
            name="ck_provider_sync_runs_valid_trigger",
        ),
        CheckConstraint(
            "status IN ('running','succeeded','partial','failed','rate_limited','circuit_open')",
            name="ck_provider_sync_runs_valid_status",
        ),
        CheckConstraint(
            "duration_ms IS NULL OR duration_ms >= 0",
            name="ck_provider_sync_runs_non_neg_duration",
        ),
        CheckConstraint(
            "requests_made >= 0 AND quota_consumed >= 0 AND items_fetched >= 0 "
            "AND items_exact_matched >= 0 AND items_quarantined >= 0 "
            "AND items_rejected >= 0 AND offers_updated >= 0 "
            "AND history_points_added >= 0 AND conflicts_logged >= 0",
            name="ck_provider_sync_runs_non_neg_counts",
        ),
        Index("ix_provider_sync_runs_provider_started", "provider_config_id", "started_at"),
        Index("ix_provider_sync_runs_status_started", "status", "started_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    provider_config_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("provider_configs.id", ondelete="CASCADE"),
        nullable=False,
    )
    trigger_type: Mapped[str] = mapped_column(String(24), nullable=False)
    triggered_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    requests_made: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    quota_consumed: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    items_fetched: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    items_exact_matched: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    items_quarantined: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    items_rejected: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    offers_updated: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    history_points_added: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    conflicts_logged: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    error_summary: Mapped[str | None] = mapped_column(String(500))
    celery_task_id: Mapped[str | None] = mapped_column(String(128))


class OfferConflictLog(Base):
    """Immutable conflict & anomaly log retaining multi-source disagreements (#56)."""

    __tablename__ = "offer_conflict_logs"
    __table_args__ = (
        CheckConstraint(
            "conflict_type IN ('price_disagreement','stock_disagreement','price_jump_anomaly',"
            "'currency_mismatch','spec_disagreement','identity_conflict')",
            name="ck_offer_conflict_logs_valid_type",
        ),
        CheckConstraint(
            "resolved_status IN ('auto_resolved','pending_review','confirmed','dismissed')",
            name="ck_offer_conflict_logs_valid_status",
        ),
        Index("ix_offer_conflict_logs_status_detected", "resolved_status", "detected_at"),
        Index("ix_offer_conflict_logs_variant_detected", "variant_id", "detected_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    variant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    offer_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("offers.id", ondelete="SET NULL")
    )
    conflict_type: Mapped[str] = mapped_column(String(32), nullable=False)
    source_a_provenance_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("source_provenance.id", ondelete="SET NULL")
    )
    source_b_provenance_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("source_provenance.id", ondelete="SET NULL")
    )
    value_a: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    value_b: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    delta_pct: Mapped[Decimal | None] = mapped_column(Numeric(8, 2))
    resolution_rule: Mapped[str] = mapped_column(String(64), nullable=False)
    resolved_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="pending_review")
    resolved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    detected_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class FxRateSnapshot(Base):
    """Auditable, dated FX conversion snapshot (#57). Never substitute live rates silently."""

    __tablename__ = "fx_rate_snapshots"
    __table_args__ = (
        UniqueConstraint(
            "base_currency",
            "quote_currency",
            "source_name",
            "observed_at",
            name="uq_fx_rate_snapshots_pair_source_ts",
        ),
        CheckConstraint("base_currency ~ '^[A-Z]{3}$'", name="valid_base_currency"),
        CheckConstraint("quote_currency ~ '^[A-Z]{3}$'", name="valid_quote_currency"),
        CheckConstraint("rate > 0", name="positive_rate"),
        CheckConstraint("expires_at >= observed_at", name="expiry_after_obs"),
        Index(
            "ix_fx_rate_snapshots_lookup",
            "base_currency",
            "quote_currency",
            text("observed_at DESC"),
            postgresql_where=text("is_verified = true"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    base_currency: Mapped[str] = mapped_column(CHAR(3), nullable=False)
    quote_currency: Mapped[str] = mapped_column(CHAR(3), nullable=False, server_default="INR")
    rate: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False)
    source_name: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str | None] = mapped_column(Text)
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class OfferConfirmation(Base):
    """Per-user deduplicated community offer confirmation ledger (#58, C-01)."""

    __tablename__ = "offer_confirmations"
    __table_args__ = (
        UniqueConstraint("offer_id", "user_id", name="uq_offer_confirmations_offer_user"),
        CheckConstraint("reported_price_inr > 0", name="pos_price"),
        Index("ix_offer_confirmations_user", "user_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    offer_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("offers.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    provenance_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("source_provenance.id", ondelete="RESTRICT"),
        nullable=False,
    )
    reported_price_inr: Mapped[Decimal] = mapped_column(Numeric(12, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
