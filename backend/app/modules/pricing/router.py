"""S4 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S4",
    name="Seller & Price Intelligence",
    package="pricing",
    target_phase=4,
    status="scaffolded",
    summary="Free/authorized price adapters, immutable price_history, TAC, and price states.",
)

router = build_module_router(DESCRIPTOR, prefix="/pricing")
