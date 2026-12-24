"""Digi-Key Product Information API v4 adapter (OAuth2 2-legged, IN/INR locale)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from typing import Any
from urllib.parse import quote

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

_TOKEN_URL = "https://api.digikey.com/v1/oauth2/token"
_KEYWORD_URL = "https://api.digikey.com/products/v4/search/keyword"
_DETAIL_URL_TMPL = "https://api.digikey.com/products/v4/search/{part}/productdetails"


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


class DigiKeyV4Adapter(BaseProviderAdapter):
    """Authorized Digi-Key Product Information API v4 adapter (India / INR)."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        http_client: SafeHttpClient | None = None,
        resilience: ProviderResilienceGuard | None = None,
        client_id: str | None = None,
        client_secret: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
    ) -> None:
        self._client_id = settings.digikey_client_id if client_id is None else client_id
        self._client_secret = settings.digikey_client_secret if client_secret is None else client_secret
        self._access_token: str | None = None
        self._token_expires_at: float = 0.0
        super().__init__(config, http_client=http_client, resilience=resilience)
        if self.http_client is None:
            self.http_client = SafeHttpClient(
                provider_key=config.provider_key,
                allowed_hosts=config.allowed_hosts or ["api.digikey.com"],
                max_retries=0,
                rate_limit_hook=self._rate_limit_hook(),
                transport=transport,
                resolver=resolver,
                secrets_to_scrub=[self._client_secret, self._client_id],
            )
        else:
            self.http_client.register_secret(self._client_secret)
            self.http_client.register_secret(self._client_id)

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
        return bool(self._client_id.strip() and self._client_secret.strip())

    def _require_client(self) -> SafeHttpClient:
        self._ensure_enabled()
        if not self.credentials_configured():
            raise ProviderCredentialsMissingError(
                self.provider_key, ("DIGIKEY_CLIENT_ID", "DIGIKEY_CLIENT_SECRET")
            )
        assert self.http_client is not None
        return self.http_client

    async def _get_access_token(self, client: SafeHttpClient) -> tuple[str, bool]:
        now = time.monotonic()
        if self._access_token and now < self._token_expires_at:
            return self._access_token, False
        # OAuth2 token exchange does NOT consume Search API daily quota (B-08).
        resp = await client.request(
            "POST",
            _TOKEN_URL,
            form_data={
                "client_id": self._client_id,
                "client_secret": self._client_secret,
                "grant_type": "client_credentials",
            },
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            skip_rate_limit_hook=True,
        )
        data = parse_json_object(resp.body, provider_key=self.provider_key)
        token = data.get("access_token")
        if not isinstance(token, str) or not token.strip():
            raise MalformedProviderResponseError(self.provider_key, "Missing OAuth2 access_token.")
        client.register_secret(token)
        expires_raw = data.get("expires_in", 600)
        try:
            expires_in = max(60, int(expires_raw))
        except (TypeError, ValueError):
            expires_in = 600
        self._access_token = token
        self._token_expires_at = now + max(30, expires_in - 60)
        return token, True

    def _api_headers(self, token: str) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {token}",
            "X-DIGIKEY-Client-Id": self._client_id,
            "X-DIGIKEY-Locale-Site": "IN",
            "X-DIGIKEY-Locale-Language": "en",
            "X-DIGIKEY-Locale-Currency": "INR",
            "Accept": "application/json",
        }

    def _normalize_product(
        self,
        raw: dict[str, Any],
        *,
        http_status: int | None,
        request_id: str | None,
    ) -> RawProviderItem:
        desc_obj = raw.get("Description")
        if isinstance(desc_obj, dict):
            title = desc_obj.get("ProductDescription") or desc_obj.get("DetailedDescription")
        else:
            title = raw.get("DetailedDescription") or raw.get("ProductDescription")

        mpn = raw.get("ManufacturerProductNumber") or raw.get("ManufacturerPartNumber")
        mfg_obj = raw.get("Manufacturer")
        brand = mfg_obj.get("Name") if isinstance(mfg_obj, dict) else None

        variations = raw.get("ProductVariations")
        ext_id = ""
        unit_price: Decimal | None = None
        if isinstance(variations, list) and variations and isinstance(variations[0], dict):
            ext_id = str(variations[0].get("DigiKeyProductNumber") or "").strip()
            pricing = variations[0].get("StandardPricing")
            if isinstance(pricing, list) and pricing and isinstance(pricing[0], dict):
                unit_price = _to_decimal(pricing[0].get("UnitPrice"))
        if not ext_id:
            ext_id = str(raw.get("DigiKeyPartNumber") or mpn or "").strip()
        if not ext_id:
            raise MalformedProviderResponseError(self.provider_key, "Product missing part identifier.")

        if unit_price is None:
            unit_price = _to_decimal(raw.get("UnitPrice"))

        qty_raw = raw.get("QuantityAvailable")
        qty = int(qty_raw) if isinstance(qty_raw, int) and qty_raw >= 0 else None
        product_url = resolve_provider_https_url(
            raw.get("ProductUrl") if isinstance(raw.get("ProductUrl"), str) else None,
            base_origin="https://www.digikey.in",
        )
        image_url = safe_external_https_url(raw.get("PhotoUrl") if isinstance(raw.get("PhotoUrl"), str) else None)

        specs_raw: dict[str, Any] = {}
        params = raw.get("Parameters")
        if isinstance(params, list):
            for entry in params[:30]:
                if isinstance(entry, dict) and entry.get("ParameterText"):
                    specs_raw[str(entry["ParameterText"])[:100]] = str(entry.get("ValueText") or "")[:200]

        now = datetime.now(UTC)
        offer = RawProviderOffer(
            selling_price=unit_price,
            currency="INR" if unit_price is not None else None,
            availability=_map_stock(qty),  # type: ignore[arg-type]
            stock_quantity=qty,
            shipping_charge=None,
            offer_url=product_url,
            observed_at=now,
        )
        return RawProviderItem(
            provider_key=self.provider_key,
            external_item_id=ext_id,
            raw_title=self._clean_title(str(title) if title else mpn or ext_id),
            brand_name=str(brand).strip()[:160] if brand else None,
            category_slug=None,
            mpn=str(mpn).strip()[:120] if mpn else None,
            external_url=product_url,
            seller_name="Digi-Key India",
            seller_type="distributor",
            seller_domain="www.digikey.in",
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
        token, fetched_token = await self._get_access_token(client)
        limit = max(1, min(page_size, 50))
        offset = max(0, (max(1, page) - 1) * limit)
        resp = await client.request(
            "POST",
            _KEYWORD_URL,
            headers=self._api_headers(token),
            json_body={"Keywords": query.strip(), "Limit": limit, "Offset": offset},
        )
        data = parse_json_object(resp.body, provider_key=self.provider_key)
        products = data.get("Products")
        if not isinstance(products, list):
            raise MalformedProviderResponseError(self.provider_key, "Expected 'Products' list.")
        items = [
            self._normalize_product(p, http_status=resp.status_code, request_id=resp.correlation_id)
            for p in products
            if isinstance(p, dict)
        ]
        total_raw = data.get("ProductsCount")
        total = int(total_raw) if isinstance(total_raw, int) and total_raw >= 0 else None
        has_more = (offset + len(items)) < total if total is not None else len(items) == limit
        rl_rem_raw = resp.rate_limit_headers.get("x-ratelimit-remaining")
        rl_rem = int(rl_rem_raw) if rl_rem_raw and rl_rem_raw.isdigit() else None
        return ProviderSearchResult(
            items=items,
            total_count=total,
            page=max(1, page),
            page_size=limit,
            has_more=has_more,
            requests_made=1 + (1 if fetched_token else 0),
            quota_consumed=1,
            quota_remaining=rl_rem,
        )

    async def fetch_product_detail(self, external_item_id: str) -> RawProviderItem | None:
        client = self._require_client()
        token, _fetched_token = await self._get_access_token(client)
        url = _DETAIL_URL_TMPL.format(part=quote(external_item_id.strip(), safe=""))
        resp = await client.request("GET", url, headers=self._api_headers(token), allow_404=True)
        if resp.status_code == 404:
            return None
        data = parse_json_object(resp.body, provider_key=self.provider_key)
        prod = data.get("Product")
        if prod is None:
            return None
        if not isinstance(prod, dict):
            raise MalformedProviderResponseError(self.provider_key, "Expected 'Product' object.")
        return self._normalize_product(prod, http_status=resp.status_code, request_id=resp.correlation_id)

    async def fetch_by_identifier(self, id_type: str, value: str) -> RawProviderItem | None:
        if id_type.lower() not in {"mpn", "part_number", "sku"}:
            raise UnsupportedOperationError(f"Digi-Key v4 does not support lookup by '{id_type}'.")
        return await self.fetch_product_detail(value)

    async def fetch_availability(self, external_item_id: str) -> RawProviderOffer | None:
        item = await self.fetch_product_detail(external_item_id)
        return item.offer if item is not None else None
