# InsightEd — Phase 4C Price History & Trend Intelligence

**Document Status**: Formally Accepted (`PASS`) — Accepted at commit `db123e50341e71cce81beb3d5e5a95bbaf74b420`  
**Date**: `2026-12-25`  
**Acceptance Summary**: **PHASE 4C-C: ACCEPTED** · `CC-01`–`CC-07` **RESOLVED** · `0` CRITICAL/HIGH/MEDIUM · Deferred LOW: `CC-08` (direct non-root out-of-order replay, unreachable via `normalize_and_upsert_offer`), `CC-09` (nullable `fx_observed_at` on manual INR→non-INR correction), plus prior `CB-10`–`CB-12` · `R-19` remains **HIGH** · `153 passed`, Ruff & strict mypy clean, `58` tables @ `20261224_0006`, all `6` Docker services healthy, `0/11` providers enabled, `main` @ `50bcea1`.  
**Implementation**: `backend/app/modules/pricing/{history,normalizer,repository,schemas,service,router}.py`  
**Database Migration**: Reuses `price_history` @ `20261224_0006` (`58` application tables; zero new migrations)

---

## 1. Immutable Append-Only Ledger Principles

1. **Zero synthetic backfill**: A variant with `0` observations returns `series: []`, `has_sufficient_data: false`. A variant with `1` observation displays that exact point — **never** a fabricated flat 30-day line.
2. **Append-only**: Rows in `price_history` are **never** mutated (`UPDATE`) or erased (`DELETE`) by application code. Corrections and retractions append new rows referencing `supersedes_history_id`.
3. **Cached reads never duplicate history**: Serving a cached offer from Redis or PostgreSQL to students never creates a `price_history` row. Only a genuinely new observation from an authorized provider or verified community report enters the ledger.
4. **Source-bucket isolation (write & read)**: Heartbeat lookup and advisory locks (`price_history_obs`) are partitioned by authoritative provenance bucket (`community_verified` vs. official `!= 'community_verified'`), ensuring community reports never suppress official observations and vice versa. Historical charts and summary statistics filter strictly by `item_condition` (default `new`) and allow isolating `source_type` / `seller_id`. `community_verified` observations are **never** mixed into official API `min`/`max`/`median`/`trend`/`percentile` calculations unless the caller explicitly requests `source_type=community_verified`.

---

## 2. Observation Recording Policy

`history.py` appends a new `record_kind="observation"` row if **any** of the following holds compared to the latest non-superseded, non-retracted observation for `(variant_id, seller_id, item_condition, source_bucket)`:
1. No prior observation exists in that source bucket.
2. Any of the **9 tracked fields** changed: `amount` (INR), `native_amount`, `native_currency`, `fx_rate_to_inr`, `shipping_charge`, `other_charges`, `mrp`, `tax_status`, or `availability`.
3. `observed_at - last_observed_at >= 6 hours` (heartbeat confirming a genuinely re-fetched observation remained unchanged).

Anomalous, expired, and `unavailable` offers are skipped.

### Database-Enforced Deduplication (`CC-02`)
```text
observed_minute = observed_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M")
prior_tag       = str(last.id) if (last is not None and observed_at >= last.observed_at) else "NONE"
observation_dedup_hash = SHA-256(
    f"{variant_id}|{seller_id}|{provenance_id}|{amount_q}|{native_amt_str}|"
    f"{native_ccy_str}|{fx_rate_str}|{ship_str}|{other_q}|{mrp_str}|"
    f"{availability}|{item_condition}|{tax_status}|{observed_minute}|{prior_tag}"
)
```
- Monetary fields are quantized via `ROUND_HALF_UP` (`quantize_inr` / `quantize_rate`); currency codes are uppercased ISO 4217; nullable fields serialize as `"NULL"`.
- Corrections and retractions prefix `f"{record_kind}|{supersedes_history_id}|"` before the base payload.
- **Same-minute `A → B → A` vs. out-of-order retry**: Forward transitions include `prior_history_id = last.id`, so a legitimate same-minute revert `A → B → A` is recorded as a distinct point rather than silently dropped. Out-of-order retries (`observed_at < last.observed_at`) use `"NONE"` and remain deduplicated by PostgreSQL `ON CONFLICT (variant_id, seller_id, observation_dedup_hash) WHERE observation_dedup_hash IS NOT NULL DO NOTHING`.

---

## 3. Corrections & Retractions (Immutable Audit Lineage)

- **`record_kind = "correction"`**: Appends a corrected row pointing `supersedes_history_id` to the erroneous original `price_history.id` (requires `platform_admin` + `AuditLog` entry). Effective series queries exclude superseded rows while preserving the full raw chain in audit views.
  - **FX coherence (`CC-03`)**: Switching to `native_currency="INR"` clears `fx_rate_to_inr`/`fx_observed_at` and enforces `native_amount == amount_inr` (defaulting `native_amount = amount_inr` when omitted); `clear_fx=true` clears all 4 FX fields. Updating `amount_inr` or `native_currency` on a non-INR observation requires explicit coherent `native_amount`/`fx_rate_to_inr` satisfying `quantize_inr(native_amount * fx_rate_to_inr) == amount_inr`.
  - **Provenance fallback (`CC-05`)**: Uses valid schema literal `"admin_curated"` (matching `ck_source_provenance_valid_source_type`).
- **`record_kind = "retraction"`**: Appends a terminal marker row pointing `supersedes_history_id` to a bad/fraudulent observation. Retracted observations are excluded from min/max/median/trend calculations. Correcting or retracting a retraction is rejected (`400`).
- **Lineage invariants (`CC-06`)**: `validate_lineage_chain()` enforces acyclicity, bounded depth (`MAX_LINEAGE_DEPTH = 64`), and identical `(variant_id, seller_id, item_condition)` across every ancestor.
  - **Schema decision**: No new migration was added for a partial unique index on `supersedes_history_id` because target-row `FOR UPDATE` locking plus the `price_history_lineage` advisory lock already serialize all application mutations (`[201, 409]` verified under concurrency) and `price_history` is never written outside `history.py`. A DB-level partial unique index may be considered during a future scheduled schema migration if out-of-band writers are ever introduced.

---

## 4. Honest Gaps, Date-Range Anchoring, Trend Thresholds & Downsampling

| Rule | Exact Threshold / Formula | Behavior When Unmet |
|---|---|---|
| **Date-range anchoring (`CC-04`)** | If `start_date` is omitted and `range != "all"`, compute `start_date = (end_date or now) - range_days` before checking `start_date <= end_date` | Inverted explicit or resolved window returns HTTP `400` |
| **Gap marker (`gap_after`)** | `next.observed_at - cur.observed_at > 48 hours` | Sets `gap_after: true` on `cur` and returns `gap_notice` (charts must break lines rather than interpolate fake continuity) |
| **Minimum data for trend** | `distinct_days >= 3` **AND** `(last_observed_at - first_observed_at) >= 7 days` | `has_sufficient_data = false`, `trend_direction = null`, `price_percentile = null` |
| **Trend direction** | Compare median of first third vs last third of window: `delta < -3%` → `"falling"`, `delta > +3%` → `"rising"`, else `"stable"` | Only emitted when `has_sufficient_data == true` |
| **Price percentile** | `round(count(obs <= latest) / total_obs * 100, 0)` | Only emitted when `has_sufficient_data == true` |
| **Summary stats** | `observation_count`, `distinct_days`, `first_observed_at`, `last_observed_at`, `min_observed_inr`, `max_observed_inr`, `median_observed_inr` | Computed with exact `Decimal` over non-superseded, non-retracted points in selected window/condition |
| **Downsampling (`> 500` pts, `CC-07`)** | Daily `(min, max)` preservation buckets using symmetric deterministic tie-breaks: min by `(amount_inr, observed_at, str(id))`, max by `(-amount_inr, observed_at, str(id))` | Sets `downsampled: true` in response; disabled when `include_superseded=true` |
