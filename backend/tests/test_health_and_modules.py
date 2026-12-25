"""Tests for health probes, RFC 7807 errors, and 12 registered logical modules."""

from __future__ import annotations

from httpx import AsyncClient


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
    assert body["checks"]["postgres"]["alembic_revision"] == "20261226_0009"
    assert body["checks"]["redis"]["status"] == "ok"
    assert body["checks"]["celery_broker"]["status"] == "ok"


async def test_all_12_modules_registered_and_reachable(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/modules")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["meta"]["total_modules"] == 12
    codes = {item["code"] for item in payload["data"]}
    assert codes == {f"S{i}" for i in range(1, 14) if i != 9}

    prefixes = [
        "/api/v1/auth/status",
        "/api/v1/academic/status",
        "/api/v1/discover/status",
        "/api/v1/pricing/status",
        "/api/v1/reviews/status",
        "/api/v1/specs/status",
        "/api/v1/compatibility/status",
        "/api/v1/recommendations/status",
        "/api/v1/budget/status",
        "/api/v1/marketplace/status",
        "/api/v1/notifications/status",
        "/api/v1/admin/status",
    ]
    for path in prefixes:
        mod_resp = await client.get(path)
        assert mod_resp.status_code == 200, f"Module status failed: {path}"

    # Verify removed AI companion endpoints return 404
    for removed in ("/api/v1/assistant/status", "/api/v1/assistant/chat", "/api/v1/assistant/bom"):
        gone = await client.get(removed) if removed.endswith("status") else await client.post(removed, json={})
        assert gone.status_code == 404, f"Removed endpoint should be 404: {removed}"


async def test_rfc7807_404_error_format(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/nonexistent-endpoint")
    assert resp.status_code == 404
    assert resp.headers["content-type"].startswith("application/problem+json")
    body = resp.json()
    assert body["status"] == 404
    assert "title" in body
    assert "detail" in body
    assert body["instance"] == "/api/v1/nonexistent-endpoint"
