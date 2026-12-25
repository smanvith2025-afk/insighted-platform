"""Lightweight dependency-free Prometheus-format metrics endpoint (`/metrics`)."""

from __future__ import annotations

import threading
import time
from collections import defaultdict

from fastapi import APIRouter, Response

_START_TIME = time.monotonic()
_LOCK = threading.Lock()
_REQUEST_COUNTS: dict[tuple[str, str, int], int] = defaultdict(int)
_REQUEST_DURATION_SUM_S: dict[str, float] = defaultdict(float)
_REQUEST_DURATION_COUNT: dict[str, int] = defaultdict(int)
_LATENCY_BUCKETS: tuple[float, ...] = (0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0)
_BUCKET_COUNTS: dict[tuple[str, float], int] = defaultdict(int)

router = APIRouter(tags=["Observability"])


def record_http_request(*, method: str, path: str, status_code: int, duration_seconds: float) -> None:
    """Record bounded-cardinality HTTP metrics."""
    # Collapse UUID/slug-like dynamic segments lightly to avoid cardinality explosion
    clean_path = path if len(path) <= 64 else path[:64]
    with _LOCK:
        _REQUEST_COUNTS[(method, clean_path, status_code)] += 1
        _REQUEST_DURATION_SUM_S[method] += duration_seconds
        _REQUEST_DURATION_COUNT[method] += 1
        for bound in _LATENCY_BUCKETS:
            if duration_seconds <= bound:
                _BUCKET_COUNTS[(method, bound)] += 1


def render_prometheus_text() -> str:
    uptime = max(0.0, time.monotonic() - _START_TIME)
    lines: list[str] = [
        "# HELP insighted_uptime_seconds Process uptime in seconds.",
        "# TYPE insighted_uptime_seconds gauge",
        f"insighted_uptime_seconds {uptime:.2f}",
        "# HELP insighted_http_requests_total Total HTTP requests handled.",
        "# TYPE insighted_http_requests_total counter",
    ]
    with _LOCK:
        for (method, path, code), count in sorted(_REQUEST_COUNTS.items()):
            safe_path = path.replace('"', '\\"')
            lines.append(
                f'insighted_http_requests_total{{method="{method}",path="{safe_path}",status="{code}"}} {count}'
            )
        lines.append("# HELP insighted_http_request_duration_seconds HTTP request latency histogram.")
        lines.append("# TYPE insighted_http_request_duration_seconds histogram")
        for method in sorted(_REQUEST_DURATION_COUNT):
            for bound in _LATENCY_BUCKETS:
                c = _BUCKET_COUNTS.get((method, bound), 0)
                lines.append(
                    f'insighted_http_request_duration_seconds_bucket{{method="{method}",le="{bound}"}} {c}'
                )
            total_c = _REQUEST_DURATION_COUNT[method]
            total_s = _REQUEST_DURATION_SUM_S[method]
            lines.append(
                f'insighted_http_request_duration_seconds_bucket{{method="{method}",le="+Inf"}} {total_c}'
            )
            lines.append(f'insighted_http_request_duration_seconds_sum{{method="{method}"}} {total_s:.6f}')
            lines.append(f'insighted_http_request_duration_seconds_count{{method="{method}"}} {total_c}')
    return "\n".join(lines) + "\n"


@router.get("/metrics", include_in_schema=False)
async def prometheus_metrics() -> Response:
    return Response(content=render_prometheus_text(), media_type="text/plain; version=0.0.4; charset=utf-8")
