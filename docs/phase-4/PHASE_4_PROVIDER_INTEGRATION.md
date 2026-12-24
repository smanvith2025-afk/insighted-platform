# InsightEd — Phase 4 Provider Integration & Adapter Architecture

**Document Status**: Checkpoint 4B Implemented on `feat/phase-4-discovery-pricing` (All providers disabled by default; mocked contract tests verified, live external verification pending API key registration)  
**Date**: `2026-12-24`  
**Policy**: Provider-independent adapter pattern via `SafeHttpClient`; zero unauthorized scraping; zero WAF/CAPTCHA bypass; Tier-2/Tier-3 stubs strictly disabled without explicit approval and credentials.

---

## 1. Abstract Provider Interface (`ProductPriceProvider`)

Every external or internal data source implements a common async Python protocol inside `backend/app/modules/pricing/providers/base.py`:

```python
class ProviderCapabilities(BaseModel):
    supports_live_price: bool
    supports_stock: bool
    supports_shipping_cost: bool
    supports_mpn_lookup: bool
    supports_isbn_lookup: bool
    supports_specs: bool
    supports_images: bool
    default_currency: str  # ISO 4217
    source_type: Literal[
        "official_api",
        "affiliate_feed",
        "campus_store_feed",
        "open_library",
        "community_verified",
    ]

class ProductPriceProvider(Protocol):
    provider_key: str
    def capabilities(self) -> ProviderCapabilities: ...
    async def search(self, query: str, *, limit: int = 20) -> list[RawProviderItem]: ...
    async def fetch_by_identifier(self, id_type: str, value: str) -> RawProviderItem | None: ...
    async def fetch_offer(self, external_item_id: str) -> RawProviderOffer | None: ...
    async def health_check(self) -> ProviderHealthStatus: ...
```

### Design Invariants
1. **Strict DTO Isolation**: Raw provider JSON never leaks outside the adapter; adapters return typed, HTML-stripped `RawProviderItem` / `RawProviderOffer` DTOs.
2. **No Credentials in Code or DB**: Adapters read credentials strictly from environment variables via `credentials_env_prefix` (e.g., `DIGIKEY_CLIENT_ID`, `DIGIKEY_CLIENT_SECRET`).
3. **SSRF-Safe HTTP Client**: Every outbound call uses a single shared `SafeHttpClient` enforcing HTTPS, host allowlist from `provider_configs.allowed_hosts`, post-DNS public-IP validation, `timeout=8.0s`, `max_bytes=2MB`, and redirect re-validation.
4. **No Scraping Adapters**: Any request for a store lacking an authorized API/feed (e.g., Robu.in, Evelta, ElectronicsComp) routes only through `partner_csv` or `community_report`.

---

## 2. Diagram — Provider Integration & Adapter Architecture

```mermaid
flowchart LR
    Orchestrator["S4 Sync & Lookup\nOrchestrator"] --> Registry["Provider Registry\n(reads provider_configs)"]
    Registry --> Guard["Resilience Layer\n(CB + Token Bucket + Daily Quota + SSRF Guard)"]

    subgraph Tier1["Tier 1 — Enabled in MVP (Free & Authorized)"]
        DK["DigiKeyV4Adapter\n(OAuth2, IN/INR)"]
        MS["MouserAdapter\n(API Key, mouser.in)"]
        E14["Element14Adapter\n(API Key, in.element14.com)"]
        OL["OpenLibraryAdapter\n(No Key, Metadata Only)"]
        CSV["PartnerCSVAdapter\n(Admin MoU Upload)"]
        COM["CommunityReportAdapter\n(Verified Student POST)"]
    end

    subgraph Tier2["Tier 2 — Stubs Only (DISABLED)"]
        AMZ["AmazonCreatorsAdapter\n(30d Sales Cliff)"]
        FLK["FlipkartAffiliateAdapter\n(20 RPS / 10h Feeds)"]
        AGG["Admitad/CuelinksAdapter\n(Snapshot Feeds)"]
    end

    subgraph Tier3["Tier 3 — Paid Stubs (DISABLED)"]
        SERP["SerpApiShoppingAdapter\n(gl=in, Paid)"]
        KPA["KeepaAdapter\n(amazon.in, Paid)"]
    end

    Guard --> DK
    Guard --> MS
    Guard --> E14
    Guard --> OL
    Orchestrator --> CSV
    Orchestrator --> COM
    Guard -. "is_enabled=false" .-> AMZ
    Guard -. "is_enabled=false" .-> FLK
    Guard -. "is_enabled=false" .-> AGG
    Guard -. "is_enabled=false" .-> SERP
    Guard -. "is_enabled=false" .-> KPA

    DK --> Norm["RawProviderItem/Offer\nNormalizer & Identity Pipeline"]
    MS --> Norm
    E14 --> Norm
    OL --> Norm
    CSV --> Norm
    COM --> Norm
```

---

## 3. Per-Provider Integration Specifications

| `provider_key` | Tier | Auth Env Prefix | Allowed Hosts | RPM / Daily Quota | Default `live_ttl_minutes` | Sync Tier |
|---|---|---|---|---|---|---|
| `digikey_v4` | `tier1_free` | `DIGIKEY_` | `api.digikey.com` | 120 RPM / 1,000 day | `15` | On-demand + Tier B daily |
| `mouser_in` | `tier1_free` | `MOUSER_` | `api.mouser.com` | 30 RPM / 1,000 day | `15` | On-demand + Tier B daily |
| `element14_in` | `tier1_free` | `ELEMENT14_` | `api.element14.com` | Conservative 10 RPM / 500 day (tune per trade key) | `15` | On-demand + Tier B daily |
| `open_library` | `tier1_free` | None (`OPENLIB_USER_AGENT`) | `openlibrary.org`, `covers.openlibrary.org` | 60 RPM (1 req/s polite) / N/A | N/A (metadata only) | On-demand + bulk seed |
| `partner_csv` | `tier1_free` | None (admin upload) | Local/none | Admin-triggered | `0` (always `cached` unless real-time API) | Manual / scheduled |
| `community_report` | `tier1_free` | None (user session) | N/A | 10 submissions/student/day | N/A (`community_verified`) | Event-driven |
| `amazon_creators` | `tier2_affiliate` | `AMAZON_CREATORS_` | Regional Amazon API host *(verify at activation)* | 60 RPM / 8,640 day initial | `15` | **DISABLED** |
| `flipkart_affiliate` | `tier2_affiliate` | `FLIPKART_AFF_` | `affiliate-api.flipkart.net` | 20 RPS cap (throttled conservatively) | `15` (API) / `0` (10h feed) | **DISABLED** |
| `affiliate_network` | `tier2_affiliate` | `AFFNET_` | Per-network feed host | Daily snapshot | `0` (snapshot → `cached`) | **DISABLED** |
| `serpapi_shopping` | `tier3_paid` | `SERPAPI_` | `serpapi.com` | Plan-capped | `0` (search snapshot) | **DISABLED** |
| `keepa_amazon` | `tier3_paid` | `KEEPA_` | `api.keepa.com` | 20 tokens/min | `15` | **DISABLED** |

*(For `digikey_v4`, mandatory request headers: `X-DIGIKEY-Locale-Site: IN`, `X-DIGIKEY-Locale-Currency: INR`, `X-DIGIKEY-Locale-Language: en`.)*

---

## 4. Resilience, Rate Limiting & Quota Accounting

### 4.1 Redis Key Schema (Bounded TTLs)
- `prov:rpm:{provider_key}:{minute_bucket}` → atomic `INCR` with `EXPIRE 120` (sliding/fixed-window RPM gate).
- `prov:quota:{provider_key}:{YYYY-MM-DD_UTC}` → atomic `INCR` with `EXPIRE 172800` (hard daily quota stop at **95%** safety margin so reserve stays available for admin health checks / urgent refreshes!).
- `prov:cb:{provider_key}:state` → `closed | open | half_open`.
- `prov:cb:{provider_key}:failures` → consecutive transient failure counter (trips `open` at `5` failures; cooldown `15 min` before `half_open` probe).
- `prov:offer_cache:{variant_id}:{provider_key}` → JSON cached summary with `TTL = live_ttl_minutes * 60`.

### 4.2 Retry & Timeout Policy
- **Fast HTTP User Path (On-Demand Refresh)**: `timeout=4s`, **0 automatic retries** (never block a student's browser waiting on exponential backoff). On timeout/429/5xx, immediately return last DB snapshot marked `cached` (or `unavailable` if none exists) and optionally enqueue an async Celery refresh.
- **Celery Background Path (`pricing_sync` queue)**: `timeout=8s`, up to **3 retries** with exponential backoff + jitter (`2s`, `8s`, `30s`) honoring `Retry-After` headers on HTTP `429`. Hard errors (`400`, `401`, `403`, `404`) do **not** retry; `401`/`403` trip an immediate admin alert and open the circuit breaker to prevent account bans.

### 4.3 Celery Queue Isolation & Beat Schedule
Dedicated queue `pricing_sync` keeps slow external HTTP syncs isolated from S1/S2 email/cleanup tasks:
- **Implemented in Phase 4B**:
  - `run_provider_sync` (on-demand admin sync on `pricing_sync`, `soft_time_limit=120s`, `time_limit=150s`, retries only on transient errors with `is_final_attempt` finalization).
  - **Hourly (minute `:15`)**: `scheduled_provider_sync_dispatch` (safe no-op returning `dispatched: 0` while all providers remain disabled).
- **Deferred to Phase 4C (NOT implemented in Phase 4B)**:
  - **Every 15 min**: `sweep_expired_offers` (pure DB SQL — transitions offers past `expires_at` to `is_active=false`, recomputes `freshness_tier`).
  - **Every 30 min**: `evaluate_price_alerts` (pure DB SQL on newly updated `live` / verified recent offers).
  - **Twice daily (off-peak IST)**: `sync_tier_b_watchlisted`.
  - **Weekly**: `sync_tier_c_catalog`.

> **Cancellation & Worker-Crash Limitation**: Cooperative cancellation (`prov:sync_cancel:{sync_run_id}`) is checked between pages/identifier calls and during per-item ingestion loops. Hard `SIGKILL` / OOM worker crashes leave the last `status='running'` row until a future stale-run reaper (planned for Phase 4C/10) or manual admin cleanup resets it.

### 4.4 Outage & Graceful Degradation
- **One provider down**: Circuit breaker isolates only that `provider_key`; all other providers continue normally.
- **All providers down**: Product search, spec comparison, EMI calculator, budget planner, watchlists, and cached offer browsing continue working fully from PostgreSQL with honest `cached` / `stale_gt_7d` / `unavailable` badges.
- **Partner CSV feed validation**: Atomic dry-run mode (mirrors Phase 3 S2 curriculum import pattern) validates headers, UTF-8, formula-injection prefixes, HTTPS URLs, ISBN/GTIN check digits, and identity fingerprints before committing any rows.

---

## 5. Checkpoint 4B Verified Official Contracts, Activation & Live vs Mocked Status

*(All facts verified against official documentation on `2026-12-24`. No live credentials were registered or called during Checkpoint 4B.)*

| Provider | Verified Official Endpoint(s) | Auth & Required Env Vars | Verified Quota / Policy | Mocked Test Status | Live API Verification |
|---|---|---|---|---|---|
| **`digikey_v4`** | `POST /v1/oauth2/token`, `POST /products/v4/search/keyword`, `GET /products/v4/search/{part}/productdetails` | 2-legged OAuth2 (`DIGIKEY_CLIENT_ID`, `DIGIKEY_CLIENT_SECRET`); headers `X-DIGIKEY-Locale-Site: IN`, `Language: en`, `Currency: INR` | 120 RPM / 1,000 req/day standard tier (95% cap = 950/day) | **Verified (mocked)** | **Pending credentials** |
| **`mouser_in`** | `POST /api/v1/search/keyword`, `POST /api/v1/search/partnumber` | Query `apiKey` (`MOUSER_API_KEY`, scrubbed from logs/errors) | 30 RPM / 1,000 req/day free tier (max 50 results/call; 95% cap = 950/day) | **Verified (mocked)** | **Pending approval/key** |
| **`element14_in`** | `GET /catalog/products` (`versionNumber=1.5`, `storeInfo.id=in.element14.com`) | Query `callInfo.apiKey` (`ELEMENT14_API_KEY`, scrubbed) | Free courtesy allowance (exact RPM not published; conservatively capped 10 RPM / 500 day) | **Verified (mocked)** | **Pending partner key** |
| **`open_library`** | `GET /search.json`, `GET /isbn/{isbn}.json` | No API key; custom `User-Agent` required (`OPEN_LIBRARY_USER_AGENT`) | ~1 req/s unidentified, ~3 req/s identified with contact email; metadata only (no prices/stock) | **Verified (mocked)** | **Not invoked in 4B** |
| **`partner_csv`** | Admin upload `POST /api/v1/admin/providers/partner-csv/import` | `platform_admin` JWT + CSRF (max 5 MB, UTF-8 CSV/JSON) | Admin-triggered; `live_ttl_minutes=0` | **Verified (real DB/API)** | **N/A (local upload)** |
| **Tier-2 / Tier-3 stubs** (`amazon_creators`, `flipkart_affiliate`, `affiliate_network`, `serpapi_shopping`, `keepa_amazon`) | Disabled stubs only (`DisabledProviderStub`) | Prefix env vars checked only for `credentials_configured` boolean | Blocked from enabling in Phase 4B | **Verified (refusal)** | **Deferred / Disabled** |

### Activation Procedure (When Ready)
1. Register developer credentials directly with the distributor portal; place values strictly in `.env` (never DB or Git).
2. Restart `backend` and `celery-worker` so environment variables load.
3. Verify `credentials_configured: true` via `GET /api/v1/admin/providers`.
4. Enable one provider at a time via `PATCH /api/v1/admin/providers/{provider_key}` with `{"is_enabled": true}`.
5. Trigger a bounded test sync via `POST /api/v1/admin/providers/{provider_key}/sync` (`max_pages: 1`, `page_size: 5`) and inspect `/api/v1/admin/providers/sync-runs` plus `/api/v1/admin/data-quality/quarantine`.

### Official Documentation Links
- Digi-Key Developer Portal: https://developer.digikey.com/
- Mouser Search API: https://www.mouser.com/api-hub/
- Element14 / Farnell Partner API: https://partner.element14.com/
- Open Library API Policy & Docs: https://openlibrary.org/developers/api

### Architectural Note (`ADR-020` — `SafeHttpClient`)
All outbound provider calls flow through `backend/app/core/safe_http.py`, combining exact host allowlisting, HTTPS-only port 443 enforcement, post-DNS public-IP validation, `_SsrfSafeNetworkBackend` socket-level IP pinning (defeating TOCTOU DNS rebinding while keeping TLS SNI verification), hop-by-hop redirect re-validation with cross-host sensitive-header stripping, streaming `max_bytes` ceilings, `Content-Type` allowlisting, and URL/text secret redaction.
