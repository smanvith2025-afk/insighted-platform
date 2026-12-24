"""Mouser Electronics Search API v1 adapter (apiKey query auth, scrubbed)."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.core.config import settings
from app.core.safe_http import DnsResolver, ProviderAuthError, ProviderRateLimitError, SafeHttpClient
from app.modules.pricing.models import ProviderConfig
from app.modules.pricing.providers.base import (
    BaseProviderAdapter,
    MalformedProviderResponseError,
    ProviderCapabilities,
    ProviderCredentialsMissingError,
    ProviderSearchResult,
    RawProviderItem,
    RawProviderOffer,
    UnsupportedOperationError,
    build_bounded_excerpt,
    build_payload_hash_for_raw,
    parse_json_object,
    safe_external_https_url,
)
from app.modules.pricing.resilience import ProviderResilienceGuard

_KEYWORD_URL = "https://api.mouser.com/api/v1/search/keyword"
_PART_URL = "https://api.mouser.com/api/v1/search/partnumber"
_DIGITS_RE = re.compile(r"(\d[\d,]*)")
_PRICE_RE = re.compile(r"([\d,]+\.\d+|[\d,]+)")


def _parse_stock_int(raw_val: Any) -> int | None:
    if isinstance(raw_val, int) and raw_val >= 0:
        return raw_val
    if not isinstance(raw_val, str):
        return None
    m = _DIGITS_RE.search(raw_val)
    if not m:
        return None
    try:
        return int(m.group(1).replace(",", ""))
    except ValueError:
        return None


def _parse_price(raw_val: Any) -> tuple[Decimal | None, str | None]:
    if not raw_val:
        return None, None
    if isinstance(raw_val, dict):
        price_str = str(raw_val.get("Price") or "")
        currency = str(raw_val.get("Currency") or "").strip().upper() or None
    else:
        price_str = str(raw_val)
        currency = "INR" if "₹" in price_str or "INR" in price_str.upper() else None
    if not currency:
        if "$" in price_str or "USD" in price_str.upper():
            currency = "USD"
        elif "€" in price_str or "EUR" in price_str.upper():
            currency = "EUR"
    m = _PRICE_RE.search(price_str)
    if not m:
        return None, currency
    try:
        dec = Decimal(m.group(1).replace(",", ""))
    except InvalidOperation:
        return None, currency
    return (dec if dec >= 0 else None), currency


def _select_best_price_break(price_breaks: list[Any]) -> tuple[Decimal | None, str | None, int | None]:
    """Select qty==1 break when available, else lowest positive quantity threshold (B-08)."""
    candidates: list[tuple[int, Decimal | None, str | None]] = []
    for entry in price_breaks:
        if not isinstance(entry, dict):
            continue
        qty_raw = entry.get("Quantity")
        try:
            qty = int(str(qty_raw).replace(",", "")) if qty_raw is not None else 0
        except ValueError:
            qty = 0
        price, currency = _parse_price(entry)
        if price is not None and qty > 0:
            candidates.append((qty, price, currency))
    if not candidates:
        return None, None, None
    exact_one = [c for c in candidates if c[0] == 1]
    chosen = exact_one[0] if exact_one else min(candidates, key=lambda c: c[0])
    return chosen[1], chosen[2], chosen[0]


def _map_stock(qty: int | None) -> str:
    if qty is None:
        return "unknown"
    if qty <= 0:
        return "out_of_stock"
    if qty < 10:
        return "limited_stock"
    return "in_stock"


class MouserAdapter(BaseProviderAdapter):
    """Authorized Mouser Search API v1 adapter (30 RPM / 1,000 calls per day free tier)."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        http_client: SafeHttpClient | None = None,
        resilience: ProviderResilienceGuard | None = None,
        api_key: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
    ) -> None:
        self._api_key = settings.mouser_api_key if api_key is None else api_key
        super().__init__(config, http_client=http_client, resilience=resilience)
        if self.http_client is None:
            self.http_client = SafeHttpClient(
                provider_key=config.provider_key,
                allowed_hosts=config.allowed_hosts or ["api.mouser.com"],
                max_retries=0,
                rate_limit_hook=self._rate_limit_hook(),
                transport=transport,
                resolver=resolver,
                secrets_to_scrub=[self._api_key],
            )
        else:
            self.http_client.register_secret(self._api_key)

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_live_price=True,
            supports_stock=True,
            supports_shipping_cost=False,
            supports_mpn_lookup=True,
            supports_isbn_lookup=False,
            supports_specs=True,
            supports_images=True,
            supports_pagination=True,
            default_currency="INR",
            source_type="official_api",
        )

    def credentials_configured(self) -> bool:
        return bool(self._api_key.strip())

    def _require_client(self) -> SafeHttpClient:
        self._ensure_enabled()
        if not self.credentials_configured():
            raise ProviderCredentialsMissingError(self.provider_key, ("MOUSER_API_KEY",))
        assert self.http_client is not None
        return self.http_client

    def _check_mouser_errors(self, data: dict[str, Any], corr_id: str) -> None:
        errors = data.get("Errors")
        if not errors:
            return
        if not isinstance(errors, list):
            raise MalformedProviderResponseError(self.provider_key, "Invalid 'Errors' field.")
        msgs = " ".join(
            str(e.get("Message") or e.get("Code") or "") for e in errors if isinstance(e, dict)
        ).lower()
        if any(tok in msgs for tok in ("invalid api key", "unauthorized", "api key is required", "forbidden")):
            raise ProviderAuthError("Mouser rejected API key.", status_code=401, correlation_id=corr_id)
        if any(tok in msgs for tok in ("quota", "rate limit", "too many requests", "exceeded")):
            raise ProviderRateLimitError("Mouser quota or rate limit exceeded.", correlation_id=corr_id)
        raise MalformedProviderResponseError(self.provider_key, "Provider returned error entries.")

    def _normalize_part(
        self,
        raw: dict[str, Any],
        *,
        http_status: int | None,
        request_id: str | None,
    ) -> RawProviderItem:
        ext_id = str(raw.get("MouserPartNumber") or raw.get("ManufacturerPartNumber") or "").strip()
        if not ext_id:
            raise MalformedProviderResponseError(self.provider_key, "Part missing MouserPartNumber.")
        mpn = raw.get("ManufacturerPartNumber")
        qty = _parse_stock_int(raw.get("AvailabilityInStock") or raw.get("Availability"))
        price_breaks = raw.get("PriceBreaks")
        selling_price: Decimal | None = None
        currency: str | None = None
        selected_qty: int | None = None
        if isinstance(price_breaks, list) and price_breaks:
            selling_price, currency, selected_qty = _select_best_price_break(price_breaks)

        product_url = safe_external_https_url(
            raw.get("ProductDetailUrl") if isinstance(raw.get("ProductDetailUrl"), str) else None
        )
        image_url = safe_external_https_url(
            raw.get("ImagePath") if isinstance(raw.get("ImagePath"), str) else None
        )
        specs_raw: dict[str, Any] = {}
        if selected_qty is not None and selected_qty > 1:
            specs_raw["min_order_quantity"] = str(selected_qty)
        attrs = raw.get("ProductAttributes")
        if isinstance(attrs, list):
            for attr in attrs[:30]:
                if isinstance(attr, dict) and attr.get("AttributeName"):
                    specs_raw[str(attr["AttributeName"])[:100]] = str(attr.get("AttributeValue") or "")[:200]

        now = datetime.now(UTC)
        offer = RawProviderOffer(
            selling_price=selling_price,
            currency=currency,
            availability=_map_stock(qty),  # type: ignore[arg-type]
            stock_quantity=qty,
            shipping_charge=None,
            offer_url=product_url,
            observed_at=now,
        )
        return RawProviderItem(
            provider_key=self.provider_key,
            external_item_id=ext_id,
            raw_title=self._clean_title(str(raw.get("Description") or mpn or ext_id)),
            brand_name=str(raw.get("Manufacturer")).strip()[:160] if raw.get("Manufacturer") else None,
            mpn=str(mpn).strip()[:120] if mpn else None,
            external_url=product_url,
            seller_name="Mouser Electronics India",
            seller_type="distributor",
            seller_domain="www.mouser.in",
            image_url=image_url,
            specs_raw=specs_raw,
            offer=offer,
            raw_payload_hash=build_payload_hash_for_raw(raw),
            raw_payload_excerpt=build_bounded_excerpt(raw),
            retrieved_at=now,
            http_status=http_status,
            provider_request_id=request_id,
        )

    async def search(self, query: str, *, page: int = 1, page_size: int = 20) -> ProviderSearchResult:
        client = self._require_client()
        records = max(1, min(page_size, 50))
        starting = max(0, (max(1, page) - 1) * records)
        resp = await client.request(
            "POST",
            _KEYWORD_URL,
            params={"apiKey": self._api_key},
            json_body={
                "SearchByKeywordRequest": {
                    "keyword": query.strip(),
                    "records": records,
                    "startingRecord": starting,
                    "searchOptions": "",
                    "searchWithYourSignUpLanguage": "",
                }
            },
        )
        data = parse_json_object(resp.body, provider_key=self.provider_key)
        self._check_mouser_errors(data, resp.correlation_id)
        sr = data.get("SearchResults")
        if not isinstance(sr, dict):
            raise MalformedProviderResponseError(self.provider_key, "Missing 'SearchResults' object.")
        parts = sr.get("Parts")
        if parts is None:
            parts = []
        if not isinstance(parts, list):
            raise MalformedProviderResponseError(self.provider_key, "Expected 'SearchResults.Parts' list.")
        items = [
            self._normalize_part(p, http_status=resp.status_code, request_id=resp.correlation_id)
            for p in parts
            if isinstance(p, dict)
        ]
        total_raw = sr.get("NumberOfResult")
        total = int(total_raw) if isinstance(total_raw, int) and total_raw >= 0 else None
        has_more = (starting + len(items)) < total if total is not None else len(items) == records
        return ProviderSearchResult(
            items=items,
            total_count=total,
            page=max(1, page),
            page_size=records,
            has_more=has_more,
            requests_made=1,
        )

    async def fetch_by_identifier(self, id_type: str, value: str) -> RawProviderItem | None:
        if id_type.lower() not in {"mpn", "part_number", "sku"}:
            raise UnsupportedOperationError(f"Mouser does not support lookup by '{id_type}'.")
        client = self._require_client()
        resp = await client.request(
            "POST",
            _PART_URL,
            params={"apiKey": self._api_key},
            json_body={
                "SearchByPartRequest": {
                    "mouserPartNumber": value.strip(),
                    "partSearchOptions": "Exact",
                }
            },
        )
        data = parse_json_object(resp.body, provider_key=self.provider_key)
        self._check_mouser_errors(data, resp.correlation_id)
        sr = data.get("SearchResults")
        if not isinstance(sr, dict):
            raise MalformedProviderResponseError(self.provider_key, "Missing 'SearchResults' object.")
        parts = sr.get("Parts") or []
        if not isinstance(parts, list):
            raise MalformedProviderResponseError(self.provider_key, "Expected 'SearchResults.Parts' list.")
        for part in parts:
            if isinstance(part, dict):
                return self._normalize_part(part, http_status=resp.status_code, request_id=resp.correlation_id)
        return None

    async def fetch_product_detail(self, external_item_id: str) -> RawProviderItem | None:
        return await self.fetch_by_identifier("mpn", external_item_id)

    async def fetch_availability(self, external_item_id: str) -> RawProviderOffer | None:
        item = await self.fetch_product_detail(external_item_id)
        return item.offer if item is not None else None
