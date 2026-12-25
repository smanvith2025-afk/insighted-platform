# InsightEd — Phase 4C Watchlists, Price Alerts & Notifications

**Document Status**: Accepted (`PASS` — `cc281f1`)  
**Date**: `2026-12-25`  
**Implementation**: `backend/app/modules/budget/watchlist.py` (`S10`), `backend/app/modules/notifications/{schemas,price_alerts,repository,service,tasks,router}.py` (`S12`), DPDP 5-table purge in `backend/app/modules/auth_profiles/service.py` (`S1`), Beat task `s12-evaluate-price-alerts-30m` in `backend/app/core/celery_app.py`  
**Database Migration**: None — reuses `#55 student_watchlists`, `#42 price_alerts`, `#43 notifications`, `#32 budgets`, `#33 shopping_lists` @ `20261224_0006` (`58` application tables)  

---

## 1. Student Watchlists (`student_watchlists`, `#55`)

- **Purpose**: Tracks exact `product_variants` a student cares about (separate from semester `student_checklist_items` and active alert rules).
- **Ownership & Cap**: Strictly owner-only (`user_id == current_user.id`; IDOR returns `404`). Max **`100` items/student** (`409` when exceeded).
- **Read Enrichment**: Joins best active `new` offer summary (`comparable_total_inr` / `base_known_cost_inr`, `price_state`, `freshness_tier`, `last_verified_at`) and computes `target_delta_inr = current_price - target_budget_inr` (only when confirmed price exists).
- **Tier-B Sync Priority**: When providers are explicitly enabled in a future milestone, `COUNT(user_id)` per `variant_id` (aggregated with zero PII) determines which variants qualify for twice-daily quota-budgeted refresh.

---

## 2. Price Alerts (`price_alerts`, `#42`)

- **Ownership & Cap**: Strictly owner-only (`404` on foreign ID). Max **`25` active alerts/student** and **`100` total alerts/student** (active + inactive), enforced under the `price_alert_cap` advisory lock.
- **Dual Trigger Conditions** (at least one required via DB `CHECK`):
  1. `target_price_inr`: Fires when eligible offer price `<= target_price_inr`.
  2. `drop_pct_threshold` (`1..90%`): Fires when `(baseline_price_inr - offer_price) / baseline_price_inr * 100 >= drop_pct_threshold`. (`baseline_price_inr` snapshotted on alert creation from current eligible offer; returns `400` if caller specifies `drop_pct_threshold` with no existing eligible offer to establish a baseline.)
- **Strict Eligibility Gate (Anti-Misleading Alerts)**:
  An offer may trigger an alert **ONLY IF ALL** hold:
  - `offers.is_active == true`
  - `offers.item_condition == alert.item_condition`
  - `offers.availability IN ('in_stock', 'limited_stock')`
  - `offers.anomaly_flagged == false` (`> 45%` jump anomalies suppressed!)
  - `effective_price_state == 'live'` **OR** (`effective_price_state == 'cached'` **AND** `effective_freshness_tier == 'recent_24h'`)
  - **Strictly excluded**: `community_verified`, `aging_7d`, `stale_gt_7d`, `unavailable`, `out_of_stock`, `discontinued`, and unconfirmed-FX offers.
  - *Shipping note*: Uses `comparable_total_inr` when available; if an alert fires on a `base_known_cost_inr` offer (`shipping_unknown=true`), notification body explicitly warns *"Excludes unconfirmed shipping charges"*.

---

## 3. Deduplication, Cooldown & Flapping Prevention

An eligible alert fires ONLY when **both** checks pass:
1. **Cooldown elapsed**: `last_triggered_at IS NULL` OR `now() - last_triggered_at >= cooldown_hours` (`6..168h`, default `24h`).
2. **Strict lower-price novelty (`CE-02`)**: `last_triggered_price_inr IS NULL` OR `eval_price_inr < last_triggered_price_inr` (regardless of seller or `offer_id` changes — prevents higher-price or same-price re-firing across sellers).

---

## 4. Evaluation Sequence Diagram (`evaluate_price_alerts`, Every 30m)

```mermaid
sequenceDiagram
    participant Beat as "Celery Beat (30m)"
    participant Eval as "evaluate_price_alerts (celery queue)"
    participant PG as "PostgreSQL 16"
    participant Mail as "Phase 3 Email Provider (opt-in)"

    Beat->>Eval: Trigger batch tick
    loop Chunks of 200 active alerts
        Eval->>PG: SELECT ... FROM price_alerts WHERE is_active=true FOR UPDATE SKIP LOCKED
        Eval->>PG: Fetch eligible live/recent_24h non-anomaly offers
        alt Trigger condition + cooldown + novelty pass
            Eval->>PG: INSERT notifications (channel='in_app')
            Eval->>PG: UPDATE price_alerts SET last_triggered_at, last_triggered_price_inr, last_triggered_offer_id, trigger_count+1
            opt alert.channel_email == true
                Eval->>Mail: Send sanitized alert email (no secrets, opt-in only)
            end
        end
        Eval->>PG: COMMIT batch
    end
```

---

## 5. Quota Protection & Failure Handling

- **Zero External API Calls**: `evaluate_price_alerts` is 100% pure DB SQL over already-verified `offers`. It consumes **zero** Digi-Key/Mouser/Element14 quota.
- **Worker Crash / Retries**: `SKIP LOCKED` prevents concurrent worker double-fires. Email failures log a sanitized warning without rolling back the committed in-app notification.
- **User Opt-In**: `channel_email` defaults to `false`; students must explicitly opt in.
- **Remediated Guarantees (`CE-01`–`CE-04`)**:
  - `CE-01`: Watchlist offer enrichment reuses `is_fx_fresh_for_offer()` (`currency == "INR"`, finite positive FX rate, `<= 72h` age, `<= +5m` future skew).
  - `CE-02`: Subsequent alert triggers require strictly lower `eval_price_inr < last_triggered_price_inr` regardless of seller/`offer_id` changes.
  - `CE-03`: Per-user alert caps enforce both `25` active and `100` total alerts (active + inactive) under the `price_alert_cap` advisory lock; `GET /api/v1/price-alerts` supports `is_active`, `variant_id`, `page`, and `page_size` (`1..50`).
  - `CE-04`: `evaluate_all_due_price_alerts()` persists a wrap-around Redis cursor (`cursor:price_alerts:after_id`, TTL `24h`, in-process fallback on Redis outage) and isolates per-alert errors inside `db.begin_nested()` savepoints while propagating DB-wide operational errors for Celery retry.
- **Deferred LOW Observations (Retained Untouched)**: `CE-05a` (email outbox/idempotency ledger), `CE-05b` (explicit `null` no-op on non-nullable alert PATCH fields), `CE-05c` (same-alert reactivation race at cap `24`), `CE-05d` (same-offer `A → B → A` suppression), `CE-06a` (per-process `_fallback_sweep_cursor` under multi-process split-Redis outage), `CE-06b` (`max_batches=1` wrap-around consumes sole loop iteration). Also retained: `CD-05`, `CB-10`–`CB-12`, `CC-08`–`CC-09`. `R-19` remains **HIGH**.

---

## 6. Formal Acceptance Record (Phase 4C-E)

- **Formal Verdict**: **PHASE 4C-E: ACCEPTED (`PASS`)**
- **Exact Accepted Commit**: `cc281f192e205b80f769ef0660a27eb6a2722de8` (remediation commits `11ff6ff`, `b6cf268`, `ee9d5bb`, `cc281f1`; initial implementation `9e3ff75`, `9084d3d`, `e19b1d4`, `022cfa2`)
- **Resolved Findings**: `CE-01` through `CE-04` independently verified **RESOLVED**.
- **Finding Counts**: `0` CRITICAL · `0` HIGH · `0` MEDIUM · deferred LOW observations retained untouched.
- **Verification Baseline**:
  - Backend tests: **`175 passed`** (`1` pre-existing deferred `CB-11` Starlette deprecation warning).
  - Static checks: **Ruff passed** · **strict mypy passed** (`138` source files).
  - Database: **`58` application tables**, Alembic revision **`20261224_0006`**, `0/11` providers enabled.
  - Infrastructure: all **`6` Docker services** healthy/up; Redis and Celery operational.
  - Main branch: untouched at **`50bcea1f9835241dc68892ef28e39f25b1f2af65`** (no merge performed).
- **Retained Deferred Findings**: `CE-05a`–`CE-05d`, `CE-06a`–`CE-06b`, `CD-05`, `CB-10`–`CB-12`, `CC-08`–`CC-09`, and **`R-19` (HIGH — production-readiness prerequisite)**.
