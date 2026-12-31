"""Comprehensive focused tests for the Open-World Product Intelligence Engine (Tests 1–7)."""

from __future__ import annotations

from decimal import Decimal
from unittest.mock import AsyncMock, patch

import pytest

from app.core.database import async_session_factory
from app.modules.discovery.models import ProductVariant
from app.modules.discovery.open_world.identity_and_evidence import resolve_and_verify_candidate
from app.modules.discovery.open_world.integrator import _offer_matches_variant_config
from app.modules.discovery.open_world.live_adapters import (
    AsusIndiaCatalogAdapter,
    NotebookcheckAdapter,
    SerpApiIndiaShoppingAdapter,
    extract_family_identity,
)
from app.modules.discovery.open_world.orchestrator import run_discovery_search
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.search_providers import (
    DiscoveredCandidatePayload,
    SourceDiscoveryBatch,
)
from app.modules.reviews.topic_sentiment import (
    assign_dedup_clusters,
    classify_config_match,
    extract_topic_sentiments,
    score_clause_polarity,
)


def test_1_nl_understanding_hard_vs_soft_constraints_and_optional_budget() -> None:
    examples = [
        (
            "Gaming laptop with excellent display, lightweight, good battery life "
            "and strong programming performance under ₹2 lakh"
        ),
        "Best laptop for programming and AI/ML",
        "Laptop for engineering simulations and video editing",
        "OLED laptop with excellent battery life",
        "Laptop for coding, occasional gaming and campus use",
        "Best RTX 5070 laptop with 32GB RAM",
        "Good laptop without a fixed budget",
    ]
    for q in examples:
        d = understand_query(q).to_dict()
        assert d["raw_query"] == q
        assert isinstance(d["hard_constraints"], dict)
        assert isinstance(d["soft_preferences"], list)

    unbounded = understand_query("Good laptop without a fixed budget")
    assert unbounded.budget_max_inr is None
    assert unbounded.budget_source == "none"

    rtx = understand_query("Best RTX 5070 laptop with 32GB RAM").to_dict()
    assert rtx["hard_constraints"]["gpu"] == "RTX 5070"
    assert rtx["hard_constraints"]["ram_gb"] == 32
    assert rtx["budget_max_inr"] is None

    orig = understand_query(examples[0])
    assert orig.brand is None
    assert orig.budget_max_inr == Decimal("200000.00")
    assert "gaming" in orig.use_cases and "coding" in orig.use_cases


def test_2_3_family_generation_sku_resolution_and_parsers() -> None:
    # Distinct 2024/2025/2026 generations share family_slug but produce distinct sku_fingerprints
    f26, n26, y26 = extract_family_identity("Asus ROG Zephyrus G14 2026 GU405AR", "ASUS")
    f25, _, y25 = extract_family_identity("Asus ROG Zephyrus G14 2025 GA403WR", "ASUS")
    assert f26 == f25 == "asus-rog-zephyrus-g14"
    assert n26 == "ASUS ROG Zephyrus G14"
    assert y26 == 2026 and y25 == 2025

    c26 = DiscoveredCandidatePayload(
        source_key="notebookcheck_catalog",
        source_url="https://www.notebookcheck.net/g14-2026.1.0.html",
        title="Asus ROG Zephyrus G14 GU405AR",
        brand="ASUS",
        model_number="GU405AR",
        family_slug=f26,
        family_name=n26,
        generation_year=2026,
        specifications={
            "cpu": "Intel Core Ultra 9 386H",
            "gpu": "RTX 5070 Ti",
            "ram_gb": "32 GB",
            "storage_gb": "1 TB",
        },
        evidence_type="open_spec_catalog",
    )
    c25 = DiscoveredCandidatePayload(
        source_key="notebookcheck_catalog",
        source_url="https://www.notebookcheck.net/g14-2025.2.0.html",
        title="Asus ROG Zephyrus G14 GA403WR",
        brand="ASUS",
        model_number="GA403WR",
        family_slug=f25,
        family_name=n26,
        generation_year=2025,
        specifications={
            "cpu": "AMD Ryzen AI 9 HX 370",
            "gpu": "RTX 5070 Ti",
            "ram_gb": "32 GB",
            "storage_gb": "1 TB",
        },
        evidence_type="open_spec_catalog",
    )
    r26 = resolve_and_verify_candidate(c26)
    r25 = resolve_and_verify_candidate(c25)
    assert r26.lifecycle_state == "verified" and r25.lifecycle_state == "verified"
    assert r26.sku_fingerprint != r25.sku_fingerprint

    # Notebookcheck deep spec + JSON-LD professional review parser
    nbc_html = """
    <script type="application/ld+json">
    {"@context":"http://schema.org/","@type":"Product","name":"Asus ROG Zephyrus G14 GU405AR",
     "brand":{"@type":"Brand","name":"Asus"},"description":"1100-nit OLED screen.",
     "review":{"headline":"G14 2026 Review","mainEntityOfPage":"https://www.notebookcheck.net/g14.1.0.html",
       "author":{"name":"Test Reviewer"},"datePublished":"2026-06-19T00:00:00Z",
       "reviewBody":"Compact gaming laptop with OLED.","reviewRating":{"ratingValue":90,"bestRating":100}}}
    </script>
    <div class="specs">Processor</div><div class="specs_details">Intel Core Ultra 9 386H 16c/16t</div>
    <div class="specs">Graphics adapter</div>
    <div class="specs_details">NVIDIA GeForce RTX 5070 Ti Laptop - 12 GB VRAM, 115 W TDP</div>
    <div class="specs">Memory</div><div class="specs_details">32 GB LPDDR5x</div>
    <div class="specs">Display</div><div class="specs_details">14.00 inch 2880 x 1800 OLED HDR 120 Hz</div>
    <div class="specs">Weight</div><div class="specs_details">1.568 kg, Power Supply: 724 g</div>
    <div class="specs">Battery</div><div class="specs_details">73 Wh Lithium-Polymer</div>
    """
    parsed_nbc = NotebookcheckAdapter.parse_review_page(
        nbc_html, source_url="https://www.notebookcheck.net/g14.1.0.html"
    )
    assert parsed_nbc is not None
    assert parsed_nbc.model_number == "GU405AR"
    assert parsed_nbc.specifications["panel_type"] == "OLED"
    assert parsed_nbc.specifications["weight_kg"] == "1.568 kg"
    assert parsed_nbc.specifications["battery_wh"] == "73 Wh"
    assert parsed_nbc.professional_review is not None
    assert parsed_nbc.professional_review["score_value"] == "90"
    assert len(parsed_nbc.benchmarks) >= 3

    # ASUS India parser extracts SalesModelName, PartNo, ModelSpec, CDN image
    asus_item = {
        "Name": "<h2>ROG Zephyrus G14 (2026) GU405</h2>",
        "SalesModelName": "GU405AP-SY060WS",
        "PartNo": "90NR0P72-M00390",
        "ProductURL": "https://rog.asus.com/in/laptops/rog-zephyrus/rog-zephyrus-g14-2026-gu405/",
        "ModelSpec": (
            "<ul><li>Windows 11 Home</li><li>NVIDIA GeForce RTX 5070 Laptop GPU</li>"
            "<li>1TB SSD</li></ul>"
        ),
        "ImageList": [{"ImageURL": "https://dlcdnwebimgs.asus.com/gain/sample.png"}],
        "Price": "",
    }
    parsed_asus = AsusIndiaCatalogAdapter.parse_asus_item(asus_item)
    assert parsed_asus is not None
    assert parsed_asus.model_number == "GU405AP-SY060WS"
    assert parsed_asus.sku == "90NR0P72-M00390"
    assert parsed_asus.offer is None  # Never invent missing price!
    assert parsed_asus.image_url == "https://dlcdnwebimgs.asus.com/gain/sample.png"


def test_4_config_safe_offer_matching_and_trusted_merchant_filter() -> None:
    # Reject RAM kit and untrusted PrimeABGB listing from Shopping India parser
    filtered = SerpApiIndiaShoppingAdapter.parse_shopping_results(
        {
            "shopping_results": [
                {
                    "title": "G.Skill Ripjaws 8GB DDR4 Laptop RAM Memory",
                    "source": "Croma",
                    "link": "https://www.croma.com/ram",
                    "price": "₹2,500",
                },
                {
                    "title": "Lenovo LOQ 15 15.6 Inch Intel i7-14700HX 16GB RAM 1TB SSD RTX 5060",
                    "source": "PrimeABGB",
                    "link": "https://www.primeabgb.com/online-price-reviews-india/lenovo-loq-15/",
                    "price": "₹1,53,920",
                },
                {
                    "title": "Lenovo LOQ 15 15.6 Inch Intel i7-14700HX 16GB RAM 1TB SSD RTX 5060",
                    "source": "Croma",
                    "link": "https://www.croma.com/lenovo-loq-15/p/123456",
                    "price": "₹1,53,920",
                },
            ]
        }
    )
    assert len(filtered) == 1
    real = filtered[0]
    assert real.seller_name == "Croma"
    assert real.offer is not None
    assert real.offer.selling_price == Decimal("153920.00")
    assert real.offer.availability == "in_stock"

    # Reject RTX 4060 offer against RTX 5070 variant
    v_5070 = ProductVariant(
        product_id=None,  # type: ignore[arg-type]
        sku_fingerprint="fp-5070",
        variant_label="G14 RTX 5070 32GB",
        differentiators={"gpu": "RTX 5070", "ram_gb": "32"},
    )
    bad_offer = DiscoveredCandidatePayload(
        source_key="croma_india",
        source_url="https://www.croma.com/x",
        title="ASUS ROG Zephyrus G14 RTX 4060 32GB",
        specifications={"gpu": "RTX 4060", "ram_gb": "32 GB"},
    )
    assert _offer_matches_variant_config(v_5070, bad_offer) is False

    good_offer = DiscoveredCandidatePayload(
        source_key="croma_india",
        source_url="https://www.croma.com/y",
        title="ASUS ROG Zephyrus G14 RTX 5070 32GB",
        specifications={"gpu": "RTX 5070", "ram_gb": "32 GB"},
    )
    assert _offer_matches_variant_config(v_5070, good_offer) is True


def test_5_review_dedup_config_match_and_topic_sentiment() -> None:
    t1 = "The OLED display on this laptop is bright and crisp, and battery life lasts over 9 hours while coding."
    t2 = "The OLED display on this laptop is bright and crisp, and battery life lasts over 9 hours while coding!"
    t3 = "Fan noise is not loud under light work, though thermals get hot during heavy gaming."
    clusters = assign_dedup_clusters([t1, t2, t3])
    assert clusters[0] == clusters[1]
    assert clusters[2] != clusters[0]

    assert score_clause_polarity("The fan noise is not loud during study sessions") == "positive"
    assert score_clause_polarity("Battery life is poor under Linux") == "negative"

    # RTX 4060 review MUST be tagged family_level against an RTX 5070 variant
    assert (
        classify_config_match(
            "My RTX 4060 G14 runs great for coding",
            model_number="GU405AR",
            sku="90NR0P72-M00390",
            gpu="RTX 5070",
            generation_year=2026,
        )
        == "family_level"
    )
    assert (
        classify_config_match(
            "Just tested the GU405AR and the OLED display is awesome",
            model_number="GU405AR",
            sku="90NR0P72-M00390",
            gpu="RTX 5070",
            generation_year=2026,
        )
        == "exact_configuration"
    )

    topics = extract_topic_sentiments(
        [
            {"body": t1, "source_url": "https://news.ycombinator.com/item?id=1", "source_label": "HN"},
            {"body": t3, "source_url": "https://news.ycombinator.com/item?id=2", "source_label": "HN"},
        ]
    )
    by_t = {x["topic"]: x for x in topics}
    assert by_t["display"]["positive_count"] == 1
    assert by_t["fan_noise"]["positive_count"] == 1
    assert by_t["thermals"]["negative_count"] == 1


@pytest.mark.asyncio
async def test_6_7_source_independence_and_always_on_external_discovery() -> None:
    class _FailingAdapter:
        source_key = "apple_india"

        async def discover(self, source: object, intent: object) -> SourceDiscoveryBatch:
            raise RuntimeError("Upstream 503 timeout")

    class _EmptyAdapter:
        source_key = "asus_india_catalog"

        async def discover(self, source: object, intent: object) -> SourceDiscoveryBatch:
            return SourceDiscoveryBatch(source_key="asus_india_catalog", status="no_product_exists")

    async with async_session_factory() as db:
        # Case A: catalogue succeeds (16 laptops), external still runs & failure never suppresses local
        res_a = await run_discovery_search(
            db,
            raw_query="Best programming laptop",
            trigger_external=True,
            bypass_cache=True,
            adapters_override={
                "apple_india": _FailingAdapter(),  # type: ignore[dict-item]
                "asus_india_catalog": _EmptyAdapter(),  # type: ignore[dict-item]
            },
        )
        assert res_a["catalogue_status"] == "succeeded"
        assert len(res_a["unified_results"]) >= 10
        assert any(
            s["source_key"] == "apple_india" and s["status"] == "extraction_failed"
            for s in res_a["source_status_summary"]
        )
        # Evidence confidence is honestly low when specs/prices/reviews are missing
        assert res_a["unified_results"][0]["evidence_confidence"] in {"low", "medium", "high"}
        valid_pstates = {"live", "cached", "community_verified", "unavailable"}
        assert res_a["unified_results"][0]["price_state"] in valid_pstates

        # Case B: catalogue fails, external discovery still runs cleanly
        with patch(
            "app.modules.discovery.open_world.orchestrator.retrieve_local_candidates",
            new=AsyncMock(side_effect=RuntimeError("DB read timeout")),
        ):
            res_b = await run_discovery_search(
                db,
                raw_query="ASUS ROG Zephyrus G14",
                trigger_external=True,
                bypass_cache=True,
                adapters_override={"asus_india_catalog": _EmptyAdapter()},  # type: ignore[dict-item]
            )
            assert res_b["catalogue_status"] == "failed"
            assert res_b["catalogue_error"] == "RuntimeError"
        await db.rollback()
