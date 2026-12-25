"""S7 API router — Deterministic Engineering Compatibility Solver."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.compatibility import service
from app.modules.compatibility.profiles import SOFTWARE_PROFILES, profile_to_dict
from app.modules.compatibility.schemas import (
    EvaluateHardwarePairRequest,
    EvaluateVariantRequest,
)
from app.modules.compatibility.solver import evaluate_electrical_pair

DESCRIPTOR = ModuleDescriptor(
    code="S7",
    name="Compatibility Checking",
    package="compatibility",
    target_phase=6,
    status="implemented",
    summary="Deterministic electrical, bus/pin, OS/architecture, CUDA, and engineering software solver.",
)

router = build_module_router(DESCRIPTOR, prefix="/compatibility")


def _envelope(data: Any, request: Request) -> dict[str, Any]:
    return {
        "data": data,
        "meta": {
            "request_id": getattr(request.state, "request_id", None),
            "currency": "INR",
            "generated_at": datetime.now(UTC).isoformat(),
        },
    }


@router.get(
    "/software",
    summary="List versioned engineering software requirement profiles with provenance",
    dependencies=[Depends(rate_limit_ip("compat_software_list", 120, 60))],
)
async def list_software_profiles(request: Request) -> dict[str, Any]:
    items = [profile_to_dict(p) for p in SOFTWARE_PROFILES.values()]
    return _envelope(items, request)


@router.post(
    "/evaluate-variant",
    summary="Evaluate a product variant or custom hardware spec against engineering software profiles",
    dependencies=[Depends(rate_limit_ip("compat_eval_variant", 60, 60))],
)
async def evaluate_variant(
    payload: EvaluateVariantRequest,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await service.evaluate_variant_compatibility(
        db,
        variant_id=payload.variant_id,
        software_slugs=payload.software_slugs,
        override_specs=payload.override_specs,
    )
    return _envelope(result.model_dump(mode="json"), request)


@router.post(
    "/evaluate-hardware-pair",
    summary="Check logic-voltage & current compatibility between two electronic components",
    dependencies=[Depends(rate_limit_ip("compat_eval_hw", 60, 60))],
)
async def evaluate_hardware_pair(
    payload: EvaluateHardwarePairRequest,
    request: Request,
) -> dict[str, Any]:
    result = evaluate_electrical_pair(
        source_name=payload.source_name,
        source_logic_v=payload.source_logic_v,
        target_name=payload.target_name,
        target_logic_v=payload.target_logic_v,
        source_max_ma=payload.source_max_ma,
        target_draw_ma=payload.target_draw_ma,
    )
    return _envelope(result, request)
