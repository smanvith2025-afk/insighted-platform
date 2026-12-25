"""Open-World Product Discovery schema: sources, jobs, candidates, spec evidence (58 -> 62 tables).

Revision ID: 20261225_0007
Revises: 20261224_0006
Create Date: 2026-12-25 19:10:00

Additive migration introducing:
- Extended `source_provenance.valid_source_type` check constraint
- `product_specifications.has_spec_conflict` flag
- Table #59: `discovery_sources`
- Table #60: `discovery_jobs`
- Table #61: `discovery_candidates`
- Table #62: `specification_evidence`
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261225_0007"
down_revision: str | None = "20261224_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())

_OLD_SOURCE_TYPES = (
    "'official_api','affiliate_feed','campus_store_feed','open_library',"
    "'google_books','user_submitted','admin_curated','community_verified'"
)
_NEW_SOURCE_TYPES = (
    "'official_api','affiliate_feed','campus_store_feed','open_library',"
    "'google_books','user_submitted','admin_curated','community_verified',"
    "'open_spec_catalog','manufacturer_public','structured_web','discovery_feed'"
)


def upgrade() -> None:
    # 1. Widen source_provenance CHECK constraint additively (exact physical PG name)
    op.execute(
        "ALTER TABLE source_provenance "
        "DROP CONSTRAINT IF EXISTS ck_source_provenance_ck_source_provenance_valid_source_type"
    )
    op.execute(
        "ALTER TABLE source_provenance "
        "ADD CONSTRAINT ck_source_provenance_ck_source_provenance_valid_source_type "
        f"CHECK (source_type IN ({_NEW_SOURCE_TYPES}))"
    )

    # 2. Add has_spec_conflict to product_specifications
    op.add_column(
        "product_specifications",
        sa.Column("has_spec_conflict", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )

    # 3. Table #59: discovery_sources
    op.create_table(
        "discovery_sources",
        sa.Column("id", _UUID, primary_key=True, nullable=False),
        sa.Column("source_key", sa.String(64), nullable=False, unique=True),
        sa.Column("display_name", sa.String(160), nullable=False),
        sa.Column("domain", sa.String(255), nullable=False),
        sa.Column("allowed_hosts", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("source_category", sa.String(40), nullable=False),
        sa.Column("discovery_method", sa.String(40), nullable=False),
        sa.Column("extraction_method", sa.String(40), nullable=False),
        sa.Column("permission_status", sa.String(32), nullable=False),
        sa.Column("terms_review_status", sa.String(32), nullable=False),
        sa.Column("robots_policy_status", sa.String(32), nullable=False),
        sa.Column("api_feed_available", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("browser_required", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("supports_product_info", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("supports_offers", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("supports_prices", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("rpm_limit", sa.Integer(), nullable=False, server_default="20"),
        sa.Column("daily_limit", sa.Integer(), nullable=False, server_default="500"),
        sa.Column("freshness_ttl_minutes", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("activation_status", sa.String(32), nullable=False),
        sa.Column("health_status", sa.String(24), nullable=False, server_default="unknown"),
        sa.Column("last_success_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failure_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_failure_reason", sa.Text(), nullable=True),
        sa.Column("attribution_requirement", sa.Text(), nullable=True),
        sa.Column("retention_policy_note", sa.Text(), nullable=True),
        sa.Column("geo_market", sa.String(16), nullable=False, server_default="IN"),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "source_category IN ('manufacturer','retailer','marketplace','spec_catalog',"
            "'search_index','affiliate_network','community')",
            name="ck_discovery_sources_category",
        ),
        sa.CheckConstraint(
            "discovery_method IN ('sitemap','catalog_api','search_api','affiliate_feed',"
            "'structured_page','browser_rendered','community_report')",
            name="ck_discovery_sources_discovery_method",
        ),
        sa.CheckConstraint(
            "extraction_method IN ('json_api','xml_feed','json_ld','schema_org','opengraph',"
            "'dom_static','playwright_browser','llm_assisted')",
            name="ck_discovery_sources_extraction_method",
        ),
        sa.CheckConstraint(
            "permission_status IN ('permitted','restricted','approval_required','unverified')",
            name="ck_discovery_sources_permission",
        ),
        sa.CheckConstraint(
            "terms_review_status IN ('approved','restricted_by_tos','pending_review')",
            name="ck_discovery_sources_terms",
        ),
        sa.CheckConstraint(
            "robots_policy_status IN ('allowed','partially_restricted','disallowed','unchecked')",
            name="ck_discovery_sources_robots",
        ),
        sa.CheckConstraint(
            "activation_status IN ('enabled','disabled','approval_required','restricted',"
            "'unavailable','temporarily_failed')",
            name="ck_discovery_sources_activation",
        ),
        sa.CheckConstraint(
            "health_status IN ('healthy','degraded','failing','unknown')",
            name="ck_discovery_sources_health",
        ),
        sa.CheckConstraint(
            "rpm_limit >= 1 AND daily_limit >= 1 AND freshness_ttl_minutes >= 0",
            name="ck_discovery_sources_limits",
        ),
    )
    op.create_index("ix_discovery_sources_status_cat", "discovery_sources", ["activation_status", "source_category"])

    # 4. Table #60: discovery_jobs
    op.create_table(
        "discovery_jobs",
        sa.Column("id", _UUID, primary_key=True, nullable=False),
        sa.Column(
            "requested_by_user_id",
            _UUID,
            sa.ForeignKey("users.id", name="fk_discovery_jobs_user", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("raw_query", sa.String(300), nullable=False),
        sa.Column("normalized_query", sa.String(300), nullable=False),
        sa.Column("query_hash", sa.String(64), nullable=False),
        sa.Column("parsed_intent_json", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("category_slug", sa.String(120), nullable=True),
        sa.Column("market", sa.String(16), nullable=False, server_default="IN"),
        sa.Column("status", sa.String(24), nullable=False, server_default="queued"),
        sa.Column("coverage_assessment_json", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("sources_attempted_json", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("local_match_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("candidates_discovered", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("candidates_verified", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("candidates_quarantined", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("candidates_rejected", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("canonical_products_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("canonical_variants_matched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("offers_enriched", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("estimated_cost_usd", sa.Numeric(10, 6), nullable=False, server_default="0"),
        sa.Column("cache_hit", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("error_summary", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "status IN ('queued','running','partial','completed','failed')",
            name="ck_discovery_jobs_status",
        ),
        sa.CheckConstraint(
            "estimated_cost_usd >= 0",
            name="ck_discovery_jobs_cost_nonneg",
        ),
    )
    op.create_index("ix_discovery_jobs_query_hash", "discovery_jobs", ["query_hash", "created_at"])
    op.create_index("ix_discovery_jobs_status", "discovery_jobs", ["status", "created_at"])

    # 5. Table #61: discovery_candidates
    op.create_table(
        "discovery_candidates",
        sa.Column("id", _UUID, primary_key=True, nullable=False),
        sa.Column(
            "job_id",
            _UUID,
            sa.ForeignKey("discovery_jobs.id", name="fk_discovery_candidates_job", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "source_id",
            _UUID,
            sa.ForeignKey("discovery_sources.id", name="fk_discovery_candidates_source", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("source_url_hash", sa.String(64), nullable=False),
        sa.Column("discovery_query", sa.String(300), nullable=False),
        sa.Column("discovered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("lifecycle_state", sa.String(32), nullable=False, server_default="discovered"),
        sa.Column("extracted_brand", sa.String(160), nullable=True),
        sa.Column("product_title", sa.String(500), nullable=False),
        sa.Column("model_number", sa.String(120), nullable=True),
        sa.Column("sku", sa.String(120), nullable=True),
        sa.Column("gtin", sa.String(64), nullable=True),
        sa.Column("configuration_json", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("specifications_json", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("raw_evidence_json", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("extraction_confidence", sa.Numeric(4, 3), nullable=True),
        sa.Column("verification_status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("rejection_reason", sa.Text(), nullable=True),
        sa.Column("failure_classification", sa.String(64), nullable=True),
        sa.Column(
            "provenance_id",
            _UUID,
            sa.ForeignKey("source_provenance.id", name="fk_discovery_candidates_prov", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "canonical_product_id",
            _UUID,
            sa.ForeignKey("products.id", name="fk_discovery_candidates_product", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "canonical_variant_id",
            _UUID,
            sa.ForeignKey("product_variants.id", name="fk_discovery_candidates_variant", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint(
            "source_id",
            "source_url_hash",
            "payload_hash",
            name="uq_discovery_candidates_source_url_payload",
        ),
        sa.CheckConstraint(
            "lifecycle_state IN ('discovered','extraction_pending','extracted','identity_pending',"
            "'identity_resolved','evidence_pending','verified','duplicate','quarantined',"
            "'rejected','integrated','failed')",
            name="ck_discovery_candidates_lifecycle",
        ),
        sa.CheckConstraint(
            "verification_status IN ('pending','verified','conflicted','insufficient_evidence','rejected')",
            name="ck_discovery_candidates_verification",
        ),
        sa.CheckConstraint(
            "extraction_confidence IS NULL OR (extraction_confidence >= 0 AND extraction_confidence <= 1)",
            name="ck_discovery_candidates_confidence",
        ),
    )
    op.create_index("ix_discovery_candidates_job", "discovery_candidates", ["job_id"])
    op.create_index("ix_discovery_candidates_state", "discovery_candidates", ["lifecycle_state", "discovered_at"])
    op.create_index("ix_discovery_candidates_variant", "discovery_candidates", ["canonical_variant_id"])

    # 6. Table #62: specification_evidence
    op.create_table(
        "specification_evidence",
        sa.Column("id", _UUID, primary_key=True, nullable=False),
        sa.Column(
            "variant_id",
            _UUID,
            sa.ForeignKey("product_variants.id", name="fk_spec_evidence_variant", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "candidate_id",
            _UUID,
            sa.ForeignKey("discovery_candidates.id", name="fk_spec_evidence_candidate", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("attr_key", sa.String(120), nullable=False),
        sa.Column("normalized_value_text", sa.Text(), nullable=True),
        sa.Column("normalized_value_numeric", sa.Numeric(16, 4), nullable=True),
        sa.Column("unit", sa.String(32), nullable=True),
        sa.Column("normalized_value_bool", sa.Boolean(), nullable=True),
        sa.Column("original_source_value", sa.Text(), nullable=False),
        sa.Column(
            "source_id",
            _UUID,
            sa.ForeignKey("discovery_sources.id", name="fk_spec_evidence_source", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "provenance_id",
            _UUID,
            sa.ForeignKey("source_provenance.id", name="fk_spec_evidence_prov", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("retrieved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("evidence_type", sa.String(40), nullable=False),
        sa.Column("source_hierarchy_rank", sa.SmallInteger(), nullable=False),
        sa.Column("content_dedup_hash", sa.String(64), nullable=False),
        sa.Column("verification_status", sa.String(24), nullable=False, server_default="unverified"),
        sa.Column("confidence_grade", sa.String(16), nullable=False, server_default="medium"),
        sa.Column("conflict_notes", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(
            "evidence_type IN ('manufacturer_official','open_spec_catalog','authorized_retailer',"
            "'structured_json_ld','schema_org','opengraph','visible_dom','llm_assisted',"
            "'community_observation')",
            name="ck_spec_evidence_type",
        ),
        sa.CheckConstraint(
            "source_hierarchy_rank >= 1 AND source_hierarchy_rank <= 6",
            name="ck_spec_evidence_rank",
        ),
        sa.CheckConstraint(
            "verification_status IN ('verified','unverified','conflicted','superseded')",
            name="ck_spec_evidence_status",
        ),
        sa.CheckConstraint(
            "confidence_grade IN ('high','medium','low')",
            name="ck_spec_evidence_grade",
        ),
    )
    op.create_index("ix_spec_evidence_variant_attr", "specification_evidence", ["variant_id", "attr_key"])
    op.create_index("ix_spec_evidence_candidate", "specification_evidence", ["candidate_id"])
    op.create_index("ix_spec_evidence_dedup_hash", "specification_evidence", ["content_dedup_hash"])


def downgrade() -> None:
    op.drop_index("ix_spec_evidence_dedup_hash", table_name="specification_evidence")
    op.drop_index("ix_spec_evidence_candidate", table_name="specification_evidence")
    op.drop_index("ix_spec_evidence_variant_attr", table_name="specification_evidence")
    op.drop_table("specification_evidence")

    op.drop_index("ix_discovery_candidates_variant", table_name="discovery_candidates")
    op.drop_index("ix_discovery_candidates_state", table_name="discovery_candidates")
    op.drop_index("ix_discovery_candidates_job", table_name="discovery_candidates")
    op.drop_table("discovery_candidates")

    op.drop_index("ix_discovery_jobs_status", table_name="discovery_jobs")
    op.drop_index("ix_discovery_jobs_query_hash", table_name="discovery_jobs")
    op.drop_table("discovery_jobs")

    op.drop_index("ix_discovery_sources_status_cat", table_name="discovery_sources")
    op.drop_table("discovery_sources")

    op.drop_column("product_specifications", "has_spec_conflict")

    op.execute(
        "ALTER TABLE source_provenance "
        "DROP CONSTRAINT IF EXISTS ck_source_provenance_ck_source_provenance_valid_source_type"
    )
    op.execute(
        "ALTER TABLE source_provenance "
        "ADD CONSTRAINT ck_source_provenance_ck_source_provenance_valid_source_type "
        f"CHECK (source_type IN ({_OLD_SOURCE_TYPES}))"
    )
