"""S2 public catalogue tests: demo colleges, filters, pagination, pg_trgm search, and zero PII."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.core.database import async_session_factory
from app.modules.academic.seed import run_seed


@pytest.fixture(autouse=True)
async def _ensure_demo_seed() -> None:
    async with async_session_factory() as session:
        await run_seed(session)


async def test_multi_college_catalogue_and_filters(client: AsyncClient) -> None:
    res = await client.get("/api/v1/academic/colleges?page=1&page_size=20")
    assert res.status_code == 200
    body = res.json()
    colleges = body["data"]
    assert len(colleges) >= 3
    demo_colleges = [c for c in colleges if c["is_demo_seed"]]
    assert len(demo_colleges) >= 3
    assert all(c["is_verified"] is False for c in demo_colleges)

    # Ensure zero student PII fields leak from public catalogue
    for c in colleges:
        assert "email" not in c
        assert "password_hash" not in c

    # State and college_type filters
    blr = await client.get(
        "/api/v1/academic/colleges?state=Karnataka&college_type=autonomous"
    )
    assert blr.status_code == 200
    blr_items = blr.json()["data"]
    assert len(blr_items) >= 1
    assert all(c["state"] == "Karnataka" and c["college_type"] == "autonomous" for c in blr_items)

    # Exclude demo filter works honestly
    non_demo = await client.get("/api/v1/academic/colleges?include_demo=false")
    assert non_demo.status_code == 200
    assert all(c["is_demo_seed"] is False for c in non_demo.json()["data"])


async def test_pagination_bounds_and_college_branch_relations(client: AsyncClient) -> None:
    # Excessive page_size rejected with 422
    too_big = await client.get("/api/v1/academic/colleges?page=1&page_size=500")
    assert too_big.status_code == 422

    # Valid slice metadata
    paged = await client.get("/api/v1/academic/colleges?page=1&page_size=2")
    assert paged.status_code == 200
    meta = paged.json()["meta"]
    assert len(paged.json()["data"]) == 2
    assert meta["total"] >= 3
    assert meta["total_pages"] >= 2

    # Semesters 1..10
    sems = await client.get("/api/v1/academic/semesters")
    assert sems.status_code == 200
    assert [s["number"] for s in sems.json()["data"]] == list(range(1, 11))

    # College detail + filtered branches match college_branches
    col_id = paged.json()["data"][0]["id"]
    detail = await client.get(f"/api/v1/academic/colleges/{col_id}")
    assert detail.status_code == 200
    detail_branch_ids = {b["id"] for b in detail.json()["data"]["branches"]}

    filtered_branches = await client.get(f"/api/v1/academic/branches?college_id={col_id}")
    assert filtered_branches.status_code == 200
    assert {b["id"] for b in filtered_branches.json()["data"]} == detail_branch_ids


async def test_pg_trgm_search_and_wildcard_safety(client: AsyncClient) -> None:
    # Fuzzy typo search finds Microcontroller/Data Structures
    hit = await client.get("/api/v1/academic/subjects?q=Microcontroler")
    assert hit.status_code == 200
    assert any("Microcontroller" in s["title"] for s in hit.json()["data"])

    # Special quotes/wildcards must not trigger SQL error or dump all rows
    weird = await client.get("/api/v1/academic/subjects?q=%25%27%20OR%201%3D1--")
    assert weird.status_code == 200
    assert weird.json()["data"] == []

    # Resource category + requirement filter
    res = await client.get(
        "/api/v1/academic/resources?resource_category=electronics_kit&requirement_level=mandatory"
    )
    assert res.status_code == 200
    items = res.json()["data"]
    assert len(items) >= 1
    assert all(
        i["resource_category"] == "electronics_kit" and i["requirement_level"] == "mandatory"
        for i in items
    )
