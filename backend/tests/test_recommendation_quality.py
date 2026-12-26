"""Regression tests guaranteeing strict separation of suitability and evidence.

Covers every invariant required by Recommendation Quality Correction:
- Evidence volume / review count / spec density / price presence NEVER inflate match_score.
- Missing attributes mean UNKNOWN (never average 50.0, lightweight, or good brightness).
- Malformed numeric spec outliers (e.g., 0 nits, 100 nits, 4.00 kg) are ignored as unknown.
- Hard constraints (budget, explicit max_weight_kg, GPU, RAM) remain strictly enforced.
- `evidence_readiness` qualifies results honestly without acting as a ranking bonus.
- Mandatory query: "Programming laptop, lightweight, under ₹1.5 lakh, good display."
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import score_and_annotate_card, sort_and_group_cards

_MANDATORY_QUERY = "Programming laptop, lightweight, under ₹1.5 lakh, good display."


def _card(
    *,
    variant_id: str,
    brand: str = "BrandA",
    title: str = "Test Laptop",
    family_slug: str | None = None,
    price_inr: str | None = "95000.00",
    specs: list[dict[str, Any]] | None = None,
    pro_exact: int = 0,
    pro_family: int = 0,
    pro_ratio: float | None = None,
    owner_cnt: int = 0,
) -> dict[str, Any]:
    return {
        "product_id": f"p-{variant_id}",
        "variant_id": variant_id,
        "family_slug": family_slug or f"fam-{variant_id}",
        "brand": brand,
        "title": title,
        "variant_label": "Standard",
        "price_inr": price_inr,
        "specifications": specs if specs is not None else [],
        "review_summary": {
            "pro_review_count": pro_exact + pro_family,
            "pro_review_exact_count": pro_exact,
            "pro_review_family_count": pro_family,
            "pro_score_ratio": pro_ratio,
            "owner_review_count": owner_cnt,
        },
    }


def test_mandatory_query_extracts_all_requirement_tiers() -> None:
    intent = understand_query(_MANDATORY_QUERY)
    d = intent.to_dict()
    assert intent.budget_max_inr == Decimal("150000.00")
    assert d["hard_constraints"]["budget_max_inr"] == "150000.00"
    assert "programming" in intent.feature_preferences
    assert "lightweight" in intent.feature_preferences
    assert "good_display" in intent.feature_preferences
    assert "lightweight" in d["important_preferences"]
    assert "good_display" in d["important_preferences"]
    assert "programming" in d["important_preferences"]


def test_review_volume_and_score_never_inflate_match_score() -> None:
    intent = understand_query(_MANDATORY_QUERY)
    base_specs = [
        {"attr_key": "cpu", "value_text": "AMD Ryzen AI 7 350", "is_verified": True},
        {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
        {"attr_key": "storage_gb", "value_text": "1 TB", "is_verified": True},
        {"attr_key": "weight_kg", "value_text": "1.35 kg", "is_verified": True},
        {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
        {"attr_key": "resolution", "value_text": "2880 X 1800", "is_verified": True},
    ]
    unreviewed = _card(variant_id="unrev", specs=base_specs, pro_exact=0, owner_cnt=0, pro_ratio=None)
    heavily_reviewed = _card(
        variant_id="rev",
        specs=base_specs,
        pro_exact=10,
        owner_cnt=80,
        pro_ratio=0.96,
    )
    a_u, s_u, _, _ = score_and_annotate_card(unreviewed, intent)
    a_r, s_r, _, _ = score_and_annotate_card(heavily_reviewed, intent)

    assert s_u == s_r
    assert a_r["evidence_score"] > a_u["evidence_score"]


def test_extra_populated_specs_and_price_presence_do_not_inflate_match_score() -> None:
    intent = understand_query(_MANDATORY_QUERY)
    core_specs = [
        {"attr_key": "cpu", "value_text": "Intel Core Ultra 7 258V", "is_verified": True},
        {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
        {"attr_key": "weight_kg", "value_text": "1.25 kg", "is_verified": True},
        {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
        {"attr_key": "resolution", "value_text": "2880 X 1800", "is_verified": True},
    ]
    padded_specs = [
        *core_specs,
        {"attr_key": "webcam", "value_text": "1080p IR", "is_verified": True},
        {"attr_key": "speakers", "value_text": "Quad speakers", "is_verified": True},
        {"attr_key": "hdmi", "value_text": "HDMI 2.1", "is_verified": True},
        {"attr_key": "bluetooth", "value_text": "Bluetooth 5.4", "is_verified": True},
        {"attr_key": "warranty", "value_text": "1 Year", "is_verified": True},
        {"attr_key": "ethernet", "value_text": "No", "is_verified": True},
        {"attr_key": "keyboard", "value_text": "Backlit chiclet", "is_verified": True},
    ]
    unpriced = _card(variant_id="unp", price_inr=None, specs=core_specs)
    priced_padded = _card(variant_id="pp", price_inr="119990.00", specs=padded_specs)

    a_u, s_u, _, _ = score_and_annotate_card(unpriced, intent)
    a_p, s_p, _, _ = score_and_annotate_card(priced_padded, intent)

    assert s_u == s_p
    assert a_p["evidence_score"] > a_u["evidence_score"]
    assert a_u["evidence_readiness"] == "promising_needs_verification"
    assert a_p["evidence_readiness"] == "recommended"


def test_unknown_weight_is_not_credited_as_lightweight_from_screen_size() -> None:
    intent = understand_query(_MANDATORY_QUERY)
    no_weight = _card(
        variant_id="nw",
        specs=[
            {"attr_key": "display_inches", "value_text": "14 inch", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
            {"attr_key": "resolution", "value_text": "WUXGA", "is_verified": True},
        ],
    )
    a_nw, _, _, _ = score_and_annotate_card(no_weight, intent)
    assert a_nw["ranking_breakdown"]["dimensions"]["portability"] is None
    assert "weight_kg" in a_nw["ranking_breakdown"]["critical_missing_for_query"]
    assert a_nw["evidence_confidence"] != "high"
    assert a_nw["evidence_readiness"] != "recommended"


def test_unknown_cpu_never_beats_verified_modern_cpu_on_performance() -> None:
    intent = understand_query(_MANDATORY_QUERY)
    unknown_cpu = _card(
        variant_id="nocpu",
        specs=[{"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True}],
    )
    known_cpu = _card(
        variant_id="withcpu",
        specs=[
            {"attr_key": "cpu", "value_text": "Intel Core Ultra 5 125H", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True},
        ],
    )
    a_no, _, _, _ = score_and_annotate_card(unknown_cpu, intent)
    a_yes, _, _, _ = score_and_annotate_card(known_cpu, intent)

    assert a_no["ranking_breakdown"]["dimensions"]["performance"] is None
    assert a_yes["ranking_breakdown"]["dimensions"]["performance"] is not None
    assert a_yes["ranking_breakdown"]["dimensions"]["programming_fit"] > (
        a_no["ranking_breakdown"]["dimensions"]["programming_fit"]
    )


def test_unknown_brightness_tracked_and_malformed_outliers_ignored() -> None:
    intent = understand_query(_MANDATORY_QUERY)
    card_bad_nums = _card(
        variant_id="bad",
        specs=[
            {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
            {"attr_key": "resolution", "value_text": "2880 X 1800", "is_verified": True},
            {"attr_key": "brightness_nits", "value_text": "000 nits", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "4.0000 kg", "is_verified": True},
        ],
    )
    a_bad, _, _, _ = score_and_annotate_card(card_bad_nums, intent)
    assert "brightness_nits" in a_bad["ranking_breakdown"]["missing_attributes"]
    assert a_bad["ranking_breakdown"]["dimensions"]["portability"] is None
    assert a_bad["ranking_breakdown"]["dimensions"]["display"] > 90.0


def test_missing_data_is_not_diluted_toward_50_midpoint() -> None:
    intent = understand_query(_MANDATORY_QUERY)
    complete_good = _card(
        variant_id="cg",
        specs=[
            {"attr_key": "cpu", "value_text": "AMD Ryzen AI 7 350", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
            {"attr_key": "storage_gb", "value_text": "1 TB", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "1.35 kg", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
            {"attr_key": "resolution", "value_text": "2880 X 1800", "is_verified": True},
            {"attr_key": "battery_wh", "value_text": "84 Wh", "is_verified": True},
        ],
    )
    missing_battery = _card(
        variant_id="mb",
        specs=[
            {"attr_key": "cpu", "value_text": "AMD Ryzen AI 7 350", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
            {"attr_key": "storage_gb", "value_text": "1 TB", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "1.35 kg", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
            {"attr_key": "resolution", "value_text": "2880 X 1800", "is_verified": True},
        ],
    )
    _, s_cg, _, _ = score_and_annotate_card(complete_good, intent)
    a_mb, s_mb, _, _ = score_and_annotate_card(missing_battery, intent)
    assert a_mb["ranking_breakdown"]["dimensions"]["battery"] is None
    assert abs(s_mb - s_cg) <= 3.0  # NOT dragged down by a fake 50.0 midpoint!


def test_explicit_max_weight_and_budget_hard_constraints() -> None:
    intent = understand_query("Programming laptop under 1.5 kg under ₹1.2 lakh")
    assert intent.required_specs["max_weight_kg"] == 1.5

    compliant = _card(
        variant_id="ok",
        price_inr="98000.00",
        specs=[
            {"attr_key": "cpu", "value_text": "Intel Core Ultra 5 225H", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "1.32 kg", "is_verified": True},
        ],
    )
    unknown_wt = _card(
        variant_id="unk",
        price_inr="98000.00",
        specs=[
            {"attr_key": "cpu", "value_text": "Intel Core Ultra 5 225H", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True},
        ],
    )
    heavy_fail = _card(
        variant_id="hvy",
        price_inr="98000.00",
        specs=[
            {"attr_key": "cpu", "value_text": "Intel Core Ultra 9 285H", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "2.10 kg", "is_verified": True},
        ],
    )
    budget_fail = _card(
        variant_id="overb",
        price_inr="145000.00",
        specs=[
            {"attr_key": "cpu", "value_text": "Intel Core Ultra 9 285H", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "1.20 kg", "is_verified": True},
        ],
    )
    ao, _, _, _ = score_and_annotate_card(compliant, intent)
    au, _, _, _ = score_and_annotate_card(unknown_wt, intent)
    ah, _, _, _ = score_and_annotate_card(heavy_fail, intent)
    ab, _, _, _ = score_and_annotate_card(budget_fail, intent)

    assert ao["hard_constraints_status"] == "satisfied"
    assert au["hard_constraints_status"] == "unverified"
    assert ah["hard_constraints_status"] == "failed"
    assert ah["evidence_readiness"] == "does_not_meet_requirements"
    assert ab["hard_constraints_status"] == "failed"

    ranked = sort_and_group_cards([ab, ah, au, ao], "relevance", group_by_family=True)
    assert [r["variant_id"] for r in ranked[:2]] == ["ok", "unk"]
    assert set(r["variant_id"] for r in ranked[2:]) == {"hvy", "overb"}


def test_better_fitting_unpriced_laptop_outranks_evidence_rich_older_laptop() -> None:
    intent = understand_query(_MANDATORY_QUERY)
    older_rich = _card(
        variant_id="older",
        brand="BrandOld",
        title="Older Ultrabook 2022",
        price_inr="69990.00",
        pro_exact=3,
        owner_cnt=25,
        pro_ratio=0.82,
        specs=[
            {"attr_key": "cpu", "value_text": "Intel Core i7-1260P", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True},
            {"attr_key": "storage_gb", "value_text": "512 GB", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "1.11 kg", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "AMOLED", "is_verified": True},
            {"attr_key": "resolution", "value_text": "FHD", "is_verified": True},
            {"attr_key": "refresh_hz", "value_text": "60 Hz", "is_verified": True},
            {"attr_key": "battery_wh", "value_text": "63 Wh", "is_verified": True},
        ],
    )
    newer_better_less_ev = _card(
        variant_id="newer",
        brand="BrandNew",
        title="Modern Pro Ultrabook",
        price_inr=None,
        pro_exact=0,
        owner_cnt=0,
        specs=[
            {"attr_key": "cpu", "value_text": "AMD Ryzen AI 7 350", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
            {"attr_key": "storage_gb", "value_text": "1 TB", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "1.40 kg", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
            {"attr_key": "resolution", "value_text": "2880 X 1800", "is_verified": True},
            {"attr_key": "battery_wh", "value_text": "84 Wh", "is_verified": True},
        ],
    )
    a_old, s_old, _, _ = score_and_annotate_card(older_rich, intent)
    a_new, s_new, _, _ = score_and_annotate_card(newer_better_less_ev, intent)

    assert s_new > s_old
    assert a_old["evidence_score"] > a_new["evidence_score"]
    assert a_new["evidence_readiness"] == "promising_needs_verification"
    ranked = sort_and_group_cards([a_old, a_new], "relevance", group_by_family=True)
    assert ranked[0]["variant_id"] == "newer"


def test_sparse_gaming_laptop_cannot_cherry_pick_over_qualified_ultrabook() -> None:
    """Missing weight & display on a 'lightweight, good display' query must not beat
    a laptop that genuinely verifies CPU, RAM, OLED display, and lightweight chassis."""
    intent = understand_query(_MANDATORY_QUERY)
    cherry_picked_gaming = _card(
        variant_id="g-sparse",
        brand="BrandG",
        title="Heavy Gaming Laptop (Missing Weight & Display)",
        price_inr="149499.00",
        specs=[
            {"attr_key": "cpu", "value_text": "Intel Core i7 14700HX", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True},
        ],
    )
    qualified_ultra = _card(
        variant_id="ultra-ok",
        brand="BrandU",
        title="Qualified Ultrabook",
        price_inr=None,
        specs=[
            {"attr_key": "cpu", "value_text": "AMD Ryzen AI 7 350", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "1.40 kg", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
            {"attr_key": "resolution", "value_text": "2880 X 1800", "is_verified": True},
            {"attr_key": "battery_wh", "value_text": "84 Wh", "is_verified": True},
        ],
    )
    ag, _, _, _ = score_and_annotate_card(cherry_picked_gaming, intent)
    au, _, _, _ = score_and_annotate_card(qualified_ultra, intent)
    assert ag["ranking_breakdown"]["known_weight_coverage"] < 0.60
    assert au["ranking_breakdown"]["known_weight_coverage"] >= 0.60
    ranked = sort_and_group_cards([ag, au], "relevance", group_by_family=True)
    assert ranked[0]["variant_id"] == "ultra-ok"
    assert ag["evidence_readiness"] != "recommended"


def test_three_decimal_weight_and_comma_nits_parsing_never_truncates() -> None:
    """Regression: 3-decimal Notebookcheck weights (1.911 kg, 1.591 kg, 1.431 kg) and
    comma-formatted brightness (1,000-nit, 1,100 nits) must never truncate to their
    trailing digits (1.00 kg / 000 nits / 100 nits), and 8.80 inch must never parse as 80 in."""
    from decimal import Decimal

    from app.modules.discovery.open_world.identity_and_evidence import parse_numeric_spec
    from app.modules.discovery.open_world.live_adapters import _extract_specs_from_text

    assert parse_numeric_spec("weight_kg", "1.911 kg") == (Decimal("1.911"), "kg")
    assert parse_numeric_spec("weight_kg", "1.591 kg") == (Decimal("1.591"), "kg")
    assert parse_numeric_spec("weight_kg", "1.431 kg") == (Decimal("1.431"), "kg")
    assert parse_numeric_spec("weight_kg", "1.104 kg") == (Decimal("1.104"), "kg")
    assert parse_numeric_spec("weight_kg", "1430 g") == (Decimal("1.430"), "kg")

    # 8.80 inch tablet must not parse as 80 in
    assert parse_numeric_spec("display_inches", "8.80 inch") == (Decimal("8.80"), "in")
    assert parse_numeric_spec("display_inches", "80 in") == (None, None)

    # Comma-formatted nits must parse as 1000 / 1100 nits, never 000 / 100 nits
    s1 = _extract_specs_from_text("1,000-nit OLED at 120 Hz inside a convertible")
    assert s1.get("brightness_nits") == "1000 nits"
    s2 = _extract_specs_from_text("A 1,100 nit OLED and AMD Zen 5 in a creator laptop")
    assert s2.get("brightness_nits") == "1100 nits"
    s3 = _extract_specs_from_text("Low-noise 000 nits typo ignored")
    assert "brightness_nits" not in s3
