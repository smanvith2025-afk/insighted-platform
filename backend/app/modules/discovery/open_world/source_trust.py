"""Shared trust-tier classification and policy for official brand & trusted sources.

Every product specification, review reference, and price offer in InsightEd is
classified strictly into a transparent trust tier so official brand stores,
trusted Indian retailers, trusted lab/spec databases, community/user-confirmed
references, and untrusted sources are always well distinguished.
"""

from __future__ import annotations

from typing import Any
from urllib.parse import urlsplit

OFFICIAL_BRAND_SOURCE_KEYS: frozenset[str] = frozenset(
    {
        "asus_india_catalog",
        "asus_india",
        "lenovo_india",
        "hp_india",
        "dell_india",
        "acer_india",
        "msi_india",
        "apple_india",
        "samsung_india",
        "lg_india",
        "microsoft_surface_in",
        "gigabyte_india",
        "manufacturer_sitemap",
    }
)

OFFICIAL_BRAND_DOMAINS: tuple[str, ...] = (
    "asus.com",
    "odinapi.asus.com",
    "rog.asus.com",
    "in.store.asus.com",
    "lenovo.com",
    "psref.lenovo.com",
    "hp.com",
    "dell.com",
    "acer.com",
    "store.acer.com",
    "msi.com",
    "in.msi.com",
    "apple.com",
    "samsung.com",
    "lg.com",
    "microsoft.com",
    "gigabyte.com",
)

TRUSTED_INDIAN_RETAILER_SOURCE_KEYS: frozenset[str] = frozenset(
    {
        "primeabgb_in",
        "vishal_peripherals_in",
        "amazon_india",
        "flipkart_india",
        "croma_india",
        "reliance_digital_in",
        "vijay_sales_in",
        "mdcomputers_in",
        "vedantcomputers_in",
    }
)

TRUSTED_INDIAN_RETAILER_DOMAINS: tuple[str, ...] = (
    "primeabgb.com",
    "vishalperipherals.com",
    "amazon.in",
    "flipkart.com",
    "croma.com",
    "reliancedigital.in",
    "vijaysales.com",
    "mdcomputers.in",
    "vedantcomputers.com",
)

TRUSTED_SPEC_LAB_SOURCE_KEYS: frozenset[str] = frozenset(
    {
        "notebookcheck_catalog",
        "open_icecat",
        "wikidata_catalog",
        "partner_catalog_feed",
    }
)

TRUSTED_SPEC_LAB_DOMAINS: tuple[str, ...] = (
    "notebookcheck.net",
    "live.icecat.biz",
    "icecat.biz",
    "wikidata.org",
)

TRUSTED_SOURCE_KEYS: frozenset[str] = (
    OFFICIAL_BRAND_SOURCE_KEYS
    | TRUSTED_INDIAN_RETAILER_SOURCE_KEYS
    | TRUSTED_SPEC_LAB_SOURCE_KEYS
)

TRUSTED_EVIDENCE_TYPES: frozenset[str] = frozenset(
    {
        "manufacturer_official",
        "open_spec_catalog",
        "authorized_retailer",
    }
)

_TIER_LABELS: dict[str, str] = {
    "official_brand_store": "Official Brand Store",
    "trusted_indian_retailer": "Trusted Indian Retailer",
    "trusted_spec_lab": "Trusted Lab / Spec DB",
    "community_verified": "User / Community Reference",
    "untrusted": "Unverified / Untrusted Source",
}


def extract_domain(url: str | None) -> str | None:
    """Return normalized lowercase hostname without leading 'www.'."""
    if not url:
        return None
    raw = str(url).strip()
    if not raw:
        return None
    if "://" not in raw:
        raw = f"https://{raw}"
    try:
        host = (urlsplit(raw).hostname or "").strip().lower().rstrip(".")
    except ValueError:
        return None
    if not host:
        return None
    if host.startswith("www."):
        host = host[4:]
    return host or None


def _domain_matches(host: str | None, domains: tuple[str, ...]) -> bool:
    if not host:
        return False
    return any(host == d or host.endswith(f".{d}") for d in domains)


def classify_source_trust(
    *,
    source_key: str | None = None,
    url: str | None = None,
    seller_name: str | None = None,
    seller_type: str | None = None,
    price_state: str | None = None,
) -> dict[str, Any]:
    """Classify a source/offer into a canonical, transparent trust tier."""
    key = (source_key or "").strip().lower()
    domain = extract_domain(url)
    s_name = (seller_name or "").strip().lower()
    s_type = (seller_type or "").strip().lower()
    p_state = (price_state or "").strip().lower()

    # Community / user-confirmed references must NEVER masquerade as live official feeds
    if p_state == "community_verified" or "user-confirmed" in s_name or "user confirmed" in s_name:
        tier = "community_verified"
    elif (
        s_type == "manufacturer"
        or key in OFFICIAL_BRAND_SOURCE_KEYS
        or _domain_matches(domain, OFFICIAL_BRAND_DOMAINS)
    ):
        tier = "official_brand_store"
    elif key in TRUSTED_INDIAN_RETAILER_SOURCE_KEYS or _domain_matches(
        domain, TRUSTED_INDIAN_RETAILER_DOMAINS
    ):
        tier = "trusted_indian_retailer"
    elif key in TRUSTED_SPEC_LAB_SOURCE_KEYS or _domain_matches(domain, TRUSTED_SPEC_LAB_DOMAINS):
        tier = "trusted_spec_lab"
    else:
        tier = "untrusted"

    return {
        "source_trust_tier": tier,
        "source_tier_label": _TIER_LABELS[tier],
        "is_official_brand": tier == "official_brand_store",
        "is_trusted_source": tier in {
            "official_brand_store",
            "trusted_indian_retailer",
            "trusted_spec_lab",
        },
        "domain": domain,
    }


def is_candidate_from_trusted_source(
    source_key: str,
    source_url: str,
    evidence_type: str,
) -> tuple[bool, dict[str, Any]]:
    """Return (allowed, trust_info) enforcing official-brand or well-trusted source ingestion."""
    trust = classify_source_trust(source_key=source_key, url=source_url)
    key = (source_key or "").strip().lower()
    ev_type = (evidence_type or "").strip().lower()
    allowed = (
        key in TRUSTED_SOURCE_KEYS
        or bool(trust["is_trusted_source"])
        or ev_type in TRUSTED_EVIDENCE_TYPES
    )
    return allowed, trust
