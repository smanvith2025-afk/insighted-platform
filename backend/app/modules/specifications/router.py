"""S6 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S6",
    name="Product Specification Management",
    package="specifications",
    target_phase=4,
    status="scaffolded",
    summary="Canonical SI attributes, datasheets, glossary, and source provenance.",
)

router = build_module_router(DESCRIPTOR, prefix="/specs")
