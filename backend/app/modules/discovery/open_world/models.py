"""ORM models for Open-World Product Discovery (#59-#62)."""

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


class DiscoverySource(Base):
    """Capability, permission, and operational health registry for discovery sources (#59)."""

    __tablename__ = "discovery_sources"
    __table_args__ = (
        CheckConstraint(
            "source_category IN ('manufacturer','retailer','marketplace','spec_catalog',"
            "'search_index','affiliate_network','community')",
            name="ck_discovery_sources_category",
        ),
        CheckConstraint(
            "discovery_method IN ('sitemap','catalog_api','search_api','affiliate_feed',"
            "'structured_page','browser_rendered','community_report')",
            name="ck_discovery_sources_discovery_method",
        ),
        CheckConstraint(
            "extraction_method IN ('json_api','xml_feed','json_ld','schema_org','opengraph',"
            "'dom_static','playwright_browser','llm_assisted')",
            name="ck_discovery_sources_extraction_method",
        ),
        CheckConstraint(
            "permission_status IN ('permitted','restricted','approval_required','unverified')",
            name="ck_discovery_sources_permission",
        ),
        CheckConstraint(
            "terms_review_status IN ('approved','restricted_by_tos','pending_review')",
            name="ck_discovery_sources_terms",
        ),
        CheckConstraint(
            "robots_policy_status IN ('allowed','partially_restricted','disallowed','unchecked')",
            name="ck_discovery_sources_robots",
        ),
        CheckConstraint(
            "activation_status IN ('enabled','disabled','approval_required','restricted',"
            "'unavailable','temporarily_failed')",
            name="ck_discovery_sources_activation",
        ),
        CheckConstraint(
            "health_status IN ('healthy','degraded','failing','unknown')",
            name="ck_discovery_sources_health",
        ),
        CheckConstraint(
            "rpm_limit >= 1 AND daily_limit >= 1 AND freshness_ttl_minutes >= 0",
            name="ck_discovery_sources_limits",
        ),
        Index("ix_discovery_sources_status_cat", "activation_status", "source_category"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    source_key: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(160), nullable=False)
    domain: Mapped[str] = mapped_column(String(255), nullable=False)
    allowed_hosts: Mapped[list[str]] = mapped_column(JSONB, nullable=False, server_default="[]")
    source_category: Mapped[str] = mapped_column(String(40), nullable=False)
    discovery_method: Mapped[str] = mapped_column(String(40), nullable=False)
    extraction_method: Mapped[str] = mapped_column(String(40), nullable=False)
    permission_status: Mapped[str] = mapped_column(String(32), nullable=False)
    terms_review_status: Mapped[str] = mapped_column(String(32), nullable=False)
    robots_policy_status: Mapped[str] = mapped_column(String(32), nullable=False)
    api_feed_available: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    browser_required: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    supports_product_info: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    supports_offers: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    supports_prices: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    rpm_limit: Mapped[int] = mapped_column(Integer, nullable=False, server_default="20")
    daily_limit: Mapped[int] = mapped_column(Integer, nullable=False, server_default="500")
    freshness_ttl_minutes: Mapped[int] = mapped_column(Integer, nullable=False, server_default="60")
    activation_status: Mapped[str] = mapped_column(String(32), nullable=False)
    health_status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="unknown")
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_reason: Mapped[str | None] = mapped_column(Text)
    attribution_requirement: Mapped[str | None] = mapped_column(Text)
    retention_policy_note: Mapped[str | None] = mapped_column(Text)
    geo_market: Mapped[str] = mapped_column(String(16), nullable=False, server_default="IN")
    notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DiscoveryJob(Base):
    """Real-time open-world discovery orchestration job (#60)."""

    __tablename__ = "discovery_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued','running','partial','completed','failed')",
            name="ck_discovery_jobs_status",
        ),
        CheckConstraint("estimated_cost_usd >= 0", name="ck_discovery_jobs_cost_nonneg"),
        Index("ix_discovery_jobs_query_hash", "query_hash", "created_at"),
        Index("ix_discovery_jobs_status", "status", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    raw_query: Mapped[str] = mapped_column(String(300), nullable=False)
    normalized_query: Mapped[str] = mapped_column(String(300), nullable=False)
    query_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    parsed_intent_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    category_slug: Mapped[str | None] = mapped_column(String(120))
    market: Mapped[str] = mapped_column(String(16), nullable=False, server_default="IN")
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="queued")
    coverage_assessment_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    sources_attempted_json: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, server_default="[]"
    )
    local_match_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    candidates_discovered: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    candidates_verified: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    candidates_quarantined: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    candidates_rejected: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    canonical_products_created: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    canonical_variants_matched: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    offers_enriched: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    estimated_cost_usd: Mapped[Decimal] = mapped_column(
        Numeric(10, 6), nullable=False, server_default="0"
    )
    cache_hit: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    error_summary: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DiscoveryCandidate(Base):
    """Quarantinable intermediate product candidate before canonical integration (#61)."""

    __tablename__ = "discovery_candidates"
    __table_args__ = (
        UniqueConstraint(
            "source_id",
            "source_url_hash",
            "payload_hash",
            name="uq_discovery_candidates_source_url_payload",
        ),
        CheckConstraint(
            "lifecycle_state IN ('discovered','extraction_pending','extracted','identity_pending',"
            "'identity_resolved','evidence_pending','verified','duplicate','quarantined',"
            "'rejected','integrated','failed')",
            name="ck_discovery_candidates_lifecycle",
        ),
        CheckConstraint(
            "verification_status IN ('pending','verified','conflicted','insufficient_evidence','rejected')",
            name="ck_discovery_candidates_verification",
        ),
        CheckConstraint(
            "extraction_confidence IS NULL OR (extraction_confidence >= 0 AND extraction_confidence <= 1)",
            name="ck_discovery_candidates_confidence",
        ),
        Index("ix_discovery_candidates_job", "job_id"),
        Index("ix_discovery_candidates_state", "lifecycle_state", "discovered_at"),
        Index("ix_discovery_candidates_variant", "canonical_variant_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("discovery_jobs.id", ondelete="SET NULL")
    )
    source_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("discovery_sources.id", ondelete="RESTRICT"), nullable=False
    )
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    source_url_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    discovery_query: Mapped[str] = mapped_column(String(300), nullable=False)
    discovered_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    lifecycle_state: Mapped[str] = mapped_column(String(32), nullable=False, server_default="discovered")
    extracted_brand: Mapped[str | None] = mapped_column(String(160))
    product_title: Mapped[str] = mapped_column(String(500), nullable=False)
    model_number: Mapped[str | None] = mapped_column(String(120))
    sku: Mapped[str | None] = mapped_column(String(120))
    gtin: Mapped[str | None] = mapped_column(String(64))
    configuration_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    specifications_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    raw_evidence_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    payload_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    extraction_confidence: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    verification_status: Mapped[str] = mapped_column(String(32), nullable=False, server_default="pending")
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    failure_classification: Mapped[str | None] = mapped_column(String(64))
    provenance_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("source_provenance.id", ondelete="SET NULL")
    )
    canonical_product_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL")
    )
    canonical_variant_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SpecificationEvidence(Base):
    """Attribute-level specification evidence & conflict audit trail (#62)."""

    __tablename__ = "specification_evidence"
    __table_args__ = (
        CheckConstraint(
            "evidence_type IN ('manufacturer_official','open_spec_catalog','authorized_retailer',"
            "'structured_json_ld','schema_org','opengraph','visible_dom','llm_assisted',"
            "'community_observation')",
            name="ck_spec_evidence_type",
        ),
        CheckConstraint(
            "source_hierarchy_rank >= 1 AND source_hierarchy_rank <= 6",
            name="ck_spec_evidence_rank",
        ),
        CheckConstraint(
            "verification_status IN ('verified','unverified','conflicted','superseded')",
            name="ck_spec_evidence_status",
        ),
        CheckConstraint(
            "confidence_grade IN ('high','medium','low')",
            name="ck_spec_evidence_grade",
        ),
        Index("ix_spec_evidence_variant_attr", "variant_id", "attr_key"),
        Index("ix_spec_evidence_candidate", "candidate_id"),
        Index("ix_spec_evidence_dedup_hash", "content_dedup_hash"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    variant_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_variants.id", ondelete="CASCADE")
    )
    candidate_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("discovery_candidates.id", ondelete="CASCADE")
    )
    attr_key: Mapped[str] = mapped_column(String(120), nullable=False)
    normalized_value_text: Mapped[str | None] = mapped_column(Text)
    normalized_value_numeric: Mapped[Decimal | None] = mapped_column(Numeric(16, 4))
    unit: Mapped[str | None] = mapped_column(String(32))
    normalized_value_bool: Mapped[bool | None] = mapped_column(Boolean)
    original_source_value: Mapped[str] = mapped_column(Text, nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("discovery_sources.id", ondelete="RESTRICT"), nullable=False
    )
    provenance_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("source_provenance.id", ondelete="RESTRICT"), nullable=False
    )
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    retrieved_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    evidence_type: Mapped[str] = mapped_column(String(40), nullable=False)
    source_hierarchy_rank: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    content_dedup_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(24), nullable=False, server_default="unverified"
    )
    confidence_grade: Mapped[str] = mapped_column(String(16), nullable=False, server_default="medium")
    conflict_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
