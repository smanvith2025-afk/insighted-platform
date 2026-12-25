# InsightEd — Phase 4C Security, Privacy & Reliability Review

**Document Status**: Verified via Defensive Integration Tests (4C-F Awaiting Independent Read-Only Audit) — **`R-19` Remains HIGH**  
**Date**: `2026-12-25`

---

## 1. Authentication, Authorization & IDOR Controls

| Endpoint Group | Auth Requirement | Authorization Rule | Rate Limit (Outage Policy) |
|---|---|---|---|
| `GET /variants/{id}/offers`, `/compare`, `/price-history` | Optional (public read) | Public non-PII catalog/offer data only | `40–60/min` IP (dev fail-open / prod fail-closed) |
| `GET /budget/emi-calculate` | Public | Stateless math only | `60/min` IP |
| `POST /offers/community-report` | `Bearer JWT` | **`user.verification_status == 'verified'`** (`403` otherwise) | `5/min` + `10/day` user (**fail-closed `503`**) |
| `/watchlist*`, `/price-alerts*`, `/notifications*`, `/budget/semester*`, `/budget/shopping-plan` | `Bearer JWT` | **Owner-only** (`user_id == current_user.id`; foreign ID returns **`404`**, never `403` enumeration) | `60 read / 30 write/min` user (**fail-closed on writes**) |
| `POST /admin/data-quality/conflicts/{id}/resolve`, `/admin/pricing/fx-rates` | `Bearer JWT` | **`platform_admin`** only (`403` for student & `college_admin`) | `20–30/min` (**fail-closed `503`**) |

*(Note: Matches live `app/core/security.py` `Authorization: Bearer <JWT>` pattern — does NOT rely on non-`/auth` cookie CSRF.)*

---

## 2. Threat Model & Mitigations

1. **Community Report SSRF & Spam**: `POST /offers/community-report` **never fetches** the submitted `seller_url`. URL passes `safe_external_https_url()` (HTTPS only, no credentials, no private/loopback/metadata IP). Rate-limited `10/day`, segregated as `community_verified`, anomaly-flagged if `> 45%` off official prices, and strictly barred from firing price alerts.
2. **Numeric & Financial Manipulation**: Negative prices, shipping, fees, down payment `>= item_price_inr`, out-of-range rates/tenures, and invalid ISO currencies are rejected with Pydantic v2 `422` (`extra="forbid"`). Zero floating-point math prevents IEEE 754 precision attacks.
3. **Malformed Provider Data**: Offers missing valid `Decimal` amounts, currency, or `exact_match` mapping are rejected before hitting `offers` or `price_history`; `offer_conflict_logs` retains disagreements without corrupting prior state.
4. **Concurrency & Double-Processing**:
   - `offers` upserts use `SELECT ... FOR UPDATE`.
   - `price_history` deduplicates via DB unique index `(variant_id, seller_id, observation_dedup_hash)`.
   - `evaluate_price_alerts` uses `SELECT ... FOR UPDATE SKIP LOCKED`.
   - Conflict resolution uses `SELECT ... FOR UPDATE` (`409` on already resolved).
5. **Privilege Escalation / Mass Assignment**: Pydantic `extra="forbid"` rejects client-supplied `reliability_score`, `price_state`, `anomaly_flagged`, `user_id`, `trigger_count`, or `is_verified`.

---

## 3. Redis Outage & Failure Recovery Matrix (`R-19` Retained **HIGH**)

| Failure Mode | Immediate Behavior | Recovery Procedure |
|---|---|---|
| **Redis down during public `compare`/`offers`/`fx` read** | Compare/FX cache gracefully bypasses to PostgreSQL read-through (`pricing_cache_unavailable` warning log); rate limiter follows `R-19` (`503` in staging/prod). | Restore Redis HA node; caches repopulate lazily with TTL. |
| **Redis down during writes / admin / community report** | **Fail-closed HTTP `503`** (`Retry-After: 30`) via `enforce_rate_limit(..., fail_closed_on_outage=True)`. | Restore Redis; clients retry safely. |
| **Stale compare cache after offer update** | Offer write commits first, then deletes `cache:compare:{variant_id}:*`; dynamic `last_verified_at` check still downgrades expired `live` → `cached` even on cache hit. | `sweep_expired_offers` also invalidates affected keys every 15m. |
| **Celery broker outage** | Beat skips tick cleanly; `evaluate_price_alerts` catches up on next 30m tick (idempotent via cooldown + dedup). | Restore Redis broker; verify worker `active_queues`. |

**`R-19` Operational Status**: **REMAINS HIGH** until production deploys: (1) Redis Sentinel / managed HA, (2) automated alerting on `rate_limit_redis_unavailable`, (3) bounded in-process fallback for non-auth reads, and (4) edge/WAF rate limiting.

---

## 4. DPDP Act 2023 Right-to-Erasure Compliance

Because `auth_profiles/service.py:erase_profile_dpdp()` anonymizes `users` **in-place** (does NOT `DELETE FROM users`), PostgreSQL `ON DELETE CASCADE` will **not** fire. Checkpoint `4C-E` MUST add explicit deletions inside `erase_profile_dpdp()`:
- `DELETE FROM student_watchlists WHERE user_id = :uid`
- `DELETE FROM price_alerts WHERE user_id = :uid`
- `DELETE FROM notifications WHERE user_id = :uid`
- `DELETE FROM shopping_lists WHERE user_id = :uid` *(cascades `shopping_list_items`)*
- `DELETE FROM budgets WHERE user_id = :uid`
- **Preserved intact**: `products`, `product_variants`, `offers`, `price_history`, `source_provenance`, `offer_conflict_logs` (shared non-PII catalog & market evidence).

---

## 5. Audit Logging Matrix (`audit_logs`, Zero Secrets/PII)

| Action | Trigger | Recorded Metadata |
|---|---|---|
| `pricing.fx_rate_recorded` | `POST /admin/pricing/fx-rates` | `base_currency`, `quote_currency`, `rate`, `source_name`, `observed_at` |
| `pricing.conflict_resolved` | `POST /admin/data-quality/conflicts/{id}/resolve` | `conflict_id`, `conflict_type`, `resolved_status`, `clear_offer_anomaly` |
| `pricing.community_report_created` | `POST /offers/community-report` | `variant_id`, `offer_id`, `anomaly_flagged` (no email/IP plaintext) |
| `dpdp.pricing_personal_purged` | Inside `erase_profile_dpdp()` | Row counts purged per table (no user text/notes) |
