# InsightEd — Phase 4C-F Integration, Security, Performance & Readiness Report

**Document Status**: **Implemented & Verified — Awaiting Independent Read-Only Acceptance Audit** *(NOT self-accepted; NOT production-ready while `R-19` remains **HIGH**)*  
**Date**: `2026-12-25`  
**Branch**: `feat/phase-4-discovery-pricing`  
**Main Baseline**: `50bcea1f9835241dc68892ef28e39f25b1f2af65` *(untouched; no merge performed)*  
**Phase 4C-E Formal Acceptance Commit**: `2a4ae34dfe4076210767a9e89ba0460cdb96e311` *(independent `PASS` audit @ `cc281f192e205b80f769ef0660a27eb6a2722de8`)*  
**Phase 4C-F Test Commits**: `2bb805c` (`test_phase4c_integration.py`) · `aebf662` (`test_phase4c_security_reliability.py`)  
**Zero Production Code Changes / Zero Migrations**: `58` application tables @ Alembic `20261224_0006`; `0/11` providers enabled.

---

## 1. End-to-End Integration Results (`backend/tests/test_phase4c_integration.py`, `7/7` PASS)

| Workflow | Scope Verified | Result |
|---|---|---|
| **A — Discovery & Identity** | Exact model-number match, ambiguous family quarantine, incompatible differentiators rejected, quarantined mapping blocked from offers, inactive & soft-deleted products blocked from offers/watchlists/alerts, idempotent replay, cross-variant isolation | **PASS** |
| **B — Ingestion to Comparison** | `0/11` DB providers disabled, `ProviderDisabledError` enforcement, mocked `MouserAdapter` + `SafeHttpClient` (`200`, malformed JSON, timeout, `429`), Redis RPM throttle & circuit breaker, fresh USD FX (`84.0000`), duplicate replay, out-of-order stale drop, `>45%` jump anomaly flag, `shipping_unknown=True`, `tax_status="excluded"`, stale EUR FX / unsupported JPY refused, `sweep_expired_offers_drain`, 4-winner `/compare` | **PASS** |
| **C — Price History & Corrections** | First observation, identical replay dedup, same-minute `A → B → A`, community vs official bucket isolation (`₹999` excluded from official summary), insufficient history (`<3` days), `>48h` `gap_after=True`, immutable `correction` & `retraction` lineage, cross-variant lineage rejected via `validate_lineage_chain` | **PASS** |
| **D — Comparison, Budget, EMI & Planner** | 4 winners (`cheapest`, `best_value` with dynamic renormalization & missing reliability never imputed as `0.50`, `most_reliable`, `within_budget`), budget allocation overflow `422`, reducing-balance EMI exact principal reconciliation (`closing_balance_inr == 0.00`), 4-bucket shopping planner (`items_priced`, `items_unpriced`, `items_unlinked_to_catalog`, `items_owned_excluded`) | **PASS** |
| **E — Watchlists, Alerts & Notifications** | Exact variant scoping, watchlist cap `100` (`409`), alert active cap `25` (`409`), total cap constant `100`, stale FX excluded, concurrent `SKIP LOCKED` triggers exactly `1` notification, strict lower-price novelty across sellers (`CE-02`), Redis outage cursor fallback, inbox pagination & `read-all` | **PASS** |
| **F — Ownership, IDOR & DPDP Erasure** | Invalid/missing JWT (`401`), cross-user IDOR (`404` on budget, watchlist, alert PATCH/DELETE), zero PII in notifications/audit logs, `erase_profile_dpdp()` clears all 5 personal tables (`student_watchlists`, `price_alerts`, `notifications`, `budgets`, `shopping_lists`) while preserving shared `product_variants` & `price_history` | **PASS** |

## 2. Cross-Module Financial Invariants (`test_cross_module_financial_invariants`, `11/11` PASS)

1. Exact-variant attachment enforced across discovery → pricing → history → alerts.
2. Quarantined/ambiguous identity never becomes authoritative `exact_match`.
3. `shipping_unknown=True` never yields confirmed `comparable_total_inr`.
4. `tax_status="excluded"` omitted from `winners.cheapest` and never treated as tax-inclusive.
5. Stale (`>72h`) or unsupported FX refused (`FxUnavailableError` / `OfferNormalizationError`).
6. `community_verified` retains explicit `price_state="community_verified"` / `source_type="community_verified"` label in `/compare` (per accepted `PHASE_4C_COMPARISON_ALGORITHM.md:37`) and is strictly excluded/isolated in `price_history` official stats, `planner`, and `price_alerts`.
7. Expired and `anomaly_flagged` offers excluded from normal winners and alert triggers.
8. Missing reliability evidence never imputed as `0.50` (`most_reliable == null`).
9. `price_history` retractions/corrections append immutable rows preserving originals.
10. Alerts at `₹1,000` produce `0` notifications against `community_verified` (`₹500`), `anomaly_flagged` (`₹100`), and `shipping_unknown` offers.
11. DPDP erasure leaves shared catalogue and `price_history` (`2` rows: original + retraction) intact.

## 3. Defensive Security & Failure-Recovery Results (`backend/tests/test_phase4c_security_reliability.py`, `4/4` PASS)

*Note: This is defensive integration regression testing on disposable local infrastructure — **not** a formal external penetration test.*

- **Security Controls**: DNS rebinding (`169.254.169.254`), HTTP `302` redirect SSRF (`127.0.0.1`), streaming `max_bytes=512` abort, CSV formula injection & bypasses (`=`, `<b>=`, `\x01+`, `\u200b=`, `\ufeff@`), nested secret key redaction (`sanitize_mapping`) + text secret scrubbing (`scrub_text_secrets`), JWT `401`, mass-assignment `user_id` `422`, IDOR `404`, admin-only conflict resolution (`403`/`200`), community-report SSRF refusal, `0/11` DB providers enabled & Tier-3 stub activation blocked, ORM SQLi resistance, fail-closed rate limit `503` + `Retry-After` (zero leaked secrets/DB URLs/emails), Celery invalid-UUID rejection.
- **12 Failure-Recovery Modes**: corrupt Redis compare cache → PG fallback `200`; stale cache dynamic `live → cached` downgrade; Redis outage graceful compare fallback vs fail-closed writes `503`; PostgreSQL `OperationalError` propagated (never swallowed); Celery `SoftTimeLimitExceeded` → `status="soft_timeout"`; savepoint isolation (`a1` fails, `a2` commits, `a1` recovers on next tick); idempotent duplicate sweep/alert delivery; persisted Redis cursor restart continuation; atomic DB transaction rollback; structured timeout/rate-limit/SSRF error classification.

## 4. Performance & Resource Measurements (`insighted_perf_tmp`, Seed `42`, Dropped Post-Run)

Dataset (`5.04s` seed time): `200` products · `1,000` variants · `10,000` offers · `10,000` initial `price_history` rows (topped up to `50,100` for `EXPLAIN`) · `10,000` active `price_alerts` · `100` watchlist items · `200` notifications · `20` checklist items.

| Benchmark | p50 | p95 / Total | Throughput / Speedup | SQL Queries |
|---|---:|---:|---:|---:|
| `product_search` | `13.81 ms` | `32.43 ms` | — | `4` |
| `offer_ingestion_100` | — | `1.077 s` total | `92.8 offers/sec` | `1,250` (`~12.5/offer`) |
| `compare_cold_miss` (10 offers) | `4.96 ms` | `25.17 ms` | — | `2` |
| `compare_warm_hit` (Redis) | `1.48 ms` | `1.83 ms` | **`3.35x` speedup** | `1` |
| `price_history_90d_10k` | `18.00 ms` | `94.77 ms` | — | `3` |
| `shopping_planner` (20 items) | `99.74 ms` | `178.34 ms` | — | `4` *(no N+1)* |
| `watchlist_list_p1` (100 items, p=20) | `73.26 ms` | `146.00 ms` | — | `2` *(no N+1)* |
| `notifications_list_p1` (200 rows, p=20) | `2.97 ms` | `5.50 ms` | — | `3` |
| `alert_sweep_10k` (`batch=200`, `50` batches) | — | `11.494 s` total | **`870.0 alerts/sec`** (`200` fired, `0` failed) | `901` *(no N+1)* |

- **`50,100`-row `EXPLAIN (ANALYZE, BUFFERS)`**: `Planning Time: 0.209 ms`, `Execution Time: 0.437 ms`, `Buffers: shared hit=64`, `Bitmap Index Scan on ix_price_history_variant_observed` (**zero Seq Scan**). *(Note: PostgreSQL chose `ix_price_history_variant_observed` over `ix_price_history_variant_cond_observed` because 100% of synthetic rows had `item_condition='new'`.)*
- **Active PG Connections**: `1`.
- **Container Memory Snapshot (`docker stats --no-stream`)**: `backend` `90.01 MiB / 768 MiB` · `celery-worker` `197 MiB / 512 MiB` · `celery-beat` `97.05 MiB / 256 MiB` · `frontend` `48.35 MiB / 768 MiB` · `postgres` `80.59 MiB / 512 MiB` · `redis` `13.39 MiB / 256 MiB` (`~526 MiB` total on 16 GB workstation).
- **Disposable DB Cleanup**: `insighted_perf_tmp` confirmed dropped (`insighted_perf_tmp_exists=False`); Redis `cache:*`, `lock:*`, `cursor:*` all `0`.

## 5. Deferred Findings & Production-Readiness Prerequisite

- **Retained Deferred Non-Blocking LOWs** *(untouched)*: `CE-05a`–`CE-05d`, `CE-06a`–`CE-06b`, `CD-05`, `CB-10`–`CB-12`, `CC-08`–`CC-09`.
- **Production-Readiness Blocker — `R-19` Remains `HIGH`**: Production deployment MUST NOT be approved until: (1) Redis Sentinel / managed HA is provisioned, (2) automated alerting on `rate_limit_redis_unavailable` is active, (3) bounded non-auth read fallback is configured, and (4) edge/WAF rate limiting is in place.

## 6. Recommendation

Phase 4C-F is ready for a **fresh independent read-only acceptance audit** before any formal closure, Phase 4D frontend work, or merge to `main`.
