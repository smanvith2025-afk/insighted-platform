"""Config-safe bulk catalogue enrichment using Official Brand & Trusted Indian Retailer APIs.

Strictly uses Serper.dev / SerpAPI (Google Shopping India) and Exa / Tavily (domain-restricted)
with zero untrusted sellers (Vishal Peripherals, PrimeABGB, MD Computers, Vedant Computers,
Notebookcheck are permanently excluded). Never fabricates prices or specs.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import hashlib
import json
import re
import sys
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.safe_http import SafeHttpClient, SafeHttpError
from app.modules.discovery.identity import sanitize_text
from app.modules.discovery.models import Brand, Product, ProductCategory, ProductVariant, SellerProductMapping
from app.modules.discovery.open_world.live_adapters import (
    ExaOfficialSearchAdapter,
    SerpApiIndiaShoppingAdapter,
    SerperIndiaShoppingAdapter,
    TavilyOfficialSearchAdapter,
    _extract_inr_price_from_text,
    _parse_india_shopping_items,
    _strip_html,
    is_non_product_url,
)
from app.modules.discovery.open_world.notebookcheck_price import (
    find_verified_price_consensus,
    is_international_reference_offer,
    is_plausible_laptop_price_inr,
)
from app.modules.discovery.open_world.search_providers import DiscoveredCandidatePayload
from app.modules.discovery.open_world.source_trust import (
    TAVILY_TRUSTED_INDIA_DOMAINS,
    classify_source_trust,
    resolve_trusted_indian_merchant,
)
from app.modules.pricing.models import Offer, ProviderConfig, Seller
from app.modules.pricing.normalizer import NormalizedOfferInput, normalize_and_upsert_offer
from app.modules.specifications.enrichment import (
    CRITICAL_SPEC_KEYS,
    FAMILY_SAFE_ATTRS,
    _parse_numeric_unit,
)
from app.modules.specifications.models import ProductSpecification, SourceProvenance

_EXCLUDED_DOMAINS: list[str] = [
    "notebookcheck.net",
    "www.notebookcheck.net",
    "vishalperipherals.com",
    "www.vishalperipherals.com",
    "primeabgb.com",
    "www.primeabgb.com",
    "mdcomputers.in",
    "vedantcomputers.com",
    "www.vedantcomputers.com",
]

_ACCESSORY_KEYWORDS: tuple[str, ...] = (
    "keyboard cover",
    "screen guard",
    "screen protector",
    "tempered glass",
    "laptop bag",
    "laptop sleeve",
    "carry bag",
    "backpack",
    "vinyl skin",
    "decal",
    "replacement battery",
    "compatible battery",
    "replacement charger",
    "replacement adapter",
    "compatible adapter",
    "cooling pad",
    "laptop stand",
    "docking station",
    "hinge cover",
    "body shell",
    "lcd bezel",
    "refurbished",
    "renewed",
    "open box",
    "pre-owned",
    "used laptop",
    "second hand",
    "compatible with",
    "case for ",
    "cover for ",
    "sleeve for ",
    "skin for ",
    "cable for ",
)

_GENERIC_PRODUCT_TOKENS: frozenset[str] = frozenset(
    {
        "laptop", "laptops", "notebook", "notebooks", "gaming", "student", "creator",
        "business", "workstation", "edition", "series", "gen", "generation", "inch",
        "inches", "with", "and", "for", "the", "new", "latest", "best", "oled", "ips",
        "intel", "amd", "core", "ryzen", "ultra", "nvidia", "geforce", "rtx", "gtx",
        "ram", "ssd", "hdd", "ddr4", "ddr5", "lpddr5", "lpddr5x", "windows", "win",
        "home", "india", "indian", "version", "model", "pack", "kit", "combo", "set",
        "original", "genuine", "official", "by", "of", "in", "to", "a", "an",
        "performance", "cad", "standard", "smartchoice", "travellite", "thin", "light",
        "ultrabook", "ai", "pc", "copilot", "touch", "touchscreen", "convertible",
        "2in1", "display", "full", "hd", "fhd", "qhd", "uhd", "wuxga", "wqxga",
        "2021", "2022", "2023", "2024", "2025", "2026", "2027",
    }
)

_BRAND_SUBBRAND_ALIASES: dict[str, tuple[str, ...]] = {
    "asus": ("asus", "rog", "zephyrus", "strix", "tuf", "zenbook", "vivobook", "proart"),
    "lenovo": ("lenovo", "thinkpad", "thinkbook", "ideapad", "legion", "loq", "yoga"),
    "apple": ("apple", "macbook"),
    "dell": ("dell", "alienware", "xps", "inspiron", "latitude", "precision"),
    "hp": ("hp", "omen", "victus", "spectre", "envy", "pavilion", "elitebook", "zbook", "omnibook"),
    "acer": ("acer", "predator", "nitro", "swift", "aspire", "travelmate"),
    "msi": ("msi", "katana", "stealth", "raider", "titan", "cyborg", "prestige", "modern"),
    "microsoft": ("microsoft", "surface"),
    "samsung": ("samsung", "galaxy book"),
    "lg": ("lg", "gram"),
    "gigabyte": ("gigabyte", "aorus"),
    "razer": ("razer", "blade"),
}

_NON_PRODUCT_DEACTIVATE_TITLES: frozenset[str] = frozenset(
    {
        "shop hp.com india",
        "samsung the most intelligent and",
        "specs | samsung india",
    }
)

_CATEGORY_MIN_PRICE_INR: dict[str, Decimal] = {
    "laptops-workstations": Decimal("20000"),
    "monitors-displays": Decimal("5000"),
    "mini-pcs-desktops": Decimal("10000"),
    "microcontrollers-dev-boards": Decimal("150"),
    "sensors-modules": Decimal("50"),
    "robotics-actuators": Decimal("100"),
    "soldering-rework": Decimal("250"),
    "test-measurement": Decimal("250"),
    "circuit-prototyping": Decimal("100"),
    "3d-printing-materials": Decimal("400"),
    "scientific-calculators": Decimal("350"),
    "mechanical-drafting-tools": Decimal("150"),
    "lab-safety-ppe": Decimal("100"),
    "engineering-textbooks": Decimal("150"),
}


def _url_hash(url: str) -> str:
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()


def _normalize_match_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", (text or "").lower())).strip()


def _distinctive_tokens(text: str, brand_name: str | None = None) -> list[str]:
    clean = re.sub(r"\([^)]*\)", " ", text or "")
    brand_toks = set(_normalize_match_text(brand_name or "").split())
    out: list[str] = []
    seen: set[str] = set()
    for tok in _normalize_match_text(clean).split():
        if tok in seen or tok in _GENERIC_PRODUCT_TOKENS or tok in brand_toks:
            continue
        if len(tok) < 2 and not tok.isdigit():
            continue
        # Preserve important short model tokens like "g14", "x1", "7", "5", "16", "14", "s"
        if tok.isdigit() and len(tok) > 4:
            continue
        seen.add(tok)
        out.append(tok)
    return out


def _is_accessory_listing(title: str, category_slug: str) -> bool:
    low = (title or "").lower()
    if category_slug in {"laptops-workstations", "monitors-displays", "mini-pcs-desktops"}:
        return any(kw in low for kw in _ACCESSORY_KEYWORDS)
    # For books/tools/components only exclude refurbished/used listings
    return any(kw in low for kw in ("refurbished", "renewed", "open box", "pre-owned", "second hand"))


def _candidate_matches_product(
    *,
    product_title: str,
    family_name: str | None,
    brand_name: str | None,
    cand_title: str,
    category_slug: str,
) -> bool:
    """Strict product-to-listing relevance gate preventing cross-model or accessory contamination."""
    if not cand_title or _is_accessory_listing(cand_title, category_slug):
        return False

    c_norm = f" {_normalize_match_text(cand_title)} "
    c_tokens = set(c_norm.split())

    # Brand match check when known (accepting sub-brand aliases ONLY if no conflicting brand appears)
    if brand_name and category_slug != "engineering-textbooks":
        b_key = brand_name.strip().lower()
        aliases = _BRAND_SUBBRAND_ALIASES.get(b_key, ())
        b_toks = _normalize_match_text(brand_name).split()
        tok_hit = bool(b_toks and all(f" {bt} " in c_norm or bt in c_tokens for bt in b_toks[:1]))
        other_brand_hit = any(
            ob != b_key and f" {ob} " in c_norm
            for ob in _BRAND_SUBBRAND_ALIASES
        )
        alias_hit = (not other_brand_hit) and any(
            f" {al} " in c_norm or (len(al) >= 4 and al in cand_title.lower())
            for al in aliases
        )
        if not alias_hit and not tok_hit:
            return False

    # Use family_name if cleaner and populated, otherwise product_title
    target_name = (family_name or "").strip() or product_title
    target_tokens = _distinctive_tokens(target_name, brand_name)
    if not target_tokens:
        target_tokens = _distinctive_tokens(product_title, brand_name)
    if not target_tokens:
        return False

    # Alphanumeric model/series identifiers (e.g. g14, x1, t14, loq, fx991ex, esp32, 83d2001gin)
    has_match = [t for t in target_tokens if (t in c_tokens or (len(t) >= 4 and t in c_norm.replace(" ", "")))]

    if category_slug == "laptops-workstations":
        # Require at least all primary alpha-numeric tokens (e.g. g14/g16/14/16/air/pro/xps/zenbook)
        key_id_tokens = [
            t for t in target_tokens if (any(ch.isdigit() for ch in t) and len(t) >= 2) or len(t) >= 4
        ]
        if key_id_tokens:
            req_hits = len(key_id_tokens) if len(key_id_tokens) <= 2 else max(2, len(key_id_tokens) - 1)
            key_hits = sum(
                1 for t in key_id_tokens if (t in c_tokens or (len(t) >= 4 and t in c_norm.replace(" ", "")))
            )
            if key_hits < req_hits:
                return False
        # Require >=60% overall token match and at least 2 tokens (or all if only 1)
        needed = 1 if len(target_tokens) == 1 else max(2, int((len(target_tokens) * 0.6) + 0.99))
        return len(has_match) >= needed

    # Non-laptops: require >=50% of distinctive tokens (minimum 1 for short names, 2 otherwise)
    needed = 1 if len(target_tokens) <= 1 else max(2, int((len(target_tokens) * 0.5) + 0.99))
    return len(has_match) >= needed


def _cpu_vendor(text: str) -> str | None:
    low = (text or "").lower()
    if any(k in low for k in ("apple m1", "apple m2", "apple m3", "apple m4", "apple m5", "m1 ", "m2 ", "m3 ", "m4 ", "m5 ")):
        return "apple"
    if "snapdragon" in low:
        return "qualcomm"
    if any(k in low for k in ("ryzen", "amd ")):
        return "amd"
    if any(k in low for k in ("intel", "core ultra", "i3-", "i5-", "i7-", "i9-", " i3 ", " i5 ", " i7 ", " i9 ")):
        return "intel"
    return None


def _extract_gpu_num(text: str) -> str | None:
    m = re.search(r"(rtx|gtx|rx)\s*(\d{4})\s*(ti|super)?", (text or "").lower())
    if not m:
        return None
    return f"{m.group(1)}{m.group(2)}{m.group(3) or ''}"


def _extract_ram_num(text: str) -> int | None:
    m = re.search(r"\b(8|12|16|24|32|36|48|64|96|128)\b", str(text or ""))
    return int(m.group(1)) if m else None


def _extract_screen_family(text: str) -> int | None:
    m = re.search(r"\b(13|14|15|16|17|18)(?:\.\d)?\s*(?:in|inch|\")?", str(text or "").lower())
    return int(m.group(1)) if m else None


def _is_variant_config_compatible(
    *,
    variant: ProductVariant,
    existing_specs: dict[str, str],
    cand: DiscoveredCandidatePayload,
    category_slug: str,
) -> tuple[bool, int]:
    """Check whether `cand` matches `variant` configuration and return `(compatible, match_score)`."""
    score = 1
    cand_sku = (cand.model_number or cand.sku or "").strip().upper()
    v_model = (variant.model_number or "").strip().upper()
    v_mpn = (variant.mpn_or_isbn or "").strip().upper()

    if cand_sku and ((v_model and cand_sku == v_model) or (v_mpn and cand_sku == v_mpn)):
        return True, 100

    if category_slug != "laptops-workstations":
        return True, 10

    v_diff = variant.differentiators or {}
    v_gpu_txt = str(v_diff.get("gpu") or existing_specs.get("gpu") or "")
    v_ram_txt = str(v_diff.get("ram_gb") or existing_specs.get("ram_gb") or "")
    v_cpu_txt = str(v_diff.get("cpu") or existing_specs.get("cpu") or "")
    v_disp_txt = str(v_diff.get("display_inches") or existing_specs.get("display_inches") or "")

    c_gpu_txt = str(cand.specifications.get("gpu") or cand.title or "")
    c_ram_txt = str(cand.specifications.get("ram_gb") or "")
    c_cpu_txt = str(cand.specifications.get("cpu") or cand.title or "")
    c_disp_txt = str(cand.specifications.get("display_inches") or "")

    # GPU mismatch check (strict)
    vg = _extract_gpu_num(v_gpu_txt)
    cg = _extract_gpu_num(c_gpu_txt)
    if vg and cg:
        if vg != cg:
            return False, 0
        score += 20

    # RAM mismatch check (strict)
    vr = _extract_ram_num(v_ram_txt)
    cr = _extract_ram_num(c_ram_txt)
    if vr and cr:
        if vr != cr:
            return False, 0
        score += 15

    # CPU vendor mismatch check (never mix Intel & AMD & Apple)
    vv = _cpu_vendor(v_cpu_txt)
    cv = _cpu_vendor(c_cpu_txt)
    if vv and cv:
        if vv != cv:
            return False, 0
        score += 10

    # Screen size mismatch check (13/14 vs 15/16)
    vs = _extract_screen_family(v_disp_txt)
    cs = _extract_screen_family(c_disp_txt)
    if vs and cs:
        if vs != cs:
            return False, 0
        score += 8

    # Apple silicon generation match (M3 vs M4 vs M5)
    vm = re.search(r"\b(m[1-9](?:\s*(?:pro|max|ultra))?)\b", v_cpu_txt.lower())
    cm = re.search(r"\b(m[1-9](?:\s*(?:pro|max|ultra))?)\b", c_cpu_txt.lower())
    if vm and cm:
        if vm.group(1).replace(" ", "") != cm.group(1).replace(" ", ""):
            return False, 0
        score += 20

    return True, score


def _build_price_query(brand_name: str | None, product_title: str, family_name: str | None, category_slug: str) -> str:
    base = (family_name or product_title).strip()
    # Strip noisy bracketed specs, trailing punctuation, and generic catalog labels
    base = re.sub(r"\[[^\]]*\]", " ", base)
    base = re.sub(r"[;|,\"']+", " ", base)
    base = re.sub(r"\b(?:Performance|CAD|Smartchoice|Standard|Travellite|Series)\b", " ", base, flags=re.I)
    if brand_name and brand_name.lower() not in base.lower() and category_slug != "engineering-textbooks":
        base = f"{brand_name} {base}"
    base = re.sub(r"\s+", " ", base).strip(" -:/")
    if category_slug == "laptops-workstations" and "laptop" not in base.lower() and "macbook" not in base.lower():
        base = f"{base} laptop"
    return re.sub(r"\s+", " ", base)[:110]


def _build_variant_query(
    brand_name: str | None,
    family_name: str | None,
    product_title: str,
    variant: ProductVariant,
    existing_specs: dict[str, str],
) -> str:
    """Build a focused query for a specific unpriced variant using SKU/model or GPU/CPU."""
    base = _build_price_query(brand_name, product_title, family_name, "laptops-workstations")
    model = (variant.model_number or variant.mpn_or_isbn or "").strip()
    if model and len(model) >= 5 and model.lower() not in base.lower() and not model.isdigit():
        return f"{brand_name or ''} {model} laptop".strip()[:110]
    v_diff = variant.differentiators or {}
    gpu = str(v_diff.get("gpu") or existing_specs.get("gpu") or "").strip()
    gpu_num = _extract_gpu_num(gpu)
    if gpu_num:
        gpu_label = gpu_num.upper().replace("RTX", "RTX ").replace("GTX", "GTX ").replace("RX", "RX ")
        return f"{base} {gpu_label}".strip()[:110]
    cpu = str(v_diff.get("cpu") or existing_specs.get("cpu") or "").strip()
    if m := re.search(r"\b(M[1-5](?:\s+(?:Pro|Max|Ultra))?|Ryzen\s+AI\s+[579]|Ultra\s+[579])\b", cpu, re.I):
        return f"{base} {m.group(1)}".strip()[:110]
    return base


def _extract_general_specs(text: str, category_slug: str) -> dict[str, str]:
    """Extract factual general specs for non-laptop engineering/academic products."""
    if category_slug == "laptops-workstations":
        return {}
    specs: dict[str, str] = {}
    clean = _strip_html(text)
    if m := re.search(r"\b(\d+(?:\.\d+)?)\s*(V|VDC|VAC)\b", clean):
        specs.setdefault("voltage", f"{m.group(1)} {m.group(2)}")
    if m := re.search(r"\b(\d+(?:\.\d+)?)\s*(W|Watt|Watts)\b", clean, re.I):
        specs.setdefault("power_rating", f"{m.group(1)} W")
    if m := re.search(r"\b(\d+(?:\.\d+)?)\s*(mm|cm)\s*[x×]\s*(\d+(?:\.\d+)?)\s*(mm|cm)\b", clean, re.I):
        specs.setdefault("dimensions", f"{m.group(1)} {m.group(2)} x {m.group(3)} {m.group(4)}")
    if m := re.search(r"\b(\d+(?:\.\d+)?)\s*(kg|g|grams?)\b", clean, re.I):
        u = "kg" if m.group(2).lower() == "kg" else "g"
        val = float(m.group(1))
        if (u == "kg" and 0.05 <= val <= 50) or (u == "g" and 1 <= val <= 15000):
            specs.setdefault("weight", f"{m.group(1)} {u}")
    if m := re.search(r"\b(USB[-\s]?C|USB\s*3\.[0-2]|Micro[-\s]?USB|HDMI(?:\s*2\.[01])?|DisplayPort(?:\s*1\.[24])?|Wi[-\s]?Fi\s*[4567E]?|Bluetooth\s*5?\.\d)\b", clean, re.I):
        specs.setdefault("connectivity", re.sub(r"\s+", " ", m.group(1)).strip())
    if m := re.search(r"\b(\d{2,3})\s*Hz\b", clean, re.I):
        specs.setdefault("refresh_hz", f"{m.group(1)} Hz")
    if m := re.search(r"\b(\d{3,4}\s*[x×]\s*\d{3,4}|4K|UHD|QHD|FHD|1080p|1440p)\b", clean, re.I):
        specs.setdefault("resolution", re.sub(r"\s+", " ", m.group(1)).upper())
    if m := re.search(r"\b(\d\s*YEARS?\s*WARRANTY)\b", clean, re.I):
        specs.setdefault("warranty", m.group(1).title())
    if category_slug == "engineering-textbooks":
        if m := re.search(r"\b(97[89][-\s]?\d{10}|\d{9}[\dXx])\b", clean):
            specs.setdefault("isbn", m.group(1).replace(" ", "").replace("-", ""))
        if m := re.search(r"\b(\d{1,2}(?:st|nd|rd|th)\s+Edition)\b", clean, re.I):
            specs.setdefault("edition", m.group(1).title())
        if m := re.search(r"\b(\d{2,4})\s*pages?\b", clean, re.I):
            specs.setdefault("pages", f"{m.group(1)} pages")
        if m := re.search(r"\b(Paperback|Hardcover|Kindle Edition)\b", clean, re.I):
            specs.setdefault("binding", m.group(1).title())
    return specs


async def _persist_trusted_offer(
    db: AsyncSession,
    *,
    variant: ProductVariant,
    pc: ProviderConfig,
    cand: DiscoveredCandidatePayload,
    now: datetime,
) -> bool:
    if cand.offer is None or cand.offer.selling_price is None or not cand.offer.currency:
        return False
    if cand.offer.currency.upper() != "INR":
        return False
    merchant = resolve_trusted_indian_merchant(seller_name=cand.seller_name, url=cand.offer.seller_url)
    if merchant is None:
        return False

    seller_name = merchant["seller_name"]
    seller_domain = merchant["seller_domain"]
    seller = (
        await db.execute(
            select(Seller).where(
                func.lower(Seller.name) == seller_name.lower(),
                func.coalesce(func.lower(Seller.domain), "") == seller_domain.lower(),
            )
        )
    ).scalar_one_or_none()
    if seller is None:
        seller = Seller(
            id=new_uuid7(),
            name=seller_name,
            seller_type=merchant["seller_type"],
            domain=seller_domain,
        )
        db.add(seller)
        await db.flush()

    prov = SourceProvenance(
        id=new_uuid7(),
        source_type=(
            "manufacturer_public"
            if merchant["source_trust_tier"] == "official_brand_store"
            else "official_api"
        ),
        provider_name=cand.source_key,
        external_ref=cand.model_number or cand.sku,
        source_url=cand.offer.seller_url,
        fetched_at=now,
        normalization_version="bulk-enrich-v1",
        confidence=cand.extraction_confidence,
        http_status=200,
    )
    db.add(prov)
    await db.flush()

    url_h = _url_hash(cand.offer.seller_url)
    ext_id = f"enrich:{cand.source_key}:{variant.sku_fingerprint[:24]}:{url_h[:10]}"
    mapping = (
        await db.execute(
            select(SellerProductMapping).where(
                SellerProductMapping.provider_config_id == pc.id,
                SellerProductMapping.seller_id == seller.id,
                SellerProductMapping.external_item_id == ext_id,
            )
        )
    ).scalar_one_or_none()
    if mapping is None:
        mapping = SellerProductMapping(
            id=new_uuid7(),
            provider_config_id=pc.id,
            seller_id=seller.id,
            external_item_id=ext_id,
            external_url=cand.offer.seller_url,
            external_url_hash=url_h,
            canonical_variant_id=variant.id,
            match_status="exact_match",
            match_confidence=Decimal("0.920") if cand.model_number else Decimal("0.850"),
            match_signals={"origin": cand.source_key, "trust_tier": merchant["source_trust_tier"]},
            raw_title=cand.title[:480],
            raw_identifiers={"model_number": cand.model_number},
            raw_payload_hash=hashlib.sha256(
                f"{cand.offer.seller_url}|{cand.offer.selling_price}".encode()
            ).hexdigest(),
            last_seen_at=now,
        )
        db.add(mapping)
        await db.flush()
    else:
        mapping.canonical_variant_id = variant.id
        mapping.match_status = "exact_match"
        mapping.last_seen_at = now
        await db.flush()

    inp = NormalizedOfferInput(
        seller_id=seller.id,
        provenance_id=prov.id,
        source_type="official_api",
        seller_url=cand.offer.seller_url,
        current_price=cand.offer.selling_price,
        currency="INR",
        mrp=getattr(cand.offer, "mrp", None),
        shipping_charge=None,
        tax_status="unknown",
        availability=(cand.offer.availability or "in_stock"),  # type: ignore[arg-type]
        item_condition="new",
        mapping_id=mapping.id,
        observed_at=now,
        delivery_note=f"Live verified via {cand.source_key} ({merchant['source_trust_tier']})",
        provider_offer_ref=ext_id,
        provider_config_id=pc.id,
    )
    res = await normalize_and_upsert_offer(db, inp, now=now)
    if isinstance(res.offer, Offer):
        res.offer.price_state = "live"
        res.offer.freshness_tier = "live_lt_15m"
        res.offer.normalization_version = "bulk-enrich-v1"
        await db.flush()
    return bool(res.created or res.history_recorded or res.offer is not None)


@dataclass
class EnrichmentStats:
    products_scanned: int = 0
    variants_total: int = 0
    variants_priced_before: int = 0
    variants_priced_after: int = 0
    offers_written: int = 0
    specs_added: int = 0
    api_calls: dict[str, int] = field(default_factory=lambda: {"serper": 0, "serpapi": 0, "exa": 0, "tavily": 0})
    offers_by_tier: dict[str, int] = field(default_factory=dict)
    offers_by_seller: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


async def _call_serper_shopping(
    query: str,
    *,
    category_slug: str,
    fallback_brand: str | None,
    min_price_inr: Decimal,
    api_key: str,
) -> list[DiscoveredCandidatePayload]:
    client = SafeHttpClient(
        provider_key="serper_shopping_in",
        allowed_hosts=("google.serper.dev",),
        read_timeout=10.0,
        max_bytes=1_048_576,
        max_retries=0,
        secrets_to_scrub=[api_key],
    )
    resp = await client.request(
        "POST",
        "https://google.serper.dev/shopping",
        json_body={"q": query, "gl": "in", "hl": "en", "num": 15},
        headers={"X-API-KEY": api_key, "User-Agent": settings.discovery_bot_user_agent},
        allowed_content_types=("application/json",),
        allow_404=True,
    )
    if resp.status_code != 200:
        return []
    payload = json.loads(resp.body.decode("utf-8", errors="replace"))
    return _parse_india_shopping_items(
        payload.get("shopping") or [],
        source_key="serper_shopping_in",
        fallback_brand=fallback_brand,
        require_laptop=(category_slug == "laptops-workstations"),
        min_price_inr=min_price_inr,
        category_slug=category_slug,
    )


async def _call_serpapi_shopping(
    query: str,
    *,
    category_slug: str,
    fallback_brand: str | None,
    min_price_inr: Decimal,
    api_key: str,
) -> list[DiscoveredCandidatePayload]:
    client = SafeHttpClient(
        provider_key="serpapi_shopping_in",
        allowed_hosts=("serpapi.com",),
        read_timeout=12.0,
        max_bytes=1_572_864,
        max_retries=0,
        secrets_to_scrub=[api_key],
    )
    resp = await client.request(
        "GET",
        "https://serpapi.com/search.json",
        params={
            "engine": "google_shopping",
            "q": query,
            "gl": "in",
            "hl": "en",
            "google_domain": "google.co.in",
            "num": "15",
            "api_key": api_key,
        },
        headers={"User-Agent": settings.discovery_bot_user_agent},
        allowed_content_types=("application/json",),
        allow_404=True,
    )
    if resp.status_code != 200:
        return []
    payload = json.loads(resp.body.decode("utf-8", errors="replace"))
    return _parse_india_shopping_items(
        payload.get("shopping_results") or [],
        source_key="serpapi_shopping_in",
        fallback_brand=fallback_brand,
        require_laptop=(category_slug == "laptops-workstations"),
        min_price_inr=min_price_inr,
        category_slug=category_slug,
    )


async def _call_exa_search(
    query: str,
    *,
    category_slug: str,
    fallback_brand: str | None,
    min_price_inr: Decimal,
    api_key: str,
) -> list[DiscoveredCandidatePayload]:
    client = SafeHttpClient(
        provider_key="exa_search_api",
        allowed_hosts=("api.exa.ai",),
        read_timeout=12.0,
        max_bytes=1_572_864,
        max_retries=0,
        secrets_to_scrub=[api_key],
    )
    resp = await client.request(
        "POST",
        "https://api.exa.ai/search",
        json_body={
            "query": f"{query} specifications price India",
            "numResults": 5,
            "includeDomains": list(TAVILY_TRUSTED_INDIA_DOMAINS),
            "excludeDomains": _EXCLUDED_DOMAINS,
            "contents": {"text": {"maxCharacters": 2000}},
        },
        headers={"x-api-key": api_key, "User-Agent": settings.discovery_bot_user_agent},
        allowed_content_types=("application/json",),
        allow_404=True,
    )
    if resp.status_code != 200:
        return []
    payload = json.loads(resp.body.decode("utf-8", errors="replace"))
    cands = ExaOfficialSearchAdapter.parse_exa_results(
        payload,
        fallback_brand=fallback_brand,
        require_laptop=(category_slug == "laptops-workstations"),
        min_price_inr=min_price_inr,
        category_slug=category_slug,
    )
    # Enrich non-laptop general specs from returned text excerpt
    if category_slug != "laptops-workstations":
        enriched: list[DiscoveredCandidatePayload] = []
        raw_rows = {str(r.get("url") or ""): str(r.get("text") or "") for r in (payload.get("results") or []) if isinstance(r, dict)}
        for c in cands:
            extra = _extract_general_specs(f"{c.title} {raw_rows.get(c.source_url, '')}", category_slug)
            if extra:
                merged_specs = {**extra, **c.specifications}
                c = DiscoveredCandidatePayload(
                    **{**c.__dict__, "specifications": merged_specs}  # type: ignore[arg-type]
                )
            enriched.append(c)
        return enriched
    return cands


async def _call_tavily_search(
    query: str,
    *,
    category_slug: str,
    fallback_brand: str | None,
    min_price_inr: Decimal,
    api_key: str,
) -> list[DiscoveredCandidatePayload]:
    client = SafeHttpClient(
        provider_key="tavily_search_api",
        allowed_hosts=("api.tavily.com",),
        read_timeout=10.0,
        max_bytes=1_048_576,
        max_retries=0,
        secrets_to_scrub=[api_key],
    )
    resp = await client.request(
        "POST",
        "https://api.tavily.com/search",
        json_body={
            "api_key": api_key,
            "query": f"{query} specifications price India INR",
            "search_depth": "basic",
            "max_results": 5,
            "include_answer": False,
            "include_raw_content": False,
            "include_domains": list(TAVILY_TRUSTED_INDIA_DOMAINS),
            "exclude_domains": _EXCLUDED_DOMAINS,
        },
        headers={"User-Agent": settings.discovery_bot_user_agent},
        allowed_content_types=("application/json",),
        allow_404=True,
    )
    if resp.status_code != 200:
        return []
    payload = json.loads(resp.body.decode("utf-8", errors="replace"))
    if category_slug == "laptops-workstations":
        return TavilyOfficialSearchAdapter.parse_tavily_results(payload, fallback_brand=fallback_brand)
    # Non-laptop Tavily parser restricted to trusted merchants
    out: list[DiscoveredCandidatePayload] = []
    for row in payload.get("results") or []:
        if not isinstance(row, dict):
            continue
        url = str(row.get("url") or "").strip()
        if not url.startswith("https://"):
            continue
        merchant = resolve_trusted_indian_merchant(url=url)
        if merchant is None:
            continue
        title = _strip_html(str(row.get("title") or ""))[:280]
        content = _strip_html(str(row.get("content") or ""))
        if not title:
            continue
        combined = f"{title} {content}"
        specs = _extract_general_specs(combined, category_slug)
        price = _extract_inr_price_from_text(combined, min_price=min_price_inr)
        if not specs and price is None:
            continue
        from app.modules.discovery.open_world.extractors import ExtractedOffer

        offer = (
            ExtractedOffer(
                seller_url=url,
                selling_price=price,
                currency="INR",
                availability="in_stock",
                is_family_level_price=False,
            )
            if price is not None
            else None
        )
        out.append(
            DiscoveredCandidatePayload(
                source_key="tavily_search_api",
                source_url=url,
                title=title,
                brand=fallback_brand,
                category_slug=category_slug,
                region_code="IN",
                specifications=specs,
                evidence_type=merchant["evidence_type"],
                extractor_used="json_api",
                source_type="manufacturer_public" if merchant["source_trust_tier"] == "official_brand_store" else "official_api",
                extraction_confidence=Decimal("0.840"),
                offer=offer,
                seller_name=merchant["seller_name"] if offer else None,
                seller_domain=merchant["seller_domain"] if offer else None,
            )
        )
    return out


async def enrich_catalogue_prices_and_specs(
    db: AsyncSession,
    *,
    categories: list[str] | None = None,
    max_products: int | None = None,
    serpapi_fallback_cap: int = 40,
    include_specs: bool = True,
    include_prices: bool = True,
    concurrency: int = 4,
) -> dict[str, Any]:
    """Enrich active products across PostgreSQL with trusted official/retail INR prices and specs."""
    serper_key = settings.serper_api_key.strip()
    serpapi_key = settings.serpapi_api_key.strip()
    exa_key = settings.exa_api_key.strip()
    tavily_key = settings.tavily_api_key.strip()

    pc = (await db.execute(select(ProviderConfig).limit(1))).scalar_one_or_none()
    if pc is None:
        raise RuntimeError("No ProviderConfig row exists to anchor SellerProductMapping.")

    stmt = (
        select(Product, ProductCategory.slug, Brand.name)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Brand, Brand.id == Product.brand_id)
        .where(Product.is_active.is_(True), Product.deleted_at.is_(None))
        .order_by(ProductCategory.slug.asc(), Product.created_at.desc())
    )
    if categories:
        stmt = stmt.where(ProductCategory.slug.in_(categories))
    prod_rows = (await db.execute(stmt)).all()
    if max_products:
        prod_rows = prod_rows[:max_products]

    prod_ids = [p.id for p, _, _ in prod_rows]
    variants = (
        await db.execute(select(ProductVariant).where(ProductVariant.product_id.in_(prod_ids)))
    ).scalars().all() if prod_ids else []
    vars_by_prod: dict[uuid.UUID, list[ProductVariant]] = {}
    for v in variants:
        vars_by_prod.setdefault(v.product_id, []).append(v)

    var_ids = [v.id for v in variants]
    existing_offers = (
        await db.execute(
            select(Offer, Seller.name, Seller.seller_type, Seller.domain)
            .join(Seller, Seller.id == Offer.seller_id)
            .where(Offer.variant_id.in_(var_ids), Offer.is_active.is_(True), Offer.anomaly_flagged.is_(False))
        )
    ).all() if var_ids else []
    trusted_priced_vids: set[uuid.UUID] = set()
    for off, sname, stype, sdom in existing_offers:
        if is_international_reference_offer(off, sname):
            continue
        t = classify_source_trust(
            url=off.seller_url, seller_name=sname, seller_type=stype, seller_domain=sdom, price_state=off.price_state
        )
        if t["source_trust_tier"] in {"official_brand_store", "trusted_indian_retailer", "community_verified"}:
            trusted_priced_vids.add(off.variant_id)

    spec_rows = (
        await db.execute(select(ProductSpecification).where(ProductSpecification.variant_id.in_(var_ids)))
    ).scalars().all() if var_ids else []
    specs_by_var: dict[uuid.UUID, dict[str, str]] = {}
    for sp in spec_rows:
        specs_by_var.setdefault(sp.variant_id, {})[sp.attr_key.lower()] = (
            sp.value_text or (f"{sp.value_numeric} {sp.unit or ''}".strip())
        )

    stats = EnrichmentStats(
        variants_total=len(variants),
        variants_priced_before=len(trusted_priced_vids),
    )
    sem = asyncio.Semaphore(max(1, concurrency))
    serpapi_used = 0
    serpapi_lock = asyncio.Lock()

    # Phase A: Fetch external API results concurrently (read-only HTTP, no DB writes in tasks!)
    async def _fetch_for_product(
        prod: Product, cat_slug: str, brand_name: str | None
    ) -> tuple[Product, str, str | None, list[DiscoveredCandidatePayload], list[DiscoveredCandidatePayload]]:
        nonlocal serpapi_used
        p_vars = vars_by_prod.get(prod.id) or []
        if not p_vars:
            return prod, cat_slug, brand_name, [], []
        needs_price = include_prices and any(v.id not in trusted_priced_vids for v in p_vars)
        needs_specs = include_specs and any(
            len(specs_by_var.get(v.id, {})) < (10 if cat_slug == "laptops-workstations" else 4)
            or any(k not in specs_by_var.get(v.id, {}) for k in (CRITICAL_SPEC_KEYS if cat_slug == "laptops-workstations" else ()))
            for v in p_vars
        )
        if not needs_price and not needs_specs:
            return prod, cat_slug, brand_name, [], []

        query = _build_price_query(brand_name, prod.title, prod.family_name, cat_slug)
        min_p = _CATEGORY_MIN_PRICE_INR.get(cat_slug, Decimal("100"))
        price_cands: list[DiscoveredCandidatePayload] = []
        spec_cands: list[DiscoveredCandidatePayload] = []

        async with sem:
            if needs_price and serper_key:
                try:
                    stats.api_calls["serper"] += 1
                    raw_s = await _call_serper_shopping(
                        query,
                        category_slug=cat_slug,
                        fallback_brand=brand_name,
                        min_price_inr=min_p,
                        api_key=serper_key,
                    )
                    price_cands.extend(
                        c for c in raw_s
                        if _candidate_matches_product(
                            product_title=prod.title,
                            family_name=prod.family_name,
                            brand_name=brand_name,
                            cand_title=c.title,
                            category_slug=cat_slug,
                        )
                    )
                except SafeHttpError as exc:
                    stats.errors.append(f"serper:{prod.title[:30]}:{exc.code}")
                except Exception as exc:
                    stats.errors.append(f"serper:{prod.title[:30]}:{type(exc).__name__}")

            if (
                needs_price
                and not price_cands
                and serpapi_key
                and cat_slug in {"laptops-workstations", "monitors-displays", "mini-pcs-desktops"}
            ):
                use_serpapi = False
                async with serpapi_lock:
                    if serpapi_used < serpapi_fallback_cap:
                        serpapi_used += 1
                        use_serpapi = True
                if use_serpapi:
                    try:
                        stats.api_calls["serpapi"] += 1
                        raw_sp = await _call_serpapi_shopping(
                            query,
                            category_slug=cat_slug,
                            fallback_brand=brand_name,
                            min_price_inr=min_p,
                            api_key=serpapi_key,
                        )
                        price_cands.extend(
                            c for c in raw_sp
                            if _candidate_matches_product(
                                product_title=prod.title,
                                family_name=prod.family_name,
                                brand_name=brand_name,
                                cand_title=c.title,
                                category_slug=cat_slug,
                            )
                        )
                    except SafeHttpError as exc:
                        stats.errors.append(f"serpapi:{prod.title[:30]}:{exc.code}")
                    except Exception as exc:
                        stats.errors.append(f"serpapi:{prod.title[:30]}:{type(exc).__name__}")

            if (needs_specs or (needs_price and not price_cands)) and exa_key:
                try:
                    stats.api_calls["exa"] += 1
                    raw_ex = await _call_exa_search(
                        query,
                        category_slug=cat_slug,
                        fallback_brand=brand_name,
                        min_price_inr=min_p,
                        api_key=exa_key,
                    )
                    spec_cands.extend(
                        c for c in raw_ex
                        if _candidate_matches_product(
                            product_title=prod.title,
                            family_name=prod.family_name,
                            brand_name=brand_name,
                            cand_title=c.title,
                            category_slug=cat_slug,
                        )
                    )
                except SafeHttpError as exc:
                    stats.errors.append(f"exa:{prod.title[:30]}:{exc.code}")
                except Exception as exc:
                    stats.errors.append(f"exa:{prod.title[:30]}:{type(exc).__name__}")

            if (
                (needs_specs and sum(len(c.specifications) for c in spec_cands) < 2)
                or (needs_price and not price_cands and not any(c.offer for c in spec_cands))
            ) and tavily_key:
                try:
                    stats.api_calls["tavily"] += 1
                    raw_tv = await _call_tavily_search(
                        query,
                        category_slug=cat_slug,
                        fallback_brand=brand_name,
                        min_price_inr=min_p,
                        api_key=tavily_key,
                    )
                    spec_cands.extend(
                        c for c in raw_tv
                        if _candidate_matches_product(
                            product_title=prod.title,
                            family_name=prod.family_name,
                            brand_name=brand_name,
                            cand_title=c.title,
                            category_slug=cat_slug,
                        )
                    )
                except SafeHttpError as exc:
                    stats.errors.append(f"tavily:{prod.title[:30]}:{exc.code}")
                except Exception as exc:
                    stats.errors.append(f"tavily:{prod.title[:30]}:{type(exc).__name__}")

        return prod, cat_slug, brand_name, price_cands, spec_cands

    fetched_batches = await asyncio.gather(
        *(_fetch_for_product(p, cs, bn) for p, cs, bn in prod_rows),
        return_exceptions=False,
    )

    # Phase B: Persist sequentially into AsyncSession (strictly config-safe!)
    now = datetime.now(UTC)
    for idx, (prod, cat_slug, _brand_name, price_cands, spec_cands) in enumerate(fetched_batches, 1):
        stats.products_scanned += 1
        p_vars = vars_by_prod.get(prod.id) or []
        if not p_vars:
            continue

        # Attach trusted INR offers to compatible variants
        all_offer_cands = [c for c in (*price_cands, *spec_cands) if c.offer is not None]
        for cand in all_offer_cands:
            best_var: ProductVariant | None = None
            best_score = 0
            for v in p_vars:
                ok, sc = _is_variant_config_compatible(
                    variant=v,
                    existing_specs=specs_by_var.get(v.id, {}),
                    cand=cand,
                    category_slug=cat_slug,
                )
                if not ok:
                    continue
                # Prefer unpriced variants on ties so coverage spreads cleanly across configs
                tie_boost = 2 if v.id not in trusted_priced_vids else 0
                if sc + tie_boost > best_score:
                    best_score = sc + tie_boost
                    best_var = v
            if best_var is None:
                continue
            try:
                async with db.begin_nested():
                    wrote = await _persist_trusted_offer(db, variant=best_var, pc=pc, cand=cand, now=now)
                if wrote:
                    stats.offers_written += 1
                    trusted_priced_vids.add(best_var.id)
                    m_info = resolve_trusted_indian_merchant(
                        seller_name=cand.seller_name,
                        url=cand.offer.seller_url if cand.offer else cand.source_url,
                    )
                    if m_info:
                        tier = m_info["source_trust_tier"]
                        sn = m_info["seller_name"]
                        stats.offers_by_tier[tier] = stats.offers_by_tier.get(tier, 0) + 1
                        stats.offers_by_seller[sn] = stats.offers_by_seller.get(sn, 0) + 1
            except Exception as exc:
                stats.errors.append(f"persist_offer:{prod.id}:{type(exc).__name__}")

        # Attach verified specifications config-safely (never overwrite existing!)
        for cand in (*spec_cands, *price_cands):
            if not cand.specifications:
                continue
            prov_obj: SourceProvenance | None = None
            for v in p_vars:
                ok, sc = _is_variant_config_compatible(
                    variant=v,
                    existing_specs=specs_by_var.get(v.id, {}),
                    cand=cand,
                    category_slug=cat_slug,
                )
                v_specs = specs_by_var.setdefault(v.id, {})
                is_exact = ok and sc >= 10
                for raw_k, raw_v in cand.specifications.items():
                    k = str(raw_k).lower().strip()[:64]
                    val = sanitize_text(str(raw_v), max_len=240)
                    if not k or not val or k in v_specs:
                        continue
                    if not is_exact and k not in FAMILY_SAFE_ATTRS:
                        continue
                    if prov_obj is None:
                        prov_obj = SourceProvenance(
                            id=new_uuid7(),
                            source_type=(
                                "manufacturer_public"
                                if cand.evidence_type == "manufacturer_official"
                                else "official_api"
                            ),
                            provider_name=cand.source_key,
                            external_ref=cand.model_number or cand.sku,
                            source_url=cand.source_url,
                            fetched_at=now,
                            normalization_version="bulk-enrich-v1",
                            confidence=Decimal("0.900") if is_exact else Decimal("0.720"),
                            http_status=200,
                        )
                        db.add(prov_obj)
                        await db.flush()
                    num_val, unit_val = _parse_numeric_unit(val)
                    stmt_ins = (
                        pg_insert(ProductSpecification)
                        .values(
                            id=new_uuid7(),
                            variant_id=v.id,
                            attr_key=k,
                            value_numeric=num_val,
                            unit=unit_val,
                            value_text=None if num_val is not None and unit_val else val,
                            is_verified=bool(is_exact),
                            has_spec_conflict=False,
                            provenance_id=prov_obj.id,
                        )
                        .on_conflict_do_nothing(constraint="uq_product_specs_variant_key")
                    )
                    ins_res = await db.execute(stmt_ins)
                    v_specs[k] = val
                    if (ins_res.rowcount or 0) > 0:
                        stats.specs_added += 1

        if idx % 20 == 0 or idx == len(fetched_batches):
            await db.commit()
            print(
                f"[enrich] {idx}/{len(fetched_batches)} products | "
                f"priced={len(trusted_priced_vids)}/{stats.variants_total} | "
                f"offers={stats.offers_written} | specs+={stats.specs_added} | "
                f"calls={stats.api_calls}",
                flush=True,
            )

    stats.variants_priced_after = len(trusted_priced_vids)
    return {
        "products_scanned": stats.products_scanned,
        "variants_total": stats.variants_total,
        "variants_priced_before": stats.variants_priced_before,
        "variants_priced_after": stats.variants_priced_after,
        "offers_written": stats.offers_written,
        "specs_added": stats.specs_added,
        "api_calls": stats.api_calls,
        "offers_by_tier": stats.offers_by_tier,
        "offers_by_seller": stats.offers_by_seller,
        "errors_count": len(stats.errors),
        "sample_errors": stats.errors[:10],
    }


_TRUSTED_SITE_FILTER = (
    "(site:amazon.in OR site:flipkart.com OR site:croma.com OR site:reliancedigital.in "
    "OR site:vijaysales.com OR site:apple.com/in OR site:lenovo.com/in OR site:store.lenovo.com "
    "OR site:asus.com/in OR site:in.store.asus.com OR site:dell.com/en-in OR site:hp.com/in-en "
    "OR site:store.acer.com OR site:samsung.com/in OR site:lg.com/in)"
)


async def _call_serper_web_search(
    query: str,
    *,
    category_slug: str,
    fallback_brand: str | None,
    min_price_inr: Decimal,
    api_key: str,
) -> list[DiscoveredCandidatePayload]:
    """Query Serper organic search restricted strictly to Official Brands & 5 Trusted Indian Retailers."""
    from app.modules.discovery.open_world.extractors import ExtractedOffer
    from app.modules.discovery.open_world.live_adapters import (
        _MODEL_CODE_RE,
        _detect_brand,
        _extract_specs_from_text,
        _is_laptop_title,
        _is_non_product_landing_page,
        extract_family_identity,
    )

    client = SafeHttpClient(
        provider_key="serper_shopping_in",
        allowed_hosts=("google.serper.dev",),
        read_timeout=10.0,
        max_bytes=1_048_576,
        max_retries=0,
        secrets_to_scrub=[api_key],
    )
    resp = await client.request(
        "POST",
        "https://google.serper.dev/search",
        json_body={
            "q": f"{query} price India {_TRUSTED_SITE_FILTER}",
            "gl": "in",
            "hl": "en",
            "num": 10,
        },
        headers={"X-API-KEY": api_key, "User-Agent": settings.discovery_bot_user_agent},
        allowed_content_types=("application/json",),
        allow_404=True,
    )
    if resp.status_code != 200:
        return []
    payload = json.loads(resp.body.decode("utf-8", errors="replace"))
    out: list[DiscoveredCandidatePayload] = []
    seen_urls: set[str] = set()
    for row in payload.get("organic") or []:
        if not isinstance(row, dict):
            continue
        url = str(row.get("link") or "").strip()
        if not url.startswith("https://") or url in seen_urls or is_non_product_url(url):
            continue
        merchant = resolve_trusted_indian_merchant(url=url)
        if merchant is None:
            continue
        title = _strip_html(str(row.get("title") or ""))[:280]
        if not title or _is_non_product_landing_page(title):
            continue
        snippet = _strip_html(str(row.get("snippet") or ""))
        combined = f"{title} {snippet}"
        if category_slug == "laptops-workstations" and not _is_laptop_title(combined):
            continue
        if _is_accessory_listing(title, category_slug):
            continue
        price_dec: Decimal | None = None
        if row.get("priceRange"):
            price_dec = _extract_inr_price_from_text(str(row["priceRange"]), min_price=min_price_inr)
        if price_dec is None:
            price_dec = _extract_inr_price_from_text(combined, min_price=min_price_inr)
        if price_dec is not None and category_slug == "laptops-workstations":
            if not is_plausible_laptop_price_inr(price_dec, title=title, specs_text=combined):
                price_dec = None
        specs = _extract_specs_from_text(combined)
        if price_dec is None and len(specs) < 2:
            continue
        brand = _detect_brand(title, fallback_brand)
        fam_slug, fam_name, gen_year = (
            extract_family_identity(title, brand)
            if category_slug == "laptops-workstations"
            else (None, None, None)
        )
        m_code = _MODEL_CODE_RE.search(combined)
        model_number = m_code.group(1).upper() if m_code else None
        is_official = merchant["source_trust_tier"] == "official_brand_store"
        offer = (
            ExtractedOffer(
                seller_url=url,
                selling_price=price_dec,
                currency="INR",
                availability="in_stock",
                is_family_level_price=False,
                raw_price_text=f"₹{price_dec}",
            )
            if price_dec is not None
            else None
        )
        seen_urls.add(url)
        out.append(
            DiscoveredCandidatePayload(
                source_key="serper_shopping_in",
                source_url=url,
                title=title,
                brand=brand,
                category_slug=category_slug,
                model_number=model_number,
                sku=model_number,
                region_code="IN",
                specifications=specs,
                raw_evidence={
                    "merchant": merchant["seller_name"],
                    "family_name": fam_name,
                    "source_trust_tier": merchant["source_trust_tier"],
                },
                evidence_type=merchant["evidence_type"],
                extractor_used="json_api",
                source_type="manufacturer_public" if is_official else "official_api",
                extraction_confidence=Decimal("0.870") if is_official else Decimal("0.820"),
                offer=offer,
                seller_name=merchant["seller_name"] if offer else None,
                seller_domain=merchant["seller_domain"] if offer else None,
                family_slug=fam_slug,
                family_name=fam_name,
                generation_year=gen_year,
                identity_status="verified" if model_number else "uncertain",
            )
        )
    return out


async def enrich_unpriced_laptop_variants(
    db: AsyncSession,
    *,
    serpapi_cap: int = 25,
    concurrency: int = 5,
) -> dict[str, Any]:
    """Deactivate non-product landing pages and aggressively price unpriced laptop variants."""
    serper_key = settings.serper_api_key.strip()
    serpapi_key = settings.serpapi_api_key.strip()
    exa_key = settings.exa_api_key.strip()
    pc = (await db.execute(select(ProviderConfig).limit(1))).scalar_one_or_none()
    if pc is None:
        raise RuntimeError("No ProviderConfig row exists.")

    # 1. Deactivate accidental non-product landing pages cleanly (no DELETE)
    deactivated = 0
    all_laps = (
        await db.execute(
            select(Product)
            .join(ProductCategory, ProductCategory.id == Product.category_id)
            .where(ProductCategory.slug == "laptops-workstations", Product.is_active.is_(True), Product.deleted_at.is_(None))
        )
    ).scalars().all()
    for prod in all_laps:
        if (prod.title or "").strip().lower() in _NON_PRODUCT_DEACTIVATE_TITLES:
            prod.is_active = False
            deactivated += 1
    if deactivated:
        await db.commit()

    # 2. Load active laptop products, variants, specs, and trusted priced set
    prod_rows = (
        await db.execute(
            select(Product, Brand.name)
            .join(ProductCategory, ProductCategory.id == Product.category_id)
            .outerjoin(Brand, Brand.id == Product.brand_id)
            .where(ProductCategory.slug == "laptops-workstations", Product.is_active.is_(True), Product.deleted_at.is_(None))
        )
    ).all()
    prod_ids = [p.id for p, _ in prod_rows]
    variants = (await db.execute(select(ProductVariant).where(ProductVariant.product_id.in_(prod_ids)))).scalars().all()
    vars_by_prod: dict[uuid.UUID, list[ProductVariant]] = {}
    for v in variants:
        vars_by_prod.setdefault(v.product_id, []).append(v)

    var_ids = [v.id for v in variants]
    existing_offers = (
        await db.execute(
            select(Offer, Seller.name, Seller.seller_type, Seller.domain)
            .join(Seller, Seller.id == Offer.seller_id)
            .where(Offer.variant_id.in_(var_ids), Offer.is_active.is_(True), Offer.anomaly_flagged.is_(False))
        )
    ).all()
    trusted_priced_vids: set[uuid.UUID] = set()
    for off, sname, stype, sdom in existing_offers:
        if is_international_reference_offer(off, sname):
            continue
        t = classify_source_trust(
            url=off.seller_url, seller_name=sname, seller_type=stype, seller_domain=sdom, price_state=off.price_state
        )
        if t["source_trust_tier"] in {"official_brand_store", "trusted_indian_retailer", "community_verified"}:
            trusted_priced_vids.add(off.variant_id)

    spec_rows = (
        await db.execute(select(ProductSpecification).where(ProductSpecification.variant_id.in_(var_ids)))
    ).scalars().all()
    specs_by_var: dict[uuid.UUID, dict[str, str]] = {}
    for sp in spec_rows:
        specs_by_var.setdefault(sp.variant_id, {})[sp.attr_key.lower()] = (
            sp.value_text or (f"{sp.value_numeric} {sp.unit or ''}".strip())
        )

    before_priced = len(trusted_priced_vids)
    # Build targeted jobs: deduplicate by (prod.id, query_text) so we don't repeat identical queries
    jobs: list[tuple[Product, str | None, str, list[ProductVariant]]] = []
    for prod, bname in prod_rows:
        p_vars = [v for v in (vars_by_prod.get(prod.id) or []) if v.id not in trusted_priced_vids]
        if not p_vars:
            continue
        # Prioritize completely unpriced products first, plus distinct GPU/SKU configs
        has_any_priced = any(v.id in trusted_priced_vids for v in (vars_by_prod.get(prod.id) or []))
        seen_q: set[str] = set()
        if not has_any_priced:
            q_main = _build_price_query(bname, prod.title, prod.family_name, "laptops-workstations")
            seen_q.add(q_main.lower())
            jobs.append((prod, bname, q_main, p_vars))
        for v in p_vars:
            vq = _build_variant_query(bname, prod.family_name, prod.title, v, specs_by_var.get(v.id, {}))
            if vq.lower() not in seen_q:
                seen_q.add(vq.lower())
                jobs.append((prod, bname, vq, [v]))
            if len(seen_q) >= 4:
                break

    sem = asyncio.Semaphore(max(1, concurrency))
    calls = {"serper_web": 0, "serper_shop": 0, "serpapi": 0, "exa": 0}
    serpapi_used = 0
    serpapi_lock = asyncio.Lock()
    offers_written = 0
    specs_added = 0
    errors: list[str] = []

    async def _run_job(
        prod: Product, bname: str | None, q: str, target_vars: list[ProductVariant]
    ) -> tuple[Product, list[ProductVariant], list[DiscoveredCandidatePayload]]:
        nonlocal serpapi_used
        found: list[DiscoveredCandidatePayload] = []
        async with sem:
            if serper_key:
                try:
                    calls["serper_web"] += 1
                    raw_w = await _call_serper_web_search(
                        q, category_slug="laptops-workstations", fallback_brand=bname, min_price_inr=Decimal("20000"), api_key=serper_key
                    )
                    found.extend(
                        c for c in raw_w
                        if _candidate_matches_product(
                            product_title=prod.title, family_name=prod.family_name, brand_name=bname,
                            cand_title=c.title, category_slug="laptops-workstations",
                        )
                    )
                except Exception as exc:
                    errors.append(f"serper_web:{type(exc).__name__}")
                if not any(c.offer is not None for c in found):
                    try:
                        calls["serper_shop"] += 1
                        raw_s = await _call_serper_shopping(
                            q, category_slug="laptops-workstations", fallback_brand=bname, min_price_inr=Decimal("20000"), api_key=serper_key
                        )
                        found.extend(
                            c for c in raw_s
                            if _candidate_matches_product(
                                product_title=prod.title, family_name=prod.family_name, brand_name=bname,
                                cand_title=c.title, category_slug="laptops-workstations",
                            )
                        )
                    except Exception as exc:
                        errors.append(f"serper_shop:{type(exc).__name__}")

            if not any(c.offer is not None for c in found) and exa_key:
                try:
                    calls["exa"] += 1
                    raw_e = await _call_exa_search(
                        q, category_slug="laptops-workstations", fallback_brand=bname, min_price_inr=Decimal("20000"), api_key=exa_key
                    )
                    found.extend(
                        c for c in raw_e
                        if _candidate_matches_product(
                            product_title=prod.title, family_name=prod.family_name, brand_name=bname,
                            cand_title=c.title, category_slug="laptops-workstations",
                        )
                    )
                except Exception as exc:
                    errors.append(f"exa:{type(exc).__name__}")

            if not any(c.offer is not None for c in found) and serpapi_key:
                use_sp = False
                async with serpapi_lock:
                    if serpapi_used < serpapi_cap:
                        serpapi_used += 1
                        use_sp = True
                if use_sp:
                    try:
                        calls["serpapi"] += 1
                        raw_sp = await _call_serpapi_shopping(
                            q, category_slug="laptops-workstations", fallback_brand=bname, min_price_inr=Decimal("20000"), api_key=serpapi_key
                        )
                        found.extend(
                            c for c in raw_sp
                            if _candidate_matches_product(
                                product_title=prod.title, family_name=prod.family_name, brand_name=bname,
                                cand_title=c.title, category_slug="laptops-workstations",
                            )
                        )
                    except Exception as exc:
                        errors.append(f"serpapi:{type(exc).__name__}")

        return prod, target_vars, found

    results = await asyncio.gather(*(_run_job(p, bn, q, tvs) for p, bn, q, tvs in jobs))
    now = datetime.now(UTC)
    for idx, (prod, target_vars, cands) in enumerate(results, 1):
        for cand in cands:
            if cand.offer is not None:
                best_var: ProductVariant | None = None
                best_score = 0
                for v in target_vars:
                    ok, sc = _is_variant_config_compatible(
                        variant=v, existing_specs=specs_by_var.get(v.id, {}),
                        cand=cand, category_slug="laptops-workstations",
                    )
                    if not ok:
                        continue
                    boost = 2 if v.id not in trusted_priced_vids else 0
                    if sc + boost > best_score:
                        best_score = sc + boost
                        best_var = v
                if best_var is not None:
                    try:
                        async with db.begin_nested():
                            if await _persist_trusted_offer(db, variant=best_var, pc=pc, cand=cand, now=now):
                                offers_written += 1
                                trusted_priced_vids.add(best_var.id)
                    except Exception as exc:
                        errors.append(f"persist:{prod.id}:{type(exc).__name__}")
            if cand.specifications:
                prov_obj: SourceProvenance | None = None
                for v in target_vars:
                    ok, sc = _is_variant_config_compatible(
                        variant=v, existing_specs=specs_by_var.get(v.id, {}),
                        cand=cand, category_slug="laptops-workstations",
                    )
                    is_exact = ok and sc >= 10
                    v_specs = specs_by_var.setdefault(v.id, {})
                    for raw_k, raw_v in cand.specifications.items():
                        k = str(raw_k).lower().strip()[:64]
                        val = sanitize_text(str(raw_v), max_len=240)
                        if not k or not val or k in v_specs or (not is_exact and k not in FAMILY_SAFE_ATTRS):
                            continue
                        if prov_obj is None:
                            prov_obj = SourceProvenance(
                                id=new_uuid7(),
                                source_type="manufacturer_public" if cand.evidence_type == "manufacturer_official" else "official_api",
                                provider_name=cand.source_key,
                                external_ref=cand.model_number or cand.sku,
                                source_url=cand.source_url,
                                fetched_at=now,
                                normalization_version="unpriced-close-v1",
                                confidence=Decimal("0.900") if is_exact else Decimal("0.720"),
                                http_status=200,
                            )
                            db.add(prov_obj)
                            await db.flush()
                        num_val, unit_val = _parse_numeric_unit(val)
                        ins = await db.execute(
                            pg_insert(ProductSpecification)
                            .values(
                                id=new_uuid7(),
                                variant_id=v.id,
                                attr_key=k,
                                value_numeric=num_val,
                                unit=unit_val,
                                value_text=None if num_val is not None and unit_val else val,
                                is_verified=bool(is_exact),
                                has_spec_conflict=False,
                                provenance_id=prov_obj.id,
                            )
                            .on_conflict_do_nothing(constraint="uq_product_specs_variant_key")
                        )
                        v_specs[k] = val
                        if (ins.rowcount or 0) > 0:
                            specs_added += 1
        if idx % 20 == 0 or idx == len(results):
            await db.commit()
            print(
                f"[unpriced-laptops] {idx}/{len(results)} jobs | priced={len(trusted_priced_vids)}/{len(variants)} | "
                f"offers={offers_written} | specs+={specs_added} | calls={calls}",
                flush=True,
            )

    return {
        "deactivated_landing_pages": deactivated,
        "jobs_executed": len(jobs),
        "variants_total": len(variants),
        "variants_priced_before": before_priced,
        "variants_priced_after": len(trusted_priced_vids),
        "offers_written": offers_written,
        "specs_added": specs_added,
        "api_calls": calls,
        "errors_count": len(errors),
        "sample_errors": errors[:10],
    }


_NEW_INDIA_LAPTOP_QUERIES: tuple[tuple[str, str], ...] = (
    ("Apple", "Apple MacBook Air 13 M4 laptop"),
    ("Apple", "Apple MacBook Air 15 M4 laptop"),
    ("Apple", "Apple MacBook Pro 14 M4 Pro laptop"),
    ("Lenovo", "Lenovo ThinkPad E14 Gen 6 laptop"),
    ("Lenovo", "Lenovo IdeaPad Slim 5 OLED Ultra 5 laptop"),
    ("Lenovo", "Lenovo Yoga Slim 7i Aura Edition laptop"),
    ("Lenovo", "Lenovo Legion 5i RTX 4060 laptop"),
    ("ASUS", "ASUS Zenbook S 14 OLED Ultra 7 laptop"),
    ("ASUS", "ASUS Vivobook S 14 OLED laptop"),
    ("ASUS", "ASUS ROG Zephyrus G14 RTX 4060 laptop"),
    ("ASUS", "ASUS TUF Gaming A15 RTX 4060 laptop"),
    ("HP", "HP OmniBook X 14 Snapdragon laptop"),
    ("HP", "HP Pavilion Plus 14 OLED laptop"),
    ("HP", "HP Omen Transcend 14 OLED laptop"),
    ("Dell", "Dell Inspiron 14 Plus Ultra 7 laptop"),
    ("Dell", "Dell XPS 13 OLED Ultra 7 laptop"),
    ("Acer", "Acer Swift Go 14 OLED Ultra 5 laptop"),
    ("Acer", "Acer Nitro V 16 RTX 4050 laptop"),
    ("Acer", "Acer Predator Helios Neo 16 RTX 4060 laptop"),
    ("Samsung", "Samsung Galaxy Book5 Pro 14 AMOLED laptop"),
    ("Samsung", "Samsung Galaxy Book4 360 AMOLED laptop"),
    ("LG", "LG Gram 14 2025 Core Ultra laptop"),
    ("MSI", "MSI Prestige 14 AI Studio laptop"),
    ("Microsoft", "Microsoft Surface Laptop 7 Snapdragon X laptop"),
)


_DELL_HP_ACER_LAPTOP_QUERIES: tuple[tuple[str, str], ...] = (
    # Dell (12)
    ("Dell", "Dell XPS 13 9340 Intel Core Ultra laptop India"),
    ("Dell", "Dell XPS 13 9345 Snapdragon X Elite laptop India"),
    ("Dell", "Dell XPS 14 9440 OLED laptop India"),
    ("Dell", "Dell XPS 16 9640 RTX laptop India"),
    ("Dell", "Dell Inspiron 14 Plus 7440 Intel Core Ultra laptop India"),
    ("Dell", "Dell Inspiron 14 5440 Intel Core laptop India"),
    ("Dell", "Dell Inspiron 15 3530 laptop India"),
    ("Dell", "Dell Inspiron 16 5640 laptop India"),
    ("Dell", "Dell Latitude 5450 Intel Core Ultra laptop India"),
    ("Dell", "Dell Latitude 7450 laptop India"),
    ("Dell", "Dell Vostro 15 3530 laptop India"),
    ("Dell", "Dell G15 5530 RTX 4060 gaming laptop India"),
    # HP (10)
    ("HP", "HP OmniBook Ultra Flip 14 OLED laptop India"),
    ("HP", "HP OmniBook X 14 AI laptop India"),
    ("HP", "HP Spectre x360 14 OLED Intel Core Ultra laptop India"),
    ("HP", "HP Envy x360 14 OLED laptop India"),
    ("HP", "HP Pavilion Plus 14 OLED laptop India"),
    ("HP", "HP Pavilion Aero 13 Ryzen 7 laptop India"),
    ("HP", "HP EliteBook 840 G11 laptop India"),
    ("HP", "HP ProBook 450 G10 laptop India"),
    ("HP", "HP Victus 16 RTX 4060 gaming laptop India"),
    ("HP", "HP Omen Transcend 14 OLED RTX 4060 laptop India"),
    # Acer (8)
    ("Acer", "Acer Swift 14 AI OLED laptop India"),
    ("Acer", "Acer Swift Go 14 OLED Intel Core Ultra laptop India"),
    ("Acer", "Acer Swift X 14 OLED RTX 4060 laptop India"),
    ("Acer", "Acer Aspire 5 15 Intel Core laptop India"),
    ("Acer", "Acer Aspire Lite 15 Ryzen 5 laptop India"),
    ("Acer", "Acer TravelMate P4 14 laptop India"),
    ("Acer", "Acer Nitro V 16 Ryzen 7 RTX 4060 laptop India"),
    ("Acer", "Acer Predator Helios Neo 16 RTX 4070 laptop India"),
)


async def discover_and_add_new_laptops(
    db: AsyncSession,
    *,
    queries: tuple[tuple[str, str], ...] | None = None,
    concurrency: int = 4,
    max_per_query: int = 3,
    min_specs: int = 3,
) -> dict[str, Any]:
    """Discover and integrate verified 2024-2026 Indian-market laptops with live trusted INR prices."""
    from app.modules.discovery.open_world.identity_and_evidence import resolve_and_verify_candidate
    from app.modules.discovery.open_world.integrator import integrate_candidate
    from app.modules.discovery.open_world.models import DiscoveryJob, DiscoverySource
    from app.modules.discovery.open_world.source_registry import seed_discovery_sources

    active_queries = queries or _NEW_INDIA_LAPTOP_QUERIES
    await seed_discovery_sources(db)
    serper_key = settings.serper_api_key.strip()
    exa_key = settings.exa_api_key.strip()
    if not serper_key and not exa_key:
        raise RuntimeError("SERPER_API_KEY or EXA_API_KEY required to discover new laptops.")

    sources_by_key = {
        s.source_key: s for s in (await db.execute(select(DiscoverySource))).scalars().all()
    }
    now = datetime.now(UTC)
    job = DiscoveryJob(
        id=new_uuid7(),
        raw_query="curated 2024-2026 India laptop catalogue expansion",
        normalized_query="curated 2024-2026 india laptop catalogue expansion",
        query_hash=hashlib.sha256(f"add_laptops:{now.isoformat()}".encode()).hexdigest(),
        parsed_intent_json={"category_slug": "laptops-workstations", "market": "IN"},
        category_slug="laptops-workstations",
        market="IN",
        status="running",
        started_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(job)
    await db.flush()

    sem = asyncio.Semaphore(max(1, concurrency))

    async def _fetch(brand: str, q: str) -> list[DiscoveredCandidatePayload]:
        out: list[DiscoveredCandidatePayload] = []
        async with sem:
            if serper_key:
                with contextlib.suppress(Exception):
                    out.extend(
                        await _call_serper_web_search(
                            q,
                            category_slug="laptops-workstations",
                            fallback_brand=brand,
                            min_price_inr=Decimal("30000"),
                            api_key=serper_key,
                        )
                    )
                with contextlib.suppress(Exception):
                    out.extend(
                        await _call_serper_shopping(
                            q,
                            category_slug="laptops-workstations",
                            fallback_brand=brand,
                            min_price_inr=Decimal("30000"),
                            api_key=serper_key,
                        )
                    )
            if exa_key and len([c for c in out if c.offer and len(c.specifications) >= min_specs]) < 2:
                with contextlib.suppress(Exception):
                    out.extend(
                        await _call_exa_search(
                            q,
                            category_slug="laptops-workstations",
                            fallback_brand=brand,
                            min_price_inr=Decimal("30000"),
                            api_key=exa_key,
                        )
                    )
        # Keep only clean, priced candidates with verified specs, plausible price, and non-accessory titles
        clean = [
            c for c in out
            if c.offer is not None
            and len(c.specifications) >= min_specs
            and not _is_accessory_listing(c.title, "laptops-workstations")
            and not is_non_product_url(c.offer.seller_url)
            and is_plausible_laptop_price_inr(c.offer.selling_price, title=c.title)
        ]
        # Prefer Official Brand Store first, then image presence, then richest spec count
        clean.sort(
            key=lambda c: (
                0 if c.evidence_type == "manufacturer_official" else 1,
                0 if (c.image_url or "").startswith("https://") else 1,
                -len(c.specifications),
            )
        )
        return clean[:max_per_query]

    batches = await asyncio.gather(*(_fetch(b, q) for b, q in active_queries))
    seen_urls: set[str] = set()
    created_products = 0
    created_variants = 0
    duplicates = 0
    quarantined = 0
    offers_enriched = 0
    added_examples: list[dict[str, Any]] = []

    for batch in batches:
        for cand in batch:
            if cand.source_url in seen_urls:
                continue
            seen_urls.add(cand.source_url)
            src = sources_by_key.get(cand.source_key) or sources_by_key.get("serper_shopping_in")
            if src is None:
                continue
            res = resolve_and_verify_candidate(cand)
            if res.lifecycle_state != "verified":
                quarantined += 1
                continue
            try:
                async with db.begin_nested():
                    outcome = await integrate_candidate(
                        db,
                        job_id=job.id,
                        source=src,
                        payload=cand,
                        resolution=res,
                        discovery_query=cand.title,
                    )
                if outcome.created_new_product:
                    created_products += 1
                if outcome.created_new_variant:
                    created_variants += 1
                    added_examples.append(
                        {
                            "brand": cand.brand,
                            "title": cand.title[:90],
                            "model": cand.model_number,
                            "price_inr": str(cand.offer.selling_price) if cand.offer else None,
                            "seller": cand.seller_name,
                            "trust": cand.evidence_type,
                            "specs_count": len(cand.specifications),
                        }
                    )
                elif outcome.lifecycle_state == "duplicate":
                    duplicates += 1
                if outcome.offer_enriched:
                    offers_enriched += 1
            except Exception:
                continue

    job.status = "completed"
    job.canonical_products_created = created_products
    job.canonical_variants_matched = created_variants + duplicates
    job.offers_enriched = offers_enriched
    job.finished_at = datetime.now(UTC)
    await db.commit()

    return {
        "queries_run": len(active_queries),
        "created_products": created_products,
        "created_variants": created_variants,
        "duplicates_matched": duplicates,
        "quarantined": quarantined,
        "offers_enriched": offers_enriched,
        "added_examples": added_examples[:25],
    }


async def cleanse_and_verify_all_prices(
    db: AsyncSession,
    *,
    serpapi_cap: int = 45,
    concurrency: int = 5,
    max_spread_ratio: Decimal = Decimal("1.35"),
) -> dict[str, Any]:
    """Cleanse bad/EMI/refurbished/non-product offers and enforce 2+ source price consensus."""
    serper_key = settings.serper_api_key.strip()
    serpapi_key = settings.serpapi_api_key.strip()
    pc = (await db.execute(select(ProviderConfig).limit(1))).scalar_one_or_none()
    if pc is None:
        raise RuntimeError("No ProviderConfig row exists.")

    prod_rows = (
        await db.execute(
            select(Product, Brand.name)
            .join(ProductCategory, ProductCategory.id == Product.category_id)
            .outerjoin(Brand, Brand.id == Product.brand_id)
            .where(
                ProductCategory.slug == "laptops-workstations",
                Product.is_active.is_(True),
                Product.deleted_at.is_(None),
            )
        )
    ).all()
    prod_map = {p.id: (p, bn) for p, bn in prod_rows}
    prod_ids = list(prod_map.keys())
    variants = (
        await db.execute(select(ProductVariant).where(ProductVariant.product_id.in_(prod_ids)))
    ).scalars().all()
    var_map = {v.id: v for v in variants}
    vars_by_prod: dict[uuid.UUID, list[ProductVariant]] = {}
    for v in variants:
        vars_by_prod.setdefault(v.product_id, []).append(v)

    var_ids = list(var_map.keys())
    spec_rows = (
        await db.execute(select(ProductSpecification).where(ProductSpecification.variant_id.in_(var_ids)))
    ).scalars().all()
    specs_by_var: dict[uuid.UUID, dict[str, str]] = {}
    for sp in spec_rows:
        specs_by_var.setdefault(sp.variant_id, {})[sp.attr_key.lower()] = (
            sp.value_text or f"{sp.value_numeric} {sp.unit or ''}".strip()
        )

    # Pass 1: Non-destructively quarantine bad/EMI/non-product/untrusted offers
    active_offers = (
        await db.execute(
            select(Offer, Seller.name, Seller.seller_type, Seller.domain)
            .join(Seller, Seller.id == Offer.seller_id)
            .where(Offer.variant_id.in_(var_ids), Offer.is_active.is_(True))
        )
    ).all()
    cleansed_reasons: dict[str, int] = {}
    valid_by_var: dict[uuid.UUID, list[tuple[Offer, str, str | None, str | None]]] = {}

    def _quarantine(off: Offer, reason: str) -> None:
        off.is_active = False
        off.anomaly_flagged = True
        cleansed_reasons[reason] = cleansed_reasons.get(reason, 0) + 1

    for off, sname, stype, sdom in active_offers:
        if off.price_state == "community_verified":
            continue
        if is_international_reference_offer(off, sname):
            continue
        trust = classify_source_trust(
            url=off.seller_url, seller_name=sname, seller_type=stype, seller_domain=sdom, price_state=off.price_state
        )
        if trust["source_trust_tier"] == "untrusted":
            _quarantine(off, "untrusted_seller")
            continue
        if is_non_product_url(off.seller_url):
            _quarantine(off, "non_product_url")
            continue
        var = var_map[off.variant_id]
        prod, _ = prod_map[var.product_id]
        ctx = f"{prod.title} {var.variant_label} " + " ".join(specs_by_var.get(var.id, {}).values())
        if not is_plausible_laptop_price_inr(off.current_price, title=ctx):
            _quarantine(off, "implausible_hardware_floor")
            continue
        valid_by_var.setdefault(off.variant_id, []).append((off, sname, stype, sdom))

    # Quarantine clear existing outliers immediately on variants that already have >=2 agreeing offers
    for vid, olist in list(valid_by_var.items()):
        if len(olist) >= 2:
            cons, outliers, has_c = find_verified_price_consensus(
                olist, max_spread_ratio=max_spread_ratio, min_sources=2
            )
            if has_c and outliers:
                for out_off, _, _, _ in outliers:
                    _quarantine(out_off, "consensus_outlier_pass1")
                valid_by_var[vid] = cons
    await db.commit()

    # Pass 2: Structured Shopping India verification sweep for variants missing 2+ agreeing sellers
    needs_verify_jobs: list[tuple[Product, str | None, str, list[ProductVariant]]] = []
    for prod, bname in prod_rows:
        p_vars = vars_by_prod.get(prod.id) or []
        unverified_vars = []
        for v in p_vars:
            olist = valid_by_var.get(v.id, [])
            distinct_s = {(it[1] or it[3] or "").lower() for it in olist}
            if len(distinct_s) < 2:
                unverified_vars.append(v)
        if not unverified_vars:
            continue
        q_main = _build_price_query(bname, prod.title, prod.family_name, "laptops-workstations")
        needs_verify_jobs.append((prod, bname, q_main, unverified_vars))

    sem = asyncio.Semaphore(max(1, concurrency))
    calls = {"serper_shop": 0, "serpapi": 0}
    serpapi_used = 0
    serpapi_lock = asyncio.Lock()
    offers_added = 0
    errors: list[str] = []

    async def _fetch_verify(
        prod: Product, bname: str | None, q: str, target_vars: list[ProductVariant]
    ) -> tuple[Product, list[ProductVariant], list[DiscoveredCandidatePayload]]:
        nonlocal serpapi_used
        found: list[DiscoveredCandidatePayload] = []
        async with sem:
            if serper_key:
                try:
                    calls["serper_shop"] += 1
                    raw_s = await _call_serper_shopping(
                        q, category_slug="laptops-workstations", fallback_brand=bname,
                        min_price_inr=Decimal("22000"), api_key=serper_key,
                    )
                    found.extend(
                        c for c in raw_s
                        if _candidate_matches_product(
                            product_title=prod.title, family_name=prod.family_name,
                            brand_name=bname, cand_title=c.title, category_slug="laptops-workstations",
                        )
                    )
                except Exception as exc:
                    errors.append(f"serper:{type(exc).__name__}")
            distinct_found = {(c.seller_name or "").lower() for c in found if c.offer is not None}
            if len(distinct_found) < 2 and serpapi_key:
                use_sp = False
                async with serpapi_lock:
                    if serpapi_used < serpapi_cap:
                        serpapi_used += 1
                        use_sp = True
                if use_sp:
                    try:
                        calls["serpapi"] += 1
                        raw_sp = await _call_serpapi_shopping(
                            q, category_slug="laptops-workstations", fallback_brand=bname,
                            min_price_inr=Decimal("22000"), api_key=serpapi_key,
                        )
                        found.extend(
                            c for c in raw_sp
                            if _candidate_matches_product(
                                product_title=prod.title, family_name=prod.family_name,
                                brand_name=bname, cand_title=c.title, category_slug="laptops-workstations",
                            )
                        )
                    except Exception as exc:
                        errors.append(f"serpapi:{type(exc).__name__}")
        return prod, target_vars, found

    batches = await asyncio.gather(*(_fetch_verify(p, bn, q, tvs) for p, bn, q, tvs in needs_verify_jobs))
    now = datetime.now(UTC)
    for idx, (prod, target_vars, cands) in enumerate(batches, 1):
        # Group candidate offers by distinct seller so one offer per seller can reinforce a variant
        for cand in cands:
            if cand.offer is None:
                continue
            for v in target_vars:
                existing_for_v = valid_by_var.get(v.id, [])
                existing_sellers = {(it[1] or "").lower() for it in existing_for_v}
                if len(existing_sellers) >= 4:
                    continue
                if (cand.seller_name or "").lower() in existing_sellers:
                    continue
                ok, _sc = _is_variant_config_compatible(
                    variant=v, existing_specs=specs_by_var.get(v.id, {}),
                    cand=cand, category_slug="laptops-workstations",
                )
                if not ok:
                    continue
                ctx = f"{prod.title} {v.variant_label} " + " ".join(specs_by_var.get(v.id, {}).values())
                if not is_plausible_laptop_price_inr(cand.offer.selling_price, title=ctx):
                    continue
                try:
                    async with db.begin_nested():
                        if await _persist_trusted_offer(db, variant=v, pc=pc, cand=cand, now=now):
                            offers_added += 1
                            new_off = (
                                await db.execute(
                                    select(Offer, Seller.name, Seller.seller_type, Seller.domain)
                                    .join(Seller, Seller.id == Offer.seller_id)
                                    .where(Offer.variant_id == v.id, Offer.is_active.is_(True))
                                    .order_by(Offer.last_verified_at.desc())
                                    .limit(1)
                                )
                            ).first()
                            if new_off is not None:
                                valid_by_var.setdefault(v.id, []).append(tuple(new_off))  # type: ignore[arg-type]
                except Exception as exc:
                    errors.append(f"persist:{prod.id}:{type(exc).__name__}")
                # Attach each candidate offer to at most 2 compatible variants to preserve precision
                break
        if idx % 20 == 0 or idx == len(batches):
            await db.commit()
            print(
                f"[verify-prices] {idx}/{len(batches)} products | added={offers_added} | calls={calls}",
                flush=True,
            )

    # Pass 3: Re-run consensus across ALL active trusted laptop offers & quarantine outliers
    all_final = (
        await db.execute(
            select(Offer, Seller.name, Seller.seller_type, Seller.domain)
            .join(Seller, Seller.id == Offer.seller_id)
            .where(Offer.variant_id.in_(var_ids), Offer.is_active.is_(True), Offer.anomaly_flagged.is_(False))
        )
    ).all()
    final_by_var: dict[uuid.UUID, list[tuple[Offer, str, str | None, str | None]]] = {}
    for off, sname, stype, sdom in all_final:
        if off.price_state == "community_verified" or is_international_reference_offer(off, sname):
            continue
        t = classify_source_trust(
            url=off.seller_url, seller_name=sname, seller_type=stype, seller_domain=sdom, price_state=off.price_state
        )
        if t["source_trust_tier"] in {"official_brand_store", "trusted_indian_retailer"}:
            final_by_var.setdefault(off.variant_id, []).append((off, sname, stype, sdom))

    verified_2plus = 0
    single_source = 0
    conflicts = 0
    max_spread = Decimal("1.00")
    sample_verified: list[dict[str, Any]] = []

    for vid, olist in final_by_var.items():
        cons, outliers, has_c = find_verified_price_consensus(
            olist, max_spread_ratio=max_spread_ratio, min_sources=2
        )
        distinct_all = sorted({(it[1] or it[3] or "").strip() for it in olist})
        if has_c:
            for out_off, _, _, _ in outliers:
                _quarantine(out_off, "consensus_outlier_pass3")
            verified_2plus += 1
            prices = [it[0].current_price for it in cons]
            spread = (max(prices) / min(prices)).quantize(Decimal("0.01")) if min(prices) > 0 else Decimal("1.00")
            if spread > max_spread:
                max_spread = spread
            if len(sample_verified) < 20:
                v = var_map[vid]
                p, _ = prod_map[v.product_id]
                sample_verified.append(
                    {
                        "title": p.title[:50],
                        "variant": v.variant_label[:40],
                        "min_inr": str(min(prices)),
                        "max_inr": str(max(prices)),
                        "spread": str(spread),
                        "sellers": sorted({(it[1] or "").strip() for it in cons}),
                    }
                )
        elif len(distinct_all) >= 2:
            conflicts += 1
        else:
            single_source += 1

    await db.commit()
    return {
        "cleansed_offers_total": sum(cleansed_reasons.values()),
        "cleansed_by_reason": cleansed_reasons,
        "offers_added_pass2": offers_added,
        "api_calls": calls,
        "variants_total_laptops": len(var_ids),
        "variants_with_2plus_verified_sources": verified_2plus,
        "variants_unverified_single_source": single_source,
        "variants_with_conflicts": conflicts,
        "max_remaining_spread_ratio": str(max_spread),
        "errors_count": len(errors),
        "sample_verified_2plus": sample_verified,
    }


_BLOCKED_IMAGE_HOSTS: tuple[str, ...] = (
    "shutterstock.com",
    "istockphoto.com",
    "alamy.com",
    "dreamstime.com",
    "123rf.com",
    "vecteezy.com",
    "gettyimages.com",
    "pinterest.com",
    "depositphotos.com",
    "vishalperipherals.com",
    "primeabgb.com",
    "mdcomputers.in",
    "vedantcomputers.com",
)

_BLOCKED_IMAGE_PATH_TOKENS: tuple[str, ...] = (
    "logo",
    "favicon",
    "sprite",
    "avatar",
    "icon",
    "banner",
    "placeholder",
    "watermark",
)

_PREFERRED_OFFICIAL_IMAGE_HOSTS: tuple[str, ...] = (
    "i.dell.com",
    "ssl-product-images.www8-hp.com",
    "in-media.apjonlinecdn.com",
    "hp.widen.net",
    "static-ecpa.acer.com",
    "p1-ofp.static.pub",
    "p2-ofp.static.pub",
    "p3-ofp.static.pub",
    "p4-ofp.static.pub",
    "dlcdnwebimgs.asus.com",
    "store.storeimages.cdn-apple.com",
    "asset.msi.com",
    "images.samsung.com",
    "www.lg.com",
    "cdn-dynmedia-1.microsoft.com",
)

_PREFERRED_RETAILER_IMAGE_HOSTS: tuple[str, ...] = (
    "m.media-amazon.com",
    "images-na.ssl-images-amazon.com",
    "rukminim1.flixcart.com",
    "rukminim2.flixcart.com",
    "media-ik.croma.com",
    "www.reliancedigital.in",
    "cdn.jiostore.online",
    "images.vijaysales.com",
)


def _is_valid_product_image_url(
    url: str | None,
    *,
    width: int | None = None,
    height: int | None = None,
) -> bool:
    """Validate an HTTPS product image URL, rejecting stock watermarks, SVGs, icons, and banned sellers."""
    from urllib.parse import urlparse

    if not url:
        return False
    clean = url.strip()
    if not clean.startswith("https://") or len(clean) > 1000:
        return False
    lower = clean.lower()
    if lower.startswith("data:") or any(ext in lower.split("?")[0] for ext in (".svg", ".ico", ".gif")):
        return False
    parsed = urlparse(clean)
    host = (parsed.hostname or "").lower()
    if not host:
        return False
    if any(host == bh or host.endswith(f".{bh}") for bh in _BLOCKED_IMAGE_HOSTS):
        return False
    # Block Vishal Peripherals Shopify CDN store prefix specifically
    if host == "cdn.shopify.com" and "/s/files/1/0864/6144/8507/" in lower:
        return False
    path_lower = (parsed.path or "").lower()
    if any(re.search(rf"(?:^|[/_.-]){tok}(?:[/_.-]|$)", path_lower) for tok in _BLOCKED_IMAGE_PATH_TOKENS):
        return False
    if width is not None and height is not None and width > 0 and height > 0:
        if width < 220 or height < 180:
            return False
        ratio = max(width / height, height / width)
        if ratio > 3.5:
            return False
    return True


def _pick_best_product_image(
    items: list[dict[str, Any]],
    *,
    brand_name: str | None = None,
) -> str | None:
    """Choose the cleanest, highest-trust product image URL from shopping/image search results."""
    from urllib.parse import urlparse

    scored: list[tuple[int, str]] = []
    seen: set[str] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        url = str(it.get("imageUrl") or it.get("image_url") or it.get("thumbnail") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        w = it.get("imageWidth")
        h = it.get("imageHeight")
        w_int = int(w) if isinstance(w, (int, float)) else None
        h_int = int(h) if isinstance(h, (int, float)) else None
        if not _is_valid_product_image_url(url, width=w_int, height=h_int):
            continue
        host = (urlparse(url).hostname or "").lower()
        score = 10
        if any(host == ph or host.endswith(f".{ph}") for ph in _PREFERRED_OFFICIAL_IMAGE_HOSTS):
            score += 50
        elif any(host == ph or host.endswith(f".{ph}") for ph in _PREFERRED_RETAILER_IMAGE_HOSTS):
            score += 35
        if brand_name and brand_name.lower().replace(" ", "") in host.replace(".", "").replace("-", ""):
            score += 12
        if w_int and h_int:
            if 400 <= w_int <= 2200 and 300 <= h_int <= 2200:
                score += 8
            if 0.8 <= (w_int / max(1, h_int)) <= 1.8:
                score += 5
        title_l = str(it.get("title") or "").lower()
        if any(bad in title_l for bad in ("keyboard cover", "screen guard", "bag", "sleeve", "skin", "decal")):
            score -= 25
        scored.append((score, url))
    if not scored:
        return None
    scored.sort(key=lambda t: t[0], reverse=True)
    return scored[0][1]


async def _call_serper_images(query: str, *, api_key: str) -> list[dict[str, Any]]:
    client = SafeHttpClient(
        provider_key="serper_images_in",
        allowed_hosts=("google.serper.dev",),
        read_timeout=10.0,
        max_bytes=1_048_576,
        max_retries=0,
        secrets_to_scrub=[api_key],
    )
    resp = await client.request(
        "POST",
        "https://google.serper.dev/images",
        json_body={"q": query, "gl": "in", "hl": "en", "num": 8},
        headers={"X-API-KEY": api_key, "User-Agent": settings.discovery_bot_user_agent},
        allowed_content_types=("application/json",),
        allow_404=True,
    )
    if resp.status_code != 200:
        return []
    payload = json.loads(resp.body.decode("utf-8", errors="replace"))
    return [r for r in (payload.get("images") or []) if isinstance(r, dict)]


async def _call_serper_shopping_raw(query: str, *, api_key: str) -> list[dict[str, Any]]:
    client = SafeHttpClient(
        provider_key="serper_shopping_in",
        allowed_hosts=("google.serper.dev",),
        read_timeout=10.0,
        max_bytes=1_048_576,
        max_retries=0,
        secrets_to_scrub=[api_key],
    )
    resp = await client.request(
        "POST",
        "https://google.serper.dev/shopping",
        json_body={"q": query, "gl": "in", "hl": "en", "num": 10},
        headers={"X-API-KEY": api_key, "User-Agent": settings.discovery_bot_user_agent},
        allowed_content_types=("application/json",),
        allow_404=True,
    )
    if resp.status_code != 200:
        return []
    payload = json.loads(resp.body.decode("utf-8", errors="replace"))
    return [r for r in (payload.get("shopping") or []) if isinstance(r, dict)]


async def enrich_product_images(
    db: AsyncSession,
    *,
    categories: list[str] | None = None,
    max_products: int | None = None,
    concurrency: int = 5,
) -> dict[str, Any]:
    """Backfill verified HTTPS product images across all active products missing primary_image_url."""
    serper_key = settings.serper_api_key.strip()
    if not serper_key:
        raise RuntimeError("SERPER_API_KEY required to backfill product images.")

    stmt = (
        select(Product, ProductCategory.slug, Brand.name)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Brand, Brand.id == Product.brand_id)
        .where(Product.is_active.is_(True), Product.deleted_at.is_(None))
        .order_by(ProductCategory.slug.asc(), Product.created_at.desc())
    )
    if categories:
        stmt = stmt.where(ProductCategory.slug.in_(categories))
    prod_rows = (await db.execute(stmt)).all()
    if max_products:
        prod_rows = prod_rows[:max_products]

    prod_ids = [p.id for p, _, _ in prod_rows]
    variants = (
        await db.execute(select(ProductVariant).where(ProductVariant.product_id.in_(prod_ids)))
    ).scalars().all() if prod_ids else []
    vars_by_prod: dict[uuid.UUID, list[ProductVariant]] = {}
    for v in variants:
        vars_by_prod.setdefault(v.product_id, []).append(v)

    before_with_img = sum(1 for v in variants if _is_valid_product_image_url(v.primary_image_url))

    # Pass 1: Propagate valid image across sibling variants within the same product
    propagated = 0
    needs_fetch: list[tuple[Product, str, str | None, list[ProductVariant]]] = []
    for prod, cat_slug, bname in prod_rows:
        p_vars = vars_by_prod.get(prod.id) or []
        if not p_vars:
            continue
        existing_good = next(
            (v.primary_image_url for v in p_vars if _is_valid_product_image_url(v.primary_image_url)),
            None,
        )
        missing = [v for v in p_vars if not _is_valid_product_image_url(v.primary_image_url)]
        if existing_good and missing:
            for mv in missing:
                mv.primary_image_url = existing_good
                propagated += 1
        elif missing:
            needs_fetch.append((prod, cat_slug, bname, missing))
    await db.commit()

    sem = asyncio.Semaphore(max(1, concurrency))
    calls = {"serper_shop": 0, "serper_images": 0}
    errors: list[str] = []

    async def _fetch_img(
        prod: Product, cat_slug: str, bname: str | None, missing: list[ProductVariant]
    ) -> tuple[Product, str, list[ProductVariant], str | None, str]:
        q = _build_price_query(bname, prod.title, prod.family_name, cat_slug)
        async with sem:
            try:
                calls["serper_shop"] += 1
                shop_items = await _call_serper_shopping_raw(q, api_key=serper_key)
                matched = [
                    it for it in shop_items
                    if _candidate_matches_product(
                        product_title=prod.title,
                        family_name=prod.family_name,
                        brand_name=bname,
                        cand_title=str(it.get("title") or ""),
                        category_slug=cat_slug,
                    )
                ]
                best = _pick_best_product_image(matched or shop_items[:4], brand_name=bname)
                if best:
                    return prod, cat_slug, missing, best, "shopping"
            except Exception as exc:
                errors.append(f"shop:{type(exc).__name__}")
            try:
                calls["serper_images"] += 1
                img_q = f"{q} official product photo" if cat_slug != "engineering-textbooks" else f"{q} book cover"
                img_items = await _call_serper_images(img_q, api_key=serper_key)
                best = _pick_best_product_image(img_items, brand_name=bname)
                if best:
                    return prod, cat_slug, missing, best, "images"
            except Exception as exc:
                errors.append(f"images:{type(exc).__name__}")
        return prod, cat_slug, missing, None, "none"

    results = await asyncio.gather(*(_fetch_img(p, cs, bn, ms) for p, cs, bn, ms in needs_fetch))
    enriched_shopping = 0
    enriched_images = 0
    for idx, (prod, _cs, missing, img_url, origin) in enumerate(results, 1):
        if img_url:
            for mv in missing:
                mv.primary_image_url = img_url
            if origin == "shopping":
                enriched_shopping += len(missing)
            elif origin == "images":
                enriched_images += len(missing)
        if idx % 20 == 0 or idx == len(results):
            await db.commit()
            print(
                f"[enrich-images] {idx}/{len(results)} products | shop+={enriched_shopping} | "
                f"img+={enriched_images} | calls={calls}",
                flush=True,
            )

    after_with_img = sum(1 for v in variants if (v.primary_image_url or "").startswith("https://"))
    by_category: dict[str, dict[str, int]] = {}
    for prod, cat_slug, _bn in prod_rows:
        p_vars = vars_by_prod.get(prod.id) or []
        entry = by_category.setdefault(cat_slug, {"total": 0, "with_image": 0})
        entry["total"] += len(p_vars)
        entry["with_image"] += sum(1 for v in p_vars if (v.primary_image_url or "").startswith("https://"))

    return {
        "products_needing_fetch": len(needs_fetch),
        "variants_total": len(variants),
        "variants_with_image_before": before_with_img,
        "variants_with_image_after": after_with_img,
        "propagated_from_siblings": propagated,
        "enriched_via_shopping": enriched_shopping,
        "enriched_via_image_search": enriched_images,
        "api_calls": calls,
        "errors_count": len(errors),
        "by_category": by_category,
    }


async def enrich_and_audit_reviews(
    db: AsyncSession,
    *,
    max_products: int = 120,
    concurrency: int = 3,
) -> dict[str, Any]:
    """Re-audit all existing reviews for commercialized signals and collect trusted genuine reviews."""
    from app.modules.reviews.collector import collect_reviews_for_variant, recompute_topic_sentiments
    from app.modules.reviews.models import ProfessionalReview, Review, ReviewAuthenticityAssessment
    from app.modules.reviews.schemas import ReviewAuthenticityAuditRequest
    from app.modules.reviews.service import audit_review_text_ml_or_fallback

    # Pass 1: Re-audit ALL existing Review rows with commercialized + LightGBM detector
    rev_rows = (
        await db.execute(
            select(Review, ReviewAuthenticityAssessment).outerjoin(
                ReviewAuthenticityAssessment,
                ReviewAuthenticityAssessment.review_id == Review.id,
            )
        )
    ).all()
    now = datetime.now(UTC)
    existing_audited = 0
    existing_comm_flagged = 0
    existing_susp_total = 0
    changed_variant_ids: set[uuid.UUID] = set()
    for rev, assess in rev_rows:
        audit = audit_review_text_ml_or_fallback(
            ReviewAuthenticityAuditRequest(
                title=rev.title,
                body=rev.body,
                rating=rev.rating,
                verified_purchase=rev.verified_purchase,
                source_url=rev.source_url,
            )
        )
        existing_audited += 1
        if audit.is_commercialized:
            existing_comm_flagged += 1
        if audit.label == "suspicious":
            existing_susp_total += 1
        if assess is None:
            db.add(
                ReviewAuthenticityAssessment(
                    id=new_uuid7(),
                    review_id=rev.id,
                    label=audit.label,
                    confidence=audit.confidence,
                    shap_drivers=[d.model_dump(mode="json") for d in audit.drivers],
                    model_version=audit.model_version,
                    disclaimer=audit.disclaimer,
                    assessed_at=now,
                )
            )
            changed_variant_ids.add(rev.variant_id)
        else:
            if assess.label != audit.label or assess.model_version != audit.model_version:
                changed_variant_ids.add(rev.variant_id)
            assess.label = audit.label
            assess.confidence = audit.confidence
            assess.shap_drivers = [d.model_dump(mode="json") for d in audit.drivers]
            assess.model_version = audit.model_version
            assess.disclaimer = audit.disclaimer
            assess.assessed_at = now
    await db.commit()

    for cvid in changed_variant_ids:
        v_obj = await db.get(ProductVariant, cvid)
        if v_obj is not None:
            with contextlib.suppress(Exception):
                await recompute_topic_sentiments(db, v_obj)
    await db.commit()

    # Pass 2: Select laptop products prioritized by Dell/HP/Acer first, then missing reviews
    before_vars_with_rev = int(
        (await db.execute(select(func.count(func.distinct(Review.variant_id))))).scalar_one() or 0
    )
    prod_rows = (
        await db.execute(
            select(Product, Brand.name)
            .join(ProductCategory, ProductCategory.id == Product.category_id)
            .outerjoin(Brand, Brand.id == Product.brand_id)
            .where(
                ProductCategory.slug == "laptops-workstations",
                Product.is_active.is_(True),
                Product.deleted_at.is_(None),
            )
        )
    ).all()
    prod_ids = [p.id for p, _ in prod_rows]
    variants = (
        await db.execute(select(ProductVariant).where(ProductVariant.product_id.in_(prod_ids)))
    ).scalars().all() if prod_ids else []
    vars_by_prod: dict[uuid.UUID, list[ProductVariant]] = {}
    for v in variants:
        vars_by_prod.setdefault(v.product_id, []).append(v)

    revs_by_var = set(
        (await db.execute(select(func.distinct(Review.variant_id)))).scalars().all()
    )
    pro_by_prod = set(
        (await db.execute(select(func.distinct(ProfessionalReview.product_id)))).scalars().all()
    )
    priced_vids = set(
        (
            await db.execute(
                select(func.distinct(Offer.variant_id)).where(
                    Offer.is_active.is_(True), Offer.anomaly_flagged.is_(False)
                )
            )
        ).scalars().all()
    )

    priority_brands = {"dell", "hp", "acer"}
    targets: list[tuple[int, Product, ProductVariant]] = []
    for prod, bname in prod_rows:
        p_vars = vars_by_prod.get(prod.id) or []
        if not p_vars:
            continue
        chosen = next((v for v in p_vars if v.id in priced_vids), p_vars[0])
        has_owner = any(v.id in revs_by_var for v in p_vars)
        has_pro = prod.id in pro_by_prod
        if has_owner and has_pro:
            continue
        b_low = (bname or "").strip().lower()
        prio = 0 if b_low in priority_brands and not has_owner else (
            1 if not has_owner else (2 if b_low in priority_brands else 3)
        )
        targets.append((prio, prod, chosen))
    targets.sort(key=lambda t: (t[0], t[1].title))
    targets = targets[:max_products]

    sem = asyncio.Semaphore(max(1, concurrency))
    new_owner = 0
    new_pro = 0
    comm_rejected = 0
    errors: list[str] = []

    async def _collect_one(variant_id: uuid.UUID) -> dict[str, Any]:
        async with sem:
            async with async_session_factory() as task_db:
                try:
                    res = await collect_reviews_for_variant(task_db, variant_id, bypass_lock=True)
                    await task_db.commit()
                    return res
                except Exception as exc:
                    await task_db.rollback()
                    return {"status": "error", "error": type(exc).__name__}

    for start in range(0, len(targets), max(1, concurrency * 3)):
        chunk = targets[start : start + max(1, concurrency * 3)]
        outcomes = await asyncio.gather(*(_collect_one(v.id) for _, _, v in chunk))
        for out in outcomes:
            if out.get("status") == "error":
                errors.append(str(out.get("error") or "unknown"))
            else:
                new_owner += int(out.get("added_reviews") or 0)
                new_pro += int(out.get("added_pro_reviews") or 0)
                comm_rejected += int(out.get("commercialized_rejected") or 0)
        done = min(start + len(chunk), len(targets))
        print(
            f"[enrich-reviews] {done}/{len(targets)} laptops | owner+={new_owner} | "
            f"pro+={new_pro} | comm_rejected={comm_rejected}",
            flush=True,
        )

    after_vars_with_rev = int(
        (await db.execute(select(func.count(func.distinct(Review.variant_id))))).scalar_one() or 0
    )
    total_pro_after = int((await db.execute(select(func.count(ProfessionalReview.id)))).scalar_one() or 0)
    return {
        "existing_reviews_reaudited": existing_audited,
        "existing_commercialized_flagged": existing_comm_flagged,
        "existing_suspicious_total": existing_susp_total,
        "variants_topics_recomputed": len(changed_variant_ids),
        "products_researched": len(targets),
        "new_owner_reviews_added": new_owner,
        "new_pro_reviews_added": new_pro,
        "commercialized_rejected": comm_rejected,
        "variants_with_reviews_before": before_vars_with_rev,
        "variants_with_reviews_after": after_vars_with_rev,
        "total_pro_reviews_after": total_pro_after,
        "errors_count": len(errors),
    }


_GARBAGE_LAPTOP_TITLES: frozenset[str] = frozenset(
    {
        "acer s at best prices",
        "customer s: hp omen",
        "lenovo ideapad s: performance",
    }
)


async def rectify_catalogue_data(db: AsyncSession) -> dict[str, Any]:
    """Deactivate non-product rows, strip 'Buy ' prefixes, quarantine outlier offers, and flush caches."""
    from app.modules.pricing.service import invalidate_variant_pricing_caches

    # 1. Deactivate non-product garbage laptop rows
    deactivated_titles: list[str] = []
    prod_rows = (
        await db.execute(
            select(Product, Brand.name)
            .join(ProductCategory, ProductCategory.id == Product.category_id)
            .outerjoin(Brand, Brand.id == Product.brand_id)
            .where(
                ProductCategory.slug == "laptops-workstations",
                Product.is_active.is_(True),
                Product.deleted_at.is_(None),
            )
        )
    ).all()
    active_laptop_prods: list[Product] = []
    for prod, _bname in prod_rows:
        low_t = (prod.title or "").strip().lower()
        if low_t in _GARBAGE_LAPTOP_TITLES:
            prod.is_active = False
            deactivated_titles.append(prod.title)
            continue
        active_laptop_prods.append(prod)

    # 2. Strip leading "Buy " prefix from active laptop titles & family names (keep slug unchanged!)
    cleaned_titles = 0
    for prod in active_laptop_prods:
        t = (prod.title or "").strip()
        fn = (prod.family_name or "").strip()
        if re.match(r"^buy\s+", t, re.I):
            new_t = re.sub(r"^buy\s+", "", t, flags=re.I).strip()
            new_t = re.sub(r"\bDELL\b", "Dell", new_t)
            prod.title = new_t
            cleaned_titles += 1
        if fn and re.match(r"^buy\s+", fn, re.I):
            new_fn = re.sub(r"^buy\s+", "", fn, flags=re.I).strip()
            new_fn = re.sub(r"\bDELL\b", "Dell", new_fn)
            prod.family_name = new_fn

    await db.commit()

    # 3. Quarantine untrusted, non-product-URL, implausible-floor, and consensus-outlier laptop offers
    prod_ids = [p.id for p in active_laptop_prods]
    prod_map = {p.id: p for p in active_laptop_prods}
    variants = (
        await db.execute(select(ProductVariant).where(ProductVariant.product_id.in_(prod_ids)))
    ).scalars().all() if prod_ids else []
    var_map = {v.id: v for v in variants}
    var_ids = list(var_map.keys())
    specs_by_var: dict[uuid.UUID, list[str]] = {}
    if var_ids:
        for sp in (
            await db.execute(select(ProductSpecification).where(ProductSpecification.variant_id.in_(var_ids)))
        ).scalars().all():
            specs_by_var.setdefault(sp.variant_id, []).append(
                sp.value_text or f"{sp.value_numeric} {sp.unit or ''}".strip()
            )

    active_offers = (
        await db.execute(
            select(Offer, Seller.name, Seller.seller_type, Seller.domain)
            .join(Seller, Seller.id == Offer.seller_id)
            .where(Offer.variant_id.in_(var_ids), Offer.is_active.is_(True), Offer.anomaly_flagged.is_(False))
        )
    ).all() if var_ids else []

    quarantined_by_reason: dict[str, int] = {}
    affected_var_ids: set[uuid.UUID] = set()
    valid_by_var: dict[uuid.UUID, list[tuple[Offer, str, str | None, str | None]]] = {}

    def _quar(off: Offer, reason: str) -> None:
        off.is_active = False
        off.anomaly_flagged = True
        affected_var_ids.add(off.variant_id)
        quarantined_by_reason[reason] = quarantined_by_reason.get(reason, 0) + 1

    for off, sname, stype, sdom in active_offers:
        if off.price_state == "community_verified" or is_international_reference_offer(off, sname):
            continue
        trust = classify_source_trust(
            url=off.seller_url, seller_name=sname, seller_type=stype, seller_domain=sdom, price_state=off.price_state
        )
        if trust["source_trust_tier"] == "untrusted":
            _quar(off, "untrusted_seller")
            continue
        if is_non_product_url(off.seller_url):
            _quar(off, "non_product_url")
            continue
        var = var_map[off.variant_id]
        prod = prod_map[var.product_id]
        ctx = f"{prod.title} {var.variant_label} " + " ".join(specs_by_var.get(var.id, []))
        if not is_plausible_laptop_price_inr(off.current_price, title=ctx):
            _quar(off, "implausible_hardware_floor")
            continue
        valid_by_var.setdefault(off.variant_id, []).append((off, sname, stype, sdom))

    for vid, olist in valid_by_var.items():
        if len(olist) >= 2:
            _cons, outliers, has_c = find_verified_price_consensus(
                olist, max_spread_ratio=Decimal("1.35"), min_sources=2
            )
            if has_c and outliers:
                for out_off, _, _, _ in outliers:
                    _quar(out_off, "consensus_outlier")

    await db.commit()
    if affected_var_ids:
        await invalidate_variant_pricing_caches(affected_var_ids)

    return {
        "deactivated_garbage_products": deactivated_titles,
        "cleaned_buy_prefix_titles": cleaned_titles,
        "quarantined_offers_total": sum(quarantined_by_reason.values()),
        "quarantined_by_reason": quarantined_by_reason,
        "affected_variants_cache_invalidated": len(affected_var_ids),
    }


async def _cli_main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Bulk enrich catalogue with trusted prices & specs")
    parser.add_argument(
        "--mode",
        choices=(
            "all",
            "unpriced-laptops",
            "add-laptops",
            "add-dell-hp-acer",
            "verify-prices",
            "enrich-images",
            "enrich-reviews",
            "rectify-catalogue",
        ),
        default="all",
    )
    parser.add_argument("--categories", type=str, default="", help="Comma-separated category slugs")
    parser.add_argument("--max-products", type=int, default=0)
    parser.add_argument("--serpapi-cap", type=int, default=40)
    parser.add_argument("--concurrency", type=int, default=4)
    args = parser.parse_args(argv)
    cats = [c.strip() for c in args.categories.split(",") if c.strip()] or None
    async with async_session_factory() as db:
        if args.mode == "unpriced-laptops":
            summary = await enrich_unpriced_laptop_variants(
                db, serpapi_cap=args.serpapi_cap, concurrency=args.concurrency
            )
        elif args.mode == "add-laptops":
            summary = await discover_and_add_new_laptops(db, concurrency=args.concurrency)
        elif args.mode == "add-dell-hp-acer":
            summary = await discover_and_add_new_laptops(
                db,
                queries=_DELL_HP_ACER_LAPTOP_QUERIES,
                concurrency=args.concurrency,
                max_per_query=3,
                min_specs=2,
            )
        elif args.mode == "verify-prices":
            summary = await cleanse_and_verify_all_prices(
                db, serpapi_cap=args.serpapi_cap, concurrency=args.concurrency
            )
        elif args.mode == "enrich-images":
            summary = await enrich_product_images(
                db,
                categories=cats,
                max_products=args.max_products or None,
                concurrency=args.concurrency,
            )
        elif args.mode == "enrich-reviews":
            summary = await enrich_and_audit_reviews(
                db,
                max_products=args.max_products or 140,
                concurrency=args.concurrency,
            )
        elif args.mode == "rectify-catalogue":
            summary = await rectify_catalogue_data(db)
        else:
            summary = await enrich_catalogue_prices_and_specs(
                db,
                categories=cats,
                max_products=args.max_products or None,
                serpapi_fallback_cap=args.serpapi_cap,
                concurrency=args.concurrency,
            )
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(_cli_main(sys.argv[1:])))
