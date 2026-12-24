"""S10 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S10",
    name="Budget Planning & Kit Builder",
    package="budget",
    target_phase=4,
    status="scaffolded",
    summary="Semester budgets, shopping lists, EMI calculator, and project kit optimization.",
)

router = build_module_router(DESCRIPTOR, prefix="/budget")
