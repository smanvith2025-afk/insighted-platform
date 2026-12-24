# InsightEd — Phase 4 Cost Estimation (3 Operational Scenarios)

**Document Status**: Planning Draft — **ZERO PAID SUBSCRIPTIONS AUTHORIZED**  
**Date Checked**: `2026-12-24`  
**Currency Note**: USD figures converted using an **illustrative planning rate of `₹84 / USD`** (actual billed INR varies with FX & GST). Verified vendor list prices are explicitly distinguished from estimated infrastructure costs.

---

## 1. Scenario 1 — Local Development (Windows 16 GB RAM Workstation)

| Line Item | Provider / Tool | Status | Monthly Cost (USD) | Monthly Cost (INR) |
|---|---|---|---|---|
| Compute / DB / Redis / Workers | Local Docker Compose (existing 6 containers) | Verified | \$0.00 | ₹0 |
| Digi-Key Product Info API v4 | Free developer tier (1,000 req/day) | Verified | \$0.00 | ₹0 |
| Mouser Search API | Free developer tier (1,000 req/day) | Verified | \$0.00 | ₹0 |
| Element14 India Partner API | Free courtesy tier | Verified | \$0.00 | ₹0 |
| Open Library API | Free public metadata | Verified | \$0.00 | ₹0 |
| SerpApi / Keepa / Paid APIs | **Disabled in MVP** | Policy | \$0.00 | ₹0 |
| **Total Scenario 1** | | | **\$0 / mo** | **₹0 / mo** |

---

## 2. Scenario 2 — Initial Campus Beta (500–2,000 Active Students)

### 2A. Free-First Baseline (Recommended Launch)
| Line Item | Example Tier / Architecture | Price Basis | Est. Monthly (USD) | Est. Monthly (INR) |
|---|---|---|---|---|
| Backend + Celery Worker + Beat | Single small Linux VPS (2 vCPU, 4 GB RAM, e.g., DigitalOcean/Hetzner/AWS Lightsail) | **Estimate** | \$12 – \$24 | ~₹1,008 – ₹2,016 |
| Frontend Hosting | Vercel Hobby/Pro *(note: Hobby is non-commercial; Pro \$20/mo if commercial)* or self-hosted on VPS | **Estimate** | \$0 – \$20 | ~₹0 – ₹1,680 |
| Managed/Container PostgreSQL 16 | Co-hosted on VPS with automated encrypted S3/R2 backups (`< 5 GB` data) | **Estimate** | \$0 – \$15 | ~₹0 – ₹1,260 |
| Redis 7 (Cache + Rate Limit + Broker) | Co-hosted on VPS (or managed Upstash fixed tier — watch R-19 HA requirements!) | **Estimate** | \$0 – \$10 | ~₹0 – ₹840 |
| Object Storage (Backups & Logs) | Cloudflare R2 / S3 (`< 10 GB`) | **Estimate** | \$0 – \$1 | ~₹0 – ₹84 |
| Domain + TLS + Basic Error Tracking | Domain amortized + Let's Encrypt + Sentry free dev tier | **Estimate** | \$1 – \$2 | ~₹84 – ₹168 |
| Tier-1 Official APIs (Digi-Key/Mouser/Element14/Open Library) | Free developer quotas (1k/day each covers ~2k students via 15m Redis cache + tiered sync) | **Verified** | \$0.00 | ₹0 |
| **Total 2A (Free-First APIs)** | | **Estimate** | **~\$13 – \$72 / mo** *(typical ~\$20–\$35)* | **~₹1,092 – ₹6,048 / mo** *(typical ~₹1,680–₹2,940)* |

### 2B. Optional Paid API Add-Ons *(ONLY if Explicitly Approved Later)*
| Optional Add-On | Published Price (`2026-12-24`) | Price Basis | Delta (USD/mo) | Approx Delta (INR/mo) |
|---|---|---|---|---|
| **SerpApi Starter** (1,000 searches/mo, Google Shopping `gl=in`) | \$25/mo | **Verified** (`serpapi.com/pricing`) | +\$25 | +~₹2,100 |
| **Keepa API Basic** (20 tokens/min, `amazon.in`) | €49/mo (~`\$53`/mo planning est.) | **Verified EUR** (`keepa.com/#!api`) | +~\$53 | +~₹4,450 |
| **ISBNdb Basic** (textbook price fallback, only if needed) | \$14.99/mo | **Prior Phase 0 Ref** *(re-verify)* | +~\$15 | +~₹1,260 |

---

## 3. Scenario 3 — Multi-College Platform (10,000–25,000 Active Students)

| Line Item | Architecture / Capacity | Price Basis | Est. Monthly (USD) | Est. Monthly (INR) |
|---|---|---|---|---|
| Backend API (2× HA containers) + Celery Workers | 2× app instances behind managed LB / Caddy + dedicated worker node | **Estimate** | \$40 – \$90 | ~₹3,360 – ₹7,560 |
| Managed PostgreSQL 16 (HA / Automated Backups) | 2 vCPU, 4–8 GB RAM, 50–100 GB SSD (`price_history` partitioned monthly) | **Estimate** | \$35 – \$90 | ~₹2,940 – ₹7,560 |
| Managed Redis 7 HA / Sentinel (`R-19` **HIGH** mitigation!) | Dedicated HA Redis for rate limits, circuit breakers, cache & Celery broker | **Estimate** | \$20 – \$50 | ~₹1,680 – ₹4,200 |
| Frontend Hosting + CDN + WAF | Cloudflare WAF (`R-19` edge guard) + Next.js hosting | **Estimate** | \$20 – \$40 | ~₹1,680 – ₹3,360 |
| Monitoring, Alerting & Log Retention | Sentry + uptime checks + metrics alerting (`rate_limit_redis_unavailable`) | **Estimate** | \$0 – \$30 | ~₹0 – ₹2,520 |
| **Infra Subtotal (Free-First APIs)** | | **Estimate** | **~\$115 – \$300 / mo** | **~₹9,660 – ₹25,200 / mo** |
| *Optional*: SerpApi Developer (5,000/mo) | Cross-retailer discovery fallback | **Verified** | +\$75 | +~₹6,300 |
| *Optional*: Keepa Basic (20 tok/min) | `amazon.in` history supplement | **Verified EUR** | +~\$53 (€49) | +~₹4,450 |
| *Optional*: Amazon/Flipkart Affiliate APIs | Commission-based (once approved & sales cliff cleared) | **Verified** | \$0 fee (rev offset!) | ₹0 fee |
| **Total Scenario 3 (With Optional Paid APIs)** | | **Mixed** | **~\$243 – \$428 / mo** | **~₹20,410 – ₹35,950 / mo** |

*(Reminder: At multi-college scale, Digi-Key and Mouser commercial higher-quota keys should be requested directly from vendor developer relations — typically free for approved referral partners — before purchasing third-party aggregators.)*

---

## 4. Cost Control Safeguards Built Into Phase 4 Design
1. **95% Daily Quota Cap**: Hard Redis cutoff reserves 5% daily margin for health checks / critical refreshes.
2. **Tier-3 Approval Gate**: `serpapi_shopping` and `keepa_amazon` default `is_enabled=false` and cannot be enabled via Admin API without `paid_approval_confirmed=true` + env key.
3. **15m–24h Layered Caching**: Prevents repeated student views of popular items (e.g., ESP32, Casio fx-991CW) from burning API quota.
4. **No Redundant History Writes**: `price_history` appends only on price/stock change or ≥ 6h interval, keeping Postgres disk footprint tiny.
5. **Hard Spend Alerting** (`R-13`): Configure provider dashboard billing caps and alerts at **80%** monthly threshold before activating any paid service.
