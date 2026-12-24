"""Abstract provider adapter interface, DTOs, and structured exceptions (Phase 4B)."""

from __future__ import annotations

import json
from abc import ABC, abstractmethod
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal
from urllib.parse import urljoin, urlsplit

from pydantic import BaseModel, ConfigDict, Field

from app.core.logging import sanitize_mapping, scrub_url_secrets
from app.core.safe_http import SafeHttpClient, is_public_ip
from app.modules.discovery.identity import compute_payload_hash, sanitize_text
from app.modules.pricing.models import ProviderConfig
from app.modules.pricing.resilience import ProviderResilienceGuard

SourceTypeLiteral = Literal[
    "official_api",
    "affiliate_feed",
    "campus_store_feed",
    "open_library",
    "community_verified",
]


class ProviderError(Exception):
    """Base error for provider adapter operations."""

    def __init__(self, message: str, *, code: str = "provider_error", retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class UnsupportedOperationError(ProviderError):
    """Raised when a provider does not support a requested operation."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="unsupported_operation", retryable=False)


class ProviderDisabledError(ProviderError):
    """Raised when attempting to invoke a disabled provider or stub."""

    def __init__(self, provider_key: str, reason: str | None = None) -> None:
        detail = reason or f"Provider '{provider_key}' is disabled."
        super().__init__(detail, code="provider_disabled", retryable=False)
        self.provider_key = provider_key


class ProviderCredentialsMissingError(ProviderError):
    """Raised when required environment credentials are absent."""

    def __init__(self, provider_key: str, missing_vars: tuple[str, ...] = ()) -> None:
        hint = f" ({', '.join(missing_vars)})" if missing_vars else ""
        super().__init__(
            f"Required credentials are not configured for provider '{provider_key}'{hint}.",
            code="credentials_missing",
            retryable=False,
        )
        self.provider_key = provider_key
        self.missing_vars = missing_vars


class MalformedProviderResponseError(ProviderError):
    """Raised when an external provider returns malformed or unexpected JSON schema."""

    def __init__(self, provider_key: str, message: str) -> None:
        super().__init__(
            f"Malformed response from '{provider_key}': {message}",
            code="malformed_provider_response",
            retryable=False,
        )
        self.provider_key = provider_key


class ProviderCapabilities(BaseModel):
    model_config = ConfigDict(frozen=True)

    supports_live_price: bool = False
    supports_stock: bool = False
    supports_shipping_cost: bool = False
    supports_mpn_lookup: bool = False
    supports_isbn_lookup: bool = False
    supports_specs: bool = False
    supports_images: bool = False
    supports_pagination: bool = False
    default_currency: str | None = "INR"
    source_type: SourceTypeLiteral = "official_api"


class RawProviderOffer(BaseModel):
    """Optional normalized offer/availability observation retained as provenance metadata in 4B."""

    model_config = ConfigDict(frozen=True)

    selling_price: Decimal | None = None
    currency: str | None = None
    mrp: Decimal | None = None
    availability: Literal["in_stock", "limited_stock", "out_of_stock", "pre_order", "discontinued", "unknown"] = (
        "unknown"
    )
    stock_quantity: int | None = Field(default=None, ge=0)
    shipping_charge: Decimal | None = None
    item_condition: Literal["new", "refurbished", "used"] = "new"
    offer_url: str | None = None
    observed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class RawProviderItem(BaseModel):
    """Normalized, HTML-stripped product item returned by every adapter."""

    provider_key: str
    external_item_id: str
    raw_title: str
    brand_name: str | None = None
    category_slug: str | None = None
    mpn: str | None = None
    isbn: str | None = None
    gtin: str | None = None
    model_number: str | None = None
    region_code: str = "IN"
    differentiators: dict[str, str] = Field(default_factory=dict)
    external_url: str | None = None
    seller_name: str
    seller_type: Literal[
        "retailer", "distributor", "campus_store", "manufacturer", "peer", "bibliographic_source"
    ] = "distributor"
    source_kind: Literal["commercial_seller", "bibliographic_metadata"] = "commercial_seller"
    seller_domain: str | None = None
    image_url: str | None = None
    specs_raw: dict[str, Any] = Field(default_factory=dict)
    offer: RawProviderOffer | None = None
    raw_payload_hash: str
    raw_payload_excerpt: dict[str, Any] = Field(default_factory=dict)
    retrieved_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    http_status: int | None = None
    provider_request_id: str | None = None


class ProviderSearchResult(BaseModel):
    items: list[RawProviderItem] = Field(default_factory=list)
    total_count: int | None = None
    page: int = 1
    page_size: int = 20
    has_more: bool = False
    next_cursor: str | None = None
    requests_made: int = 1
    quota_consumed: int | None = None
    quota_remaining: int | None = None


class ProviderHealthStatus(BaseModel):
    provider_key: str
    display_name: str
    status: Literal["healthy", "degraded", "disabled", "credentials_missing", "circuit_open", "unhealthy"]
    is_enabled: bool
    credentials_configured: bool
    circuit_state: Literal["closed", "open", "half_open"]
    rpm_used: int = 0
    rpm_limit: int | None = None
    daily_quota_used: int = 0
    daily_quota_cap: int | None = None
    latency_ms: int | None = None
    detail: str | None = None


def safe_external_https_url(url: str | None, *, allowed_hosts: set[str] | None = None) -> str | None:
    """Return scrubbed HTTPS URL if valid and non-private, else None (never raises)."""
    if not url:
        return None
    cleaned = url.strip()
    try:
        parts = urlsplit(cleaned)
    except ValueError:
        return None
    if parts.scheme.lower() != "https" or not parts.hostname:
        return None
    if parts.username is not None or parts.password is not None:
        return None
    host = parts.hostname.lower().rstrip(".")
    if host in {"localhost"} or host.endswith(".local") or host.endswith(".internal"):
        return None
    # Reject raw private IP literals in stored URLs.
    try:
        if not is_public_ip(host) and _looks_like_ip(host):
            return None
    except ValueError:
        pass
    if allowed_hosts is not None and host not in {h.lower().rstrip(".") for h in allowed_hosts}:
        return None
    return scrub_url_secrets(cleaned)


def resolve_provider_https_url(
    url: str | None,
    *,
    base_origin: str,
    allowed_hosts: set[str] | None = None,
) -> str | None:
    """Resolve a provider URL (including root-relative paths) safely against `base_origin`."""
    if not url:
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    if cleaned.startswith("/"):
        if cleaned.startswith("//"):
            return None
        parsed_rel = urlsplit(cleaned)
        if ".." in parsed_rel.path.split("/"):
            return None
        candidate = urljoin(base_origin.rstrip("/") + "/", cleaned)
    else:
        candidate = cleaned
    return safe_external_https_url(candidate, allowed_hosts=allowed_hosts)


def _looks_like_ip(host: str) -> bool:
    import ipaddress

    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def build_bounded_excerpt(payload: dict[str, Any], *, max_chars: int = 3500) -> dict[str, Any]:
    """Sanitize sensitive keys and bound raw payload representation for provenance storage."""
    sanitized = sanitize_mapping(payload)
    try:
        serialized = json.dumps(sanitized, default=str, ensure_ascii=False)
    except (TypeError, ValueError):
        return {"truncated": True, "reason": "non_serializable_payload"}
    if len(serialized) <= max_chars:
        return sanitized
    return {"truncated": True, "length_chars": len(serialized), "preview": serialized[: max_chars - 120]}


def parse_json_object(body: bytes, *, provider_key: str) -> dict[str, Any]:
    """Parse bytes into a JSON object or raise MalformedProviderResponseError."""
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise MalformedProviderResponseError(provider_key, "Invalid UTF-8 JSON body.") from exc
    if not isinstance(parsed, dict):
        raise MalformedProviderResponseError(provider_key, "Expected top-level JSON object.")
    return parsed


def build_payload_hash_for_raw(raw_payload: dict[str, Any]) -> str:
    """Compute canonical SHA-256 hash of a sanitized provider item payload."""
    return compute_payload_hash(sanitize_mapping(raw_payload))


class BaseProviderAdapter(ABC):
    """Consistent base adapter contract isolating provider-specific logic."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        http_client: SafeHttpClient | None = None,
        resilience: ProviderResilienceGuard | None = None,
    ) -> None:
        self.config = config
        self.provider_key = config.provider_key
        self.http_client = http_client
        self.resilience = resilience

    @abstractmethod
    def capabilities(self) -> ProviderCapabilities:
        """Return explicit static capabilities for this provider."""

    @abstractmethod
    def credentials_configured(self) -> bool:
        """Return True iff required environment configuration is present."""

    def _ensure_enabled(self) -> None:
        if not self.config.is_enabled:
            raise ProviderDisabledError(self.provider_key)

    def _rate_limit_hook(self) -> Any:
        if self.resilience is None:
            return None

        async def _check() -> None:
            assert self.resilience is not None
            await self.resilience.consume_rate_and_quota(
                self.provider_key,
                rpm_limit=self.config.rpm_limit,
                daily_quota_limit=self.config.daily_quota_limit,
            )

        return _check

    def _clean_title(self, raw_title: str | None) -> str:
        cleaned = sanitize_text(raw_title or "", max_len=500)
        return cleaned or "Untitled Item"

    async def search(self, query: str, *, page: int = 1, page_size: int = 20) -> ProviderSearchResult:
        raise UnsupportedOperationError(f"Provider '{self.provider_key}' does not support search.")

    async def fetch_product_detail(self, external_item_id: str) -> RawProviderItem | None:
        raise UnsupportedOperationError(
            f"Provider '{self.provider_key}' does not support product detail retrieval."
        )

    async def fetch_by_identifier(self, id_type: str, value: str) -> RawProviderItem | None:
        raise UnsupportedOperationError(f"Provider '{self.provider_key}' does not support lookup by '{id_type}'.")

    async def fetch_availability(self, external_item_id: str) -> RawProviderOffer | None:
        raise UnsupportedOperationError(
            f"Provider '{self.provider_key}' does not support availability/stock retrieval."
        )

    async def health_check(self, *, probe: bool = False) -> ProviderHealthStatus:
        telemetry = (
            await self.resilience.get_telemetry(
                self.provider_key,
                rpm_limit=self.config.rpm_limit,
                daily_quota_limit=self.config.daily_quota_limit,
            )
            if self.resilience is not None
            else None
        )
        creds_ok = self.credentials_configured()
        cb_state = telemetry.circuit_state if telemetry else "closed"
        status_val: Literal["healthy", "degraded", "disabled", "credentials_missing", "circuit_open", "unhealthy"]
        detail: str | None = None
        if not self.config.is_enabled:
            status_val = "disabled"
            detail = "Provider is disabled by configuration."
        elif not creds_ok:
            status_val = "credentials_missing"
            detail = "Required environment credentials are missing."
        elif cb_state == "open":
            status_val = "circuit_open"
            detail = "Circuit breaker is open due to recent failures."
        else:
            status_val = "healthy"
            detail = "Ready (offline metadata check; live probe not invoked)." if not probe else "OK"
        return ProviderHealthStatus(
            provider_key=self.provider_key,
            display_name=self.config.display_name,
            status=status_val,
            is_enabled=self.config.is_enabled,
            credentials_configured=creds_ok,
            circuit_state=cb_state,
            rpm_used=telemetry.rpm_used if telemetry else 0,
            rpm_limit=self.config.rpm_limit,
            daily_quota_used=telemetry.daily_quota_used if telemetry else 0,
            daily_quota_cap=telemetry.daily_quota_cap if telemetry else None,
            detail=detail,
        )
