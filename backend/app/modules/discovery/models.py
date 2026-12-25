"""S3 Product Discovery ORM models (#11-#14, #16, #54 seller_product_mappings)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.ids import new_uuid7


class ProductCategory(Base):
    __tablename__ = "product_categories"
    __table_args__ = (Index("ix_product_categories_parent", "parent_id"),)

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_categories.id", ondelete="SET NULL")
    )
    slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    spec_schema_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")


class Brand(Base):
    __tablename__ = "brands"
    __table_args__ = (
        Index(
            "ix_brands_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
        Index(
            "ux_brands_slug",
            "slug",
            unique=True,
            postgresql_where=text("slug IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    name: Mapped[str] = mapped_column(String(160), nullable=False, unique=True)
    slug: Mapped[str | None] = mapped_column(String(160))
    official_url: Mapped[str | None] = mapped_column(Text)
    support_url: Mapped[str | None] = mapped_column(Text)


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        Index(
            "ix_products_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
        Index("ix_products_category_active", "category_id", "is_active"),
        Index("ix_products_search_tsv", "search_tsv", postgresql_using="gin"),
        Index("ix_products_family_slug", "family_slug"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    category_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_categories.id", ondelete="RESTRICT"),
        nullable=False,
    )
    brand_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("brands.id", ondelete="SET NULL")
    )
    slug: Mapped[str] = mapped_column(String(200), nullable=False, unique=True)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    family_slug: Mapped[str | None] = mapped_column(String(160))
    family_name: Mapped[str | None] = mapped_column(String(200))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    is_demo_seed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    search_tsv: Mapped[str | None] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', coalesce(title, '') || ' ' || coalesce(description, ''))",
            persisted=True,
        ),
        nullable=True,
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ProductVariant(Base):
    __tablename__ = "product_variants"
    __table_args__ = (
        Index("ix_product_variants_product", "product_id"),
        Index("ix_product_variants_mpn", "mpn_or_isbn"),
        Index(
            "ix_product_variants_model_number",
            "model_number",
            postgresql_where=text("model_number IS NOT NULL"),
        ),
        Index(
            "ix_product_variants_gtin",
            "gtin",
            postgresql_where=text("gtin IS NOT NULL"),
        ),
        CheckConstraint(
            "identity_status IN ('verified','uncertain','family_placeholder')",
            name="ck_product_variants_identity_status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    product_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    sku_fingerprint: Mapped[str] = mapped_column(String(255), nullable=False, unique=True)
    variant_label: Mapped[str] = mapped_column(String(255), nullable=False)
    differentiators: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    mpn_or_isbn: Mapped[str | None] = mapped_column(String(120))
    gtin: Mapped[str | None] = mapped_column(String(64))
    model_number: Mapped[str | None] = mapped_column(String(120))
    region_code: Mapped[str] = mapped_column(String(16), nullable=False, server_default="IN")
    generation_year: Mapped[int | None] = mapped_column(SmallInteger)
    identity_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="verified")
    primary_image_url: Mapped[str | None] = mapped_column(Text)
    is_demo_seed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class ProductMedia(Base):
    __tablename__ = "product_media"
    __table_args__ = (
        CheckConstraint(
            "media_type IN ('image','datasheet_pdf','model_3d_glb','model_3d_usdz','pinout_svg')",
            name="valid_media_type",
        ),
        Index("ix_product_media_product_type", "product_id", "media_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    product_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("products.id", ondelete="CASCADE"), nullable=False
    )
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="CASCADE")
    )
    media_type: Mapped[str] = mapped_column(String(32), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    license_note: Mapped[str | None] = mapped_column(Text)
    dimensions_cm: Mapped[dict[str, Any] | None] = mapped_column(JSONB)


class SellerProductMapping(Base):
    """External seller/provider SKU mapping & identity quarantine ledger (#54)."""

    __tablename__ = "seller_product_mappings"
    __table_args__ = (
        UniqueConstraint(
            "provider_config_id",
            "seller_id",
            "external_item_id",
            name="uq_seller_product_mappings_provider_seller_ext",
        ),
        CheckConstraint(
            "match_status IN ('exact_match','probable_match','quarantined','rejected','insufficient_evidence')",
            name="ck_seller_product_mappings_valid_status",
        ),
        CheckConstraint(
            "match_confidence IS NULL OR (match_confidence >= 0 AND match_confidence <= 1)",
            name="ck_seller_product_mappings_valid_confidence",
        ),
        Index("ix_seller_product_mappings_status_seen", "match_status", "last_seen_at"),
        Index("ix_seller_product_mappings_canonical", "canonical_variant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    provider_config_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("provider_configs.id", ondelete="RESTRICT"),
        nullable=False,
    )
    seller_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("sellers.id", ondelete="RESTRICT"),
        nullable=False,
    )
    external_item_id: Mapped[str] = mapped_column(String(160), nullable=False)
    external_url: Mapped[str | None] = mapped_column(Text)
    external_url_hash: Mapped[str | None] = mapped_column(String(64))
    canonical_variant_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="SET NULL")
    )
    candidate_variant_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="SET NULL")
    )
    match_status: Mapped[str] = mapped_column(String(32), nullable=False)
    match_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    match_signals: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    raw_title: Mapped[str] = mapped_column(String(500), nullable=False)
    raw_identifiers: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    raw_payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    review_notes: Mapped[str | None] = mapped_column(Text)
    reviewed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
