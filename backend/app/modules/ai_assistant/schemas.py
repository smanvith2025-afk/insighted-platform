"""S9 Pydantic v2 schemas for Grounded AI Companion & Prompt-to-BOM."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class AssistantChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=2, max_length=1200)
    software_slugs: list[str] = Field(default_factory=list, max_length=6)
    max_budget_inr: Decimal | None = Field(default=None, gt=0)
    include_unpriced: bool = True


class EvidenceCitationDTO(BaseModel):
    variant_id: str | None = None
    product_slug: str | None = None
    title: str
    model_number: str | None = None
    price_inr: str | None = None
    price_state: str = "unavailable"
    compatibility_verdict: str | None = None
    source_note: str


class NumericVerificationDTO(BaseModel):
    verified: bool
    numbers_checked: list[str]
    unverified_numbers: list[str]


class AssistantChatResponseDTO(BaseModel):
    provider_used: str
    answer: str
    grounding_mode: Literal["retrieved_evidence_only", "llm_grounded"]
    fallback_reason: str | None = None
    citations: list[EvidenceCitationDTO]
    compatibility_summary: list[dict[str, Any]]
    missing_information: list[str]
    numeric_verification: NumericVerificationDTO
    injection_warning: bool = False
    disclaimer: str
    generated_at: datetime


class BomGenerateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    goal: str = Field(min_length=3, max_length=500)
    budget_inr: Decimal = Field(gt=0, le=Decimal("10000000.00"))
    max_items: int = Field(default=6, ge=1, le=12)


class BomItemDTO(BaseModel):
    slot_role: str
    variant_id: str | None = None
    product_slug: str | None = None
    title: str
    model_number: str | None = None
    quantity: int = 1
    unit_price_inr: str | None = None
    price_state: str = "unavailable"
    auto_added_accessory: bool = False
    note: str = ""


class BomGenerateResponseDTO(BaseModel):
    goal: str
    budget_inr: str
    items: list[BomItemDTO]
    known_subtotal_inr: str
    remaining_budget_inr: str
    unpriced_items_count: int
    compatibility_checks: list[dict[str, Any]]
    missing_information: list[str]
    csv_export: str
    disclaimer: str
    generated_at: datetime
