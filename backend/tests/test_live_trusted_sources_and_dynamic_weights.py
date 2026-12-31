"""Regression tests for live-every-time search, trusted-source gating/distinction & dynamic weights."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import delete, select

from app.core.database import async_session_factory
from app.modules.discovery.open_world.identity_and_evidence import resolve_and_verify_candidate
from app.modules.discovery.open_world.models import DiscoveryCandidate, DiscoveryJob
from app.modules.discovery.open_world.notebookcheck_price import (
    NB_NORM_EXACT,
    NB_NORM_FAMILY,
    classify_offer_provenance,
    select_best_offer_with_provenance,
)
from app.modules.discovery.open_world.orchestrator import run_discovery_search
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import (
    compute_intent_weights,
    score_and_annotate_card,
    sort_and_group_cards,
)
from app.modules.discovery.open_world.search_providers import (
    DiscoveredCandidatePayload,
    SourceDiscoveryBatch,
)
from app.modules.discovery.open_world.source_trust import (
    classify_source_trust,
    is_candidate_from_trusted_source,
)
from app.modules.pricing.models import Offer


def _mock_offer(
    *,
    price: str,
    seller_url: str,
    price_state: str = "cached",
    native_currency: str = "INR",
    normalization_version: str = "v1",
) -> Offer:
    return Offer(
        id=uuid.uuid4(),
        variant_id=uuid.uuid4(),
        seller_id=uuid.uuid4(),
        provenance_id=uuid.uuid4(),
        offer_url_hash="h" * 64,
        seller_url=seller_url,
        current_price=Decimal(price),
        native_price=Decimal(price),
        native_currency=native_currency,
        currency="INR",
        availability="in_stock",
        price_state=price_state,
        freshness_tier="recent_24h",
        last_verified_at=datetime.now(UTC),
        item_condition="new",
        tax_included=True,
        tax_status="included",
        platform_fee=Decimal("0.00"),
        other_charges=Decimal("0.00"),
        is_active=True,
        anomaly_flagged=False,
        normalization_version=normalization_version,
    )


def test_trusted_source_gate_allows_official_and_quarantines_untrusted() -> None:
    official_cand = DiscoveredCandidatePayload(
        source_key="asus_india_catalog",
        source_url="https://in.store.asus.com/rog-zephyrus-g14.html",
        title="ASUS ROG Zephyrus G14 GA403",
        brand="ASUS",
        model_number="GA403UV-QS085WS",
        specifications={"cpu": "Ryzen 9 8945HS", "gpu": "RTX 4060", "ram_gb": "16 GB"},
        evidence_type="manufacturer_official",
    )
    retail_cand = DiscoveredCandidatePayload(
        source_key="primeabgb_in",
        source_url="https://www.primeabgb.com/online-price-reviews-india/lenovo-loq/",
        title="Lenovo LOQ 15IRX9",
        brand="Lenovo",
        model_number="83DV007GIN",
        specifications={"cpu": "i7-13650HX", "gpu": "RTX 4060", "ram_gb": "16 GB"},
        evidence_type="authorized_retailer",
    )
    lab_cand = DiscoveredCandidatePayload(
        source_key="notebookcheck_catalog",
        source_url="https://www.notebookcheck.net/Lenovo-IdeaPad-Pro-5.997910.0.html",
        title="Lenovo IdeaPad Pro 5",
        brand="Lenovo",
        model_number="83D2001GIN",
        specifications={"cpu": "Ryzen AI 7 350", "ram_gb": "32 GB", "storage_gb": "1024 GB"},
        evidence_type="open_spec_catalog",
    )
    untrusted_cand = DiscoveredCandidatePayload(
        source_key="random_blog_scraper",
        source_url="https://random-deals-blog.example/cheap-laptop",
        title="Totally Legit Laptop Pro 99",
        brand="Generic",
        model_number="TL-99",
        specifications={"cpu": "Core Ultra 9", "ram_gb": "32 GB", "storage_gb": "1024 GB"},
        evidence_type="visible_dom",
    )

    assert resolve_and_verify_candidate(official_cand).lifecycle_state == "verified"
    assert resolve_and_verify_candidate(retail_cand).lifecycle_state == "verified"
    assert resolve_and_verify_candidate(lab_cand).lifecycle_state == "verified"

    untrusted_res = resolve_and_verify_candidate(untrusted_cand)
    assert untrusted_res.lifecycle_state == "quarantined"
    assert untrusted_res.failure_classification == "untrusted_source"

    ok, info = is_candidate_from_trusted_source(
        "random_blog_scraper", "https://random-deals-blog.example/x", "visible_dom"
    )
    assert ok is False
    assert info["source_trust_tier"] == "untrusted"
    assert info["is_trusted_source"] is False


def test_price_provenance_distinction_and_official_brand_priority() -> None:
    official_offer = _mock_offer(
        price="149990.00",
        seller_url="https://in.store.asus.com/product/g14",
        price_state="live",
    )
    retail_live = _mock_offer(
        price="145990.00",
        seller_url="https://www.primeabgb.com/product/g14",
        price_state="live",
    )
    retail_cached = _mock_offer(
        price="144000.00",
        seller_url="https://www.vishalperipherals.com/products/g14",
        price_state="cached",
    )
    nb_exact = _mock_offer(
        price="138000.00",
        seller_url="https://www.notebookcheck.net/asus-g14.123.0.html",
        price_state="cached",
        native_currency="EUR",
        normalization_version=NB_NORM_EXACT,
    )
    nb_family = _mock_offer(
        price="120000.00",
        seller_url="https://www.notebookcheck.net/asus-g14-fam.456.0.html",
        price_state="cached",
        native_currency="EUR",
        normalization_version=NB_NORM_FAMILY,
    )
    user_confirmed_amz = _mock_offer(
        price="170000.00",
        seller_url="https://www.amazon.in/dp/B0CY2LDT1S",
        price_state="community_verified",
    )

    # Check individual classifications
    p_off = classify_offer_provenance(official_offer, "ASUS India Official Store", "manufacturer")
    assert p_off["price_source_kind"] == "official_brand_indian"
    assert p_off["source_trust_tier"] == "official_brand_store"
    assert p_off["is_official_brand"] is True
    assert p_off["is_trusted_source"] is True

    p_ret = classify_offer_provenance(retail_live, "PrimeABGB India", "retailer")
    assert p_ret["price_source_kind"] == "verified_indian_live"
    assert p_ret["source_trust_tier"] == "trusted_indian_retailer"
    assert p_ret["is_official_brand"] is False
    assert p_ret["is_trusted_source"] is True

    p_nb = classify_offer_provenance(nb_exact, "Notebookcheck International Reference", "distributor")
    assert p_nb["price_source_kind"] == "converted_international_reference"
    assert p_nb["source_trust_tier"] == "trusted_review_reference"
    assert p_nb["is_trusted_source"] is True

    p_usr = classify_offer_provenance(
        user_confirmed_amz, "Amazon India (User-Confirmed Reference)", "retailer"
    )
    assert p_usr["price_source_kind"] == "community_verified"
    assert p_usr["source_trust_tier"] == "community_verified"
    assert p_usr["is_trusted_source"] is False
    assert p_usr["is_official_brand"] is False

    # Check priority ordering: Official Brand Store > Retail Live > Retail Cached > NB Exact > NB Family > User Ref
    best, best_prov, sec = select_best_offer_with_provenance(
        [
            (user_confirmed_amz, "Amazon India (User-Confirmed Reference)", "retailer"),
            (nb_family, "Notebookcheck International Reference", "distributor"),
            (nb_exact, "Notebookcheck International Reference", "distributor"),
            (retail_cached, "Vishal Peripherals India", "retailer"),
            (retail_live, "PrimeABGB India", "retailer"),
            (official_offer, "ASUS India Official Store", "manufacturer"),
        ]
    )
    assert best is official_offer
    assert best_prov["source_trust_tier"] == "official_brand_store"
    assert sec is not None
    assert sec["price_source_kind"] == "converted_international_reference"

    # Without official brand store, live trusted retailer beats cached, NB, and user-confirmed
    best2, best_prov2, _ = select_best_offer_with_provenance(
        [
            (user_confirmed_amz, "Amazon India (User-Confirmed Reference)", "retailer"),
            (nb_exact, "Notebookcheck International Reference", "distributor"),
            (retail_cached, "Vishal Peripherals India", "retailer"),
            (retail_live, "PrimeABGB India", "retailer"),
        ]
    )
    assert best2 is retail_live
    assert best_prov2["source_trust_tier"] == "trusted_indian_retailer"

    # Trust classifier helper explicitly marks user-confirmed amazon.in as community_verified
    t_usr = classify_source_trust(
        url="https://www.amazon.in/dp/B0CY2LDT1S",
        seller_name="Amazon India (User-Confirmed Reference)",
        price_state="community_verified",
    )
    assert t_usr["source_trust_tier"] == "community_verified"
    assert t_usr["is_trusted_source"] is False


def test_dynamic_weights_shift_sharply_and_reorder_unranked_products() -> None:
    def _card(
        vid: str,
        title: str,
        cpu: str,
        gpu: str,
        ram: int,
        panel: str,
        res: str,
        nits: int,
        hz: int,
        wifi_h: float,
        weight_kg: float,
    ) -> dict[str, Any]:
        return {
            "product_id": f"p-{vid}",
            "variant_id": vid,
            "slug": vid,
            "title": title,
            "family_name": title,
            "brand": "GenericBrand",
            "variant_label": title,
            "price_inr": "120000.00",
            "price_state": "live",
            "price_source_kind": "official_brand_indian",
            "specifications": [
                {"attr_key": "cpu", "value_text": cpu, "is_verified": True},
                {"attr_key": "gpu", "value_text": gpu, "is_verified": True},
                {"attr_key": "ram_gb", "value_text": f"{ram} GB", "is_verified": True},
                {"attr_key": "storage_gb", "value_text": "1024 GB", "is_verified": True},
                {"attr_key": "panel_type", "value_text": panel, "is_verified": True},
                {"attr_key": "resolution", "value_text": res, "is_verified": True},
                {"attr_key": "brightness_nits", "value_text": f"{nits} nits", "is_verified": True},
                {"attr_key": "refresh_hz", "value_text": f"{hz} Hz", "is_verified": True},
                {"attr_key": "weight_kg", "value_text": f"{weight_kg} kg", "is_verified": True},
            ],
            "benchmarks_summary": {"battery_runtime_wifi_h": wifi_h},
            "review_summary": {"pro_review_exact_count": 1, "owner_review_count": 2},
        }

    # Intentionally shuffled/unranked set of 4 distinct laptop archetypes
    products = [
        _card(
            "oled_bat",
            "Display Endurance 14",
            "Intel Core Ultra 5 226V",
            "Intel Arc 130V",
            16,
            "OLED",
            "2880 X 1800",
            600,
            120,
            17.5,
            1.35,
        ),
        _card(
            "cpu_prog",
            "Coder Pro 16",
            "Intel Core Ultra 9 285HX",
            "Intel Arc",
            64,
            "IPS",
            "2560 X 1600",
            350,
            60,
            7.0,
            1.80,
        ),
        _card(
            "gamer",
            "RTX Beast 16",
            "AMD Ryzen 9 8945HS",
            "NVIDIA GeForce RTX 4080",
            32,
            "IPS",
            "2560 X 1600",
            450,
            240,
            5.0,
            2.45,
        ),
        _card(
            "ultralight",
            "Feather 13",
            "Intel Core Ultra 5 125U",
            "Intel Graphics",
            16,
            "IPS",
            "1920 X 1200",
            400,
            60,
            13.0,
            0.98,
        ),
    ]

    cases = [
        ("best display and battery laptop", "oled_bat", "display", "battery"),
        ("high cpu performance programming laptop", "cpu_prog", "performance", "programming_fit"),
        ("best gaming laptop with dedicated GPU", "gamer", "gpu_compute", "performance"),
        ("most lightweight portable ultrabook laptop", "ultralight", "portability", "battery"),
    ]
    for q_text, expected_winner, top_dim_a, top_dim_b in cases:
        intent = understand_query(q_text)
        w = compute_intent_weights(intent)
        assert w[top_dim_a] >= 0.30, f"{q_text} weights={w}"
        assert w[top_dim_b] >= 0.05, f"{q_text} weights={w}"
        scored = [score_and_annotate_card(p, intent)[0] for p in products]
        ranked = sort_and_group_cards(scored, "relevance", group_by_family=True)
        assert ranked[0]["variant_id"] == expected_winner, (
            f"Query '{q_text}' picked {ranked[0]['variant_id']} instead of {expected_winner}"
        )


@pytest.mark.asyncio
async def test_live_search_executes_every_time_by_default() -> None:
    calls = 0

    class _CountingAdapter:
        source_key = "open_icecat"

        async def discover(self, source: Any, intent: Any) -> SourceDiscoveryBatch:
            nonlocal calls
            _ = (source, intent)
            calls += 1
            return SourceDiscoveryBatch(
                source_key="open_icecat",
                status="no_product_exists",
                reason="counting probe",
            )

    job_ids: list[uuid.UUID] = []
    q = f"test live search probe {uuid.uuid4().hex[:8]} laptop"
    try:
        async with async_session_factory() as db:
            res1 = await run_discovery_search(
                db,
                raw_query=q,
                category="laptops-workstations",
                adapters_override={"open_icecat": _CountingAdapter()},
            )
            await db.commit()
            job_ids.append(uuid.UUID(res1["job_id"]))

            res2 = await run_discovery_search(
                db,
                raw_query=q,
                category="laptops-workstations",
                adapters_override={"open_icecat": _CountingAdapter()},
            )
            await db.commit()
            job_ids.append(uuid.UUID(res2["job_id"]))

        assert calls == 2
        assert res1["live_search_executed"] is True
        assert res1["cache_hit"] is False
        assert res2["live_search_executed"] is True
        assert res2["cache_hit"] is False
        assert isinstance(res1["dynamic_weights"], dict)
        assert sum(res1["dynamic_weights"].values()) == pytest.approx(1.0, abs=0.01)
    finally:
        async with async_session_factory() as db:
            if job_ids:
                await db.execute(delete(DiscoveryCandidate).where(DiscoveryCandidate.job_id.in_(job_ids)))
                await db.execute(delete(DiscoveryJob).where(DiscoveryJob.id.in_(job_ids)))
                await db.commit()
