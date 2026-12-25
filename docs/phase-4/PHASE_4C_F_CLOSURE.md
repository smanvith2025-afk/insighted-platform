# InsightEd — Phase 4C-F Formal Acceptance & Closure Record

**Formal Verdict**: **PHASE 4C-F: ACCEPTED & CLOSED (`PASS`)** *(NOT production-ready while `R-19` remains **HIGH**; mandatory **Open-World Discovery** product requirement is **NOT YET IMPLEMENTED**)*  
**Closure Date**: `2026-12-25`  
**Branch**: `feat/phase-4-discovery-pricing`  
**Accepted Audited Commit**: `88697c45fd1cb089abfd09b928bfbf9a758f01e6` (`test(phase-4c-f): remediate independent audit findings CF-01 through CF-03`)  
**Prior Audited Commit**: `c3be3faba86c2277752fd440068dc514bc1cd6cf` (`CONDITIONAL PASS` — `CF-01`, `CF-02`, `CF-03` MEDIUM)  
**Initial Phase 4C-F Test Commits**: `2bb805c` (`backend/tests/test_phase4c_integration.py`) · `aebf662` (`backend/tests/test_phase4c_security_reliability.py`)  
**`main` Baseline**: `50bcea1f9835241dc68892ef28e39f25b1f2af65` *(untouched; no merge performed)*  
**Phase 4D Status**: **NOT STARTED**

---

## 1. Audit Verdict & Resolution Record

The independent read-only re-audit of exact HEAD `88697c45fd1cb089abfd09b928bfbf9a758f01e6` returned **`PASS`** with **`0` unresolved CRITICAL, HIGH, or MEDIUM findings** within Phase 4C-F scope. All three prior MEDIUM findings from commit `c3be3fa` are verified resolved:

| Finding ID | Prior Severity | Status | Verified Resolution (`88697c4`) |
|---|---|---|---|
| **`CF-01`** | MEDIUM | **RESOLVED** | Removed tautological monkeypatch on `notif_service.evaluate_all_due_price_alerts`; injected real SQLAlchemy `OperationalError` strictly at the DB execution boundary (`_RaisingSession.execute` via `notif_service.async_session_factory`). Independently verified propagation through `evaluate_due_price_alerts_batch()` (`execute_calls == 1`), `evaluate_all_due_price_alerts()`, and real Celery `evaluate_price_alerts.apply(..., throw=True)` retry (`countdown == 15.0`) and `MaxRetriesExceededError` exhaustion (`{"status": "failed", "error_type": "OperationalError"}`), with zero partial notification writes. |
| **`CF-02`** | MEDIUM | **RESOLVED** | Added full HTTP & PostgreSQL assertions in `test_workflow_e_watchlist_alerts_notifications_e2e`: (A) stale-FX USD offer (`var_ids[1]`, 73h) returns `best_offer_id=None`, `comparable_total_inr=None`, `base_known_cost_inr=None`, `target_delta_inr=None` and is excluded by `under_target_only=true`, while fresh-FX USD (`var_ids[2]`, 1h) returns `comparable_total_inr="840.00"` and `target_delta_inr="-660.00"`; (B) concurrent total 100-alert cap returns sorted HTTP `[201, 409]` with DB count `100`; (C) `drop_pct_threshold="15.00"` ignores `14%` (`860.00`, `triggered == 0`) and fires once on exact `15%` (`850.00`, `trigger_count == 1`, inbox `unread_count == 1`); (D) explicit Redis cursor wrap-around returns `wrapped is True`, `status == "completed"`, `scanned == 3`, `triggered == 3`, clears `cursor:price_alerts:after_id`, and suppresses duplicates (`triggered == 0`). |
| **`CF-03`** | MEDIUM | **RESOLVED** | Connected `MouserAdapter.search(mouser_mpn)` output (`RawProviderItem`, `₹920.00`) directly through `ingest_provider_item()` → exact canonical match (`SellerProductMapping` + `SourceProvenance`) → `normalize_and_upsert_offer()` → `GET /api/v1/variants/{var_id}/compare`, asserting the ingested offer appears in `active_new_offers` with `current_price_inr="920.00"`, `source_type="official_api"`, `seller.name="Mouser Electronics India"`, and `shipping_unknown=True`. Independently verified all 3 production callers of `ingest_provider_item()` in `pricing/service.py` enforce `is_enabled=True` for non-dry-run execution (zero production bypass). Verified expired (`400.00`, swept inactive/`unavailable`) and unexpired `anomaly_flagged` (`excluded_anomaly_offers`) offers are excluded independently. |

**Unresolved CRITICAL / HIGH / MEDIUM Findings (Phase 4C-F)**: **`0`**.  
**Container-to-Git Parity**: Exact SHA-256 match verified across host, `insighted-backend`, and `insighted-celery-worker` for both remediated test files.

---

## 2. Preserved Non-Blocking LOW Observations (Deferred Untouched)

None of the deferred LOW observations below were closed or modified during Phase 4C-F closure:

- **Phase 4C-F LOW Observations**:
  - **`CF-04` (LOW)**: Synthetic single-host benchmark scale & 100% `item_condition='new'` data skew (not representative of multi-node production traffic or capacity guarantees).
  - **`CF-05` (LOW)**: Single-process restart simulation scope in `test_phase4c_security_reliability.py`.
  - **`CF-06` (LOW)**: Minor pre-remediation documentation discrepancies in `PHASE_4C_F_ACCEPTANCE_REPORT.md` (reconciled in this closure commit; retained here for audit trail transparency).
  - **`CF-07` (LOW / informational)**: Defense-in-depth `if not dry_run and not provider.is_enabled` guard inside internal helper `ingest_provider_item()`. Currently all 3 production callers in `pricing/service.py` (`lines 610, 766, 807`) strictly enforce `is_enabled` upstream (no live bypass exists); guard recommended if additional callers are introduced later.
- **Prior Checkpoint Deferred LOW Observations (Retained Untouched)**:
  - **Phase 4C-E**: `CE-05a`, `CE-05b`, `CE-05c`, `CE-05d`, `CE-06a`, `CE-06b`.
  - **Phase 4C-D**: `CD-05`.
  - **Phase 4C-C**: `CC-08`, `CC-09`.
  - **Phase 4C-B**: `CB-10`, `CB-11` (pre-existing Starlette `HTTP_422_UNPROCESSABLE_ENTITY` deprecation warning at `pricing/router.py:356`), `CB-12`.

---

## 3. Open Production-Readiness Prerequisite — `R-19` (**HIGH**, Retained)

**`R-19` remains strictly `HIGH (UNRESOLVED)`.** InsightEd **must NOT be declared production-ready** or deployed to production until all four `R-19` controls are implemented and verified:

1. Redis Sentinel / managed HA topology for rate-limit state.
2. Automated alerting on `rate_limit_redis_unavailable`.
3. Bounded non-auth read fallback strategy during Redis outages.
4. Edge/WAF rate limiting in front of the FastAPI tier.

---

## 4. Verified Quality Gates, Infrastructure & Benchmark Snapshot

### 4.1 Automated Quality Gates (Executed Against `88697c4`)

| Gate | Result |
|---|---|
| `ruff check app tests` | **PASS** (`All checks passed!`, exit `0`) |
| `mypy app` (strict) | **PASS** (`Success: no issues found in 138 source files`, exit `0`) |
| `pytest -v` | **PASS** (`186 passed, 1 warning in 44.93s`, exit `0` — single pre-existing `CB-11` Starlette deprecation warning) |

### 4.2 Database, Provider & Runtime State (Verified Idle Post-Pytest)

| Component | Verified State |
|---|---|
| Alembic / Schema | `20261224_0006` · `58` application tables |
| Seed Catalogue | `168` demo products · `178` demo variants · `20` exact verified `model_number` values · `51` baseline `source_provenance` rows |
| Provider Configs | `11` seeded · **`0/11` enabled** (all disabled) |
| Transient Tables | `0` rows across `offers`, `price_history`, `offer_conflict_logs`, `student_watchlists`, `price_alerts`, `notifications`, `budgets`, `shopping_lists`, `users`, `sellers`, `seller_product_mappings`, `provider_sync_runs`, `fx_rate_snapshots`, `offer_confirmations` |
| Docker Compose | `6/6` services running (`backend`, `celery-worker`, `frontend`, `postgres`, `redis` healthy; `celery-beat` Up) |
| Celery / Redis | `celery@e5b718bd2ad9: OK pong` (`1` node online) · Redis `PING=True` · `0` `cache:*`, `lock:*`, `cursor:*`, `rl:*` keys |

### 4.3 Synthetic Performance Benchmark Snapshot (`insighted_perf_tmp`, Seed `42`, Dropped Post-Run)

> **Synthetic / Single-Host Limitation (`CF-04`)**: All measurements below were collected on a **single local 16 GB Docker Desktop workstation** (`1` active PostgreSQL connection, synthetic seed data, 100% `item_condition='new'`). They demonstrate query/index behavior and absence of N+1 regressions locally — they are **NOT** multi-node production throughput, latency SLA, or capacity guarantees.

- Dataset (`5.04s` seed): `200` products · `1,000` variants · `10,000` offers · `10,000` initial `price_history` rows (topped up to `50,100` for `EXPLAIN`) · `10,000` active `price_alerts` · `100` watchlist items · `200` notifications · `20` checklist items.
- Key timings: `product_search` p50 `13.81 ms` / p95 `32.43 ms` (`4` SQL) · `offer_ingestion_100` `1.077 s` (`92.8 offers/sec`) · `compare_cold_miss` p50 `4.96 ms` / p95 `25.17 ms` (`2` SQL) · `compare_warm_hit` p50 `1.48 ms` / p95 `1.83 ms` (`3.35x` speedup, `1` SQL) · `price_history_90d_10k` p50 `18.00 ms` / p95 `94.77 ms` (`3` SQL) · `shopping_planner` p50 `99.74 ms` / p95 `178.34 ms` (`4` SQL) · `watchlist_list_p1` p50 `73.26 ms` / p95 `146.00 ms` (`2` SQL) · `notifications_list_p1` p50 `2.97 ms` / p95 `5.50 ms` (`3` SQL) · `alert_sweep_10k` `11.494 s` (`870.0 alerts/sec`, `200` fired, `0` failed, `901` SQL).
- `EXPLAIN (ANALYZE, BUFFERS)` (`50,100` rows): `Planning Time: 0.209 ms`, `Execution Time: 0.437 ms`, `Buffers: shared hit=64`, `Bitmap Index Scan on ix_price_history_variant_observed` (zero Seq Scan; chosen over `ix_price_history_variant_cond_observed` due to 100% `item_condition='new'` synthetic skew).
- Container memory snapshot (`docker stats --no-stream`): `~526 MiB` total across all 6 containers on 16 GB host (`backend` `90.01 MiB`, `celery-worker` `197 MiB`, `celery-beat` `97.05 MiB`, `frontend` `48.35 MiB`, `postgres` `80.59 MiB`, `redis` `13.39 MiB`).

---

## 5. Mandatory Product Requirement — Open-World Discovery (**NOT YET IMPLEMENTED**)

> **Binding Requirement — NOT Satisfied by Phase 4C**:  
> InsightEd MUST support **both** in-catalogue discovery **and** **out-of-catalogue discovery** via authorized external sources (never restricting search strictly to pre-seeded database rows). This includes comprehensive Indian-market laptop coverage from entry-level through premium/enthusiast tiers (`₹2L+` without an artificial `₹2L` cap) and a measurable benchmark demonstrating reliable discovery of products deliberately absent from the initial catalogue.

**Current Phase 4C Reality (`88697c4`)**:
- **In-catalogue discovery**: Implemented via PostgreSQL full-text/trigram search (`GET /api/v1/products/search`) over `168` demo products (`178` variants).
- **Out-of-catalogue discovery**: **NOT YET IMPLEMENTED.** All `11` provider configs remain disabled (`0/11` enabled); Tier-2 affiliate (`amazon_creators`, `flipkart_affiliate`) and Tier-3 paid (`serpapi_shopping`, `keepa_amazon`) adapters remain explicit refusal stubs; no live/on-demand out-of-catalogue discovery trigger, dynamic candidate staging flow, or external fallback pipeline exists.
- **Indian laptop `₹2L+` coverage & out-of-catalogue recall benchmark**: **NOT YET IMPLEMENTED.**

**Required Governance Before Implementation**: A dedicated **Open-World Discovery Architecture & Planning** milestone MUST be explicitly authorized, reviewed, and approved before any out-of-catalogue discovery implementation begins.

---

## 6. Phase 4C Checkpoint Lineage

| Checkpoint | Accepted Audited HEAD | Independent Audit Verdict |
|---|---|---|
| `4C-A` — Offer Normalization, FX, Validation & Migrations `0005`–`0006` | `712da1da1ca23a4da83543f36d365a296197ad05` | **PASS** |
| `4C-B` — Deterministic 4-Winner Comparison & Redis Cache | `79e12e9c5e06f0a9819e8ea343a34db1d76e83f8` | **PASS** |
| `4C-C` — Append-Only Price History, Corrections & Trends | `db123e50341e71cce81beb3d5e5a95bbaf74b420` | **PASS** |
| `4C-D` — EMI Calculator & Semester Budget Planner | `393d4d2758cb0d48bcba931de2ffc5ca72074155` | **PASS** |
| `4C-E` — Watchlists, Price Alerts, Inbox & DPDP Hook | `cc281f192e205b80f769ef0660a27eb6a2722de8` | **PASS** |
| `4C-F` — E2E Integration, Security, Reliability & Benchmarks | `88697c45fd1cb089abfd09b928bfbf9a758f01e6` | **PASS (Closed)** |

*Related Report*: See [`PHASE_4C_F_ACCEPTANCE_REPORT.md`](PHASE_4C_F_ACCEPTANCE_REPORT.md) for the full reconciled test matrix and benchmark tables. Phase 4D has **NOT** started and `main` remains untouched at `50bcea1f9835241dc68892ef28e39f25b1f2af65`.
