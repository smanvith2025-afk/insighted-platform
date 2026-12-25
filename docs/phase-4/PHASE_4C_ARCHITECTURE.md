# InsightEd — Phase 4C Architecture

**Document Status**: Implemented & Verified (Phase 4C-A–E Accepted; 4C-F Awaiting Independent Read-Only Audit)  
**Date**: `2026-12-25`  
**Style**: Modular monolith (strict logical module boundaries; zero new microservices or Docker containers)

---

## 1. Modular Monolith Component Boundaries

```mermaid
flowchart TB
    API["FastAPI /api/v1 (Bearer JWT + Rate Limit)"]
    S1["S1: auth_profiles\n(JWT, Verified Status,\nDPDP Erasure Hook)"]
    S2["S2: academic\n(Checklist, Academic Resources)"]
    S3["S3: discovery\n(Exact Variants, Identity,\nQuarantine, Conflict Resolve)"]
    S4["S4: pricing\n(normalizer, fx, comparison,\nhistory, offers, sweep)"]
    S6["S6: specifications\n(source_provenance)"]
    S10["S10: budget\n(emi, planner, watchlist)"]
    S12["S12: notifications\n(price_alerts, inbox,\nevaluate_price_alerts)"]
    S13["S13: analytics_explainability\n(audit_logs)"]
    PG[("PostgreSQL 16\n(58 tables @ 0006)")]
    RD[("Redis 7\n(Compare Cache, Rate Limit,\nCelery Broker, Locks)")]
    CW["Celery Worker & Beat\n(pricing_sync + celery queues)"]

    API --> S1 & S3 & S4 & S10 & S12
    S4 --> S3 & S6 & S13
    S10 --> S2 & S4
    S12 --> S4 & S10 & S1
    S1 --> S10 & S12
    S4 & S10 & S12 --> PG
    S4 --> RD
    CW --> S4 & S12
    CW --> PG & RD
```

**Boundary Rules:**
- `S4 (pricing)` is the sole writer of `offers`, `price_history`, `fx_rate_snapshots`, and `offer_conflict_logs`.
- `S10 (budget)` reads `S2` checklists and `S4` active TAC summaries through service functions (never mutates `offers` or `price_history`).
- `S12 (notifications)` reads `S4` eligible offers via service boundary; never calls external provider APIs directly.
- `S1 (auth_profiles)` explicitly deletes user-owned rows from `S10`/`S12` tables during `erase_profile_dpdp()`.

---

## 2. End-to-End Sequence — Normalization, History, Comparison & Alerting

```mermaid
sequenceDiagram
    participant Src as "Authorized Ingestion / Community Report"
    participant S3 as "S3 Identity Gate"
    participant Norm as "S4 Normalizer + FX"
    participant PG as "PostgreSQL 16"
    participant RD as "Redis 7"
    participant Beat as "Celery Beat (30m)"
    participant S12 as "S12 Alert Evaluator"

    Src->>S3: Check seller_product_mappings
    alt Not exact_match
        S3-->>Src: Reject / Quarantine (never write offer)
    else exact_match + canonical_variant_id
        S3->>Norm: Normalize price, FX, tax_status, shipping, condition
        Norm->>PG: SELECT ... FOR UPDATE on offers row
        Norm->>PG: Detect >5% conflict or >45% jump -> offer_conflict_logs
        Norm->>PG: Upsert offers
        Norm->>PG: Append price_history (ON CONFLICT dedup hash DO NOTHING)
        Norm->>RD: DEL cache:compare:{variant_id}:*
    end

    Beat->>S12: evaluate_price_alerts()
    S12->>PG: SELECT active alerts FOR UPDATE SKIP LOCKED
    S12->>PG: Match eligible live/recent_24h non-anomaly offers
    S12->>PG: Insert notifications + update alert last_triggered_*
```

---

## 3. Transaction Boundaries & Concurrency Protections

| Operation | Transaction / Locking Strategy | Failure Behavior |
|---|---|---|
| **Offer Upsert + Conflict + History** | Single DB transaction; lock existing `offers` row (`SELECT ... FOR UPDATE`) before computing `> 45%` jump delta and appending `price_history` with `ON CONFLICT (variant_id, seller_id, observation_dedup_hash) DO NOTHING`. | Full rollback on error; compare cache NOT invalidated on failed tx. |
| **`sweep_expired_offers`** | Batched `UPDATE` (`LIMIT 500` per batch) setting `is_active=false, freshness_tier='unavailable', price_state='unavailable'` where `expires_at < now()`, returning affected `variant_id`s to invalidate Redis cache keys. | Safe idempotent re-run every 15m; zero lock contention on reads. |
| **`evaluate_price_alerts`** | Batch of `200` alerts using `SELECT ... FOR UPDATE SKIP LOCKED` so concurrent Celery workers never double-fire the same alert; `last_triggered_*` and `notifications` row committed in the same transaction. | Rollback prevents orphan notification; retried on next 30m tick. |
| **Conflict Resolution (`POST .../resolve`)** | `SELECT ... FOR UPDATE` on `offer_conflict_logs` row; reject `409 Conflict` if already `confirmed`/`dismissed`; write `audit_logs` in same transaction. | Prevents double-resolution races. |
| **Community Report Submit** | Rate-limited in Redis (`10/day`, `5/min`, fail-closed) + single DB transaction writing `source_provenance` (`community_verified`) + `offers` + optional `price_history` + `offer_conflict_logs`. | Atomic rollback; never calls outbound HTTP. |

---

## 4. Layered Redis Caching Strategy

| Key Pattern | TTL | Invalidation | Redis Outage Behavior |
|---|---|---|---|
| `cache:compare:{variant_id}:{params_hash}` | `60s` if any offer `live_lt_15m`; `300s` otherwise | Deleted on offer upsert, conflict resolution, or `sweep_expired_offers` affecting `variant_id` | Graceful read-through to PostgreSQL (warn log `pricing_cache_unavailable`) |
| `cache:offers:{variant_id}:{filter_hash}` | `60s` | Same as compare | Graceful read-through to PostgreSQL |
| `cache:fx:{base_currency}:INR` | `300s` | Deleted on `POST /admin/pricing/fx-rates` | Graceful read-through to PostgreSQL |
| `rl:{scope}:{hashed_id}` | Window + `5s` | Sliding-window sorted set | Existing `R-19` policy: fail-closed (`503`) for writes/admin/staging/prod |

*Stampede Protection*: Short per-key `SET lock:compare:{variant_id} 1 NX EX 3` coalesces concurrent cold-cache misses while returning DB fallback if lock wait expires. Dynamic `freshness_tier` and `price_state` are **recomputed from `last_verified_at` vs `now()`** even on cache hits so a cached response can never lie about a price crossing the 15-minute `live` boundary!

---

## 5. Celery Queue Routing & Beat Schedule

| Task Name | Queue | Schedule | External API Calls | Retry Policy |
|---|---|---|---|---|
| `app.modules.pricing.tasks.sweep_expired_offers` | `pricing_sync` | Every `15 min` | **None** (pure SQL) | `max_retries=2`, backoff `10s/30s`, idempotent |
| `app.modules.notifications.tasks.evaluate_price_alerts` | `celery` | Every `30 min` | **None** (pure SQL; opt-in email via configured provider) | `max_retries=2`, backoff `15s/60s`, `SKIP LOCKED` |
| `app.modules.pricing.tasks.scheduled_provider_sync_dispatch` | `pricing_sync` | Hourly (`:15`) | **None while all providers disabled** (existing 4B no-op) | Existing 4B policy |

*Note*: Email delivery uses the existing Phase 3 email provider (dev outbox in development, SMTP only when configured). Zero paid notification services added.
