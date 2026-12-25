"""Open-World Product Intelligence schema: families, generations, pro reviews, benchmarks, topic sentiment.

Revision ID: 20261226_0009
Revises: 20261225_0008
Create Date: 2026-12-26 01:08:00

Additive reversible migration extending `products`, `product_variants`, and `reviews`,
and adding 3 tables (66 -> 69 application tables):
- #67 `professional_reviews`
- #68 `benchmark_measurements`
- #69 `review_topic_sentiments`
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261226_0009"
down_revision: str | None = "20261225_0008"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    # 1. Extend products with normalized product family identity
    op.add_column("products", sa.Column("family_slug", sa.String(length=160), nullable=True))
    op.add_column("products", sa.Column("family_name", sa.String(length=200), nullable=True))
    op.create_index("ix_products_family_slug", "products", ["family_slug"], unique=False)

    # Backfill family identity cleanly for existing catalog products (no fabricated data)
    op.execute(
        """
        UPDATE products
        SET family_slug = slug,
            family_name = title
        WHERE family_slug IS NULL
        """
    )

    # 2. Extend product_variants with generation year, explicit identity status, and primary image URL
    op.add_column("product_variants", sa.Column("generation_year", sa.SmallInteger(), nullable=True))
    op.add_column(
        "product_variants",
        sa.Column(
            "identity_status",
            sa.String(length=32),
            nullable=False,
            server_default="verified",
        ),
    )
    op.add_column("product_variants", sa.Column("primary_image_url", sa.Text(), nullable=True))
    op.create_check_constraint(
        "ck_product_variants_identity_status",
        "product_variants",
        "identity_status IN ('verified','uncertain','family_placeholder')",
    )

    # 3. Extend reviews with configuration-match tracking, source URL, external ID, and dedup cluster
    op.add_column(
        "reviews",
        sa.Column(
            "config_match_level",
            sa.String(length=24),
            nullable=False,
            server_default="exact_configuration",
        ),
    )
    op.add_column("reviews", sa.Column("source_url", sa.Text(), nullable=True))
    op.add_column("reviews", sa.Column("external_review_id", sa.String(length=160), nullable=True))
    op.add_column("reviews", sa.Column("dedup_cluster_hash", sa.String(length=64), nullable=True))
    op.create_check_constraint(
        "ck_reviews_config_match_level",
        "reviews",
        "config_match_level IN ('exact_configuration','family_level')",
    )
    op.create_index("ix_reviews_dedup_cluster", "reviews", ["dedup_cluster_hash"], unique=False)

    # 4. #67 professional_reviews
    op.create_table(
        "professional_reviews",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "product_id",
            _UUID,
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "variant_id",
            _UUID,
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "config_match_level",
            sa.String(length=24),
            nullable=False,
            server_default="exact_configuration",
        ),
        sa.Column("publication", sa.String(length=120), nullable=False),
        sa.Column("author", sa.String(length=160), nullable=True),
        sa.Column("headline", sa.String(length=400), nullable=False),
        sa.Column("summary", sa.Text(), nullable=True),
        sa.Column("review_url", sa.Text(), nullable=False),
        sa.Column("review_url_hash", sa.String(length=64), nullable=False),
        sa.Column("score_value", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("score_scale", sa.Numeric(precision=6, scale=2), nullable=True),
        sa.Column("pros_json", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("cons_json", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "provenance_id",
            _UUID,
            sa.ForeignKey("source_provenance.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "config_match_level IN ('exact_configuration','family_level')",
            name="ck_pro_reviews_config_match",
        ),
        sa.UniqueConstraint("product_id", "review_url_hash", name="uq_pro_reviews_product_url_hash"),
    )
    op.create_index("ix_pro_reviews_variant", "professional_reviews", ["variant_id"], unique=False)
    op.create_index("ix_pro_reviews_pub", "professional_reviews", ["publication"], unique=False)

    # 5. #68 benchmark_measurements
    op.create_table(
        "benchmark_measurements",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "variant_id",
            _UUID,
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "professional_review_id",
            _UUID,
            sa.ForeignKey("professional_reviews.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("metric_name", sa.String(length=160), nullable=False),
        sa.Column("value_numeric", sa.Numeric(precision=16, scale=4), nullable=True),
        sa.Column("value_text", sa.Text(), nullable=True),
        sa.Column("unit", sa.String(length=32), nullable=True),
        sa.Column("test_methodology", sa.Text(), nullable=True),
        sa.Column(
            "is_independently_measured",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
        sa.Column("source_name", sa.String(length=120), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "provenance_id",
            _UUID,
            sa.ForeignKey("source_provenance.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "category IN ('cpu','gpu','gaming','battery','display','thermals','noise','portability')",
            name="ck_benchmarks_category",
        ),
        sa.UniqueConstraint(
            "variant_id",
            "metric_name",
            "source_name",
            name="uq_benchmarks_variant_metric_source",
        ),
    )
    op.create_index(
        "ix_benchmarks_variant_category", "benchmark_measurements", ["variant_id", "category"], unique=False
    )

    # 6. #69 review_topic_sentiments
    op.create_table(
        "review_topic_sentiments",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "variant_id",
            _UUID,
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            _UUID,
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("topic", sa.String(length=32), nullable=False),
        sa.Column("positive_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("negative_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("mixed_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("recurring_praise_json", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("recurring_complaints_json", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("sample_excerpts_json", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column(
            "config_match_level",
            sa.String(length=24),
            nullable=False,
            server_default="exact_configuration",
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "topic IN ('display','performance','battery','thermals','fan_noise','keyboard',"
            "'build_quality','portability','gaming','programming','reliability','customer_support')",
            name="ck_topic_sentiment_topic",
        ),
        sa.CheckConstraint(
            "config_match_level IN ('exact_configuration','family_level')",
            name="ck_topic_sentiment_match",
        ),
        sa.UniqueConstraint("variant_id", "topic", name="uq_topic_sentiment_variant_topic"),
    )
    op.create_index("ix_topic_sentiment_product", "review_topic_sentiments", ["product_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_topic_sentiment_product", table_name="review_topic_sentiments")
    op.drop_table("review_topic_sentiments")

    op.drop_index("ix_benchmarks_variant_category", table_name="benchmark_measurements")
    op.drop_table("benchmark_measurements")

    op.drop_index("ix_pro_reviews_pub", table_name="professional_reviews")
    op.drop_index("ix_pro_reviews_variant", table_name="professional_reviews")
    op.drop_table("professional_reviews")

    op.drop_index("ix_reviews_dedup_cluster", table_name="reviews")
    op.drop_constraint("ck_reviews_config_match_level", "reviews", type_="check")
    op.drop_column("reviews", "dedup_cluster_hash")
    op.drop_column("reviews", "external_review_id")
    op.drop_column("reviews", "source_url")
    op.drop_column("reviews", "config_match_level")

    op.drop_constraint("ck_product_variants_identity_status", "product_variants", type_="check")
    op.drop_column("product_variants", "primary_image_url")
    op.drop_column("product_variants", "identity_status")
    op.drop_column("product_variants", "generation_year")

    op.drop_index("ix_products_family_slug", table_name="products")
    op.drop_column("products", "family_name")
    op.drop_column("products", "family_slug")
