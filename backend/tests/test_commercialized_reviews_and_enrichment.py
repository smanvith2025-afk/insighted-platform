"""Targeted tests for commercialized-review detection, image backfill helpers, and Dell/HP/Acer queries."""

from __future__ import annotations

from app.modules.discovery.open_world.catalogue_enrichment import (
    _DELL_HP_ACER_LAPTOP_QUERIES,
    _is_valid_product_image_url,
    _pick_best_product_image,
)
from app.modules.reviews.features import detect_commercialized_review
from app.modules.reviews.schemas import ReviewAuthenticityAuditRequest
from app.modules.reviews.service import audit_review_text_heuristic, audit_review_text_ml_or_fallback


def test_detect_sponsored_review_flagged_and_overrides_ml() -> None:
    text = (
        "This review is sponsored by BrandX and is a paid partnership #ad. "
        "The laptop screen, battery, and keyboard are great for students."
    )
    comm = detect_commercialized_review("Great laptop", text)
    assert comm["is_commercialized"] is True
    assert comm["commercialized_category"] == "sponsored"
    assert len(comm["commercialized_signals"]) >= 1

    ml_res = audit_review_text_ml_or_fallback(
        ReviewAuthenticityAuditRequest(title="Great laptop", body=text, rating=5)
    )
    assert ml_res.label == "suspicious"
    assert ml_res.is_commercialized is True
    assert ml_res.commercialized_category == "sponsored"
    assert ml_res.drivers[0].feature == "commercialized_or_sponsored_signal"


def test_detect_incentivized_and_affiliate_reviews() -> None:
    inc = detect_commercialized_review(
        "Review",
        "I received this laptop for free in exchange for an honest review from the brand.",
    )
    assert inc["is_commercialized"] is True
    assert inc["commercialized_category"] == "incentivized"

    aff = detect_commercialized_review(
        "Best pick",
        "Grab it via my affiliate link and use code TECH10 for extra discount.",
    )
    assert aff["is_commercialized"] is True
    assert aff["commercialized_category"] == "affiliate"

    aff_url = detect_commercialized_review(
        "Solid laptop",
        "Used for two months with good battery life and comfortable typing.",
        source_url="https://amzn.to/3xyzABC",
    )
    assert aff_url["is_commercialized"] is True
    assert aff_url["commercialized_category"] == "affiliate"


def test_detect_promotional_spam_and_short_sponsored() -> None:
    spam = detect_commercialized_review(
        "OMG",
        "Best product ever!! Buy now! Order now! Must buy! Worth every single penny!!",
    )
    assert spam["is_commercialized"] is True
    assert spam["commercialized_category"] == "promotional_spam"

    short_spon = audit_review_text_ml_or_fallback(
        ReviewAuthenticityAuditRequest(body="Sponsored! Use code SAVE10 #ad")
    )
    assert short_spon.label == "suspicious"
    assert short_spon.is_commercialized is True

    h_res = audit_review_text_heuristic(
        ReviewAuthenticityAuditRequest(body="Sponsored! Use code SAVE10 #ad")
    )
    assert h_res.label == "suspicious"
    assert h_res.is_commercialized is True


def test_genuine_balanced_review_with_independence_disclaimer_not_flagged() -> None:
    text = (
        "Not sponsored, bought with my own money, no affiliate links. "
        "Used for 6 months running Linux and MATLAB; battery lasts 7 hours, "
        "fan gets loud under compile load, however display is crisp 120Hz OLED."
    )
    comm = detect_commercialized_review("Honest 6-month review", text, rating=4)
    assert comm["is_commercialized"] is False
    assert comm["commercialized_category"] == "genuine"

    ml_res = audit_review_text_ml_or_fallback(
        ReviewAuthenticityAuditRequest(title="Honest 6-month review", body=text, rating=4)
    )
    assert ml_res.is_commercialized is False
    assert ml_res.commercialized_category == "genuine"
    assert ml_res.label == "likely_genuine"


def test_image_validation_and_preference() -> None:
    assert _is_valid_product_image_url("https://i.dell.com/is/image/DellContent/xps13.png", width=800, height=600) is True
    assert _is_valid_product_image_url("https://www.shutterstock.com/image/laptop.jpg", width=800, height=600) is False
    assert _is_valid_product_image_url("https://example.com/logo.png", width=800, height=600) is False
    assert _is_valid_product_image_url("https://example.com/laptop.svg") is False
    assert _is_valid_product_image_url("https://vishalperipherals.com/cdn/laptop.jpg") is False
    assert _is_valid_product_image_url("https://primeabgb.com/laptop.jpg") is False
    assert _is_valid_product_image_url("https://example.com/tiny.jpg", width=80, height=80) is False

    picked = _pick_best_product_image(
        [
            {"imageUrl": "https://randomblog.example/dell.jpg", "imageWidth": 800, "imageHeight": 600, "title": "Dell XPS"},
            {"imageUrl": "https://m.media-amazon.com/images/I/dell-xps.jpg", "imageWidth": 1000, "imageHeight": 800, "title": "Dell XPS 13"},
            {"imageUrl": "https://i.dell.com/is/image/DellContent/xps-13-9340.png", "imageWidth": 1000, "imageHeight": 800, "title": "Dell XPS 13"},
        ],
        brand_name="Dell",
    )
    assert picked == "https://i.dell.com/is/image/DellContent/xps-13-9340.png"


def test_dell_hp_acer_queries_coverage() -> None:
    by_brand: dict[str, int] = {}
    for brand, _q in _DELL_HP_ACER_LAPTOP_QUERIES:
        by_brand[brand] = by_brand.get(brand, 0) + 1
    assert by_brand.get("Dell", 0) >= 8
    assert by_brand.get("HP", 0) >= 8
    assert by_brand.get("Acer", 0) >= 8
