"""S5 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S5",
    name="Review Intelligence",
    package="reviews",
    target_phase=5,
    status="scaffolded",
    summary="Four-tier compliant reviews, ML authenticity + SHAP, and durability evidence.",
)

router = build_module_router(DESCRIPTOR, prefix="/reviews")
