# InsightEd — Phase 4 Product Requirements Document (PRD)

**Document Status**: Planning Draft (No Implementation Authorized)  
**Date**: `2026-12-24`  
**Baseline**: `main` @ `50bcea1` (Phase 3 complete: S1 Identity & S2 Academic Intelligence)  
**Phase Title**: **Product Discovery & Price Intelligence**

---

## 1. Phase 4 Purpose & Guiding Principles

Phase 4 establishes InsightEd's **trustworthy product and price foundation** — moving from Phase 3's academic curriculum & checklists (`academic_resources`) to verified canonical products, exact variants, multi-seller offers, real historical observations, and student-centric budget tools.

### Non-Negotiable Product Principles
1. **Variant Integrity First**: Never merge or compare materially different variants (e.g., 8 GB vs 16 GB laptop, Indian vs international textbook edition, kit revision v1 vs v2).
2. **Price Honesty Always**: Preserve the strict 4-state contract (`live`, `cached`, `community_verified`, `unavailable`). Never invent prices, never disguise cached/stale prices as live, and never fabricate price-history points.
3. **Free-First, Compliant Sourcing**: MVP operates solely on authorized free APIs (Digi-Key v4, Mouser, Element14 India, Open Library), partner CSV/JSON feeds, and verified student community submissions. Paid APIs (SerpApi, Keepa) remain disabled unless explicitly approved.
4. **Academic Grounding**: Leverage Phase 3's student profile (`college`, `branch`, `degree_program`, `current_semester`, `subjects`, `student_checklist_items`) without building Phase 7's LLM assistant prematurely.
5. **Explainable Deterministic Math**: Every price winner ("Cheapest", "Best Value", "Most Reliable", "Best Within Budget") traces to explicit arithmetic and source timestamps — zero opaque AI ranking.

---

## 2. Five Core Phase 4 Capabilities

### Pillar A — Product Discovery Engine
- Structured + lightweight deterministic natural-language query parsing (e.g., *"best multimeter under ₹2,000"*, *"ESP32 dev board"*, *"Casio calculator non-programmable"*, *"laptop under ₹90,000 CSE"*).
  - Extracts known categories, brands, INR price ceiling/floor, key attribute keywords, and branch/semester context **deterministically** (regex + taxonomy dictionaries — no LLM dependency in Phase 4!).
  - Unrecognized free-text tokens fall back cleanly to PostgreSQL `tsvector` + `pg_trgm` hybrid lexical search.
- Category tree (`product_categories`) and brand registry (`brands`) with parametric faceted filtering.
- Exact variant selector (`product_variants`) with `sku_fingerprint`, MPN / ISBN-13 / GTIN / exact model number.
- Product deduplication & quarantine queue for probable/ambiguous external records.
- Academic relevance surfacing via `academic_resources.product_id` and `academic_resources.category_id` links from Phase 3.

### Pillar B — Real Price Intelligence
- Complete offer metadata per seller × variant × URL:
  - Current selling price, MRP/original price, discount amount & percentage (computed strictly when `mrp > current_price`).
  - Seller name, seller type, seller URL, reliability score, return policy days.
  - Shipping cost (`NULL` when unknown — **never** defaulted to `₹0`), platform fee, tax-included flag, Total Acquisition Cost (TAC).
  - Availability (`in_stock`, `low_stock`, `out_of_stock`, `preorder`, `unknown`).
  - Condition (`new`, `refurbished`, `used`) — **strictly segregated** in comparisons!
  - Currency (`INR` default, ISO 4217 `CHAR(3)`) with dated FX snapshot reference when converted from USD/EUR.
  - Source provenance, `price_state`, `freshness_tier`, `last_verified_at`, and `expires_at`.
  - Placeholders ready for student discount (`discounts`), used/refurbished offers, and future rental offers (Phase 8).
- **Four Distinct Comparison Winners** returned separately per variant:
  1. **Cheapest Available**: Lowest verified TAC among active, in-stock, `new` offers (`shipping_unknown` flagged explicitly).
  2. **Best Overall Value**: Highest deterministic weighted score across price competitiveness, seller reliability, return policy, freshness/confidence, and availability.
  3. **Most Reliable Seller**: Highest `sellers.reliability_score` among active, in-stock, `new` offers (tie-broken by lower TAC).
  4. **Best Within Student Budget**: Highest value offer with `TAC <= budget_cap` (when budget provided; otherwise omitted with clear prompt).

### Pillar C — Seller & Data Provider Integration
- Provider-independent adapter interface (`ProductPriceProvider`) decoupling core domain logic from external API formats.
- MVP Tier-1 enabled adapters: Digi-Key v4, Mouser Search API, Element14 India Partner API, Open Library API (book metadata only), Partner Campus CSV/JSON Feed, Community Verified Price Submission.
- Post-approval Tier-2 stubs (disabled by default): Amazon India Creators API, Flipkart Affiliate API 1.0, Admitad/Cuelinks feed adapters.
- Optional paid Tier-3 stubs (disabled by default): SerpApi (`gl=in`), Keepa (`amazon.in`).
- Per-provider configurable rate limits, daily quotas, TTL freshness thresholds, exponential backoff, and circuit breakers.

### Pillar D — Price History & Monitoring
- Append-only `price_history` recording genuine observations with timestamps, seller, source, `price_state`, `item_condition`, `mrp`, and `other_charges`.
- Change detection (price drop / price increase, percentage delta, 45% single-day anomaly guard).
- Aggregated stats (min, max, median, latest observed across 30d / 90d / all-time **for real recorded observations only**).
- Explicit visual gaps when history is sparse — zero interpolation or fabricated baselines.
- Student **watchlists** (`student_watchlists`) and **price-drop alerts** (`price_alerts`) with cooldown and notification delivery via Phase 2/3 `notifications` infrastructure (in-app notifications + optional dev email outbox).
- Scheduled Celery Beat refresh tiers (on-demand view-through, watchlisted daily, long-tail weekly) and expired-offer cleanup task.

### Pillar E — Student-Focused Shopping Intelligence (Phase 4 Scope)
- Surface student's academic context inside `/discover` and product pages:
  - "Required / Recommended for your Semester X subjects" badge when linked via `academic_resources`.
  - Pre-fill budget filters from student profile or manual budget cap.
- **EMI Calculator (`#16`)**: Deterministic reducing-balance monthly EMI calculator (principal, annual interest rate, tenure months, processing fee, total interest payable, total outflow, clear educational disclaimer).
- **Budget-Based Shopping Planner (`#17`)**: Aggregate estimated TAC of student's Phase 3 `student_checklist_items` linked to canonical products vs stated semester budget cap, showing remaining balance, unpriced items (`unavailable`), and affordable totals.
- **Side-by-Side Specification Comparison (`#28`)**: Tabular attribute diff across 2–4 selected variants highlighting matching specs, differing specs, and unverified/missing values.

---

## 3. MVP Scope Boundary & Explicit Deferrals

| In Scope for Phase 4 MVP | Explicitly Deferred (Phases 5–8) |
|---|---|
| Canonical catalog, variants, specs, categories, brands (`S3`, `S6`) | Fake/paid review ML & SHAP TreeExplainer (`Phase 5`, `S5`) |
| Deterministic NL filter parsing + PG hybrid search (`pg_trgm` + `tsvector`) | Full Arduino/ESP32/sensor electrical compatibility solver (`Phase 6`, `S7`) |
| Free Tier-1 adapters + partner CSV + community price reports (`S4`) | Conversational AI LLM assistant & tool-calling (`Phase 7`, `S9`) |
| Multi-seller comparison (4 winners), TAC math, `live`/`cached`/`community_verified`/`unavailable` | Multi-factor Laptop/PC ML advisor & semantic `pgvector` search (`Phase 7`, `S8`) |
| Real append-only price history, watchlists, price alerts (`S4`, `S12`) | Verified student discounts / college-ID promo unlock (`Phase 8`, `#11`, `#12`) |
| Textbook (`#6`), Calculator (`#8`), Engineering Tool (`#9`) finders | Second-hand peer marketplace, rentals, group buys (`Phase 8`, `S11`) |
| EMI calculator (`#16`), Budget planner (`#17`), Spec compare (`#28`) | AR/3D showroom, lab bookings, subscription boxes (`Phase 8`) |
| Admin Provider Health & Quarantine/Conflict dashboards | Paid SaaS connectors (SerpApi / Keepa) & scraping |

---

## 4. Planned Frontend Screens (12 Screens)

Preserving **Next.js 15.5.31**, **React 19.3.1**, **TypeScript strict**, **Tailwind CSS v4**, and the **PostCSS 8.5.35** override. No frontend package upgrades planned unless approved.

| # | Route / View | Audience | Primary Purpose | Key UX Elements |
|---|---|---|---|---|
| 1 | `/discover` | Public / Student | Product search entry & category browser | Natural-language query bar, quick academic-preset chips (Textbooks, Calculators, Tools, Electronics), branch/semester context pill |
| 2 | `/discover?q=...` | Public / Student | Search results with facets & sort | Parsed-filter chips (editable/removable), category/brand/price/condition/price-state facets, `is_demo_seed` badge when applicable, empty/error/loading states |
| 3 | `/products/[slug]` | Public / Student | Canonical product detail page | Image gallery (validated HTTPS URLs), specs table (`Not verified` explicit), linked academic courses badge, datasheet/Open Library links, affiliate disclosure |
| 4 | `/products/[slug]` (inline module) | Public / Student | Exact variant selector | Attribute pills (RAM/storage/edition/MPN/region), active `sku_fingerprint` indicator, disables impossible combinations |
| 5 | `/products/[slug]` (inline module) | Public / Student | Multi-seller price comparison | Separate highlight cards for **Cheapest**, **Best Value**, **Most Reliable**, **Within Budget**; segregated **Refurbished / Used** tab; `TAC` breakdown tooltip |
| 6 | `/products/[slug]` (inline module) | Public / Student | Price history chart (Recharts) | Range selector (`30D`, `90D`, `ALL`), observed points connected **without bridging large missing gaps**, min/max summary, source marker dots |
| 7 | Shared component (`PriceFreshnessBadge`) | All | Price state & source transparency | Distinct visual grammar: `LIVE` (green dot + age), `CACHED` (amber clock + timestamp), `COMMUNITY VERIFIED` (blue check + count), `UNAVAILABLE` (neutral gray, disabled buy link) |
| 8 | `/discover` + `/budget` | Student | Budget filters & planner / EMI calc | Max INR budget slider/input, semester checklist cost rollup (`/budget`), interactive EMI calculator with disclaimer |
| 9 | `/watchlist` | Authenticated Student | Saved variants & target budgets | Add/remove variants, edit target budget INR, current vs target delta, quick link to alert setup, empty state |
| 10 | `/watchlist` (alert modal / drawer) | Authenticated Student | Price alert configuration | Target price INR or drop % threshold, cooldown hours, notification channel opt-in, active/paused toggle |
| 11 | `/admin/providers` | `platform_admin` | Provider health & sync monitoring | Enabled flag, quota used/remaining bars, circuit-breaker state badge (`closed`/`open`/`half_open`), last sync run ledger, manual trigger button |
| 12 | `/admin/data-quality` | `platform_admin` | Quarantine & conflict review queue | `probable`/`quarantined` external mappings side-by-side vs candidate variant (Approve Merge / Reject / Create New), `offer_conflict_logs` audit viewer |

Plus a shared `/compare` route (query param `?variants=id1,id2,id3`) supporting feature `#28` side-by-side specification comparison (2–4 variants).

---

## 5. Success Metrics (Measurable Targets — Not Achieved Benchmarks)

| Metric | Target | Verification Method |
|---|---|---|
| Exact variant merge precision (test fixtures) | **100%** (zero cross-variant merges) | Automated identity resolution test suite |
| Live-badge accuracy | **100%** (zero stale > `live_ttl_minutes` returned as `live`) | Clock-mocked API contract tests |
| Price history integrity | **0** fabricated/interpolated data points | Unit & DB audit assertions |
| Tier-1 provider failure isolation | **100%** (one provider outage never fails search for others) | Mocked timeout/500/429 integration tests |
| Affiliate / demo transparency | **100%** of demo seed & affiliate links labeled | Frontend Vitest assertions |
| Checklist-to-product linkage | All 3 Phase 3 demo archetypes mapped cleanly where applicable | Seed & integration test suite |
