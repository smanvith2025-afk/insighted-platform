# InsightEd — Phase 4C Research & Gap Analysis

**Document Status**: Planning Only — Zero Code / Zero Migrations / Zero Live API Calls  
**Date**: `2026-12-24`  
**Audited Baseline**: Branch `feat/phase-4-discovery-pricing` @ `d9e4e81f9949a0db99aa920dcc94bf470234776c` (`main` @ `50bcea1f9835241dc68892ef28e39f25b1f2af65`)  
**Phase 4B Status**: Formally passed independent acceptance audit (`PASS`: 0 CRITICAL / 0 HIGH / 0 MEDIUM, 96 passing tests, 11/11 providers disabled)

---

## 1. Verified Live Baseline Summary

| Component | Verified State at `d9e4e81` |
|---|---|
| **Database Schema** | `56` application tables @ Alembic `20261224_0004` (`migrations 0001–0004` immutable) |
| **Demo Catalogue** | `168` demo products, `178` demo variants, `20` exact retained `model_number`s, `100%` flagged `is_demo_seed=true` |
| **Pricing & Sync Tables** | `0` `offers`, `0` `price_history`, `0` `provider_sync_runs`, `0` `seller_product_mappings`, `0` `offer_conflict_logs`, `0` `source_provenance` |
| **Providers** | `11` seeded `provider_configs` rows (`0` enabled; all Tier-2/Tier-3 stubs strictly locked) |
| **Automated Quality Gates** | `96` pytest passing, Ruff clean, Mypy strict clean (`129` source files) |
| **Docker Runtime** | `6` healthy containers (`backend`, `celery-worker`, `celery-beat`, `frontend`, `postgres`, `redis`), `~469.2 MiB` RAM |
| **Implemented Phase 4A/4B Routes** | `/api/v1/products/*`, `/api/v1/variants/compare-specs`, `/api/v1/admin/data-quality/*` (incl. `GET /conflicts`), `/api/v1/admin/providers/*` |
| **Scaffolded Target Modules** | `S10` (`budget/router.py` — stub), `S12` (`notifications/router.py` — stub); `S4` (`pricing/router.py` — admin providers only) |

---

## 2. Eight Verified Gaps & Contradictions in Existing Phase 4 Planning Docs

Treating existing Phase 4 docs as proposals and checking them directly against live ORM models and backend code surfaced **eight concrete gaps** that Phase 4C MUST correct:

### Gap 1 — Prior Plan Claimed "Zero DB Changes" for Phase 4C (`PHASE_4_IMPLEMENTATION_PLAN.md:52`)
**Finding**: **False.** Live ORM models lack critical pricing, FX, deduplication, reliability-provenance, and alert fields:
- `offers` (`backend/app/modules/pricing/models.py:54-125`):
  - Lacks `provider_config_id` FK (`provider_configs.id`) for direct per-provider freshness TTL lookups without joining through `source_provenance.provider_name`.
  - Lacks native currency / FX snapshot columns (`native_price`, `native_currency`, `fx_rate_to_inr`, `fx_source`, `fx_observed_at`).
  - Lacks `stock_quantity INT NULL` and `anomaly_flagged BOOLEAN NOT NULL DEFAULT false`.
  - Uses `tax_included BOOLEAN NOT NULL DEFAULT true`, which **silently fabricates tax inclusion** when a provider omits tax disclosure. Must add `tax_status VARCHAR(16) NOT NULL DEFAULT 'unknown' CHECK (tax_status IN ('included','excluded','unknown'))`.
  - `uq_offers_unique_url (variant_id, seller_id, offer_url_hash)` can cause `new` and `refurbished`/`used` offers sharing the same canonical URL to collide; must be widened to `(variant_id, seller_id, offer_url_hash, item_condition)`.
- `price_history` (`backend/app/modules/pricing/models.py:128-180`):
  - Lacks `observation_dedup_hash CHAR(64)` + unique index `(variant_id, seller_id, observation_dedup_hash)` for DB-enforced duplicate prevention.
  - Lacks immutable correction/retraction lineage (`record_kind IN ('observation','correction','retraction')`, `supersedes_history_id UUID NULL`).
  - Lacks native FX columns (`native_amount`, `native_currency`, `fx_rate_to_inr`, `fx_observed_at`) and `tax_status`.
- `price_alerts` (`backend/app/modules/notifications/models.py:19-37`):
  - Missing `baseline_price_inr`, `item_condition`, `channel_in_app`, `channel_email`, `trigger_count`, `last_triggered_price_inr`, `last_triggered_offer_id`, `created_at`, `updated_at`, plus `CHECK (target_price_inr IS NOT NULL OR drop_pct_threshold IS NOT NULL)` and `(user_id, is_active)` index.
- `sellers` (`backend/app/modules/pricing/models.py:33-52`):
  - Has `reliability_score NUMERIC(4,3) NULL` and `return_policy_days INT NULL`, but lacks `reliability_evidence_basis VARCHAR(120) NULL` and `reliability_verified_at TIMESTAMPTZ NULL` to prevent unverified/invented reliability scores.
- No table exists to store dated, auditable FX rate snapshots.

**Resolution**: Additive Migration `20261224_0005_phase4c_pricing_intelligence.py` (`56 → 57` tables, adding `#57 fx_rate_snapshots` + additive columns/constraints/indexes; `0001`–`0004` untouched).

### Gap 2 — Neutral `0.50` Imputation for Unrated Sellers (`PHASE_4_PRICE_INTELLIGENCE.md:77`)
**Finding**: Assigning a neutral `0.50` reliability score to unrated sellers fabricates evidence where none exists and can boost unverified sellers above weakly evidenced ones.  
**Resolution**: Replace static imputation with **dynamic weight renormalization** across evidenced criteria ONLY. Unrated `reliability_score` or unknown `return_policy_days` are excluded from both numerator and denominator, and every scored offer returns `evidence_coverage_pct` and `missing_criteria[]`. `winners.most_reliable` requires `reliability_score IS NOT NULL AND reliability_evidence_basis IS NOT NULL AND reliability_score >= 0.600` (returning `null` with `ineligible_reason="insufficient_reliability_evidence"` when none qualify).

### Gap 3 — Shipping-Unknown Reality Across Tier-1 Distributors
**Finding**: All three commercial Tier-1 adapters (`digikey_v4.py:95`, `mouser.py:138`, `element14.py:115`) declare `supports_shipping_cost=False` and emit `shipping_charge=None`.  
**Resolution**: Strictly separate:
- `comparable_total_inr`: populated **only** when `shipping_charge IS NOT NULL` (`selling_price_inr + shipping_charge_inr + platform_fee_inr + other_charges_inr - verified_discount_inr`).
- `base_known_cost_inr`: always computed (`selling_price_inr + platform_fee_inr + other_charges_inr - verified_discount_inr`) with `shipping_unknown=true`.
- `winners.cheapest` considers **only** offers with `shipping_unknown == false`. When no offer discloses shipping, `winners.cheapest` is `null` with `ineligible_reason="no_confirmed_shipping_offers"`, and sibling `lowest_base_price_unconfirmed_shipping` transparently surfaces the lowest base-priced offer without assuming ₹0 shipping.

### Gap 4 — DPDP Erasure Cascade Bug & Wrong Module Path (`PHASE_4_IMPLEMENTATION_PLAN.md:51`)
**Finding**: The existing plan referenced `backend/app/modules/identity/service.py` (does not exist; actual path is `backend/app/modules/auth_profiles/service.py:723-795`). Critically, `erase_profile_dpdp()` performs **in-place anonymization** (`user.email = ...`, `user.deleted_at = now`) rather than `DELETE FROM users`, so PostgreSQL `ON DELETE CASCADE` constraints on `student_watchlists`, `price_alerts`, `notifications`, `budgets`, and `shopping_lists` **will never fire**.  
**Resolution**: Phase 4C-E adds explicit `DELETE` statements inside `erase_profile_dpdp()` for all user-owned pricing/budget/alert tables while leaving shared `offers`, `price_history`, `product_variants`, and `source_provenance` intact.

### Gap 5 — Auth / CSRF Mismatch in `PHASE_4_API_CONTRACTS.md`
**Finding**: Live authentication (`backend/app/core/security.py:40-43`) issues `Authorization: Bearer <JWT>` for API endpoints; refresh and CSRF cookies are strictly path-scoped to `/api/v1/auth`.  
**Resolution**: All Phase 4C authenticated endpoints use `Authorization: Bearer <JWT>` via `get_current_user` / `require_roles("platform_admin")` (matching Phase 3/4A/4B), plus `user.verification_status == "verified"` for `POST /api/v1/offers/community-report`.

### Gap 6 — `GET /admin/data-quality/conflicts` Already Exists
**Finding**: `backend/app/modules/discovery/router.py:276-297` already implements `GET /api/v1/admin/data-quality/conflicts`.  
**Resolution**: Phase 4C-A adds only `POST /api/v1/admin/data-quality/conflicts/{conflict_id}/resolve` alongside existing `admin_data_quality_router` rather than duplicating the GET endpoint.

### Gap 7 — Incomplete EMI Calculator Contract
**Finding**: Prior `GET /api/v1/budget/emi-calculate` omitted `down_payment_inr`, `fee_gst_pct` (18% GST on bank processing fees in India), explicit `emi_mode` (`zero_interest` vs `standard_reducing_balance`), and last-month paisa rounding reconciliation.  
**Resolution**: Full deterministic EMI contract defined in `PHASE_4C_BUDGET_EMI.md`.

### Gap 8 — `academic_resources.product_id` Linkage Granularity
**Finding**: `backend/app/modules/academic/models.py:205` links `academic_resources` to `product_id` (nullable, often `NULL` in demo seed), NOT `variant_id`.  
**Resolution**: Semester Shopping Planner (`#17`) partitions items into four honest buckets: `items_priced`, `items_unpriced`, `items_unlinked_to_catalog`, and `items_owned_excluded`. Never treats unpriced or unlinked items as ₹0.

---

## 3. Domain Research — Indian Engineering Student Pricing Realities

| Area | Key Real-World Finding | Phase 4C Design Impact |
|---|---|---|
| **GST Display Conventions** | Indian retail portals (Amazon.in, Flipkart, Croma) normally quote GST-inclusive MRP/selling prices; global B2B component distributors (Digi-Key, Mouser, Element14 India) often display prices *excluding* GST/customs duties until checkout, or omit disclosure in API responses. | `tax_status` uses 3-state enum (`included`, `excluded`, `unknown`); never silently assume `included`. |
| **Shipping Opacity** | Free shipping thresholds (e.g., ₹499 retail, ₹3,500–₹4,000+ international electronics distributors) mean unit-level API feeds rarely return guaranteed checkout shipping for a student's pincode. | `shipping_charge` stays `NULL` (`shipping_unknown=true`) unless explicitly returned; segregated from confirmed `comparable_total_inr`. |
| **FX & Import Costs** | International distributor feeds may fall back to USD/EUR when INR pricing is absent. Retail card FX markups (1.5%–3.5%) and customs/IGST materially affect final cost. | Preserve native currency + dated FX snapshot (`fx_rate_snapshots`); refuse silent conversion if snapshot > 72h old; emit mandatory duties/GST notice. |
| **No-Cost EMI in India** | "No-Cost EMI" often includes an upfront processing fee (e.g., ₹199–₹999) **plus 18% GST** on the processing fee (and sometimes GST on the merchant-discounted interest component). | Separate `emi_mode`: `zero_interest` vs `standard_reducing_balance`; compute `total_fees_with_gst_inr` and `effective_cost_vs_cash_inr`. |
| **Alert Fatigue** | Price flapping (e.g., ₹499 → ₹520 → ₹499) and repeated re-alerts at the exact same price cause students to mute notifications. | Combine `cooldown_hours` (`6..168h`, default `24h`) with `last_triggered_price_inr` / `last_triggered_offer_id` dedup and anomaly suppression. |
| **Data Honesty** | Engineering students compare exact specs (8GB vs 16GB RAM, Indian vs US textbook print, 150mm vs 200mm caliper). Mixing variants or showing cached prices as live destroys trust. | Hard gate: only `exact_match` mappings enter `offers`/`price_history`; `price_state` computed dynamically from `last_verified_at` vs `live_ttl_minutes`. |

---

## 4. Provider & Cost Constraints Preserved

All 11 `provider_configs` remain `is_enabled=false`. Phase 4C development, testing, and verification run **100% offline** using existing seeded catalog data, mocked adapters, deterministic math, and admin/manual test fixtures. Zero live API calls, zero paid subscriptions, zero scraping.
