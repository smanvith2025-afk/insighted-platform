"""Open Library API adapter for textbook bibliographic metadata (no pricing/stock)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import settings
from app.core.safe_http import DnsResolver, SafeHttpClient
from app.modules.discovery.identity import validate_and_normalize_isbn13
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

_SEARCH_URL = "https://openlibrary.org/search.json"
_ISBN_URL_TMPL = "https://openlibrary.org/isbn/{isbn}.json"
_COVER_URL_TMPL = "https://covers.openlibrary.org/b/id/{cover_id}-L.jpg"


class OpenLibraryAdapter(BaseProviderAdapter):
    """Metadata-only Open Library adapter respecting custom User-Agent & rate policies."""

    def __init__(
        self,
        config: ProviderConfig,
        *,
        http_client: SafeHttpClient | None = None,
        resilience: ProviderResilienceGuard | None = None,
        user_agent: str | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
    ) -> None:
        self._user_agent = settings.open_library_user_agent if user_agent is None else user_agent
        super().__init__(config, http_client=http_client, resilience=resilience)
        if self.http_client is None:
            self.http_client = SafeHttpClient(
                provider_key=config.provider_key,
                allowed_hosts=config.allowed_hosts or ["openlibrary.org", "covers.openlibrary.org"],
                max_retries=0,
                default_headers={"User-Agent": self._user_agent, "Accept": "application/json"},
                rate_limit_hook=self._rate_limit_hook(),
                transport=transport,
                resolver=resolver,
            )

    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_live_price=False,
            supports_stock=False,
            supports_shipping_cost=False,
            supports_mpn_lookup=False,
            supports_isbn_lookup=True,
            supports_specs=True,
            supports_images=True,
            supports_pagination=True,
            default_currency=None,
            source_type="open_library",
        )

    def credentials_configured(self) -> bool:
        return bool(self._user_agent.strip())

    def _require_client(self) -> SafeHttpClient:
        self._ensure_enabled()
        if not self.credentials_configured():
            raise ProviderCredentialsMissingError(self.provider_key, ("OPEN_LIBRARY_USER_AGENT",))
        assert self.http_client is not None
        return self.http_client

    def _normalize_search_doc(
        self,
        doc: dict[str, Any],
        *,
        http_status: int | None,
        request_id: str | None,
        preferred_isbn: str | None = None,
    ) -> RawProviderItem:
        title = doc.get("title")
        if not isinstance(title, str) or not title.strip():
            raise MalformedProviderResponseError(self.provider_key, "Search doc missing 'title'.")
        key = str(doc.get("key") or "").strip()
        raw_isbns = doc.get("isbn")
        isbns = raw_isbns if isinstance(raw_isbns, list) else []
        norm_isbn: str | None = preferred_isbn
        if norm_isbn is None:
            for candidate in isbns:
                if isinstance(candidate, str):
                    valid = validate_and_normalize_isbn13(candidate)
                    if valid:
                        norm_isbn = valid
                        break
        ext_id = norm_isbn or key
        if not ext_id:
            raise MalformedProviderResponseError(self.provider_key, "Search doc missing key and ISBN.")

        publishers = doc.get("publisher") if isinstance(doc.get("publisher"), list) else []
        brand = str(publishers[0]).strip()[:160] if publishers else None
        authors = doc.get("author_name") if isinstance(doc.get("author_name"), list) else []
        cover_i = doc.get("cover_i")
        image_url = (
            safe_external_https_url(
                _COVER_URL_TMPL.format(cover_id=cover_i),
                allowed_hosts={"covers.openlibrary.org"},
            )
            if isinstance(cover_i, int) and cover_i > 0
            else None
        )
        ext_url = (
            safe_external_https_url(
                f"https://openlibrary.org{key}" if key.startswith("/") else None,
                allowed_hosts={"openlibrary.org"},
            )
            if key
            else None
        )
        specs_raw: dict[str, Any] = {}
        if authors:
            specs_raw["authors"] = ", ".join(str(a) for a in authors[:10])[:300]
        if doc.get("first_publish_year"):
            specs_raw["first_publish_year"] = str(doc["first_publish_year"])
        if doc.get("number_of_pages_median"):
            specs_raw["pages_median"] = str(doc["number_of_pages_median"])

        return RawProviderItem(
            provider_key=self.provider_key,
            external_item_id=ext_id,
            raw_title=self._clean_title(title),
            brand_name=brand,
            category_slug="engineering-textbooks",
            isbn=norm_isbn,
            external_url=ext_url,
            seller_name="Open Library",
            seller_type="bibliographic_source",
            source_kind="bibliographic_metadata",
            seller_domain="openlibrary.org",
            image_url=image_url,
            specs_raw=specs_raw,
            offer=None,  # Metadata only — never fabricate prices or stock.
            raw_payload_hash=build_payload_hash_for_raw(doc),
            raw_payload_excerpt=build_bounded_excerpt(doc),
            retrieved_at=datetime.now(UTC),
            http_status=http_status,
            provider_request_id=request_id,
        )

    async def search(self, query: str, *, page: int = 1, page_size: int = 20) -> ProviderSearchResult:
        client = self._require_client()
        limit = max(1, min(page_size, 50))
        eff_page = max(1, page)
        resp = await client.request(
            "GET",
            _SEARCH_URL,
            params={"q": query.strip(), "page": eff_page, "limit": limit},
            headers={"User-Agent": self._user_agent},
        )
        data = parse_json_object(resp.body, provider_key=self.provider_key)
        docs = data.get("docs")
        if not isinstance(docs, list):
            raise MalformedProviderResponseError(self.provider_key, "Expected 'docs' list.")
        items = [
            self._normalize_search_doc(d, http_status=resp.status_code, request_id=resp.correlation_id)
            for d in docs
            if isinstance(d, dict)
        ]
        total_raw = data.get("numFound")
        total = int(total_raw) if isinstance(total_raw, int) and total_raw >= 0 else None
        has_more = (eff_page * limit) < total if total is not None else len(items) == limit
        return ProviderSearchResult(
            items=items,
            total_count=total,
            page=eff_page,
            page_size=limit,
            has_more=has_more,
            requests_made=1,
        )

    async def fetch_by_identifier(self, id_type: str, value: str) -> RawProviderItem | None:
        if id_type.lower() not in {"isbn", "isbn13", "isbn10"}:
            raise UnsupportedOperationError(f"Open Library does not support lookup by '{id_type}'.")
        norm_isbn = validate_and_normalize_isbn13(value)
        if norm_isbn is None:
            return None
        client = self._require_client()
        resp = await client.request(
            "GET",
            _SEARCH_URL,
            params={"isbn": norm_isbn, "limit": 5},
            headers={"User-Agent": self._user_agent},
        )
        data = parse_json_object(resp.body, provider_key=self.provider_key)
        docs = data.get("docs")
        if not isinstance(docs, list):
            raise MalformedProviderResponseError(self.provider_key, "Expected 'docs' list.")
        for doc in docs:
            if isinstance(doc, dict):
                return self._normalize_search_doc(
                    doc,
                    http_status=resp.status_code,
                    request_id=resp.correlation_id,
                    preferred_isbn=norm_isbn,
                )
        return None

    async def fetch_product_detail(self, external_item_id: str) -> RawProviderItem | None:
        norm_isbn = validate_and_normalize_isbn13(external_item_id)
        if norm_isbn is None:
            raise UnsupportedOperationError("Open Library product detail requires a valid ISBN-10 or ISBN-13.")
        client = self._require_client()
        url = _ISBN_URL_TMPL.format(isbn=norm_isbn)
        resp = await client.request(
            "GET",
            url,
            headers={"User-Agent": self._user_agent},
            allow_404=True,
        )
        if resp.status_code == 404:
            return None
        data = parse_json_object(resp.body, provider_key=self.provider_key)
        title = data.get("title")
        if not isinstance(title, str) or not title.strip():
            raise MalformedProviderResponseError(self.provider_key, "Edition payload missing 'title'.")
        publishers = data.get("publishers") if isinstance(data.get("publishers"), list) else []
        covers = data.get("covers") if isinstance(data.get("covers"), list) else []
        cover_url = (
            safe_external_https_url(
                _COVER_URL_TMPL.format(cover_id=covers[0]),
                allowed_hosts={"covers.openlibrary.org"},
            )
            if covers and isinstance(covers[0], int) and covers[0] > 0
            else None
        )
        specs_raw: dict[str, Any] = {}
        if data.get("publish_date"):
            specs_raw["publish_date"] = str(data["publish_date"])[:60]
        if data.get("number_of_pages"):
            specs_raw["pages"] = str(data["number_of_pages"])
        return RawProviderItem(
            provider_key=self.provider_key,
            external_item_id=norm_isbn,
            raw_title=self._clean_title(title),
            brand_name=str(publishers[0]).strip()[:160] if publishers else None,
            category_slug="engineering-textbooks",
            isbn=norm_isbn,
            external_url=safe_external_https_url(
                f"https://openlibrary.org/isbn/{norm_isbn}",
                allowed_hosts={"openlibrary.org"},
            ),
            seller_name="Open Library",
            seller_type="bibliographic_source",
            source_kind="bibliographic_metadata",
            seller_domain="openlibrary.org",
            image_url=cover_url,
            specs_raw=specs_raw,
            offer=None,
            raw_payload_hash=build_payload_hash_for_raw(data),
            raw_payload_excerpt=build_bounded_excerpt(data),
            retrieved_at=datetime.now(UTC),
            http_status=resp.status_code,
            provider_request_id=resp.correlation_id,
        )

    async def fetch_availability(self, external_item_id: str) -> RawProviderOffer | None:
        raise UnsupportedOperationError(
            "Open Library provides bibliographic metadata only and does not support "
            "live pricing or stock availability."
        )
