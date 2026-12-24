"""S3 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S3",
    name="Product Discovery",
    package="discovery",
    target_phase=4,
    status="scaffolded",
    summary="Product catalog, variants, categories, textbooks, and polymorphic 3D/AR media.",
)

router = build_module_router(DESCRIPTOR, prefix="/discover")
