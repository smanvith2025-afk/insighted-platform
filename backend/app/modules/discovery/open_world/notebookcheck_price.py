"""Notebookcheck international price parser, provenance classifier & idempotent offer writer.

Single source of truth for distinguishing:
1. Verified Indian retailer offer (live)
2. Cached Indian retailer offer (cached)
3. Converted international reference price (Notebookcheck + Frankfurter FX)
4. Community-verified price
5. Price unavailable
"""

from __future__ import annotations

import hashlib
import html
import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_uuid7
from app.modules.discovery.models import ProductVariant, SellerProductMapping
from app.modules.discovery.open_world.source_trust import classify_source_trust
from app.modules.pricing.fx import FxConversionResult, quantize_inr
from app.modules.pricing.history import record_price_observation_from_offer
from app.modules.pricing.models import Offer, ProviderConfig, Seller
from app.modules.specifications.models import SourceProvenance

NOTEBOOKCHECK_SELLER_NAME = "Notebookcheck International Reference"
NOTEBOOKCHECK_SELLER_DOMAIN = "www.notebookcheck.net"
NB_NORM_EXACT = "nb_intl_ref_v1"
NB_NORM_FAMILY = "nb_intl_fam_v1"

# Ordered longest/most-specific token first so US$ matches before $
_CURRENCY_PATTERNS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (re.compile(r"\b(?:USD|US\$)\b|US\$", re.I), "USD", "US"),
    (re.compile(r"\b(?:CAD|C\$|CA\$)\b|C\$|CA\$", re.I), "CAD", "CA"),
    (re.compile(r"\b(?:AUD|A\$|AU\$)\b|A\$|AU\$", re.I), "AUD", "AU"),
    (re.compile(r"\b(?:SGD|S\$)\b|S\$", re.I), "SGD", "SG"),
    (re.compile(r"\b(?:HKD|HK\$)\b|HK\$", re.I), "HKD", "HK"),
    (re.compile(r"\b(?:NZD|NZ\$)\b|NZ\$", re.I), "NZD", "NZ"),
    (re.compile(r"\b(?:EUR|EURO|EUROS)\b|€", re.I), "EUR", "EU"),
    (re.compile(r"\b(?:GBP|POUNDS?)\b|£", re.I), "GBP", "GB"),
    (re.compile(r"\b(?:INR|RS\.?|RUPEES?)\b|₹", re.I), "INR", "IN"),
    (re.compile(r"\bCHF\b", re.I), "CHF", "CH"),
    (re.compile(r"\b(?:JPY|YEN)\b|¥", re.I), "JPY", "JP"),
    (re.compile(r"\bCNY\b|\bRMB\b", re.I), "CNY", "CN"),
    (re.compile(r"\bPLN\b", re.I), "PLN", "PL"),
    (re.compile(r"\bSEK\b", re.I), "SEK", "SE"),
    (re.compile(r"\bNOK\b", re.I), "NOK", "NO"),
    (re.compile(r"\bDKK\b", re.I), "DKK", "DK"),
    (re.compile(r"\bBRL\b", re.I), "BRL", "BR"),
    (re.compile(r"\bMXN\b", re.I), "MXN", "MX"),
    (re.compile(r"\$", re.I), "USD", "US"),
)

_FAMILY_HINT_RE = re.compile(
    r"\b(?:starting\s+(?:at|from)|from\s+|as\s+low\s+as|base\s+(?:model|price)|rrp\s+from|ab\s+)\b|"
    r"\d\s*(?:-|–|to)\s*\d",
    re.I,
)
_UNAVAILABLE_RE = re.compile(r"\b(?:n/a|tba|tbd|unknown|not\s+available|none|pending)\b", re.I)
_AMOUNT_RE = re.compile(r"(?<!\d)(\d{1,3}(?:[.,\s'\u00a0]\d{3})+(?:[.,]\d{1,2})?|\d+(?:[.,]\d{1,2})?)")


@dataclass(frozen=True)
class ParsedNotebookcheckPrice:
    amount: Decimal
    currency: str
    market_code: str
    is_family_level: bool
    raw_text: str


def _parse_locale_number(num_str: str) -> Decimal | None:
    """Parse international monetary strings ('3,899', '1.899', '1,499.99', '1.499,00', '3899')."""
    s = re.sub(r"[\s'\u00a0]", "", num_str).strip()
    if not s:
        return None
    if "," in s and "." in s:
        # European format (1.899,50) vs US/UK format (1,899.50)
        s = s.replace(".", "").replace(",", ".") if s.rfind(",") > s.rfind(".") else s.replace(",", "")
    elif "," in s:
        parts = s.split(",")
        s = "".join(parts) if len(parts[-1]) == 3 else s.replace(",", ".")
    elif "." in s:
        parts = s.split(".")
        if len(parts[-1]) == 3 and len(parts) >= 2:
            # European thousands separator e.g. 1.899 -> 1899
            s = "".join(parts)
    try:
        val = Decimal(s)
        if not val.is_finite() or val <= Decimal("0") or val > Decimal("10000000"):
            return None
        return val.quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None


def parse_notebookcheck_price(
    price_raw: str | None,
    *,
    fallback_text: str | None = None,
) -> ParsedNotebookcheckPrice | None:
    """Extract a realistic laptop/tech price + ISO currency from Notebookcheck specs HTML."""
    candidates: list[str] = []
    if price_raw:
        clean_raw = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", price_raw))).strip()
        if clean_raw:
            candidates.append(clean_raw)
    if fallback_text:
        clean_fb = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fallback_text))).strip()
        # Only pull sentences containing an explicit currency word/symbol near digits
        for m in re.finditer(
            r"(?:starting\s+at|from|price[d:]?|priced\s+at|retails?\s+for|msrp|rrp)\s*[^.;]{0,38}"
            r"(?:\d[\d.,\s'\u00a0]*(?:Euro|EUR|USD|GBP|CHF|CAD|AUD)|(?:€|\$|£|US\$|₹)\s*\d[\d.,\s'\u00a0]*)",
            clean_fb,
            re.I,
        ):
            candidates.append(m.group(0).strip())

    for text in candidates:
        if _UNAVAILABLE_RE.search(text) and not re.search(r"\d", text):
            continue
        detected_currency: str | None = None
        market_code = "GLOBAL"
        for pat, iso_code, mkt in _CURRENCY_PATTERNS:
            if pat.search(text):
                detected_currency = iso_code
                market_code = mkt
                break
        if not detected_currency:
            continue

        # Sanity bounds per currency to avoid grabbing review scores, weights, or model numbers
        m_num = _AMOUNT_RE.search(text)
        if not m_num:
            continue
        amt = _parse_locale_number(m_num.group(1))
        if amt is None:
            continue
        if detected_currency in {"EUR", "USD", "GBP", "CHF", "CAD", "AUD", "SGD", "NZD"} and (
            amt < Decimal("100") or amt > Decimal("25000")
        ):
            continue
        if detected_currency == "INR" and (amt < Decimal("5000") or amt > Decimal("2000000")):
            continue

        is_fam = bool(_FAMILY_HINT_RE.search(text))
        return ParsedNotebookcheckPrice(
            amount=amt,
            currency=detected_currency,
            market_code=market_code,
            is_family_level=is_fam,
            raw_text=text[:180],
        )
    return None


def is_international_reference_offer(offer: Offer, seller_name: str | None = None) -> bool:
    """Return True if an Offer row represents a converted international reference price."""
    norm = (offer.normalization_version or "").lower()
    if norm.startswith("nb_intl_"):
        return True
    if seller_name and "notebookcheck" in seller_name.lower():
        return True
    if offer.seller_url and "notebookcheck.net" in offer.seller_url.lower():
        return True
    return bool(offer.native_currency and offer.native_currency.strip().upper() != "INR")


def classify_offer_provenance(
    offer: Offer | None,
    seller_name: str | None = None,
    seller_type: str | None = None,
    seller_domain: str | None = None,
) -> dict[str, Any]:
    """Build structured, UI-ready provenance metadata for any offer (or unavailable)."""
    if offer is None:
        return {
            "price_source_kind": "unavailable",
            "price_label": "Price unavailable",
            "source_trust_tier": "unavailable",
            "source_tier_label": "Price unavailable",
            "is_official_brand": False,
            "is_trusted_source": False,
            "is_reference_price": False,
            "is_international_reference": False,
            "is_family_level_price": False,
            "match_level": None,
            "seller_name": None,
            "seller_domain": None,
            "source_url": None,
            "native_price": None,
            "native_currency": None,
            "fx_rate_to_inr": None,
            "fx_source": None,
            "fx_observed_at": None,
            "last_verified_at": None,
            "note": "Verified specifications available; live seller price currently unavailable.",
        }

    is_intl = is_international_reference_offer(offer, seller_name)
    norm = (offer.normalization_version or "").lower()
    is_fam = norm == NB_NORM_FAMILY
    fx_obs_iso = offer.fx_observed_at.isoformat() if offer.fx_observed_at else None
    last_ver_iso = offer.last_verified_at.isoformat() if offer.last_verified_at else None
    native_ccy = offer.native_currency.strip().upper() if offer.native_currency else None

    trust = classify_source_trust(
        url=offer.seller_url,
        seller_name=seller_name,
        seller_type=seller_type,
        seller_domain=seller_domain,
        price_state=offer.price_state,
    )
    resolved_domain = trust["domain"]

    if is_intl:
        kind = "converted_international_reference"
        label = "Converted intl. reference (Notebookcheck)"
        source_trust_tier = "trusted_review_reference"
        source_tier_label = "Trusted Lab Intl. Reference (Notebookcheck)"
        is_official_brand = False
        is_trusted_source = True
        fx_label = offer.fx_source or "FX"
        fx_part = f" at {offer.fx_rate_to_inr} ({fx_label})" if offer.fx_rate_to_inr else ""
        note = (
            f"Converted international reference price from {offer.native_price} {native_ccy}"
            f"{fx_part}. "
            "Not a guaranteed Indian retail selling price."
        )
        if is_fam:
            note += " Family-level starting price — verify exact configuration."
    elif offer.price_state == "community_verified" or trust["source_trust_tier"] == "community_verified":
        kind = "community_verified"
        label = "Community-verified price"
        source_trust_tier = "community_verified"
        source_tier_label = "User / Community Reference"
        is_official_brand = False
        is_trusted_source = False
        note = "User-confirmed or community-reported reference price; not independently live-verified."
    elif trust["source_trust_tier"] == "untrusted":
        kind = "untrusted_retailer"
        label = f"Unverified retailer ({seller_name or 'Unknown'})"
        source_trust_tier = "untrusted"
        source_tier_label = "Unverified / Untrusted Source"
        is_official_brand = False
        is_trusted_source = False
        note = "Excluded from trusted official brand and Indian retailer pricing."
    elif trust["is_official_brand"]:
        kind = "official_brand_indian"
        label = f"Official Brand Store ({seller_name or 'Manufacturer'})"
        source_trust_tier = "official_brand_store"
        source_tier_label = "Official Brand Store"
        is_official_brand = True
        is_trusted_source = True
        note = None
    elif offer.price_state == "live":
        kind = "verified_indian_live"
        label = f"Verified Indian offer ({seller_name or 'Retailer'})"
        source_trust_tier = "trusted_indian_retailer"
        source_tier_label = "Trusted Indian Retailer"
        is_official_brand = False
        is_trusted_source = True
        note = None
    else:
        kind = "cached_indian_retailer"
        label = f"Cached Indian offer ({seller_name or 'Retailer'})"
        source_trust_tier = "trusted_indian_retailer"
        source_tier_label = "Trusted Indian Retailer"
        is_official_brand = False
        is_trusted_source = True
        note = None

    return {
        "price_source_kind": kind,
        "price_label": label,
        "source_trust_tier": source_trust_tier,
        "source_tier_label": source_tier_label,
        "is_official_brand": is_official_brand,
        "is_trusted_source": is_trusted_source,
        "is_reference_price": is_intl,
        "is_international_reference": is_intl,
        "is_family_level_price": is_fam,
        "match_level": "family_level" if is_fam else "exact_configuration",
        "seller_name": seller_name or (NOTEBOOKCHECK_SELLER_NAME if is_intl else None),
        "seller_domain": resolved_domain,
        "source_url": offer.seller_url,
        "native_price": str(offer.native_price) if offer.native_price is not None else None,
        "native_currency": native_ccy,
        "fx_rate_to_inr": str(offer.fx_rate_to_inr) if offer.fx_rate_to_inr is not None else None,
        "fx_source": offer.fx_source,
        "fx_observed_at": fx_obs_iso,
        "last_verified_at": last_ver_iso,
        "note": note,
    }


def select_best_offer_with_provenance(
    offers_with_sellers: list[
        tuple[Offer, str]
        | tuple[Offer, str, str | None]
        | tuple[Offer, str, str | None, str | None]
    ],
    *,
    exclude_international_references: bool = False,
    exclude_untrusted_sellers: bool = False,
) -> tuple[Offer | None, dict[str, Any], dict[str, Any] | None]:
    """Select primary display/budget offer with honest source priority without losing references.

    Priority:
      0. Official Brand Store live Indian offer (lowest INR)
      1. Official Brand Store cached Indian offer (lowest INR)
      2. Trusted Indian Retailer live offer (lowest INR)
      3. Trusted Indian Retailer cached offer (lowest INR)
      4. Trusted Lab International Reference — exact config (lowest INR)
      5. Trusted Lab International Reference — family-level (lowest INR)
      6. Community / User-Confirmed Reference (lowest INR)

    When `exclude_international_references=True`, converted international reference offers
    (e.g. Notebookcheck EUR/USD) are excluded completely so only Official Brand Store,
    Trusted Indian Retailer, or User-Confirmed Indian offers are returned.

    When `exclude_untrusted_sellers=True`, offers classified as `untrusted` (e.g. excluded
    retailers such as Vishal Peripherals) are dropped completely while keeping official brand,
    trusted Indian retailers, and user-confirmed community references.
    """
    if not offers_with_sellers:
        return None, classify_offer_provenance(None), None

    normalized_pairs: list[tuple[Offer, str, str | None, str | None]] = [
        (
            pair[0],
            pair[1],
            pair[2] if len(pair) >= 3 else None,  # type: ignore[misc]
            pair[3] if len(pair) >= 4 else None,  # type: ignore[misc]
        )
        for pair in offers_with_sellers
    ]
    if exclude_international_references:
        normalized_pairs = [
            (off, sname, stype, sdom)
            for off, sname, stype, sdom in normalized_pairs
            if not is_international_reference_offer(off, sname)
        ]
    if exclude_untrusted_sellers:
        normalized_pairs = [
            (off, sname, stype, sdom)
            for off, sname, stype, sdom in normalized_pairs
            if classify_source_trust(
                url=off.seller_url,
                seller_name=sname,
                seller_type=stype,
                seller_domain=sdom,
                price_state=off.price_state,
            )["source_trust_tier"]
            != "untrusted"
        ]
    if not normalized_pairs:
        return None, classify_offer_provenance(None), None

    def _rank(item: tuple[Offer, str, str | None, str | None]) -> tuple[int, Decimal]:
        off, sname, stype, sdom = item
        is_intl = is_international_reference_offer(off, sname)
        is_fam = (off.normalization_version or "").lower() == NB_NORM_FAMILY
        trust = classify_source_trust(
            url=off.seller_url,
            seller_name=sname,
            seller_type=stype,
            seller_domain=sdom,
            price_state=off.price_state,
        )
        if not is_intl and off.price_state != "community_verified" and trust["is_official_brand"]:
            grp = 0 if off.price_state == "live" else 1
        elif not is_intl and trust["source_trust_tier"] == "trusted_indian_retailer":
            grp = 2 if off.price_state == "live" else 3
        elif is_intl and not is_fam:
            grp = 4
        elif is_intl and is_fam:
            grp = 5
        elif off.price_state == "community_verified":
            grp = 6
        else:
            grp = 7
        return (grp, off.current_price)

    ordered = sorted(normalized_pairs, key=_rank)
    best_off, best_seller, best_stype, best_sdom = ordered[0]
    best_prov = classify_offer_provenance(best_off, best_seller, best_stype, best_sdom)

    secondary_ref: dict[str, Any] | None = None
    if not best_prov["is_international_reference"]:
        intl_hit = next(
            ((o, sn, st, sd) for o, sn, st, sd in ordered if is_international_reference_offer(o, sn)),
            None,
        )
        if intl_hit is not None:
            io, isn, ist, isd = intl_hit
            iprov = classify_offer_provenance(io, isn, ist, isd)
            secondary_ref = {
                "price_inr": str(io.current_price),
                "price_state": io.price_state,
                **iprov,
            }

    return best_off, best_prov, secondary_ref


async def ensure_notebookcheck_seller(db: AsyncSession) -> Seller:
    seller = (
        await db.execute(
            select(Seller).where(
                func.lower(Seller.name) == NOTEBOOKCHECK_SELLER_NAME.lower(),
                func.coalesce(func.lower(Seller.domain), "") == NOTEBOOKCHECK_SELLER_DOMAIN,
            )
        )
    ).scalar_one_or_none()
    if seller is not None:
        return seller
    seller = Seller(
        id=new_uuid7(),
        name=NOTEBOOKCHECK_SELLER_NAME,
        seller_type="distributor",
        domain=NOTEBOOKCHECK_SELLER_DOMAIN,
    )
    db.add(seller)
    await db.flush()
    return seller


def _url_hash(url: str) -> str:
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()


async def upsert_notebookcheck_reference_offer(
    db: AsyncSession,
    *,
    variant: ProductVariant,
    source_url: str,
    parsed: ParsedNotebookcheckPrice,
    fx_result: FxConversionResult,
    prov: SourceProvenance,
    is_family_level: bool = False,
    review_published_at: datetime | None = None,
    now: datetime | None = None,
) -> tuple[Offer, str]:
    """Idempotently persist a converted Notebookcheck international reference price.

    Returns (offer, action) where action is 'created' | 'updated' | 'duplicate_skipped'.
    Never touches existing Indian retailer offers. Never double-converts INR.
    """
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    seller = await ensure_notebookcheck_seller(db)
    url_h = _url_hash(source_url)
    norm_ver = NB_NORM_FAMILY if (is_family_level or parsed.is_family_level) else NB_NORM_EXACT
    inr_price = quantize_inr(fx_result.amount_inr, allow_zero=False)
    native_price = quantize_inr(fx_result.native_amount, allow_zero=False)
    native_ccy = fx_result.native_currency.strip().upper()

    match_note = "family-level ref" if norm_ver == NB_NORM_FAMILY else "exact config ref"
    fx_date_str = (
        fx_result.fx_observed_at.strftime("%Y-%m-%d")
        if fx_result.fx_observed_at
        else ref_now.strftime("%Y-%m-%d")
    )
    if native_ccy == "INR":
        note = f"Notebookcheck INR reference ({match_note})"
    else:
        note = (
            f"Converted intl. ref ({native_price} {native_ccy} @ {fx_result.fx_rate_to_inr}, "
            f"{fx_result.fx_source or 'FX'} {fx_date_str}; {match_note})"
        )[:250]

    # Ensure SellerProductMapping exists cleanly without enabling disabled providers
    pc = (await db.execute(select(ProviderConfig).limit(1))).scalar_one_or_none()
    if pc is not None:
        ext_id = f"nb_intl:{variant.sku_fingerprint[:28]}:{url_h[:12]}"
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
            db.add(
                SellerProductMapping(
                    id=new_uuid7(),
                    provider_config_id=pc.id,
                    seller_id=seller.id,
                    external_item_id=ext_id,
                    external_url=source_url,
                    external_url_hash=url_h,
                    canonical_variant_id=variant.id,
                    match_status="exact_match" if norm_ver == NB_NORM_EXACT else "probable_match",
                    match_confidence=Decimal("0.920") if norm_ver == NB_NORM_EXACT else Decimal("0.720"),
                    match_signals={
                        "origin": "notebookcheck_international_reference",
                        "native_currency": native_ccy,
                        "native_price": str(native_price),
                        "match_level": "family_level" if norm_ver == NB_NORM_FAMILY else "exact_configuration",
                    },
                    raw_title=variant.variant_label[:480],
                    raw_identifiers={"model_number": variant.model_number},
                    raw_payload_hash=hashlib.sha256(f"{source_url}|{native_price}|{native_ccy}".encode()).hexdigest(),
                    last_seen_at=ref_now,
                )
            )
            await db.flush()

    obs_ts = review_published_at if review_published_at is not None else ref_now
    if obs_ts.tzinfo is None:
        obs_ts = obs_ts.replace(tzinfo=UTC)
    age_days = (ref_now - obs_ts).days
    freshness = "recent_24h" if age_days <= 1 else ("aging_7d" if age_days <= 7 else "stale_gt_7d")
    expires_at = ref_now + timedelta(days=30)

    existing = (
        await db.execute(
            select(Offer).where(
                Offer.variant_id == variant.id,
                Offer.seller_id == seller.id,
                Offer.offer_url_hash == url_h,
                Offer.item_condition == "new",
            )
        )
    ).scalar_one_or_none()

    if existing is not None:
        unchanged = (
            existing.native_price == native_price
            and (existing.native_currency or "").strip().upper() == native_ccy
            and existing.current_price == inr_price
            and existing.normalization_version == norm_ver
        )
        if unchanged:
            return existing, "duplicate_skipped"
        existing.current_price = inr_price
        existing.currency = "INR"
        existing.native_price = native_price
        existing.native_currency = native_ccy
        existing.fx_rate_to_inr = fx_result.fx_rate_to_inr
        existing.fx_source = fx_result.fx_source
        existing.fx_observed_at = fx_result.fx_observed_at
        existing.freshness_tier = freshness
        existing.last_verified_at = ref_now
        existing.expires_at = expires_at
        existing.delivery_note = note
        existing.normalization_version = norm_ver
        existing.provenance_id = prov.id
        existing.is_active = True
        await db.flush()
        await record_price_observation_from_offer(db, existing)
        return existing, "updated"

    offer = Offer(
        id=new_uuid7(),
        variant_id=variant.id,
        seller_id=seller.id,
        provenance_id=prov.id,
        provider_config_id=pc.id if pc else None,
        offer_url_hash=url_h,
        seller_url=source_url,
        current_price=inr_price,
        mrp=None,
        shipping_charge=None,
        other_charges=Decimal("0.00"),
        currency="INR",
        native_price=native_price,
        native_currency=native_ccy,
        fx_rate_to_inr=fx_result.fx_rate_to_inr,
        fx_source=fx_result.fx_source,
        fx_observed_at=fx_result.fx_observed_at,
        availability="unknown",
        price_state="cached",
        freshness_tier=freshness,
        confirmation_count=0,
        last_verified_at=ref_now,
        item_condition="new",
        tax_included=False,
        tax_status="unknown",
        platform_fee=Decimal("0.00"),
        delivery_note=note,
        expires_at=expires_at,
        is_active=True,
        anomaly_flagged=False,
        provider_offer_ref=f"nb_intl:{url_h[:24]}",
        normalization_version=norm_ver,
    )
    db.add(offer)
    await db.flush()

    await record_price_observation_from_offer(db, offer)
    return offer, "created"
