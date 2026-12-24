"""S9 API router (Phase 2 foundation stub)."""

from __future__ import annotations

from app.modules._base import ModuleDescriptor, build_module_router

DESCRIPTOR = ModuleDescriptor(
    code="S9",
    name="AI Assistant",
    package="ai_assistant",
    target_phase=7,
    status="scaffolded",
    summary="Interchangeable LLMProvider (Gemini cloud + Ollama local), RAG, and numeric verifier.",
)

router = build_module_router(DESCRIPTOR, prefix="/assistant")
