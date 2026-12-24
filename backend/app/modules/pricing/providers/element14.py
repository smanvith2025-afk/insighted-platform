"""Element14 / Farnell India Partner API v1.5 adapter (`in.element14.com`)."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx

from app.core.config import settings
from app.core.safe_http import DnsResolver, SafeHttpClient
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
    resolve_provider_https_url,
    safe_external_https_url,
)
from app.modules.pricing.resilience import ProviderResilienceGuard

_CATALOG_URL = "https://api.element14.com/catalog/products"
_STORE_ID = "in.element14.com"
_STORE_ORIGIN = "https://in.element14.com"
_API_VERSION = "1.5"


def _construct_element14_image_url(raw_img: Any) -> str | None:
    """Resolve Element14 image URL per official Partner API docs (B-08)."""
    if not isinstance(raw_img, dict):
        return None
    for direct_key in ("mainImageURL", "thumbNailImageURL"):
        direct = raw_img.get(direct_key)
        if isinstance(direct, str):
            validated = safe_external_https_url(direct)
            if validated is not None:
                return validated
    base_name = raw_img.get("baseName")
    if not isinstance(base_name, str) or not base_name.strip():
        return None
    bn = base_name.strip()
    if bn.startswith("https://"):
        return safe_external_https_url(bn)
    if not bn.startswith("/") or bn.startswith("//") or ".." in bn.split("/"):
        return None
    vrnt_path = str(raw_img.get("vrntPath") or "").strip().lower()
    locale = "en_US" if vrnt_path == "nio/" else "en_GB"
    return safe_external_https_url(
        f"{_STORE_ORIGIN}/productimages/standard/{locale}{bn}",
        allowed_hosts={_STORE_ID},
    )


def _to_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        dec = Decimal(str(value))
    except (InvalidOperation, ValueError):
        return None
    return dec if dec >= 0 else None


def _map_stock(qty: int | None) -> str:
    if qty is None:
        return "unknown"
    if qty <= 0:
        return "out_of_stock"
    if qty < 10:
        return "limited_stock"
    return "in_stock"


class Element14Adapter(BaseProviderAdapter):
    """Authorized Element14 India Partner API adapter (courtesy free-tier allowance)."""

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
        self._api_key = settings.element14_api_key if api_key is None else api_key
        super().__init__(config, http_client=http_client, resilience=resilience)
        if self.http_client is None:
            self.http_client = SafeHttpClient(
                provider_key=config.provider_key,
                allowed_hosts=config.allowed_hosts or ["api.element14.com"],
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
            raise ProviderCredentialsMissingError(self.provider_key, ("ELEMENT14_API_KEY",))
        assert self.http_client is not None
        return self.http_client

    def _base_params(self, *, term: str, offset: int, limit: int) -> dict[str, Any]:
        return {
            "versionNumber": _API_VERSION,
            "term": term,
            "storeInfo.id": _STORE_ID,
            "callInfo.responseDataFormat": "json",
            "callInfo.apiKey": self._api_key,
            "resultsSettings.offset": offset,
            "resultsSettings.numberOfResults": limit,
            "resultsSettings.responseGroup": "large",
        }

    def _normalize_product(
        self,
        raw: dict[str, Any],
        *,
        http_status: int | None,
        request_id: str | None,
    ) -> RawProviderItem:
        sku = str(raw.get("sku") or "").strip()
        mpn = raw.get("translatedManufacturerPartNumber") or raw.get("manufacturerPartNumber")
        if not sku and not mpn:
            raise MalformedProviderResponseError(self.provider_key, "Product missing sku and MPN.")
        ext_id = sku or str(mpn).strip()

        prices = raw.get("prices")
        selling_price: Decimal | None = None
        if isinstance(prices, list) and prices and isinstance(prices[0], dict):
            selling_price = _to_decimal(prices[0].get("cost"))

        stock_obj = raw.get("stock")
        qty: int | None = None
        if isinstance(stock_obj, dict) and isinstance(stock_obj.get("level"), int):
            qty = max(0, stock_obj["level"])

        raw_prod_url = raw.get("productUrl") or raw.get("url")
        product_url = resolve_provider_https_url(
            raw_prod_url if isinstance(raw_prod_url, str) else None,
            base_origin=_STORE_ORIGIN,
        )
        image_url = _construct_element14_image_url(raw.get("image"))
        specs_raw: dict[str, Any] = {}
        attrs = raw.get("attributes")
        if isinstance(attrs, list):
            for entry in attrs[:30]:
                if isinstance(entry, dict) and entry.get("attributeLabel"):
                    specs_raw[str(entry["attributeLabel"])[:100]] = str(entry.get("attributeValue") or "")[:200]

        now = datetime.now(UTC)
        offer = RawProviderOffer(
            selling_price=selling_price,
            currency="INR" if selling_price is not None else None,
            availability=_map_stock(qty),  # type: ignore[arg-type]
            stock_quantity=qty,
            shipping_charge=None,
            offer_url=product_url,
            observed_at=now,
        )
        return RawProviderItem(
            provider_key=self.provider_key,
            external_item_id=ext_id,
            raw_title=self._clean_title(str(raw.get("displayName") or mpn or ext_id)),
            brand_name=str(raw.get("brandName")).strip()[:160] if raw.get("brandName") else None,
            mpn=str(mpn).strip()[:120] if mpn else None,
            external_url=product_url,
            seller_name="Element14 India",
            seller_type="distributor",
            seller_domain="in.element14.com",
            image_url=image_url,
            specs_raw=specs_raw,
            offer=offer,
            raw_payload_hash=build_payload_hash_for_raw(raw),
            raw_payload_excerpt=build_bounded_excerpt(raw),
            retrieved_at=now,
            http_status=http_status,
            provider_request_id=request_id,
        )

    def _extract_envelope(self, data: dict[str, Any], key: str) -> tuple[list[dict[str, Any]], int | None]:
        env = data.get(key)
        if not isinstance(env, dict):
            raise MalformedProviderResponseError(self.provider_key, f"Missing '{key}' object.")
        prods = env.get("products")
        if prods is None:
            prods = []
        if not isinstance(prods, list):
            raise MalformedProviderResponseError(self.provider_key, f"Expected '{key}.products' list.")
        total_raw = env.get("numberOfResults")
        total = int(total_raw) if isinstance(total_raw, int) and total_raw >= 0 else None
        return [p for p in prods if isinstance(p, dict)], total

    async def search(self, query: str, *, page: int = 1, page_size: int = 20) -> ProviderSearchResult:
        client = self._require_client()
        limit = max(1, min(page_size, 50))
        offset = max(0, (max(1, page) - 1) * limit)
        resp = await client.request(
            "GET",
            _CATALOG_URL,
            params=self._base_params(term=f"any:{query.strip()}", offset=offset, limit=limit),
        )
        data = parse_json_object(resp.body, provider_key=self.provider_key)
        prods, total = self._extract_envelope(data, "keywordSearchReturn")
        items = [
            self._normalize_product(p, http_status=resp.status_code, request_id=resp.correlation_id) for p in prods
        ]
        has_more = (offset + len(items)) < total if total is not None else len(items) == limit
        return ProviderSearchResult(
            items=items,
            total_count=total,
            page=max(1, page),
            page_size=limit,
            has_more=has_more,
            requests_made=1,
        )

    async def fetch_by_identifier(self, id_type: str, value: str) -> RawProviderItem | None:
        id_norm = id_type.lower()
        if id_norm == "mpn":
            term = f"manuPartNum:{value.strip()}"
            env_key = "manufacturerPartNumberSearchReturn"
        elif id_norm in {"sku", "part_number"}:
            term = f"id:{value.strip()}"
            env_key = "premierFarnellPartNumberReturn"
        else:
            raise UnsupportedOperationError(f"Element14 does not support lookup by '{id_type}'.")
        client = self._require_client()
        resp = await client.request("GET", _CATALOG_URL, params=self._base_params(term=term, offset=0, limit=5))
        data = parse_json_object(resp.body, provider_key=self.provider_key)
        prods, _ = self._extract_envelope(data, env_key)
        if not prods:
            return None
        return self._normalize_product(prods[0], http_status=resp.status_code, request_id=resp.correlation_id)

    async def fetch_product_detail(self, external_item_id: str) -> RawProviderItem | None:
        return await self.fetch_by_identifier("sku", external_item_id)

    async def fetch_availability(self, external_item_id: str) -> RawProviderOffer | None:
        item = await self.fetch_product_detail(external_item_id)
        return item.offer if item is not None else None
