"""S5 Review Intelligence ORM models (#21-#25)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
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
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.ids import new_uuid7


class ReviewSource(Base):
    __tablename__ = "review_sources"
    __table_args__ = (
        CheckConstraint(
            "source_type IN ('verified_student','general_customer','expert','manufacturer','marketplace')",
            name="valid_source_type",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    source_type: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    base_trust_weight: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)


class Review(Base):
    __tablename__ = "reviews"
    __table_args__ = (
        CheckConstraint("rating BETWEEN 1 AND 5", name="valid_rating"),
        UniqueConstraint("content_hash", "variant_id", name="uq_reviews_hash_variant"),
        Index("ix_reviews_variant_source", "variant_id", "source_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    variant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("review_sources.id", ondelete="RESTRICT"),
        nullable=False,
    )
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    provenance_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("source_provenance.id", ondelete="RESTRICT"),
        nullable=False,
    )
    rating: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    title: Mapped[str | None] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text, nullable=False)
    verified_purchase: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    reviewed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ReviewAuthenticityAssessment(Base):
    __tablename__ = "review_authenticity_assessments"
    __table_args__ = (
        CheckConstraint(
            "label IN ('likely_genuine','suspicious','insufficient_evidence')",
            name="valid_label",
        ),
        CheckConstraint("confidence BETWEEN 0 AND 1", name="valid_confidence"),
        Index("ix_review_auth_label_conf", "label", "confidence"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    review_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("reviews.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    label: Mapped[str] = mapped_column(String(32), nullable=False)
    confidence: Mapped[Decimal] = mapped_column(Numeric(4, 3), nullable=False)
    shap_drivers: Mapped[list[Any]] = mapped_column(JSONB, nullable=False, server_default="[]")
    model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    disclaimer: Mapped[str] = mapped_column(Text, nullable=False)
    assessed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class StudentExperience(Base):
    __tablename__ = "student_experiences"
    __table_args__ = (
        CheckConstraint("months_owned >= 0", name="non_negative_months"),
        CheckConstraint(
            "endorsement_type IN ('recommended','conditional','avoid')",
            name="valid_endorsement_type",
        ),
        Index("ix_student_exp_variant_months", "variant_id", "months_owned"),
        Index("ix_student_exp_variant_endorse", "variant_id", "endorsement_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    variant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    branch_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("branches.id", ondelete="SET NULL")
    )
    semester_used: Mapped[int | None] = mapped_column(SmallInteger)
    months_owned: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    condition_now: Mapped[str] = mapped_column(String(64), nullable=False)
    failure_occurred: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    failure_component: Mapped[str | None] = mapped_column(String(160))
    endorsement_type: Mapped[str] = mapped_column(String(24), nullable=False)
    pros: Mapped[str | None] = mapped_column(Text)
    cons: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class BrandReliabilityStat(Base):
    __tablename__ = "brand_reliability_stats"

    brand_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("brands.id", ondelete="CASCADE"),
        primary_key=True,
    )
    category_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_categories.id", ondelete="CASCADE"),
        primary_key=True,
    )
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    reliability_band: Mapped[str] = mapped_column(String(40), nullable=False)
    failure_rate_ci: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
