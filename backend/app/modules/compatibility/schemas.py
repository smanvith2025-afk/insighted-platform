"""S7 Pydantic v2 schemas for Engineering Compatibility Solver."""

from __future__ import annotations

import uuid
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class EvaluateVariantRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_id: uuid.UUID | None = None
    software_slugs: list[str] = Field(min_length=1, max_length=10)
    override_specs: dict[str, str] = Field(default_factory=dict)


class EvaluateHardwarePairRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_name: str = Field(min_length=1, max_length=120)
    source_logic_v: float | None = Field(default=None, gt=0, le=48)
    target_name: str = Field(min_length=1, max_length=120)
    target_logic_v: float | None = Field(default=None, gt=0, le=48)
    source_max_ma: float | None = Field(default=None, gt=0, le=100000)
    target_draw_ma: float | None = Field(default=None, gt=0, le=100000)


class RuleCheckDTO(BaseModel):
    rule_id: str
    severity: Literal["hard", "soft"]
    status: Literal["pass", "warn", "fail", "unknown"]
    measured_value: str | None
    required_value: str
    explanation: str


class CompatibilityEvaluationDTO(BaseModel):
    software_slug: str
    software_name: str
    software_version: str
    verdict: Literal["compatible", "compatible_with_limitations", "incompatible", "insufficient_evidence"]
    score: int | None
    checks: list[RuleCheckDTO]
    missing_specs: list[str]
    limitations: list[str]
    provenance_note: str


class EvaluateVariantResponseDTO(BaseModel):
    variant_id: uuid.UUID | None
    specs_evaluated: dict[str, Any]
    overall_verdict: Literal[
        "compatible", "compatible_with_limitations", "incompatible", "insufficient_evidence"
    ]
    evaluations: list[CompatibilityEvaluationDTO]
