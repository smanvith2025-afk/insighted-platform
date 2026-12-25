# InsightEd — Phase 4C Implementation Plan & Checkpoints

**Document Status**: Phase 4C-A Accepted (`712da1d`, PASS) · Phase 4C-B Accepted (`79e12e9`, PASS) · Phase 4C-C Accepted (`db123e5`, PASS) · Phase 4C-D Accepted (`393d4d2`, PASS) · Phase 4C-E Accepted (`cc281f1`, PASS) · Phase 4C-F Accepted & Closed (`88697c4`, PASS)  
**Date**: `2026-12-25`  
**Starting Baseline**: `feat/phase-4-discovery-pricing` @ `d9e4e81` (`main` @ `50bcea1f9835241dc68892ef28e39f25b1f2af65`)  
**Current Migration Head**: `20261224_0006` (`58` application tables; `0/11` providers enabled)  
**Open High Risk**: `R-19` (Redis rate-limiter fail-closed production HA/monitoring — retained **HIGH**)

---

## 1. Checkpoint Dependency Flow

```mermaid
flowchart LR
    C4CA["4C-A\nMigration 0005 (56->57),\nOffer Normalizer, FX,\nCommunity & Conflict APIs"] --> C4CB["4C-B\nDeterministic 4-Winner\nComparison Engine &\nRedis Compare Cache"]
    C4CA --> C4CC["4C-C\nImmutable Price History,\nDedup, Corrections &\nTrend Statistics"]
    C4CB --> C4CD["4C-D\nEMI Calculator &\nSemester Budget\nShopping Planner"]
    C4CB --> C4CE["4C-E\nWatchlists, Price Alerts,\nNotifications & DPDP\nErasure Hook"]
    C4CC --> C4CE
    C4CD --> C4CF["4C-F\nE2E Integration, Perf,\nSecurity, R-19 & Docs Sync"]
    C4CE --> C4CF
```

*No checkpoint may start until the preceding checkpoint passes all automated gates and receives explicit approval.*

---

## 2. Checkpoint Specifications

### Checkpoint 4C-A — Offer Normalization, FX Snapshots, Validation & Migration `0005`
- **Scope**:
  - Additive Migration `20261224_0005_phase4c_pricing_intelligence.py` (`56 → 57` tables: `#57 fx_rate_snapshots` + additive columns/constraints/indexes on `offers`, `price_history`, `price_alerts`, `sellers`).
  - `normalizer.py`: Decimal TAC calculation, 3-state `tax_status`, nullable shipping (`shipping_unknown`), FX conversion with `72h` staleness refusal, discount rules, dynamic `price_state`/`freshness_tier` evaluator, exact-variant `match_status == 'exact_match'` gate, >5% disagreement & >45% price-jump anomaly logging.
  - `fx.py`: `fx_rate_snapshots` service + `GET/POST /api/v1/admin/pricing/fx-rates` (`platform_admin`).
  - `GET /api/v1/variants/{variant_id}/offers` (dynamic freshness, condition/state filters, pagination).
  - `POST /api/v1/offers/community-report` (verified student only, `10/day` + `5/min` fail-closed, no outbound URL fetch).
  - `POST /api/v1/admin/data-quality/conflicts/{conflict_id}/resolve` (`platform_admin`).
  - Celery Beat task `sweep_expired_offers` (every 15m, pure SQL).
- **Expected Files**:
  - `backend/alembic/versions/20261224_0005_phase4c_pricing_intelligence.py`
  - `backend/app/modules/pricing/{models,schemas,normalizer,fx,repository,service,router,tasks}.py`
  - `backend/app/modules/notifications/models.py` (schema columns synced with `0005`)
  - `backend/app/modules/discovery/{service,router}.py` (conflict resolve endpoint only)
  - `backend/app/core/celery_app.py` (add 15m beat entry)
  - `backend/tests/test_phase4c_normalization.py`
- **DB Migration**: Required (`0004 → 0005`, `56 → 57` tables; disposable-DB round-trip test mandatory).
- **Tests & Gates**: Disposable-DB `0004 → 0005 → 0004 → 0005`; constraint checks (`tax_status`, `record_kind`, `fx_rate > 0`, `uq_offers_unique_url_cond`); FX staleness refusal; `shipping_unknown` never treated as ₹0; exact-match-only gate; clock-mocked 15m/24h/7d boundaries; community-report verified-student RBAC & SSRF validation; >45% anomaly logging; `ruff` + `mypy --strict` + full `pytest`.
- **Risks & Rollback**: Schema widening on `offers` unique constraint (`uq_offers_unique_url`) — rollback via `alembic downgrade 20261224_0004` on clean DB + revert `4C-A` commit.
- **Exclusions**: Comparison scoring (`4C-B`), history trends (`4C-C`), EMI/planner (`4C-D`), watchlists/alerts (`4C-E`), live provider activation, frontend.

### Checkpoint 4C-B — Deterministic Comparison Engine & Four-Winner Ranking
- **Scope**:
  - `comparison.py`: pure deterministic scoring engine (`cheapest`, `best_value`, `most_reliable`, `within_budget`) with dynamic weight renormalization (zero `0.50` imputation), evidence coverage %, missing criteria list, `new` vs `refurbished`/`used` segregation, `lowest_base_price_unconfirmed_shipping`, 5-level tie-breaking.
  - `GET /api/v1/variants/{variant_id}/compare` with Redis read-through cache (`cache:compare:{variant_id}:{params_hash}`, TTL 60s live / 300s cached, invalidated on offer update or sweep, graceful DB fallback on Redis outage).
- **Expected Files**:
  - `backend/app/modules/pricing/{comparison,schemas,service,router}.py`
  - `backend/tests/test_phase4c_comparison.py`
- **DB Migration**: None.
- **Tests & Gates**: Exact Decimal scoring tests; dynamic renormalization math tests; unrated-seller `most_reliable == null` test; shipping-unknown exclusion from `cheapest` & `within_budget` (plus opt-in flag); condition segregation; all 5 tie-breaker levels; cache hit/invalidation/Redis-outage fallback test; `ruff` + `mypy --strict` + `pytest`.
- **Risks & Rollback**: Weight/tie-breaker bugs — pure stateless module; rollback by reverting `4C-B` commit.
- **Exclusions**: ML ranking (`Phase 7`), review scores (`Phase 5`), frontend.

### Checkpoint 4C-C — Immutable Price History, Deduplication & Trend Engine
- **Scope**:
  - `history.py`: append-only ledger writer with `>= 6h` heartbeat or change detection, `observation_dedup_hash` conflict-safe insert (`ON CONFLICT DO NOTHING`), immutable `correction`/`retraction` helper (`supersedes_history_id`), cached-read non-duplication.
  - `GET /api/v1/variants/{variant_id}/price-history` (`30d|90d|180d|all`, condition/seller/source filters, `gap_after > 48h`, `has_sufficient_data` gating `>= 3` distinct days spanning `>= 7` days, honest daily min/max downsampling `> 500` pts).
- **Expected Files**:
  - `backend/app/modules/pricing/{history,repository,schemas,service,router}.py`
  - `backend/tests/test_phase4c_history.py`
- **DB Migration**: None (columns/indexes added in `4C-A`).
- **Tests & Gates**: Duplicate insert idempotency; unchanged cached read writes 0 rows; 6h heartbeat writes 1 row; correction/retraction lineage preserves original row; 48h+ gap flag; `< 3` days / `< 7d` span suppresses trend; `community_verified` series excluded from official summary stats; 600-point daily min/max downsampling test; `ruff` + `mypy --strict` + `pytest`.
- **Risks & Rollback**: Incorrect dedup key dropping genuine changes — unit-test every field in hash; revert `4C-C` commit cleanly.
- **Exclusions**: Synthetic backfill, predictive forecasting ML.

### Checkpoint 4C-D — Deterministic EMI Calculator & Semester Budget Planner
- **Scope**:
  - `emi.py`: pure Decimal reducing-balance and `zero_interest` EMI calculator with `down_payment_inr`, `processing_fee_inr`, `fee_gst_pct`, amortization preview (<= 60 rows) with last-month paisa reconciliation, `effective_cost_vs_cash_inr`, `effective_annualized_cost_pct`, mandatory non-lender disclaimer.
  - `planner.py`: `GET/PUT /api/v1/budget/semester/{semester_number}` + `GET /api/v1/budget/shopping-plan` joining `S2` `student_checklist_items` + `academic_resources` + `S4` active `new` offers into `items_priced`, `items_unpriced`, `items_unlinked_to_catalog`, and `items_owned_excluded`.
- **Expected Files**:
  - `backend/app/modules/budget/{emi,planner,repository,schemas,service,router}.py`
  - `backend/app/modules/__init__.py` (mount budget routes if separate routers added)
  - `backend/tests/test_phase4c_budget_emi.py`
- **DB Migration**: None (reuses `#32 budgets`, `#33 shopping_lists`, `#34 shopping_list_items`).
- **Tests & Gates**: 0% no-cost EMI (with & without processing fee + 18% GST); 12%/18%/24% reducing-balance exact check within `±₹0.01`; `sum(principal) == financed_principal_inr`; down payment >= price → `422`; planner mixed owned/priced/unpriced/unlinked test; auth ownership & semester bounds test; `ruff` + `mypy --strict` + `pytest`.
- **Risks & Rollback**: Rounding drift — fixed by residual adjustment on final month; revert `4C-D` commit cleanly.
- **Exclusions**: Actual lender/bank integrations, credit scoring, frontend.

### Checkpoint 4C-E — Watchlists, Price Alerts, Notifications & DPDP Erasure Hook
- **Scope**:
  - Student watchlist CRUD (`GET/POST/PATCH/DELETE /api/v1/watchlist*`, cap `100` items/student, live/cached best-offer enrichment).
  - Price alert CRUD (`GET/POST/PATCH/DELETE /api/v1/price-alerts*`, cap `25` active/student, `target_price_inr` and/or `drop_pct_threshold` vs `baseline_price_inr`, cooldown `6..168h`).
  - Notification inbox (`GET /api/v1/notifications`, `POST /{id}/read`, `POST /read-all`).
  - Celery Beat `evaluate_price_alerts` (every 30m, pure DB SQL, `SELECT ... FOR UPDATE SKIP LOCKED`, strict eligibility: `live` or `cached + recent_24h`, non-anomaly, matching condition; dedup by `cooldown_hours` + `last_triggered_price_inr` + `last_triggered_offer_id`; opt-in email via existing Phase 3 email provider).
  - **DPDP erasure fix**: explicit `DELETE` statements for `student_watchlists`, `price_alerts`, `notifications`, `budgets`, `shopping_lists` inside `backend/app/modules/auth_profiles/service.py:erase_profile_dpdp()`.
- **Expected Files**:
  - `backend/app/modules/budget/{watchlist,repository,schemas,service,router}.py`
  - `backend/app/modules/notifications/{price_alerts,repository,schemas,service,router,tasks}.py`
  - `backend/app/modules/auth_profiles/service.py` (DPDP erasure lines only)
  - `backend/app/core/celery_app.py` (add 30m beat entry + include notifications tasks)
  - `backend/tests/test_phase4c_watchlist_alerts.py`
- **DB Migration**: None (columns added in `4C-A`).
- **Tests & Gates**: Watchlist/alert caps & owner-only IDOR `404`; cooldown & unchanged-price dedup; suppression of `community_verified`, `aging_7d`, `stale_gt_7d`, `anomaly_flagged`, `unavailable`, and wrong-condition offers; concurrent `SKIP LOCKED` evaluation; opt-in email default `false`; DPDP erasure removes all 5 personal tables while preserving `offers`/`price_history`/`product_variants`; `ruff` + `mypy --strict` + `pytest`.
- **Risks & Rollback**: Alert spam on flapping offers — guarded by cooldown + price/offer dedup; kill-switch via disabling beat task or reverting `4C-E`.
- **Exclusions**: Push/SMS/WhatsApp channels, live Tier-B API calls while providers are disabled.

### Checkpoint 4C-F — Integration, Concurrency, Performance, Security & Docs Sync
- **Scope**: End-to-end journey test (onboard → checklist → seed synthetic test offers → normalize → compare 4 winners → history trend → EMI + planner → watchlist & alert → trigger notification → conflict resolve → DPDP erase); `EXPLAIN ANALYZE` on `50k` synthetic `price_history` rows in disposable DB; security/IDOR/RBAC/R-19 regression; `docker stats` check; root docs sync (`DATABASE_DESIGN.md`, `API_SPECIFICATION.md`, `FEATURE_TRACEABILITY.md`, `RISK_REGISTER.md` keeping `R-19` **HIGH**).
- **Expected Files**: `backend/tests/test_phase4c_integration.py`, docs updates.
- **DB Migration**: None (verify final baseline = `57` app tables @ `20261224_0005`, `0` enabled providers).
- **Rollback**: Hold branch before merging to `main` if any gate fails.
- **Exclusions**: Phase 4D frontend, Phase 4E merge review, live provider activation.

---

## 3. Decisions Requiring Explicit Approval Before Starting `4C-A`

1. **Additive Migration `20261224_0005` (`56 → 57` tables)**: Approve `#57 fx_rate_snapshots` and additive columns/constraints on `offers`, `price_history`, `price_alerts`, and `sellers` (including widening `uq_offers_unique_url` to include `item_condition`).
2. **Dynamic Weight Renormalization**: Approve removing neutral `0.50` seller reliability imputation in favor of evidenced-criteria-only renormalization + `reliability_score >= 0.600` floor for `most_reliable`.
3. **Shipping-Unknown Segregation**: Approve excluding `shipping_unknown == true` from `winners.cheapest` and confirmed `within_budget` (surfacing `lowest_base_price_unconfirmed_shipping` separately).
4. **Bearer JWT Alignment**: Confirm all Phase 4C routes continue using `Authorization: Bearer <JWT>` matching live Phase 3/4A/4B backend.
5. **DPDP Erasure Hook Scope**: Approve the minimal edit to `auth_profiles/service.py:erase_profile_dpdp()` during `4C-E`.
6. **Stale-FX Threshold**: Confirm `72 hours` as the maximum age of an `fx_rate_snapshots` row before refusing silent INR conversion.

---

## 4. Formal Checkpoint Acceptance Records

### Phase 4C-A — Accepted (`PASS`)
- **Accepted Commit**: `712da1da1ca23a4da83543f36d365a296197ad05` (superseding `8781c2841e49e0ff771ff84ebe14d8813057c30b`)
- **Scope**: Migration `20261224_0005` (`56 → 57`) + `20261224_0006` (`57 → 58`, `offer_confirmations`), FX snapshots, Decimal-only offer normalizer, community reports, conflict resolution, expiry sweep, and remediation `C-01`–`C-09`.
- **Verdict**: Independent read-only audit **PASS**.

### Phase 4C-B — Formally Closed (`PASS`)
- **Accepted Commit**: `79e12e9c5e06f0a9819e8ea343a34db1d76e83f8` (includes C-14 `d8c4b21`, 4C-B `b243bbd`, CB-01 `fa8070c`, CB-02–CB-09 `79e12e9`)
- **Independent Audit Verdict**: **PASS**
- **Resolved Findings**: `C-14` (Decimal magnitude bounds, sub-precision zero-quantizing FX refusal, narrowed duplicate constraint mapping) and `CB-01` through `CB-09` (sub-paisa positive INR validation, tax-excluded fairness, Redis stampede coalescing, `live_ttl_minutes` post-commit cache invalidation, provenance-aware freshness tie-breaking, 2dp pre-comparison discount quantization, anomaly bucket ordering, 4dp `best_value_score` transparency).
- **Finding Counts**: `0` CRITICAL · `0` HIGH · `0` MEDIUM · `3` non-blocking LOW deferred.
- **Deferred Non-Blocking LOW Observations** *(no code changes authorized in 4C-C)*:
  - `CB-10`: `most_reliable` 2nd tie-breaker compares `comparable_total_inr` without checking `tax_status != "excluded"` first.
  - `CB-11`: `service.py:1383` uses deprecated `status.HTTP_422_UNPROCESSABLE_ENTITY`.
  - `CB-12`: Corrupt non-JSON Redis value at `cache_key` persists until TTL expiry when waiter uses `nx=True`.
- **Verification Snapshot**:
  - Backend tests: **`135 passed`** (1 pre-existing Starlette deprecation warning).
  - Static checks: **Ruff passed** · **strict mypy passed**.
  - Database: **`58` application tables**, Alembic revision **`20261224_0006`**.
  - Providers: **`0/11` enabled** (all remain disabled).
  - Main branch: untouched at **`50bcea1`**.
  - Risk status: **`R-19` remains HIGH** (must not be downgraded).

### Phase 4C-C — Accepted (`PASS`)
- **Formal Verdict**: **PHASE 4C-C: ACCEPTED**
- **Accepted HEAD**: `db123e50341e71cce81beb3d5e5a95bbaf74b420` (remediation commits `5251509`, `392774a`, `db123e5`; initial implementation `a115ed8`, `49f360e`)
- **Independent Re-Audit Verdict**: **PASS**
- **Resolved Findings**: `CC-01` through `CC-07` (**RESOLVED** — source-bucket isolation, 9-field dedup hash + forward `A → B → A` preservation, FX coherence in corrections, date-range `end_date` anchoring, `"admin_curated"` provenance fallback, explicit lineage ancestor identity invariants, symmetric UUID-deterministic downsampling tie-breaks & docs sync).
- **Finding Counts**: `0` CRITICAL · `0` HIGH · `0` MEDIUM · `2` new non-blocking LOW deferred.
- **Deferred Non-Blocking LOW Observations (4C-C)**:
  - `CC-08`: Direct out-of-order replay of a non-root observation `B` after newer `C` in the same UTC minute bypasses `H(B, id_A)` once via `H(B, NONE)`; unreachable through production `normalize_and_upsert_offer()` because `obs_at < existing.last_verified_at` is dropped early with `ignored_stale=True`.
  - `CC-09`: `append_history_correction()` allows nullable `fx_observed_at=None` when converting an INR observation to a foreign currency.
- **Previously Deferred LOW Observations (4C-B)** *(remain deferred)*: `CB-10`, `CB-11`, `CB-12`.
- **Verification Snapshot**:
  - Backend tests: **`153 passed`** (1 pre-existing deferred `CB-11` Starlette deprecation warning).
  - Static checks: **Ruff passed** · **strict mypy passed** (`133` source files).
  - Database: **`58` application tables**, Alembic revision **`20261224_0006`**.
  - Docker services: all **`6`** healthy.
  - Providers: **`0/11` enabled** (all remain disabled).
  - Main branch: untouched at **`50bcea1`** (no merge performed).
  - Risk status: **`R-19` remains HIGH** and is a production-readiness prerequisite.

### Phase 4C-D — Accepted (`PASS`)
- **Formal Verdict**: **PHASE 4C-D: ACCEPTED**
- **Accepted HEAD**: `393d4d2758cb0d48bcba931de2ffc5ca72074155` (remediation commits `b6fc9dd`, `393d4d2`; initial implementation `608239f`, `9950252`)
- **Independent Audit Verdict**: **PASS**
- **Resolved Findings**: `CD-01` through `CD-04` independently verified **RESOLVED** (`category_allocations` sum overflow HTTP `422`, `over_budget` minimum-known-spend + uncertainty warnings, official-over-community offer precedence, EMI raw pre-quantization bounds + sub-0.01% positive rate rejection + `-0.00` normalization).
- **Finding Counts**: `0` new CRITICAL · `0` new HIGH · `0` new MEDIUM · `0` new LOW.
- **Retained Deferred Non-Blocking LOW Observations**: `CD-05` (`shopping-plan` `400` vs `422`, authenticated `Cache-Control` headers, minor API-contract doc sync, DPDP test `actor_user_id=None` audit row cleanup), plus prior `CB-10`–`CB-12` and `CC-08`–`CC-09`.
- **Verification Snapshot**:
  - Backend tests: **`165 passed`** (1 pre-existing deferred `CB-11` Starlette deprecation warning).
  - Static checks: **Ruff passed** · **strict mypy passed** (`135` source files).
  - EMI numerical & boundary verification: **passed** (exact principal reconciliation & `0.00` closing balance).
  - Database & infrastructure invariants: **`58` application tables**, Alembic revision **`20261224_0006`**, all `6` Docker services running/healthy, **`0/11` providers enabled**, clean working tree.
  - Main branch: untouched at **`50bcea1`** (no merge performed).
  - Risk status: **`R-19` remains HIGH** production-readiness risk.

### Phase 4C-E — Accepted (`PASS`)
- **Formal Verdict**: **PHASE 4C-E: ACCEPTED**
- **Exact Accepted HEAD**: `cc281f192e205b80f769ef0660a27eb6a2722de8` (remediation commits `11ff6ff`, `b6cf268`, `ee9d5bb`, `cc281f1`; initial implementation `9e3ff75`, `9084d3d`, `e19b1d4`, `022cfa2`)
- **Independent Audit Verdict**: **PASS**
- **Resolved Findings**: `CE-01` through `CE-04` independently verified **RESOLVED** (shared `is_fx_fresh_for_offer()` in watchlists & alerts, strict lower-price novelty across sellers, `25` active / `100` total alert caps under advisory lock + alert list filtering/pagination, wrap-around Redis cursor with in-process outage fallback & per-alert savepoint isolation).
- **Finding Counts**: `0` CRITICAL · `0` HIGH · `0` MEDIUM · deferred LOW observations retained untouched.
- **Retained Deferred Non-Blocking LOW Observations**: `CE-05a`–`CE-05d`, `CE-06a`–`CE-06b`, `CD-05`, `CB-10`–`CB-12`, and `CC-08`–`CC-09`.
- **Verification Snapshot**:
  - Backend tests: **`175 passed`** (`1` pre-existing deferred `CB-11` Starlette deprecation warning).
  - Static checks: **Ruff passed** · **strict mypy passed** (`138` source files).
  - Database & infrastructure invariants: **`58` application tables**, Alembic revision **`20261224_0006`**, all **`6`** Docker services healthy/up, Redis & Celery operational, **`0/11` providers enabled**, clean working tree.
  - Main branch: untouched at **`50bcea1f9835241dc68892ef28e39f25b1f2af65`** (no merge performed).
  - Risk status: **`R-19` remains HIGH** production-readiness prerequisite.

### Phase 4C-F — Accepted & Closed (`PASS`)
- **Formal Verdict**: **PHASE 4C-F: ACCEPTED & CLOSED (`PASS`)** *(NOT production-ready while `R-19` remains **HIGH**; Open-World Discovery is **NOT YET IMPLEMENTED**)*
- **Exact Accepted HEAD**: `88697c45fd1cb089abfd09b928bfbf9a758f01e6` (remediation of `CF-01`–`CF-03`; prior audited docs commit `c3be3fa` `CONDITIONAL PASS`; initial test commits `2bb805c`, `aebf662`)
- **Independent Re-Audit Verdict**: **PASS** (`0` CRITICAL · `0` HIGH · `0` MEDIUM unresolved in Phase 4C-F)
- **Resolved Findings**: `CF-01` (real PG `OperationalError` + Celery retry/exhaustion), `CF-02` (Workflow E HTTP/DB assertions for stale FX, concurrent 100-alert cap, 14%/15% drop-% boundary, Redis cursor wrap-around), `CF-03` (continuous `MouserAdapter.search()` → `ingest_provider_item()` → `normalize_and_upsert_offer()` → `/compare` + independent expired vs. anomaly exclusions; verified zero production disabled-provider bypass).
- **Retained Deferred Non-Blocking LOW Observations**: `CF-04`, `CF-05`, `CF-06`, `CF-07` (Phase 4C-F), plus prior `CE-05a`–`CE-05d`, `CE-06a`–`CE-06b`, `CD-05`, `CB-10`–`CB-12`, and `CC-08`–`CC-09`.
- **Verification Snapshot (`88697c4`)**:
  - Backend tests: **`186 passed, 1 warning in 44.93s`** (`1` pre-existing deferred `CB-11` Starlette deprecation warning).
  - Static checks: **Ruff passed** (`exit 0`) · **strict mypy passed** (`138` source files, `exit 0`).
  - Database & infrastructure invariants: **`58` application tables**, Alembic **`20261224_0006`**, `168` demo products / `178` variants / `20` exact model numbers / `51` baseline `source_provenance` rows, **`0` transient rows**, `6/6` Docker services healthy/up, Redis `PING=True` (`0` residual keys), Celery `OK pong`, **`0/11` providers enabled**, clean working tree.
  - Main branch: untouched at **`50bcea1f9835241dc68892ef28e39f25b1f2af65`** (no merge performed; Phase 4D not started).
  - Disposable-DB Benchmark (`insighted_perf_tmp`, dropped post-run — **synthetic/single-host caveat `CF-04`**): `200` products, `1,000` variants, `10,000` offers, `50,100` `price_history` rows (`EXPLAIN ANALYZE` `0.437 ms`, `Bitmap Index Scan`), `10,000` active alerts swept in `11.494s` (`870.0 alerts/sec`, `0` failures), Redis compare cache `3.35x` speedup (`4.96ms → 1.48ms`).
  - Risk status: **`R-19` remains HIGH (UNRESOLVED)** production-readiness prerequisite.
- **Mandatory Product Requirement — Open-World Discovery**: **NOT YET IMPLEMENTED** (Phase 4C supports in-catalogue PostgreSQL discovery only with `0/11` providers enabled). Dedicated **Open-World Discovery Architecture & Planning** milestone must be authorized before implementation.
- **Full Evidence**: See [`PHASE_4C_F_CLOSURE.md`](PHASE_4C_F_CLOSURE.md) and [`PHASE_4C_F_ACCEPTANCE_REPORT.md`](PHASE_4C_F_ACCEPTANCE_REPORT.md).
