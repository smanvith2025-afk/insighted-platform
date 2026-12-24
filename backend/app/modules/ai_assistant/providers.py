"""Interchangeable LLMProvider interface (Decision #8: Gemini cloud + Ollama local fallback).

Phase 2 defines contracts only — zero live external or paid API calls are made here.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

from app.core.config import Settings


class LLMProvider(ABC):
    """Provider-agnostic LLM contract used by S9 AI Assistant."""

    provider_name: str

    @abstractmethod
    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
    ) -> dict[str, Any]:
        """Generate structured JSON conforming to `json_schema`."""

    @abstractmethod
    async def stream_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        """Stream response tokens asynchronously."""
        yield ""  # pragma: no cover


class GeminiProvider(LLMProvider):
    """Google Gemini API adapter (Phase 7 implementation; disabled without explicit key)."""

    provider_name = "gemini"

    def __init__(self, api_key: str, model: str) -> None:
        self.api_key = api_key
        self.model = model

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
    ) -> dict[str, Any]:
        raise NotImplementedError("GeminiProvider execution is scheduled for Phase 7.")

    async def stream_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        raise NotImplementedError("GeminiProvider streaming is scheduled for Phase 7.")
        yield ""  # pragma: no cover


class OllamaProvider(LLMProvider):
    """Local Ollama fallback adapter (zero-cost offline dev/CI)."""

    provider_name = "ollama"

    def __init__(self, base_url: str, model: str) -> None:
        self.base_url = base_url
        self.model = model

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
    ) -> dict[str, Any]:
        raise NotImplementedError("OllamaProvider execution is scheduled for Phase 7.")

    async def stream_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        raise NotImplementedError("OllamaProvider streaming is scheduled for Phase 7.")
        yield ""  # pragma: no cover


def build_llm_provider(cfg: Settings) -> LLMProvider:
    """Factory returning the configured interchangeable LLMProvider."""
    if cfg.llm_provider == "gemini":
        return GeminiProvider(api_key=cfg.gemini_api_key, model=cfg.gemini_model)
    return OllamaProvider(base_url=cfg.ollama_base_url, model=cfg.ollama_model)
