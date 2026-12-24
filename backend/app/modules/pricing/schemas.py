"""S4 Pydantic v2 DTO schemas for Phase 4B provider management, sync, and partner imports."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ProviderTierLiteral = Literal["tier1_free", "tier2_affiliate", "tier3_paid"]
SyncStatusLiteral = Literal["running", "succeeded", "partial", "failed", "rate_limited", "circuit_open"]
IdentifierTypeLiteral = Literal["mpn", "isbn", "sku", "part_number"]


class IdentifierLookupItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id_type: IdentifierTypeLiteral
    value: str = Field(min_length=1, max_length=120)


class ProviderConfigAdminDTO(BaseModel):
    id: uuid.UUID
    provider_key: str
    display_name: str
    provider_tier: str
    source_type: str
    is_enabled: bool
    requires_paid_approval: bool
    credentials_env_prefix: str | None
    credentials_configured: bool
    base_url: str | None
    allowed_hosts: list[str]
    rpm_limit: int | None
    rpm_used: int = 0
    daily_quota_limit: int | None
    daily_quota_cap: int | None = None
    daily_quota_used: int = 0
    live_ttl_minutes: int
    sync_interval_minutes: int | None
    circuit_state: str
    circuit_opened_at: datetime | None
    last_success_at: datetime | None
    last_error_at: datetime | None
    last_error_code: str | None
    updated_at: datetime


class ProviderConfigUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    is_enabled: bool | None = None
    rpm_limit: int | None = Field(default=None, ge=1, le=10000)
    daily_quota_limit: int | None = Field(default=None, ge=1, le=1000000)
    live_ttl_minutes: int | None = Field(default=None, ge=0, le=10080)
    sync_interval_minutes: int | None = Field(default=None, ge=15, le=43200)
    reset_circuit_breaker: bool = False
    paid_approval_confirmed: bool = False


class TriggerSyncRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str | None = Field(default=None, min_length=1, max_length=200)
    identifiers: list[IdentifierLookupItem] = Field(default_factory=list, max_length=50)
    max_pages: int = Field(default=1, ge=1, le=5)
    page_size: int = Field(default=20, ge=1, le=50)


class SyncTriggerResponseDTO(BaseModel):
    sync_run_id: uuid.UUID
    provider_key: str
    celery_task_id: str | None
    status: str


class ProviderSyncRunDTO(BaseModel):
    id: uuid.UUID
    provider_key: str
    trigger_type: str
    triggered_by_id: uuid.UUID | None
    status: str
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int | None
    requests_made: int
    quota_consumed: int
    items_fetched: int
    items_exact_matched: int
    items_quarantined: int
    items_rejected: int
    offers_updated: int
    history_points_added: int
    conflicts_logged: int
    error_summary: str | None
    celery_task_id: str | None


class PartnerRowErrorDTO(BaseModel):
    row_number: int
    field: str
    message: str


class PartnerImportResponseDTO(BaseModel):
    dry_run: bool
    sync_run_id: uuid.UUID | None
    rows_total: int
    rows_exact_matched: int
    rows_quarantined: int
    rows_replayed: int
    rows_rejected: int
    validation_errors: list[PartnerRowErrorDTO]
