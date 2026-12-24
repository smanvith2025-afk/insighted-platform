"""Authorized campus store / partner CSV & JSON feed parser and adapter."""

from __future__ import annotations

import csv
import io
import json
import unicodedata
from collections.abc import Iterator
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
_FORMULA_TRIGGER_CHARS = frozenset({"=", "+", "-", "@"})
_RAW_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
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


def _strip_leading_ignorable(value: str) -> str:
    """Strip leading whitespace, Unicode separators, and Cc/Cf characters."""
    idx = 0
    length = len(value)
    while idx < length:
        ch = value[idx]
        if ch.isspace() or unicodedata.category(ch) in {"Cc", "Cf", "Zs", "Zl", "Zp"}:
            idx += 1
        else:
            break
    return value[idx:]


def _has_formula_prefix(value: str) -> bool:
    """Detect spreadsheet formula prefixes both raw and after full sanitization/NFKC (B-14)."""
    if not value:
        return False
    if value.startswith(_RAW_FORMULA_PREFIXES):
        return True
    raw_eff = unicodedata.normalize("NFKC", _strip_leading_ignorable(value))
    if raw_eff and raw_eff[0] in _FORMULA_TRIGGER_CHARS:
        return True
    san_eff = unicodedata.normalize(
        "NFKC",
        _strip_leading_ignorable(sanitize_text(value, max_len=len(value) + 16)),
    )
    return bool(san_eff and san_eff[0] in _FORMULA_TRIGGER_CHARS)


def _iter_string_values(obj: Any, path: str) -> Iterator[tuple[str, str]]:
    """Recursively yield (field_path, text) for every dict key and string value."""
    if isinstance(obj, str):
        yield (path, obj)
    elif isinstance(obj, dict):
        for k, v in obj.items():
            key_str = str(k)
            sub_path = f"{path}.{key_str}" if path else key_str
            yield (sub_path, key_str)
            yield from _iter_string_values(v, sub_path)
    elif isinstance(obj, list | tuple):
        for i, item in enumerate(obj):
            yield from _iter_string_values(item, f"{path}[{i}]")


def _sanitize_payload_for_storage(obj: Any) -> Any:
    """Recursively sanitize keys and string values before persisting payload excerpts."""
    if isinstance(obj, str):
        return sanitize_text(obj, max_len=1000)
    if isinstance(obj, dict):
        return {sanitize_text(str(k), max_len=120): _sanitize_payload_for_storage(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_sanitize_payload_for_storage(item) for item in obj]
    if isinstance(obj, tuple):
        return [_sanitize_payload_for_storage(item) for item in obj]
    return obj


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
    if _has_formula_prefix(default_seller_name):
        result.errors.append(
            PartnerRowError(0, "seller_name", "Rejected potential CSV formula-injection prefix.")
        )
        return result
    if default_seller_domain and _has_formula_prefix(default_seller_domain):
        result.errors.append(
            PartnerRowError(0, "seller_domain", "Rejected potential CSV formula-injection prefix.")
        )
        return result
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

        for fld_path, text_val in _iter_string_values(row, ""):
            if _has_formula_prefix(text_val):
                result.errors.append(
                    PartnerRowError(idx, fld_path or "row", "Rejected potential CSV formula-injection prefix.")
                )
                row_has_err = True

        diffs: dict[str, str] = {}
        raw_diffs = row.get("differentiators")
        parsed_diffs: dict[str, Any] | None = None
        if isinstance(raw_diffs, dict):
            parsed_diffs = raw_diffs
        elif isinstance(raw_diffs, str) and raw_diffs.strip():
            try:
                candidate_d = json.loads(raw_diffs)
                if not isinstance(candidate_d, dict):
                    result.errors.append(PartnerRowError(idx, "differentiators", "Invalid JSON object."))
                    row_has_err = True
                else:
                    parsed_diffs = candidate_d
            except json.JSONDecodeError:
                result.errors.append(PartnerRowError(idx, "differentiators", "Invalid JSON object."))
                row_has_err = True

        if parsed_diffs is not None:
            diff_formula_err = False
            for sub_path, sub_text in _iter_string_values(parsed_diffs, "differentiators"):
                if _has_formula_prefix(sub_text):
                    # Avoid duplicating errors already recorded for JSON dict rows during row scan.
                    if not isinstance(raw_diffs, dict):
                        result.errors.append(
                            PartnerRowError(idx, sub_path, "Rejected potential CSV formula-injection prefix.")
                        )
                    diff_formula_err = True
                    row_has_err = True
            if not diff_formula_err:
                for k, v in parsed_diffs.items():
                    if v is None:
                        continue
                    clean_k = sanitize_text(str(k), max_len=60)
                    if isinstance(v, dict | list | tuple):
                        clean_v = json.dumps(
                            _sanitize_payload_for_storage(v), separators=(",", ":"), ensure_ascii=False
                        )[:100]
                    else:
                        clean_v = sanitize_text(str(v), max_len=100)
                    if _has_formula_prefix(clean_k) or _has_formula_prefix(clean_v):
                        result.errors.append(
                            PartnerRowError(
                                idx,
                                f"differentiators.{clean_k}" if clean_k else "differentiators",
                                "Rejected potential CSV formula-injection prefix.",
                            )
                        )
                        row_has_err = True
                        break
                    diffs[clean_k] = clean_v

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
        raw_currency = row.get("currency")
        currency = sanitize_text(str(raw_currency), max_len=10).upper() or None if raw_currency else None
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

        clean_ext_id = sanitize_text(ext_id_raw, max_len=160)
        clean_title = sanitize_text(title_raw, max_len=500)
        clean_brand = sanitize_text(str(row.get("brand_name")), max_len=160) if row.get("brand_name") else None
        clean_cat = (
            sanitize_text(str(row.get("category_slug")), max_len=120) if row.get("category_slug") else None
        )
        clean_mpn = sanitize_text(str(row.get("mpn")), max_len=120) if row.get("mpn") else None
        clean_model = (
            sanitize_text(str(row.get("model_number")), max_len=120) if row.get("model_number") else None
        )
        clean_region = sanitize_text(str(row.get("region_code") or "IN"), max_len=16)
        seller_name = sanitize_text(str(row.get("seller_name") or default_seller_name), max_len=180)
        clean_default_seller = sanitize_text(default_seller_name, max_len=180)
        final_seller_name = seller_name or clean_default_seller
        seller_domain = (
            sanitize_text(str(row.get("seller_domain") or default_seller_domain), max_len=180)
            if (row.get("seller_domain") or default_seller_domain)
            else None
        )

        # Belt-and-suspenders post-sanitization check on every final string passed to RawProviderItem.
        final_checks: tuple[tuple[str, str | None], ...] = (
            ("external_item_id", clean_ext_id),
            ("raw_title", clean_title),
            ("brand_name", clean_brand),
            ("category_slug", clean_cat),
            ("mpn", clean_mpn),
            ("model_number", clean_model),
            ("region_code", clean_region),
            ("seller_name", final_seller_name),
            ("seller_domain", seller_domain),
            ("currency", currency),
        )
        final_unsafe = False
        for fname, fval in final_checks:
            if fval and _has_formula_prefix(fval):
                result.errors.append(
                    PartnerRowError(idx, fname, "Rejected potential CSV formula-injection prefix.")
                )
                final_unsafe = True
        if final_unsafe:
            continue

        result.items.append(
            RawProviderItem(
                provider_key=provider_key,
                external_item_id=clean_ext_id,
                raw_title=clean_title,
                brand_name=clean_brand,
                category_slug=clean_cat,
                mpn=clean_mpn,
                isbn=isbn_norm,
                gtin=gtin_norm,
                model_number=clean_model,
                region_code=clean_region,
                differentiators=diffs,
                external_url=ext_url,
                seller_name=final_seller_name,
                seller_type="campus_store",
                seller_domain=seller_domain,
                offer=offer,
                raw_payload_hash=build_payload_hash_for_raw(row),
                raw_payload_excerpt=build_bounded_excerpt(_sanitize_payload_for_storage(row)),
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
