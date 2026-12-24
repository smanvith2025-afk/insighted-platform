"""S12 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S12",
    name="Notifications & Reminders",
    package="notifications",
    target_phase=4,
    status="scaffolded",
    summary="Price-drop alerts, maintenance reminders, and notification inbox.",
)

router = build_module_router(DESCRIPTOR, prefix="/notifications")
