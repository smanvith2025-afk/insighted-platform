"""Tests for Notebookcheck international price extraction, Frankfurter FX, provenance & budget intelligence."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from unittest.mock import AsyncMock

import httpx
import pytest
from sqlalchemy import select

from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.modules.discovery.models import Brand, Product, ProductCategory, ProductVariant
from app.modules.discovery.open_world.live_adapters import NotebookcheckAdapter
from app.modules.discovery.open_world.notebookcheck_price import (
    NB_NORM_EXACT,
    NB_NORM_FAMILY,
    classify_offer_provenance,
    parse_notebookcheck_price,
    select_best_offer_with_provenance,
    upsert_notebookcheck_reference_offer,
)
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import (
    evaluate_budget_status,
    score_and_annotate_card,
    sort_and_group_cards,
)
from app.modules.pricing.frankfurter import (
    convert_international_price,
    parse_frankfurter_v1_payload,
    parse_frankfurter_v2_payload,
)
from app.modules.pricing.fx import FxConversionResult
from app.modules.pricing.models import FxRateSnapshot, Offer, Seller
from app.modules.specifications.models import SourceProvenance


def test_parse_notebookcheck_price_currencies_and_edge_cases() -> None:
    p_eur = parse_notebookcheck_price("3899\u00a0Euro")
    assert p_eur is not None and p_eur.amount == Decimal("3899.00") and p_eur.currency == "EUR"
    assert not p_eur.is_family_level

    p_eur_dot = parse_notebookcheck_price("1.899 €")
    assert p_eur_dot is not None and p_eur_dot.amount == Decimal("1899.00") and p_eur_dot.currency == "EUR"

    p_usd = parse_notebookcheck_price("US$1,499.99")
    assert p_usd is not None and p_usd.amount == Decimal("1499.99") and p_usd.currency == "USD"

    p_gbp = parse_notebookcheck_price("£1,249")
    assert p_gbp is not None and p_gbp.amount == Decimal("1249.00") and p_gbp.currency == "GBP"

    p_chf = parse_notebookcheck_price("CHF 1,799")
    assert p_chf is not None and p_chf.amount == Decimal("1799.00") and p_chf.currency == "CHF"

    p_fam = parse_notebookcheck_price("starting at $999")
    assert p_fam is not None and p_fam.is_family_level and p_fam.currency == "USD"

    assert parse_notebookcheck_price("TBA") is None
    assert parse_notebookcheck_price("") is None
    assert parse_notebookcheck_price(None) is None
    assert parse_notebookcheck_price("1499") is None  # missing currency rejected!
    assert parse_notebookcheck_price("87 / 100") is None  # review score rejected!


def test_notebookcheck_adapter_extracts_price_into_offer() -> None:
    html_sample = """
    <html><head>
      <script type="application/ld+json">
      {"@type":"Product","name":"Lenovo Yoga 7 14 2025 Review","brand":{"name":"Lenovo"},
       "review":{"headline":"Yoga 7 14","datePublished":"2025-10-12",
       "reviewRating":{"ratingValue":88,"bestRating":100}}}
      </script>
    </head><body>
      <div class="specs">Processor</div><div class="specs_details">Intel Core Ultra 7 258V, 8c/8t</div>
      <div class="specs">Graphics adapter</div><div class="specs_details">Intel Arc Graphics 140V</div>
      <div class="specs">Memory</div><div class="specs_details">32 GB LPDDR5X</div>
      <div class="specs">Price</div><div class="specs_details">1299&nbsp;Euro</div>
    </body></html>
    """
    cand = NotebookcheckAdapter.parse_review_page(
        html_sample,
        source_url="https://www.notebookcheck.net/Lenovo-Yoga-7-14-test.999999.0.html",
    )
    assert cand is not None
    assert cand.offer is not None
    assert cand.offer.selling_price == Decimal("1299.00")
    assert cand.offer.currency == "EUR"
    assert not cand.offer.is_family_level_price
    assert cand.raw_evidence["review_published_at"] == "2025-10-12"


def test_frankfurter_payload_parsers_and_validation() -> None:
    now = datetime(2026, 12, 26, 12, 0, tzinfo=UTC)
    v2 = json.dumps([{"date": "2026-12-26", "base": "EUR", "quote": "INR", "rate": 99.2}]).encode()
    assert parse_frankfurter_v2_payload(v2, expected_base="EUR", now=now) == (
        Decimal("99.200000"),
        datetime(2026, 12, 26, 0, 0, tzinfo=UTC),
    )
    # Wrong currency pair or non-positive rate rejected
    v2_bad = json.dumps([{"date": "2026-12-26", "base": "USD", "quote": "INR", "rate": 85.0}]).encode()
    assert parse_frankfurter_v2_payload(v2_bad, expected_base="EUR", now=now) is None
    v2_zero = json.dumps([{"date": "2026-12-26", "base": "EUR", "quote": "INR", "rate": 0}]).encode()
    assert parse_frankfurter_v2_payload(v2_zero, expected_base="EUR", now=now) is None

    v1 = json.dumps({"amount": 1.0, "base": "USD", "date": "2026-12-24", "rates": {"INR": 85.125}}).encode()
    parsed_v1 = parse_frankfurter_v1_payload(v1, expected_base="USD", now=now)
    assert parsed_v1 is not None and parsed_v1[0] == Decimal("85.125000")
    assert parse_frankfurter_v1_payload(b"not-json", expected_base="USD", now=now) is None


@pytest.mark.asyncio
async def test_frankfurter_caching_and_downtime_safety(monkeypatch: pytest.MonkeyPatch) -> None:
    # Ensure fake resolver bypasses DNS inside unit test
    async def _fake_resolve(host: str, port: int) -> list[str]:
        _ = (host, port)
        return ["93.184.216.34"]

    now = datetime.now(UTC)
    async with async_session_factory() as db:
        # 1. API downtime returns None cleanly (never fabricates a rate)
        def _down(request: httpx.Request) -> httpx.Response:
            return httpx.Response(503, text="Service Unavailable")

        res_down = await convert_international_price(
            db,
            Decimal("1000.00"),
            "ZZZ",
            transport=httpx.MockTransport(_down),
            resolver=_fake_resolve,
            now=now,
        )
        assert res_down is None

        # 2. Already-INR never hits FX API
        called = AsyncMock()

        def _should_not_call(request: httpx.Request) -> httpx.Response:
            called()
            return httpx.Response(200, json=[])

        res_inr = await convert_international_price(
            db,
            Decimal("75000.00"),
            "INR",
            transport=httpx.MockTransport(_should_not_call),
            resolver=_fake_resolve,
            now=now,
        )
        assert res_inr is not None and res_inr.amount_inr == Decimal("75000.00")
        assert res_inr.fx_rate_to_inr is None
        called.assert_not_called()

        # 3. Cached valid DB snapshot prevents redundant remote call
        snap = FxRateSnapshot(
            id=new_uuid7(),
            base_currency="CAD",
            quote_currency="INR",
            rate=Decimal("62.500000"),
            source_name="frankfurter_v2_test",
            observed_at=now - timedelta(hours=1),
            expires_at=now + timedelta(hours=48),
            is_verified=True,
        )
        db.add(snap)
        await db.flush()
        res_cached = await convert_international_price(
            db,
            Decimal("1000.00"),
            "CAD",
            transport=httpx.MockTransport(_should_not_call),
            resolver=_fake_resolve,
            now=now,
        )
        assert res_cached is not None
        assert res_cached.amount_inr == Decimal("62500.00")
        assert res_cached.native_amount == Decimal("1000.00")
        assert res_cached.native_currency == "CAD"
        assert res_cached.fx_rate_to_inr == Decimal("62.500000")
        called.assert_not_called()
        await db.rollback()


def test_budget_scenarios_90000_inr_and_fit_independence() -> None:
    budget = Decimal("90000")
    assert evaluate_budget_status("75000.00", budget)["status"] == "within_budget"
    assert evaluate_budget_status("90000.00", budget)["status"] == "at_budget"

    s95 = evaluate_budget_status("95000.00", budget, is_reference_price=True)
    assert s95["status"] == "slightly_over_budget"
    assert s95["over_budget_amount_inr"] == "5000.00"
    assert s95["over_budget_pct"] == 5.6
    assert "intl. ref." in s95["label"]

    s105 = evaluate_budget_status("105000.00", budget)
    assert s105["status"] == "slightly_over_budget"
    assert s105["over_budget_amount_inr"] == "15000.00"
    assert s105["over_budget_pct"] == 16.7

    s130 = evaluate_budget_status("130000.00", budget)
    assert s130["status"] == "substantially_over_budget"
    assert s130["over_budget_amount_inr"] == "40000.00"
    assert s130["over_budget_pct"] == 44.4

    su = evaluate_budget_status(None, budget)
    assert su["status"] == "price_unavailable"

    # Fit Check independence: strong fit slightly over budget keeps identical match_score as if in budget.
    intent = understand_query("Programming laptop, lightweight, under ₹90,000, good display")
    base_specs = [
        {"attr_key": "cpu", "value_text": "AMD Ryzen AI 7 350", "is_verified": True},
        {"attr_key": "ram_gb", "value_text": "32 GB", "is_verified": True},
        {"attr_key": "weight_kg", "value_text": "1.35 kg", "is_verified": True},
        {"attr_key": "panel_type", "value_text": "OLED", "is_verified": True},
        {"attr_key": "resolution", "value_text": "2880 X 1800", "is_verified": True},
        {"attr_key": "battery_wh", "value_text": "75 Wh", "is_verified": True},
    ]
    c_in = {
        "variant_id": "v-in",
        "product_id": "p-in",
        "brand": "BrandA",
        "title": "Strong Fit Within Budget",
        "price_inr": "88000.00",
        "price_state": "cached",
        "specifications": base_specs,
    }
    c_over = {
        "variant_id": "v-over",
        "product_id": "p-over",
        "brand": "BrandB",
        "title": "Strong Fit Slightly Over",
        "price_inr": "95000.00",
        "price_state": "cached",
        "price_provenance": {"is_international_reference": True},
        "specifications": base_specs,
    }
    c_poor = {
        "variant_id": "v-poor",
        "product_id": "p-poor",
        "brand": "BrandC",
        "title": "Poor Fit Within Budget",
        "price_inr": "72000.00",
        "price_state": "cached",
        "specifications": [
            {"attr_key": "cpu", "value_text": "Intel Core i3 1215U", "is_verified": True},
            {"attr_key": "ram_gb", "value_text": "8 GB", "is_verified": True},
            {"attr_key": "weight_kg", "value_text": "2.40 kg", "is_verified": True},
            {"attr_key": "panel_type", "value_text": "TN", "is_verified": True},
            {"attr_key": "resolution", "value_text": "1366 X 768", "is_verified": True},
        ],
    }
    a_in, s_in, _, _ = score_and_annotate_card(c_in, intent)
    a_over, s_over, _, _ = score_and_annotate_card(c_over, intent)
    a_poor, s_poor, _, _ = score_and_annotate_card(c_poor, intent)

    assert s_in == s_over  # Price never alters Fit Check score!
    assert s_over > s_poor + 25.0
    assert a_over["budget_status"]["status"] == "slightly_over_budget"
    assert "justification" in a_over["budget_status"]

    # Within-budget strong fit ranks first (Tier 0) ahead of slightly-over-budget strong fit (Tier 1)
    ranked = sort_and_group_cards([a_over, a_in], "relevance", group_by_family=True)
    assert ranked[0]["variant_id"] == "v-in"


def test_select_best_offer_preserves_indian_over_international_and_keeps_secondary() -> None:
    now = datetime.now(UTC)
    indian_off = Offer(
        id=new_uuid7(),
        variant_id=new_uuid7(),
        seller_id=new_uuid7(),
        provenance_id=new_uuid7(),
        offer_url_hash="a" * 64,
        seller_url="https://www.primeabgb.com/sample",
        current_price=Decimal("82999.00"),
        currency="INR",
        price_state="cached",
        freshness_tier="recent_24h",
        last_verified_at=now,
        normalization_version="v2_4ca",
    )
    intl_off = Offer(
        id=new_uuid7(),
        variant_id=indian_off.variant_id,
        seller_id=new_uuid7(),
        provenance_id=new_uuid7(),
        offer_url_hash="b" * 64,
        seller_url="https://www.notebookcheck.net/sample.12345.0.html",
        current_price=Decimal("78500.00"),
        currency="INR",
        native_price=Decimal("790.00"),
        native_currency="EUR",
        fx_rate_to_inr=Decimal("99.367089"),
        fx_source="frankfurter_v2",
        fx_observed_at=now,
        price_state="cached",
        freshness_tier="recent_24h",
        last_verified_at=now,
        normalization_version=NB_NORM_EXACT,
    )
    best, prov, sec = select_best_offer_with_provenance(
        [(intl_off, "Notebookcheck International Reference"), (indian_off, "PrimeABGB India")]
    )
    assert best is indian_off
    assert prov["price_source_kind"] == "cached_indian_retailer"
    assert sec is not None
    assert sec["price_source_kind"] == "converted_international_reference"
    assert sec["native_currency"] == "EUR"
    assert classify_offer_provenance(intl_off)["is_international_reference"] is True
    assert classify_offer_provenance(None)["price_source_kind"] == "unavailable"


@pytest.mark.asyncio
async def test_upsert_notebookcheck_offer_idempotent_and_preserves_indian_offer() -> None:
    now = datetime.now(UTC)
    async with async_session_factory() as db:
        cat = (await db.execute(select(ProductCategory).limit(1))).scalar_one()
        brand = Brand(id=new_uuid7(), name="TestBrandNB", slug=f"testbrand-{uuid.uuid4().hex[:6]}")
        db.add(brand)
        await db.flush()
        prod = Product(
            id=new_uuid7(),
            slug=f"nb-price-test-{uuid.uuid4().hex[:8]}",
            title="Test Laptop NB",
            category_id=cat.id,
            brand_id=brand.id,
        )
        db.add(prod)
        await db.flush()
        var = ProductVariant(
            id=new_uuid7(),
            product_id=prod.id,
            sku_fingerprint=uuid.uuid4().hex + uuid.uuid4().hex,
            variant_label="Test Config 16GB",
            differentiators={"ram_gb": "16"},
        )
        db.add(var)
        prov = SourceProvenance(
            id=new_uuid7(),
            source_type="open_spec_catalog",
            provider_name="notebookcheck_catalog",
            source_url="https://www.notebookcheck.net/test-laptop.111.0.html",
            fetched_at=now,
        )
        db.add(prov)
        await db.flush()

        # Existing Indian offer
        in_seller = Seller(id=new_uuid7(), name="TestIndianStore", seller_type="retailer", domain="testin.example")
        db.add(in_seller)
        await db.flush()
        in_offer = Offer(
            id=new_uuid7(),
            variant_id=var.id,
            seller_id=in_seller.id,
            provenance_id=prov.id,
            offer_url_hash="c" * 64,
            seller_url="https://testin.example/laptop",
            current_price=Decimal("85000.00"),
            currency="INR",
            price_state="cached",
            freshness_tier="recent_24h",
            last_verified_at=now,
        )
        db.add(in_offer)
        await db.flush()

        parsed = parse_notebookcheck_price("1000 Euro")
        assert parsed is not None
        fx_res = FxConversionResult(
            amount_inr=Decimal("99200.00"),
            native_amount=Decimal("1000.00"),
            native_currency="EUR",
            fx_rate_to_inr=Decimal("99.200000"),
            fx_source="frankfurter_v2",
            fx_observed_at=now,
            fx_snapshot_id=None,
        )
        off1, act1 = await upsert_notebookcheck_reference_offer(
            db,
            variant=var,
            source_url="https://www.notebookcheck.net/test-laptop.111.0.html",
            parsed=parsed,
            fx_result=fx_res,
            prov=prov,
            is_family_level=True,
            now=now,
        )
        assert act1 == "created"
        assert off1.normalization_version == NB_NORM_FAMILY
        assert off1.native_price == Decimal("1000.00")
        assert off1.native_currency == "EUR"
        assert off1.current_price == Decimal("99200.00")

        # Re-run MUST be idempotent duplicate_skipped
        off2, act2 = await upsert_notebookcheck_reference_offer(
            db,
            variant=var,
            source_url="https://www.notebookcheck.net/test-laptop.111.0.html",
            parsed=parsed,
            fx_result=fx_res,
            prov=prov,
            is_family_level=True,
            now=now,
        )
        assert act2 == "duplicate_skipped"
        assert off2.id == off1.id

        # Existing Indian offer completely untouched!
        await db.refresh(in_offer)
        assert in_offer.current_price == Decimal("85000.00")
        await db.rollback()
