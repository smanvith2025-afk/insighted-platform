"""Regression tests ensuring Discovery recommendations and Comparison verdicts use shared evaluation logic."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from app.modules.discovery.comparison import _compute_fair_verdict
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import (
    build_benchmarks_summary,
    candidate_ranking_sort_key,
    score_and_annotate_card,
    select_best_recommendation,
    sort_and_group_cards,
)

_PROG_DISPLAY_BAT_QUERY = "laptop suitable for programming, with a good display and battery"


def _make_card(
    *,
    vid: str,
    title: str,
    brand: str,
    price_inr: str,
    cpu: str,
    gpu: str,
    ram_gb: int = 32,
    storage_gb: int = 1024,
    panel: str = "IPS",
    res: str = "2560 X 1600",
    nits: int | None = 456,
    hz: int = 120,
    battery_wh: float | None = 76.0,
    wifi_h_in_bm: float | None = None,
    weight_kg: float | None = 1.40,
    completeness_pct: float = 95.0,
) -> tuple[dict[str, Any], list[Any]]:
    specs: list[dict[str, Any]] = [
        {"attr_key": "cpu", "value_text": cpu, "is_verified": True},
        {"attr_key": "gpu", "value_text": gpu, "is_verified": True},
        {"attr_key": "ram_gb", "value_text": f"{ram_gb} GB", "is_verified": True},
        {"attr_key": "storage_gb", "value_text": f"{storage_gb} GB", "is_verified": True},
        {"attr_key": "panel_type", "value_text": panel, "is_verified": True},
        {"attr_key": "resolution", "value_text": res, "is_verified": True},
        {"attr_key": "refresh_hz", "value_text": f"{hz} Hz", "is_verified": True},
    ]
    if nits is not None:
        specs.append({"attr_key": "brightness_nits", "value_text": f"{nits} nits", "is_verified": True})
    if battery_wh is not None:
        specs.append({"attr_key": "battery_wh", "value_text": f"{battery_wh} Wh", "is_verified": True})
    if weight_kg is not None:
        specs.append({"attr_key": "weight_kg", "value_text": f"{weight_kg} kg", "is_verified": True})

    bms: list[Any] = []
    if wifi_h_in_bm is not None:
        bms.append(
            SimpleNamespace(
                metric_name="Wi-Fi Web Surfing Battery Runtime",
                value_numeric=wifi_h_in_bm,
                test_methodology="Notebookcheck standardized WLAN test at ~150 nits.",
            )
        )
    if nits is not None:
        bms.append(
            SimpleNamespace(
                metric_name="Display Peak Brightness",
                value_numeric=float(nits),
                test_methodology="Measured peak luminance.",
            )
        )

    card: dict[str, Any] = {
        "product_id": f"p-{vid}",
        "variant_id": vid,
        "slug": vid,
        "title": title,
        "family_name": title,
        "brand": brand,
        "variant_label": f"{ram_gb}GB · {storage_gb}GB",
        "model_number": vid.upper(),
        "price_inr": price_inr,
        "price_state": "cached",
        "price_source_kind": "converted_international_reference",
        "price_provenance": {"is_international_reference": True},
        "specifications": specs,
        "benchmarks_summary": build_benchmarks_summary(bms),
        "review_summary": {
            "pro_review_count": 1,
            "pro_review_exact_count": 1,
            "pro_review_family_count": 0,
            "pro_score_label": "Notebookcheck 87/100",
            "owner_review_count": 5,
        },
        "_completeness_pct": completeness_pct,
    }
    return card, bms


def _headers_from_scored(scored_cards: list[dict[str, Any]]) -> list[dict[str, Any]]:
    headers: list[dict[str, Any]] = []
    for c in scored_cards:
        rb = c.get("ranking_breakdown") or {}
        headers.append(
            {
                "variant_id": c["variant_id"],
                "product_title": c["title"],
                "variant_label": c["variant_label"],
                "match_score": c["match_score"],
                "ranking_score": c.get("ranking_score", c["match_score"]),
                "rank_tier": rb.get("rank_tier", 0),
                "battery_evidence_type": rb.get("battery_evidence_type"),
                "evidence_confidence": c["evidence_confidence"],
                "spec_completeness_pct": c.get("_completeness_pct", 95.0),
                "critical_missing": [],
                "hard_constraints_status": c["hard_constraints_status"],
                "price_inr": c["price_inr"],
                "price_state": c["price_state"],
                "price_source_kind": c["price_source_kind"],
                "price_provenance": c["price_provenance"],
                "review_coverage_state": "extracted_exact",
                "recurring_strengths": [],
            }
        )
    return headers


def test_shared_benchmark_summary_extracts_battery_and_display() -> None:
    bms = [
        SimpleNamespace(
            metric_name="Wi-Fi Web Surfing Battery Runtime",
            value_numeric=18.1,
            test_methodology="WLAN ~150 nits",
        ),
        SimpleNamespace(
            metric_name="Display Peak Brightness",
            value_numeric=456.0,
            test_methodology="Colorimeter",
        ),
    ]
    summary = build_benchmarks_summary(bms)
    assert summary["battery_runtime_wifi_h"] == 18.1
    assert summary["battery_test_methodology"] == "WLAN ~150 nits"
    assert summary["display_peak_brightness_nits"] == 456.0


def test_three_product_programming_display_battery_consistency() -> None:
    """Discovery #1, select_best_recommendation, and Comparison verdict agree when evaluated on the same query."""
    intent = understand_query(_PROG_DISPLAY_BAT_QUERY)

    p1, _ = _make_card(
        vid="g14",
        title="ASUS ROG Zephyrus G14",
        brand="Asus",
        price_inr="228060.80",
        cpu="AMD Ryzen 9 6900HS 8c/16t",
        gpu="AMD Radeon RX 6800S",
        panel="IPS",
        res="2560 X 1600",
        nits=456,
        hz=120,
        battery_wh=76.0,
        wifi_h_in_bm=18.1,
        weight_kg=1.71,
        completeness_pct=100.0,
    )
    p2, _ = _make_card(
        vid="ideapad",
        title="Lenovo IdeaPad Pro 5",
        brand="Lenovo",
        price_inr="98108.80",
        cpu="AMD Ryzen AI 7 350 8c/16t",
        gpu="AMD Radeon 860M",
        panel="OLED",
        res="2880 X 1800",
        nits=1100,
        hz=120,
        battery_wh=84.0,
        wifi_h_in_bm=None,
        weight_kg=1.40,
        completeness_pct=93.0,
    )
    p3, _ = _make_card(
        vid="yoga",
        title="Lenovo Yoga 7 14",
        brand="Lenovo",
        price_inr="148700.80",
        cpu="Intel Core Ultra 7 258V 8c/8t",
        gpu="Intel Arc Graphics 140V",
        panel="OLED",
        res="2880 X 1800",
        nits=1000,
        hz=120,
        battery_wh=70.0,
        wifi_h_in_bm=None,
        weight_kg=1.39,
        completeness_pct=89.3,
    )

    scored = [score_and_annotate_card(c, intent)[0] for c in (p1, p2, p3)]
    disc_ranked = sort_and_group_cards(scored, "relevance", group_by_family=True, max_per_brand_top=2)
    disc_winner = select_best_recommendation(disc_ranked, intent)
    cmp_verdict = _compute_fair_verdict(
        _headers_from_scored(scored),
        scored,
        workload="programming",
        budget_cap_inr=None,
    )

    assert disc_winner is not None
    assert cmp_verdict["status"] == "evidence_backed"
    assert disc_ranked[0]["variant_id"] == cmp_verdict["recommended_variant_id"]
    assert disc_winner["variant_id"] == cmp_verdict["recommended_variant_id"]
    # Asymmetry between measured battery runtime vs capacity-only must be surfaced honestly
    assert any("not independently measured" in u.lower() for u in cmp_verdict["uncertainties"])


def test_comparison_uses_ranking_score_and_missing_evidence_like_discovery() -> None:
    """A candidate missing primary weighted criteria cannot beat a fully verified candidate in comparison."""
    intent = understand_query(_PROG_DISPLAY_BAT_QUERY)

    sparse, _ = _make_card(
        vid="sparse",
        title="Sparse Spec Laptop",
        brand="BrandA",
        price_inr="100000.00",
        cpu="AMD Ryzen 9 8945HS",
        gpu="AMD Radeon 780M",
        panel="OLED",
        res="2880 X 1800",
        nits=None,
        battery_wh=None,
        wifi_h_in_bm=None,
        weight_kg=1.35,
        completeness_pct=65.0,
    )
    complete, _ = _make_card(
        vid="complete",
        title="Verified Complete Laptop",
        brand="BrandB",
        price_inr="105000.00",
        cpu="AMD Ryzen AI 7 350",
        gpu="AMD Radeon 860M",
        panel="OLED",
        res="2880 X 1800",
        nits=500,
        hz=120,
        battery_wh=80.0,
        wifi_h_in_bm=14.0,
        weight_kg=1.40,
        completeness_pct=96.0,
    )

    scored = [score_and_annotate_card(c, intent)[0] for c in (sparse, complete)]
    disc_ordered = sorted(scored, key=candidate_ranking_sort_key)
    verdict = _compute_fair_verdict(
        _headers_from_scored(scored),
        scored,
        workload="programming",
        budget_cap_inr=None,
    )

    assert disc_ordered[0]["variant_id"] == "complete"
    assert verdict["recommended_variant_id"] == "complete"


def test_consistency_holds_when_priorities_shift_to_gaming() -> None:
    gaming_intent = understand_query("best gaming laptop with RTX 4070 under 2 lakh")
    ultra, _ = _make_card(
        vid="ultra",
        title="Thin Ultrabook 14",
        brand="BrandA",
        price_inr="125000.00",
        cpu="Intel Core Ultra 7 258V",
        gpu="Intel Arc Graphics 140V",
        panel="OLED",
        nits=1000,
        battery_wh=80.0,
        weight_kg=1.35,
    )
    gamer, _ = _make_card(
        vid="gamer",
        title="RTX Gaming 16",
        brand="BrandB",
        price_inr="165000.00",
        cpu="AMD Ryzen 9 8945HS",
        gpu="NVIDIA GeForce RTX 4070",
        panel="IPS",
        nits=500,
        hz=165,
        battery_wh=76.0,
        weight_kg=2.20,
    )

    scored = [score_and_annotate_card(c, gaming_intent)[0] for c in (ultra, gamer)]
    disc_ranked = sort_and_group_cards(scored, "relevance", group_by_family=True)
    verdict = _compute_fair_verdict(
        _headers_from_scored(scored),
        scored,
        workload="gaming",
        budget_cap_inr=None,
    )
    assert disc_ranked[0]["variant_id"] == "gamer"
    assert verdict["recommended_variant_id"] == "gamer"
