# InsightEd — Phase 4 Implementation Plan & Checkpoints

**Document Status**: Checkpoint 4A Closed (`0d89cd7`); Checkpoint 4B Implemented & Audit-Remediated (`B-01`–`B-13`) on `feat/phase-4-discovery-pricing` (pending fresh independent read-only audit before acceptance / Phase 4C)  
**Date**: `2026-12-24`  
**Starting Baseline**: `main` @ `50bcea1` (51 PostgreSQL tables @ Alembic `20261224_0003`)  
**Active Branch**: `feat/phase-4-discovery-pricing` (Checkpoint 4A: 56 tables @ Alembic `20261224_0004`, 168 demo products / 178 variants / 20 exact verified `model_number` values; Checkpoint 4B: `SafeHttpClient`, resilience guard, 5 Tier-1 adapters, Celery `pricing_sync`, admin provider APIs — **zero schema changes, all providers disabled by default**)

---

## 1. Checkpoint Dependency Sequence

```mermaid
flowchart LR
    C4A["Checkpoint 4A\nSchema 51->56, Catalog Core,\nIdentity & Quarantine Admin"] --> C4B["Checkpoint 4B\nAdapter Framework, Resilience,\nTier-1 Free APIs & Celery Sync"]
    C4B --> C4C["Checkpoint 4C\nTAC Normalizer, 4-Winner Compare,\nHistory, EMI, Planner, Watchlist & Alerts"]
    C4C --> C4D["Checkpoint 4D\n12 Frontend Screens &\nAdmin Health / Quality UI"]
    C4D --> C4E["Checkpoint 4E\nPhase 3+4 Integration, Security/Perf QA,\nDocs Sync & Merge Review"]
```

*No checkpoint may start until the preceding checkpoint passes all quality gates and receives explicit human review.*

---

## 2. Detailed Checkpoint Specifications (All 9 Required Fields Each)

### Checkpoint 4A — Additive Schema, Catalog Core & Identity Resolution
- **Scope**: Additive Alembic migration (`51 -> 56`), ORM updates, `S3` categories/brands/products/variants + `S6` specs/provenance + deterministic `sku_fingerprint` + 5-tier identity resolution engine + `/admin/data-quality/quarantine` APIs + deterministic NL query parser + hybrid PG search (`tsvector` + `pg_trgm`) + idempotent clearly-labeled demo starter catalog (`is_demo_seed=true`, ~150–200 items linked to Phase 3 `academic_resources`).
- **Dependencies**: Approved Phase 4 plan & branch `feat/phase-4-discovery-pricing`.
- **Expected Files/Modules**: `backend/alembic/versions/20261224_0004_phase4_product_price_intelligence.py`, `backend/app/modules/discovery/{models,schemas,identity,query_parser,service,router}.py`, `backend/app/modules/specifications/{models,schemas,service,router}.py`, `backend/app/modules/pricing/models.py`, `backend/app/modules/budget/models.py`, `backend/app/seeds/phase4_demo_catalog.py`.
- **Proposed DB Changes**: Create tables `#52`–`#56` (`provider_configs`, `provider_sync_runs`, `seller_product_mappings`, `student_watchlists`, `offer_conflict_logs`) + additive columns on `products`, `product_variants`, `offers`, `price_history`, `source_provenance`. Migrations `0001`–`0003` untouched.
- **API Contracts**: `GET /products/search`, `/categories`, `/brands`, `/{id_or_slug}`, `/{id}/variants`, `GET /variants/compare-specs`, `GET/POST /admin/data-quality/quarantine*`.
- **Test Requirements**: Disposable DB round-trip (`51 -> 56 -> 51 -> 56`); exact/probable/incompatible/insufficient-evidence identity tests; ISBN-13/GTIN check-digit tests; NL parser unit tests; `EXPLAIN ANALYZE` index check; `platform_admin` RBAC tests; `ruff` + `mypy --strict` + `pytest`.
- **Security Implications**: Admin RBAC enforcement, plain-text title sanitization, zero student PII in search cache/responses, audit logging on quarantine resolution.
- **Acceptance Criteria**: Exactly `56` physical tables; zero cross-variant merge failures across identity fixture suite; all Phase 3 tests remain green; all demo items explicitly `is_demo_seed=true`.
- **Rollback Strategy**: Revert Checkpoint 4A commit and run `alembic downgrade 20261224_0003` (drops only `#52`–`#56` and additive columns cleanly).

### Checkpoint 4B — Provider Adapter Framework, Resilience & Tier-1 Free Adapters
- **Scope**: `SafeHttpClient` (SSRF + DNS-rebinding guard), `ProductPriceProvider` interface, Redis token-bucket RPM + 95% daily quota + circuit breaker, Celery `pricing_sync` queue tasks, Tier-1 adapters (`DigiKeyV4Adapter`, `MouserAdapter`, `Element14Adapter`, `OpenLibraryAdapter`, `PartnerCSVAdapter`, `CommunityReportAdapter`), disabled stubs for Tier-2/Tier-3, and `/admin/providers*` + `POST /offers/community-report`.
- **Dependencies**: Checkpoint 4A passed & approved.
- **Expected Files/Modules**: `backend/app/core/safe_http.py`, `backend/app/modules/pricing/providers/{base,registry,digikey_v4,mouser,element14,open_library,partner_csv,stubs}.py`, `backend/app/modules/pricing/{resilience,tasks,admin_router,community_router}.py`.
- **Proposed DB Changes**: Seed `provider_configs` rows (all Tier-2/Tier-3 `is_enabled=false`). Zero schema changes.
- **API Contracts**: `POST /offers/community-report`, `GET/PATCH /admin/providers`, `POST /admin/providers/{key}/sync`, `GET /admin/providers/sync-runs`, `POST /admin/providers/partner-csv/import`.
- **Test Requirements**: 100% offline mocked provider contract tests (200/401/403/429/5xx/timeout); SSRF private-IP/redirect blocking tests; circuit breaker state-machine tests; quota 95% cutoff test; Tier-3 approval-gate test; CSV dry-run/formula/size tests; verified-student-only community report tests.
- **Security Implications**: Highest outbound risk checkpoint — strict SSRF verification, zero secret logging, zero arbitrary user URL fetching, zero WAF bypass.
- **Acceptance Criteria**: One provider failure never blocks another; Tier-2/Tier-3 cannot be enabled without explicit approval flag & env key; zero secrets visible via API or logs.
- **Rollback Strategy**: Set `is_enabled=false` in `provider_configs` (instant kill-switch) and revert Checkpoint 4B commit.

### Checkpoint 4C — Price Normalization, 4-Winner Comparison, History, Budget & Alerts
- **Scope**: Decimal `TAC` normalizer + FX snapshot helper, 4-state `price_state` & 5-tier `freshness_tier` engine, 4-winner comparison (`cheapest`, `best_value`, `most_reliable`, `within_budget`), append-only `price_history` + gap markers + >45% anomaly guard (`offer_conflict_logs`), expired-offer sweep task, EMI calculator (`#16`), semester shopping planner (`#17`), watchlists (`student_watchlists`), price-drop alerts (`#20`) + DPDP erasure cascade hook in `S1`.
- **Dependencies**: Checkpoint 4B passed & approved.
- **Expected Files/Modules**: `backend/app/modules/pricing/{normalizer,comparison,history,service,router}.py`, `backend/app/modules/budget/{emi,planner,watchlist,router}.py`, `backend/app/modules/notifications/{price_alerts,tasks,router}.py`, minimal cascade hook in `backend/app/modules/identity/service.py`.
- **Proposed DB Changes**: None (uses `#55`, `#56`, and existing `#19`, `#20`, `#42`, `#43`).
- **API Contracts**: `GET /variants/{id}/offers`, `/compare`, `/price-history`; `GET/POST/PATCH/DELETE /watchlist`, `/price-alerts`; `GET /budget/emi-calculate`, `/budget/shopping-plan`; `GET/POST /admin/data-quality/conflicts*`.
- **Test Requirements**: Clock-mocked 15m TTL boundary; TAC Decimal math; condition segregation; zero-fabrication history & gap tests; anomaly suppression of alerts; cooldown enforcement; IDOR tests on watchlist/alerts; DPDP erasure test confirming catalog/history intact.
- **Security Implications**: Owner-only IDOR guards, email alert opt-in default false, anomaly-gated alerts prevent spoofing spam, DPDP compliance preserved.
- **Acceptance Criteria**: 100% pass across Domain B, D, and E security/privacy tests; zero floating-point money calculations.
- **Rollback Strategy**: Revert Checkpoint 4C commit (schema remains backwards compatible with 4A/4B).

### Checkpoint 4D — Student-Facing & Admin Frontend UI (12 Screens)
- **Scope**: Build `/discover`, `/products/[slug]` (with variant selector, 4-winner comparison, Recharts gap-aware price history, `PriceFreshnessBadge`, community price submission modal), `/compare`, `/watchlist` (+ alert drawer), `/budget` (EMI calculator + semester planner), `/admin/providers`, `/admin/data-quality`, plus navigation links & affiliate/demo disclosures.
- **Dependencies**: Checkpoint 4C APIs verified & approved. **Check before coding**: verify whether `recharts` is already installed in `frontend/package.json`; request explicit approval before installing any new npm package!
- **Expected Files/Modules**: `frontend/src/app/(app)/{discover,compare,watchlist,budget}/page.tsx`, `frontend/src/app/(app)/products/[slug]/page.tsx`, `frontend/src/app/(app)/admin/{providers,data-quality}/page.tsx`, `frontend/src/components/pricing/*`, `frontend/src/lib/api/pricing.ts`.
- **Proposed DB Changes**: None.
- **API Contracts**: Consumes all Phase 4 `/api/v1/*` contracts via typed client.
- **Test Requirements**: `eslint`, `tsc --noEmit`, complete `vitest` suite (freshness badges, variant switcher, empty/sparse history, disclosures, XSS inert text, admin forbidden state), `npm audit` & `npm audit --omit=dev` (preserve zero vulnerabilities, Next.js 15.5.31, React 19.3.1, PostCSS 8.5.35 override).
- **Security Implications**: Zero `dangerouslySetInnerHTML`, `rel="noopener noreferrer nofollow sponsored"` on outbound links, zero secrets in `NEXT_PUBLIC_*`, RBAC-gated admin views.
- **Acceptance Criteria**: Responsive desktop/mobile UI, all loading/empty/error/success states wired to real backend APIs, zero dead decorative buttons, clear `is_demo_seed` and affiliate labels.
- **Rollback Strategy**: Revert Checkpoint 4D commit; backend APIs remain unaffected.

### Checkpoint 4E — Integration, Security/Perf QA, Docs Sync & Merge Review
- **Scope**: Full Phase 3 + Phase 4 end-to-end journey (onboard → checklist → discover linked product → compare offers → view history → add watchlist & alert → EMI/budget plan → simulate price drop → verify notification → DPDP erase); full regression + SSRF/IDOR/RBAC security suite; `docker stats` memory audit (< 1.2 GiB target on 16 GB host); update root `DATABASE_DESIGN.md`, `API_SPECIFICATION.md`, `FEATURE_TRACEABILITY.md`, `SECURITY_DESIGN.md`, `RISK_REGISTER.md` (keeping `R-19` **HIGH**), `DEVELOPMENT_ROADMAP.md`, `TECHNICAL_DECISIONS.md` (`ADR-015`–`ADR-019`), and `README.md`.
- **Dependencies**: Checkpoint 4D passed & approved.
- **Expected Files/Modules**: Integration test suites + documentation sync only.
- **Proposed DB Changes**: None (verify final table count = `56` @ `20261224_0004`).
- **API Contracts**: Full OpenAPI schema check.
- **Test Requirements**: Full backend (`ruff`, `mypy`, `pytest`), full frontend (`eslint`, `typecheck`, `vitest`, `npm audit`), Docker rebuild + health checks + live smoke tests.
- **Security Implications**: Final verification of zero secrets in Git/logs, `R-19` retained HIGH, Tier-2/3 disabled, SSRF green.
- **Acceptance Criteria**: All Phase 3 & Phase 4 tests pass cleanly; clean working tree; ready for human merge review into `main`.
- **Rollback Strategy**: Do not merge `feat/phase-4-discovery-pricing` until issues are resolved; `main` stays safely at `50bcea1`.

---

## 3. Decisions Requiring Explicit Human Approval Before Checkpoint 4A

1. **Additive DB Schema (`51 -> 56`)**: Approve the 5 new tables (`provider_configs`, `provider_sync_runs`, `seller_product_mappings`, `student_watchlists`, `offer_conflict_logs`) and targeted additive columns via future Migration `20261224_0004`.
2. **Tier-1 Free MVP Provider Scope**: Approve starting with Digi-Key v4, Mouser, Element14 India, Open Library, Partner CSV, and Community Verified Reports — keeping Amazon Creators API, Flipkart, Admitad/Cuelinks, SerpApi, and Keepa **strictly disabled**.
3. **Optional External Developer Keys**: Confirm whether you want to register free developer keys for Digi-Key/Mouser/Element14 during Checkpoint 4B (MVP works fully offline with mocks + Open Library + demo seed even if keys arrive later).
4. **Demo Starter Catalogue**: Approve creating ~150–200 clearly labeled `is_demo_seed=true` starter products (electronics, textbooks, calculators, tools, reference laptops) mapped to Phase 3's 3 demo college archetypes.
5. **Frontend Charting Library (Checkpoint 4D)**: Confirm whether `recharts` may be installed in Checkpoint 4D (if not already in `frontend/package.json`) with a zero-vulnerability audit gate.
6. **ADRs `ADR-015`–`ADR-019`**: Approve PostgreSQL hybrid search (no Elasticsearch), per-provider TTLs, deterministic `sku_fingerprint` + quarantine, 4-winner comparison, and zero-fabrication history invariants.
7. **Git Branching**: Approve creating `feat/phase-4-discovery-pricing` from `main` @ `50bcea1` once Checkpoint 4A is authorized.
8. **Compare-Specs HTTP Method**: Confirm using cacheable `GET /api/v1/variants/compare-specs?ids=...` (instead of stateless `POST`) for clean CSRF compatibility.
