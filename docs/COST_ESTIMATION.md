# InsightEd — Cost Estimation & Budget Guardrails

> **Pricing Disclaimer**: Cloud, API, and LLM prices reflect publicly documented tiers verified during Phase 0 research (2026-12-24). Actual invoices vary by usage, exchange rate (indicative FX used: `₹85 / USD`, `₹92 / EUR`), and vendor tier updates. Re-verify before provisioning production accounts.

---

## 1. Recurring Operational Costs by Stage

### Stage 0 — Local Development & Prototype (Months 1–4, 0–50 testers)

| Component | Service / Tier | Monthly (USD) | Approx. INR | Notes |
|-----------|----------------|---------------|-------------|-------|
| Frontend + Backend + DB + Redis | Local Docker Compose (Postgres 16, Redis 7, Celery, Next.js, FastAPI) | \$0 | ₹0 | Run locally on developer workstation |
| Component APIs | Digi-Key v4, Mouser, Element14 (free dev tiers) | \$0 | ₹0 | ~1k req/day each |
| Textbook APIs | Open Library (free) + Google Books (free dev) | \$0 | ₹0 | Non-commercial dev testing |
| LLM Provider | Local Ollama OR Gemini Flash free tier (synthetic non-PII dev only!) | \$0 | ₹0 | **Zero real student PII on free tier** |
| Domain / DNS (optional) | Cloudflare + `.in` / `.com` domain amortized | \$1–\$2 | ₹85–₹170 | Optional until beta |
| Error Monitoring | Sentry Developer free tier | \$0 | ₹0 | 5k errors/mo |
| **Total Stage 0** | | **\$0–\$2 / mo** | **₹0–₹170 / mo** | Strictly capped |

### Stage 1 — MVP / Single-to-Few Campus Beta (500–2,000 active students)

| Component | Service / Tier | Monthly (USD) | Approx. INR | Notes |
|-----------|----------------|---------------|-------------|-------|
| Frontend Hosting | Vercel Hobby (\$0 non-commercial) or **Pro** (\$20/mo commercial) | \$20 | ₹1,700 | Use Pro once commercial/team deploying |
| Backend API + Celery Worker/Beat | Railway Hobby/Pro credit pool or Render Starter instances (API \$7 + Worker \$7 + Beat \$7) | \$20–\$25 | ₹1,700–₹2,125 | Continuous workers (no spin-down) |
| PostgreSQL 16 | Neon Free (1 GB/proj, 100 CU-hrs) → Launch usage-based | \$0–\$19 | ₹0–₹1,615 | Scales to zero during idle night hours |
| Redis 7 (Celery Broker + Cache) | Upstash **Fixed Plan** (\$10/mo) | \$10 | ₹850 | Fixed avoids per-command Celery billing spikes! |
| Ephemeral Encrypted Storage | Cloudflare R2 / Backblaze B2 (10 GB free / minimal egress) | \$0–\$2 | ₹0–₹170 | ID images purged immediately post-review |
| Component & Textbook APIs | Digi-Key / Mouser / Element14 / Open Library | \$0 | ₹0 | Aggressive Redis caching preserves daily quotas |
| Retail Price Search (Optional) | SerpApi Starter (\$25/mo, 1,000 searches/mo) | \$25 | ₹2,125 | Cached/failed searches free; **optional** at launch |
| Amazon Creators API | Associates India account (requires ≥3 sales/30d) | \$0 | ₹0 | Revenue-share commissions offset infra |
| LLM API (Paid Tier — Privacy Safe) | Gemini Flash paid (~\$0.75–\$1.50/1M in, \$3.75–\$7.50/1M out) or OpenAI economy mini (~10–20M tokens/mo w/ caching) | \$10–\$30 | ₹850–₹2,550 | Hard cap + Batch API (50% off) for summaries |
| Transactional Email (OTP/Alerts) | Resend / Brevo / Postmark low tier | \$0–\$15 | ₹0–₹1,275 | Free tiers cover ~3k emails/mo |
| Monitoring / Logs / Domain | Sentry free + uptime check + domain | \$2–\$5 | ₹170–₹425 | Basic observability |
| **Total Stage 1 (Lean, No SerpApi)** | | **~\$62–\$116 / mo** | **~₹5,270–₹9,860 / mo** | Practical campus beta budget |
| **Total Stage 1 (With SerpApi)** | | **~\$87–\$141 / mo** | **~₹7,395–₹11,985 / mo** | Adds broader Indian retail price coverage |

### Stage 2 — Multi-College Growth (10,000–25,000 active students)

| Component | Service / Tier | Monthly (USD) | Approx. INR | Notes |
|-----------|----------------|---------------|-------------|-------|
| Frontend Hosting | Vercel Pro (1–2 seats + overage buffer) | \$20–\$55 | ₹1,700–₹4,675 | 1 TB transfer included |
| Backend API + Scaled Workers | Render Pro (\$25 workspace + compute instances) or Railway Pro usage | \$80–\$180 | ₹6,800–₹15,300 | 2 API replicas + dedicated ML/ingestion workers |
| Managed PostgreSQL 16 | Neon Launch/Scale (~50–100 GB + sustained CU) | \$50–\$130 | ₹4,250–₹11,050 | Daily backups + read replica readiness |
| Redis 7 | Upstash Fixed higher tier / managed Redis | \$20–\$50 | ₹1,700–₹4,250 | Cache + rate limit + Celery |
| Price & Retail Aggregators | SerpApi Production (\$150/mo, 15k searches) + optional Keepa Starter (€49 ≈ \$53/mo) | \$150–\$203 | ₹12,750–₹17,255 | Cached heavily per canonical variant |
| Commercial Textbook Data (if monetized) | ISBNdb Basic (\$14.99/mo) | \$15 | ₹1,275 | Removes Google Books non-commercial ToS risk |
| LLM API (Paid Tier + Caching) | Gemini Flash/Pro mix or OpenAI economy + Batch API | \$60–\$200 | ₹5,100–₹17,000 | Prompt caching cuts input costs 75–90% |
| Email + Push + Storage | Transactional email + R2/S3 | \$25–\$60 | ₹2,125–₹5,100 | Alerts, OTPs, reminders, 3D `.glb` assets |
| Observability | Sentry Team + Grafana Cloud / Better Stack | \$25–\$70 | ₹2,125–₹5,950 | Traces, alerting, SLOs |
| **Total Stage 2** | | **~\$445–\$963 / mo** | **~₹37,825–₹81,855 / mo** | Sustainable via affiliate + campus partnerships |

---

## 2. Deferred / Enterprise Costs (Explicitly EXCLUDED From MVP)

| Item | Indicative Cost | Why Deferred |
|------|-----------------|--------------|
| **SheerID** Student Verification | ~\$50,000–\$100,000+ / yr (custom enterprise) | Replaced by in-house `.ac.in` OTP + moderated ID uploads (ADR-010) |
| **UNiDAYS** Integration | Closed B2B commercial contract | Replaced by in-house verification + outbound links |
| **Nexar (Octopart)** Paid Tiers | Monthly part-metered plan after 100 lifetime free parts | Covered for free by direct Digi-Key + Mouser + Element14 APIs |
| **Keepa Developer** Tier | €459 / mo (~₹42,200/mo) | Replaced by InsightEd's native `price_history` accumulation until funded |
| **Rainforest API / Outscraper** (Bulk Reviews) | \$18–\$66+/mo (Rainforest) or PAYG (Outscraper) | Disabled by default pending legal/ToS review; 4-tier native architecture first |
| **Custodial Escrow / Payment Gateway Legal Setup** | Legal counsel + gateway fees (~2% + compliance) | Deferred from Phase 8 MVP (non-custodial campus deals first, ADR-011) |

---

## 3. Cost Guardrails (Mandatory Engineering Controls)

1. **LLM Token Budget Caps**: Per-user daily assistant cap (e.g., 25 messages/day free tier), max output tokens, static glossary served *before* calling LLM on spec explainers (#42).
2. **Cache-First External APIs**: Cache Digi-Key/Mouser/Element14/Open Library responses 12–72 hours in Redis/Postgres; coalesce identical variant refreshes in Celery.
3. **Hard Vendor Billing Alerts**: Enable provider spend alerts at 50%, 80%, and hard cap at 100% (Upstash PAYG budget cap, GCP prepaid budget, SerpApi fixed plan).
4. **Fixed Redis Plan for Celery**: Avoid per-command billing traps from Celery's idle broker polling (`BRPOP`).
5. **Offsetting Revenue Streams (Future)**: Amazon Associates India commissions (~1–10%), Cuelinks/Admitad affiliate routing, campus store partner sponsorships, optional B2B college lab-booking licenses (note: verify Google Books ToS before charging user fees!).

---

## 4. Development Effort Estimate (Human Engineering Time)

- **Phase 0–1 (Specs & Architecture)**: 2–4 days *(Completed)*
- **Phase 2 (Foundation & CI)**: 4–6 days
- **Phase 3–4 (Academic + Pricing MVP)**: 4–5 weeks
- **Phase 5–6 (Review ML + Compatibility)**: 4.5–5.5 weeks
- **Phase 7–8 (AI Assistant + Ecosystem)**: 5.5–6.5 weeks
- **Phase 9–10 (QA + Deployment)**: 2.5–3 weeks
- **Total Estimate**: **~19–24 developer-weeks** solo (or **~10–13 weeks** with 2–3 engineers working in parallel across Frontend, Backend/Data, and ML).
