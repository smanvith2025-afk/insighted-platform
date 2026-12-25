"""End-to-end unit & integration tests for spec enrichment, multi-source reviews & fair comparison."""

from __future__ import annotations

import json
from typing import Any

import httpx

from app.modules.discovery.open_world.live_adapters import (
    NotebookcheckAdapter,
    VishalPeripheralsIndiaAdapter,
    extract_family_identity,
)
from app.modules.reviews.collector import _fetch_stackexchange_reports
from app.modules.reviews.topic_sentiment import classify_config_match_detailed, extract_topic_sentiments
from app.modules.specifications.enrichment import assess_spec_completeness


def test_10_manufacturer_family_normalization() -> None:
    cases = [
        ("MSI Stealth 16 AI Studio A1VGG", "MSI", "MSI Stealth 16"),
        ("MSI Katana 15 HX B14WFK", "MSI", "MSI Katana 15"),
        ("Samsung Galaxy Book4 Pro 14", "Samsung", "Samsung Galaxy Book4 Pro"),
        ("LG Gram 16 2025 Review", "LG", "LG Gram 16"),
        ("Microsoft Surface Laptop 7", "Microsoft", "Microsoft Surface Laptop 7"),
        ("Apple MacBook Air 13 M4", "Apple", "Apple MacBook Air 13"),
        ("HP Envy x360 14", "HP", "HP Envy x360"),
        ("Dell Alienware m16 R2", "Dell", "Dell Alienware m16"),
        ("Acer TravelMate P4 14", "Acer", "Acer TravelMate P4"),
        ("Lenovo ThinkPad X1 Carbon Gen 13", "Lenovo", "Lenovo ThinkPad X1 Carbon"),
        ("ASUS ROG Strix G16", "ASUS", "ASUS ROG Strix G16"),
    ]
    for title, brand, expected in cases:
        _slug, fam, _year = extract_family_identity(title, brand)
        assert fam == expected, f"{title!r} -> got {fam!r}, expected {expected!r}"


def test_notebookcheck_deep_spec_and_benchmark_extraction() -> None:
    sample_html = """
    <html><head>
    <script type="application/ld+json">
    {"@type":"Product","name":"Lenovo Legion 5 15 (2025)","brand":{"name":"Lenovo"},
     "description":"Gaming laptop with RTX 5060 8GB VRAM and 400 nits display",
     "review":{"headline":"Lenovo Legion 5 Review","reviewBody":"Strong gaming laptop with crisp IPS panel.",
               "reviewRating":{"ratingValue":"88","bestRating":"100"},
               "mainEntityOfPage":"https://www.notebookcheck.net/Lenovo-Legion-5.12345.0.html"}}
    </script>
    </head><body>
    <div class="specs">Processor</div><div class="specs_details">AMD Ryzen 7 8845HS 8c/16t 3.8 - 5.1 GHz</div>
    <div class="specs">Graphics adapter</div>
    <div class="specs_details">NVIDIA GeForce RTX 5060 Laptop - 8 GB VRAM, 115 W TGP</div>
    <div class="specs">Memory</div><div class="specs_details">32 GB DDR5-5600, 2x SO-DIMM slots, max 64 GB</div>
    <div class="specs">Storage</div><div class="specs_details">1 TB NVMe PCIe 4.0, 2x M.2 2280</div>
    <div class="specs">Display</div>
    <div class="specs_details">15.6 inch 16:10, WQXGA, 165 Hz, IPS, 100% sRGB, HDR</div>
    <div class="specs">Weight</div><div class="specs_details">2.2 kg, Power Supply: 680 g</div>
    <div class="specs">Battery</div><div class="specs_details">80 Wh, 230 W charger</div>
    <div class="specs">Connections</div><div class="specs_details">1 USB4, HDMI 2.1, RJ-45 Ethernet</div>
    <div class="specs">Networking</div><div class="specs_details">Wi-Fi 6E, Bluetooth 5.3</div>
    <div class="specs">Case</div><div class="specs_details">Aluminum lid with sturdy chassis</div>
    <p>Display brightness average 420 cd/m², DeltaE 1.4, response time 6.5 ms.</p>
    <p>WLAN 8 h 30 min battery runtime. Under load 47.5 dB(A) fan noise.</p>
    </body></html>
    """
    cand = NotebookcheckAdapter.parse_review_page(
        sample_html, source_url="https://www.notebookcheck.net/Lenovo-Legion-5.12345.0.html"
    )
    assert cand is not None
    sp = cand.specifications
    assert sp["gpu_type"] == "discrete"
    assert sp["ram_speed_mhz"] == "5600 MT/s"
    assert "Yes" in sp["upgradeable_ram"]
    assert sp["max_ram_gb"] == "64 GB"
    assert sp["storage_interface"] == "PCIe 4.0"
    assert sp["color_gamut"] == "100% sRGB"
    assert sp["thunderbolt_usb4"] == "USB4"
    assert sp["ethernet"] == "Yes (RJ-45 / LAN)"
    assert sp["bluetooth"] == "Bluetooth 5.3"
    assert sp["battery_runtime_wifi_h"] == "8.5 h"
    assert sp["cooling_fan_noise_db"] == "47.5 dB(A)"
    bm_names = {b["metric_name"] for b in cand.benchmarks}
    assert "Wi-Fi Web Surfing Battery Runtime" in bm_names
    assert "Fan Noise Under Load" in bm_names


def test_vishal_peripherals_shopify_parsing_and_non_laptop_filter() -> None:
    laptop = VishalPeripheralsIndiaAdapter.parse_shopify_product(
        {
            "id": 123,
            "title": (
                "MSI Katana 15 HX B14WFK-102IN Intel i7 14650HX, 16GB DDR5, "
                "1TB NVMe SSD, RTX 5060, 15.6 Inch QHD+, 2 YEARS WARRANTY"
            ),
            "vendor": "MSI",
            "handle": "msi-katana-15-hx-b14wfk-102in",
            "body_html": "<p>Gaming laptop with Windows 11 Home</p>",
            "variants": [{"price": "177990.00", "sku": "1097367", "available": True}],
            "images": [{"src": "https://cdn.shopify.com/example.jpg"}],
        }
    )
    assert laptop is not None
    assert laptop.brand == "MSI"
    assert laptop.family_name == "MSI Katana 15"
    assert laptop.offer is not None and str(laptop.offer.selling_price) == "177990.00"
    assert laptop.specifications["warranty"] == "2 Years Warranty"

    non_laptop = VishalPeripheralsIndiaAdapter.parse_shopify_product(
        {
            "id": 456,
            "title": "Corsair RM850e 850W Power Supply SMPS",
            "vendor": "Corsair",
            "handle": "corsair-rm850e",
            "variants": [{"price": "9999.00", "sku": "PSU-1", "available": True}],
        }
    )
    assert non_laptop is None


def test_spec_completeness_assessment() -> None:
    res = assess_spec_completeness(
        [
            {"attr_key": "cpu", "is_verified": True},
            {"attr_key": "gpu", "is_verified": True},
            {"attr_key": "ram_gb", "is_verified": True},
            {"attr_key": "storage_gb", "is_verified": True},
            {"attr_key": "display_inches", "is_verified": True},
            {"attr_key": "ports", "is_verified": True},
        ]
    )
    assert res["verified_count"] == 6
    assert 30.0 < res["completeness_pct"] < 50.0
    assert "battery_wh" in res["critical_missing"]


def test_4_tier_config_match_never_conflates_gpus() -> None:
    assert (
        classify_config_match_detailed(
            "Tested the RTX 4060 version of Lenovo Legion 5 — great thermals.",
            family_name="Lenovo Legion 5",
            model_number="83F3007CIN",
            sku="83F3007CIN",
            gpu="RTX 5070 Laptop",
            generation_year=2025,
        )
        == "family_level"
    )
    assert (
        classify_config_match_detailed(
            "My 2025 Lenovo Legion 5 with RTX 5070 runs Docker and CUDA smoothly.",
            family_name="Lenovo Legion 5",
            model_number="83F3007CIN",
            sku="83F3007CIN",
            gpu="RTX 5070 Laptop",
            generation_year=2025,
        )
        == "exact_configuration"
    )
    assert (
        classify_config_match_detailed(
            "General comment about mouse drivers on desktop PC.",
            family_name="Lenovo Legion 5",
            model_number="83F3007CIN",
            sku="83F3007CIN",
            gpu="RTX 5070 Laptop",
            generation_year=2025,
        )
        == "unresolved"
    )


def test_topic_sentiment_extracts_conflicts_and_praise() -> None:
    topics = extract_topic_sentiments(
        [
            {
                "body": (
                    "The OLED display is bright and vivid, however the battery drains fast "
                    "and fans get loud under load."
                ),
                "source_url": "https://a.example",
                "source_label": "HN",
            },
            {
                "body": "Display looks washed out indoors, but battery life is great for coding.",
                "source_url": "https://b.example",
                "source_label": "Owner",
            },
        ]
    )
    by_t = {t["topic"]: t for t in topics}
    assert "display" in by_t and by_t["display"]["positive_count"] >= 1 and by_t["display"]["negative_count"] >= 1
    assert "battery" in by_t
    assert "fan_noise" in by_t


async def test_stackexchange_collector_mock_transport() -> None:
    payload: dict[str, Any] = {
        "items": [
            {
                "question_id": 999111,
                "title": "Lenovo ThinkPad T14 Linux battery drain issue",
                "body": (
                    "<p>My Lenovo ThinkPad T14 experiences fast battery drain on Ubuntu "
                    "after sleep, otherwise keyboard is awesome.</p>"
                ),
                "link": "https://superuser.com/questions/999111/test",
                "creation_date": 1735000000,
                "owner": {"display_name": "dev_owner"},
            }
        ]
    }
    transport = httpx.MockTransport(
        lambda req: httpx.Response(
            200,
            content=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
        )
    )

    async def _fake_resolver(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34"]

    items, st = await _fetch_stackexchange_reports(
        "Lenovo ThinkPad T14", site="superuser", transport=transport, resolver=_fake_resolver
    )
    assert st == "ok"
    assert len(items) == 1
    assert items[0]["external_id"] == "se:superuser:999111"
    assert items[0]["provider_name"] == "stackexchange_superuser"
