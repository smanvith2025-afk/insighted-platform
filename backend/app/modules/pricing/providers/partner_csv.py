"""Authorized campus store / partner CSV & JSON feed parser and adapter."""

from __future__ import annotations

import csv
import io
import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.modules.discovery.identity import (
    sanitize_text,
    validate_and_normalize_gtin,
    validate_and_normalize_isbn13,
)
from app.modules.pricing.models import ProviderConfig
from app.modules.pricing.providers.base import (
    BaseProviderAdapter,
    ProviderCapabilities,
    ProviderHealthStatus,
    RawProviderItem,
    RawProviderOffer,
    build_bounded_excerpt,
    build_payload_hash_for_raw,
    safe_external_https_url,
)
from app.modules.pricing.resilience import ProviderResilienceGuard

MAX_PARTNER_FEED_BYTES = 5 * 1024 * 1024  # 5 MB
_REQUIRED_FIELDS = frozenset({"external_item_id", "raw_title"})
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_TEXT_SAFETY_FIELDS = (
    "external_item_id",
    "raw_title",
    "brand_name",
    "seller_name",
    "mpn",
    "model_number",
    "category_slug",
)
_VALID_AVAIL = frozenset({"in_stock", "limited_stock", "out_of_stock", "pre_order", "discontinued", "unknown"})
_VALID_COND = frozenset({"new", "refurbished", "used"})


@dataclass(frozen=True)
class PartnerRowError:
    row_number: int
    field: str
    message: str


@dataclass
class PartnerFeedParseResult:
    items: list[RawProviderItem] = field(default_factory=list)
    errors: list[PartnerRowError] = field(default_factory=list)
    rows_total: int = 0


def _has_formula_prefix(value: str) -> bool:
    """Detect spreadsheet formula prefixes even after leading spaces, tabs, CR, or LF (B-05)."""
    if not value:
        return False
    return value.startswith(_FORMULA_PREFIXES) or value.lstrip().startswith(_FORMULA_PREFIXES)


def _parse_optional_decimal(raw_val: Any) -> Decimal | None:
    if raw_val is None:
        return None
    s = str(raw_val).strip()
    if not s:
        return None
    try:
        dec = Decimal(s)
    except InvalidOperation:
        return None
    return dec if dec >= 0 else None


def parse_partner_feed(
    content: bytes,
    *,
    filename: str,
    default_seller_name: str,
    default_seller_domain: str | None = None,
    provider_key: str = "partner_csv",
) -> PartnerFeedParseResult:
    """Validate and normalize an admin-uploaded CSV or JSON partner feed (zero HTTP calls)."""
    result = PartnerFeedParseResult()
    if len(content) > MAX_PARTNER_FEED_BYTES:
        result.errors.append(
            PartnerRowError(0, "file", f"Feed exceeds maximum size of {MAX_PARTNER_FEED_BYTES} bytes.")
        )
        return result
    if not content:
        result.errors.append(PartnerRowError(0, "file", "Feed file is empty."))
        return result

    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError:
        result.errors.append(PartnerRowError(0, "file", "Feed must be valid UTF-8."))
        return result

    lower_name = filename.lower()
    raw_rows: list[dict[str, Any]] = []
    if lower_name.endswith(".json") or text.lstrip().startswith(("[", "{")):
        try:
            parsed = json.loads(text)
        except json.JSONDecodeError:
            result.errors.append(PartnerRowError(0, "file", "Malformed JSON feed."))
            return result
        if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
            parsed = parsed["items"]
        if not isinstance(parsed, list):
            result.errors.append(PartnerRowError(0, "file", "JSON feed must be a list of objects."))
            return result
        for idx, entry in enumerate(parsed, start=1):
            if not isinstance(entry, dict):
                result.errors.append(PartnerRowError(idx, "row", "Each JSON entry must be an object."))
            else:
                raw_rows.append(entry)
    else:
        reader = csv.DictReader(io.StringIO(text))
        if not reader.fieldnames:
            result.errors.append(PartnerRowError(0, "headers", "CSV file is missing a header row."))
            return result
        norm_headers = {h.strip() for h in reader.fieldnames if h}
        missing = _REQUIRED_FIELDS - norm_headers
        if missing:
            result.errors.append(
                PartnerRowError(0, "headers", f"Missing required CSV columns: {', '.join(sorted(missing))}.")
            )
            return result
        for row in reader:
            raw_rows.append({k.strip(): v for k, v in row.items() if k})

    result.rows_total = len(raw_rows)
    now = datetime.now(UTC)

    for idx, row in enumerate(raw_rows, start=1):
        row_has_err = False
        ext_id_raw = str(row.get("external_item_id") or "").strip()
        title_raw = str(row.get("raw_title") or "").strip()
        if not ext_id_raw:
            result.errors.append(PartnerRowError(idx, "external_item_id", "Required field is empty."))
            row_has_err = True
        if not title_raw:
            result.errors.append(PartnerRowError(idx, "raw_title", "Required field is empty."))
            row_has_err = True

        for fld in _TEXT_SAFETY_FIELDS:
            val = row.get(fld)
            if isinstance(val, str) and _has_formula_prefix(val):
                result.errors.append(PartnerRowError(idx, fld, "Rejected potential CSV formula-injection prefix."))
                row_has_err = True

        ext_url_raw = str(row.get("external_url") or "").strip() or None
        ext_url: str | None = None
        if ext_url_raw is not None:
            ext_url = safe_external_https_url(ext_url_raw)
            if ext_url is None:
                result.errors.append(
                    PartnerRowError(idx, "external_url", "URL must be a valid public https:// link.")
                )
                row_has_err = True

        isbn_raw = str(row.get("isbn") or "").strip() or None
        isbn_norm: str | None = None
        if isbn_raw is not None:
            isbn_norm = validate_and_normalize_isbn13(isbn_raw)
            if isbn_norm is None:
                result.errors.append(PartnerRowError(idx, "isbn", "Invalid ISBN-10/ISBN-13 check digit."))
                row_has_err = True

        gtin_raw = str(row.get("gtin") or "").strip() or None
        gtin_norm: str | None = None
        if gtin_raw is not None:
            gtin_norm = validate_and_normalize_gtin(gtin_raw)
            if gtin_norm is None:
                result.errors.append(PartnerRowError(idx, "gtin", "Invalid GTIN check digit."))
                row_has_err = True

        if row_has_err:
            continue

        selling_price = _parse_optional_decimal(row.get("selling_price"))
        mrp = _parse_optional_decimal(row.get("mrp"))
        shipping = _parse_optional_decimal(row.get("shipping_charge"))
        currency = str(row.get("currency") or "").strip().upper() or None
        avail = str(row.get("availability") or "unknown").strip().lower()
        if avail not in _VALID_AVAIL:
            avail = "unknown"
        cond = str(row.get("item_condition") or "new").strip().lower()
        if cond not in _VALID_COND:
            cond = "new"

        offer: RawProviderOffer | None = None
        if selling_price is not None or avail != "unknown":
            offer = RawProviderOffer(
                selling_price=selling_price,
                currency=currency if selling_price is not None else None,
                mrp=mrp,
                availability=avail,  # type: ignore[arg-type]
                shipping_charge=shipping,
                item_condition=cond,  # type: ignore[arg-type]
                offer_url=ext_url,
                observed_at=now,
            )

        diffs: dict[str, str] = {}
        raw_diffs = row.get("differentiators")
        if isinstance(raw_diffs, dict):
            diffs = {str(k)[:60]: str(v)[:100] for k, v in raw_diffs.items() if v is not None}
        elif isinstance(raw_diffs, str) and raw_diffs.strip():
            try:
                parsed_d = json.loads(raw_diffs)
                if isinstance(parsed_d, dict):
                    diffs = {str(k)[:60]: str(v)[:100] for k, v in parsed_d.items() if v is not None}
            except json.JSONDecodeError:
                result.errors.append(PartnerRowError(idx, "differentiators", "Invalid JSON object."))
                continue

        seller_name = sanitize_text(str(row.get("seller_name") or default_seller_name), max_len=180)
        seller_domain = (
            sanitize_text(str(row.get("seller_domain") or default_seller_domain), max_len=180)
            if (row.get("seller_domain") or default_seller_domain)
            else None
        )
        result.items.append(
            RawProviderItem(
                provider_key=provider_key,
                external_item_id=sanitize_text(ext_id_raw, max_len=160),
                raw_title=sanitize_text(title_raw, max_len=500),
                brand_name=sanitize_text(str(row.get("brand_name")), max_len=160)
                if row.get("brand_name")
                else None,
                category_slug=sanitize_text(str(row.get("category_slug")), max_len=120)
                if row.get("category_slug")
                else None,
                mpn=sanitize_text(str(row.get("mpn")), max_len=120) if row.get("mpn") else None,
                isbn=isbn_norm,
                gtin=gtin_norm,
                model_number=sanitize_text(str(row.get("model_number")), max_len=120)
                if row.get("model_number")
                else None,
                region_code=sanitize_text(str(row.get("region_code") or "IN"), max_len=16),
                differentiators=diffs,
                external_url=ext_url,
                seller_name=seller_name or default_seller_name,
                seller_type="campus_store",
                seller_domain=seller_domain,
                offer=offer,
                raw_payload_hash=build_payload_hash_for_raw(row),
                raw_payload_excerpt=build_bounded_excerpt(row),
                retrieved_at=now,
            )
        )
    return result


class PartnerCSVAdapter(BaseProviderAdapter):
    """Adapter descriptor for admin-uploaded partner CSV/JSON campus feeds."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        resilience: ProviderResilienceGuard | None = None,
    ) -> None:
        super().__init__(config, http_client=None, resilience=resilience)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_live_price=False,
            supports_stock=True,
            supports_shipping_cost=True,
            supports_mpn_lookup=False,
            supports_isbn_lookup=False,
            supports_specs=False,
            supports_images=False,
            supports_pagination=False,
            default_currency="INR",
            source_type="campus_store_feed",
        )

    def credentials_configured(self) -> bool:
        return True

    async def health_check(self, *, probe: bool = False) -> ProviderHealthStatus:
        return await super().health_check(probe=probe)
