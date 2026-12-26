"""Regression tests ensuring Fit Score is strictly query-dependent across Queries A-E."""

from __future__ import annotations

from typing import Any

from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import (
    compute_intent_weights,
    score_and_annotate_card,
)
from app.modules.discovery.query_parser import parse_search_query


def _make_card(
    *,
    vid: str,
    title: str,
    cpu: str,
    ram_gb: int,
    panel: str,
    res: str,
    battery_wh: int,
    weight_kg: float,
    gpu: str | None = None,
    price_inr: str | None = "120000.00",
) -> dict[str, Any]:
    specs: list[dict[str, Any]] = [
        {"attr_key": "cpu", "value_text": cpu, "is_verified": True},
        {"attr_key": "ram_gb", "value_text": f"{ram_gb} GB", "is_verified": True},
        {"attr_key": "panel_type", "value_text": panel, "is_verified": True},
        {"attr_key": "resolution", "value_text": res, "is_verified": True},
        {"attr_key": "battery_wh", "value_text": f"{battery_wh} Wh", "is_verified": True},
        {"attr_key": "weight_kg", "value_text": f"{weight_kg} kg", "is_verified": True},
    ]
    if gpu:
        specs.append({"attr_key": "gpu", "value_text": gpu, "is_verified": True})
    return {
        "product_id": f"p-{vid}",
        "variant_id": vid,
        "slug": vid,
        "title": title,
        "family_name": title,
        "brand": "GenericTest",
        "variant_label": title,
        "model_number": vid.upper(),
        "price_inr": price_inr,
        "price_state": "cached" if price_inr else "unavailable",
        "price_source_kind": "cached_indian_retailer" if price_inr else "unavailable",
        "specifications": specs,
        "review_summary": {"pro_review_count": 0, "owner_review_count": 0},
    }


def test_display_does_not_trigger_3d_printing_category() -> None:
    parsed = parse_search_query("High processor, best display, high battery life under ₹2 lakh.")
    assert parsed.category_hint != "3d-printing-materials"
    intent = understand_query("High processor, best display, high battery life under ₹2 lakh.")
    assert intent.category_slug == "laptops-workstations"
    assert "high_cpu" in intent.feature_preferences
    assert "good_display" in intent.feature_preferences
    assert "long_battery" in intent.feature_preferences


def test_weights_differ_meaningfully_across_queries_a_to_e() -> None:
    qa = understand_query("High processor, best display, high battery life under ₹2 lakh.")
    qb = understand_query("Best gaming performance under ₹2 lakh.")
    qc = understand_query("Best lightweight programming laptop with excellent battery life.")
    qd = understand_query("Best display and battery life, processor is secondary.")
    qe = understand_query("Highest CPU performance, display and battery are secondary.")

    wa = compute_intent_weights(qa)
    wb = compute_intent_weights(qb)
    wc = compute_intent_weights(qc)
    wd = compute_intent_weights(qd)
    we = compute_intent_weights(qe)

    # Query A prioritizes CPU, display, and battery together
    assert wa["performance"] > 0.25
    assert wa["display"] > 0.20
    assert wa["battery"] > 0.20
    # Query B prioritizes GPU & performance
    assert wb["gpu_compute"] > 0.30
    assert wb["performance"] > wb["battery"]
    # Query C prioritizes portability, battery, programming
    assert wc["portability"] > 0.20
    assert wc["battery"] > 0.20
    assert wc["programming_fit"] > 0.20
    # Query D explicitly deprioritizes processor relative to display & battery
    assert "performance" in qd.secondary_dimensions
    assert wd["performance"] < 0.06
    assert wd["display"] > wa["display"]
    assert wd["battery"] > wa["battery"]
    # Query E explicitly prioritizes CPU and deprioritizes display & battery (no fake GPU boost!)
    assert "display" in qe.secondary_dimensions and "battery" in qe.secondary_dimensions
    assert we["performance"] > 0.55
    assert we["gpu_compute"] == 0.0
    assert we["display"] < 0.06
    assert we["battery"] < 0.06


def test_same_products_reorder_when_query_priorities_flip() -> None:
    cpu_beast = _make_card(
        vid="cpu-beast",
        title="WorkHorse 16",
        cpu="Intel Core Ultra 9 285HX",
        ram_gb=32,
        panel="IPS",
        res="FHD",
        battery_wh=52,
        weight_kg=2.2,
    )
    oled_endurance = _make_card(
        vid="oled-endurance",
        title="Ultralight OLED 14",
        cpu="Intel Core Ultra 5 125U",
        ram_gb=16,
        panel="OLED",
        res="2880x1800",
        battery_wh=90,
        weight_kg=1.25,
    )

    qd = understand_query("Best display and battery life, processor is secondary.")
    qe = understand_query("Highest CPU performance, display and battery are secondary.")

    _, d_cpu, _, _ = score_and_annotate_card(cpu_beast, qd)
    _, d_oled, _, _ = score_and_annotate_card(oled_endurance, qd)
    assert d_oled > d_cpu + 10.0

    _, e_cpu, _, _ = score_and_annotate_card(cpu_beast, qe)
    _, e_oled, _, _ = score_and_annotate_card(oled_endurance, qe)
    assert e_cpu > e_oled
    assert d_cpu != e_cpu
    assert d_oled != e_oled


def test_removing_requested_spec_cannot_improve_competitive_ranking() -> None:
    qa = understand_query("High processor, best display, high battery life under ₹2 lakh.")
    complete = _make_card(
        vid="complete",
        title="Complete Laptop 14",
        cpu="AMD Ryzen AI 7 350",
        ram_gb=32,
        panel="OLED",
        res="2880x1800",
        battery_wh=84,
        weight_kg=1.40,
        price_inr="98108.80",
    )
    incomplete = {
        **complete,
        "variant_id": "incomplete",
        "title": "Incomplete Laptop 14",
        "price_inr": None,
        "price_state": "unavailable",
        "price_source_kind": "unavailable",
        "specifications": [
            s for s in complete["specifications"] if s["attr_key"] not in {"battery_wh", "weight_kg", "ram_gb"}
        ],
    }

    a_comp, _, _, _ = score_and_annotate_card(complete, qa)
    a_inc, _, _, _ = score_and_annotate_card(incomplete, qa)

    assert a_comp["ranking_breakdown"]["missing_weighted_coverage"] < (
        a_inc["ranking_breakdown"]["missing_weighted_coverage"]
    )
    assert a_comp["ranking_score"] > a_inc["ranking_score"]
    assert a_comp["ranking_breakdown"]["affordability_confidence"] == "confirmed_indian_retail"
    assert a_inc["ranking_breakdown"]["affordability_confidence"] == "unverified_price_unavailable"

