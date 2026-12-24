"""S13 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S13",
    name="Analytics & Explainability",
    package="analytics_explainability",
    target_phase=5,
    status="scaffolded",
    summary="Audit logs, ML calibration metrics, connector health, and lifespan estimates.",
)

router = build_module_router(DESCRIPTOR, prefix="/admin")
