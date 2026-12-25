"""Phase 9-10 tests: security headers and Prometheus /metrics endpoint."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_security_headers_and_metrics_endpoint(client: AsyncClient) -> None:
    health = await client.get("/health/live")
    assert health.status_code == 200
    assert health.headers.get("X-Content-Type-Options") == "nosniff"
    assert health.headers.get("X-Frame-Options") == "DENY"
    assert health.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "camera=()" in (health.headers.get("Permissions-Policy") or "")

    metrics = await client.get("/metrics")
    assert metrics.status_code == 200
    assert "text/plain" in (metrics.headers.get("content-type") or "")
    assert "insighted_uptime_seconds" in metrics.text
    assert "insighted_http_requests_total" in metrics.text
    assert "insighted_http_request_duration_seconds_bucket" in metrics.text
