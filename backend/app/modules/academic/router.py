"""S2 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S2",
    name="Academic Curriculum & Mapping",
    package="academic",
    target_phase=3,
    status="scaffolded",
    summary="Colleges, branches, semesters, courses, checklists, and lookahead DAG.",
)

router = build_module_router(DESCRIPTOR, prefix="/academic")
