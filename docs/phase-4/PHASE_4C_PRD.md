# InsightEd — Phase 4C Product Requirements Document (PRD)

**Document Status**: Planning Only — Zero Code / Zero Implementation Authorized  
**Date**: `2026-12-24`  
**Scope**: Phase 4C — Pricing Intelligence Engine (`S4`, `S10`, `S12`, plus minimal `S1` DPDP erasure hook and `S3` conflict resolution completion)

---

## 1. Product Vision & Zero-Fabrication Manifesto

Phase 4C transforms verified product and provider data into **trustworthy, comparable, and explainable price intelligence** for Indian engineering students.

**Non-Negotiable Zero-Fabrication Rules:**
1. **Never fabricate** prices, historical prices, shipping charges, taxes, discounts, seller reliability scores, availability, or financing offers.
2. **Unknown stays explicitly unknown** (`NULL` + explicit boolean/enum flag such as `shipping_unknown=true`, `tax_status="unknown"`, `reliability_score=null`).
3. **Cached is never live**; `community_verified` is never mixed with official API offers or allowed to trigger price alerts.
4. **Exact variants only**: offers and price history bind exclusively to `exact_match` canonical variants — never probable/ambiguous/quarantined items.
5. **Hypothetical EMI is never a lender offer**: every EMI calculation carries an explicit non-lender educational disclaimer.

---

## 2. Target Users & Jobs-to-be-Done

| Persona | Core Need | Phase 4C Deliverable |
|---|---|---|
| **First-Year Engineering Student** | Know true total payable cost (shipping/fees/tax status) for calculators, lab kits, and textbooks without surprise checkout costs. | TAC normalization + 4-winner comparison + condition segregation (`new` vs `refurbished`/`used`). |
| **Budget-Conscious Senior / Project Lead** | Track laptops, oscilloscopes, and dev boards over a semester, estimate monthly EMI outflow with fees/GST, and plan total semester spend against a cap. | Honest price history + EMI calculator + Semester Shopping Planner + watchlists & price alerts. |
| **Verified Student Contributor** | Report an authentic observed store/campus price without overwriting official distributor feeds. | Verified-student-only `POST /api/v1/offers/community-report` segregated as `community_verified`. |
| **Platform Administrator** | Resolve price/stock/anomaly conflicts, manage dated FX snapshots, and keep pricing integrity auditable. | `POST /admin/data-quality/conflicts/{id}/resolve` + `/admin/pricing/fx-rates`. |

---

## 3. Functional Requirements (`REQ-4C-*`)

### Workstream A — Offer & Price Normalization
- **`REQ-4C-01`**: Normalize selling prices into INR `NUMERIC(12,2)` (`ROUND_HALF_UP`) while preserving `native_price`, `native_currency`, `fx_rate_to_inr`, `fx_source`, and `fx_observed_at`.
- **`REQ-4C-02`**: Refuse silent FX conversion when the newest verified snapshot is older than `72` hours; surface offer as `fx_unavailable` / non-comparable in INR.
- **`REQ-4C-03`**: Model tax transparently via `tax_status` (`included`, `excluded`, `unknown`); never default unknown tax to `included`.
- **`REQ-4C-04`**: Preserve `shipping_charge = NULL` when undisclosed; expose `shipping_unknown=true`, `base_known_cost_inr`, and nullable `comparable_total_inr`.
- **`REQ-4C-05`**: Compute `discount_amount` and `discount_pct` strictly when `mrp IS NOT NULL AND mrp > current_price`; emit `null` otherwise. Exclude unverified coupons.
- **`REQ-4C-06`**: Enforce 4-state `price_state` (`live`, `cached`, `community_verified`, `unavailable`) and 5-tier `freshness_tier` (`live_lt_15m`, `recent_24h`, `aging_7d`, `stale_gt_7d`, `unavailable`) dynamically at read time using per-provider `live_ttl_minutes`.
- **`REQ-4C-07`**: Detect and log cross-source disagreements (`price_disagreement > 5%`, `stock_disagreement`, `currency_mismatch`) and `> 45%` single-day `price_jump_anomaly` into `offer_conflict_logs` with `anomaly_flagged=true`.
- **`REQ-4C-08`**: Provide `POST /api/v1/admin/data-quality/conflicts/{conflict_id}/resolve` (`platform_admin` only) and `POST /api/v1/offers/community-report` (verified student only, never fetches user URL).
- **`REQ-4C-09`**: Run `sweep_expired_offers` Celery Beat task every 15 minutes (pure SQL, zero external calls).

### Workstream B — Exact Product & Variant Integrity
- **`REQ-4C-10`**: Reject creation/upsert of `offers` or `price_history` unless `seller_product_mappings.match_status == 'exact_match'` AND `canonical_variant_id IS NOT NULL` (or admin-verified override recorded in `audit_logs`).
- **`REQ-4C-11`**: Widen `offers` uniqueness to `(variant_id, seller_id, offer_url_hash, item_condition)` so `new` and `refurbished`/`used` offers never overwrite each other.
- **`REQ-4C-12`**: Reject cross-variant comparison payloads; every `GET /variants/{variant_id}/offers`, `/compare`, and `/price-history` is strictly scoped to one exact `variant_id`.

### Workstream C — Deterministic Four-Winner Comparison Engine
- **`REQ-4C-13`**: Segregate `item_condition == 'new'` from `refurbished`/`used` (`refurbished_and_used[]`) and exclude `stale_gt_7d` / `anomaly_flagged` / `unavailable` offers from default winners.
- **`REQ-4C-14`**: Compute four distinct winners deterministically:
  1. `cheapest` (lowest verified `comparable_total_inr` with `shipping_unknown == false`; sibling `lowest_base_price_unconfirmed_shipping` when none confirm shipping).
  2. `best_value` (dynamic weight renormalization over **evidenced criteria only**; zero `0.50` imputation; exposes `evidence_coverage_pct` and `missing_criteria[]`).
  3. `most_reliable` (`reliability_score IS NOT NULL AND reliability_evidence_basis IS NOT NULL AND reliability_score >= 0.600`; returns `null` if none qualify).
  4. `within_budget` (highest `best_value` where `comparable_total_inr <= budget_cap_inr`; optional explicit opt-in `allow_unconfirmed_shipping=true`).
- **`REQ-4C-15`**: Apply deterministic 5-level tie-breaking and return full explanation metadata (`weights_used`, `effective_weights`, `component_scores`, `missing_criteria`, `notices[]`).

### Workstream D — Immutable Price History & Honest Trends
- **`REQ-4C-16`**: Append observations strictly on genuine observations (first seen, state/price/shipping/availability change, or `>= 6h` heartbeat); never backfill synthetic history.
- **`REQ-4C-17`**: Enforce DB-level deduplication via `observation_dedup_hash` and support immutable `correction`/`retraction` rows via `supersedes_history_id` (no `UPDATE`/`DELETE`).
- **`REQ-4C-18`**: Return `gap_after: true` for consecutive intervals `> 48h`, isolate series by `item_condition` and `source_type`, and compute `trend_direction`/`price_percentile` only when `>= 3` distinct-day observations span `>= 7` days.

### Workstream E — Deterministic EMI & Budget Intelligence
- **`REQ-4C-19`**: Compute reducing-balance and `zero_interest` EMI strictly in `Decimal` with `down_payment_inr`, `processing_fee_inr`, `fee_gst_pct`, last-month paisa reconciliation, `effective_cost_vs_cash_inr`, and mandatory non-lender disclaimer.
- **`REQ-4C-20`**: Provide semester budget CRUD (`GET/PUT /api/v1/budget/semester/{semester_number}`) and Semester Shopping Planner (`GET /api/v1/budget/shopping-plan`) partitioning `items_priced`, `items_unpriced`, `items_unlinked_to_catalog`, and `items_owned_excluded`.

### Workstream F — Watchlists, Price Alerts & Notifications
- **`REQ-4C-21`**: Provide owner-only CRUD for `student_watchlists` (max `100` items/student) and `price_alerts` (max `25` active alerts/student; `target_price_inr` and/or `drop_pct_threshold` vs `baseline_price_inr`).
- **`REQ-4C-22`**: Run `evaluate_price_alerts` every 30 minutes (pure DB SQL, `FOR UPDATE SKIP LOCKED`), triggering only on eligible `live` or `cached + recent_24h` non-anomaly offers matching `item_condition`, enforcing `cooldown_hours` (`6..168h`) and `last_triggered_price_inr` dedup.
- **`REQ-4C-23`**: Create in-app `notifications` with inbox read endpoints (`GET`, `POST /{id}/read`, `POST /read-all`) and opt-in email (`channel_email=false` default).
- **`REQ-4C-24`**: Explicitly purge `student_watchlists`, `price_alerts`, `notifications`, `budgets`, `shopping_lists` inside `auth_profiles/service.py:erase_profile_dpdp()` while preserving shared `offers`, `price_history`, `product_variants`, and `source_provenance`.

---

## 4. Non-Functional Requirements

- **Arithmetic**: Zero `float` money calculations anywhere in backend (Python `Decimal` + Postgres `NUMERIC(12,2)` / `NUMERIC(12,6)`).
- **Performance**: Cached `compare` p95 `< 40 ms`; uncached `compare` p95 `< 150 ms`; `price-history` (`500` pts) p95 `< 200 ms`.
- **Security**: Bearer JWT auth, owner-only IDOR returning `404`, `platform_admin` RBAC, fail-closed rate limits on write/admin endpoints, `R-19` retained **HIGH**.
- **Resource Footprint**: Zero new Docker containers; host memory stays well within 16 GB RAM workstation envelope.
- **Cost**: ₹0 / \$0 incremental cost in dev/MVP; all 11 providers remain `is_enabled=false`.

---

## 5. Out of Scope for Phase 4C

- Live external API calls or enabling any of the 11 providers.
- Web scraping, paid APIs (SerpApi, Keepa, ISBNdb), or affiliate account activation.
- Frontend UI screens (Phase 4D).
- ML review integrity / fake-review detection (Phase 5).
- Compatibility solver / AI assistant / personalized MCDA ranking (Phases 6–7).
- Non-custodial peer marketplace, rentals, group buys, college-ID promo unlock (Phase 8).
