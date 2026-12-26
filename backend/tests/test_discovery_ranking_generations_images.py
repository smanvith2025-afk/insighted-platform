"""Regression tests for older-generation preservation, brand concentration, budget independence."""

from __future__ import annotations

from typing import Any

from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import score_and_annotate_card, sort_and_group_cards


def _laptop_card(
    *,
    vid: str,
    title: str,
    brand: str,
    gen_year: int | None,
    price_inr: str | None,
    cpu: str = "Intel Core Ultra 7 155H",
    ram_gb: int = 16,
    weight_kg: float = 1.4,
    display: str = "OLED 2880x1800",
    gpu: str | None = None,
) -> dict[str, Any]:
    specs: list[dict[str, Any]] = [
        {"attr_key": "cpu", "value_text": cpu, "is_verified": True},
        {"attr_key": "ram_gb", "value_text": f"{ram_gb} GB", "is_verified": True},
        {"attr_key": "weight_kg", "value_text": f"{weight_kg} kg", "is_verified": True},
        {"attr_key": "display_panel", "value_text": display, "is_verified": True},
    ]
    if gpu:
        specs.append({"attr_key": "gpu", "value_text": gpu, "is_verified": True})
    return {
        "product_id": f"prod-{vid}",
        "variant_id": vid,
        "slug": vid,
        "title": title,
        "family_name": title,
        "brand": brand,
        "variant_label": f"{title} ({gen_year or 'std'})",
        "model_number": vid.upper(),
        "generation_year": gen_year,
        "price_inr": price_inr,
        "price_state": "cached" if price_inr else "unavailable",
        "price_source_kind": "cached_indian_retailer" if price_inr else "unavailable",
        "specifications": specs,
        "review_summary": {"pro_review_count": 0, "owner_review_count": 0},
    }


def test_older_generation_survives_when_it_matches_requirements() -> None:
    intent = understand_query("Programming laptop, lightweight, good display")
    older = _laptop_card(
        vid="g14-2024",
        title="Model X 14",
        brand="BrandA",
        gen_year=2024,
        price_inr="115000.00",
        gpu="RTX 4060",
    )
    newer = _laptop_card(
        vid="g14-2026",
        title="Model X 14",
        brand="BrandA",
        gen_year=2026,
        price_inr="165000.00",
        gpu="RTX 4060",
    )
    a_old, s_old, _, _ = score_and_annotate_card(older, intent)
    a_new, s_new, _, _ = score_and_annotate_card(newer, intent)
    assert s_old == s_new
    ranked = sort_and_group_cards([a_new, a_old], "relevance", group_by_family=False)
    assert {r["variant_id"] for r in ranked} == {"g14-2024", "g14-2026"}


def test_budget_never_distorts_suitability_and_unpriced_remains_discoverable() -> None:
    q_no = understand_query("Programming laptop, lightweight, good display")
    q_90 = understand_query("Programming laptop, lightweight, under ₹90,000, good display")
    q_150 = understand_query("Programming laptop, lightweight, under ₹1.5 lakh, good display")

    priced_ok = _laptop_card(
        vid="hp-ok", title="UltraBook 14", brand="HP", gen_year=2024, price_inr="85000.00"
    )
    unpriced = _laptop_card(
        vid="unp-14", title="Feather 14", brand="Dell", gen_year=2026, price_inr=None
    )

    _, s_no, _, _ = score_and_annotate_card(priced_ok, q_no)
    a90_ok, s_90, _, _ = score_and_annotate_card(priced_ok, q_90)
    _, s_150, _, _ = score_and_annotate_card(priced_ok, q_150)
    assert s_no == s_90 == s_150

    a90_unp, s_unp, _, _ = score_and_annotate_card(unpriced, q_90)
    assert s_unp == s_90
    # Neither priced-within-budget nor unpriced non-flagship is demoted below its suitability tier.
    assert a90_ok["budget_status"]["status"] == "within_budget"
    assert a90_unp["budget_status"]["status"] == "price_unavailable"
    assert a90_ok["ranking_breakdown"]["rank_tier"] == a90_unp["ranking_breakdown"]["rank_tier"]

    ranked = sort_and_group_cards([a90_unp, a90_ok], "relevance", group_by_family=False)
    assert {r["variant_id"] for r in ranked} == {"hp-ok", "unp-14"}


def test_general_search_prevents_excess_consecutive_same_brand_streak() -> None:
    intent = understand_query("Programming laptop, lightweight, good display")
    cards: list[dict[str, Any]] = []
    # 6 equal-spec BrandA laptops + 4 competitive laptops from other brands
    for i in range(6):
        cards.append(
            _laptop_card(
                vid=f"branda-{i}",
                title=f"Alpha Series {i}",
                brand="BrandA",
                gen_year=2025,
                price_inr="110000.00",
            )
        )
    for b in ("BrandB", "BrandC", "BrandD", "BrandE"):
        cards.append(
            _laptop_card(
                vid=f"{b.lower()}-1",
                title=f"{b} Book 14",
                brand=b,
                gen_year=2024,
                price_inr="108000.00",
            )
        )
    annotated = [score_and_annotate_card(c, intent)[0] for c in cards]
    ranked = sort_and_group_cards(annotated, "relevance", group_by_family=True, max_per_brand_top=2)
    top6_brands = [r["brand"] for r in ranked[:6]]
    max_streak = 0
    cur = 0
    prev = None
    for b in top6_brands:
        cur = cur + 1 if b == prev else 1
        prev = b
        max_streak = max(max_streak, cur)
    # While competitive alternatives exist in the same tier, BrandA cannot monopolize the top 6.
    assert max_streak <= 2
    assert len(set(top6_brands)) >= 4


def test_brand_specific_search_allows_multiple_same_brand() -> None:
    intent = understand_query("BrandA lightweight laptop")
    cards = [
        _laptop_card(
            vid=f"a-{i}",
            title=f"BrandA Pro {i}",
            brand="BrandA",
            gen_year=2023 + i,
            price_inr="100000.00",
        )
        for i in range(4)
    ]
    annotated = [score_and_annotate_card(c, intent)[0] for c in cards]
    ranked = sort_and_group_cards(annotated, "relevance", group_by_family=False, max_per_brand_top=None)
    assert len(ranked) == 4
    assert all(r["brand"] == "BrandA" for r in ranked)
