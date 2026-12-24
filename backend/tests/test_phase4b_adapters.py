"""Phase 4B mocked contract tests for Digi-Key v4, Mouser, Element14, Open Library, CSV & stubs."""

from __future__ import annotations

import json
from decimal import Decimal

import httpx
import pytest
import structlog

from app.core.safe_http import ProviderAuthError, ProviderRateLimitError
from app.modules.pricing.models import ProviderConfig
from app.modules.pricing.providers.base import (
    MalformedProviderResponseError,
    ProviderCredentialsMissingError,
    ProviderDisabledError,
    UnsupportedOperationError,
)
from app.modules.pricing.providers.digikey_v4 import DigiKeyV4Adapter
from app.modules.pricing.providers.element14 import Element14Adapter
from app.modules.pricing.providers.mouser import MouserAdapter
from app.modules.pricing.providers.open_library import OpenLibraryAdapter
from app.modules.pricing.providers.partner_csv import MAX_PARTNER_FEED_BYTES, parse_partner_feed
from app.modules.pricing.providers.stubs import DisabledProviderStub


async def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


def _cfg(
    key: str,
    *,
    enabled: bool = True,
    tier: str = "tier1_free",
    source_type: str = "official_api",
    hosts: list[str] | None = None,
) -> ProviderConfig:
    return ProviderConfig(
        provider_key=key,
        display_name=key,
        provider_tier=tier,
        source_type=source_type,
        is_enabled=enabled,
        requires_paid_approval=(tier == "tier3_paid"),
        allowed_hosts=hosts or [],
        rpm_limit=60,
        daily_quota_limit=1000,
        live_ttl_minutes=15,
    )


async def test_digikey_v4_oauth_search_detail_pagination_and_guards() -> None:
    token_calls = 0
    captured_headers: list[dict[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal token_calls
        if req.url.path == "/v1/oauth2/token":
            token_calls += 1
            return httpx.Response(
                200,
                json={"access_token": "DK_TOK_SECRET_ABC", "expires_in": 600},
                headers={"Content-Type": "application/json"},
            )
        captured_headers.append(dict(req.headers))
        if req.url.path == "/products/v4/search/keyword":
            return httpx.Response(
                200,
                json={
                    "ProductsCount": 25,
                    "Products": [
                        {
                            "Description": {"ProductDescription": "ESP32 <b>Dev</b> Module"},
                            "ManufacturerProductNumber": "ESP32-WROOM-32E-N4",
                            "Manufacturer": {"Name": "Espressif"},
                            "QuantityAvailable": 42,
                            "ProductUrl": "https://www.digikey.in/en/products/detail/esp32",
                            "PhotoUrl": "https://mm.digikey.com/esp32.jpg",
                            "ProductVariations": [
                                {
                                    "DigiKeyProductNumber": "1904-ESP32-CT-ND",
                                    "StandardPricing": [{"UnitPrice": "410.50"}],
                                }
                            ],
                            "Parameters": [{"ParameterText": "Flash", "ValueText": "4MB"}],
                        }
                    ],
                },
                headers={"Content-Type": "application/json", "X-RateLimit-Remaining": "998"},
            )
        if req.url.path.endswith("/productdetails"):
            if "MISSING" in req.url.path:
                return httpx.Response(404)
            return httpx.Response(
                200,
                json={
                    "Product": {
                        "Description": {"ProductDescription": "ESP32 DevKitC"},
                        "ManufacturerProductNumber": "ESP32-WROOM-32E-N4",
                        "Manufacturer": {"Name": "Espressif"},
                        "QuantityAvailable": 5,
                        "ProductVariations": [{"DigiKeyProductNumber": "1904-ESP32-CT-ND", "StandardPricing": []}],
                    }
                },
                headers={"Content-Type": "application/json"},
            )
        return httpx.Response(404)

    cfg = _cfg("digikey_v4", hosts=["api.digikey.com"])
    with structlog.testing.capture_logs() as logs:
        adapter = DigiKeyV4Adapter(
            cfg,
            client_id="DK_CID_123",
            client_secret="DK_SECRET_999",
            resolver=_public_resolver,
            transport=httpx.MockTransport(handler),
        )
        res = await adapter.search("ESP32", page=1, page_size=10)
        assert res.total_count == 25 and res.has_more is True and res.quota_remaining == 998
        item = res.items[0]
        assert item.external_item_id == "1904-ESP32-CT-ND"
        assert "<b>" not in item.raw_title
        assert item.mpn == "ESP32-WROOM-32E-N4"
        assert item.offer is not None and item.offer.selling_price == Decimal("410.50")
        assert item.offer.currency == "INR" and item.offer.availability == "in_stock"

        # Token cached across calls
        detail = await adapter.fetch_by_identifier("mpn", "ESP32-WROOM-32E-N4")
        assert detail is not None and detail.offer is not None and detail.offer.availability == "limited_stock"
        assert token_calls == 1
        assert await adapter.fetch_product_detail("MISSING-PN") is None
        avail = await adapter.fetch_availability("1904-ESP32-CT-ND")
        assert avail is not None and avail.stock_quantity == 5
        with pytest.raises(UnsupportedOperationError):
            await adapter.fetch_by_identifier("isbn", "9780262033848")

    # Mandatory IN/INR locale headers verified & zero secret leakage in logs
    assert captured_headers[0]["x-digikey-locale-site"] == "IN"
    assert captured_headers[0]["x-digikey-locale-currency"] == "INR"
    assert "DK_SECRET_999" not in str(logs)
    assert "DK_TOK_SECRET_ABC" not in str(logs)

    # Disabled & missing credentials guards
    with pytest.raises(ProviderDisabledError):
        await DigiKeyV4Adapter(_cfg("digikey_v4", enabled=False)).search("ESP32")
    with pytest.raises(ProviderCredentialsMissingError):
        await DigiKeyV4Adapter(cfg, client_id="", client_secret="").search("ESP32")


async def test_mouser_search_partnumber_errors_and_scrubbing() -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/search/keyword"):
            return httpx.Response(
                200,
                json={
                    "Errors": [],
                    "SearchResults": {
                        "NumberOfResult": 1,
                        "Parts": [
                            {
                                "MouserPartNumber": "356-ESP32WROOM32E",
                                "ManufacturerPartNumber": "ESP32-WROOM-32E-N4",
                                "Manufacturer": "Espressif Systems",
                                "Description": "WiFi Module",
                                "ProductDetailUrl": "https://www.mouser.in/ProductDetail/356-ESP32",
                                "AvailabilityInStock": "1,250 In Stock",
                                "PriceBreaks": [{"Quantity": 1, "Price": "₹425.00", "Currency": "INR"}],
                            }
                        ],
                    },
                },
                headers={"Content-Type": "application/json"},
            )
        if req.url.path.endswith("/search/partnumber"):
            body = json.loads(req.content)
            pn = body["SearchByPartRequest"]["mouserPartNumber"]
            if pn == "AUTHFAIL":
                return httpx.Response(
                    200,
                    json={"Errors": [{"Code": "InvalidKey", "Message": "Invalid API Key"}]},
                    headers={"Content-Type": "application/json"},
                )
            if pn == "QUOTA":
                return httpx.Response(
                    200,
                    json={"Errors": [{"Code": "Quota", "Message": "Daily quota exceeded"}]},
                    headers={"Content-Type": "application/json"},
                )
            return httpx.Response(
                200,
                json={"Errors": [], "SearchResults": {"NumberOfResult": 0, "Parts": []}},
                headers={"Content-Type": "application/json"},
            )
        return httpx.Response(404)

    cfg = _cfg("mouser_in", hosts=["api.mouser.com"])
    secret = "MOUSER_KEY_SECRET_555"
    with structlog.testing.capture_logs() as logs:
        adapter = MouserAdapter(
            cfg, api_key=secret, resolver=_public_resolver, transport=httpx.MockTransport(handler)
        )
        res = await adapter.search("ESP32")
        assert len(res.items) == 1 and res.has_more is False
        assert res.items[0].offer is not None and res.items[0].offer.stock_quantity == 1250
        assert res.items[0].offer.selling_price == Decimal("425.00")
        assert await adapter.fetch_by_identifier("mpn", "NOPE") is None
        with pytest.raises(ProviderAuthError):
            await adapter.fetch_by_identifier("mpn", "AUTHFAIL")
        with pytest.raises(ProviderRateLimitError):
            await adapter.fetch_by_identifier("mpn", "QUOTA")
    assert secret not in str(logs)


async def test_element14_india_search_mpn_sku_and_malformed() -> None:
    captured_params: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        captured_params.append(str(req.url.query))
        term = req.url.params.get("term", "")
        if term == "any:badjson":
            return httpx.Response(200, json={"unexpected": {}}, headers={"Content-Type": "application/json"})
        key = (
            "keywordSearchReturn"
            if term.startswith("any:")
            else "manufacturerPartNumberSearchReturn"
            if term.startswith("manuPartNum:")
            else "premierFarnellPartNumberReturn"
        )
        return httpx.Response(
            200,
            json={
                key: {
                    "numberOfResults": 1,
                    "products": [
                        {
                            "sku": "3991234",
                            "translatedManufacturerPartNumber": "LM358P",
                            "brandName": "Texas Instruments",
                            "displayName": "Dual Op Amp",
                            "prices": [{"from": 1, "cost": 32.5}],
                            "stock": {"level": 0},
                        }
                    ],
                }
            },
            headers={"Content-Type": "application/json"},
        )

    cfg = _cfg("element14_in", hosts=["api.element14.com"])
    secret = "E14_SECRET_KEY_888"
    with structlog.testing.capture_logs() as logs:
        adapter = Element14Adapter(
            cfg, api_key=secret, resolver=_public_resolver, transport=httpx.MockTransport(handler)
        )
        res = await adapter.search("LM358")
        assert res.items[0].external_item_id == "3991234"
        assert res.items[0].offer is not None and res.items[0].offer.availability == "out_of_stock"
        item_mpn = await adapter.fetch_by_identifier("mpn", "LM358P")
        assert item_mpn is not None and item_mpn.mpn == "LM358P"
        item_sku = await adapter.fetch_product_detail("3991234")
        assert item_sku is not None
        with pytest.raises(MalformedProviderResponseError):
            await adapter.search("badjson")
    assert "storeInfo.id=in.element14.com" in captured_params[0]
    assert secret not in str(logs)


async def test_open_library_metadata_only_and_user_agent() -> None:
    seen_ua: list[str] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_ua.append(req.headers.get("user-agent", ""))
        if req.url.path == "/search.json":
            return httpx.Response(
                200,
                json={
                    "numFound": 1,
                    "docs": [
                        {
                            "key": "/works/OL12345W",
                            "title": "Introduction to Algorithms",
                            "author_name": ["Thomas H. Cormen"],
                            "publisher": ["MIT Press"],
                            "isbn": ["0-262-03384-4"],
                            "cover_i": 12345,
                            "first_publish_year": 1990,
                        }
                    ],
                },
                headers={"Content-Type": "application/json"},
            )
        if req.url.path == "/isbn/9780262033848.json":
            return httpx.Response(
                200,
                json={"title": "Introduction to Algorithms", "publishers": ["MIT Press"], "number_of_pages": 1312},
                headers={"Content-Type": "application/json"},
            )
        return httpx.Response(404)

    cfg = _cfg("open_library", source_type="open_library", hosts=["openlibrary.org", "covers.openlibrary.org"])
    adapter = OpenLibraryAdapter(
        cfg,
        user_agent="InsightEd-Test/1.0 (test@example.invalid)",
        resolver=_public_resolver,
        transport=httpx.MockTransport(handler),
    )
    res = await adapter.search("algorithms")
    assert res.items[0].isbn == "9780262033848"
    assert res.items[0].offer is None  # zero fabricated prices
    assert res.items[0].image_url == "https://covers.openlibrary.org/b/id/12345-L.jpg"
    assert seen_ua[0] == "InsightEd-Test/1.0 (test@example.invalid)"

    detail = await adapter.fetch_product_detail("0-262-03384-4")
    assert detail is not None and detail.isbn == "9780262033848" and detail.offer is None
    assert await adapter.fetch_by_identifier("isbn", "invalid-isbn") is None
    with pytest.raises(UnsupportedOperationError):
        await adapter.fetch_availability("9780262033848")


def test_partner_csv_and_json_parser_security_validations() -> None:
    good_csv = (
        b"external_item_id,raw_title,brand_name,mpn,external_url,availability,selling_price,currency\n"
        b"SKU-1,Arduino Uno R3,Arduino,A000066,https://store.campus.ac.in/uno,in_stock,550.00,INR\n"
    )
    res = parse_partner_feed(good_csv, filename="campus.csv", default_seller_name="Campus Store")
    assert len(res.items) == 1 and len(res.errors) == 0
    assert res.items[0].offer is not None and res.items[0].offer.selling_price == Decimal("550.00")

    bad_formula_and_url = (
        b"external_item_id,raw_title,external_url,isbn\nSKU-2,=CMD|'/C calc'!A0,http://127.0.0.1/evil,12345\n"
    )
    res_bad = parse_partner_feed(bad_formula_and_url, filename="bad.csv", default_seller_name="Campus Store")
    assert len(res_bad.items) == 0 and len(res_bad.errors) == 3

    bad_headers = b"sku,name\n1,Widget\n"
    res_hdr = parse_partner_feed(bad_headers, filename="hdr.csv", default_seller_name="Campus Store")
    assert any(e.field == "headers" for e in res_hdr.errors)

    json_feed = json.dumps(
        [{"external_item_id": "J-1", "raw_title": "<b>Breadboard</b>", "brand_name": "Generic"}]
    ).encode()
    res_json = parse_partner_feed(json_feed, filename="campus.json", default_seller_name="Campus Store")
    assert len(res_json.items) == 1 and "<b>" not in res_json.items[0].raw_title

    oversized = b"a" * (MAX_PARTNER_FEED_BYTES + 1)
    res_big = parse_partner_feed(oversized, filename="big.csv", default_seller_name="Campus Store")
    assert any("maximum size" in e.message for e in res_big.errors)


@pytest.mark.parametrize(
    ("key", "tier"),
    [
        ("amazon_creators", "tier2_affiliate"),
        ("flipkart_affiliate", "tier2_affiliate"),
        ("serpapi_shopping", "tier3_paid"),
        ("keepa_amazon", "tier3_paid"),
    ],
)
async def test_tier2_and_tier3_stubs_always_refuse_calls(key: str, tier: str) -> None:
    stub = DisabledProviderStub(_cfg(key, enabled=False, tier=tier))
    with pytest.raises(ProviderDisabledError):
        await stub.search("laptop")
    with pytest.raises(ProviderDisabledError):
        await stub.fetch_by_identifier("mpn", "ABC")
    with pytest.raises(ProviderDisabledError):
        await stub.fetch_product_detail("123")
    with pytest.raises(ProviderDisabledError):
        await stub.fetch_availability("123")
