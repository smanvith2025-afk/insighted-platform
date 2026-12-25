"""Interchangeable LLMProvider adapters (Decision #8: Gemini cloud + Ollama local fallback).

Safety invariants:
- No external API credentials are mandatory; `is_configured()` returns False unless explicitly enabled.
- Bounded timeouts and retries only on retryable errors (429, 5xx, timeout, connect failures).
- API keys are passed via header (`x-goog-api-key`) and never included in logs or exception strings.
- Injectable `httpx.AsyncBaseTransport` supports deterministic offline unit testing with zero live calls.
"""

from __future__ import annotations

import asyncio
import json
from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Any

import httpx

from app.core.config import Settings


class LLMProviderError(Exception):
    """Typed base error raised by LLM provider adapters."""

    def __init__(self, message: str, *, code: str = "upstream_error", retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class LLMConfigurationError(LLMProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="configuration_error", retryable=False)


class LLMTimeoutError(LLMProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="timeout", retryable=True)


class LLMRateLimitError(LLMProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="rate_limited", retryable=True)


class LLMUpstreamError(LLMProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="upstream_error", retryable=True)


class LLMResponseError(LLMProviderError):
    def __init__(self, message: str) -> None:
        super().__init__(message, code="invalid_response", retryable=False)


class LLMProvider(ABC):
    """Provider-agnostic LLM contract used by S9 AI Assistant."""

    provider_name: str
    model: str

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True only when explicit credentials/opt-in allow live calls."""

    @abstractmethod
    async def generate_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> str:
        """Generate grounded plain-text completion."""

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


def _classify_http_status(provider: str, status_code: int) -> LLMProviderError:
    if status_code in {401, 403}:
        return LLMConfigurationError(f"{provider} rejected authentication (HTTP {status_code}).")
    if status_code == 429:
        return LLMRateLimitError(f"{provider} rate limit exceeded (HTTP 429).")
    if status_code >= 500:
        return LLMUpstreamError(f"{provider} returned server error (HTTP {status_code}).")
    return LLMResponseError(f"{provider} rejected request (HTTP {status_code}).")


async def _post_json_with_retries(
    *,
    provider: str,
    url: str,
    headers: dict[str, str],
    payload: dict[str, Any],
    timeout_seconds: float,
    max_retries: int,
    transport: httpx.AsyncBaseTransport | None,
) -> dict[str, Any]:
    last_err: LLMProviderError | None = None
    attempts = max(1, max_retries + 1)
    async with httpx.AsyncClient(timeout=timeout_seconds, transport=transport) as client:
        for attempt in range(attempts):
            try:
                resp = await client.post(url, headers=headers, json=payload)
            except httpx.TimeoutException as exc:
                last_err = LLMTimeoutError(f"{provider} request timed out after {timeout_seconds}s.")
                if attempt + 1 >= attempts:
                    raise last_err from exc
                await asyncio.sleep(0.1 * (2**attempt))
                continue
            except httpx.RequestError as exc:
                last_err = LLMUpstreamError(f"{provider} connection error ({type(exc).__name__}).")
                if attempt + 1 >= attempts:
                    raise last_err from exc
                await asyncio.sleep(0.1 * (2**attempt))
                continue

            if resp.status_code >= 400:
                err = _classify_http_status(provider, resp.status_code)
                if err.retryable and attempt + 1 < attempts:
                    last_err = err
                    await asyncio.sleep(0.1 * (2**attempt))
                    continue
                raise err

            try:
                data = resp.json()
            except ValueError as exc:
                raise LLMResponseError(f"{provider} returned non-JSON response.") from exc
            if not isinstance(data, dict):
                raise LLMResponseError(f"{provider} returned unexpected JSON payload type.")
            return data

    raise last_err or LLMUpstreamError(f"{provider} request failed after {attempts} attempt(s).")


def _extract_gemini_text(data: dict[str, Any], *, strip: bool = True) -> str:
    candidates = data.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        raise LLMResponseError("gemini response contained no candidates.")
    content = candidates[0].get("content") if isinstance(candidates[0], dict) else None
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list) or not parts:
        raise LLMResponseError("gemini response candidate contained no text parts.")
    chunks = [str(p["text"]) for p in parts if isinstance(p, dict) and "text" in p]
    raw = "".join(chunks)
    text = raw.strip() if strip else raw
    if not raw.strip():
        raise LLMResponseError("gemini returned empty text content.")
    return text


class GeminiProvider(LLMProvider):
    """Google Gemini REST API adapter (optional; disabled without explicit GEMINI_API_KEY)."""

    provider_name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-2.0-flash",
        *,
        timeout_seconds: float = 15.0,
        max_retries: int = 1,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self.api_key.strip() and self.model.strip())

    def _endpoint(self, action: str) -> str:
        return f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:{action}"

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self.api_key.strip(),
        }

    def _body(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        gen_cfg: dict[str, Any] = {"temperature": 0.1}
        if json_schema is not None:
            gen_cfg["responseMimeType"] = "application/json"
            gen_cfg["responseSchema"] = json_schema
        return {
            "system_instruction": {"parts": [{"text": system_prompt}]},
            "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
            "generationConfig": gen_cfg,
        }

    async def generate_text(self, *, system_prompt: str, user_prompt: str) -> str:
        if not self.is_configured():
            raise LLMConfigurationError("gemini API key is not configured.")
        data = await _post_json_with_retries(
            provider=self.provider_name,
            url=self._endpoint("generateContent"),
            headers=self._headers(),
            payload=self._body(system_prompt=system_prompt, user_prompt=user_prompt),
            timeout_seconds=self.timeout_seconds,
            max_retries=self.max_retries,
            transport=self._transport,
        )
        return _extract_gemini_text(data)

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
    ) -> dict[str, Any]:
        if not self.is_configured():
            raise LLMConfigurationError("gemini API key is not configured.")
        data = await _post_json_with_retries(
            provider=self.provider_name,
            url=self._endpoint("generateContent"),
            headers=self._headers(),
            payload=self._body(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                json_schema=json_schema,
            ),
            timeout_seconds=self.timeout_seconds,
            max_retries=self.max_retries,
            transport=self._transport,
        )
        raw = _extract_gemini_text(data)
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise LLMResponseError("gemini structured output was not valid JSON.") from exc
        if not isinstance(parsed, dict):
            raise LLMResponseError("gemini structured output must be a JSON object.")
        return parsed

    async def stream_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        if not self.is_configured():
            raise LLMConfigurationError("gemini API key is not configured.")
        url = f"{self._endpoint('streamGenerateContent')}?alt=sse"
        async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self._transport) as client:
            try:
                async with client.stream(
                    "POST",
                    url,
                    headers=self._headers(),
                    json=self._body(system_prompt=system_prompt, user_prompt=user_prompt),
                ) as resp:
                    if resp.status_code >= 400:
                        raise _classify_http_status(self.provider_name, resp.status_code)
                    async for line in resp.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        chunk = line[5:].strip()
                        if not chunk or chunk == "[DONE]":
                            continue
                        try:
                            payload = json.loads(chunk)
                            yield _extract_gemini_text(payload, strip=False)
                        except (ValueError, LLMResponseError):
                            continue
            except httpx.TimeoutException as exc:
                raise LLMTimeoutError(f"gemini stream timed out after {self.timeout_seconds}s.") from exc
            except httpx.RequestError as exc:
                raise LLMUpstreamError(f"gemini stream error ({type(exc).__name__}).") from exc


class OllamaProvider(LLMProvider):
    """Local Ollama fallback adapter (zero-cost offline dev; disabled unless OLLAMA_ENABLED=true)."""

    provider_name = "ollama"

    def __init__(
        self,
        base_url: str,
        model: str = "llama3.2:3b",
        *,
        enabled: bool = False,
        timeout_seconds: float = 15.0,
        max_retries: int = 1,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.enabled = enabled
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self._transport = transport

    def is_configured(self) -> bool:
        return bool(self.enabled and self.base_url.strip() and self.model.strip())

    def _payload(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        stream: bool,
        fmt: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "stream": stream,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "options": {"temperature": 0.1},
        }
        if fmt is not None:
            body["format"] = fmt
        return body

    async def generate_text(self, *, system_prompt: str, user_prompt: str) -> str:
        if not self.is_configured():
            raise LLMConfigurationError("ollama provider is not enabled.")
        data = await _post_json_with_retries(
            provider=self.provider_name,
            url=f"{self.base_url}/api/chat",
            headers={"Content-Type": "application/json"},
            payload=self._payload(system_prompt=system_prompt, user_prompt=user_prompt, stream=False),
            timeout_seconds=self.timeout_seconds,
            max_retries=self.max_retries,
            transport=self._transport,
        )
        msg = data.get("message")
        text = str(msg.get("content", "")).strip() if isinstance(msg, dict) else ""
        if not text:
            raise LLMResponseError("ollama returned empty message content.")
        return text

    async def generate_structured(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        json_schema: dict[str, Any],
    ) -> dict[str, Any]:
        if not self.is_configured():
            raise LLMConfigurationError("ollama provider is not enabled.")
        schema_hint = f"{system_prompt}\nRespond strictly with JSON matching: {json.dumps(json_schema)}"
        data = await _post_json_with_retries(
            provider=self.provider_name,
            url=f"{self.base_url}/api/chat",
            headers={"Content-Type": "application/json"},
            payload=self._payload(
                system_prompt=schema_hint,
                user_prompt=user_prompt,
                stream=False,
                fmt="json",
            ),
            timeout_seconds=self.timeout_seconds,
            max_retries=self.max_retries,
            transport=self._transport,
        )
        msg = data.get("message")
        raw = str(msg.get("content", "")).strip() if isinstance(msg, dict) else ""
        try:
            parsed = json.loads(raw)
        except ValueError as exc:
            raise LLMResponseError("ollama structured output was not valid JSON.") from exc
        if not isinstance(parsed, dict):
            raise LLMResponseError("ollama structured output must be a JSON object.")
        return parsed

    async def stream_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
    ) -> AsyncIterator[str]:
        if not self.is_configured():
            raise LLMConfigurationError("ollama provider is not enabled.")
        async with httpx.AsyncClient(timeout=self.timeout_seconds, transport=self._transport) as client:
            try:
                async with client.stream(
                    "POST",
                    f"{self.base_url}/api/chat",
                    headers={"Content-Type": "application/json"},
                    json=self._payload(
                        system_prompt=system_prompt,
                        user_prompt=user_prompt,
                        stream=True,
                    ),
                ) as resp:
                    if resp.status_code >= 400:
                        raise _classify_http_status(self.provider_name, resp.status_code)
                    async for line in resp.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            obj = json.loads(line)
                        except ValueError:
                            continue
                        msg = obj.get("message")
                        token = str(msg.get("content", "")) if isinstance(msg, dict) else ""
                        if token:
                            yield token
            except httpx.TimeoutException as exc:
                raise LLMTimeoutError(f"ollama stream timed out after {self.timeout_seconds}s.") from exc
            except httpx.RequestError as exc:
                raise LLMUpstreamError(f"ollama stream error ({type(exc).__name__}).") from exc


def build_llm_provider(cfg: Settings) -> LLMProvider:
    """Factory returning the configured interchangeable LLMProvider."""
    if cfg.llm_provider == "gemini":
        return GeminiProvider(
            api_key=cfg.gemini_api_key,
            model=cfg.gemini_model,
            timeout_seconds=cfg.llm_timeout_seconds,
            max_retries=cfg.llm_max_retries,
        )
    return OllamaProvider(
        base_url=cfg.ollama_base_url,
        model=cfg.ollama_model,
        enabled=cfg.ollama_enabled,
        timeout_seconds=cfg.llm_timeout_seconds,
        max_retries=cfg.llm_max_retries,
    )
