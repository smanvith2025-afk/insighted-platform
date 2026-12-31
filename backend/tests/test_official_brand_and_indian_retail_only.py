"""Regression tests enforcing official brand & trusted Indian retailer sources only (no Notebookcheck discovery/pricing)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from app.modules.discovery.open_world.identity_and_evidence import resolve_and_verify_candidate
from app.modules.discovery.open_world.live_adapters import AppleIndiaStoreAdapter
from app.modules.discovery.open_world.notebookcheck_price import (
    NB_NORM_EXACT,
    select_best_offer_with_provenance,
)
from app.modules.discovery.open_world.search_providers import build_default_open_world_adapters
from app.modules.discovery.open_world.source_registry import SOURCE_PROFILES
from app.modules.pricing.models import Offer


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

    adapters = build_default_open_world_adapters()
    assert "notebookcheck_catalog" not in adapters
    assert "apple_india" in adapters
    assert "asus_india_catalog" in adapters
    assert "primeabgb_in" in adapters
    assert "vishal_peripherals_in" in adapters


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
        seller_url="https://www.primeabgb.com/product/macbook-air",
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
            (retailer_offer, "PrimeABGB India", "retailer"),
            (official_offer, "Apple India Official Store", "manufacturer"),
        ],
        exclude_international_references=True,
    )
    assert best is official_offer
    assert prov["source_trust_tier"] == "official_brand_store"
    assert prov["is_official_brand"] is True
    assert sec is None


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
