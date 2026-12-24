# InsightEd — Phase 4C Cost Estimation

**Document Status**: Planning Only — **ZERO Paid Subscriptions Authorized**  
**Date**: `2026-12-24`  
**Planning FX Reference**: Illustrative `₹84 / USD` (not a live rate; actual billed cloud pricing varies by region & GST).

---

## 1. Incremental Cost of Phase 4C Itself

| Item | Dev / Offline MVP | Rationale |
|---|---|---|
| **External Provider APIs (all 11)** | **₹0 / \$0** | All 11 remain `is_enabled=false`; Phase 4C uses mocked/seeded fixtures and pure DB/Redis math |
| **FX Rate Snapshots** | **₹0 / \$0** | Manual/authorized `POST /admin/pricing/fx-rates` entry (`#57 fx_rate_snapshots`); zero paid FX feed |
| **EMI & Budget Calculations** | **₹0 / \$0** | Pure Python `Decimal` math |
| **Compare & Price History** | **₹0 / \$0** | Pure PostgreSQL 16 + Redis 7 (already deployed) |
| **Alert Evaluation (`evaluate_price_alerts`)** | **₹0 / \$0** | Pure DB SQL via Celery Beat; in-app inbox free; opt-in email reuses existing Phase 3 SMTP/dev outbox |
| **New Docker Containers** | **0** | Reuses existing 6 containers (`~469 MiB` baseline RAM) |
| **Total Incremental Phase 4C Cost** | **₹0 / \$0 / mo** | |

---

## 2. Storage & Memory Growth Sizing (`price_history` & Redis Cache)

### PostgreSQL `price_history` Footprint Estimate
- Estimated average row + B-tree/BRIN index overhead: **`~380 bytes / row`**.
- **Campus Beta (500 active variants, avg 1 observation/day/variant = 182k rows/year)**: `~69 MB / year` (negligible).
- **Multi-College (5,000 active variants × 3 sellers × 2 changes/day = 10.95M rows/year)**: `~4.16 GB / year` (partition monthly once table approaches `5M` rows).

### Redis 7 Memory Estimate (Compare & Offer Caches)
- Average serialized `CompareResponse` JSON: `~4–8 KB`.
- `1,000` hot variants cached simultaneously (`60s–300s` TTL): **`~6–10 MB`** Redis RAM.
- Alert evaluation uses **zero** extra persistent Redis memory (pure PostgreSQL `SKIP LOCKED`).

---

## 3. Infrastructure Scenarios (Inherited From Phase 4 Overall Estimate)

| Scenario | Users | Compute + DB + Redis | Optional Paid APIs | Est. Monthly Total |
|---|---|---|---|---|
| **1. Local Dev (16 GB host)** | Developer | Existing Docker Compose | Disabled (`₹0`) | **\$0 / ₹0** |
| **2. Campus Beta (Free-First)** | `500–2,000` | Single VPS (`2 vCPU / 4 GB`), backups, domain | Disabled (`₹0`) | **~\$13–\$35 / ~₹1,090–₹2,940** *(estimate)* |
| **3. Multi-College (HA)** | `10,000–25,000` | 2× app nodes, Managed PG, **Managed Redis HA (`R-19`)**, WAF, Sentry | Disabled unless separately approved | **~\$115–\$300 / ~₹9,660–₹25,200** *(estimate)* |

*Email volume note*: Opt-in email alerts (`channel_email=false` default) keep outbound SMTP volume low; providers such as AWS SES/Postmark/Resend offer free/low-cost tiers only when production email is approved.

---

## 4. Cost Safeguards
1. Zero background tasks call paid or metered external APIs.
2. `price_history` heartbeat capped at `>= 6h` prevents bloat on static prices.
3. Redis cache TTLs (`60s`–`300s`) bound memory automatically.
4. All Tier-3 paid providers remain hard-blocked in `registry.py` / `service.py`.
