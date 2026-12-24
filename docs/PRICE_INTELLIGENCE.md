# InsightEd — Price Intelligence & Data Source Feasibility

## 1. Provider-Independent Ingestion Architecture

InsightEd decouples product discovery and price tracking from any single vendor or API via strict Python adapter interfaces (`ProductDiscoveryAdapter` and `PriceProviderAdapter`).

```mermaid
flowchart LR
    subgraph Sources["External Legal Sources & Feeds"]
        A1["Digi-Key API v4 (Free)"]
        A2["Mouser API IN (Free)"]
        A3["Element14 IN API (Free)"]
        A4["Amazon Creators API (Gated)"]
        A5["Open Library / Google Books"]
        A6["SerpApi Google Shopping (Paid)"]
        A7["Keepa API (Paid, Optional)"]
        A8["Campus Store Feeds (Partner)"]
        A9["Verified Community Submissions"]
    end

    subgraph Registry["Adapter Layer (Rate-Limited + Robots-Aware)"]
        Norm["Variant-Safe Canonical Matcher & Normalizer"]
        Prov["Provenance Recorder"]
    end

    subgraph Store["PostgreSQL 16"]
        PH[("price_history (Immutable Append-Only)")]
        OF[("offers (Latest Verified Snapshot)")]
        SP[("source_provenance")]
    end

    A1 & A2 & A3 & A4 & A5 & A6 & A7 & A8 & A9 --> Norm
    Norm --> Prov
    Prov --> SP
    Norm --> PH
    Norm --> OF
```

---

## 2. Verified External API & Data Source Feasibility Matrix

> **Honesty Note**: Feasibility below reflects documented public API policies verified during Phase 0 research (2026-12-24). **No live API credentials have been issued or live-tested yet.**  
> **Phase 2 Authorization Policy (Decision #9)**: InsightEd starts exclusively with **free and authorized data sources** (Digi-Key v4, Mouser IN, Element14 IN, Open Library, partner campus store feeds, and verified community reports). **Paid API subscriptions (SerpApi, Keepa, ISBNdb, Rainforest, Outscraper) remain strictly disabled unless explicitly approved.**

### 2.1 Electronic Component Distributors (High Value for Module 4)

| Provider | Purpose | Availability | Pricing | Rate Limits | Auth | Terms & Restrictions | Fallback |
|----------|---------|--------------|---------|-------------|------|----------------------|----------|
| **Digi-Key API v4** | Parametric specs, datasheets, stock, pricing | Public developer portal | **Free** | ~1,000 req/day free tier; prod headers 120–240 req/min | OAuth2 developer app | Commercial marketplace display may require coordination; respect rate headers | Mouser / Element14 / cached snapshot |
| **Mouser Search API (`mouser.in`)** | Component search, INR stock & pricing | Public My Mouser portal | **Free** | ~30 req/min, ~1,000 req/day, max 50 results/call | API Key | No abusive scraping; cache responsibly | Digi-Key / Element14 |
| **Element14 / Farnell IN API** | Component catalog, INR pricing, datasheets | Public partner portal | **Free** | Courtesy fair-usage limits (anti-abuse throttling) | API Key | Fair-use; high volume needs account approval | Digi-Key / Mouser |
| **Nexar (Octopart) API** | Cross-distributor GraphQL aggregator | Public signup | Free eval capped at **100 matched parts lifetime**; paid Standard/Pro monthly | Part-usage metered (max 100 parts/supply query; resets monthly) | OAuth2 | Supply (`sup`) queries metered; design (`des`) free | Use Digi-Key + Mouser + Element14 directly for MVP |
| **Robu.in / Evelta / ElectronicsComp** | Indian maker-board & sensor retail prices | **NO public developer API** | N/A | N/A (protected by Cloudflare/WAF) | N/A | **Prohibited to bypass WAF/bot protection** | Direct merchant feed partnership, affiliate feed, or `community_verified` timestamped submission |

### 2.2 General Retail & Price Comparison (India)

| Provider | Purpose | Availability | Pricing | Rate Limits | Auth | Terms & Restrictions | Fallback |
|----------|---------|--------------|---------|-------------|------|----------------------|----------|
| **Amazon Creators API** *(replaces deprecated PA-API 5.0)* | Official `amazon.in` catalog, price, availability, affiliate links | **Strictly gated**: approved Associates India account + **≥ 3 qualifying sales / rolling 30 days** ("access cliff") | **\$0 API fee** (affiliate revenue share ~1–10%) | Starts 1 TPS / 8,640 TPD; scales with shipped revenue (up to ~10 TPS) | Associates + signed Creators API creds | **Does NOT return full customer review text or granular rating breakdowns**; credentials revoked after 30 days with zero qualifying sales | SerpApi (`gl=in`) / Keepa API / manual staleness-tagged snapshot |
| **Flipkart Affiliate API** | `flipkart.com` catalog & offers | **New direct sign-ups closed/suspended**; legacy accounts only | N/A for new devs | Legacy token gated | `Fk-Affiliate-Id` / Token (unavailable to new devs) | Closed registration | Affiliate aggregators (**Cuelinks**, **Admitad**, **EarnKaro**) for monetized link routing + SerpApi (`gl=in`) discovery |
| **Google Merchant API** *(replaced Content API for Shopping)* | Merchant inventory feed management | Public GCP | Free API | Merchant Center quotas | GCP OAuth2 | **Own store ONLY — does NOT return cross-merchant competitor prices** | SerpApi Google Shopping |
| **SerpApi (Google Shopping, `gl=in`)** | Multi-seller price discovery across India | Public SaaS | Free 250/mo; Starter **\$25/mo** (1k); Production **\$150/mo** (15k) | Hourly cap = 20% of monthly plan; failed/cached free | API Key | Third-party SERP provider subject to upstream search engine policy/litigation dynamics | Official APIs + aggressive caching + honest staleness labels |
| **Keepa API (`amazon.in`)** | Deep historical Amazon price charts | Public SaaS | **No free API tier**. Starter **€49/mo**; Developer **€459/mo** | Token bucket (20 tokens/min Starter; 1 token/basic product) | API Key | Non-refundable prepaid; strict API terms | Native InsightEd historical `price_history` accumulation |

### 2.3 Textbooks

| Provider | Purpose | Availability | Pricing | Rate Limits | Auth | Terms & Restrictions | Fallback |
|----------|---------|--------------|---------|-------------|------|----------------------|----------|
| **Open Library API** | ISBN-13, editions, authors, book metadata | Public | **100% Free** | ~1–3 req/s with custom `User-Agent`; monthly ~12GB bulk dump available | None (custom `User-Agent` required) | Mission-aligned/fair use; **no high-traffic commercial hammering** | Bulk dump import / Google Books |
| **Google Books API** | Textbook metadata & previews | Public GCP | Free | ~1,000 req/day default GCP quota | GCP API Key required | **ToS forbids charging user fees** for apps built on it without written Google agreement | Open Library / ISBNdb |
| **ISBNdb API** | Commercial ISBN metadata & pricing | Public SaaS | Basic **\$14.99/mo** (5k/day); Pro **\$99.99/mo** (real-time prices) | ~1 req/s entry tier; max 100/page | API Key | Commercial subscription | Open Library |

### 2.4 Reviews & Student Verification

| Provider | Purpose | Availability | Pricing | Rate Limits | Auth | Terms & Restrictions | Fallback |
|----------|---------|--------------|---------|-------------|------|----------------------|----------|
| **Rainforest API** | Third-party Amazon data/reviews | Commercial SaaS | ~\$18/mo (annual, 500 credits) to \$66/mo (10k credits) | Credit-metered | API Key | **Disabled by default in MVP**; requires legal/ToS review | 4-Tier architecture (native verified student reviews + user-paste audit) |
| **Outscraper** | Multi-platform extractor | Commercial SaaS | PAYG credits (limited free tier) | Task/record billed | API Key | **Disabled by default in MVP**; review ToS risk before enabling | 4-Tier architecture |
| **SheerID / UNiDAYS** | Enterprise student verification | B2B enterprise only | **SheerID ~\$50k–\$100k+/yr custom**; UNiDAYS closed B2B | Enterprise SLA | Enterprise API | SheerID India min age 18+; financially infeasible for MVP | **In-house `.ac.in`/`.edu.in` OTP + moderated ephemeral ID upload** |

---

## 3. Data Schema & Provenance Rules

### 3.1 Mandatory Product Offer Fields (All 12)
1. `current_price` (`DECIMAL(12,2)`)
2. `mrp` (original price, nullable if unknown)
3. `discount_pct` (computed deterministically when `mrp > current_price`)
4. `seller_name` & `seller_type`
5. `seller_url` (canonical outbound link)
6. `shipping_charge` (nullable = **unknown**, never silently assumed ₹0!)
7. `other_charges` (packaging, handling, import duty where known)
8. `availability` (`in_stock | limited_stock | out_of_stock | pre_order | discontinued | unknown`)
9. `student_discount` (eligible verified discount linked separately)
10. `used_price_range` (derived from verified peer listings, with `sample_count`)
11. `rental_price_range` (derived from rental listings, with `sample_count`)
12. `price_history` + `last_verified_at` + `source_provenance`

### 3.2 Immutable `price_history` Observation Record (All 8 Fields)
`variant_id`, `seller_id`, `amount`, `currency` (`ISO 4217`, default `INR`), `product_url`, `availability`, `observed_at` (UTC), `provenance_id`. **Rows are append-only — never overwritten.**

### 3.3 Variant-Safe Matching Guarantee
Every product offer maps to a unique `product_variants.sku_fingerprint` composed of canonical `(brand, model_family, sorted differentiators)`.
- Laptops: `(ram_gb, storage_gb, gpu, cpu_sku, display_spec)`.
- Textbooks: `(isbn_13, edition, binding, region_edition)`.
- Electronics: `(mpn, package, pin_count, pack_quantity)`.
- **Hard Rule**: Ambiguous retailer titles failing fingerprint match are quarantined in an admin review queue rather than merged into the wrong variant.

---

## 4. Cost Formulas & Comparison Logic

### 4.1 Total Acquisition Cost (TAC)
$$\text{TAC} = \text{current\_price} + \text{shipping\_charge} + \text{other\_charges} - \text{applicable\_verified\_discount}$$
- If `shipping_charge` is unknown, UI displays `"₹X + unverified shipping"` and sorts separately from verified TACs.

### 4.2 Cheapest Seller vs Best Overall Value (Always Displayed Separately)
- **Cheapest Seller**: Minimum verified `TAC` among `availability IN ('in_stock','limited_stock')`.
- **Best Overall Value**: Weighted composite of `TAC_norm (0.55) + seller_reliability (0.20) + return_policy_score (0.10) + shipping_speed_or_campus_pickup (0.10) + freshness_score (0.05)`. Both cards display side by side so students can inspect the trade-off transparently.

### 4.3 Student EMI Formula (Reducing Balance)
For principal $P = \text{TAC} - \text{down\_payment}$, monthly rate $r = \frac{\text{annual\_rate}}{12 \times 100}$, tenure $n$ months:
- If $r = 0$: $\text{EMI} = \frac{P}{n}$.
- If $r > 0$: $\text{EMI} = P \cdot \frac{r(1+r)^n}{(1+r)^n - 1}$.
- Always surface `total_payable = EMI * n + processing_fee + gst_on_interest` and delta vs upfront TAC.

---

## 5. Distinct Price States & Freshness State Machine

InsightEd strictly separates **Price Trust State (`price_state`)** from **Observation Age (`freshness_tier`)**. A cached or community-reported price **may NEVER be promoted to or labeled `live`**.

### 5.1 Four Canonical Price States (`price_state`)

| `price_state` | Eligible Sources | Age Rule / Sub-Tiers | Verification Requirement | UI Badge & Comparison Rules |
|---------------|------------------|----------------------|--------------------------|-----------------------------|
| **`live`** | `official_api`, `affiliate_feed`, real-time authenticated `campus_store_feed` push **ONLY** | `age <= 15 minutes` (`live_lt_15m`) | Direct authenticated response with UTC timestamp & `source_provenance` | Green **`Live • Verified Xm ago`**; eligible for **"Live Cheapest"**, **"Best Overall Value"**, TAC sorting, and price-drop alerts |
| **`cached`** | Previously verified `official_api`, `affiliate_feed`, or `campus_store_feed` observations | • `recent_24h` (`15m < age <= 24h`)<br>• `aging_7d` (`24h < age <= 7d`)<br>• `stale_gt_7d` (`age > 7d`) | Retained from an earlier verified `live` observation | • `recent_24h`: Neutral **`Cached • Verified Xh ago`** (eligible for TAC comparison with timestamp, NOT "Live Cheapest")<br>• `aging_7d`: Amber **`Cached • Last seen Xd ago — verify on seller site`** (excluded from "Live Cheapest")<br>• `stale_gt_7d`: Red/Muted **`Stale Cache (YYYY-MM-DD) — do not rely on price`** (excluded from winners & alerts) |
| **`community_verified`** | `community_verified` submissions (e.g., WAF-protected Indian maker stores or local shops lacking public APIs) | • `recent_24h` (≤ 24h) / active up to 48h<br>• `aging_7d` (48h–7d)<br>• `stale_gt_7d` (> 7d, hidden from active compare) | Submitted by `verified_student` / `senior_contributor` with valid product URL + UTC timestamp + **either** receipt/screenshot proof **or** `confirmation_count >= 2` independent verified students within 48h | Distinct cyan/slate badge **`Community Verified • <Date> • N confirmations`** + mandatory disclaimer: *"Reported by verified students — not fetched via retailer API."* **Never overrides** an active `live` or `cached (recent_24h)` official API offer from the same seller; **never** triggers "Live Cheapest" claims or automated alerts |
| **`unavailable`** | None | No valid non-stale observation | Zero qualifying records | Muted **`Price unavailable`** — never invent, guess, or interpolate prices |

*(Note: Database `CHECK` constraint enforces `freshness_tier IN ('live_lt_15m','recent_24h','aging_7d','stale_gt_7d','unavailable')` for uniform indexing; UI renders exact relative hours/days for `community_verified` rows.)*

### 5.2 Allowed State Transitions

| Current State | Event | Next State | Rule |
|---------------|-------|------------|------|
| `unavailable` | Authenticated official API / feed fetch succeeds | `live` | Timestamped `price_history` row inserted |
| `live` | Observation age exceeds 15 minutes | `cached` (`recent_24h`) | Never remains `live` after 15m TTL |
| `cached` (`recent_24h`) | Age exceeds 24 hours | `cached` (`aging_7d`) | Demoted from active alert triggers |
| `cached` (`aging_7d`) | Age exceeds 7 days | `cached` (`stale_gt_7d`) | Excluded from Cheapest / Best Value winners |
| `cached` (any) | Fresh official API / feed fetch succeeds | `live` | Appends new immutable `price_history` row |
| *(none / stale)* | Verified student submits proof OR ≥2 confirmations in 48h | `community_verified` | Stored separately; **cannot** transition to `live` |
| `community_verified` | Age exceeds 7 days without re-confirmation | `community_verified` (`stale_gt_7d`) | Hidden from active comparisons |

---

## 6. Legal & Scraping Compliance Policy

1. Always check `robots.txt` and site Terms of Service before enabling any connector.
2. Never access login-protected, paywalled, or restricted endpoints.
3. **Never bypass CAPTCHAs, Cloudflare Turnstile, WAFs, or anti-bot protections.**
4. Respect `Retry-After` and provider rate-limit headers via per-provider Redis token buckets.
5. Prefer official APIs, affiliate feeds, and partner uploads; when unavailable, degrade honestly to cached timestamped snapshots or community-verified submissions.
