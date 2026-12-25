"""Regression tests proving brand-neutral MCDA ranking, hard constraints, and diversity."""

from __future__ import annotations

from typing import Any

from app.modules.discovery.open_world.live_adapters import _select_search_terms
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import score_and_annotate_card, sort_and_group_cards

_VALIDATION_QUERIES = [
    "Best programming laptop under ₹90,000",
    "Best laptop for programming and light video editing under ₹1 lakh",
    "Lightweight laptop with excellent display quality",
    "Gaming laptop with good battery life",
    "Best laptop for AI/ML development",
    "Best all-round laptop for a CSE student",
    "Laptop with RTX 4060 or better and 32GB RAM",
    "Best laptop for simulations and engineering workloads",
]


def _make_card(
    *,
    variant_id: str,
    product_id: str,
    family_slug: str,
    brand: str,
    title: str,
    price_inr: str | None = "89999.00",
    specs: list[dict[str, Any]] | None = None,
    pro_exact: int = 0,
    pro_family: int = 0,
    pro_ratio: float | None = None,
    owner_cnt: int = 0,
) -> dict[str, Any]:
    default_specs = [
        {"attr_key": "cpu", "value_text": "AMD Ryzen 7 8845HS", "is_verified": True},
        {"attr_key": "gpu", "value_text": "NVIDIA GeForce RTX 4060", "is_verified": True},
        {"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True},
        {"attr_key": "storage_gb", "value_text": "1 TB", "is_verified": True},
        {"attr_key": "panel_type", "value_text": "IPS", "is_verified": True},
        {"attr_key": "resolution", "value_text": "WQXGA", "is_verified": True},
        {"attr_key": "weight_kg", "value_text": "1.9 kg", "is_verified": True},
        {"attr_key": "battery_wh", "value_text": "73 Wh", "is_verified": True},
    ]
    return {
        "product_id": product_id,
        "variant_id": variant_id,
        "family_slug": family_slug,
        "brand": brand,
        "title": title,
        "variant_label": "Standard Config",
        "price_inr": price_inr,
        "specifications": default_specs if specs is None else specs,
        "review_summary": {
            "pro_review_count": pro_exact + pro_family,
            "pro_review_exact_count": pro_exact,
            "pro_review_family_count": pro_family,
            "pro_score_ratio": pro_ratio,
            "owner_review_count": owner_cnt,
        },
    }


def test_brand_swap_produces_identical_match_score() -> None:
    brands = [
        ("ASUS", "ASUS ROG Zephyrus G14"),
        ("Lenovo", "Lenovo Legion Slim 5"),
        ("HP", "HP Omen Transcend 14"),
        ("Dell", "Dell G15"),
        ("Acer", "Acer Predator Helios 14"),
    ]
    for q in _VALIDATION_QUERIES:
        intent = understand_query(q)
        scores = []
        for idx, (brand, title) in enumerate(brands):
            card = _make_card(
                variant_id=f"v-{idx}",
                product_id=f"p-{idx}",
                family_slug=f"fam-{idx}",
                brand=brand,
                title=title,
            )
            annotated, score, _, _ = score_and_annotate_card(card, intent)
            scores.append(score)
            assert annotated["ranking_breakdown"]["review_scope"] == "none"
        assert len(set(scores)) == 1, f"Brand bias detected for query {q!r}: {scores}"


def test_evidence_volume_and_review_count_do_not_inflate_match_score() -> None:
    intent = understand_query("Best programming laptop under ₹90,000")
    sparse = _make_card(
        variant_id="v1",
        product_id="p1",
        family_slug="lenovo-ideapad",
        brand="Lenovo",
        title="Lenovo IdeaPad Pro",
        price_inr="85000.00",
        pro_exact=0,
        owner_cnt=0,
    )
    heavy_ev = _make_card(
        variant_id="v2",
        product_id="p2",
        family_slug="asus-zephyrus-g14",
        brand="ASUS",
        title="ASUS ROG Zephyrus G14",
        price_inr="85000.00",
        pro_exact=12,
        owner_cnt=50,
        pro_ratio=0.80,  # neutral editorial score
    )
    s_card, s_score, _, _ = score_and_annotate_card(sparse, intent)
    h_card, h_score, _, _ = score_and_annotate_card(heavy_ev, intent)

    assert s_score == h_score
    assert h_card["evidence_confidence"] == "high"
    assert h_card["evidence_score"] > s_card["evidence_score"]


def test_unknown_weight_is_neutral_not_penalized_below_heavy_laptop() -> None:
    intent = understand_query("Lightweight laptop with excellent display quality")
    unknown_wt = _make_card(
        variant_id="u1",
        product_id="p1",
        family_slug="dell-inspiron",
        brand="Dell",
        title="Dell Inspiron 14",
        specs=[
            {"attr_key": "panel_type", "value_text": "IPS", "is_verified": True},
            {"attr_key": "cpu", "value_text": "Intel Core Ultra 7 155H", "is_verified": True},
        ],
    )
    heavy_verified = _make_card(
        variant_id="h1",
        product_id="p2",
        family_slug="asus-strix",
        brand="ASUS",
        title="ASUS ROG Strix G16",
        specs=[
            {"attr_key": "panel_type", "value_text": "IPS", "is_verified": True},
            {"attr_key": "cpu", "value_text": "Intel Core Ultra 7 155H", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "2.6 kg", "is_verified": True},
        ],
    )
    u_card, u_score, _, _ = score_and_annotate_card(unknown_wt, intent)
    h_card, h_score, _, _ = score_and_annotate_card(heavy_verified, intent)

    assert u_card["ranking_breakdown"]["dimensions"]["portability"] is None
    assert u_score > h_score


def test_gpu_and_ram_hard_constraints_cannot_be_overridden() -> None:
    intent = understand_query("Laptop with RTX 4060 or better and 32GB RAM")
    compliant_5080 = _make_card(
        variant_id="c1",
        product_id="p1",
        family_slug="lenovo-legion",
        brand="Lenovo",
        title="Lenovo Legion Pro",
        specs=[
            {"attr_key": "gpu", "value_text": "NVIDIA GeForce RTX 5080 Laptop", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "64 GB", "is_verified": True},
            {"attr_key": "cpu", "value_text": "Intel Core Ultra 9 275HX", "is_verified": True},
        ],
    )
    compliant_4060 = _make_card(
        variant_id="c2",
        product_id="p2",
        family_slug="hp-omen",
        brand="HP",
        title="HP Omen 16",
        specs=[
            {"attr_key": "gpu", "value_text": "NVIDIA GeForce RTX 4060", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
            {"attr_key": "cpu", "value_text": "AMD Ryzen 7 8845HS", "is_verified": True},
        ],
    )
    non_compliant = _make_card(
        variant_id="nc",
        product_id="p3",
        family_slug="asus-zephyrus",
        brand="ASUS",
        title="ASUS ROG Zephyrus G14",
        specs=[
            {"attr_key": "gpu", "value_text": "NVIDIA GeForce RTX 4050", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "1.5 kg", "is_verified": True},
            {"attr_key": "battery_wh", "value_text": "90 Wh", "is_verified": True},
        ],
        pro_exact=5,
        pro_ratio=0.95,
    )
    a1, _, _, _ = score_and_annotate_card(compliant_5080, intent)
    a2, _, _, _ = score_and_annotate_card(compliant_4060, intent)
    a3, _, _, _ = score_and_annotate_card(non_compliant, intent)

    assert a1["hard_constraints_status"] == "satisfied"
    assert a2["hard_constraints_status"] == "satisfied"
    assert a3["hard_constraints_status"] == "failed"
    assert a1["failed_requirements"] == []
    assert len(a3["failed_requirements"]) == 2

    ranked = sort_and_group_cards([a3, a2, a1], "relevance", group_by_family=True)
    assert [r["variant_id"] for r in ranked] == ["c1", "c2", "nc"]


def test_unpriced_flagship_does_not_beat_verified_budget_laptop() -> None:
    intent = understand_query("Best programming laptop under ₹90,000")
    unpriced_flagship = _make_card(
        variant_id="f1",
        product_id="pf1",
        family_slug="asus-zephyrus-g14",
        brand="ASUS",
        title="ASUS ROG Zephyrus G14 RTX 5080",
        price_inr=None,
        specs=[
            {"attr_key": "gpu", "value_text": "RTX 5080 Laptop", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "64 GB", "is_verified": True},
            {"attr_key": "cpu", "value_text": "Ryzen AI 9 HX 370", "is_verified": True},
        ],
    )
    priced_budget = _make_card(
        variant_id="b1",
        product_id="pb1",
        family_slug="lenovo-ideapad",
        brand="Lenovo",
        title="Lenovo IdeaPad Slim 5",
        price_inr="74990.00",
        specs=[
            {"attr_key": "cpu", "value_text": "AMD Ryzen 7 8845HS", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "16 GB", "is_verified": True},
            {"attr_key": "storage_gb", "value_text": "512 GB", "is_verified": True},
        ],
    )
    af, _, _, _ = score_and_annotate_card(unpriced_flagship, intent)
    ab, _, _, _ = score_and_annotate_card(priced_budget, intent)

    assert af["hard_constraints_status"] == "unverified"
    assert ab["hard_constraints_status"] == "satisfied"
    ranked = sort_and_group_cards([af, ab], "relevance", group_by_family=True)
    assert ranked[0]["variant_id"] == "b1"


def test_family_only_review_never_counted_as_exact_config() -> None:
    intent = understand_query("Best laptop for AI/ML development")
    card = _make_card(
        variant_id="v1",
        product_id="p1",
        family_slug="hp-omen-16",
        brand="HP",
        title="HP Omen 16",
        pro_exact=0,
        pro_family=3,
        pro_ratio=0.88,
    )
    annotated, _, _, _ = score_and_annotate_card(card, intent)
    assert annotated["ranking_breakdown"]["review_scope"] == "family_only"
    assert annotated["evidence_summary"]["pro_review_exact_count"] == 0
    assert annotated["evidence_summary"]["pro_review_family_count"] == 3


def test_family_grouping_prevents_single_family_flooding_top5() -> None:
    intent = understand_query("Best all-round laptop for a CSE student")
    cards = []
    for i in range(6):
        c, _, _, _ = score_and_annotate_card(
            _make_card(
                variant_id=f"z-{i}",
                product_id="pz",
                family_slug="asus-zephyrus-g14",
                brand="ASUS",
                title="ASUS ROG Zephyrus G14",
            ),
            intent,
        )
        cards.append(c)
    for b, fam in [("Lenovo", "lenovo-legion"), ("HP", "hp-omen"), ("Dell", "dell-xps"), ("Acer", "acer-swift")]:
        c, _, _, _ = score_and_annotate_card(
            _make_card(
                variant_id=f"o-{b}",
                product_id=f"p-{b}",
                family_slug=fam,
                brand=b,
                title=f"{b} Laptop",
            ),
            intent,
        )
        cards.append(c)

    grouped = sort_and_group_cards(cards, "relevance", group_by_family=True)
    assert len(grouped) == 5
    brands_top5 = {g["brand"] for g in grouped}
    assert brands_top5 == {"ASUS", "Lenovo", "HP", "Dell", "Acer"}
    zeph = next(g for g in grouped if g["brand"] == "ASUS")
    assert zeph["sibling_config_count"] == 5

    # Explicit family search keeps all variants expanded
    expanded = sort_and_group_cards(cards, "relevance", group_by_family=False)
    assert len(expanded) == 10


def test_search_terms_are_brand_balanced_not_zephyrus_first() -> None:
    for q in _VALIDATION_QUERIES:
        intent = understand_query(q)
        terms = _select_search_terms(intent, max_terms=5)
        assert not terms[0].lower().startswith("zephyrus"), f"Zephyrus still first for {q!r}: {terms}"
        distinct_brands = {t.split()[0].lower() for t in terms}
        assert len(distinct_brands) >= 4, f"Insufficient brand diversity in terms for {q!r}: {terms}"


def test_brand_diversity_guard_is_symmetric_and_respects_merit_gap() -> None:
    intent = understand_query("Best laptop for AI/ML development")
    for dominant in ("ASUS", "Lenovo"):
        other = "HP" if dominant == "ASUS" else "Acer"
        cards = []
        for i in range(4):
            c, _, _, _ = score_and_annotate_card(
                _make_card(
                    variant_id=f"d-{i}",
                    product_id=f"pd-{i}",
                    family_slug=f"{dominant.lower()}-line-{i}",
                    brand=dominant,
                    title=f"{dominant} Pro Series {i}",
                    specs=[
                        {"attr_key": "gpu", "value_text": "RTX 4070", "is_verified": True},
                        {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
                        {"attr_key": "cpu", "value_text": "Core Ultra 9 185H", "is_verified": True},
                    ],
                ),
                intent,
            )
            cards.append(c)
        competitive, _, _, _ = score_and_annotate_card(
            _make_card(
                variant_id="alt-1",
                product_id="palt-1",
                family_slug=f"{other.lower()}-competitive",
                brand=other,
                title=f"{other} Omen 16",
                specs=[
                    {"attr_key": "gpu", "value_text": "RTX 4060", "is_verified": True},
                    {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
                    {"attr_key": "cpu", "value_text": "Core Ultra 7 155H", "is_verified": True},
                ],
            ),
            intent,
        )
        cards.append(competitive)
        ranked = sort_and_group_cards(cards, "relevance", group_by_family=True, max_per_brand_top=2)
        dom_in_top3 = sum(1 for r in ranked[:3] if r["brand"] == dominant)
        assert dom_in_top3 == 2, f"Expected symmetric cap of 2 for {dominant}: {[r['brand'] for r in ranked[:5]]}"
        assert ranked[2]["brand"] == other

    # Verify weak alternative (>15 points worse) is NOT promoted over clearly better laptop
    superior_cards = []
    for i in range(3):
        c, _, _, _ = score_and_annotate_card(
            _make_card(
                variant_id=f"s-{i}",
                product_id=f"ps-{i}",
                family_slug=f"asus-ws-{i}",
                brand="ASUS",
                title=f"ASUS Workstation {i}",
                specs=[
                    {"attr_key": "gpu", "value_text": "RTX 5080", "is_verified": True},
                    {"attr_key": "ram_gb", "value_text": "64 GB", "is_verified": True},
                    {"attr_key": "cpu", "value_text": "Core Ultra 9 275HX", "is_verified": True},
                ],
            ),
            intent,
        )
        superior_cards.append(c)
    weak, _, _, _ = score_and_annotate_card(
        _make_card(
            variant_id="w-1",
            product_id="pw-1",
            family_slug="dell-entry",
            brand="Dell",
            title="Dell Entry Laptop",
            specs=[
                {"attr_key": "gpu", "value_text": "Intel UHD Graphics", "is_verified": True},
                {"attr_key": "ram_gb", "value_text": "8 GB", "is_verified": True},
                {"attr_key": "cpu", "value_text": "Core i3-1215U", "is_verified": True},
            ],
        ),
        intent,
    )
    superior_cards.append(weak)
    ranked_merit = sort_and_group_cards(superior_cards, "relevance", group_by_family=True, max_per_brand_top=2)
    assert ranked_merit[-1]["variant_id"] == "w-1"

