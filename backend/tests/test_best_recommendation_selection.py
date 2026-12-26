"""Regression tests for query-driven recommendation, battery/display evidence, and winner comparison."""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import (
    compute_intent_weights,
    score_and_annotate_card,
    select_best_recommendation,
    sort_and_group_cards,
)

_STUDENT_QUERY = "student laptop with good display and battery under 2 lakh"


def _candidate(
    *,
    vid: str,
    title: str,
    brand: str = "BrandX",
    price_inr: str | None = "110000.00",
    cpu: str = "AMD Ryzen AI 7 350",
    gpu: str | None = "AMD Radeon 860M",
    ram_gb: int = 16,
    storage_gb: int = 1024,
    panel: str = "OLED",
    res: str = "2880 X 1800",
    nits: int | None = 500,
    hz: int = 120,
    battery_wh: float | None = 75.0,
    wifi_h: float | None = None,
    weight_kg: float | None = 1.40,
    pro_exact: int = 1,
) -> dict[str, Any]:
    specs: list[dict[str, Any]] = [
        {"attr_key": "cpu", "value_text": cpu, "is_verified": True},
        {"attr_key": "ram_gb", "value_text": f"{ram_gb} GB", "is_verified": True},
        {"attr_key": "storage_gb", "value_text": f"{storage_gb} GB", "is_verified": True},
        {"attr_key": "panel_type", "value_text": panel, "is_verified": True},
        {"attr_key": "resolution", "value_text": res, "is_verified": True},
        {"attr_key": "refresh_hz", "value_text": f"{hz} Hz", "is_verified": True},
    ]
    if gpu:
        specs.append({"attr_key": "gpu", "value_text": gpu, "is_verified": True})
    if nits is not None:
        specs.append({"attr_key": "brightness_nits", "value_text": f"{nits} nits", "is_verified": True})
    if battery_wh is not None:
        specs.append({"attr_key": "battery_wh", "value_text": f"{battery_wh} Wh", "is_verified": True})
    if wifi_h is not None:
        specs.append({"attr_key": "battery_runtime_wifi_h", "value_text": f"{wifi_h} h", "is_verified": True})
    if weight_kg is not None:
        specs.append({"attr_key": "weight_kg", "value_text": f"{weight_kg} kg", "is_verified": True})

    benchmarks_summary: dict[str, Any] = {}
    if wifi_h is not None:
        benchmarks_summary["battery_runtime_wifi_h"] = wifi_h
        benchmarks_summary["battery_test_methodology"] = "Notebookcheck standardized WLAN test at ~150 nits."
    if nits is not None:
        benchmarks_summary["display_peak_brightness_nits"] = nits

    return {
        "product_id": f"p-{vid}",
        "variant_id": vid,
        "slug": vid,
        "title": title,
        "family_name": title,
        "brand": brand,
        "variant_label": f"{ram_gb}GB · {storage_gb}GB",
        "model_number": vid.upper(),
        "price_inr": price_inr,
        "price_state": "cached" if price_inr else "unavailable",
        "price_source_kind": "converted_international_reference" if price_inr else "unavailable",
        "price_provenance": {"is_international_reference": bool(price_inr)},
        "specifications": specs,
        "benchmarks_summary": benchmarks_summary,
        "review_summary": {
            "pro_review_count": pro_exact,
            "pro_review_exact_count": pro_exact,
            "pro_review_family_count": 0,
            "pro_score_label": "Notebookcheck 87/100" if pro_exact else None,
            "owner_review_count": 5,
        },
    }


def test_student_query_extracts_display_battery_student_without_gaming_or_coding() -> None:
    intent = understand_query(_STUDENT_QUERY)
    assert intent.category_slug == "laptops-workstations"
    assert intent.budget_max_inr == Decimal("200000.00")
    assert "good_display" in intent.feature_preferences
    assert "long_battery" in intent.feature_preferences
    assert "student" in intent.use_cases
    assert "gaming" not in intent.use_cases
    assert "coding" not in intent.use_cases

    w = compute_intent_weights(intent)
    assert w["display"] > 0.30
    assert w["battery"] > 0.30
    assert w["gpu_compute"] == 0.0
    assert w["programming_fit"] < 0.08


def test_battery_capacity_does_not_masquerade_as_measured_runtime_and_hx_gaming_is_penalized() -> None:
    intent = understand_query(_STUDENT_QUERY)
    measured = _candidate(
        vid="measured",
        title="Endurance 14",
        battery_wh=75.0,
        wifi_h=17.5,
    )
    cap_only = _candidate(
        vid="cap-only",
        title="Capacity Only 14",
        battery_wh=84.0,
        wifi_h=None,
    )
    heavy_gaming = _candidate(
        vid="gaming-hx",
        title="Heavy HX 18",
        cpu="Intel Core i9-14900HX",
        gpu="NVIDIA GeForce RTX 4090",
        battery_wh=90.0,
        wifi_h=None,
        weight_kg=3.25,
    )

    a_meas, _, _, _ = score_and_annotate_card(measured, intent)
    a_cap, _, _, _ = score_and_annotate_card(cap_only, intent)
    a_gam, _, _, _ = score_and_annotate_card(heavy_gaming, intent)

    assert a_meas["ranking_breakdown"]["battery_evidence_type"] == "measured_independent"
    assert a_cap["ranking_breakdown"]["battery_evidence_type"] == "capacity_supporting_only"
    assert a_meas["ranking_breakdown"]["dimensions"]["battery"] > (
        a_cap["ranking_breakdown"]["dimensions"]["battery"]
    )
    assert a_gam["ranking_breakdown"]["dimensions"]["battery"] < 65.0
    assert a_gam["ranking_breakdown"]["rank_tier"] == 2


def test_winner_comparison_explains_decision_compromises_and_runner_up() -> None:
    intent = understand_query(_STUDENT_QUERY)
    ideapad = _candidate(
        vid="ideapad",
        title="Lenovo IdeaPad Pro 5",
        brand="Lenovo",
        price_inr="98108.80",
        cpu="AMD Ryzen AI 7 350",
        ram_gb=32,
        panel="OLED",
        res="2880 X 1800",
        nits=1100,
        hz=120,
        battery_wh=84.0,
        wifi_h=None,
        weight_kg=1.40,
    )
    gram = _candidate(
        vid="gram",
        title="LG Gram 16",
        brand="LG",
        price_inr="128960.00",
        cpu="Intel Core i7-1260P",
        gpu="Intel Iris Xe Graphics",
        ram_gb=16,
        panel="IPS",
        res="2560 X 1600",
        nits=347,
        hz=60,
        battery_wh=80.0,
        wifi_h=18.1,
        weight_kg=1.20,
    )
    yoga = _candidate(
        vid="yoga",
        title="Lenovo Yoga 7 14",
        brand="Lenovo",
        price_inr="148700.80",
        cpu="Intel Core Ultra 7 258V",
        gpu="Intel Arc Graphics 140V",
        ram_gb=32,
        panel="OLED",
        res="2880 X 1800",
        nits=1000,
        hz=120,
        battery_wh=70.0,
        wifi_h=None,
        weight_kg=1.39,
    )

    scored = [score_and_annotate_card(c, intent)[0] for c in (gram, yoga, ideapad)]
    ranked = sort_and_group_cards(scored, "relevance", group_by_family=True)
    rec = select_best_recommendation(ranked, intent)

    assert rec is not None
    assert rec["verdict_title"] == "Best overall choice"
    assert rec["variant_id"] == "ideapad"
    assert rec["battery_evidence"]["evidence_type"] == "capacity_supporting_only"
    assert any("not measured" in c.lower() for c in rec["compromises"])
    assert rec["runner_up_comparison"] is not None
    assert len(rec["runner_up_comparison"]["why_winner_beats_runner_up"]) >= 1
    assert len(rec["runner_up_comparison"]["what_runner_up_does_better"]) >= 1
    assert any(alt["variant_id"] == "gram" for alt in rec["priority_alternatives"])


def test_recommendation_changes_when_user_priorities_shift_to_gaming() -> None:
    gaming_intent = understand_query("best gaming laptop with RTX 4070 under 2 lakh")
    ultrabook = _candidate(
        vid="ultra",
        title="Thin Ultrabook 14",
        cpu="Intel Core Ultra 7 258V",
        gpu="Intel Arc Graphics 140V",
        ram_gb=32,
        panel="OLED",
        nits=1000,
        battery_wh=80.0,
        weight_kg=1.35,
    )
    gamer = _candidate(
        vid="gamer",
        title="Nitro Gaming 16",
        cpu="AMD Ryzen 9 8945HS",
        gpu="NVIDIA GeForce RTX 4070",
        ram_gb=32,
        panel="IPS",
        res="2560 X 1600",
        nits=450,
        hz=165,
        battery_wh=76.0,
        weight_kg=2.20,
        price_inr="145000.00",
    )
    scored = [score_and_annotate_card(c, gaming_intent)[0] for c in (ultrabook, gamer)]
    ranked = sort_and_group_cards(scored, "relevance", group_by_family=True)
    rec = select_best_recommendation(ranked, gaming_intent)

    assert rec is not None
    assert rec["variant_id"] == "gamer"


def test_missing_primary_evidence_prevents_unverified_candidate_winning() -> None:
    intent = understand_query(_STUDENT_QUERY)
    unverified_oled = _candidate(
        vid="unverified",
        title="Unverified OLED 14",
        panel="OLED",
        res="2880 X 1800",
        nits=None,
        battery_wh=None,
        wifi_h=None,
        weight_kg=None,
        pro_exact=0,
    )
    verified_ips = _candidate(
        vid="verified",
        title="Verified IPS Endurance 14",
        panel="IPS",
        res="2560 X 1600",
        nits=420,
        hz=120,
        battery_wh=76.0,
        wifi_h=15.5,
        weight_kg=1.35,
        pro_exact=1,
    )

    scored = [score_and_annotate_card(c, intent)[0] for c in (unverified_oled, verified_ips)]
    ranked = sort_and_group_cards(scored, "relevance", group_by_family=True)
    rec = select_best_recommendation(ranked, intent)

    assert rec is not None
    assert rec["variant_id"] == "verified"
    assert rec["battery_evidence"]["evidence_type"] == "measured_independent"
