# InsightEd — Phase 4 Risk Register

**Document Status**: Checkpoint 4B Implemented (`R4-07` mitigated by `SafeHttpClient` + `ADR-020`; live provider verification pending key registration); `R-19` Remains **HIGH**  
**Date**: `2026-12-24`  
**Alignment**: Extends project-wide `docs/RISK_REGISTER.md` (`R-01`–`R-19`). **Does NOT downgrade or close `R-19`.**

---

## 1. Phase 4-Specific Risk Matrix (`R4-01` – `R4-12`)

| ID | Risk | Likelihood | Impact | Severity | Mitigation | Fallback / Contingency |
|---|---|---|---|---|---|---|
| **R4-01** | Free 1,000 req/day quotas on Digi-Key/Mouser exhaust rapidly if catalog grows or traffic spikes | High | Medium | **High** | Layered Redis caching (15m live / 5m search), 95% hard Redis daily cutoff, demand-tiered sync (on-demand + Tier B daily + Tier C weekly) | Graceful fallback to `cached` snapshots with explicit timestamp; request higher partner quota |
| **R4-02** | Unknown shipping charges mislead students comparing two offers (`₹0` assumed erroneously) | High | High | **High** | Store `shipping_charge = NULL` when unavailable; emit `shipping_unknown=true`; display *"Shipping not confirmed"* prominently | Surface separate `lowest_listed_price` note alongside verified-TAC winner |
| **R4-03** | Variant mis-merging pollutes price history (e.g., 8GB vs 16GB laptop, IN vs US book edition) | Medium | High | **High** | Deterministic SHA-256 `sku_fingerprint`, ISBN-13/GTIN check-digit validation, 5-tier match taxonomy, `probable_match` quarantine queue | Admin rollback/rebind in `/admin/data-quality`; >45% price-jump anomaly detector |
| **R4-04** | Stale/cached or daily CSV feed prices appear misleadingly "live" | Medium | High | **High** | Server-side computation of `price_state` vs `provider_configs.live_ttl_minutes`; CSV feeds forced to `live_ttl_minutes=0` (`cached`) | Automated Vitest & pytest clock-mocked boundary assertions |
| **R4-05** | Consumer categories (laptops, calculators) lack live API prices without Tier-2 affiliate approval | Certain | Medium | **High** | Clearly seed starter specs (`is_demo_seed=true`), show `unavailable` honestly when no authorized offer exists, enable `community_verified` reports | Prioritize Tier-2 affiliate onboarding (Amazon/Flipkart/Cuelinks) once beta traffic supports approval |
| **R4-06** | Community-submitted fake prices poison listings or trigger spam price-drop alerts | Medium | Medium | **Medium** | Verified-student-only submissions, `10/day` rate limit, strict `community_verified` segregation, never overwrite API offers, never fire alerts | >45% anomaly quarantine + admin dismissal + reporter moderation |
| **R4-07** | SSRF / redirect / DNS-rebinding attack via provider adapter or CSV feed URL | Low | Critical | **Critical** | Centralized `SafeHttpClient`: HTTPS only, host allowlist, post-DNS public-IP check, redirect re-validation, `8s` timeout, `2 MB` cap; never fetch user community URLs | Dedicated SSRF test suite blocking private/loopback/metadata IPs |
| **R4-08** | FX conversion drift shows outdated INR estimate for USD/EUR distributor offers | Medium | Low | **Low** | Prefer native INR storefront headers (`X-DIGIKEY-Locale-Currency: INR`); when FX needed, attach dated `fx_snapshot` + duties disclaimer | Refuse silent conversion if FX snapshot is > 72h stale |
| **R4-09** | Price-drop alert thundering herd or repeated email spam on flapping stock/price | Medium | Medium | **Medium** | Enforce `cooldown_hours` (6–168h, default 24h), suppress alerts on anomaly-flagged offers, cap `25` active alerts/student, opt-in email | Pause flapping alert + structured log metric |
| **R4-10** | Adding heavy search/worker infra exceeds 16 GB RAM dev workstation | Medium | Medium | **Medium** | Zero new Docker containers (`ADR-015`: PG `tsvector` + `pg_trgm`); Celery concurrency capped at 2 on dev; Redis key TTLs enforced | Profile `docker stats` during Checkpoint 4E |
| **R4-11** | Students mistake clearly marked demo/sample products or unverified offers for real retail deals | Medium | Medium | **Medium** | Explicit `is_demo_seed` badge across UI/API + mandatory `affiliate_disclosure` + honest `"Not verified"` spec labels | `include_demo=false` toggle ready for production cutover |
| **R4-12** | Provider API schema change breaks ingestion silently | Medium | Medium | **Medium** | Strict Pydantic validation inside each adapter, `provider_sync_runs` error telemetry, circuit breaker opens after 5 consecutive failures | Preserve last valid `cached` offer; alert on `/admin/providers` |

---

## 2. Carry-Forward Platform Risks Impacting Phase 4 (From `docs/RISK_REGISTER.md`)

| Existing ID | Current Severity | Relevance to Phase 4 | Required Action |
|---|---|---|---|
| **R-01** | **High** | Amazon Creators API 30-day qualifying-sales cliff | Keep `amazon_creators` disabled in MVP; rely on Tier-1 electronics APIs first |
| **R-02** | **High** | Flipkart direct API approval lag / high payout threshold | Keep `flipkart_affiliate` disabled in MVP; evaluate Cuelinks/Admitad fallback later |
| **R-03** | **High** | Robu.in / Evelta / ElectronicsComp WAF-protected, no public API | Zero scraping; support only `partner_csv` + `community_verified` |
| **R-05** | **High** | Google Books API commercial-use restriction | Use **Open Library API** as primary textbook metadata source |
| **R-12** | **High** | Cross-variant price history corruption | Directly mitigated by Phase 4 `sku_fingerprint` + quarantine + 45% anomaly guard |
| **R-13** | **High** | Unexpected paid API bill spike | Tier-3 paid adapters strictly locked behind `paid_approval_confirmed=true` + quota caps |
| **R-18** | **Medium** | API downtime making stale prices look current | Directly mitigated by 4-state `price_state` + 5-tier `freshness_tier` contract |
| **R-19** | **HIGH (UNRESOLVED)** | Redis rate-limiter fail-closed production HA/alerting gaps | **Retained strictly as HIGH**. Phase 4 code keeps fail-closed guards on write/admin routes; production requires: (1) Redis Sentinel / managed HA, (2) automated alerting on `rate_limit_redis_unavailable`, (3) bounded in-process fallback for non-auth reads, (4) edge/WAF rate limiting |
