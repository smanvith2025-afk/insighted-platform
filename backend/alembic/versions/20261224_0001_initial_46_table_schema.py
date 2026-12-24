"""Initial 46-table InsightEd schema (PostgreSQL 16 + pg_trgm + btree_gist).

Revision ID: 20261224_0001
Revises:
Create Date: 2026-12-24 14:55:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261224_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    # Required PostgreSQL 16 extensions
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    # 1. users
    op.create_table(
        "users",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("email", sa.String(320), nullable=False, unique=True),
        sa.Column("password_hash", sa.String(255), nullable=False),
        sa.Column("role", sa.String(32), nullable=False, server_default="student"),
        sa.Column("verification_status", sa.String(32), nullable=False, server_default="unverified"),
        sa.Column("dpdp_consent_at", sa.DateTime(timezone=True)),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "role IN ('student','verified_student','senior_contributor','college_admin','platform_admin')",
            name="ck_users_valid_role",
        ),
        sa.CheckConstraint(
            "verification_status IN ('unverified','email_verified','id_verified','expired')",
            name="ck_users_valid_verification_status",
        ),
    )
    op.execute("CREATE UNIQUE INDEX uq_users_lower_email ON users (lower(email))")
    op.create_index("ix_users_role", "users", ["role"])

    # 3. colleges
    op.create_table(
        "colleges",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("email_domain", sa.String(160)),
        sa.Column("university_system", sa.String(120)),
        sa.Column("curriculum_version", sa.String(64), nullable=False, server_default="v1"),
        sa.Column("city", sa.String(120), nullable=False),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("name", "city", name="uq_colleges_name_city"),
    )
    op.create_index("ix_colleges_email_domain", "colleges", ["email_domain"])
    op.create_index("ix_colleges_city", "colleges", ["city"])

    # 4. branches
    op.create_table(
        "branches",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False),
    )

    # 2. student_profiles
    op.create_table(
        "student_profiles",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("college_id", _UUID, sa.ForeignKey("colleges.id", ondelete="SET NULL")),
        sa.Column("branch_id", _UUID, sa.ForeignKey("branches.id", ondelete="SET NULL")),
        sa.Column("current_semester", sa.SmallInteger()),
        sa.Column("semester_budget_inr", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("interests", _JSONB, nullable=False, server_default="{}"),
        sa.Column("ranking_preferences", _JSONB, nullable=False, server_default="{}"),
        sa.Column("existing_equipment", _JSONB, nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("current_semester BETWEEN 1 AND 10", name="ck_student_profiles_valid_semester"),
        sa.CheckConstraint("semester_budget_inr >= 0", name="ck_student_profiles_non_negative_budget"),
    )
    op.create_index(
        "ix_student_profiles_college_branch_sem",
        "student_profiles",
        ["college_id", "branch_id", "current_semester"],
    )

    # 5. college_branches
    op.create_table(
        "college_branches",
        sa.Column("college_id", _UUID, sa.ForeignKey("colleges.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("branch_id", _UUID, sa.ForeignKey("branches.id", ondelete="CASCADE"), primary_key=True),
    )

    # 6. semesters
    op.create_table(
        "semesters",
        sa.Column("number", sa.SmallInteger(), primary_key=True),
        sa.Column("label", sa.String(64), nullable=False),
        sa.CheckConstraint("number BETWEEN 1 AND 10", name="ck_semesters_valid_number"),
    )

    # 7. subjects
    op.create_table(
        "subjects",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("code", sa.String(64), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.CheckConstraint("category IN ('theory','lab','project','elective')", name="ck_subjects_valid_category"),
    )
    op.create_index(
        "ix_subjects_title_trgm",
        "subjects",
        ["title"],
        postgresql_using="gin",
        postgresql_ops={"title": "gin_trgm_ops"},
    )

    # 8. courses
    op.create_table(
        "courses",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("college_id", _UUID, sa.ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False),
        sa.Column("branch_id", _UUID, sa.ForeignKey("branches.id", ondelete="CASCADE"), nullable=False),
        sa.Column("semester_number", sa.SmallInteger(), sa.ForeignKey("semesters.number", ondelete="RESTRICT"), nullable=False),
        sa.Column("subject_id", _UUID, sa.ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("curriculum_version", sa.String(64), nullable=False, server_default="v1"),
        sa.UniqueConstraint(
            "college_id", "branch_id", "semester_number", "subject_id", "curriculum_version",
            name="uq_courses_mapping",
        ),
    )
    op.create_index("ix_courses_lookup", "courses", ["college_id", "branch_id", "semester_number"])

    # 11. product_categories
    op.create_table(
        "product_categories",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("parent_id", _UUID, sa.ForeignKey("product_categories.id", ondelete="SET NULL")),
        sa.Column("slug", sa.String(120), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("spec_schema_json", _JSONB, nullable=False, server_default="{}"),
    )
    op.create_index("ix_product_categories_parent", "product_categories", ["parent_id"])

    # 12. brands
    op.create_table(
        "brands",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("name", sa.String(160), nullable=False, unique=True),
        sa.Column("official_url", sa.Text()),
        sa.Column("support_url", sa.Text()),
    )
    op.create_index(
        "ix_brands_name_trgm",
        "brands",
        ["name"],
        postgresql_using="gin",
        postgresql_ops={"name": "gin_trgm_ops"},
    )

    # 13. products
    op.create_table(
        "products",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("category_id", _UUID, sa.ForeignKey("product_categories.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("brand_id", _UUID, sa.ForeignKey("brands.id", ondelete="SET NULL")),
        sa.Column("slug", sa.String(200), nullable=False, unique=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("deleted_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index(
        "ix_products_title_trgm",
        "products",
        ["title"],
        postgresql_using="gin",
        postgresql_ops={"title": "gin_trgm_ops"},
    )
    op.create_index("ix_products_category_active", "products", ["category_id", "is_active"])

    # 9. academic_resources
    op.create_table(
        "academic_resources",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("course_id", _UUID, sa.ForeignKey("courses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("product_id", _UUID, sa.ForeignKey("products.id", ondelete="SET NULL")),
        sa.Column("category_id", _UUID, sa.ForeignKey("product_categories.id", ondelete="SET NULL")),
        sa.Column("requirement_level", sa.String(24), nullable=False),
        sa.Column("academic_rationale", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "requirement_level IN ('mandatory','recommended','optional')",
            name="ck_academic_resources_valid_requirement_level",
        ),
    )
    op.create_index("ix_academic_resources_course_level", "academic_resources", ["course_id", "requirement_level"])

    # 10. student_checklist_items
    op.create_table(
        "student_checklist_items",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("academic_resource_id", _UUID, sa.ForeignKey("academic_resources.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="needed"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("user_id", "academic_resource_id", name="uq_student_checklist_item"),
        sa.CheckConstraint(
            "status IN ('needed','owned','planned','rented','purchased','skipped')",
            name="ck_student_checklist_items_valid_status",
        ),
    )
    op.create_index("ix_student_checklist_user_status", "student_checklist_items", ["user_id", "status"])

    # 14. product_variants
    op.create_table(
        "product_variants",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("product_id", _UUID, sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("sku_fingerprint", sa.String(255), nullable=False, unique=True),
        sa.Column("variant_label", sa.String(255), nullable=False),
        sa.Column("differentiators", _JSONB, nullable=False, server_default="{}"),
        sa.Column("mpn_or_isbn", sa.String(120)),
        sa.Column("gtin", sa.String(64)),
    )
    op.create_index("ix_product_variants_product", "product_variants", ["product_id"])
    op.create_index("ix_product_variants_mpn", "product_variants", ["mpn_or_isbn"])

    # 17. source_provenance
    op.create_table(
        "source_provenance",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("source_type", sa.String(40), nullable=False),
        sa.Column("provider_name", sa.String(120), nullable=False),
        sa.Column("external_ref", sa.String(255)),
        sa.Column("source_url", sa.Text()),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "source_type IN ('official_api','affiliate_feed','campus_store_feed','open_library',"
            "'google_books','user_submitted','admin_curated','community_verified')",
            name="ck_source_provenance_valid_source_type",
        ),
    )
    op.create_index("ix_source_provenance_provider_fetched", "source_provenance", ["provider_name", "fetched_at"])

    # 15. product_specifications
    op.create_table(
        "product_specifications",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provenance_id", _UUID, sa.ForeignKey("source_provenance.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("attr_key", sa.String(120), nullable=False),
        sa.Column("value_numeric", sa.Numeric(16, 4)),
        sa.Column("unit", sa.String(32)),
        sa.Column("value_text", sa.Text()),
        sa.Column("value_bool", sa.Boolean()),
        sa.Column("is_verified", sa.Boolean(), nullable=False, server_default="false"),
        sa.UniqueConstraint("variant_id", "attr_key", name="uq_product_specs_variant_key"),
    )
    op.create_index("ix_product_specs_attr_numeric", "product_specifications", ["attr_key", "value_numeric"])
    op.create_index("ix_product_specs_variant", "product_specifications", ["variant_id"])

    # 16. product_media
    op.create_table(
        "product_media",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("product_id", _UUID, sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="CASCADE")),
        sa.Column("media_type", sa.String(32), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("license_note", sa.Text()),
        sa.Column("dimensions_cm", _JSONB),
        sa.CheckConstraint(
            "media_type IN ('image','datasheet_pdf','model_3d_glb','model_3d_usdz','pinout_svg')",
            name="ck_product_media_valid_media_type",
        ),
    )
    op.create_index("ix_product_media_product_type", "product_media", ["product_id", "media_type"])

    # 18. sellers
    op.create_table(
        "sellers",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("seller_type", sa.String(32), nullable=False),
        sa.Column("domain", sa.String(180)),
        sa.Column("college_id", _UUID, sa.ForeignKey("colleges.id", ondelete="SET NULL")),
        sa.Column("reliability_score", sa.Numeric(4, 3)),
        sa.Column("return_policy_days", sa.Integer()),
        sa.CheckConstraint(
            "seller_type IN ('retailer','distributor','campus_store','manufacturer','peer')",
            name="ck_sellers_valid_seller_type",
        ),
    )
    op.create_index("ix_sellers_type_domain", "sellers", ["seller_type", "domain"])

    # 19. offers
    op.create_table(
        "offers",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("seller_id", _UUID, sa.ForeignKey("sellers.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provenance_id", _UUID, sa.ForeignKey("source_provenance.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("offer_url_hash", sa.String(64), nullable=False),
        sa.Column("seller_url", sa.Text(), nullable=False),
        sa.Column("current_price", sa.Numeric(12, 2), nullable=False),
        sa.Column("mrp", sa.Numeric(12, 2)),
        sa.Column("shipping_charge", sa.Numeric(12, 2)),
        sa.Column("other_charges", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("currency", sa.CHAR(3), nullable=False, server_default="INR"),
        sa.Column("availability", sa.String(32), nullable=False, server_default="unknown"),
        sa.Column("price_state", sa.String(32), nullable=False),
        sa.Column("freshness_tier", sa.String(32), nullable=False),
        sa.Column("confirmation_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("variant_id", "seller_id", "offer_url_hash", name="uq_offers_unique_url"),
        sa.CheckConstraint("current_price >= 0", name="ck_offers_non_negative_price"),
        sa.CheckConstraint(
            "price_state IN ('live','cached','community_verified','unavailable')",
            name="ck_offers_valid_price_state",
        ),
        sa.CheckConstraint(
            "freshness_tier IN ('live_lt_15m','recent_24h','aging_7d','stale_gt_7d','unavailable')",
            name="ck_offers_valid_freshness_tier",
        ),
        sa.CheckConstraint(
            "availability IN ('in_stock','limited_stock','out_of_stock','pre_order','discontinued','unknown')",
            name="ck_offers_valid_availability",
        ),
    )
    op.create_index(
        "ix_offers_variant_avail_state_price",
        "offers",
        ["variant_id", "availability", "price_state", "current_price"],
    )

    # 20. price_history (append-only)
    op.create_table(
        "price_history",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("seller_id", _UUID, sa.ForeignKey("sellers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provenance_id", _UUID, sa.ForeignKey("source_provenance.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("shipping_charge", sa.Numeric(12, 2)),
        sa.Column("currency", sa.CHAR(3), nullable=False, server_default="INR"),
        sa.Column("availability", sa.String(32), nullable=False, server_default="unknown"),
        sa.Column("price_state", sa.String(32), nullable=False),
        sa.Column("freshness_tier", sa.String(32), nullable=False),
        sa.Column("product_url", sa.Text(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("amount >= 0", name="ck_price_history_non_negative_amount"),
        sa.CheckConstraint(
            "price_state IN ('live','cached','community_verified','unavailable')",
            name="ck_price_history_valid_price_state",
        ),
        sa.CheckConstraint(
            "freshness_tier IN ('live_lt_15m','recent_24h','aging_7d','stale_gt_7d','unavailable')",
            name="ck_price_history_valid_freshness_tier",
        ),
    )
    op.create_index("ix_price_history_observed_brin", "price_history", ["observed_at"], postgresql_using="brin")
    op.create_index("ix_price_history_variant_observed", "price_history", ["variant_id", "observed_at"])

    # 21. review_sources
    op.create_table(
        "review_sources",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("source_type", sa.String(32), nullable=False, unique=True),
        sa.Column("base_trust_weight", sa.Numeric(4, 3), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "source_type IN ('verified_student','general_customer','expert','manufacturer','marketplace')",
            name="ck_review_sources_valid_source_type",
        ),
    )

    # 22. reviews
    op.create_table(
        "reviews",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_id", _UUID, sa.ForeignKey("review_sources.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("author_user_id", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("provenance_id", _UUID, sa.ForeignKey("source_provenance.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("rating", sa.SmallInteger(), nullable=False),
        sa.Column("title", sa.String(300)),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("verified_purchase", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("rating BETWEEN 1 AND 5", name="ck_reviews_valid_rating"),
        sa.UniqueConstraint("content_hash", "variant_id", name="uq_reviews_hash_variant"),
    )
    op.create_index("ix_reviews_variant_source", "reviews", ["variant_id", "source_id"])

    # 23. review_authenticity_assessments
    op.create_table(
        "review_authenticity_assessments",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("review_id", _UUID, sa.ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("label", sa.String(32), nullable=False),
        sa.Column("confidence", sa.Numeric(4, 3), nullable=False),
        sa.Column("shap_drivers", _JSONB, nullable=False, server_default="[]"),
        sa.Column("model_version", sa.String(64), nullable=False),
        sa.Column("disclaimer", sa.Text(), nullable=False),
        sa.Column("assessed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "label IN ('likely_genuine','suspicious','insufficient_evidence')",
            name="ck_review_authenticity_valid_label",
        ),
        sa.CheckConstraint("confidence BETWEEN 0 AND 1", name="ck_review_authenticity_valid_confidence"),
    )
    op.create_index("ix_review_auth_label_conf", "review_authenticity_assessments", ["label", "confidence"])

    # 24. student_experiences
    op.create_table(
        "student_experiences",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("branch_id", _UUID, sa.ForeignKey("branches.id", ondelete="SET NULL")),
        sa.Column("semester_used", sa.SmallInteger()),
        sa.Column("months_owned", sa.SmallInteger(), nullable=False),
        sa.Column("condition_now", sa.String(64), nullable=False),
        sa.Column("failure_occurred", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("failure_component", sa.String(160)),
        sa.Column("endorsement_type", sa.String(24), nullable=False),
        sa.Column("pros", sa.Text()),
        sa.Column("cons", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("months_owned >= 0", name="ck_student_exp_non_negative_months"),
        sa.CheckConstraint(
            "endorsement_type IN ('recommended','conditional','avoid')",
            name="ck_student_exp_valid_endorsement_type",
        ),
    )
    op.create_index("ix_student_exp_variant_months", "student_experiences", ["variant_id", "months_owned"])
    op.create_index("ix_student_exp_variant_endorse", "student_experiences", ["variant_id", "endorsement_type"])

    # 25. brand_reliability_stats
    op.create_table(
        "brand_reliability_stats",
        sa.Column("brand_id", _UUID, sa.ForeignKey("brands.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("category_id", _UUID, sa.ForeignKey("product_categories.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("sample_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reliability_band", sa.String(40), nullable=False),
        sa.Column("failure_rate_ci", _JSONB, nullable=False, server_default="{}"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    # 26. recommendations
    op.create_table(
        "recommendations",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("context_type", sa.String(64), nullable=False),
        sa.Column("score_band", sa.String(40), nullable=False),
        sa.Column("confidence_band", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_recommendations_user_created", "recommendations", ["user_id", "created_at"])

    # 27. recommendation_explanations
    op.create_table(
        "recommendation_explanations",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("recommendation_id", _UUID, sa.ForeignKey("recommendations.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("drivers", _JSONB, nullable=False, server_default="[]"),
        sa.Column("alternatives_diff", _JSONB, nullable=False, server_default="[]"),
        sa.Column("spec_comparison", _JSONB, nullable=False, server_default="{}"),
        sa.Column("budget_fit", _JSONB, nullable=False, server_default="{}"),
        sa.Column("evidence_summary", _JSONB, nullable=False, server_default="{}"),
        sa.Column("weights_used", _JSONB, nullable=False, server_default="{}"),
        sa.Column("data_limitations", _JSONB, nullable=False, server_default="[]"),
    )

    # 28. product_compatibility
    op.create_table(
        "product_compatibility",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("source_variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("relation_type", sa.String(40), nullable=False),
        sa.Column("rule_code", sa.String(64), nullable=False),
        sa.Column("rule_note", sa.Text()),
        sa.Column("provenance_id", _UUID, sa.ForeignKey("source_provenance.id", ondelete="RESTRICT"), nullable=False),
        sa.CheckConstraint(
            "relation_type IN ('compatible','requires_accessory','incompatible',"
            "'alternative_equivalent','voltage_mismatch','pin_conflict')",
            name="ck_product_compat_valid_relation_type",
        ),
    )
    op.create_index("ix_product_compat_source_rel", "product_compatibility", ["source_variant_id", "relation_type"])

    # 29. software_requirements
    op.create_table(
        "software_requirements",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("software_slug", sa.String(120), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("min_specs", _JSONB, nullable=False, server_default="{}"),
        sa.Column("recommended_specs", _JSONB, nullable=False, server_default="{}"),
        sa.Column("branch_tags", postgresql.ARRAY(sa.String(32)), nullable=False, server_default="{}"),
        sa.Column("provenance_id", _UUID, sa.ForeignKey("source_provenance.id", ondelete="RESTRICT"), nullable=False),
    )
    op.create_index("ix_software_reqs_branch_tags", "software_requirements", ["branch_tags"], postgresql_using="gin")

    # 30. projects
    op.create_table(
        "projects",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("branch_id", _UUID, sa.ForeignKey("branches.id", ondelete="SET NULL")),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("is_template", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("status", sa.String(32), nullable=False, server_default="draft"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_projects_user", "projects", ["user_id"])
    op.create_index("ix_projects_template", "projects", ["is_template"])

    # 31. project_components
    op.create_table(
        "project_components",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("project_id", _UUID, sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="SET NULL")),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("slot_role", sa.String(80), nullable=False),
        sa.Column("auto_added_accessory", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("unmatched_label", sa.String(200)),
        sa.CheckConstraint("quantity > 0", name="ck_project_components_positive_quantity"),
    )
    op.create_index("ix_project_components_project", "project_components", ["project_id"])

    # 32. budgets
    op.create_table(
        "budgets",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("semester_number", sa.SmallInteger(), sa.ForeignKey("semesters.number", ondelete="RESTRICT"), nullable=False),
        sa.Column("total_cap_inr", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False, server_default="INR"),
        sa.Column("category_allocations", _JSONB, nullable=False, server_default="{}"),
        sa.UniqueConstraint("user_id", "semester_number", name="uq_budgets_user_semester"),
        sa.CheckConstraint("total_cap_inr >= 0", name="ck_budgets_non_negative_cap"),
    )
    op.create_index("ix_budgets_user", "budgets", ["user_id"])

    # 33. shopping_lists
    op.create_table(
        "shopping_lists",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("list_type", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("list_type IN ('semester','project','custom')", name="ck_shopping_lists_valid_list_type"),
    )
    op.create_index("ix_shopping_lists_user", "shopping_lists", ["user_id"])

    # 34. shopping_list_items
    op.create_table(
        "shopping_list_items",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("shopping_list_id", _UUID, sa.ForeignKey("shopping_lists.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("selected_offer_id", _UUID, sa.ForeignKey("offers.id", ondelete="SET NULL")),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("acquisition_mode", sa.String(24), nullable=False, server_default="buy_new"),
        sa.Column("status", sa.String(24), nullable=False, server_default="planned"),
        sa.CheckConstraint("quantity > 0", name="ck_shopping_list_items_positive_quantity"),
        sa.CheckConstraint(
            "acquisition_mode IN ('buy_new','buy_used','rent','share','group_buy')",
            name="ck_shopping_list_items_valid_acquisition_mode",
        ),
    )
    op.create_index("ix_shopping_list_items_list", "shopping_list_items", ["shopping_list_id"])

    # 35. discounts
    op.create_table(
        "discounts",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("brand_id", _UUID, sa.ForeignKey("brands.id", ondelete="SET NULL")),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="SET NULL")),
        sa.Column("provenance_id", _UUID, sa.ForeignKey("source_provenance.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("discount_type", sa.String(64), nullable=False),
        sa.Column("value_text", sa.String(160), nullable=False),
        sa.Column("requires_college_verification", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("region", sa.String(16), nullable=False, server_default="IN"),
        sa.Column("official_url", sa.Text(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_discounts_expires_verification", "discounts", ["expires_at", "requires_college_verification"])

    # 36. marketplace_listings
    op.create_table(
        "marketplace_listings",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("seller_user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("college_id", _UUID, sa.ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="SET NULL")),
        sa.Column("category_id", _UUID, sa.ForeignKey("product_categories.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("listing_type", sa.String(32), nullable=False),
        sa.Column("condition_grade", sa.CHAR(1), nullable=False),
        sa.Column("condition_checklist", _JSONB, nullable=False, server_default="{}"),
        sa.Column("price_inr", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("desired_trade_category", sa.String(120)),
        sa.Column("title", sa.String(220), nullable=False),
        sa.Column("description", sa.Text()),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "listing_type IN ('sale_used','exchange','share','rental','subscription_box_preview')",
            name="ck_listings_valid_listing_type",
        ),
        sa.CheckConstraint("condition_grade IN ('A','B','C','D')", name="ck_listings_valid_condition_grade"),
    )
    op.create_index("ix_listings_college_type_status", "marketplace_listings", ["college_id", "listing_type", "status"])
    op.create_index("ix_listings_category_price", "marketplace_listings", ["category_id", "price_inr"])

    # 37. rentals
    op.create_table(
        "rentals",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("listing_id", _UUID, sa.ForeignKey("marketplace_listings.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("daily_rate_inr", sa.Numeric(12, 2)),
        sa.Column("weekly_rate_inr", sa.Numeric(12, 2)),
        sa.Column("semester_rate_inr", sa.Numeric(12, 2)),
        sa.Column("deposit_inr", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("available_range", postgresql.DATERANGE(), nullable=False),
    )
    op.create_index("ix_rentals_available_range", "rentals", ["available_range"], postgresql_using="gist")

    # 38. group_buys
    op.create_table(
        "group_buys",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("college_id", _UUID, sa.ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("moq", sa.Integer(), nullable=False),
        sa.Column("max_participants", sa.Integer(), nullable=False),
        sa.Column("tier_price_inr", sa.Numeric(12, 2), nullable=False),
        sa.Column("price_confirmed", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("deadline_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="open"),
        sa.CheckConstraint("moq > 0", name="ck_group_buys_positive_moq"),
        sa.CheckConstraint("max_participants >= moq", name="ck_group_buys_valid_max_participants"),
    )
    op.create_index("ix_group_buys_college_status_deadline", "group_buys", ["college_id", "status", "deadline_at"])

    # 39. group_buy_pledges
    op.create_table(
        "group_buy_pledges",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("group_buy_id", _UUID, sa.ForeignKey("group_buys.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("pledged_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("group_buy_id", "user_id", name="uq_group_buy_pledges_member"),
    )
    op.create_index("ix_group_buy_pledges_buy", "group_buy_pledges", ["group_buy_id"])

    # 40. lab_assets
    op.create_table(
        "lab_assets",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("college_id", _UUID, sa.ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False),
        sa.Column("name", sa.String(180), nullable=False),
        sa.Column("asset_type", sa.String(80), nullable=False),
        sa.Column("location", sa.String(160)),
        sa.Column("max_weekly_hours_per_student", sa.SmallInteger(), nullable=False, server_default="4"),
        sa.Column("requires_approval", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
    )
    op.create_index("ix_lab_assets_college_active", "lab_assets", ["college_id", "is_active"])

    # 41. equipment_bookings (PostgreSQL EXCLUDE USING gist prevents double-booking)
    op.create_table(
        "equipment_bookings",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("college_id", _UUID, sa.ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False),
        sa.Column("lab_asset_id", _UUID, sa.ForeignKey("lab_assets.id", ondelete="CASCADE"), nullable=False),
        sa.Column("approved_by_user_id", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("slot_range", postgresql.TSTZRANGE(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="pending"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected','cancelled','completed')",
            name="ck_equipment_bookings_valid_status",
        ),
        postgresql.ExcludeConstraint(
            ("lab_asset_id", "="),
            ("slot_range", "&&"),
            where="status IN ('pending','approved')",
            using="gist",
            name="ex_equipment_bookings_no_overlap",
        ),
    )

    # 42. price_alerts
    op.create_table(
        "price_alerts",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("target_price_inr", sa.Numeric(12, 2)),
        sa.Column("drop_pct_threshold", sa.Numeric(5, 2)),
        sa.Column("cooldown_hours", sa.Integer(), nullable=False, server_default="24"),
        sa.Column("last_triggered_at", sa.DateTime(timezone=True)),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default="true"),
    )
    op.create_index("ix_price_alerts_variant_active", "price_alerts", ["variant_id", "is_active"])

    # 43. notifications
    op.create_table(
        "notifications",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("notif_type", sa.String(64), nullable=False),
        sa.Column("title", sa.String(220), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("payload", _JSONB, nullable=False, server_default="{}"),
        sa.Column("channel", sa.String(32), nullable=False, server_default="in_app"),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_notifications_user_read_created", "notifications", ["user_id", "read_at", "created_at"])

    # 44. maintenance_schedules
    op.create_table(
        "maintenance_schedules",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("variant_id", _UUID, sa.ForeignKey("product_variants.id", ondelete="CASCADE"), nullable=False),
        sa.Column("task_title", sa.String(200), nullable=False),
        sa.Column("interval_days", sa.Integer(), nullable=False),
        sa.Column("next_due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("is_muted", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("last_completed_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_maintenance_muted_due", "maintenance_schedules", ["is_muted", "next_due_at"])

    # 45. id_verification_requests
    op.create_table(
        "id_verification_requests",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("user_id", _UUID, sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("college_id", _UUID, sa.ForeignKey("colleges.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("reviewed_by_id", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("ephemeral_object_key", sa.String(512)),
        sa.Column("id_hash", sa.String(128), nullable=False),
        sa.Column("status", sa.String(32), nullable=False, server_default="pending"),
        sa.Column("expires_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint(
            "status IN ('pending','approved','rejected','expired')",
            name="ck_id_verifications_valid_status",
        ),
    )
    op.create_index("ix_id_verifications_status_created", "id_verification_requests", ["status", "created_at"])

    # 46. audit_logs (append-only)
    op.create_table(
        "audit_logs",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("actor_user_id", _UUID, sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("action", sa.String(120), nullable=False),
        sa.Column("resource_type", sa.String(80), nullable=False),
        sa.Column("resource_id", sa.String(128), nullable=False),
        sa.Column("ip_hash", sa.String(128)),
        sa.Column("metadata", _JSONB, nullable=False, server_default="{}"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_audit_logs_created_brin", "audit_logs", ["created_at"], postgresql_using="brin")
    op.create_index("ix_audit_logs_resource", "audit_logs", ["resource_type", "resource_id"])


def downgrade() -> None:
    # Drop all 46 tables in strict reverse topological dependency order.
    tables = [
        "audit_logs",
        "id_verification_requests",
        "maintenance_schedules",
        "notifications",
        "price_alerts",
        "equipment_bookings",
        "lab_assets",
        "group_buy_pledges",
        "group_buys",
        "rentals",
        "marketplace_listings",
        "discounts",
        "shopping_list_items",
        "shopping_lists",
        "budgets",
        "project_components",
        "projects",
        "software_requirements",
        "product_compatibility",
        "recommendation_explanations",
        "recommendations",
        "brand_reliability_stats",
        "student_experiences",
        "review_authenticity_assessments",
        "reviews",
        "review_sources",
        "price_history",
        "offers",
        "sellers",
        "product_media",
        "product_specifications",
        "source_provenance",
        "product_variants",
        "student_checklist_items",
        "academic_resources",
        "products",
        "brands",
        "product_categories",
        "courses",
        "subjects",
        "semesters",
        "college_branches",
        "student_profiles",
        "branches",
        "colleges",
        "users",
    ]
    for table_name in tables:
        op.drop_table(table_name)
