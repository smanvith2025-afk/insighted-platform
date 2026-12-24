"""Phase 4C additive schema: fx_rate_snapshots & pricing intelligence columns (56 -> 57 tables).

Revision ID: 20261224_0005
Revises: 20261224_0004
Create Date: 2026-12-24 21:55:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261224_0005"
down_revision: str | None = "20261224_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. New Table #57: fx_rate_snapshots
    # ------------------------------------------------------------------
    op.create_table(
        "fx_rate_snapshots",
        sa.Column("id", _UUID, primary_key=True, nullable=False),
        sa.Column("base_currency", sa.CHAR(3), nullable=False),
        sa.Column("quote_currency", sa.CHAR(3), nullable=False, server_default=sa.text("'INR'")),
        sa.Column("rate", sa.Numeric(12, 6), nullable=False),
        sa.Column("source_name", sa.String(64), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_by_id",
            _UUID,
            sa.ForeignKey("users.id", name="fk_fx_rate_snapshots_created_by_id_users", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "base_currency",
            "quote_currency",
            "source_name",
            "observed_at",
            name="uq_fx_rate_snapshots_pair_source_ts",
        ),
        sa.CheckConstraint("base_currency ~ '^[A-Z]{3}$'", name="ck_fx_rate_snapshots_valid_base_currency"),
        sa.CheckConstraint("quote_currency ~ '^[A-Z]{3}$'", name="ck_fx_rate_snapshots_valid_quote_currency"),
        sa.CheckConstraint("rate > 0", name="ck_fx_rate_snapshots_positive_rate"),
        sa.CheckConstraint("expires_at >= observed_at", name="ck_fx_rate_snapshots_expiry_after_obs"),
    )
    op.create_index(
        "ix_fx_rate_snapshots_lookup",
        "fx_rate_snapshots",
        ["base_currency", "quote_currency", sa.text("observed_at DESC")],
        postgresql_where=sa.text("is_verified = true"),
    )

    # ------------------------------------------------------------------
    # 2. sellers: evidence basis for reliability_score (no invented scores)
    # ------------------------------------------------------------------
    op.add_column("sellers", sa.Column("reliability_evidence_basis", sa.String(120), nullable=True))
    op.add_column("sellers", sa.Column("reliability_verified_at", sa.DateTime(timezone=True), nullable=True))
    op.create_check_constraint(
        "ck_sellers_reliability_range",
        "sellers",
        "reliability_score IS NULL OR (reliability_score >= 0 AND reliability_score <= 1)",
    )
    op.create_check_constraint(
        "ck_sellers_reliability_requires_basis",
        "sellers",
        "reliability_score IS NULL OR reliability_evidence_basis IS NOT NULL",
    )

    # ------------------------------------------------------------------
    # 3. offers: FX provenance, 3-state tax_status, stock qty, anomaly flag,
    #    direct provider FK, widen unique key to include item_condition
    # ------------------------------------------------------------------
    op.add_column("offers", sa.Column("provider_config_id", _UUID, nullable=True))
    op.create_foreign_key(
        "fk_offers_provider_config_id_provider_configs",
        "offers",
        "provider_configs",
        ["provider_config_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column("offers", sa.Column("native_price", sa.Numeric(12, 2), nullable=True))
    op.add_column("offers", sa.Column("native_currency", sa.CHAR(3), nullable=True))
    op.add_column("offers", sa.Column("fx_rate_to_inr", sa.Numeric(12, 6), nullable=True))
    op.add_column("offers", sa.Column("fx_source", sa.String(64), nullable=True))
    op.add_column("offers", sa.Column("fx_observed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("offers", sa.Column("stock_quantity", sa.Integer(), nullable=True))
    op.add_column(
        "offers",
        sa.Column("tax_status", sa.String(16), nullable=False, server_default=sa.text("'unknown'")),
    )
    op.add_column(
        "offers",
        sa.Column("anomaly_flagged", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_check_constraint(
        "ck_offers_non_neg_native_price",
        "offers",
        "native_price IS NULL OR native_price >= 0",
    )
    op.create_check_constraint(
        "ck_offers_pos_fx_rate",
        "offers",
        "fx_rate_to_inr IS NULL OR fx_rate_to_inr > 0",
    )
    op.create_check_constraint(
        "ck_offers_non_neg_stock_qty",
        "offers",
        "stock_quantity IS NULL OR stock_quantity >= 0",
    )
    op.create_check_constraint(
        "ck_offers_valid_tax_status",
        "offers",
        "tax_status IN ('included','excluded','unknown')",
    )

    op.drop_constraint("uq_offers_unique_url", "offers", type_="unique")
    op.create_unique_constraint(
        "uq_offers_unique_url_cond",
        "offers",
        ["variant_id", "seller_id", "offer_url_hash", "item_condition"],
    )

    op.create_index(
        "ix_offers_sweep_active_expires",
        "offers",
        ["expires_at"],
        postgresql_where=sa.text("is_active = true AND expires_at IS NOT NULL"),
    )
    op.create_index(
        "ix_offers_provider_config",
        "offers",
        ["provider_config_id"],
        postgresql_where=sa.text("provider_config_id IS NOT NULL"),
    )

    # ------------------------------------------------------------------
    # 4. price_history: DB-enforced dedup hash, correction/retraction lineage,
    #    FX metadata & 3-state tax_status
    # ------------------------------------------------------------------
    op.add_column("price_history", sa.Column("observation_dedup_hash", sa.CHAR(64), nullable=True))
    op.add_column(
        "price_history",
        sa.Column("record_kind", sa.String(16), nullable=False, server_default=sa.text("'observation'")),
    )
    op.add_column("price_history", sa.Column("supersedes_history_id", _UUID, nullable=True))
    op.create_foreign_key(
        "fk_price_history_supersedes_history_id_price_history",
        "price_history",
        "price_history",
        ["supersedes_history_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.add_column("price_history", sa.Column("native_amount", sa.Numeric(12, 2), nullable=True))
    op.add_column("price_history", sa.Column("native_currency", sa.CHAR(3), nullable=True))
    op.add_column("price_history", sa.Column("fx_rate_to_inr", sa.Numeric(12, 6), nullable=True))
    op.add_column("price_history", sa.Column("fx_observed_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "price_history",
        sa.Column("tax_status", sa.String(16), nullable=False, server_default=sa.text("'unknown'")),
    )
    op.create_check_constraint(
        "ck_price_history_valid_record_kind",
        "price_history",
        "record_kind IN ('observation','correction','retraction')",
    )
    op.create_check_constraint(
        "ck_price_history_non_neg_native_amount",
        "price_history",
        "native_amount IS NULL OR native_amount >= 0",
    )
    op.create_check_constraint(
        "ck_price_history_pos_fx_rate",
        "price_history",
        "fx_rate_to_inr IS NULL OR fx_rate_to_inr > 0",
    )
    op.create_check_constraint(
        "ck_price_history_valid_tax_status",
        "price_history",
        "tax_status IN ('included','excluded','unknown')",
    )
    op.create_check_constraint(
        "ck_price_history_correction_links_prior",
        "price_history",
        "(record_kind = 'observation' AND supersedes_history_id IS NULL) "
        "OR (record_kind IN ('correction','retraction') AND supersedes_history_id IS NOT NULL)",
    )
    op.create_index(
        "uq_price_history_dedup",
        "price_history",
        ["variant_id", "seller_id", "observation_dedup_hash"],
        unique=True,
        postgresql_where=sa.text("observation_dedup_hash IS NOT NULL"),
    )
    op.create_index(
        "ix_price_history_variant_cond_observed",
        "price_history",
        ["variant_id", "item_condition", sa.text("observed_at DESC")],
    )

    # ------------------------------------------------------------------
    # 5. price_alerts: complete contract columns, checks & indexes
    # ------------------------------------------------------------------
    op.add_column("price_alerts", sa.Column("baseline_price_inr", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "price_alerts",
        sa.Column("item_condition", sa.String(24), nullable=False, server_default=sa.text("'new'")),
    )
    op.add_column(
        "price_alerts",
        sa.Column("channel_in_app", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "price_alerts",
        sa.Column("channel_email", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "price_alerts",
        sa.Column("trigger_count", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.add_column("price_alerts", sa.Column("last_triggered_price_inr", sa.Numeric(12, 2), nullable=True))
    op.add_column("price_alerts", sa.Column("last_triggered_offer_id", _UUID, nullable=True))
    op.create_foreign_key(
        "fk_price_alerts_last_triggered_offer_id_offers",
        "price_alerts",
        "offers",
        ["last_triggered_offer_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.add_column(
        "price_alerts",
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.add_column(
        "price_alerts",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
    )
    op.create_check_constraint(
        "ck_price_alerts_pos_baseline",
        "price_alerts",
        "baseline_price_inr IS NULL OR baseline_price_inr > 0",
    )
    op.create_check_constraint(
        "ck_price_alerts_valid_item_condition",
        "price_alerts",
        "item_condition IN ('new','refurbished','used')",
    )
    op.create_check_constraint(
        "ck_price_alerts_non_neg_trigger_count",
        "price_alerts",
        "trigger_count >= 0",
    )
    op.create_check_constraint(
        "ck_price_alerts_non_neg_last_price",
        "price_alerts",
        "last_triggered_price_inr IS NULL OR last_triggered_price_inr >= 0",
    )
    op.create_check_constraint(
        "ck_price_alerts_has_threshold",
        "price_alerts",
        "target_price_inr IS NOT NULL OR drop_pct_threshold IS NOT NULL",
    )
    op.create_check_constraint(
        "ck_price_alerts_valid_cooldown",
        "price_alerts",
        "cooldown_hours BETWEEN 6 AND 168",
    )
    op.create_check_constraint(
        "ck_price_alerts_valid_drop_pct",
        "price_alerts",
        "drop_pct_threshold IS NULL OR (drop_pct_threshold >= 1 AND drop_pct_threshold <= 90)",
    )
    op.create_index("ix_price_alerts_user_active", "price_alerts", ["user_id", "is_active"])
    op.create_index(
        "ix_price_alerts_eval_due",
        "price_alerts",
        ["is_active", "last_triggered_at"],
        postgresql_where=sa.text("is_active = true"),
    )


def downgrade() -> None:
    # 5. price_alerts
    op.drop_index("ix_price_alerts_eval_due", table_name="price_alerts")
    op.drop_index("ix_price_alerts_user_active", table_name="price_alerts")
    op.drop_constraint("ck_price_alerts_valid_drop_pct", "price_alerts", type_="check")
    op.drop_constraint("ck_price_alerts_valid_cooldown", "price_alerts", type_="check")
    op.drop_constraint("ck_price_alerts_has_threshold", "price_alerts", type_="check")
    op.drop_constraint("ck_price_alerts_non_neg_last_price", "price_alerts", type_="check")
    op.drop_constraint("ck_price_alerts_non_neg_trigger_count", "price_alerts", type_="check")
    op.drop_constraint("ck_price_alerts_valid_item_condition", "price_alerts", type_="check")
    op.drop_constraint("ck_price_alerts_pos_baseline", "price_alerts", type_="check")
    op.drop_constraint("fk_price_alerts_last_triggered_offer_id_offers", "price_alerts", type_="foreignkey")
    for col in (
        "updated_at",
        "created_at",
        "last_triggered_offer_id",
        "last_triggered_price_inr",
        "trigger_count",
        "channel_email",
        "channel_in_app",
        "item_condition",
        "baseline_price_inr",
    ):
        op.drop_column("price_alerts", col)

    # 4. price_history
    op.drop_index("ix_price_history_variant_cond_observed", table_name="price_history")
    op.drop_index("uq_price_history_dedup", table_name="price_history")
    op.drop_constraint("ck_price_history_correction_links_prior", "price_history", type_="check")
    op.drop_constraint("ck_price_history_valid_tax_status", "price_history", type_="check")
    op.drop_constraint("ck_price_history_pos_fx_rate", "price_history", type_="check")
    op.drop_constraint("ck_price_history_non_neg_native_amount", "price_history", type_="check")
    op.drop_constraint("ck_price_history_valid_record_kind", "price_history", type_="check")
    op.drop_constraint(
        "fk_price_history_supersedes_history_id_price_history", "price_history", type_="foreignkey"
    )
    for col in (
        "tax_status",
        "fx_observed_at",
        "fx_rate_to_inr",
        "native_currency",
        "native_amount",
        "supersedes_history_id",
        "record_kind",
        "observation_dedup_hash",
    ):
        op.drop_column("price_history", col)

    # 3. offers
    op.drop_index("ix_offers_provider_config", table_name="offers")
    op.drop_index("ix_offers_sweep_active_expires", table_name="offers")
    op.drop_constraint("uq_offers_unique_url_cond", "offers", type_="unique")
    op.create_unique_constraint(
        "uq_offers_unique_url",
        "offers",
        ["variant_id", "seller_id", "offer_url_hash"],
    )
    op.drop_constraint("ck_offers_valid_tax_status", "offers", type_="check")
    op.drop_constraint("ck_offers_non_neg_stock_qty", "offers", type_="check")
    op.drop_constraint("ck_offers_pos_fx_rate", "offers", type_="check")
    op.drop_constraint("ck_offers_non_neg_native_price", "offers", type_="check")
    op.drop_constraint("fk_offers_provider_config_id_provider_configs", "offers", type_="foreignkey")
    for col in (
        "anomaly_flagged",
        "tax_status",
        "stock_quantity",
        "fx_observed_at",
        "fx_source",
        "fx_rate_to_inr",
        "native_currency",
        "native_price",
        "provider_config_id",
    ):
        op.drop_column("offers", col)

    # 2. sellers
    op.drop_constraint("ck_sellers_reliability_requires_basis", "sellers", type_="check")
    op.drop_constraint("ck_sellers_reliability_range", "sellers", type_="check")
    op.drop_column("sellers", "reliability_verified_at")
    op.drop_column("sellers", "reliability_evidence_basis")

    # 1. fx_rate_snapshots
    op.drop_index("ix_fx_rate_snapshots_lookup", table_name="fx_rate_snapshots")
    op.drop_table("fx_rate_snapshots")
