"""Bounded single-host latency benchmark across key InsightEd endpoints (Phase 9)."""

from __future__ import annotations

import json
import statistics
import time
import urllib.request
from typing import Any

BASE = "http://127.0.0.1:8000"
RUNS = 10


def _call(method: str, path: str, payload: dict[str, Any] | None = None) -> tuple[int, float]:
    data = json.dumps(payload).encode() if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(BASE + path, data=data, headers=headers, method=method)
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=15) as r:
        r.read()
        return r.status, (time.perf_counter() - t0) * 1000.0


def _pct(vals: list[float], p: float) -> float:
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return s[idx]


TARGETS: list[tuple[str, str, str, dict[str, Any] | None]] = [
    ("health_live", "GET", "/health/live", None),
    ("products_search", "GET", "/api/v1/products/search?q=laptop&page_size=12", None),
    ("compat_profiles", "GET", "/api/v1/compatibility/software", None),
    (
        "compat_eval",
        "POST",
        "/api/v1/compatibility/evaluate-variant",
        {
            "software_slugs": ["solidworks-2024", "matlab-r2024b"],
            "override_specs": {"os": "Windows 11", "cpu": "i7-13700H", "ram_gb": "16 GB", "storage_gb": "512 GB"},
        },
    ),
    (
        "review_treeshap",
        "POST",
        "/api/v1/reviews/audit-text",
        {
            "title": "Solid engineering laptop",
            "body": (
                "Used for two semesters running MATLAB and KiCad on Linux. "
                "Battery lasts around 5 hours and thermals are fine."
            ),
            "rating": 4,
            "verified_purchase": True,
        },
    ),
    ("marketplace_list", "GET", "/api/v1/marketplace/listings", None),
    ("labs_equipment", "GET", "/api/v1/labs/equipment", None),
    ("groups_list", "GET", "/api/v1/groups", None),
]


def main() -> None:
    print("| Endpoint | Method | Status | p50 (ms) | p95 (ms) | Max (ms) |")
    print("|---|---|---:|---:|---:|---:|")
    for name, method, path, payload in TARGETS:
        # Warm-up
        _call(method, path, payload)
        times: list[float] = []
        status = 0
        for _ in range(RUNS):
            status, ms = _call(method, path, payload)
            times.append(ms)
        print(
            f"| `{name}` | {method} | {status} | "
            f"{statistics.median(times):.1f} | {_pct(times, 95):.1f} | {max(times):.1f} |"
        )


if __name__ == "__main__":
    main()
