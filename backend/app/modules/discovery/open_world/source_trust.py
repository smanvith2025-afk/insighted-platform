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
    "amazon.in",
    "flipkart.com",
    "croma.com",
    "reliancedigital.in",
    "vijaysales.com",
    "mdcomputers.in",
    "vedantcomputers.com",
)

EXCLUDED_UNTRUSTED_SOURCE_KEYS: frozenset[str] = frozenset({"vishal_peripherals_in"})
EXCLUDED_UNTRUSTED_DOMAINS: tuple[str, ...] = ("vishalperipherals.com",)
EXCLUDED_UNTRUSTED_NAME_TOKENS: tuple[str, ...] = ("vishal peripheral", "vishalperipherals")

TRUSTED_SEARCH_API_SOURCE_KEYS: frozenset[str] = frozenset(
    {
        "tavily_search_api",
        "serpapi_shopping_in",
        "serper_shopping_in",
    }
)

TAVILY_TRUSTED_INDIA_DOMAINS: tuple[str, ...] = (
    "apple.com",
    "asus.com",
    "in.store.asus.com",
    "rog.asus.com",
    "lenovo.com",
    "dell.com",
    "hp.com",
    "store.acer.com",
    "acer.com",
    "in.msi.com",
    "msi.com",
    "samsung.com",
    "lg.com",
    "amazon.in",
    "flipkart.com",
    "croma.com",
    "reliancedigital.in",
    "vijaysales.com",
    "primeabgb.com",
)

_CANONICAL_DOMAIN_MERCHANTS: tuple[tuple[str, str, str, str, str, str], ...] = (
    # (domain_suffix, seller_name, seller_domain, trust_tier, evidence_type, seller_type)
    ("apple.com", "Apple India Official Store", "www.apple.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("asus.com", "ASUS India Official Store", "in.store.asus.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("odinapi.asus.com", "ASUS India Official Store", "in.store.asus.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("lenovo.com", "Lenovo India Official Store", "www.lenovo.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("dell.com", "Dell India Official Store", "www.dell.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("hp.com", "HP India Official Store", "www.hp.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("acer.com", "Acer India Official Store", "store.acer.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("msi.com", "MSI India Official Store", "in.msi.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("samsung.com", "Samsung India Official Store", "www.samsung.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("lg.com", "LG India Official Store", "www.lg.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("microsoft.com", "Microsoft India Official Store", "www.microsoft.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("gigabyte.com", "Gigabyte India Official Store", "www.gigabyte.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    ("amazon.in", "Amazon India", "www.amazon.in", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    ("flipkart.com", "Flipkart", "www.flipkart.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    ("croma.com", "Croma", "www.croma.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    ("reliancedigital.in", "Reliance Digital", "www.reliancedigital.in", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    ("vijaysales.com", "Vijay Sales", "www.vijaysales.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    ("primeabgb.com", "PrimeABGB India", "www.primeabgb.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    ("mdcomputers.in", "MD Computers India", "mdcomputers.in", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    ("vedantcomputers.com", "Vedant Computers India", "www.vedantcomputers.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
)

_CANONICAL_NAME_MERCHANTS: dict[str, tuple[str, str, str, str, str]] = {
    "apple": ("Apple India Official Store", "www.apple.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "apple india": ("Apple India Official Store", "www.apple.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "apple store": ("Apple India Official Store", "www.apple.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "apple india official store": ("Apple India Official Store", "www.apple.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "asus": ("ASUS India Official Store", "in.store.asus.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "asus india": ("ASUS India Official Store", "in.store.asus.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "asus eshop": ("ASUS India Official Store", "in.store.asus.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "asus store": ("ASUS India Official Store", "in.store.asus.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "asus india official store": ("ASUS India Official Store", "in.store.asus.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "lenovo": ("Lenovo India Official Store", "www.lenovo.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "lenovo india": ("Lenovo India Official Store", "www.lenovo.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "lenovo store": ("Lenovo India Official Store", "www.lenovo.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "lenovo india official store": ("Lenovo India Official Store", "www.lenovo.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "dell": ("Dell India Official Store", "www.dell.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "dell india": ("Dell India Official Store", "www.dell.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "dell store": ("Dell India Official Store", "www.dell.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "dell india official store": ("Dell India Official Store", "www.dell.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "hp": ("HP India Official Store", "www.hp.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "hp india": ("HP India Official Store", "www.hp.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "hp store": ("HP India Official Store", "www.hp.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "hp india official store": ("HP India Official Store", "www.hp.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "acer": ("Acer India Official Store", "store.acer.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "acer india": ("Acer India Official Store", "store.acer.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "acer store": ("Acer India Official Store", "store.acer.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "acer india official store": ("Acer India Official Store", "store.acer.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "msi": ("MSI India Official Store", "in.msi.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "msi india": ("MSI India Official Store", "in.msi.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "msi store": ("MSI India Official Store", "in.msi.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "samsung": ("Samsung India Official Store", "www.samsung.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "samsung india": ("Samsung India Official Store", "www.samsung.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "samsung store": ("Samsung India Official Store", "www.samsung.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "lg": ("LG India Official Store", "www.lg.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "lg india": ("LG India Official Store", "www.lg.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "microsoft": ("Microsoft India Official Store", "www.microsoft.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "microsoft store": ("Microsoft India Official Store", "www.microsoft.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "gigabyte": ("Gigabyte India Official Store", "www.gigabyte.com", "official_brand_store", "manufacturer_official", "manufacturer"),
    "amazon": ("Amazon India", "www.amazon.in", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "amazon.in": ("Amazon India", "www.amazon.in", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "amazon india": ("Amazon India", "www.amazon.in", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "flipkart": ("Flipkart", "www.flipkart.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "flipkart.com": ("Flipkart", "www.flipkart.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "croma": ("Croma", "www.croma.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "croma.com": ("Croma", "www.croma.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "reliance digital": ("Reliance Digital", "www.reliancedigital.in", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "reliancedigital": ("Reliance Digital", "www.reliancedigital.in", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "reliancedigital.in": ("Reliance Digital", "www.reliancedigital.in", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "vijay sales": ("Vijay Sales", "www.vijaysales.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "vijaysales": ("Vijay Sales", "www.vijaysales.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "vijaysales.com": ("Vijay Sales", "www.vijaysales.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "primeabgb": ("PrimeABGB India", "www.primeabgb.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "primeabgb india": ("PrimeABGB India", "www.primeabgb.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
    "primeabgb.com": ("PrimeABGB India", "www.primeabgb.com", "trusted_indian_retailer", "authorized_retailer", "retailer"),
}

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
    | TRUSTED_SEARCH_API_SOURCE_KEYS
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


def _is_excluded_untrusted(
    *,
    source_key: str | None = None,
    domain: str | None = None,
    seller_domain: str | None = None,
    seller_name: str | None = None,
) -> bool:
    key = (source_key or "").strip().lower()
    s_name = (seller_name or "").strip().lower()
    return bool(
        key in EXCLUDED_UNTRUSTED_SOURCE_KEYS
        or _domain_matches(domain, EXCLUDED_UNTRUSTED_DOMAINS)
        or _domain_matches(seller_domain, EXCLUDED_UNTRUSTED_DOMAINS)
        or any(tok in s_name for tok in EXCLUDED_UNTRUSTED_NAME_TOKENS)
    )


def resolve_trusted_indian_merchant(
    seller_name: str | None = None,
    url: str | None = None,
) -> dict[str, str] | None:
    """Resolve a URL or merchant name strictly to an Official Brand or Trusted Indian Retailer.

    Returns None for excluded retailers (e.g. Vishal Peripherals), Notebookcheck, or any
    unrecognized/untrusted third-party merchant.
    """
    domain = extract_domain(url)
    s_name_raw = (seller_name or "").strip()
    s_name = s_name_raw.lower()

    if _is_excluded_untrusted(domain=domain, seller_name=s_name_raw):
        return None
    if _domain_matches(domain, TRUSTED_SPEC_LAB_DOMAINS) or "notebookcheck" in s_name:
        return None

    if domain:
        for d_suffix, c_name, c_domain, c_tier, c_ev, c_stype in _CANONICAL_DOMAIN_MERCHANTS:
            if domain == d_suffix or domain.endswith(f".{d_suffix}"):
                return {
                    "seller_name": c_name,
                    "seller_domain": c_domain,
                    "source_trust_tier": c_tier,
                    "evidence_type": c_ev,
                    "seller_type": c_stype,
                }

    if s_name:
        # Check exact normalized alias first, then strip common suffixes like " - India" / " Official"
        candidates = [s_name]
        cleaned = s_name.replace("official store", "").replace("official", "").replace(" india", "").strip(" -|")
        if cleaned and cleaned != s_name:
            candidates.append(cleaned)
        for cand_name in candidates:
            if cand_name in _CANONICAL_NAME_MERCHANTS:
                c_name, c_domain, c_tier, c_ev, c_stype = _CANONICAL_NAME_MERCHANTS[cand_name]
                return {
                    "seller_name": c_name,
                    "seller_domain": c_domain,
                    "source_trust_tier": c_tier,
                    "evidence_type": c_ev,
                    "seller_type": c_stype,
                }
        # Substring check strictly for unambiguous multi-word trusted Indian retailers
        for alias in (
            "reliance digital",
            "vijay sales",
            "primeabgb",
            "amazon.in",
            "amazon india",
            "flipkart",
            "croma",
            "mdcomputers",
            "vedantcomputers",
        ):
            if alias in s_name:
                c_name, c_domain, c_tier, c_ev, c_stype = _CANONICAL_NAME_MERCHANTS[alias]
                return {
                    "seller_name": c_name,
                    "seller_domain": c_domain,
                    "source_trust_tier": c_tier,
                    "evidence_type": c_ev,
                    "seller_type": c_stype,
                }

    return None


def classify_source_trust(
    *,
    source_key: str | None = None,
    url: str | None = None,
    seller_name: str | None = None,
    seller_type: str | None = None,
    seller_domain: str | None = None,
    price_state: str | None = None,
) -> dict[str, Any]:
    """Classify a source/offer into a canonical, transparent trust tier."""
    key = (source_key or "").strip().lower()
    domain = extract_domain(url)
    s_dom = extract_domain(seller_domain)
    s_name = (seller_name or "").strip().lower()
    s_type = (seller_type or "").strip().lower()
    p_state = (price_state or "").strip().lower()

    # Exclusion check FIRST: explicitly untrusted retailers can never masquerade as trusted
    if _is_excluded_untrusted(
        source_key=key,
        domain=domain,
        seller_domain=s_dom,
        seller_name=seller_name,
    ):
        tier = "untrusted"
    # Community / user-confirmed references must NEVER masquerade as live official feeds
    elif p_state == "community_verified" or "user-confirmed" in s_name or "user confirmed" in s_name:
        tier = "community_verified"
    elif (
        s_type == "manufacturer"
        or key in OFFICIAL_BRAND_SOURCE_KEYS
        or _domain_matches(domain, OFFICIAL_BRAND_DOMAINS)
        or _domain_matches(s_dom, OFFICIAL_BRAND_DOMAINS)
    ):
        tier = "official_brand_store"
    elif (
        key in TRUSTED_INDIAN_RETAILER_SOURCE_KEYS
        or _domain_matches(domain, TRUSTED_INDIAN_RETAILER_DOMAINS)
        or _domain_matches(s_dom, TRUSTED_INDIAN_RETAILER_DOMAINS)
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
        "domain": domain or s_dom,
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
    if _is_excluded_untrusted(source_key=key, domain=trust["domain"]):
        return False, trust
    allowed = (
        key in TRUSTED_SOURCE_KEYS
        or bool(trust["is_trusted_source"])
        or ev_type in TRUSTED_EVIDENCE_TYPES
    )
    return allowed, trust
