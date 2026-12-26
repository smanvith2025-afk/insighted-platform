"""Regression tests for category integrity, GPU query-dependence, and AI budget proximity."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.modules.discovery.open_world.budget_proximity import (
    AI_ESTIMATE_LABEL,
    assess_budget_proximity,
    derive_price_unavailable_reason,
)
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import (
    compute_intent_weights,
    score_and_annotate_card,
    sort_and_group_cards,
)
from app.modules.discovery.query_parser import parse_search_query


def test_monitor_query_maps_to_monitors_and_laptop_query_excludes_monitors() -> None:
    mon_q = parse_search_query("Best 34 inch QD-OLED gaming monitor")
    assert mon_q.category_hint == "monitors-displays"
    mon_intent = understand_query("Best 34 inch QD-OLED gaming monitor")
    assert mon_intent.category_slug == "monitors-displays"

    lap_intent = understand_query("Highest CPU performance, display and battery secondary.")
    assert lap_intent.category_slug == "laptops-workstations"


def test_gpu_and_gaming_relevance_is_strictly_query_dependent() -> None:
    gaming_q = understand_query("Best gaming laptop under ₹2 lakh.")
    cpu_q = understand_query("Highest CPU performance, display and battery secondary.")
    prog_q = understand_query("Lightweight laptop for programming with excellent battery life.")

    wg = compute_intent_weights(gaming_q)
    wc = compute_intent_weights(cpu_q)
    wp = compute_intent_weights(prog_q)

    assert wg["gpu_compute"] > 0.30
    assert wc["gpu_compute"] == 0.0
    assert wp["gpu_compute"] == 0.0

    non_gaming: dict[str, Any] = {
        "product_id": "p-mbp",
        "variant_id": "v-mbp",
        "slug": "v-mbp",
        "title": "Ultrabook Pro 14",
        "brand": "Apple",
        "variant_label": "M4 Pro · 24GB",
        "model_number": "MBP14",
        "price_inr": "185000.00",
        "price_state": "cached",
        "price_source_kind": "cached_indian_retailer",
        "specifications": [
            {"attr_key": "cpu", "value_text": "Apple M4 Pro", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "24 GB", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "Mini-LED", "is_verified": True},
            {"attr_key": "resolution", "value_text": "3024x1964", "is_verified": True},
            {"attr_key": "battery_wh", "value_text": "72 Wh", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "1.55 kg", "is_verified": True},
        ],
    }
    gaming_lap: dict[str, Any] = {
        "product_id": "p-gam",
        "variant_id": "v-gam",
        "slug": "v-gam",
        "title": "Nitro Gamer 16",
        "brand": "Acer",
        "variant_label": "i7-13620H · RTX 4070",
        "model_number": "NG16",
        "price_inr": "165000.00",
        "price_state": "cached",
        "price_source_kind": "cached_indian_retailer",
        "specifications": [
            {"attr_key": "cpu", "value_text": "Intel Core i7-13620H", "is_verified": True},
            {"attr_key": "gpu", "value_text": "NVIDIA GeForce RTX 4070", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "IPS", "is_verified": True},
            {"attr_key": "resolution", "value_text": "FHD", "is_verified": True},
            {"attr_key": "battery_wh", "value_text": "56 Wh", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "2.45 kg", "is_verified": True},
        ],
    }

    # When gaming is NOT requested (portability + programming + battery), non-gaming wins cleanly
    p_non, _, _, _ = score_and_annotate_card(non_gaming, prog_q)
    p_gam, _, _, _ = score_and_annotate_card(gaming_lap, prog_q)
    ranked_prog = sort_and_group_cards([p_gam, p_non], "relevance", group_by_family=False)
    assert ranked_prog[0]["variant_id"] == "v-mbp"

    # When gaming IS requested, gaming laptop with RTX 4070 wins cleanly
    g_non, _, _, _ = score_and_annotate_card(non_gaming, gaming_q)
    g_gam, _, _, _ = score_and_annotate_card(gaming_lap, gaming_q)
    ranked_gam = sort_and_group_cards([g_non, g_gam], "relevance", group_by_family=False)
    assert ranked_gam[0]["variant_id"] == "v-gam"


def test_budget_proximity_safeguards_and_honest_uncertainty() -> None:
    strong_card = {
        "title": "IdeaPad Pro 5",
        "variant_label": "Ryzen 7 · 32GB · 1TB",
        "model_number": "83D5001IN",
        "specifications": [
            {"attr_key": "cpu", "value_text": "Ryzen 7", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
        ],
    }
    weak_card = {
        "title": "Mystery Laptop",
        "variant_label": "Standard",
        "model_number": None,
        "specifications": [],
    }

    # 1. Likely within budget
    r_within = assess_budget_proximity(
        strong_card,
        budget_max_inr=Decimal("150000"),
        comparable_family_prices=[Decimal("98000"), Decimal("105000")],
    )
    assert r_within["outcome"] == "Likely within budget"
    assert r_within["label"] == AI_ESTIMATE_LABEL
    assert "₹" not in r_within["explanation"]

    # 2. Possibly near budget limit
    r_near = assess_budget_proximity(
        strong_card,
        budget_max_inr=Decimal("100000"),
        comparable_family_prices=[Decimal("98000"), Decimal("108000")],
    )
    assert r_near["outcome"] == "Possibly near budget limit"
    assert r_near["label"] == AI_ESTIMATE_LABEL

    # 3. Likely above budget
    r_above = assess_budget_proximity(
        strong_card,
        budget_max_inr=Decimal("100000"),
        comparable_family_prices=[Decimal("185000"), Decimal("210000")],
    )
    assert r_above["outcome"] == "Likely above budget"
    assert r_above["label"] == AI_ESTIMATE_LABEL

    # 4. Insufficient info when weak config or conflicting spread
    r_weak = assess_budget_proximity(
        weak_card,
        budget_max_inr=Decimal("100000"),
        comparable_family_prices=[Decimal("95000"), Decimal("98000")],
    )
    assert r_weak["outcome"] == "Insufficient information to estimate"

    r_conflict = assess_budget_proximity(
        strong_card,
        budget_max_inr=Decimal("150000"),
        comparable_family_prices=[Decimal("80000"), Decimal("250000")],
    )
    assert r_conflict["outcome"] == "Insufficient information to estimate"

    # Unavailable price reason reflects retrieval state
    assert "Specifications and reviews" in derive_price_unavailable_reason(
        has_specs_or_reviews=True, has_unverified_or_oos_offer=False
    )
    assert "out of stock" in derive_price_unavailable_reason(
        has_specs_or_reviews=True, has_unverified_or_oos_offer=True
    )
