"""S8 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S8",
    name="Recommendation & Ranking",
    package="recommendations",
    target_phase=7,
    status="scaffolded",
    summary="Configurable MCDA ranking, banded confidence, and 9-field explanations.",
)

router = build_module_router(DESCRIPTOR, prefix="/recommendations")
