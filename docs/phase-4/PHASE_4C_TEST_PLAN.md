# InsightEd — Phase 4C Test Plan

**Document Status**: Accepted & Closed (`88697c4`, PASS; `186` tests passed across Phases 2–4C-F)  
**Date**: `2026-12-25`  
**Constraint**: 100% offline deterministic execution (zero live provider calls, zero enabled providers).

---

## 1. Checkpoint Test Matrix (`T4C-*`)

| Test ID | Checkpoint | Scope & Exact Assertion |
|---|---|---|
| `T4C-01` | `4C-A` | Disposable-DB Alembic round-trip `20261224_0004 → 20261224_0005 → 20261224_0004 → 20261224_0005`; exact table counts `56 → 57 → 56 → 57`; zero data loss on 168 products / 178 variants / 20 model numbers. |
| `T4C-02` | `4C-A` | DB `CHECK` & `UNIQUE` enforcement: `fx_rate_snapshots.rate > 0`, `expires_at >= observed_at`, `sellers.reliability_score` requires `reliability_evidence_basis`, `offers.tax_status` enum, `uq_offers_unique_url_cond` permits `new` + `used` at same URL, `price_alerts` requires threshold & cooldown `6..168`. |
| `T4C-03` | `4C-A` | Decimal TAC & discount math: `mrp > current_price` computes exact amount/% (`ROUND_HALF_UP`); `mrp <= current_price` emits `null`; unverified coupons excluded; `shipping_charge=NULL` keeps `shipping_unknown=true` and `comparable_total_inr=None`; `tax_status="unknown"` never defaults to `included`. |
| `T4C-04` | `4C-A` | FX conversion: valid verified USD snapshot converts accurately with full provenance + disclaimer; snapshot `> 72h` old or expired refuses silent conversion (`fx_unavailable=true`). |
| `T4C-05` | `4C-A` | Exact variant gate: `probable_match`, `quarantined`, `insufficient_evidence`, and `rejected` mappings cannot create `offers` or `price_history` rows. |
| `T4C-06` | `4C-A` | Clock-mocked freshness boundaries: `14m59s` → `live/live_lt_15m`, `15m01s` → `cached/recent_24h`, `24h01m` → `cached/aging_7d`, `7d01m` → `cached/stale_gt_7d`, past `expires_at` / `out_of_stock` → `unavailable`; `live_ttl_minutes=0` always `cached`. |
| `T4C-07` | `4C-A` | Conflicts & anomalies: `> 5%` cross-source price disagreement, `stock_disagreement`, and `> 45%` 1-day jump log `offer_conflict_logs` and set `anomaly_flagged=true`. |
| `T4C-08` | `4C-A` | `POST /offers/community-report`: unverified student `403`, unauth `401`, private URL `400`, verified student `201` (`community_verified`, never overwrites API offer, zero outbound HTTP); `10/day` rate limit enforced. |
| `T4C-09` | `4C-A` | `POST /admin/data-quality/conflicts/{id}/resolve`: student/college_admin `403`; concurrent resolve returns strictly `[200, 409]`; writes `audit_logs`. |
| `T4C-10` | `4C-A` | `sweep_expired_offers` marks expired offers `is_active=false, price_state='unavailable'`, invalidates compare cache, idempotent on re-run. |
| `T4C-11` | `4C-B` | Dynamic weight renormalization: unrated seller excludes `seller_reliability` & `return_policy` (NO `0.50` imputation), outputs `evidence_coverage_pct=65` and `missing_criteria`. |
| `T4C-12` | `4C-B` | 4-winner eligibility: `most_reliable` returns `null` (`insufficient_reliability_evidence`) when no seller has basis + score `>= 0.600`; `cheapest` returns `null` (`no_confirmed_shipping_offers`) + populates `lowest_base_price_unconfirmed_shipping` when all lack shipping. |
| `T4C-13` | `4C-B` | Condition & anomaly segregation: `refurbished`/`used` stay in `refurbished_and_used[]`; `stale_gt_7d` & `anomaly_flagged` excluded from default winners. |
| `T4C-14` | `4C-B` | `within_budget` excludes `shipping_unknown=true` by default; `allow_unconfirmed_shipping=true` includes with explicit flag. All 5 tie-breaker levels verified deterministically. |
| `T4C-15` | `4C-B` | Redis compare cache: hit/miss, invalidation on offer upsert, dynamic `live → cached` downgrade even on cache hit, graceful DB fallback on simulated Redis outage. |
| `T4C-16` | `4C-C` | Append-only `price_history`: duplicate insert blocked by `observation_dedup_hash`; cached read writes `0` rows; unchanged `>= 6h` heartbeat writes `1` row. |
| `T4C-17` | `4C-C` | Immutable `correction` & `retraction` via `supersedes_history_id`: original row untouched; retracted/superseded rows excluded from summary stats & trend. |
| `T4C-18` | `4C-C` | Gaps, trends & series isolation: `> 48h` sets `gap_after=true`; `< 3` distinct days or `< 7d` span yields `has_sufficient_data=false, trend_direction=null`; `community_verified` excluded from official summary; `600`-point dataset downsamples via daily min/max. |
| `T4C-19` | `4C-D` | EMI calculator: `zero_interest` (with & without processing fee + 18% GST), `12%` & `24%` reducing balance within `±₹0.01`, `down_payment_inr`, `sum(principal_m) == financed_principal_inr`, `down_payment >= item_price` → `422`, disclaimer present. |
| `T4C-20` | `4C-D` | Semester Shopping Planner: mixed `owned`/`purchased`, linked priced, linked unpriced, and unlinked (`product_id=NULL`) items partitioned cleanly; unpriced/unlinked NEVER counted as `₹0`; warnings emitted. |
| `T4C-21` | `4C-E` | Watchlist & alert CRUD: caps (`100` / `25`), duplicate `409`, owner-only IDOR returns `404`, `drop_pct_threshold` without baseline returns `400`, `channel_email` defaults `false`. |
| `T4C-22` | `4C-E` | `evaluate_price_alerts`: fires on eligible `live` & `cached + recent_24h`; suppresses `community_verified`, `aging_7d`, `stale_gt_7d`, `anomaly_flagged`, `unavailable`, wrong condition; enforces `cooldown_hours` & unchanged-price dedup; concurrent `SKIP LOCKED` produces **1** notification. |
| `T4C-23` | `4C-E` | DPDP erasure (`erase_profile_dpdp`): deletes user's rows in `student_watchlists`, `price_alerts`, `notifications`, `budgets`, `shopping_lists` while leaving shared `offers`, `price_history`, `product_variants`, `source_provenance` intact. |
| `T4C-24` | `4C-F` | End-to-end Workflows A–F + 11 cross-module financial invariants (`test_phase4c_integration.py`) + defensive security & 12 failure-recovery modes (`test_phase4c_security_reliability.py`) — including `CF-01`–`CF-03` resolutions at `88697c4` (real PG `OperationalError` + Celery retry/exhaustion, Workflow E stale-FX/cap/drop-%/wrap-around assertions, continuous `MouserAdapter` ingestion pipeline & independent expired/anomaly exclusions) + `EXPLAIN (ANALYZE, BUFFERS)` on `50,100` synthetic `price_history` rows in disposable DB `insighted_perf_tmp` (`0.437 ms`, `Bitmap Index Scan on ix_price_history_variant_observed`, zero Seq Scan; synthetic single-host caveat `CF-04`, single-process restart caveat `CF-05`) + `R-19` retained **HIGH** + full `ruff` / `mypy --strict` / `pytest` (`186 passed`). |

---

## 2. Quality Gates Required Per Checkpoint

- `ruff check --no-cache app tests` → `All checks passed!`
- `mypy --cache-dir=/tmp/mypy_cache app` → `Success: no issues found`
- `pytest -v` → `0` failures, `0` skipped regressions (all prior Phase 2/3/4A/4B `96` tests remain green)
- Post-test database invariants check confirming `0` leaked test rows and `0/11` enabled providers.
