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
    assert res.items[0].source_kind == "bibliographic_metadata"
    assert res.items[0].seller_type == "bibliographic_source"
    assert res.items[0].image_url == "https://covers.openlibrary.org/b/id/12345-L.jpg"
    assert seen_ua[0] == "InsightEd-Test/1.0 (test@example.invalid)"

    detail = await adapter.fetch_product_detail("0-262-03384-4")
    assert detail is not None and detail.isbn == "9780262033848" and detail.offer is None
    assert detail.source_kind == "bibliographic_metadata"
    assert detail.seller_type == "bibliographic_source"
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


def test_partner_csv_leading_whitespace_formula_injection_b05() -> None:
    malicious_rows = [
        b"external_item_id,raw_title\nSKU-1, =CMD|'/C calc'!A0\n",
        b"external_item_id,raw_title\nSKU-2,\t=1+1\n",
        b'external_item_id,raw_title\nSKU-3,"\r\n+SUM(A1:A2)"\n',
        b'external_item_id,raw_title\nSKU-4,"  @HYPERLINK(""https://evil.example"")"\n',
    ]
    for payload in malicious_rows:
        parsed = parse_partner_feed(payload, filename="evil.csv", default_seller_name="Campus")
        assert len(parsed.items) == 0
        assert any("formula" in e.message.lower() for e in parsed.errors)


def test_partner_csv_and_json_formula_bypass_hardening_b14() -> None:
    # 1. HTML-tag, nested-tag, C0/C1 control, zero-width, BOM, bidi, and fullwidth NFKC prefixes
    bypass_values = [
        "<b></b>=CMD|'/C calc'!A0",
        "<script></script>=1+1",
        "<span>  +SUM(A1:A2)</span>",
        "\x00=CMD|'/C calc'!A0",
        "\x01=CMD|'/C calc'!A0",
        "\x07+1",
        "\x85@HYPERLINK(\"https://evil.example\")",
        "\u200b=CMD|'/C calc'!A0",
        "\u200c+1",
        "\u2060-1",
        "\u202e@A1",
        "\ufeff=CMD|'/C calc'!A0",
        "\uff1dCMD|'/C calc'!A0",
        "\uff0b1+1",
    ]
    for bad in bypass_values:
        # CSV path
        csv_escaped = bad.replace('"', '""')
        csv_bytes = f'external_item_id,raw_title\nSKU-1,"{csv_escaped}"\n'.encode()
        res_csv = parse_partner_feed(csv_bytes, filename="bypass.csv", default_seller_name="Campus")
        assert len(res_csv.items) == 0, f"CSV failed to reject: {bad!r}"
        assert any("formula" in e.message.lower() for e in res_csv.errors), f"CSV missing error: {bad!r}"

        # JSON path
        json_bytes = json.dumps([{"external_item_id": "SKU-1", "raw_title": bad}]).encode("utf-8")
        res_json = parse_partner_feed(json_bytes, filename="bypass.json", default_seller_name="Campus")
        assert len(res_json.items) == 0, f"JSON failed to reject: {bad!r}"
        assert any("formula" in e.message.lower() for e in res_json.errors), f"JSON missing error: {bad!r}"

    # 2. Previously unchecked fields and arbitrary unmapped columns (CSV & JSON)
    unchecked_cases = [
        {"seller_domain": "=HYPERLINK(\"https://evil.example\")"},
        {"region_code": "=1+1"},
        {"currency": "+INR"},
        {"notes": "<b></b>=CMD|calc"},
        {"seller_name": "\u200b=CMD|seller"},
        {"brand_name": "\x01@BRAND"},
        {"category_slug": "\ufeff-cat"},
        {"mpn": "\uff1dMPN1"},
        {"model_number": "<span></span>+MOD1"},
    ]
    for extra in unchecked_cases:
        row: dict[str, object] = {"external_item_id": "SKU-U", "raw_title": "Valid Title", **extra}
        # JSON
        res_j = parse_partner_feed(
            json.dumps([row]).encode("utf-8"),
            filename="u.json",
            default_seller_name="Campus",
        )
        assert len(res_j.items) == 0, f"JSON unchecked field leaked: {extra!r}"
        assert any("formula" in e.message.lower() for e in res_j.errors)
        # CSV
        headers = ",".join(row.keys())
        vals = ",".join('"' + str(v).replace('"', '""') + '"' for v in row.values())
        res_c = parse_partner_feed(f"{headers}\n{vals}\n".encode(), filename="u.csv", default_seller_name="Campus")
        assert len(res_c.items) == 0, f"CSV unchecked field leaked: {extra!r}"
        assert any("formula" in e.message.lower() for e in res_c.errors)

    # 3. default_seller_name & default_seller_domain form parameters
    good_csv = b"external_item_id,raw_title\nSKU-1,Arduino Uno R3\n"
    res_ds = parse_partner_feed(good_csv, filename="ok.csv", default_seller_name="<b></b>=CMD|default")
    assert len(res_ds.items) == 0 and any(e.field == "seller_name" for e in res_ds.errors)
    res_dd = parse_partner_feed(
        good_csv,
        filename="ok.csv",
        default_seller_name="Campus Store",
        default_seller_domain="\u200b=evil.example",
    )
    assert len(res_dd.items) == 0 and any(e.field == "seller_domain" for e in res_dd.errors)

    # 4. differentiators keys and nested values (CSV JSON-string & JSON dict)
    bad_diffs_list: list[dict[str, object]] = [
        {"ram_gb": "=CMD|calc"},
        {"ram_gb": "<b></b>=1+1"},
        {"=key": "safe"},
        {"nested": {"inner": ["ok", "\u200b+SUM(A1:A2)"]}},
        {"nested": {"@badkey": "ok"}},
    ]
    for bd in bad_diffs_list:
        # JSON dict
        j_bytes = json.dumps(
            [{"external_item_id": "SKU-D", "raw_title": "Laptop", "differentiators": bd}]
        ).encode("utf-8")
        rj = parse_partner_feed(j_bytes, filename="d.json", default_seller_name="Campus")
        assert len(rj.items) == 0, f"JSON differentiators leaked: {bd!r}"
        assert any("formula" in e.message.lower() for e in rj.errors)
        # CSV JSON-string
        d_str = json.dumps(bd).replace('"', '""')
        c_bytes = f'external_item_id,raw_title,differentiators\nSKU-D,Laptop,"{d_str}"\n'.encode()
        rc = parse_partner_feed(c_bytes, filename="d.csv", default_seller_name="Campus")
        assert len(rc.items) == 0, f"CSV differentiators leaked: {bd!r}"
        assert any("formula" in e.message.lower() for e in rc.errors)

    # 5. Invalid JSON-string differentiators in CSV are cleanly rejected
    bad_json_diff = b'external_item_id,raw_title,differentiators\nSKU-BAD,Laptop,"{not-json}"\n'
    r_bad_jd = parse_partner_feed(bad_json_diff, filename="bj.csv", default_seller_name="Campus")
    assert len(r_bad_jd.items) == 0 and any(e.field == "differentiators" for e in r_bad_jd.errors)

    # 6. Legitimate non-formula text (including inline HTML, symbols, hyphens) remains accepted
    legit_rows = [
        {
            "external_item_id": "SKU-OK-1",
            "raw_title": "Arduino Uno R3",
            "mpn": "A000066",
            "differentiators": {"voltage": "5V / 3.3V", "model": "Rev3"},
        },
        {
            "external_item_id": "SKU-OK-2",
            "raw_title": "<b>Breadboard</b>",
            "mpn": "ESP32-WROOM-32E-N4",
            "differentiators": {"ram_gb": "16GB", "voltage": "3.3V"},
        },
        {
            "external_item_id": "SKU-OK-3",
            "raw_title": "Fluke 117 True-RMS (CAT III 600V)",
        },
        {
            "external_item_id": "SKU-OK-4",
            "raw_title": "C++ Primer (5th Edition)",
            "brand_name": "Addison-Wesley",
            "notes": "5V / 3.3V Supply",
        },
    ]
    res_legit = parse_partner_feed(
        json.dumps(legit_rows).encode("utf-8"),
        filename="legit.json",
        default_seller_name="Campus Store",
        default_seller_domain="store.campus.ac.in",
    )
    assert len(res_legit.errors) == 0
    assert len(res_legit.items) == 4
    assert res_legit.items[1].raw_title == "Breadboard"
    assert res_legit.items[1].raw_payload_excerpt.get("raw_title") == "Breadboard"
    assert res_legit.items[3].raw_title == "C++ Primer (5th Edition)"


async def test_adapter_contract_fixes_b08() -> None:
    # 1. Digi-Key OAuth token skips Search rate_limit_hook, accurate quota_consumed & relative URL
    rl_calls = 0

    async def _rl_hook() -> None:
        nonlocal rl_calls
        rl_calls += 1

    def dk_handler(req: httpx.Request) -> httpx.Response:
        if req.url.path == "/v1/oauth2/token":
            return httpx.Response(
                200,
                json={"access_token": "DK_TOK_B08", "expires_in": 600},
                headers={"Content-Type": "application/json"},
            )
        return httpx.Response(
            200,
            json={
                "ProductsCount": 1,
                "Products": [
                    {
                        "Description": {"ProductDescription": "Relative URL Part"},
                        "ManufacturerProductNumber": "REL-1",
                        "ProductUrl": "/en/products/detail/rel-1",
                        "ProductVariations": [{"DigiKeyProductNumber": "DK-REL-1", "StandardPricing": []}],
                    }
                ],
            },
            headers={"Content-Type": "application/json"},
        )

    from app.core.safe_http import SafeHttpClient

    dk_client = SafeHttpClient(
        provider_key="digikey_v4",
        allowed_hosts=["api.digikey.com"],
        rate_limit_hook=_rl_hook,
        resolver=_public_resolver,
        transport=httpx.MockTransport(dk_handler),
    )
    dk = DigiKeyV4Adapter(
        _cfg("digikey_v4", hosts=["api.digikey.com"]),
        http_client=dk_client,
        client_id="CID",
        client_secret="SEC",
    )
    res1 = await dk.search("rel")
    assert rl_calls == 1  # Token call did NOT invoke Search rate_limit_hook!
    assert res1.requests_made == 2 and res1.quota_consumed == 1
    assert res1.items[0].external_url == "https://www.digikey.in/en/products/detail/rel-1"

    res2 = await dk.search("rel")
    assert rl_calls == 2
    assert res2.requests_made == 1 and res2.quota_consumed == 1

    # 2. Mouser picks Quantity==1 break over bulk break regardless of order
    def mouser_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "Errors": [],
                "SearchResults": {
                    "NumberOfResult": 1,
                    "Parts": [
                        {
                            "MouserPartNumber": "123-BULK",
                            "ManufacturerPartNumber": "BULK-1",
                            "Description": "Resistor",
                            "PriceBreaks": [
                                {"Quantity": 1000, "Price": "₹10.00", "Currency": "INR"},
                                {"Quantity": 1, "Price": "₹25.00", "Currency": "INR"},
                            ],
                        }
                    ],
                },
            },
            headers={"Content-Type": "application/json"},
        )

    mouser = MouserAdapter(
        _cfg("mouser_in", hosts=["api.mouser.com"]),
        api_key="MKEY",
        resolver=_public_resolver,
        transport=httpx.MockTransport(mouser_handler),
    )
    m_res = await mouser.search("resistor")
    assert m_res.items[0].offer is not None and m_res.items[0].offer.selling_price == Decimal("25.00")

    # 3. Element14 constructs official image URL from vrntPath + baseName & rejects traversal
    def e14_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "keywordSearchReturn": {
                    "numberOfResults": 2,
                    "products": [
                        {
                            "sku": "111",
                            "displayName": "US Image",
                            "image": {"vrntPath": "nio/", "baseName": "/84C9871-40.jpg"},
                            "productUrl": "/ti/lm358/dp/111",
                        },
                        {
                            "sku": "222",
                            "displayName": "Traversal Blocked",
                            "image": {"vrntPath": "farnell/", "baseName": "/../secret.jpg"},
                        },
                    ],
                }
            },
            headers={"Content-Type": "application/json"},
        )

    e14 = Element14Adapter(
        _cfg("element14_in", hosts=["api.element14.com"]),
        api_key="EKEY",
        resolver=_public_resolver,
        transport=httpx.MockTransport(e14_handler),
    )
    e_res = await e14.search("lm358")
    assert e_res.items[0].image_url == "https://in.element14.com/productimages/standard/en_US/84C9871-40.jpg"
    assert e_res.items[0].external_url == "https://in.element14.com/ti/lm358/dp/111"
    assert e_res.items[1].image_url is None
    assert e_res.items[1].external_url is None
