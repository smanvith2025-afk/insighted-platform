# InsightEd — Phase 4C Price History & Trend Intelligence

**Document Status**: Planning Only — Zero Code Implemented  
**Date**: `2026-12-24`

---

## 1. Immutable Append-Only Ledger Principles

1. **Zero synthetic backfill**: A variant with `0` observations returns `series: []`, `has_sufficient_data: false`. A variant with `1` observation displays that exact point — **never** a fabricated flat 30-day line.
2. **Append-only**: Rows in `price_history` are **never** mutated (`UPDATE`) or erased (`DELETE`) by application code. Corrections and retractions append new rows referencing `supersedes_history_id`.
3. **Cached reads never duplicate history**: Serving a cached offer from Redis or PostgreSQL to students never creates a `price_history` row. Only a genuinely new observation from an authorized provider or verified community report enters the ledger.
4. **Series segregation**: Historical charts and summary statistics filter strictly by `item_condition` (default `new`) and allow isolating `source_type` / `seller_id`. `community_verified` observations are **never** mixed into official API `min`/`max`/`median` calculations unless the caller explicitly requests `source_type=community_verified`.

---

## 2. Observation Recording Policy

`history.py` appends a new `record_kind="observation"` row if **any** of the following holds compared to the latest non-retracted observation for `(variant_id, seller_id, item_condition)`:
1. No prior observation exists.
2. `amount` (INR), `native_amount`, `shipping_charge`, `other_charges`, `mrp`, `tax_status`, or `availability` changed.
3. `observed_at - last_observed_at >= 6 hours` (heartbeat confirming a genuinely re-fetched observation remained unchanged).

### Database-Enforced Deduplication
```text
observed_minute = observed_at.astimezone(UTC).strftime("%Y-%m-%dT%H:%M")
observation_dedup_hash = SHA-256(
    f"{variant_id}|{seller_id}|{provenance_id}|{amount}|{shipping_charge}|"
    f"{availability}|{item_condition}|{tax_status}|{observed_minute}"
)
```
Inserted using PostgreSQL `ON CONFLICT (variant_id, seller_id, observation_dedup_hash) DO NOTHING`, guaranteeing idempotent Celery retries and preventing concurrent duplicate observations.

---

## 3. Corrections & Retractions (Immutable Audit Lineage)

- **`record_kind = "correction"`**: Appends a corrected row pointing `supersedes_history_id` to the erroneous original `price_history.id` (requires `platform_admin` + `audit_logs` entry). Effective series queries exclude superseded rows while preserving the full raw chain in audit views.
- **`record_kind = "retraction"`**: Appends a marker row pointing `supersedes_history_id` to a bad/fraudulent observation (e.g., confirmed spoofed community report or scraper glitch). Retracted observations are excluded from min/max/median/trend calculations.

---

## 4. Honest Gaps, Trend Thresholds & Downsampling

| Rule | Exact Threshold / Formula | Behavior When Unmet |
|---|---|---|
| **Gap marker (`gap_after`)** | `next.observed_at - cur.observed_at > 48 hours` | Sets `gap_after: true` on `cur` and returns `gap_notice` (charts must break lines rather than interpolate fake continuity) |
| **Minimum data for trend** | `distinct_days >= 3` **AND** `(last_observed_at - first_observed_at) >= 7 days` | `has_sufficient_data = false`, `trend_direction = null`, `price_percentile = null` |
| **Trend direction** | Compare median of first third vs last third of window: `delta < -3%` → `"falling"`, `delta > +3%` → `"rising"`, else `"stable"` | Only emitted when `has_sufficient_data == true` |
| **Price percentile** | `round(count(obs <= latest) / total_obs * 100, 0)` | Only emitted when `has_sufficient_data == true` |
| **Summary stats** | `observation_count`, `distinct_days`, `first_observed_at`, `last_observed_at`, `min_observed_inr`, `max_observed_inr`, `median_observed_inr` | Computed with exact `Decimal` over non-superseded, non-retracted points in selected window/condition |
| **Downsampling (`> 500` pts)** | Daily `(min, max)` preservation buckets (never smooth away genuine spikes/dips) | Sets `downsampled: true` in response |
