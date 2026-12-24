"""S1 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S1",
    name="Auth & Student Profiles",
    package="auth_profiles",
    target_phase=3,
    status="scaffolded",
    summary="Identity, Argon2id auth, JWT rotation, institutional email & ephemeral ID verification.",
)

router = build_module_router(DESCRIPTOR, prefix="/auth")
