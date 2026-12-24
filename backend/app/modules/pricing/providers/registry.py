"""Provider adapter registry and environment-only credential presence checks."""

from __future__ import annotations

import os

import httpx

from app.core.config import settings
from app.core.safe_http import DnsResolver
from app.modules.pricing.models import ProviderConfig
from app.modules.pricing.providers.base import BaseProviderAdapter
from app.modules.pricing.providers.digikey_v4 import DigiKeyV4Adapter
from app.modules.pricing.providers.element14 import Element14Adapter
from app.modules.pricing.providers.mouser import MouserAdapter
from app.modules.pricing.providers.open_library import OpenLibraryAdapter
from app.modules.pricing.providers.partner_csv import PartnerCSVAdapter
from app.modules.pricing.providers.stubs import DisabledProviderStub
from app.modules.pricing.resilience import ProviderResilienceGuard

IMPLEMENTED_TIER1_KEYS = frozenset({"digikey_v4", "mouser_in", "element14_in", "open_library", "partner_csv"})


def is_credentials_configured(config: ProviderConfig) -> bool:
    """Return True iff required env vars exist (never returns secret values)."""
    key = config.provider_key
    if key == "digikey_v4":
        return bool(settings.digikey_client_id.strip() and settings.digikey_client_secret.strip())
    if key == "mouser_in":
        return bool(settings.mouser_api_key.strip())
    if key == "element14_in":
        return bool(settings.element14_api_key.strip())
    if key == "open_library":
        return bool(settings.open_library_user_agent.strip())
    if key in {"partner_csv", "community_report"}:
        return True
    prefix = (config.credentials_env_prefix or "").strip()
    if not prefix:
        return False
    return any(bool(v.strip()) for k, v in os.environ.items() if k.startswith(prefix))


def build_provider_adapter(
    config: ProviderConfig,
    *,
    resilience: ProviderResilienceGuard | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
) -> BaseProviderAdapter:
    """Instantiate the isolated adapter for a `provider_configs` record."""
    key = config.provider_key
    if key == "digikey_v4":
        return DigiKeyV4Adapter(config, resilience=resilience, transport=transport, resolver=resolver)
    if key == "mouser_in":
        return MouserAdapter(config, resilience=resilience, transport=transport, resolver=resolver)
    if key == "element14_in":
        return Element14Adapter(config, resilience=resilience, transport=transport, resolver=resolver)
    if key == "open_library":
        return OpenLibraryAdapter(config, resilience=resilience, transport=transport, resolver=resolver)
    if key == "partner_csv":
        return PartnerCSVAdapter(config, resilience=resilience)
    if key == "community_report":
        return DisabledProviderStub(
            config,
            resilience=resilience,
            creds_present=True,
            reason="Community price reports are scheduled for Phase 4C.",
        )
    return DisabledProviderStub(
        config,
        resilience=resilience,
        creds_present=is_credentials_configured(config),
    )
