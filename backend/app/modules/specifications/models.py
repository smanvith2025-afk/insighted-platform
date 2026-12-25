"""S6 Product Specification Management ORM models (#15 product_specifications, #17 source_provenance)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.ids import new_uuid7


class SourceProvenance(Base):
    __tablename__ = "source_provenance"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('official_api','affiliate_feed','campus_store_feed','open_library',"
            "'google_books','user_submitted','admin_curated','community_verified',"
            "'open_spec_catalog','manufacturer_public','structured_web','discovery_feed')",
            name="valid_source_type",
        ),
        CheckConstraint(
            "confidence IS NULL OR (confidence >= 0 AND confidence <= 1)",
            name="ck_source_provenance_valid_confidence",
        ),
        Index("ix_source_provenance_provider_fetched", "provider_name", "fetched_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    source_type: Mapped[str] = mapped_column(String(40), nullable=False)
    provider_name: Mapped[str] = mapped_column(String(120), nullable=False)
    external_ref: Mapped[str | None] = mapped_column(String(255))
    source_url: Mapped[str | None] = mapped_column(Text)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    normalization_version: Mapped[str] = mapped_column(String(32), nullable=False, server_default="v1")
    confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    http_status: Mapped[int | None] = mapped_column(SmallInteger)
    provider_request_id: Mapped[str | None] = mapped_column(String(128))


class ProductSpecification(Base):
    __tablename__ = "product_specifications"
    __table_args__ = (
        UniqueConstraint("variant_id", "attr_key", name="uq_product_specs_variant_key"),
        Index("ix_product_specs_attr_numeric", "attr_key", "value_numeric"),
        Index("ix_product_specs_variant", "variant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    variant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    provenance_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("source_provenance.id", ondelete="RESTRICT"),
        nullable=False,
    )
    attr_key: Mapped[str] = mapped_column(String(120), nullable=False)
    value_numeric: Mapped[Decimal | None] = mapped_column(Numeric(16, 4))
    unit: Mapped[str | None] = mapped_column(String(32))
    value_text: Mapped[str | None] = mapped_column(Text)
    value_bool: Mapped[bool | None] = mapped_column(Boolean)
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    has_spec_conflict: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
