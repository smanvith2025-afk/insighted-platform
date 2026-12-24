"""S7 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S7",
    name="Compatibility Checking",
    package="compatibility",
    target_phase=6,
    status="scaffolded",
    summary="Deterministic electrical, bus/pin, physical, and software constraint solver.",
)

router = build_module_router(DESCRIPTOR, prefix="/compatibility")
