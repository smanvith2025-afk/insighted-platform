"""S7 Compatibility Checking ORM models (#28 product_compatibility, #29 software_requirements)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.ids import new_uuid7


class ProductCompatibility(Base):
    __tablename__ = "product_compatibility"
    __table_args__ = (
        CheckConstraint(
            "relation_type IN ('compatible','requires_accessory','incompatible',"
            "'alternative_equivalent','voltage_mismatch','pin_conflict')",
            name="valid_relation_type",
        ),
        Index("ix_product_compat_source_rel", "source_variant_id", "relation_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    source_variant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_variant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    relation_type: Mapped[str] = mapped_column(String(40), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(64), nullable=False)
    rule_note: Mapped[str | None] = mapped_column(Text)
    provenance_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("source_provenance.id", ondelete="RESTRICT"),
        nullable=False,
    )


class SoftwareRequirement(Base):
    __tablename__ = "software_requirements"
    __table_args__ = (
        Index("ix_software_reqs_branch_tags", "branch_tags", postgresql_using="gin"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    software_slug: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    min_specs: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    recommended_specs: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    branch_tags: Mapped[list[str]] = mapped_column(
        ARRAY(String(32)), nullable=False, server_default="{}"
    )
    provenance_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("source_provenance.id", ondelete="RESTRICT"),
        nullable=False,
    )
