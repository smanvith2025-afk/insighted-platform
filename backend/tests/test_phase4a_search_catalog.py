"""Phase 4 Checkpoint 4A tests: hybrid tsvector + pg_trgm search, pagination, sorting, and spec comparison."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.core.config import settings
from app.core.database import async_session_factory
from app.modules.discovery.models import ProductVariant
from app.modules.discovery.query_parser import parse_search_query
from app.modules.discovery.seed import seed_phase4a_catalogue


@pytest.fixture(autouse=True)
async def _setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    async with async_session_factory() as session:
        await seed_phase4a_catalogue(session)


def test_deterministic_nl_query_parser() -> None:
    parsed = parse_search_query("Best multimeter under ₹2,000")
    assert parsed.category_hint == "test-measurement"
    assert str(parsed.max_price_hint_inr) == "2000"
    assert "multimeter" in parsed.search_text.lower()

    calc = parse_search_query("Casio non-programmable calculator between 800 and 1800")
    assert calc.category_hint == "scientific-calculators"
    assert calc.exam_allowed_hint is True
    assert str(calc.min_price_hint_inr) == "800"
    assert str(calc.max_price_hint_inr) == "1800"


async def test_catalog_search_tsvector_trgm_filters_and_edge_cases(client: AsyncClient) -> None:
    # Full-text exact search
    r_esp = await client.get("/api/v1/products/search?q=Arduino%20Uno")
    assert r_esp.status_code == 200
    body = r_esp.json()
    assert body["meta"]["total"] >= 1
    assert any("Arduino Uno" in item["title"] for item in body["data"]["items"])
    assert all(item["is_demo_seed"] is True for item in body["data"]["items"])

    # Fuzzy typo search via pg_trgm ("multimetr" instead of "multimeter")
    r_fuzzy = await client.get("/api/v1/products/search?q=multimetr")
    assert r_fuzzy.status_code == 200
    assert r_fuzzy.json()["meta"]["total"] >= 1

    # SQL-injection-like special characters safely parameterized
    r_safe = await client.get("/api/v1/products/search?q=%27%3B%20DROP%20TABLE%20products%3B--")
    assert r_safe.status_code == 200

    # include_demo=false hides demo seed items cleanly
    r_no_demo = await client.get("/api/v1/products/search?include_demo=false")
    assert r_no_demo.status_code == 200
    assert r_no_demo.json()["meta"]["total"] == 0

    # Bounded pagination & explicit sort allowlist
    r_page = await client.get("/api/v1/products/search?page=1&page_size=5&sort=title_asc")
    assert r_page.status_code == 200
    assert len(r_page.json()["data"]["items"]) == 5
    titles = [i["title"] for i in r_page.json()["data"]["items"]]
    assert titles == sorted(titles)

    assert (await client.get("/api/v1/products/search?page_size=51")).status_code == 422
    assert (await client.get("/api/v1/products/search?sort=drop_table")).status_code == 422


async def test_categories_brands_detail_and_compare_specs(client: AsyncClient) -> None:
    r_cats = await client.get("/api/v1/products/categories")
    assert r_cats.status_code == 200
    assert len(r_cats.json()["data"]) >= 12

    r_brands = await client.get("/api/v1/products/brands?q=Casio")
    assert r_brands.status_code == 200
    assert any(b["name"] == "Casio" for b in r_brands.json()["data"])

    r_search = await client.get("/api/v1/products/search?q=ThinkPad%20E14")
    slug = r_search.json()["data"]["items"][0]["slug"]
    r_detail = await client.get(f"/api/v1/products/{slug}")
    assert r_detail.status_code == 200
    detail = r_detail.json()["data"]
    assert detail["is_demo_seed"] is True
    assert len(detail["variants"]) >= 2

    # Missing product returns 404
    assert (await client.get("/api/v1/products/does-not-exist-xyz")).status_code == 404

    # Compare specs across 2 distinct variants (e.g., ThinkPad E14 8GB vs 16GB)
    vid1 = detail["variants"][0]["id"]
    vid2 = detail["variants"][1]["id"]
    r_cmp = await client.get(f"/api/v1/variants/compare-specs?ids={vid1},{vid2}&diff_only=true")
    assert r_cmp.status_code == 200
    cmp_body = r_cmp.json()["data"]
    assert any(row["attr_key"] == "ram_gb" for row in cmp_body["attribute_rows"])
    assert cmp_body["unverified_warnings"]  # Honest warning when unverified demo specs

    # Invalid counts rejected cleanly
    assert (await client.get(f"/api/v1/variants/compare-specs?ids={vid1}")).status_code == 400
    assert (await client.get(f"/api/v1/variants/compare-specs?ids={vid1},{vid1}")).status_code == 400
    async with async_session_factory() as session:
        five_ids = list((await session.execute(select(ProductVariant.id).limit(5))).scalars().all())
    assert (
        await client.get(f"/api/v1/variants/compare-specs?ids={','.join(str(i) for i in five_ids)}")
    ).status_code == 400
