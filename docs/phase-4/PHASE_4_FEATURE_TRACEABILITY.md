# InsightEd — Phase 4 Feature Traceability Matrix

**Document Status**: Checkpoint 4A Backend Foundations Implemented (Catalog, Identity, Quarantine, Search, Spec Compare API); 4B–4E Remain Planned  
**Date**: `2026-12-24`  
**Alignment**: Maps directly to `docs/FEATURE_TRACEABILITY.md` master numbering (`#1`–`#60`).

---

## 1. Phase 4 Primary Features (8 Core Characteristics — Full 8-Field Spec)

| ID | Feature | Module | Primary Service | Secondary | Target Checkpoint | Status |
|---|---|---|---|---|---|---|
| **#6** | Subject-wise textbook finder | M1 | S3 | S2, S4 | **4A / 4B / 4D** | 4A Catalog Ready |
| **#8** | Scientific calculator finder | M1 | S3 | S6, S2 | **4A / 4D** | 4A Catalog Ready |
| **#9** | Engineering tool finder | M1 | S3 | S6 | **4A / 4D** | 4A Catalog Ready |
| **#13** | Cheapest price comparison | M2 | S4 | S3 | **4C / 4D** | Planned |
| **#16** | EMI calculator for students | M2 | S10 | S4 | **4C / 4D** | Planned |
| **#17** | Budget-based shopping planner | M2 | S10 | S2 | **4C / 4D** | Planned |
| **#20** | Price drop notifications | M2 | S12 | S4 | **4C / 4D** | Planned |
| **#28** | Compare specifications | M3 | S6 | S13 | **4A / 4C / 4D** | 4A API Ready |

### Detailed Specs

#### #6 Subject-wise textbook finder (`S3` | Checkpoints `4A`, `4B`, `4D`)
- **Description**: Finds prescribed/reference textbooks linked to Phase 3 `subjects`/`academic_resources`, normalized by ISBN-13, edition, binding, and Indian vs international print flag via Open Library metadata.
- **User Value**: Prevents buying wrong editions or overpriced imported prints.
- **Dependencies**: Phase 3 `S2` `subjects`/`academic_resources`; `OpenLibraryAdapter`; `product_variants` identity rules.
- **Required Data**: ISBN-13, edition, publisher, binding, `region_code`, Open Library cover/link, seller offers where authorized.
- **Backend Responsibility**: Open Library metadata adapter, ISBN-13 check-digit validation, edition isolation in `sku_fingerprint`, `academic_resources.product_id` lookup.
- **Frontend Responsibility**: Textbook facet/tab in `/discover`, edition warning badge & ISBN display on `/products/[slug]`.
- **Acceptance Criteria**: Indian & international editions never merge offers or price history; missing Open Library cover degrades cleanly.
- **Testing Approach**: Mocked Open Library 200/429 tests, ISBN-13 check-digit tests, Vitest edition badge test.

#### #8 Scientific calculator finder (`S3` | Checkpoints `4A`, `4D`)
- **Description**: Parametric finder for scientific/programmable calculators surfacing `exam_allowed` flags (non-programmable vs programmable), matrix/complex solver specs, and power type.
- **User Value**: Prevents purchasing exam-banned calculators.
- **Dependencies**: `product_categories`, `product_specifications`, `exam_allowed` facet.
- **Required Data**: Exact model suffix (e.g., `fx-991CW`), `exam_allowed`, programmable bool, functions, power source, offers.
- **Backend Responsibility**: Parametric filtering via `GET /api/v1/products/search?exam_allowed=true`; exact model-suffix fingerprinting.
- **Frontend Responsibility**: Calculator preset in `/discover` + prominent *"Check college-specific exam rules"* disclaimer badge.
- **Acceptance Criteria**: Disclaimers always appear when college policy is unverified; `fx-991EX` and `fx-991CW` remain distinct variants.
- **Testing Approach**: Facet API tests, variant isolation unit test, Vitest disclaimer assertion.

#### #9 Engineering tool finder (`S3` | Checkpoints `4A`, `4D`)
- **Description**: Structured parameter discovery for multimeters, calipers, drafting tools, breadboard tools, and bench gear (CAT safety rating, True-RMS, accuracy, range).
- **User Value**: Filter by verified engineering specs instead of vague retail titles.
- **Dependencies**: `S6` `product_specifications`, `S3` category `spec_schema_json`, Tier-1 distributor adapters.
- **Required Data**: Tool category attributes, verified provenance flags, seller offers.
- **Backend Responsibility**: Dynamic facet query support + explicit `is_verified` status per spec attribute.
- **Frontend Responsibility**: Category-aware filter sidebar in `/discover` + `"Not verified"` placeholder for missing specs.
- **Acceptance Criteria**: Multimeter query supports True-RMS & CAT rating filtering; missing specs never display blank or fabricated values.
- **Testing Approach**: Facet filter tests + missing-spec UI rendering test.

#### #13 Cheapest price comparison (`S4` | Checkpoints `4C`, `4D`)
- **Description**: Multi-seller TAC comparison separating `cheapest`, `best_value`, `most_reliable`, and `within_budget`, segregating `new` from `refurbished`/`used`, enforcing 4-state freshness badges.
- **User Value**: Shows true lowest payable cost vs reliable/fresh seller transparently.
- **Dependencies**: `S4` provider normalization, `offers`, `source_provenance`, `provider_configs`.
- **Required Data**: Selling price, MRP, nullable shipping, platform fee, tax flag, currency/FX snapshot, condition, stock, `price_state`, `last_verified_at`.
- **Backend Responsibility**: `GET /api/v1/variants/{id}/offers` & `/compare`, Decimal TAC math, 4-winner deterministic engine.
- **Frontend Responsibility**: Comparison table & winner cards on `/products/[slug]`, `PriceFreshnessBadge`, segregated Refurbished/Used tab, affiliate disclosure.
- **Acceptance Criteria**: Zero cross-condition or cross-variant mixing; `shipping_unknown` never treated as ₹0; stale prices never labeled `live`.
- **Testing Approach**: TAC Decimal boundary tests, clock-mocked TTL tests, 4-winner tie-breaker tests, Vitest badge tests.

#### #16 EMI calculator for students (`S10` | Checkpoints `4C`, `4D`)
- **Description**: Transparent reducing-balance monthly EMI calculator for major student purchases (laptops, scopes, tools) including processing fee and total interest outflow.
- **User Value**: Exposes true financing cost vs cash price before signing EMI offers.
- **Dependencies**: Pure deterministic finance formula (`Decimal`).
- **Required Data**: Principal INR, annual interest rate %, tenure months, optional processing fee INR.
- **Backend Responsibility**: `GET /api/v1/budget/emi-calculate` returning schedule preview + effective cost vs cash + disclaimer.
- **Frontend Responsibility**: Interactive calculator card inside `/budget` (and quick-launch prefill from `/products/[slug]`).
- **Acceptance Criteria**: Exact reducing-balance calculation within `±₹0.01`; zero hardcoded bank endorsements; educational disclaimer visible.
- **Testing Approach**: Formula unit tests (0% no-cost EMI, 12%, 24%, boundary tenures), Vitest UI validation.

#### #17 Budget-based shopping planner (`S10` | Checkpoints `4C`, `4D`)
- **Description**: Aggregates estimated TAC of the student's Phase 3 `student_checklist_items` (excluding already `owned`/`purchased`/`skipped`) against a stated INR semester budget cap.
- **User Value**: Converts academic checklist into a realistic semester spending plan.
- **Dependencies**: Phase 3 `S2` `student_checklist_items`, `academic_resources.product_id`, `S4` active TAC summaries.
- **Required Data**: Student checklist states, product links, active `new` offer TACs, user budget cap.
- **Backend Responsibility**: `GET /api/v1/budget/shopping-plan` separating priced vs unpriced (`unavailable`) items cleanly.
- **Frontend Responsibility**: `/budget` planner view highlighting total priced TAC, unpriced item count warning, and remaining budget delta.
- **Acceptance Criteria**: Unpriced items are NEVER counted as ₹0 toward "Total Complete Cost"; owned items excluded automatically.
- **Testing Approach**: Integration test with mixed owned/priced/unpriced checklist items; auth ownership test.

#### #20 Price drop notifications (`S12` | Checkpoints `4C`, `4D`)
- **Description**: Watchlist-linked price alerts firing in-app (and opt-in email) notifications when eligible `live`/recent verified prices meet a target INR cap or drop % threshold.
- **User Value**: Helps students wait for fair pricing without manually re-checking stores.
- **Dependencies**: `price_alerts`, `student_watchlists`, `notifications`, Celery Beat evaluator, Phase 3 email outbox.
- **Required Data**: Alert rules, cooldown hours, verified `price_history` / `offers` observations, anomaly flag.
- **Backend Responsibility**: CRUD APIs + 30m Celery `evaluate_price_alerts` task honoring cooldown, anomaly suppression, and `community_verified` exclusion.
- **Frontend Responsibility**: `/watchlist` page + Alert drawer (target/drop %, cooldown, email opt-in toggle, pause/delete).
- **Acceptance Criteria**: Cooldown prevents duplicate spam; anomaly-flagged (>45% jump) and `community_verified` prices never fire alerts; IDOR returns `404`.
- **Testing Approach**: Cooldown & anomaly suppression unit tests, opt-in email check, IDOR security test.

#### #28 Compare specifications (`S6` | Checkpoints `4A`, `4C`, `4D`)
- **Description**: Side-by-side tabular attribute comparison across 2–4 selected variants highlighting matches, differences, units, verification status, and provenance source.
- **User Value**: Removes guesswork when comparing two laptops, multimeters, or dev boards.
- **Dependencies**: `product_specifications`, `source_provenance`, `product_categories.spec_schema_json`.
- **Required Data**: Typed attribute key/value/unit, `is_verified`, `source_type`.
- **Backend Responsibility**: `GET /api/v1/variants/compare-specs?ids=...` with `diff_only` toggle and category-schema ordering.
- **Frontend Responsibility**: `/compare` route with sticky header, "Differences only" switch, verified check vs `"Not verified"` pill.
- **Acceptance Criteria**: Rejects `<2` or `>4` variants cleanly; missing attributes show `"Not verified"` (never inferred).
- **Testing Approach**: API validation & diff-flag tests, Vitest table render test.

---

## 2. Phase 3 Features Enhanced by Phase 4 (`S2` Integration)

| ID | Feature | Phase 3 Baseline | Phase 4 Enhancement |
|---|---|---|---|
| **#2** | Course-wise equipment recommendations | Complete (S2) | Links `academic_resources.product_id` to canonical Phase 4 products & real prices |
| **#3** | Branch-specific resource suggestions | Complete (S2) | Powers academic relevance boost inside `/discover` |
| **#5** | Semester-wise equipment checklist | Complete (S2) | Feeds `student_checklist_items` directly into `#17` Budget Shopping Planner |

---

## 3. Explicitly Deferred Features (Out of Scope for Phase 4)

| Phase | Feature IDs | Reason Deferred |
|---|---|---|
| **Phase 5 — Trust & Review Intelligence** | `#21`–`#27`, `#29`–`#30` | Requires ML review pipeline, LightGBM + SHAP TreeExplainer, and compliant 4-tier review corpus |
| **Phase 6 — Engineering Intelligence & Compatibility** | `#31`–`#40`, `#43`–`#44` | Requires deterministic electrical/software constraint solver (`S7`) & deep component pinout KB |
| **Phase 7 — AI Assistant & Personalized Ranking** | `#1`, `#4`, `#7`, `#10`, `#19`, `#41`, `#42`, `#45`–`#50` | Requires `LLMProvider` (`S9`), `pgvector` semantic search, and multi-factor ML/MCDA ranker (`S8`) |
| **Phase 8 — Student Ecosystem & Discounts** | `#11`, `#12`, `#14`, `#15`, `#18`, `#51`–`#60` | Non-custodial peer marketplace, rentals, group buys, college-ID promo unlock, lab bookings, AR/3D showroom |
