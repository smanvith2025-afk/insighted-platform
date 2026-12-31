"""Regression tests enforcing official brand & trusted Indian retailer sources only (no Notebookcheck discovery/pricing)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from app.modules.discovery.open_world.identity_and_evidence import resolve_and_verify_candidate
from app.modules.discovery.open_world.live_adapters import (
    AppleIndiaStoreAdapter,
    ExaOfficialSearchAdapter,
    SerpApiIndiaShoppingAdapter,
    SerperIndiaShoppingAdapter,
    TavilyOfficialSearchAdapter,
    _extract_inr_price_from_text,
    is_non_product_url,
)
from app.modules.discovery.open_world.catalogue_enrichment import (
    _candidate_matches_product,
    _is_variant_config_compatible,
)
from app.modules.discovery.models import ProductVariant
from app.modules.discovery.open_world.search_providers import DiscoveredCandidatePayload
from app.modules.discovery.open_world.notebookcheck_price import (
    NB_NORM_EXACT,
    classify_offer_provenance,
    is_plausible_laptop_price_inr,
    select_best_offer_with_provenance,
)
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.search_providers import build_default_open_world_adapters
from app.modules.discovery.open_world.source_registry import SOURCE_PROFILES
from app.modules.discovery.open_world.source_trust import (
    classify_source_trust,
    is_candidate_from_trusted_source,
)
from app.modules.pricing.models import Offer

import json
import httpx
import pytest


def _mock_offer(
    *,
    price: str,
    seller_url: str,
    price_state: str = "live",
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


def test_notebookcheck_is_disabled_and_excluded_from_discovery_sources() -> None:
    by_key = {p.source_key: p for p in SOURCE_PROFILES}
    nb = by_key["notebookcheck_catalog"]
    assert nb.activation_status == "disabled"
    assert nb.supports_product_info is False
    assert nb.supports_offers is False
    assert nb.supports_prices is False

    apple = by_key["apple_india"]
    assert apple.activation_status == "enabled"
    assert apple.supports_product_info is True
    assert apple.supports_prices is True

    for excluded_key in ("vishal_peripherals_in", "primeabgb_in", "mdcomputers_in", "vedantcomputers_in"):
        excl = by_key[excluded_key]
        assert excl.activation_status == "disabled"
        assert excl.permission_status == "restricted"
        assert excl.supports_product_info is False
        assert excl.supports_offers is False
        assert excl.supports_prices is False

    for api_key_name in ("tavily_search_api", "serpapi_shopping_in", "serper_shopping_in", "exa_search_api"):
        assert by_key[api_key_name].activation_status == "enabled"
        assert by_key[api_key_name].supports_prices is True

    adapters = build_default_open_world_adapters()
    assert "notebookcheck_catalog" not in adapters
    assert "vishal_peripherals_in" not in adapters
    assert "primeabgb_in" not in adapters
    assert "apple_india" in adapters
    assert "asus_india_catalog" in adapters
    assert "exa_search_api" in adapters
    assert "tavily_search_api" in adapters
    assert "serpapi_shopping_in" in adapters
    assert "serper_shopping_in" in adapters


def test_discovery_pricing_excludes_notebookcheck_international_references() -> None:
    nb_offer = _mock_offer(
        price="98108.80",
        seller_url="https://www.notebookcheck.net/Lenovo-IdeaPad-Pro-5.997910.0.html",
        price_state="cached",
        native_currency="EUR",
        normalization_version=NB_NORM_EXACT,
    )
    official_offer = _mock_offer(
        price="149900.00",
        seller_url="https://www.apple.com/in/shop/buy-mac/macbook-air",
        price_state="live",
    )
    retailer_offer = _mock_offer(
        price="145000.00",
        seller_url="https://www.croma.com/product/macbook-air",
        price_state="live",
    )
    user_ref = _mock_offer(
        price="170000.00",
        seller_url="https://www.amazon.in/dp/B0CY2LDT1S",
        price_state="community_verified",
    )

    # Notebookcheck-only variant MUST return unavailable when international refs excluded
    best_only_nb, prov_only_nb, sec_only_nb = select_best_offer_with_provenance(
        [(nb_offer, "Notebookcheck International Reference", "distributor")],
        exclude_international_references=True,
    )
    assert best_only_nb is None
    assert prov_only_nb["price_source_kind"] == "unavailable"
    assert sec_only_nb is None

    # Official Brand Store wins over Trusted Indian Retailer and User-Confirmed Reference
    best, prov, sec = select_best_offer_with_provenance(
        [
            (nb_offer, "Notebookcheck International Reference", "distributor"),
            (user_ref, "Amazon India (User-Confirmed Reference)", "retailer"),
            (retailer_offer, "Croma", "retailer"),
            (official_offer, "Apple India Official Store", "manufacturer"),
        ],
        exclude_international_references=True,
    )
    assert best is official_offer
    assert prov["source_trust_tier"] == "official_brand_store"
    assert prov["is_official_brand"] is True
    assert sec is None


def test_vishal_peripherals_is_untrusted_quarantined_and_excluded_from_pricing() -> None:
    trust = classify_source_trust(
        source_key="vishal_peripherals_in",
        url="https://www.vishalperipherals.com/products/msi-katana-15",
        seller_name="Vishal Peripherals India",
        seller_type="retailer",
        seller_domain="www.vishalperipherals.com",
        price_state="live",
    )
    assert trust["source_trust_tier"] == "untrusted"
    assert trust["is_trusted_source"] is False

    allowed, info = is_candidate_from_trusted_source(
        "vishal_peripherals_in",
        "https://www.vishalperipherals.com/products/msi-katana-15",
        "authorized_retailer",
    )
    assert allowed is False
    assert info["source_trust_tier"] == "untrusted"

    vishal_offer = _mock_offer(
        price="119990.00",
        seller_url="https://www.vishalperipherals.com/products/msi-katana-15",
        price_state="live",
    )
    prov = classify_offer_provenance(
        vishal_offer,
        "Vishal Peripherals India",
        "retailer",
        "www.vishalperipherals.com",
    )
    assert prov["source_trust_tier"] == "untrusted"
    assert prov["is_trusted_source"] is False
    assert prov["price_source_kind"] == "untrusted_retailer"

    croma_offer = _mock_offer(
        price="124990.00",
        seller_url="https://www.croma.com/msi-katana-15/p/12345",
        price_state="live",
    )
    best_only_vishal, prov_only_vishal, _ = select_best_offer_with_provenance(
        [(vishal_offer, "Vishal Peripherals India", "retailer", "www.vishalperipherals.com")],
        exclude_international_references=True,
        exclude_untrusted_sellers=True,
    )
    assert best_only_vishal is None
    assert prov_only_vishal["price_source_kind"] == "unavailable"

    best, best_prov, _ = select_best_offer_with_provenance(
        [
            (vishal_offer, "Vishal Peripherals India", "retailer", "www.vishalperipherals.com"),
            (croma_offer, "Croma", "retailer", "www.croma.com"),
        ],
        exclude_international_references=True,
        exclude_untrusted_sellers=True,
    )
    assert best is croma_offer
    assert best_prov["source_trust_tier"] == "trusted_indian_retailer"
    assert best_prov["seller_name"] == "Croma"


def test_primeabgb_md_vedant_are_untrusted_and_excluded_from_pricing() -> None:
    for skey, url, sname, sdom in (
        ("primeabgb_in", "https://www.primeabgb.com/online-price-reviews-india/lenovo-loq/", "PrimeABGB India", "www.primeabgb.com"),
        ("mdcomputers_in", "https://mdcomputers.in/lenovo-laptop", "MD Computers India", "mdcomputers.in"),
        ("vedantcomputers_in", "https://www.vedantcomputers.com/lenovo-laptop", "Vedant Computers India", "www.vedantcomputers.com"),
    ):
        trust = classify_source_trust(
            source_key=skey,
            url=url,
            seller_name=sname,
            seller_type="retailer",
            seller_domain=sdom,
            price_state="live",
        )
        assert trust["source_trust_tier"] == "untrusted"
        assert trust["is_trusted_source"] is False

        allowed, info = is_candidate_from_trusted_source(skey, url, "authorized_retailer")
        assert allowed is False
        assert info["source_trust_tier"] == "untrusted"

        off = _mock_offer(price="115000.00", seller_url=url, price_state="live")
        best_only, prov_only, _ = select_best_offer_with_provenance(
            [(off, sname, "retailer", sdom)],
            exclude_international_references=True,
            exclude_untrusted_sellers=True,
        )
        assert best_only is None
        assert prov_only["price_source_kind"] == "unavailable"


async def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


@pytest.mark.asyncio
async def test_tavily_adapter_filters_domains_and_requires_api_key() -> None:
    intent = understand_query("lenovo laptop under 2 lakh")
    empty_adapter = TavilyOfficialSearchAdapter(api_key="")
    res_empty = await empty_adapter.discover(None, intent)  # type: ignore[arg-type]
    assert res_empty.status == "approval_required"
    assert "TAVILY_API_KEY" in (res_empty.reason or "")

    captured: dict[str, object] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json={
                "results": [
                    {
                        "url": "https://www.lenovo.com/in/en/p/laptops/ideapad/83D2001GIN",
                        "title": "Lenovo IdeaPad Pro 5 14 OLED 83D2001GIN Laptop",
                        "content": "Intel Core Ultra 9 185H, 32GB LPDDR5X, 1TB SSD, 14 inch 2.8K OLED 120Hz. Price ₹1,69,990.",
                    },
                    {
                        "url": "https://www.croma.com/lenovo-yoga-slim-7-intel-core-ultra-5/p/305112",
                        "title": "Lenovo Yoga Slim 7 Laptop 16GB 512GB SSD",
                        "content": "Intel Core Ultra 5 125H, 16GB RAM, 512GB SSD, 14 inch OLED. Price ₹94,990.",
                    },
                    {
                        "url": "https://www.vishalperipherals.com/products/lenovo-legion-5",
                        "title": "Lenovo Legion 5 Laptop RTX 4060",
                        "content": "Intel Core i7 13650HX, 16GB DDR5, 1TB SSD, ₹1,20,000.",
                    },
                    {
                        "url": "https://www.primeabgb.com/online-price-reviews-india/lenovo-legion-5/",
                        "title": "Lenovo Legion 5 Laptop RTX 4060",
                        "content": "Intel Core i7 13650HX, 16GB DDR5, 1TB SSD, ₹1,18,000.",
                    },
                    {
                        "url": "https://www.notebookcheck.net/Lenovo-IdeaPad-Pro-5.997910.0.html",
                        "title": "Lenovo IdeaPad Pro 5 Review",
                        "content": "Intel Core Ultra 9 185H, 32GB RAM, 1TB SSD, 14 inch OLED, ₹1,40,000.",
                    },
                    {
                        "url": "https://random-deals-blog.example/lenovo-deal",
                        "title": "Lenovo ThinkPad Laptop Deal",
                        "content": "Intel Core Ultra 7 155H, 16GB RAM, 512GB SSD, ₹89,990.",
                    },
                ]
            },
        )

    adapter = TavilyOfficialSearchAdapter(
        api_key="tvly-test-secret",
        transport=httpx.MockTransport(_handler),
        resolver=_public_resolver,
    )
    batch = await adapter.discover(None, intent)  # type: ignore[arg-type]
    assert batch.status == "succeeded"
    assert len(batch.candidates) == 2

    sent_body = captured["body"]
    assert isinstance(sent_body, dict)
    inc = sent_body["include_domains"]
    assert "lenovo.com" in inc
    assert "apple.com" in inc
    assert "amazon.in" in inc
    assert "croma.com" in inc
    assert "vishalperipherals.com" not in inc
    assert "primeabgb.com" not in inc
    assert "notebookcheck.net" not in inc
    assert "vishalperipherals.com" in sent_body["exclude_domains"]
    assert "primeabgb.com" in sent_body["exclude_domains"]

    by_seller = {c.seller_name: c for c in batch.candidates}
    assert "Lenovo India Official Store" in by_seller
    assert by_seller["Lenovo India Official Store"].evidence_type == "manufacturer_official"
    assert by_seller["Lenovo India Official Store"].offer is not None
    assert by_seller["Lenovo India Official Store"].offer.selling_price == Decimal("169990.00")
    assert "Croma" in by_seller
    assert by_seller["Croma"].evidence_type == "authorized_retailer"
    assert by_seller["Croma"].offer is not None
    assert by_seller["Croma"].offer.selling_price == Decimal("94990.00")


@pytest.mark.asyncio
async def test_serpapi_and_serper_adapters_filter_trusted_merchants_only() -> None:
    intent = understand_query("macbook air laptop under 2 lakh")

    serpapi_empty = SerpApiIndiaShoppingAdapter(api_key="")
    assert (await serpapi_empty.discover(None, intent)).status == "approval_required"  # type: ignore[arg-type]

    serper_empty = SerperIndiaShoppingAdapter(api_key="")
    assert (await serper_empty.discover(None, intent)).status == "approval_required"  # type: ignore[arg-type]

    shared_items = [
        {
            "title": "Apple MacBook Air 13-inch M4 16GB 512GB SSD Laptop",
            "source": "Apple India",
            "link": "https://www.apple.com/in/shop/buy-mac/macbook-air",
            "price": "₹1,19,900",
            "extracted_price": 119900,
        },
        {
            "title": "ASUS Zenbook 14 OLED UX3405MA Core Ultra 5 16GB 1TB SSD Laptop",
            "source": "Flipkart",
            "link": "https://www.flipkart.com/asus-zenbook-14-oled/p/itm123",
            "price": "₹99,990",
        },
        {
            "title": "ASUS ROG Zephyrus G14 OLED RTX 4060 Laptop",
            "source": "Vishal Peripherals",
            "link": "https://www.vishalperipherals.com/products/g14",
            "price": "₹1,59,990",
            "extracted_price": 159990,
        },
        {
            "title": "ASUS ROG Zephyrus G14 OLED RTX 4060 Laptop",
            "source": "PrimeABGB",
            "link": "https://www.primeabgb.com/online-price-reviews-india/g14/",
            "price": "₹1,58,990",
            "extracted_price": 158990,
        },
        {
            "title": "Dell XPS 14 OLED 32GB 1TB SSD Laptop",
            "source": "ShadyGreyMarketTech",
            "link": "https://shady-grey-deals.example/xps-14",
            "price": "₹1,35,000",
            "extracted_price": 135000,
        },
    ]

    serpapi_adapter = SerpApiIndiaShoppingAdapter(
        api_key="serpapi-test-secret",
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json={"shopping_results": shared_items},
            )
        ),
        resolver=_public_resolver,
    )
    sp_batch = await serpapi_adapter.discover(None, intent)  # type: ignore[arg-type]
    assert sp_batch.status == "succeeded"
    assert [c.seller_name for c in sp_batch.candidates] == ["Apple India Official Store", "Flipkart"]
    assert sp_batch.candidates[0].evidence_type == "manufacturer_official"
    assert sp_batch.candidates[1].evidence_type == "authorized_retailer"

    serper_adapter = SerperIndiaShoppingAdapter(
        api_key="serper-test-secret",
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(
                200,
                headers={"content-type": "application/json"},
                json={"shopping": shared_items},
            )
        ),
        resolver=_public_resolver,
    )
    sr_batch = await serper_adapter.discover(None, intent)  # type: ignore[arg-type]
    assert sr_batch.status == "succeeded"
    assert [c.seller_name for c in sr_batch.candidates] == ["Apple India Official Store", "Flipkart"]
    assert sr_batch.candidates[1].offer is not None
    assert sr_batch.candidates[1].offer.selling_price == Decimal("99990.00")


@pytest.mark.asyncio
async def test_exa_adapter_filters_domains_and_requires_api_key() -> None:
    intent = understand_query("lenovo yoga pro 7 laptop under 2 lakh")
    empty_adapter = ExaOfficialSearchAdapter(api_key="")
    res_empty = await empty_adapter.discover(None, intent)  # type: ignore[arg-type]
    assert res_empty.status == "approval_required"
    assert "EXA_API_KEY" in (res_empty.reason or "")

    captured: dict[str, object] = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            json={
                "results": [
                    {
                        "url": "https://store.lenovo.com/in/en/yoga-pro-7-83e2005ein.html",
                        "title": "Lenovo Yoga Pro 7 14IMH9 OLED Laptop",
                        "text": "Intel Core Ultra 7 155H, 16GB LPDDR5X, 1TB SSD, 14.5 inch 3K OLED 120Hz. Price ₹1,39,990.",
                    },
                    {
                        "url": "https://www.amazon.in/dp/B0DPX6HWM3",
                        "title": "Lenovo Yoga Pro 7 AMD Ryzen AI 9 365 32GB/1TB SSD Laptop",
                        "text": "AMD Ryzen AI 9 365, 32GB LPDDR5X, 1TB SSD, 14.5 inch OLED 400 nits. Price ₹1,54,990.",
                    },
                    {
                        "url": "https://www.vishalperipherals.com/products/yoga-pro-7",
                        "title": "Lenovo Yoga Pro 7 OLED Laptop",
                        "text": "Intel Core Ultra 7 155H, 16GB RAM, 1TB SSD, ₹1,29,990.",
                    },
                    {
                        "url": "https://www.primeabgb.com/online-price-reviews-india/yoga-pro-7/",
                        "title": "Lenovo Yoga Pro 7 OLED Laptop",
                        "text": "Intel Core Ultra 7 155H, 16GB RAM, 1TB SSD, ₹1,28,990.",
                    },
                    {
                        "url": "https://www.notebookcheck.net/Lenovo-Yoga-Pro-7.999999.0.html",
                        "title": "Lenovo Yoga Pro 7 Review",
                        "text": "Intel Core Ultra 7 155H, 16GB RAM, 1TB SSD, ₹1,20,000.",
                    },
                ]
            },
        )

    adapter = ExaOfficialSearchAdapter(
        api_key="exa-test-secret",
        transport=httpx.MockTransport(_handler),
        resolver=_public_resolver,
    )
    batch = await adapter.discover(None, intent)  # type: ignore[arg-type]
    assert batch.status == "succeeded"
    assert len(batch.candidates) == 2

    sent_body = captured["body"]
    assert isinstance(sent_body, dict)
    assert "store.lenovo.com" in sent_body["includeDomains"]
    assert "primeabgb.com" not in sent_body["includeDomains"]
    assert "vishalperipherals.com" not in sent_body["includeDomains"]
    assert "primeabgb.com" in sent_body["excludeDomains"]
    assert sent_body["query"].startswith("lenovo yoga pro 7")

    by_seller = {c.seller_name: c for c in batch.candidates}
    assert "Lenovo India Official Store" in by_seller
    assert by_seller["Lenovo India Official Store"].evidence_type == "manufacturer_official"
    assert by_seller["Lenovo India Official Store"].offer is not None
    assert by_seller["Lenovo India Official Store"].offer.selling_price == Decimal("139990.00")
    assert "Amazon India" in by_seller
    assert by_seller["Amazon India"].evidence_type == "authorized_retailer"
    assert by_seller["Amazon India"].offer is not None
    assert by_seller["Amazon India"].offer.selling_price == Decimal("154990.00")


def test_catalogue_enrichment_matcher_rejects_wrong_model_accessories_and_mismatched_gpu() -> None:
    assert _candidate_matches_product(
        product_title="ASUS ROG Zephyrus G14",
        family_name="ASUS ROG Zephyrus G14",
        brand_name="ASUS",
        cand_title="ASUS ROG Zephyrus G14 14-inch OLED RTX 4060 16GB 1TB SSD Laptop",
        category_slug="laptops-workstations",
    ) is True
    # Wrong model number (G16 != G14)
    assert _candidate_matches_product(
        product_title="ASUS ROG Zephyrus G14",
        family_name="ASUS ROG Zephyrus G14",
        brand_name="ASUS",
        cand_title="ASUS ROG Zephyrus G16 16-inch OLED RTX 4070 Laptop",
        category_slug="laptops-workstations",
    ) is False
    # Accessory listing rejected
    assert _candidate_matches_product(
        product_title="ASUS ROG Zephyrus G14",
        family_name="ASUS ROG Zephyrus G14",
        brand_name="ASUS",
        cand_title="Silicone Keyboard Cover for ASUS ROG Zephyrus G14 Laptop",
        category_slug="laptops-workstations",
    ) is False
    # Wrong brand rejected
    assert _candidate_matches_product(
        product_title="Lenovo Yoga Pro 7",
        family_name="Lenovo Yoga Pro 7",
        brand_name="Lenovo",
        cand_title="HP Envy Yoga Pro 7 14-inch Laptop",
        category_slug="laptops-workstations",
    ) is False

    # GPU/RAM/CPU config compatibility
    v_4090 = ProductVariant(
        product_id=uuid.uuid4(),
        sku_fingerprint="fp-4090",
        variant_label="G14 RTX 4090 32GB",
        differentiators={"gpu": "RTX 4090", "ram_gb": "32", "cpu": "AMD Ryzen 9 8945HS"},
    )
    cand_4060 = DiscoveredCandidatePayload(
        source_key="serper_shopping_in",
        source_url="https://www.amazon.in/dp/B0TEST",
        title="ASUS ROG Zephyrus G14 RTX 4060 16GB",
        specifications={"gpu": "RTX 4060", "ram_gb": "16 GB", "cpu": "AMD Ryzen 9 8945HS"},
    )
    cand_4090 = DiscoveredCandidatePayload(
        source_key="serper_shopping_in",
        source_url="https://www.amazon.in/dp/B0TEST2",
        title="ASUS ROG Zephyrus G14 RTX 4090 32GB",
        specifications={"gpu": "RTX 4090", "ram_gb": "32 GB", "cpu": "AMD Ryzen 9 8945HS"},
    )
    assert _is_variant_config_compatible(
        variant=v_4090, existing_specs={}, cand=cand_4060, category_slug="laptops-workstations"
    )[0] is False
    assert _is_variant_config_compatible(
        variant=v_4090, existing_specs={}, cand=cand_4090, category_slug="laptops-workstations"
    )[0] is True


def test_landing_page_rejection_and_subbrand_matching() -> None:
    exa_cands = ExaOfficialSearchAdapter.parse_exa_results(
        {
            "results": [
                {
                    "url": "https://www.hp.com/in-en/shop/",
                    "title": "Shop HP.com India",
                    "text": "Intel Core Ultra 7 155H, 16GB RAM, 1TB SSD, ₹1,20,000 laptop.",
                },
                {
                    "url": "https://www.samsung.com/in/computers/galaxy-book/specs/",
                    "title": "Specs | Samsung India",
                    "text": "Intel Core Ultra 7 155H, 16GB RAM, 512GB SSD, laptop.",
                },
            ]
        }
    )
    assert exa_cands == []

    tav_cands = TavilyOfficialSearchAdapter.parse_tavily_results(
        {
            "results": [
                {
                    "url": "https://www.lenovo.com/in/en/deals/back-to-school/",
                    "title": "Back to School Laptop Deals | Lenovo India",
                    "content": "Intel Core i5 13420H, 16GB DDR5, 512GB SSD, laptop deals.",
                }
            ]
        }
    )
    assert tav_cands == []

    # Sub-brand matching & cleaned noisy titles
    assert _candidate_matches_product(
        product_title="ASUS ROG Zephyrus G14",
        family_name="ASUS ROG Zephyrus G14",
        brand_name="ASUS",
        cand_title="ROG Zephyrus G14 OLED RTX 4060 16GB 1TB SSD Laptop",
        category_slug="laptops-workstations",
    ) is True
    assert _candidate_matches_product(
        product_title="Dell G15 Performance Laptop",
        family_name="Dell G15 Performance Laptop",
        brand_name="Dell",
        cand_title="Dell G15 5530 Gaming Laptop Intel i5 13450HX RTX 3050 16GB 512GB",
        category_slug="laptops-workstations",
    ) is True


def test_emi_url_refurbished_and_multi_source_consensus_guards() -> None:
    # 1. EMI text skipped -> extracts full outright INR price
    p_full = _extract_inr_price_from_text(
        "From ₹37,483.00/mo. with instant cashback and No Cost EMI or ₹2,39,900.00"
    )
    assert p_full == Decimal("239900.00")
    assert _extract_inr_price_from_text("No Cost EMI ₹12,490 per month") is None

    # 2. Non-product URLs rejected
    assert is_non_product_url("https://www.amazon.in/razer-blade-18/s?k=razer+blade+18") is True
    assert is_non_product_url("https://www.reliancedigital.in/c/resource-center/bg/dell-xps-13-vs-dell-xps-14") is True
    assert is_non_product_url("https://www.amazon.in/dp/B0DPX6HWM3") is False
    assert is_non_product_url("https://www.google.com/search?ibp=oshop&q=lenovo") is False

    # 3. Refurbished / renewed / second-hand rejected by shopping parser
    parsed_shop = SerpApiIndiaShoppingAdapter.parse_shopping_results(
        {
            "shopping_results": [
                {
                    "title": "Lenovo ThinkPad E14 Core i5 16GB 512GB SSD Laptop",
                    "source": "Amazon India",
                    "link": "https://www.amazon.in/dp/B0REFURB1",
                    "price": "₹21,699",
                    "second_hand_condition": "Refurbished",
                },
                {
                    "title": "Renewed HP ProBook 440 G8 16GB 512GB Laptop",
                    "source": "Amazon India",
                    "link": "https://www.amazon.in/dp/B0REFURB2",
                    "price": "₹24,990",
                },
                {
                    "title": "Lenovo ThinkPad E14 Gen 6 Core Ultra 5 16GB 512GB SSD Laptop",
                    "source": "Lenovo India",
                    "link": "https://www.lenovo.com/in/en/p/thinkpad-e14",
                    "price": "₹85,159",
                },
            ]
        }
    )
    assert len(parsed_shop) == 1
    assert parsed_shop[0].offer is not None
    assert parsed_shop[0].offer.selling_price == Decimal("85159.00")

    # 4. Hardware sanity floors block impossible EMI/refurbished/accessory prices
    assert is_plausible_laptop_price_inr(Decimal("37483"), title="Apple MacBook Pro 14 M5 Pro") is False
    assert is_plausible_laptop_price_inr(Decimal("103990"), title="Apple MacBook Pro M4 Pro 24GB 1TB") is False
    assert is_plausible_laptop_price_inr(Decimal("98000"), title="Razer Blade 18 RTX 5090") is False
    assert is_plausible_laptop_price_inr(Decimal("239900"), title="Apple MacBook Pro 14 M5 Pro") is True

    # 5. Strict 2-source consensus: reject single source, reject conflicts, reject outliers
    o_single = _mock_offer(price="85159.00", seller_url="https://www.lenovo.com/in/en/p/e14", price_state="live")
    best_s, prov_s, _ = select_best_offer_with_provenance(
        [(o_single, "Lenovo India Official Store", "manufacturer", "www.lenovo.com")],
        exclude_international_references=True,
        exclude_untrusted_sellers=True,
        require_multi_source=True,
    )
    assert best_s is None
    assert prov_s["price_verification_status"] == "single_source_unverified"

    o_conf_low = _mock_offer(price="76312.00", seller_url="https://www.lenovo.com/in/en/p/ip5", price_state="live")
    o_conf_hi = _mock_offer(price="172890.00", seller_url="https://www.amazon.in/dp/B0IP5", price_state="live")
    best_c, prov_c, _ = select_best_offer_with_provenance(
        [
            (o_conf_low, "Lenovo India Official Store", "manufacturer", "www.lenovo.com"),
            (o_conf_hi, "Amazon India", "retailer", "www.amazon.in"),
        ],
        exclude_international_references=True,
        exclude_untrusted_sellers=True,
        require_multi_source=True,
    )
    assert best_c is None
    assert prov_c["price_verification_status"] == "price_conflict"

    o_outlier = _mock_offer(price="21699.00", seller_url="https://www.amazon.in/dp/B0LOW", price_state="live")
    o_lenovo = _mock_offer(price="85159.00", seller_url="https://www.lenovo.com/in/en/p/e14", price_state="live")
    o_amz = _mock_offer(price="89350.00", seller_url="https://www.amazon.in/dp/B0REAL", price_state="live")
    best_ok, prov_ok, _ = select_best_offer_with_provenance(
        [
            (o_outlier, "Amazon India", "retailer", "www.amazon.in"),
            (o_lenovo, "Lenovo India Official Store", "manufacturer", "www.lenovo.com"),
            (o_amz, "Amazon India", "retailer", "www.amazon.in"),
        ],
        exclude_international_references=True,
        exclude_untrusted_sellers=True,
        require_multi_source=True,
        product_context="Lenovo ThinkPad E14 Gen 6",
    )
    assert best_ok is o_lenovo
    assert prov_ok["is_multi_source_verified"] is True
    assert prov_ok["verified_source_count"] == 2
    assert prov_ok["price_verification_status"] == "multi_source_verified"


def test_apple_india_store_adapter_parses_official_macbook_inr_configs() -> None:
    sample_html = """
    <html>
      <head>
        <script type="application/ld+json">
          {
            "@context": "https://schema.org",
            "@type": "Product",
            "name": "MacBook Air",
            "image": "https://store.storeimages.cdn-apple.com/mba.jpg",
            "offers": [{"@type": "AggregateOffer", "lowPrice": 149900.00, "highPrice": 493700.00, "priceCurrency": "INR"}]
          }
        </script>
      </head>
      <body>
        <script>
          window.PRODUCT_SELECTION_BOOTSTRAP = {
            productSelectionData: {
              "products": [
                {"aosContainerPartNumber": "RO_MBA_M5_13_INCH_STARLIGHT_2026", "dimensions": {"chassis-dimensionColor": "starlight", "processor-cpuCoreCount-gpuCoreCount": "10-10", "chassis-dimensionScreensize": "13inch"}},
                {"aosContainerPartNumber": "RO_MBA_M5_13_INCH_MIDNIGHT_2026", "dimensions": {"chassis-dimensionColor": "midnight", "processor-cpuCoreCount-gpuCoreCount": "10-10", "chassis-dimensionScreensize": "13inch"}},
                {"aosContainerPartNumber": "RO_MBA_M5_15_INCH_SILVER_2026", "dimensions": {"chassis-dimensionColor": "silver", "processor-cpuCoreCount-gpuCoreCount": "10-10", "chassis-dimensionScreensize": "15inch"}}
              ]
            }
          };
        </script>
      </body>
    </html>
    """
    cands = AppleIndiaStoreAdapter.parse_apple_buy_page(
        sample_html,
        source_url="https://www.apple.com/in/shop/buy-mac/macbook-air",
    )
    # Deduplicated across colors -> exactly 2 configs (13" and 15")
    assert len(cands) == 2
    assert cands[0].brand == "Apple"
    assert cands[0].evidence_type == "manufacturer_official"
    assert cands[0].seller_name == "Apple India Official Store"
    assert cands[0].offer is not None
    assert cands[0].offer.currency == "INR"
    assert cands[0].offer.selling_price == Decimal("149900.00")
    assert "Apple M5" in cands[0].specifications["cpu"]
    assert resolve_and_verify_candidate(cands[0]).lifecycle_state == "verified"
