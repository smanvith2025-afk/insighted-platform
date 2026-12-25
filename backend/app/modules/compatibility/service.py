"""S7 Compatibility Checking service."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.compatibility.profiles import SOFTWARE_PROFILES
from app.modules.compatibility.schemas import (
    CompatibilityEvaluationDTO,
    EvaluateVariantResponseDTO,
    RuleCheckDTO,
)
from app.modules.compatibility.solver import (
    CompatibilityVerdict,
    evaluate_hardware_against_software,
)
from app.modules.discovery.models import ProductVariant
from app.modules.specifications.models import ProductSpecification


async def load_variant_spec_dict(db: AsyncSession, variant_id: uuid.UUID) -> dict[str, str]:
    variant = await db.get(ProductVariant, variant_id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found.")
    rows = (
        (
            await db.execute(
                select(ProductSpecification).where(ProductSpecification.variant_id == variant_id)
            )
        )
        .scalars()
        .all()
    )
    specs: dict[str, str] = {}
    for row in rows:
        if row.value_text:
            specs[row.attr_key] = row.value_text
        elif row.value_numeric is not None:
            unit = f" {row.unit}" if row.unit else ""
            specs[row.attr_key] = f"{row.value_numeric.normalize():f}{unit}"
        elif row.value_bool is not None:
            specs[row.attr_key] = "true" if row.value_bool else "false"
    # Merge explicit variant differentiators when not already present
    for k, v in (variant.differentiators or {}).items():
        if k not in specs and v is not None:
            specs[str(k)] = str(v)
    return specs


async def evaluate_variant_compatibility(
    db: AsyncSession,
    *,
    variant_id: uuid.UUID | None,
    software_slugs: list[str],
    override_specs: dict[str, str],
) -> EvaluateVariantResponseDTO:
    specs: dict[str, Any] = {}
    if variant_id is not None:
        specs.update(await load_variant_spec_dict(db, variant_id))
    for k, v in override_specs.items():
        if v and v.strip():
            specs[k.strip().lower()] = v.strip()

    evaluations: list[CompatibilityEvaluationDTO] = []
    for slug in software_slugs:
        profile = SOFTWARE_PROFILES.get(slug.strip().lower())
        if profile is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Unknown software requirement profile: {slug}",
            )
        res = evaluate_hardware_against_software(specs, profile)
        evaluations.append(
            CompatibilityEvaluationDTO(
                software_slug=res.software_slug,
                software_name=res.software_name,
                software_version=res.software_version,
                verdict=res.verdict,
                score=res.score,
                checks=[
                    RuleCheckDTO(
                        rule_id=c.rule_id,
                        severity=c.severity,
                        status=c.status,
                        measured_value=c.measured_value,
                        required_value=c.required_value,
                        explanation=c.explanation,
                    )
                    for c in res.checks
                ],
                missing_specs=res.missing_specs,
                limitations=res.limitations,
                provenance_note=res.provenance_note,
            )
        )

    verdicts = {e.verdict for e in evaluations}
    if "incompatible" in verdicts:
        overall: CompatibilityVerdict = "incompatible"
    elif "insufficient_evidence" in verdicts:
        overall = "insufficient_evidence"
    elif "compatible_with_limitations" in verdicts:
        overall = "compatible_with_limitations"
    else:
        overall = "compatible"

    return EvaluateVariantResponseDTO(
        variant_id=variant_id,
        specs_evaluated=specs,
        overall_verdict=overall,
        evaluations=evaluations,
    )
