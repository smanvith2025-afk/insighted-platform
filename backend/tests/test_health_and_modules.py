"""Tests for health probes, RFC 7807 errors, 13 registered modules, and LLMProvider contract."""

from __future__ import annotations

from httpx import AsyncClient

from app.core.config import Settings
from app.modules.ai_assistant.providers import GeminiProvider, OllamaProvider, build_llm_provider


async def test_health_live(client: AsyncClient) -> None:
    resp = await client.get("/health/live")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "alive"
    assert body["service"] == "insighted-api"
    assert "X-Request-ID" in resp.headers


async def test_health_ready(client: AsyncClient) -> None:
    resp = await client.get("/health/ready")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ready"
    assert body["checks"]["postgres"]["status"] == "ok"
    assert body["checks"]["postgres"]["alembic_revision"] == "20261224_0001"
    assert body["checks"]["redis"]["status"] == "ok"
    assert body["checks"]["celery_broker"]["status"] == "ok"


async def test_all_13_modules_registered_and_reachable(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/modules")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["meta"]["total_modules"] == 13
    codes = {item["code"] for item in payload["data"]}
    assert codes == {f"S{i}" for i in range(1, 14)}

    prefixes = [
        "/api/v1/auth/status",
        "/api/v1/academic/status",
        "/api/v1/discover/status",
        "/api/v1/pricing/status",
        "/api/v1/reviews/status",
        "/api/v1/specs/status",
        "/api/v1/compatibility/status",
        "/api/v1/recommendations/status",
        "/api/v1/assistant/status",
        "/api/v1/budget/status",
        "/api/v1/marketplace/status",
        "/api/v1/notifications/status",
        "/api/v1/admin/status",
    ]
    for path in prefixes:
        mod_resp = await client.get(path)
        assert mod_resp.status_code == 200, f"Module status failed: {path}"


async def test_rfc7807_404_error_format(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/nonexistent-endpoint")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/problem+json")
    body = resp.json()
    assert body["status"] == 404
    assert "title" in body
    assert "detail" in body
    assert body["instance"] == "/api/v1/nonexistent-endpoint"


def test_llm_provider_interchangeable_factory() -> None:
    ollama_cfg = Settings(llm_provider="ollama")
    assert isinstance(build_llm_provider(ollama_cfg), OllamaProvider)

    gemini_cfg = Settings(llm_provider="gemini", gemini_api_key="")
    assert isinstance(build_llm_provider(gemini_cfg), GeminiProvider)
