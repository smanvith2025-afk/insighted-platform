"""Disabled-by-default stubs for Tier-2 affiliate, Tier-3 paid, and Phase 4C providers."""

from __future__ import annotations

from app.modules.pricing.models import ProviderConfig
from app.modules.pricing.providers.base import (
    BaseProviderAdapter,
    ProviderCapabilities,
    ProviderDisabledError,
    ProviderSearchResult,
    RawProviderItem,
    RawProviderOffer,
)
from app.modules.pricing.resilience import ProviderResilienceGuard


class DisabledProviderStub(BaseProviderAdapter):
    """Explicitly disabled stub preventing unauthorized outbound calls or paid activations."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        resilience: ProviderResilienceGuard | None = None,
        creds_present: bool = False,
        reason: str | None = None,
    ) -> None:
        super().__init__(config, http_client=None, resilience=resilience)
        self._creds_present = creds_present
        self._reason = reason or (
            f"Provider '{config.provider_key}' is disabled in Phase 4B (tier={config.provider_tier})."
        )

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_live_price=False,
            supports_stock=False,
            supports_shipping_cost=False,
            supports_mpn_lookup=False,
            supports_isbn_lookup=False,
            supports_specs=False,
            supports_images=False,
            supports_pagination=False,
            default_currency="INR",
            source_type=self.config.source_type,  # type: ignore[arg-type]
        )

    def credentials_configured(self) -> bool:
        return self._creds_present

    async def search(self, query: str, *, page: int = 1, page_size: int = 20) -> ProviderSearchResult:
        raise ProviderDisabledError(self.provider_key, self._reason)

    async def fetch_product_detail(self, external_item_id: str) -> RawProviderItem | None:
        raise ProviderDisabledError(self.provider_key, self._reason)

    async def fetch_by_identifier(self, id_type: str, value: str) -> RawProviderItem | None:
        raise ProviderDisabledError(self.provider_key, self._reason)

    async def fetch_availability(self, external_item_id: str) -> RawProviderOffer | None:
        raise ProviderDisabledError(self.provider_key, self._reason)
