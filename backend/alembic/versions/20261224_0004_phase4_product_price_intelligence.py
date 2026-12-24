"""Phase 4 Checkpoint 4A additive schema (51 -> 56 tables).

Revision ID: 20261224_0004
Revises: 20261224_0003
Create Date: 2026-12-24 19:44:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261224_0004"
down_revision: str | None = "20261224_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())
_TSVECTOR = postgresql.TSVECTOR()


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. Targeted additive columns on existing tables
    # ------------------------------------------------------------------
    op.add_column("brands", sa.Column("slug", sa.String(160), nullable=True))
    op.create_index(
        "ux_brands_slug",
        "brands",
        ["slug"],
        unique=True,
        postgresql_where=sa.text("slug IS NOT NULL"),
    )

    op.add_column(
        "products",
        sa.Column("is_demo_seed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "products",
        sa.Column(
            "search_tsv",
            _TSVECTOR,
            sa.Computed(
                "to_tsvector('english', coalesce(title, '') || ' ' || coalesce(description, ''))",
                persisted=True,
            ),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_products_search_tsv",
        "products",
        ["search_tsv"],
        postgresql_using="gin",
    )

    op.add_column("product_variants", sa.Column("model_number", sa.String(120), nullable=True))
    op.add_column(
        "product_variants",
        sa.Column("region_code", sa.String(16), nullable=False, server_default=sa.text("'IN'")),
    )
    op.add_column(
        "product_variants",
        sa.Column("is_demo_seed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_index(
        "ix_product_variants_model_number",
        "product_variants",
        ["model_number"],
        postgresql_where=sa.text("model_number IS NOT NULL"),
    )
    op.create_index(
        "ix_product_variants_gtin",
        "product_variants",
        ["gtin"],
        postgresql_where=sa.text("gtin IS NOT NULL"),
    )

    op.add_column(
        "offers",
        sa.Column("item_condition", sa.String(24), nullable=False, server_default=sa.text("'new'")),
    )
    op.add_column(
        "offers",
        sa.Column("tax_included", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "offers",
        sa.Column("platform_fee", sa.Numeric(12, 2), nullable=False, server_default=sa.text("0.00")),
    )
    op.add_column("offers", sa.Column("delivery_note", sa.String(255), nullable=True))
    op.add_column("offers", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "offers",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column("offers", sa.Column("provider_offer_ref", sa.String(255), nullable=True))
    op.add_column(
        "offers",
        sa.Column(
            "normalization_version",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'v1'"),
        ),
    )
    op.create_check_constraint(
        "ck_offers_valid_item_condition",
        "offers",
        "item_condition IN ('new','refurbished','used')",
    )
    op.create_check_constraint(
        "ck_offers_non_negative_platform_fee",
        "offers",
        "platform_fee >= 0",
    )
    op.create_index(
        "ix_offers_variant_active_cond",
        "offers",
        ["variant_id", "item_condition", "availability"],
        postgresql_where=sa.text("is_active = true"),
    )

    op.add_column(
        "price_history",
        sa.Column("item_condition", sa.String(24), nullable=False, server_default=sa.text("'new'")),
    )
    op.add_column("price_history", sa.Column("mrp", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "price_history",
        sa.Column("other_charges", sa.Numeric(12, 2), nullable=False, server_default=sa.text("0.00")),
    )
    op.add_column("price_history", sa.Column("provider_response_ref", sa.String(255), nullable=True))
    op.add_column(
        "price_history",
        sa.Column(
            "normalization_version",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'v1'"),
        ),
    )
    op.create_check_constraint(
        "ck_price_history_valid_item_condition",
        "price_history",
        "item_condition IN ('new','refurbished','used')",
    )
    op.create_check_constraint(
        "ck_price_history_non_negative_mrp",
        "price_history",
        "mrp IS NULL OR mrp >= 0",
    )
    op.create_check_constraint(
        "ck_price_history_non_negative_other_charges",
        "price_history",
        "other_charges >= 0",
    )

    op.add_column(
        "source_provenance",
        sa.Column(
            "normalization_version",
            sa.String(32),
            nullable=False,
            server_default=sa.text("'v1'"),
        ),
    )
    op.add_column("source_provenance", sa.Column("confidence", sa.Numeric(4, 3), nullable=True))
    op.add_column("source_provenance", sa.Column("http_status", sa.SmallInteger(), nullable=True))
    op.add_column("source_provenance", sa.Column("provider_request_id", sa.String(128), nullable=True))
    op.create_check_constraint(
        "ck_source_provenance_valid_confidence",
        "source_provenance",
        "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
    )

    # ------------------------------------------------------------------
    # 2. New Table #52: provider_configs (NO raw secrets stored here!)
    # ------------------------------------------------------------------
    op.create_table(
        "provider_configs",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("provider_key", sa.String(64), nullable=False, unique=True),
        sa.Column("display_name", sa.String(120), nullable=False),
        sa.Column("provider_tier", sa.String(24), nullable=False),
        sa.Column("source_type", sa.String(40), nullable=False),
        sa.Column("is_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "requires_paid_approval",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
        sa.Column("credentials_env_prefix", sa.String(64), nullable=True),
        sa.Column("base_url", sa.String(255), nullable=True),
        sa.Column("allowed_hosts", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("rpm_limit", sa.Integer(), nullable=True),
        sa.Column("daily_quota_limit", sa.Integer(), nullable=True),
        sa.Column("live_ttl_minutes", sa.Integer(), nullable=False, server_default=sa.text("15")),
        sa.Column("sync_interval_minutes", sa.Integer(), nullable=True),
        sa.Column("circuit_state", sa.String(16), nullable=False, server_default=sa.text("'closed'")),
        sa.Column("circuit_opened_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error_code", sa.String(64), nullable=True),
        sa.Column("updated_by_id", _UUID, nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["updated_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "provider_tier IN ('tier1_free','tier2_affiliate','tier3_paid')",
            name="ck_provider_configs_valid_tier",
        ),
        sa.CheckConstraint(
            "circuit_state IN ('closed','open','half_open')",
            name="ck_provider_configs_valid_circuit_state",
        ),
        sa.CheckConstraint("live_ttl_minutes >= 0", name="ck_provider_configs_non_neg_ttl"),
        sa.CheckConstraint(
            "rpm_limit IS NULL OR rpm_limit > 0",
            name="ck_provider_configs_pos_rpm",
        ),
        sa.CheckConstraint(
            "daily_quota_limit IS NULL OR daily_quota_limit > 0",
            name="ck_provider_configs_pos_daily_quota",
        ),
        sa.CheckConstraint(
            "sync_interval_minutes IS NULL OR sync_interval_minutes > 0",
            name="ck_provider_configs_pos_sync_interval",
        ),
    )
    op.create_index(
        "ix_provider_configs_enabled",
        "provider_configs",
        ["is_enabled"],
        postgresql_where=sa.text("is_enabled = true"),
    )

    # ------------------------------------------------------------------
    # 3. New Table #53: provider_sync_runs
    # ------------------------------------------------------------------
    op.create_table(
        "provider_sync_runs",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("provider_config_id", _UUID, nullable=False),
        sa.Column("trigger_type", sa.String(24), nullable=False),
        sa.Column("triggered_by_id", _UUID, nullable=True),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column(
            "started_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("requests_made", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("quota_consumed", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_fetched", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_exact_matched", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_quarantined", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("items_rejected", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("offers_updated", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("history_points_added", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("conflicts_logged", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("error_summary", sa.String(500), nullable=True),
        sa.Column("celery_task_id", sa.String(128), nullable=True),
        sa.ForeignKeyConstraint(["provider_config_id"], ["provider_configs.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["triggered_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "trigger_type IN ('scheduled','on_demand','admin_manual','import_csv')",
            name="ck_provider_sync_runs_valid_trigger",
        ),
        sa.CheckConstraint(
            "status IN ('running','succeeded','partial','failed','rate_limited','circuit_open')",
            name="ck_provider_sync_runs_valid_status",
        ),
        sa.CheckConstraint(
            "duration_ms IS NULL OR duration_ms >= 0",
            name="ck_provider_sync_runs_non_neg_duration",
        ),
        sa.CheckConstraint(
            "requests_made >= 0 AND quota_consumed >= 0 AND items_fetched >= 0 "
            "AND items_exact_matched >= 0 AND items_quarantined >= 0 "
            "AND items_rejected >= 0 AND offers_updated >= 0 "
            "AND history_points_added >= 0 AND conflicts_logged >= 0",
            name="ck_provider_sync_runs_non_neg_counts",
        ),
    )
    op.create_index(
        "ix_provider_sync_runs_provider_started",
        "provider_sync_runs",
        ["provider_config_id", "started_at"],
    )
    op.create_index(
        "ix_provider_sync_runs_status_started",
        "provider_sync_runs",
        ["status", "started_at"],
    )

    # ------------------------------------------------------------------
    # 4. New Table #54: seller_product_mappings (identity & quarantine)
    # ------------------------------------------------------------------
    op.create_table(
        "seller_product_mappings",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("provider_config_id", _UUID, nullable=False),
        sa.Column("seller_id", _UUID, nullable=False),
        sa.Column("external_item_id", sa.String(160), nullable=False),
        sa.Column("external_url", sa.Text(), nullable=True),
        sa.Column("external_url_hash", sa.String(64), nullable=True),
        sa.Column("canonical_variant_id", _UUID, nullable=True),
        sa.Column("candidate_variant_id", _UUID, nullable=True),
        sa.Column("match_status", sa.String(32), nullable=False),
        sa.Column("match_confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column("match_signals", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("raw_title", sa.String(500), nullable=False),
        sa.Column("raw_identifiers", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("raw_payload_hash", sa.String(64), nullable=False),
        sa.Column("review_notes", sa.Text(), nullable=True),
        sa.Column("reviewed_by_id", _UUID, nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "last_seen_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["provider_config_id"], ["provider_configs.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["seller_id"], ["sellers.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["canonical_variant_id"], ["product_variants.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["candidate_variant_id"], ["product_variants.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["reviewed_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.UniqueConstraint(
            "provider_config_id",
            "seller_id",
            "external_item_id",
            name="uq_seller_product_mappings_provider_seller_ext",
        ),
        sa.CheckConstraint(
            "match_status IN ('exact_match','probable_match','quarantined','rejected','insufficient_evidence')",
            name="ck_seller_product_mappings_valid_status",
        ),
        sa.CheckConstraint(
            "match_confidence IS NULL OR (match_confidence >= 0 AND match_confidence <= 1)",
            name="ck_seller_product_mappings_valid_confidence",
        ),
    )
    op.create_index(
        "ix_seller_product_mappings_status_seen",
        "seller_product_mappings",
        ["match_status", "last_seen_at"],
    )
    op.create_index(
        "ix_seller_product_mappings_canonical",
        "seller_product_mappings",
        ["canonical_variant_id"],
    )

    # ------------------------------------------------------------------
    # 5. New Table #55: student_watchlists
    # ------------------------------------------------------------------
    op.create_table(
        "student_watchlists",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, nullable=False),
        sa.Column("variant_id", _UUID, nullable=False),
        sa.Column("target_budget_inr", sa.Numeric(12, 2), nullable=True),
        sa.Column("notes", sa.String(300), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["variant_id"], ["product_variants.id"], ondelete="CASCADE"),
        sa.UniqueConstraint(
            "user_id",
            "variant_id",
            name="uq_student_watchlists_user_variant",
        ),
        sa.CheckConstraint(
            "target_budget_inr IS NULL OR target_budget_inr > 0",
            name="ck_student_watchlists_pos_budget",
        ),
    )
    op.create_index(
        "ix_student_watchlists_user_created",
        "student_watchlists",
        ["user_id", "created_at"],
    )
    op.create_index(
        "ix_student_watchlists_variant",
        "student_watchlists",
        ["variant_id"],
    )

    # ------------------------------------------------------------------
    # 6. New Table #56: offer_conflict_logs
    # ------------------------------------------------------------------
    op.create_table(
        "offer_conflict_logs",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("variant_id", _UUID, nullable=False),
        sa.Column("offer_id", _UUID, nullable=True),
        sa.Column("conflict_type", sa.String(32), nullable=False),
        sa.Column("source_a_provenance_id", _UUID, nullable=True),
        sa.Column("source_b_provenance_id", _UUID, nullable=True),
        sa.Column("value_a", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("value_b", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("delta_pct", sa.Numeric(8, 2), nullable=True),
        sa.Column("resolution_rule", sa.String(64), nullable=False),
        sa.Column(
            "resolved_status",
            sa.String(24),
            nullable=False,
            server_default=sa.text("'pending_review'"),
        ),
        sa.Column("resolved_by_id", _UUID, nullable=True),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "detected_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.ForeignKeyConstraint(["variant_id"], ["product_variants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["offer_id"], ["offers.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_a_provenance_id"], ["source_provenance.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["source_b_provenance_id"], ["source_provenance.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["resolved_by_id"], ["users.id"], ondelete="SET NULL"),
        sa.CheckConstraint(
            "conflict_type IN ('price_disagreement','stock_disagreement','price_jump_anomaly',"
            "'currency_mismatch','spec_disagreement','identity_conflict')",
            name="ck_offer_conflict_logs_valid_type",
        ),
        sa.CheckConstraint(
            "resolved_status IN ('auto_resolved','pending_review','confirmed','dismissed')",
            name="ck_offer_conflict_logs_valid_status",
        ),
    )
    op.create_index(
        "ix_offer_conflict_logs_status_detected",
        "offer_conflict_logs",
        ["resolved_status", "detected_at"],
    )
    op.create_index(
        "ix_offer_conflict_logs_variant_detected",
        "offer_conflict_logs",
        ["variant_id", "detected_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_offer_conflict_logs_variant_detected", table_name="offer_conflict_logs")
    op.drop_index("ix_offer_conflict_logs_status_detected", table_name="offer_conflict_logs")
    op.drop_table("offer_conflict_logs")

    op.drop_index("ix_student_watchlists_variant", table_name="student_watchlists")
    op.drop_index("ix_student_watchlists_user_created", table_name="student_watchlists")
    op.drop_table("student_watchlists")

    op.drop_index("ix_seller_product_mappings_canonical", table_name="seller_product_mappings")
    op.drop_index("ix_seller_product_mappings_status_seen", table_name="seller_product_mappings")
    op.drop_table("seller_product_mappings")

    op.drop_index("ix_provider_sync_runs_status_started", table_name="provider_sync_runs")
    op.drop_index("ix_provider_sync_runs_provider_started", table_name="provider_sync_runs")
    op.drop_table("provider_sync_runs")

    op.drop_index("ix_provider_configs_enabled", table_name="provider_configs")
    op.drop_table("provider_configs")

    op.drop_constraint("ck_source_provenance_valid_confidence", "source_provenance", type_="check")
    op.drop_column("source_provenance", "provider_request_id")
    op.drop_column("source_provenance", "http_status")
    op.drop_column("source_provenance", "confidence")
    op.drop_column("source_provenance", "normalization_version")

    op.drop_constraint("ck_price_history_non_negative_other_charges", "price_history", type_="check")
    op.drop_constraint("ck_price_history_non_negative_mrp", "price_history", type_="check")
    op.drop_constraint("ck_price_history_valid_item_condition", "price_history", type_="check")
    op.drop_column("price_history", "normalization_version")
    op.drop_column("price_history", "provider_response_ref")
    op.drop_column("price_history", "other_charges")
    op.drop_column("price_history", "mrp")
    op.drop_column("price_history", "item_condition")

    op.drop_index("ix_offers_variant_active_cond", table_name="offers")
    op.drop_constraint("ck_offers_non_negative_platform_fee", "offers", type_="check")
    op.drop_constraint("ck_offers_valid_item_condition", "offers", type_="check")
    op.drop_column("offers", "normalization_version")
    op.drop_column("offers", "provider_offer_ref")
    op.drop_column("offers", "is_active")
    op.drop_column("offers", "expires_at")
    op.drop_column("offers", "delivery_note")
    op.drop_column("offers", "platform_fee")
    op.drop_column("offers", "tax_included")
    op.drop_column("offers", "item_condition")

    op.drop_index("ix_product_variants_gtin", table_name="product_variants")
    op.drop_index("ix_product_variants_model_number", table_name="product_variants")
    op.drop_column("product_variants", "is_demo_seed")
    op.drop_column("product_variants", "region_code")
    op.drop_column("product_variants", "model_number")

    op.drop_index("ix_products_search_tsv", table_name="products")
    op.drop_column("products", "search_tsv")
    op.drop_column("products", "is_demo_seed")

    op.drop_index("ux_brands_slug", table_name="brands")
    op.drop_column("brands", "slug")
