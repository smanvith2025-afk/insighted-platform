"""Pluggable Open-World Discovery source adapters reusing SafeHttpClient & robots_guard."""

from __future__ import annotations

import hashlib
import json
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx

from app.core.config import settings
from app.core.safe_http import DnsResolver, SafeHttpClient, SafeHttpError
from app.modules.discovery.identity import sanitize_text, validate_and_normalize_gtin
from app.modules.discovery.open_world.browser_worker import (
    BrowserExtractionError,
    BrowserExtractionPool,
    browser_pool,
)
from app.modules.discovery.open_world.extractors import (
    ExtractedOffer,
    extract_product_from_html,
    sanitize_untrusted_web_text,
)
from app.modules.discovery.open_world.models import DiscoverySource
from app.modules.discovery.open_world.query_understanding import DiscoveryIntent
from app.modules.discovery.open_world.robots_guard import is_source_url_permitted


@dataclass(frozen=True)
class DiscoveredCandidatePayload:
    source_key: str
    source_url: str
    title: str
    brand: str | None = None
    category_slug: str = "laptops-workstations"
    model_number: str | None = None
    sku: str | None = None
    gtin: str | None = None
    region_code: str = "IN"
    specifications: dict[str, str] = field(default_factory=dict)
    raw_evidence: dict[str, Any] = field(default_factory=dict)
    evidence_type: str = "structured_json_ld"
    extractor_used: str = "json_api"
    source_type: str = "open_spec_catalog"
    extraction_confidence: Decimal = Decimal("0.850")
    offer: ExtractedOffer | None = None
    seller_name: str | None = None
    seller_domain: str | None = None
    family_slug: str | None = None
    family_name: str | None = None
    generation_year: int | None = None
    image_url: str | None = None
    identity_status: str = "verified"
    professional_review: dict[str, Any] | None = None
    benchmarks: list[dict[str, Any]] = field(default_factory=list)
    retrieved_at: datetime = field(default_factory=lambda: datetime.now(UTC))

    @property
    def payload_hash(self) -> str:
        canonical = "|".join(
            [
                self.source_key,
                self.source_url,
                self.title,
                self.brand or "",
                self.model_number or "",
                self.sku or "",
                self.gtin or "",
                str(sorted(self.specifications.items())),
            ]
        )
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class SourceDiscoveryBatch:
    source_key: str
    status: str  # succeeded | no_product_exists | access_prohibited | source_unavailable | extraction_failed
    candidates: list[DiscoveredCandidatePayload] = field(default_factory=list)
    discovered_urls: list[str] = field(default_factory=list)
    failure_classification: str | None = None
    reason: str | None = None
    latency_ms: int = 0
    estimated_cost_usd: Decimal = Decimal("0.000000")
    browser_used: bool = False
    browser_failed: bool = False


class OpenWorldSourceAdapter(Protocol):
    source_key: str

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch: ...


class RestrictedSourceStubAdapter:
    """Explicit refusal adapter for restricted, approval-required, or disabled sources."""

    def __init__(self, source_key: str, *, status: str, reason: str) -> None:
        self.source_key = source_key
        self._status = status
        self._reason = reason

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = (source, intent)
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status=self._status,
            failure_classification=self._status,
            reason=self._reason,
        )


class OpenIcecatAdapter:
    """Authorized free Open Icecat JSON API adapter (HP, Lenovo, Dell, ASUS, Acer, MSI specs)."""

    source_key = "open_icecat"

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
        username: str | None = None,
    ) -> None:
        self._transport = transport
        self._resolver = resolver
        self._username = (username or settings.open_icecat_username).strip() or "openicecat-live"

    def _build_client(self) -> SafeHttpClient:
        return SafeHttpClient(
            provider_key=self.source_key,
            allowed_hosts=("live.icecat.biz",),
            read_timeout=8.0,
            max_bytes=2_097_152,
            max_retries=1,
            transport=self._transport,
            resolver=self._resolver,
        )

    @staticmethod
    def parse_icecat_payload(payload: dict[str, Any], *, source_url: str) -> DiscoveredCandidatePayload | None:
        data = payload.get("data")
        if not isinstance(data, dict):
            return None
        general = data.get("GeneralInfo")
        if not isinstance(general, dict):
            return None

        raw_title = str(general.get("Title") or general.get("ProductName") or "").strip()
        if not raw_title:
            return None
        title, _ = sanitize_untrusted_web_text(raw_title, max_len=400)
        brand_raw = str(general.get("Brand") or "").strip()
        brand = sanitize_text(brand_raw, max_len=120) if brand_raw else None
        brand_part = str(general.get("BrandPartCode") or "").strip()
        model_number = sanitize_text(brand_part, max_len=120) if brand_part else None

        gtin: str | None = None
        gtins = general.get("GTIN")
        if isinstance(gtins, list):
            for candidate in gtins:
                norm_g = validate_and_normalize_gtin(str(candidate))
                if norm_g:
                    gtin = norm_g
                    break

        specs: dict[str, str] = {}
        feature_groups = data.get("FeaturesGroups")
        if isinstance(feature_groups, list):
            for grp in feature_groups:
                if not isinstance(grp, dict):
                    continue
                for feat in grp.get("Features") or []:
                    if not isinstance(feat, dict):
                        continue
                    f_meta = feat.get("Feature") or {}
                    f_name_raw = (
                        f_meta.get("Name", {}).get("Value")
                        if isinstance(f_meta.get("Name"), dict)
                        else f_meta.get("Name")
                    )
                    f_val_raw = feat.get("PresentationValue") or feat.get("Value")
                    if not f_name_raw or f_val_raw is None:
                        continue
                    key_lower = str(f_name_raw).strip().lower()
                    val_clean, _ = sanitize_untrusted_web_text(str(f_val_raw), max_len=240)
                    if not val_clean:
                        continue
                    if "processor model" in key_lower or key_lower == "processor":
                        specs.setdefault("cpu", val_clean)
                    elif "discrete graphics" in key_lower or "graphics card model" in key_lower:
                        specs.setdefault("gpu", val_clean)
                    elif "internal memory" in key_lower and "type" not in key_lower:
                        specs.setdefault("ram_gb", val_clean)
                    elif "internal memory type" in key_lower:
                        specs.setdefault("ram_type", val_clean)
                    elif "total storage capacity" in key_lower:
                        specs.setdefault("storage_gb", val_clean)
                    elif "display diagonal" in key_lower:
                        specs.setdefault("display_inches", val_clean)
                    elif "display resolution" in key_lower:
                        specs.setdefault("resolution", val_clean)
                    elif "maximum refresh rate" in key_lower:
                        specs.setdefault("refresh_hz", val_clean)
                    elif "panel type" in key_lower:
                        specs.setdefault("panel_type", val_clean)
                    elif "battery capacity" in key_lower:
                        specs.setdefault("battery_wh", val_clean)
                    elif key_lower == "weight":
                        specs.setdefault("weight_kg", val_clean)
                    elif "operating system installed" in key_lower:
                        specs.setdefault("os", val_clean)

        return DiscoveredCandidatePayload(
            source_key="open_icecat",
            source_url=source_url,
            title=title,
            brand=brand,
            category_slug="laptops-workstations",
            model_number=model_number,
            sku=model_number,
            gtin=gtin,
            region_code="IN",
            specifications=specs,
            raw_evidence={"icecat_id": general.get("IcecatId"), "release_date": general.get("ReleaseDate")},
            evidence_type="open_spec_catalog",
            extractor_used="json_api",
            source_type="open_spec_catalog",
            extraction_confidence=Decimal("0.920"),
        )

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = source
        start = time.monotonic()
        brand = intent.brand
        code = intent.model_number or intent.sku
        if not brand or not code:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="no_product_exists",
                reason="Open Icecat requires brand and product code/MPN for exact datasheet lookup.",
                latency_ms=int((time.monotonic() - start) * 1000),
            )
        params: dict[str, str] = {
            "UserName": self._username,
            "Language": "en",
            "Brand": brand,
            "ProductCode": code,
        }
        if settings.open_icecat_app_key.strip():
            params["app_key"] = settings.open_icecat_app_key.strip()
        url = "https://live.icecat.biz/api/"
        client = self._build_client()
        try:
            resp = await client.request(
                "GET",
                url,
                params=params,
                headers={"User-Agent": settings.discovery_bot_user_agent},
                allowed_content_types=("application/json", "text/json"),
                allow_404=True,
            )
            elapsed = int((time.monotonic() - start) * 1000)
            if resp.status_code == 404:
                return SourceDiscoveryBatch(
                    source_key=self.source_key,
                    status="no_product_exists",
                    reason=f"No Open Icecat datasheet found for {brand} {code}.",
                    latency_ms=elapsed,
                )
            if resp.status_code != 200:
                return SourceDiscoveryBatch(
                    source_key=self.source_key,
                    status="source_unavailable",
                    failure_classification="source_unavailable",
                    reason=f"Open Icecat returned HTTP {resp.status_code}.",
                    latency_ms=elapsed,
                )
            payload = json.loads(resp.body.decode("utf-8", errors="replace"))
            cand = self.parse_icecat_payload(
                payload,
                source_url=f"https://live.icecat.biz/api/?Brand={brand}&ProductCode={code}",
            )
            if cand is None:
                return SourceDiscoveryBatch(
                    source_key=self.source_key,
                    status="no_product_exists",
                    reason="Open Icecat payload lacked product datasheet fields.",
                    latency_ms=elapsed,
                )
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="succeeded",
                candidates=[cand],
                discovered_urls=[cand.source_url],
                latency_ms=elapsed,
            )
        except SafeHttpError as exc:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="source_unavailable",
                failure_classification=exc.code,
                reason=str(exc),
                latency_ms=int((time.monotonic() - start) * 1000),
            )
        except Exception as exc:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="extraction_failed",
                failure_classification="extraction_failed",
                reason=type(exc).__name__,
                latency_ms=int((time.monotonic() - start) * 1000),
            )


class WikidataProductAdapter:
    """Public CC0 Wikidata entity search for brand/model-family disambiguation (zero prices)."""

    source_key = "wikidata_catalog"

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
    ) -> None:
        self._transport = transport
        self._resolver = resolver

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = source
        start = time.monotonic()
        client = SafeHttpClient(
            provider_key=self.source_key,
            allowed_hosts=("www.wikidata.org",),
            read_timeout=6.0,
            max_bytes=524_288,
            max_retries=1,
            transport=self._transport,
            resolver=self._resolver,
        )
        try:
            resp = await client.request(
                "GET",
                "https://www.wikidata.org/w/api.php",
                params={
                    "action": "wbsearchentities",
                    "search": intent.search_phrases[0],
                    "language": "en",
                    "format": "json",
                    "limit": "3",
                },
                headers={"User-Agent": settings.discovery_bot_user_agent},
                allowed_content_types=("application/json",),
                allow_404=True,
            )
            elapsed = int((time.monotonic() - start) * 1000)
            if resp.status_code != 200:
                return SourceDiscoveryBatch(
                    source_key=self.source_key,
                    status="source_unavailable",
                    failure_classification="source_unavailable",
                    reason=f"Wikidata returned HTTP {resp.status_code}.",
                    latency_ms=elapsed,
                )
            results = json.loads(resp.body.decode("utf-8", errors="replace")).get("search") or []
            cands: list[DiscoveredCandidatePayload] = []
            urls: list[str] = []
            for row in results[:3]:
                if not isinstance(row, dict):
                    continue
                ent_id = str(row.get("id") or "").strip()
                label, _ = sanitize_untrusted_web_text(str(row.get("label") or ""), max_len=200)
                desc, _ = sanitize_untrusted_web_text(str(row.get("description") or ""), max_len=300)
                if not ent_id or not label:
                    continue
                # Only treat hardware/laptop/computer descriptions as relevant candidates
                if not any(kw in desc.lower() for kw in ("laptop", "computer", "notebook", "series", "brand")):
                    continue
                url = f"https://www.wikidata.org/wiki/{ent_id}"
                urls.append(url)
                cands.append(
                    DiscoveredCandidatePayload(
                        source_key=self.source_key,
                        source_url=url,
                        title=label,
                        brand=intent.brand,
                        raw_evidence={"wikidata_id": ent_id, "description": desc},
                        evidence_type="open_spec_catalog",
                        extractor_used="json_api",
                        source_type="open_spec_catalog",
                        extraction_confidence=Decimal("0.450"),
                    )
                )
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="succeeded" if cands else "no_product_exists",
                candidates=cands,
                discovered_urls=urls,
                latency_ms=elapsed,
            )
        except SafeHttpError as exc:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="source_unavailable",
                failure_classification=exc.code,
                reason=str(exc),
                latency_ms=int((time.monotonic() - start) * 1000),
            )
        except Exception as exc:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="extraction_failed",
                failure_classification="extraction_failed",
                reason=type(exc).__name__,
                latency_ms=int((time.monotonic() - start) * 1000),
            )


class SitemapDiscoveryAdapter:
    """Discovers candidate product URLs from explicitly permitted public XML sitemaps."""

    source_key = "manufacturer_sitemap"

    def __init__(
        self,
        *,
        sitemap_urls: tuple[str, ...] = (),
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
    ) -> None:
        self._sitemap_urls = sitemap_urls
        self._transport = transport
        self._resolver = resolver

    @staticmethod
    def parse_sitemap_urls(xml_text: str, *, query_tokens: list[str], limit: int = 10) -> list[str]:
        try:
            root = ET.fromstring(xml_text)
        except ET.ParseError:
            return []
        found: list[str] = []
        for elem in root.iter():
            if elem.tag.endswith("loc") and elem.text:
                loc = elem.text.strip()
                lower_loc = loc.lower()
                if query_tokens and (
                    all(tok in lower_loc for tok in query_tokens)
                    or sum(1 for tok in query_tokens if tok in lower_loc) >= max(1, len(query_tokens) - 1)
                ):
                    found.append(loc)
                if len(found) >= limit:
                    break
        return found

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        start = time.monotonic()
        if not self._sitemap_urls or not source.allowed_hosts:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="source_unavailable",
                failure_classification="source_unavailable",
                reason="No permitted manufacturer sitemap URLs allowlisted.",
                latency_ms=int((time.monotonic() - start) * 1000),
            )
        tokens = [
            tok for tok in intent.normalized_query.split() if len(tok) >= 3 and tok not in {"laptop", "india"}
        ]
        discovered: list[str] = []
        for sm_url in self._sitemap_urls:
            ok, reason = await is_source_url_permitted(
                source, sm_url, transport=self._transport, resolver=self._resolver
            )
            if not ok:
                continue
            client = SafeHttpClient(
                provider_key=self.source_key,
                allowed_hosts=tuple(source.allowed_hosts),
                read_timeout=8.0,
                max_bytes=2_097_152,
                max_retries=1,
                transport=self._transport,
                resolver=self._resolver,
            )
            try:
                resp = await client.request(
                    "GET",
                    sm_url,
                    headers={"User-Agent": settings.discovery_bot_user_agent},
                    allowed_content_types=("application/xml", "text/xml", "application/octet-stream"),
                    allow_404=True,
                )
                if resp.status_code == 200:
                    discovered.extend(
                        self.parse_sitemap_urls(
                            resp.body.decode("utf-8", errors="replace"),
                            query_tokens=tokens,
                            limit=10,
                        )
                    )
            except SafeHttpError:
                continue
        dedup_urls = list(dict.fromkeys(discovered))[:10]
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status="succeeded" if dedup_urls else "no_product_exists",
            discovered_urls=dedup_urls,
            latency_ms=int((time.monotonic() - start) * 1000),
        )


class PermittedWebPageAdapter:
    """Static-first permitted web extractor with Playwright fallback for JS-rendered pages."""

    def __init__(
        self,
        source_key: str = "permitted_structured_web",
        *,
        candidate_urls: tuple[str, ...] = (),
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
        pool: BrowserExtractionPool | None = None,
        use_browser_fallback: bool = True,
        check_remote_robots: bool = True,
    ) -> None:
        self.source_key = source_key
        self._candidate_urls = candidate_urls
        self._transport = transport
        self._resolver = resolver
        self._pool = pool or browser_pool
        self._use_browser_fallback = use_browser_fallback
        self._check_remote_robots = check_remote_robots

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = intent
        start = time.monotonic()
        if not self._candidate_urls:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="no_product_exists",
                reason="No permitted candidate URLs supplied.",
                latency_ms=int((time.monotonic() - start) * 1000),
            )
        candidates: list[DiscoveredCandidatePayload] = []
        browser_used = False
        browser_failed = False
        last_failure: str | None = None
        last_reason: str | None = None

        for url in self._candidate_urls[:5]:
            ok, reason = await is_source_url_permitted(
                source,
                url,
                check_remote_robots=self._check_remote_robots,
                transport=self._transport,
                resolver=self._resolver,
            )
            if not ok:
                last_failure = "access_prohibited"
                last_reason = reason
                continue

            extracted = None
            html_fetched = False
            if not source.browser_required:
                client = SafeHttpClient(
                    provider_key=self.source_key,
                    allowed_hosts=tuple(source.allowed_hosts),
                    read_timeout=8.0,
                    max_bytes=settings.open_world_max_page_bytes,
                    max_retries=1,
                    transport=self._transport,
                    resolver=self._resolver,
                )
                try:
                    resp = await client.request(
                        "GET",
                        url,
                        headers={"User-Agent": settings.discovery_bot_user_agent},
                        allowed_content_types=("text/html", "application/xhtml+xml"),
                        allow_404=True,
                    )
                    html_fetched = True
                    extracted = extract_product_from_html(
                        resp.body.decode("utf-8", errors="replace"),
                        source_url=url,
                        status_code=resp.status_code,
                        browser_rendered=False,
                    )
                    if extracted.waf_blocked:
                        last_failure = "access_prohibited"
                        last_reason = "WAF or CAPTCHA challenge detected; aborted without bypass."
                        continue
                except SafeHttpError as exc:
                    last_failure = exc.code
                    last_reason = str(exc)

            needs_browser = source.browser_required or (
                self._use_browser_fallback
                and (not html_fetched or (extracted is not None and not extracted.title))
            )
            if needs_browser and settings.open_world_browser_enabled:
                browser_used = True
                try:
                    bf = await self._pool.fetch_rendered_html(
                        url,
                        allowed_hosts=tuple(source.allowed_hosts),
                        resolver=self._resolver,
                    )
                    extracted = extract_product_from_html(
                        bf.html, source_url=bf.final_url, status_code=bf.status_code, browser_rendered=True
                    )
                except BrowserExtractionError as exc:
                    browser_failed = True
                    last_failure = exc.classification
                    last_reason = str(exc)
                    continue

            if extracted is None or not extracted.title:
                last_failure = "extraction_failed"
                last_reason = "No structured product title found."
                continue

            primary_offer = next(
                (o for o in extracted.raw_offers if not o.is_family_level_price and o.selling_price is not None),
                None,
            )
            host = urlsplit(url).hostname or source.domain
            candidates.append(
                DiscoveredCandidatePayload(
                    source_key=source.source_key,
                    source_url=url,
                    title=extracted.title,
                    brand=extracted.brand,
                    category_slug="laptops-workstations",
                    model_number=extracted.model_number,
                    sku=extracted.sku,
                    gtin=extracted.gtin,
                    region_code="IN",
                    specifications=dict(extracted.specifications),
                    raw_evidence={
                        "stages_used": list(extracted.stages_used),
                        "injection_detected": extracted.injection_detected,
                        "description": extracted.description,
                    },
                    evidence_type=extracted.evidence_type,
                    extractor_used=extracted.extractor_used,
                    source_type=(
                        "manufacturer_public" if source.source_category == "manufacturer" else "structured_web"
                    ),
                    extraction_confidence=extracted.confidence,
                    offer=primary_offer,
                    seller_name=source.display_name if primary_offer else None,
                    seller_domain=host if primary_offer else None,
                )
            )

        elapsed = int((time.monotonic() - start) * 1000)
        if candidates:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="succeeded",
                candidates=candidates,
                discovered_urls=[c.source_url for c in candidates],
                latency_ms=elapsed,
                browser_used=browser_used,
                browser_failed=browser_failed,
            )
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status=last_failure or "no_product_exists",
            failure_classification=last_failure or "no_product_exists",
            reason=last_reason or "No valid candidates extracted.",
            latency_ms=elapsed,
            browser_used=browser_used,
            browser_failed=browser_failed,
        )


class BraveSearchAdapter:
    """Optional Brave Search API URL/MPN resolver (disabled unless BRAVE_SEARCH_API_KEY set)."""

    source_key = "brave_search_api"

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        resolver: DnsResolver | None = None,
    ) -> None:
        self._transport = transport
        self._resolver = resolver

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = source
        if not settings.brave_search_api_key.strip():
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="source_unavailable",
                failure_classification="approval_required",
                reason="BRAVE_SEARCH_API_KEY not configured.",
            )
        start = time.monotonic()
        client = SafeHttpClient(
            provider_key=self.source_key,
            allowed_hosts=("api.search.brave.com",),
            read_timeout=6.0,
            max_bytes=524_288,
            max_retries=0,
            transport=self._transport,
            resolver=self._resolver,
        )
        try:
            resp = await client.request(
                "GET",
                "https://api.search.brave.com/res/v1/web/search",
                params={"q": intent.search_phrases[0], "count": "5", "country": "IN"},
                headers={"X-Subscription-Token": settings.brave_search_api_key.strip()},
                allowed_content_types=("application/json",),
                allow_404=True,
            )
            elapsed = int((time.monotonic() - start) * 1000)
            if resp.status_code != 200:
                return SourceDiscoveryBatch(
                    source_key=self.source_key,
                    status="source_unavailable",
                    failure_classification="source_unavailable",
                    reason=f"Brave Search returned HTTP {resp.status_code}.",
                    latency_ms=elapsed,
                    estimated_cost_usd=Decimal("0.005000"),
                )
            raw_web = json.loads(resp.body.decode("utf-8", errors="replace")).get("web") or {}
            results = raw_web.get("results") or []
            urls = [str(r["url"]) for r in results if isinstance(r, dict) and r.get("url")]
            # ToS: transient URL resolution ONLY — never persist raw search snippets as offers/DB rows.
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="succeeded" if urls else "no_product_exists",
                discovered_urls=urls[:5],
                latency_ms=elapsed,
                estimated_cost_usd=Decimal("0.005000"),
            )
        except SafeHttpError as exc:
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="source_unavailable",
                failure_classification=exc.code,
                reason=str(exc),
                latency_ms=int((time.monotonic() - start) * 1000),
            )


class SearXNGSearchAdapter:
    """Optional self-hosted SearXNG metasearch URL resolver (disabled unless SEARXNG_BASE_URL set)."""

    source_key = "searxng_search"

    async def discover(self, source: DiscoverySource, intent: DiscoveryIntent) -> SourceDiscoveryBatch:
        _ = (source, intent)
        if not settings.searxng_base_url.strip():
            return SourceDiscoveryBatch(
                source_key=self.source_key,
                status="source_unavailable",
                failure_classification="source_unavailable",
                reason="SEARXNG_BASE_URL not configured.",
            )
        return SourceDiscoveryBatch(
            source_key=self.source_key,
            status="source_unavailable",
            failure_classification="source_unavailable",
            reason="SearXNG host must be explicitly allowlisted and reviewed before live activation.",
        )


def build_default_open_world_adapters() -> dict[str, OpenWorldSourceAdapter]:
    """Instantiate default compliant adapters for the Open-World Discovery orchestrator."""
    from app.modules.discovery.open_world.live_adapters import (
        AppleIndiaStoreAdapter,
        AsusIndiaCatalogAdapter,
        ExaOfficialSearchAdapter,
        SerpApiIndiaShoppingAdapter,
        SerperIndiaShoppingAdapter,
        TavilyOfficialSearchAdapter,
    )

    return {
        "apple_india": AppleIndiaStoreAdapter(),
        "asus_india_catalog": AsusIndiaCatalogAdapter(),
        "exa_search_api": ExaOfficialSearchAdapter(),
        "tavily_search_api": TavilyOfficialSearchAdapter(),
        "serpapi_shopping_in": SerpApiIndiaShoppingAdapter(),
        "serper_shopping_in": SerperIndiaShoppingAdapter(),
        "open_icecat": OpenIcecatAdapter(),
        "wikidata_catalog": WikidataProductAdapter(),
        "manufacturer_sitemap": SitemapDiscoveryAdapter(),
        "permitted_structured_web": PermittedWebPageAdapter(source_key="permitted_structured_web"),
        "playwright_permitted_browser": PermittedWebPageAdapter(
            source_key="playwright_permitted_browser", use_browser_fallback=True
        ),
        "brave_search_api": BraveSearchAdapter(),
        "searxng_search": SearXNGSearchAdapter(),
    }
