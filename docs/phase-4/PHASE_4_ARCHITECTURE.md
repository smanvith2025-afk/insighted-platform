# InsightEd — Phase 4 System Architecture

**Document Status**: Planning Draft (No Implementation Authorized)  
**Date**: `2026-12-24`  
**Baseline**: Modular Monolith (`ADR-001`), 13 Bounded Modules (`S1`–`S13`), Python `3.12`, FastAPI, Next.js `15.5.31`, PostgreSQL `16`, Redis `7`, Celery Worker + Beat.

---

## 1. Architectural Strategy & Module Boundaries

Phase 4 extends the existing **modular monolith** without introducing microservices, message brokers beyond Redis, or separate search clusters (critical for the 16 GB RAM workstation budget).

### Bounded Modules Touched in Phase 4
| Module | Directory | Phase 4 Role | Phase 3 Dependency |
|---|---|---|---|
| **S3 — Product Discovery** | `backend/app/modules/discovery/` | Categories, brands, canonical products, variants, media, deterministic NL query parser, PG hybrid lexical search (`tsvector` + `pg_trgm`), identity-resolution orchestrator & quarantine admin API | Reads `S1` user context & `S2` `academic_resources` (read-only) |
| **S4 — Seller & Price Intelligence** | `backend/app/modules/pricing/` | Provider adapter registry (`ProductPriceProvider`), Tier-1 adapters (Digi-Key v4, Mouser, Element14, Open Library, Partner CSV, Community Report), SSRF guard, circuit breaker, TAC normalizer, 4-winner comparison engine, append-only `price_history`, conflict logging, Celery sync tasks | Reads `S1` verified student flag for community price submissions |
| **S6 — Product Specifications** | `backend/app/modules/specifications/` | Normalized typed `product_specifications`, provenance (`source_provenance`), side-by-side spec comparison engine (`#28`) | None |
| **S10 — Budget Planning** | `backend/app/modules/budget/` | Pure deterministic EMI calculator (`#16`), semester budget shopping planner (`#17`), student watchlist (`student_watchlists`) | Reads `S2` `student_checklist_items` & `S4` TAC summaries |
| **S12 — Notifications** | `backend/app/modules/notifications/` | Price-drop alert rules (`price_alerts`), threshold evaluation on verified price observations, cooldown gating, in-app + optional dev email outbox delivery | Reads `S1` user preferences & consent flags |

**Untouched core modules**: `S1` (`identity` — reused as-is; DPDP erasure hook extended cleanly in implementation to cascade `student_watchlists`/`price_alerts`), `S2` (`academic` — reused as-is; reads existing `academic_resources.product_id`), `S5` (Phase 5), `S7` (Phase 6), `S8`/`S9` (Phase 7), `S11` (Phase 8), `S13` (analytics hooks only).

---

## 2. Diagram 1 — Overall Phase 4 Architecture

```mermaid
flowchart TB
    subgraph Client["Next.js 15 Frontend (React 19 + TypeScript)"]
        UI_Discover["/discover Search & Results"]
        UI_Product["/products/[slug] Variants, Offers & History"]
        UI_Watchlist["/watchlist & Alert Drawer"]
        UI_Budget["/budget Planner & EMI Calc"]
        UI_Compare["/compare Spec Diff"]
        UI_Admin["/admin/providers & /admin/data-quality"]
    end

    subgraph API["FastAPI Modular Monolith (/api/v1)"]
        Auth["S1 Identity & RBAC (Phase 3)"]
        Acad["S2 Academic Context (Phase 3)"]
        S3["S3 Discovery & Query Parser"]
        S4["S4 Pricing, Adapters & Comparison"]
        S6["S6 Specs & Provenance"]
        S10["S10 Budget, EMI & Watchlist"]
        S12["S12 Price Alerts & Notifications"]
    end

    subgraph Workers["Celery Workers & Beat (pricing_sync queue)"]
        Beat["Celery Beat Scheduler"]
        SyncTask["Incremental Provider Sync"]
        ExpireTask["Expired Offer Sweep"]
        AlertTask["Price-Drop Alert Evaluator"]
    end

    subgraph Data["Existing Docker Data Services (6 Containers Total)"]
        PG[("PostgreSQL 16 (51 -> 56 tables)\npg_trgm + tsvector + BRIN")]
        Redis[("Redis 7\nCache + Rate Limits + Circuit Breakers + Broker")]
    end

    subgraph External["Authorized External Providers (SSRF-Guarded)"]
        DK["Digi-Key API v4 (IN/INR)"]
        MS["Mouser Search API"]
        E14["Element14 India API"]
        OL["Open Library API (Books)"]
        T2["Tier-2/3 Stubs (DISABLED in MVP)\nAmazon, Flipkart, SerpApi, Keepa"]
    end

    UI_Discover --> S3
    UI_Product --> S3
    UI_Product --> S4
    UI_Product --> S6
    UI_Watchlist --> S10
    UI_Watchlist --> S12
    UI_Budget --> S10
    UI_Compare --> S6
    UI_Admin --> S4
    UI_Admin --> S3

    S3 --> Acad
    S3 --> Auth
    S4 --> Auth
    S10 --> Acad
    S10 --> S4
    S12 --> S4

    S3 --> PG
    S3 --> Redis
    S4 --> PG
    S4 --> Redis
    S6 --> PG
    S10 --> PG
    S12 --> PG

    Beat --> Redis
    Redis --> SyncTask
    Redis --> ExpireTask
    Redis --> AlertTask
    SyncTask --> S4
    ExpireTask --> S4
    AlertTask --> S12

    S4 --> DK
    S4 --> MS
    S4 --> E14
    S4 --> OL
    S4 -. "Disabled unless approved" .-> T2
```

---

## 3. Diagram 2 — Product Discovery & Deterministic Query Flow

```mermaid
flowchart LR
    Query["User Query\ne.g. 'multimeter under Rs 2000 true rms'"] --> Sanitize["Input Validation &\nControl-Char Strip"]
    Sanitize --> Parser["Deterministic NL Filter Parser\n(Regex + Category/Brand Lexicon)"]
    Parser --> Constraints["Structured Constraints\ncategory=multimeter, max_price=2000,\nkeywords='true rms'"]
    Constraints --> Context{"Authenticated\nStudent?"}
    Context -- "Yes" --> AcadBoost["Attach S2 Context\nbranch_id, semester, checklist links"]
    Context -- "No" --> CacheKey["Compute Redis Cache Key\n(filters + sort + page + role_scope)"]
    AcadBoost --> CacheKey
    CacheKey --> CacheCheck{"Redis Hit\n(TTL 5m)?"}
    CacheCheck -- "Yes" --> Hydrate["Return Cached Search DTO"]
    CacheCheck -- "No" --> PGSearch["PostgreSQL 16 Hybrid Query\ntsvector @@ plainto_tsquery\n+ pg_trgm similarity fallback\n+ facet filters + academic boost"]
    PGSearch --> PriceAttach["Attach Active Best Offer Summary\n(price_state, freshness_tier, TAC)"]
    PriceAttach --> CacheStore["Store in Redis (5m TTL)"]
    CacheStore --> Hydrate
    Hydrate --> Response["JSON SearchResponse\n(items, parsed_filters, facets,\npagination, data_notices)"]
```

---

## 4. Diagram 3 — Error Handling & Provider Resilience Pipeline

```mermaid
flowchart TD
    Req["Outbound Provider Request\n(On-Demand or Celery Task)"] --> Flag{"provider_configs\n.is_enabled == true?"}
    Flag -- "No" --> Skip["Skip Provider (Log reason='disabled')"]
    Flag -- "Yes" --> CB{"Redis Circuit Breaker\nState?"}
    CB -- "OPEN (cooldown active)" --> Fallback["Return Last Cached DB Snapshot\n(price_state='cached' or 'unavailable')"]
    CB -- "HALF_OPEN (single probe)" --> Quota
    CB -- "CLOSED" --> Quota{"Daily Quota & RPM\nToken Available?"}
    Quota -- "Exhausted" --> QuotaFallback["Defer Sync / Serve Cached Snapshot\nEmit metric='provider_quota_exhausted'"]
    Quota -- "OK" --> SSRF["SSRF Host Allowlist &\nDNS Public-IP Validation"]
    SSRF -- "Blocked" --> AuditSec["Log Security Event &\nAbort Request"]
    SSRF -- "Allowed" --> Call["HTTPS Request\n(timeout=8s, max_bytes=2MB, no blind redirects)"]
    Call -- "200 OK" --> Parse["Validate Schema & Normalize"]
    Parse --> CBReset["Reset CB Failure Counter\nRecord Sync Metrics"]
    Call -- "429 Rate Limited" --> Backoff["Respect Retry-After / Exp Backoff + Jitter\n(max 3 retries in Celery; 0 retries in HTTP path)"]
    Call -- "5xx / Timeout / ConnError" --> Trip{"Consecutive Failures\n>= threshold (5)?"}
    Backoff --> QuotaFallback
    Trip -- "Yes" --> OpenCB["Set CB = OPEN (cooldown=15m)\nWrite structured warning log"]
    Trip -- "No" --> IncFail["Increment Failure Counter"]
    OpenCB --> Fallback
    IncFail --> Fallback
```

---

## 5. Memory & Infrastructure Budget (16 GB RAM Workstation)

Phase 4 **must not add new Docker containers**. It reuses the existing 6-container Phase 2/3 stack (~440.3 MiB observed post-Phase-3 idle/light load):

| Container | Role in Phase 4 | Memory Consideration |
|---|---|---|
| `postgres` | Stores 56 tables + `tsvector` GIN + `pg_trgm` GIN + `price_history` BRIN | Fits comfortably in existing limit; BRIN index on `price_history.observed_at` is tiny vs B-tree |
| `redis` | Query cache (5m), offer live cache (15m), token-bucket RPM, daily quota counters, circuit breakers, Celery broker | Strict key TTLs + `maxmemory-policy` keeps usage bounded |
| `backend` | Runs S3/S4/S6/S10/S12 API endpoints | Async `httpx` with bounded connection pool & 8s timeouts |
| `celery_worker` | Consumes `default` + `pricing_sync` queues | Concurrency capped (e.g., 2 workers on dev) to stay well under memory limit |
| `celery_beat` | Schedules Tier B/C syncs, offer expiry sweep, alert check | Minimal footprint |
| `frontend` | Serves 12 new routes / inline modules | Recharts already planned / verify dependency before adding in 4D |

**Explicitly avoided in Phase 4**: Elasticsearch / OpenSearch / Meilisearch (saves 1–4 GB RAM), Kafka / RabbitMQ, separate time-series DB (TimescaleDB/InfluxDB), separate vector DB (deferred to Phase 7 `pgvector` inside PostgreSQL).

---

## 6. Proposed Phase 4 Architecture Decision Records (ADRs)

*(Draft proposals — require user approval before Phase 4 implementation and promotion into `docs/TECHNICAL_DECISIONS.md`.)*

### ADR-015: PostgreSQL Hybrid Lexical Search (`tsvector` + `pg_trgm`) Over Dedicated Search Engine
- **Decision**: Use PostgreSQL 16 generated `tsvector` + GIN index paired with existing `pg_trgm` trigram similarity for Phase 4 search.
- **Why**: Zero extra container, fits 16 GB RAM host, handles <100k variants at sub-100ms query latency, preserves ACID filtering against offers and academic links.
- **Revisit Trigger**: Catalog > 250k variants or p95 search latency consistently > 350ms after index tuning.

### ADR-016: Per-Provider Configurable Freshness TTLs (Default 15m for Real-Time APIs)
- **Decision**: Store `live_ttl_minutes` per row in `provider_configs` instead of hardcoding `15 minutes` across the codebase.
- **Why**: Official distributor APIs support 15m on-demand live caching; partner CSV feeds may legitimately refresh daily and should always expose `cached` state rather than false `live`.
- **Revisit Trigger**: Onboarding a webhook/streaming partner feed.

### ADR-017: Deterministic `sku_fingerprint` + Mandatory Quarantine for Ambiguous External Matches
- **Decision**: Auto-merge external seller items **only** on `exact_match` (verified hard identifiers + category differentiators). Route `probable_match` and `insufficient_evidence` into `seller_product_mappings` quarantine for admin resolution.
- **Why**: Silent mis-merging corrupts price history and student trust far more severely than missing a secondary offer.

### ADR-018: Segregated Deterministic 4-Winner Comparison (No Opaque AI Ranking)
- **Decision**: Compute `cheapest`, `best_value`, `most_reliable`, and `within_budget` separately using transparent arithmetic (`TAC`) and documented weights, strictly isolating `new` from `refurbished`/`used`.
- **Why**: Students need to see the trade-off between lowest price and reliable/fresh seller without black-box scoring.

### ADR-019: Zero-Fabrication Historical Data & Explicit Unknown Shipping
- **Decision**: `price_history` is append-only real observations only (no synthetic backfill or interpolation). Unknown shipping stays `NULL` in DB and renders explicitly in UI.
- **Why**: Core InsightEd integrity promise; prevents misleading students with hidden shipping fees or fake "all-time low" charts.
