"""Regression & semantic acceptance tests for Unified Discovery (exact user failure & all 8 queries)."""

from __future__ import annotations

from decimal import Decimal

import pytest
from httpx import AsyncClient

from app.modules.discovery.open_world.query_understanding import understand_query


def test_exact_failing_query_semantic_intent() -> None:
    q = "gaming laptop with good display light weight and programming oriented under 2 lakhs"
    intent = understand_query(q)
    assert intent.category_slug == "laptops-workstations"
    assert intent.brand is None  # Regression: "programming" must never match "rog" (ASUS)
    assert intent.budget_max_inr == Decimal("200000.00")
    assert intent.query_budget_max_inr == Decimal("200000.00")
    assert intent.budget_source == "query_extracted"
    assert intent.market == "IN"
    assert "gaming" in intent.use_cases
    assert "coding" in intent.use_cases
    assert "good_display" in intent.feature_preferences
    assert "lightweight" in intent.feature_preferences
    assert "gaming_graphics" in intent.feature_preferences
    assert "programming" in intent.feature_preferences


def test_budget_override_and_no_budget_semantics() -> None:
    q = "gaming laptop with good display under 2 lakhs"
    # Explicit custom budget overrides query budget transparently
    override = understand_query(q, budget_max_inr=Decimal("145000"))
    assert override.budget_max_inr == Decimal("145000")
    assert override.query_budget_max_inr == Decimal("200000.00")
    assert override.budget_source == "explicit_input"

    # No budget anywhere => unrestricted
    unbounded = understand_query("Show me gaming laptops")
    assert unbounded.budget_max_inr is None
    assert unbounded.budget_source == "none"

    # RTX 5070 laptop under 2 lakh
    rtx = understand_query("RTX 5070 laptop under 2 lakh")
    assert rtx.required_specs.get("gpu") == "RTX 5070"
    assert rtx.budget_max_inr == Decimal("200000.00")
    assert rtx.category_slug == "laptops-workstations"

    # Coding, simulations and video editing under 1 lakh
    multi = understand_query("Laptop for coding, simulations and video editing under 1 lakh")
    assert multi.budget_max_inr == Decimal("100000.00")
    assert "coding" in multi.use_cases
    assert "cad_3d" in multi.use_cases
    assert "creator" in multi.use_cases


@pytest.mark.asyncio
async def test_live_api_all_acceptance_queries_return_grounded_candidates(client: AsyncClient) -> None:
    queries = [
        "gaming laptop with good display light weight and programming oriented under 2 lakhs",
        "Show me gaming laptops",
        "Best programming laptop",
        "Lightweight laptop with OLED display",
        "RTX 5070 laptop under 2 lakh",
        "Laptop for coding, simulations and video editing under 1 lakh",
    ]
    for q in queries:
        r = await client.post(
            "/api/v1/discovery/search",
            json={"query": q, "trigger_external": False},
        )
        assert r.status_code == 200, q
        data = r.json()["data"]
        unified = data["unified_results"]
        assert len(unified) >= 1, f"Expected candidates for: {q}"
        # Never invent prices
        for card in unified:
            assert card["price_state"] in {"live", "cached", "community_verified", "unavailable"}
            assert isinstance(card["match_reasons"], list) and len(card["match_reasons"]) >= 1
            assert isinstance(card["tradeoffs"], list)

    # Top candidate for original failing query should include gaming+portable/display laptops (e.g. G14 / LOQ)
    orig = await client.post(
        "/api/v1/discovery/search",
        json={
            "query": "gaming laptop with good display light weight and programming oriented under 2 lakhs",
            "trigger_external": False,
        },
    )
    orig_data = orig.json()["data"]
    assert orig_data["budget_resolution"]["applied_max_inr"] == "200000.00"
    assert orig_data["budget_resolution"]["conflict"] is False
    assert "₹2,00,000" in orig_data["budget_resolution"]["explanation"]
    assert len(orig_data["unified_results"]) >= 10
    top_titles = [c["title"].lower() for c in orig_data["unified_results"][:5]]
    assert any("zephyrus" in t or "loq" in t or "g15" in t or "victus" in t for t in top_titles), top_titles

    # Explicit "Best programming laptop" must not filter to ASUS via "rog" substring
    prog_intent = understand_query("Best programming laptop")
    assert prog_intent.brand is None
    prog = await client.post(
        "/api/v1/discovery/search",
        json={"query": "Best programming laptop", "trigger_external": False},
    )
    assert prog.status_code == 200
    assert len(prog.json()["data"]["unified_results"]) >= 10

    # Explicit custom budget explanation with Indian digit grouping
    custom = await client.post(
        "/api/v1/discovery/search",
        json={
            "query": "gaming laptop under 2 lakhs",
            "budget_max_inr": 145000,
            "trigger_external": False,
        },
    )
    assert custom.status_code == 200
    assert custom.json()["data"]["budget_resolution"]["applied_max_inr"] == "145000"
    assert custom.json()["data"]["budget_resolution"]["conflict"] is True
    assert "₹1,45,000" in custom.json()["data"]["budget_resolution"]["explanation"]
    assert "₹2,00,000" in custom.json()["data"]["budget_resolution"]["explanation"]

    # Feature-only search (empty query allowed!) works
    feat_only = await client.post(
        "/api/v1/discovery/search",
        json={"query": "", "features": ["lightweight", "good_display"], "trigger_external": False},
    )
    assert feat_only.status_code == 200
    assert len(feat_only.json()["data"]["unified_results"]) >= 1

    # /api/v1/products/search also stops returning zero for original failing query!
    cat = await client.get(
        "/api/v1/products/search",
        params={"q": "gaming laptop with good display light weight and programming oriented under 2 lakhs"},
    )
    assert cat.status_code == 200
    assert len(cat.json()["data"]["items"]) >= 1
