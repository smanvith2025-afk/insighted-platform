# InsightEd — Phase 4 Research & Provider Feasibility

**Document Status**: Planning Draft (No Implementation Authorized)  
**Date Checked**: `2026-12-24`  
**Baseline Commit**: `main` @ `50bcea1` (Phase 3 merged; 51 tables @ Alembic `20261224_0003`)  
**Policy**: Free and authorized sources only. Zero paid subscriptions activated. Zero CAPTCHA/WAF bypass or unauthorized scraping.

> [!IMPORTANT]
> Every provider claim below reflects documentation and terms checked as of `2026-12-24`. Third-party blog claims are NOT treated as official API availability. Pricing and rate limits marked "Estimated" or "Unknown" must be re-verified immediately before live integration.

---

## 1. Comprehensive Indian Market & Electronics Provider Feasibility Matrix

| Provider | API / Feed | Access | Pricing | Limits | Product Data | Offers | Images | Restrictions | Feasibility |
|---|---|---|---|---|---|---|---|---|---|
| **Digi-Key** (`digikey.in`) | **Official REST API v4** (Product Information API v4) | Free developer portal registration; OAuth 2.0 (Client ID + Secret) | **Free** (standard developer tier) | **120 req/min**, **1,000 req/day** (standard); higher quotas require sales approval | MPN, Digi-Key PN, GTIN/EAN, manufacturer, parametric specs, datasheets, RoHS, category tree | Unit & volume tier pricing in **INR** via `X-DIGIKEY-Locale-Site: IN`, `X-DIGIKEY-Locale-Currency: INR`, `X-DIGIKEY-Locale-Language: en`; stock qty; lead time | Official product photo URLs (subject to API ToS attribution) | No bulk mirroring for competing distributor catalog; attribution & caching limits apply; OAuth token refresh required | **MVP (Tier 1)** |
| **Mouser Electronics** (`mouser.in`) | **Official REST Search API** (Keyword / Part Number / Manufacturer) | Free API key via My Mouser account | **Free** (standard developer tier) | **30 req/min**, **1,000 req/day** (max 50 items per call) | MPN, Mouser PN, manufacturer, description, category, datasheet URL, RoHS/lifecycle | Localized pricing (INR supported for India storefront), availability/stock, lead times, MOQ | Product image URLs returned in API payload | Display attribution; no unauthorized resale of catalog data; strict per-key daily cap | **MVP (Tier 1)** |
| **Element14 / Farnell India** (`in.element14.com`) | **Official Partner / Product Search REST API** | Free developer key registration (`storeInfo.id=in.element14.com`) | **Free** courtesy allowance; commercial scale requires trade account | Fair-usage throttles (lower than Digi-Key standard; exact prod quota granted per account) | MPN, SKU, manufacturer, parametric attributes, datasheet links | **INR** pricing, price breaks, stock availability across warehouses | Product thumbnail & image URLs | High-volume production access requires commercial/trade approval; attribution required | **MVP (Tier 1)** |
| **Open Library** (`openlibrary.org`) | **Official REST API** + Monthly Bulk Dumps | Open public access; **no API key**; custom descriptive `User-Agent` header required | **Free** (non-profit Internet Archive) | **1 req/s** unidentified, **3 req/s** with contact `User-Agent`; bulk dump recommended for large catalogs | ISBN-10 / ISBN-13, edition, publisher, publish date, authors, page count, subjects | **None** (metadata only — no live INR retail prices or stock) | Cover URLs (`covers.openlibrary.org`, rate-limited) | Metadata attribution encouraged; not a commercial price feed; editions must be checked carefully for Indian vs international reprints | **MVP (Tier 1 — Books Metadata Only)** |
| **Partner Campus Stores / Direct B2B Feeds** | **Authorized CSV / JSON Feed** (push or scheduled pull) | Direct MoU / partnership agreement with college bookstore or local supplier | **Free** (mutual student traffic) | Controlled by InsightEd ingestion schedule (e.g., daily / hourly) | Local SKU, title, optional ISBN/MPN, condition | Selling price (INR), MRP, stock status, campus pickup availability | Partner-provided or placeholder | Contractual permission per store; clear `campus_store_feed` provenance | **MVP (Tier 1 — Schema Ready)** |
| **Verified Community Submissions** | First-party InsightEd endpoint (`POST /api/v1/offers/community-report`) | Verified students only (`S1` `.ac.in`/`.edu.in` or approved ID) | **Free** | Per-user daily submission cap (e.g., 10/day) + confirmation threshold | User-matched existing canonical `variant_id` + seller URL + screenshot/receipt metadata | Observed INR price, shipping note, condition, availability | No third-party hotlinked scraping; optional moderated proof | Strictly labeled `community_verified`; **never** overwrites official API prices; auto-expires cleanly | **MVP (Tier 1 — Fallback for Maker Stores)** |
| **Amazon India** (`amazon.in`) | **Creators API** *(replaces deprecated PA-API 5.0, which returns HTTP 403)* | Approved `amazon.in` Associates account + **consistent qualifying sales** | **\$0 API fee** (commission-based; ~1%–10% category dependent) | Starts at **1 TPS / 8,640 TPD**; scales up to **10 TPS** based on shipped revenue | ASIN, title, brand, model/GTIN where listed, features, category browse nodes (NO customer review text) | INR selling price, MRP/list price, stock/availability, Prime/shipping hints where returned, affiliate URL | Official CDN image URLs (hotlink-only; strict caching window ≤ 24h) | **30-day inactivity revocation cliff** (0 qualifying sales revokes API access); strict Associate Operating Agreement (mandatory disclosure, no permanent offline price-history hoarding violating license clauses without legal review — confirm current retention clause before storing) | **Post-Approval Adapter (Tier 2 — Disabled in MVP)** |
| **Flipkart** (`flipkart.com`) | **Flipkart Affiliate API 1.0** (`affiliate.flipkart.com`) | Portal registration (listed open) issuing `Fk-Affiliate-Id` and single `Fk-Affiliate-Token`; subject to quality/traffic review | **\$0 API fee** (commission-based); high direct payout threshold (~₹25,000 reported — **estimate, re-verify**) | **20 req/sec**; product feeds up to **500 items/call**; feed delta URLs expire in **10 hours** | FSN, title, brand, category, attributes (variable completeness) | INR selling price, MRP, stock, seller-level COD/shipping hints | Image URLs per feed terms | Strict account quality/compliance rules; single token rotation caveat; direct onboarding approval may lag for new apps | **Post-Approval Adapter (Tier 2 — Disabled in MVP)** |
| **Admitad India / Cuelinks** *(Affiliate Aggregators)* | Network Product Feed APIs & Deeplink Generators | Publisher account + individual merchant campaign approval | **\$0 API fee** (revenue share on commissions; lower payout threshold than direct Flipkart) | Varies by network & merchant (batch XML/CSV/JSON feeds, typically daily updates) | Merchant SKU, title, category, brand (often coarser specs than manufacturer APIs) | Selling price, MRP, discount, stock (feed-snapshot cadence, **rarely real-time <15m**) | Merchant feed image URLs | Feed availability fluctuates by advertiser; merchant approval can be revoked individually | **Post-Approval Fallback (Tier 2 — Disabled in MVP)** |
| **Croma** (`croma.com`) | **No open public developer API**; in-house affiliate program | Affiliate program / partner network approval | Commission-based (if approved) | Unknown / feed-dependent | Retail titles & SKUs (via feed only) | Snapshot prices via approved feed only | Feed-dependent | No unauthorized scraping; no public REST API documentation found | **Later Phase / Unsuitable as MVP Backbone** |
| **Reliance Digital** (`reliancedigital.in`) | **No open public developer API**; affiliate campaigns via Admitad / Cuelinks / EarnKaro | Publisher network campaign approval | Commission-based | Unknown / intermittent feeds | Feed-dependent | Snapshot prices via approved feed only | Feed-dependent | No unauthorized scraping; intermittent feed reliability | **Later Phase / Unsuitable as MVP Backbone** |
| **Vijay Sales** (`vijaysales.com`) | **No open public developer API**; affiliate campaigns via Indian networks | Publisher network campaign approval | Commission-based | Unknown / intermittent feeds | Feed-dependent | Snapshot prices via approved feed only | Feed-dependent | No unauthorized scraping; intermittent feed reliability | **Later Phase / Unsuitable as MVP Backbone** |
| **Robu.in** (`robu.in`) | **No open public product/pricing API** (has B2B BOM desk & public GitHub docs/libraries) | B2B partnership outreach only | Free if partner feed agreed; unknown otherwise | WAF / bot-protected — **do not scrape** | Public website only (no official feed) | No authorized API offers | No authorized API images | Bot/WAF protection; Terms of Service disallow abusive extraction; **zero CAPTCHA/WAF bypass** | **Unsuitable for Live API — Partner Feed + `community_verified` Only** |
| **Evelta** (`evelta.com`) | **No open public product/pricing API** (BigCommerce storefront) | B2B partnership outreach only | Unknown | WAF / bot-protected — **do not scrape** | No official public feed | No authorized API offers | No authorized API images | Storefront ToS & anti-bot rules apply | **Unsuitable for Live API — Partner Feed + `community_verified` Only** |
| **ElectronicsComp** (`electronicscomp.com`) | **No standardized public JSON API**; direct affiliate program exists | Affiliate inquiry / B2B outreach | Commission-based if accepted | Unknown | Unknown | No documented real-time offer API | Unknown | No unauthorized scraping | **Later Phase (Partner Outreach) + `community_verified` Only** |
| **SerpApi** *(Google Shopping `gl=in`)* | **Commercial REST API** (Search-engine result extraction) | Self-serve signup + API key | Free **250 searches/mo** (testing only); Starter **\$25/mo** (1,000); Developer **\$75/mo** (5,000); Production **\$150/mo** (15,000) | Plan-dependent throughput | Cross-retailer titles, snippets, shopping IDs (no guaranteed exact MPN/variant parity) | Aggregated Google Shopping INR snapshots, merchant names, URLs | Thumbnail URLs | Paid SaaS — **requires explicit human approval**; search-engine indexing != official retailer API; shipping/variant fields can be incomplete | **Optional Paid (Tier 3 — Disabled in MVP)** |
| **Keepa API** (`amazon.in`) | **Commercial REST API** (Token-bucket Amazon tracker) | Self-serve paid subscription + API key | **No free API tier**; starts **€49/mo** (20 tokens/min); Developer **€459/mo** | Token bucket (1 token basic product, 6 tokens offers, +2 Buy Box/stock each) | ASIN, title, brand, EAN/UPC, category, specs | Historical & current `amazon.in` prices, Buy Box, stock | Amazon image hashes | Paid SaaS — **requires explicit human approval**; single-retailer (Amazon) focus | **Optional Paid (Tier 3 — Disabled in MVP)** |

*Note on Google Books API*: Evaluated in Phase 0/1 (`RISK_REGISTER.md` `R-05`). Google Books API Terms prohibit charging end-user fees for applications built on it without written agreement; **Open Library API** is therefore selected as the primary textbook metadata adapter for MVP.

---

## 2. Official Source Citations (`Date Checked: 2026-12-24`)

1. Digi-Key API Portal (Product Information API v4, OAuth 2.0, Locale/Currency headers, quotas): https://developer.digikey.com/
2. Mouser Search API Documentation (rate limits & endpoint specs): https://www.mouser.in/api-hub/
3. Element14 / Farnell Partner API Developer Portal: https://partner.element14.com/
4. Open Library Developers API & Bulk Dumps: https://openlibrary.org/developers/api
5. Amazon Creators API / Associates Central (`amazon.in` deprecation of PA-API 5.0 notice & qualifying sales policy): https://affiliate-program.amazon.in/
6. Flipkart Affiliate API Documentation & Portal: https://affiliate.flipkart.com/api-docs/
7. Admitad India Publisher Platform: https://www.admitad.com/in/
8. Cuelinks Publisher Platform: https://www.cuelinks.com/
9. SerpApi Pricing & Google Shopping Engine: https://serpapi.com/pricing
10. Keepa API Pricing & Token Documentation: https://keepa.com/#!api

> [!NOTE]
> Specific commercial thresholds (e.g., Flipkart payout minimum ~₹25,000, exact Element14 production burst quotas, Amazon retention window clauses for derived historical prices) can change without notice and must be re-verified directly inside each developer console before flipping any Tier 2 or Tier 3 adapter to `enabled=true`.

---

## 3. Feasibility of the 15-Minute `live` Freshness Threshold

- **Feasible for on-demand, single-variant, Redis-cached refresh** using official Tier-1/Tier-2 APIs:
  - Digi-Key v4 (**120 RPM**): easily serves real-time refresh on a viewed product detail page with `TTL = 15 min` (up to ~1,000 unique uncached variant refreshes/day on free quota).
  - Mouser (**30 RPM**): feasible for on-demand lookups within 1,000 req/day.
  - Amazon Creators API (1–10 TPS, once approved): feasible for on-demand lookups.
  - Flipkart Affiliate API (20 RPS, once approved): feasible where direct token is active.
- **NOT feasible for full-catalog polling every 15 minutes** under free quotas:
  - Example: Polling **500 variants × 2 providers = 1,000 requests** every 15 minutes requires **96,000 requests/day** — **96× above** Digi-Key's and Mouser's free 1,000 req/day caps.
- **Architectural conclusion**:
  - `live_ttl_minutes` MUST be **configurable per provider** in `provider_configs` (default `15` minutes for real-time on-demand APIs).
  - Background Celery sync runs **incrementally** on prioritized high-interest variants (watchlisted, alerted, top searched) using tiered cadences (`recent_24h` for tracked items, `aging_7d` for long-tail items).
  - Offers older than `live_ttl_minutes` automatically downgrade from `live` to `cached` (`recent_24h` → `aging_7d` → `stale_gt_7d`).

---

## 4. Explicit Answers to All 14 Mandatory Research Questions (Prompt Section 15)

### Q1. Which providers can legally and practically supply live Indian product prices?
- **Immediately (Free & Legal, MVP)**: **Digi-Key v4** (`IN`/`INR`), **Mouser Search API** (`mouser.in`), and **Element14 India Partner API** (`in.element14.com`) legally supply live INR pricing for electronics components, dev boards, sensors, tools, and test gear. **Partner campus store feeds** supply authorized local pricing.
- **After Approval (Commission-Based)**: **Amazon India Creators API** (once Associates sales cliff is cleared) and **Flipkart Affiliate API** / **Admitad** / **Cuelinks** feeds can supply consumer electronics (laptops, calculators, textbooks).
- **Not Practically Available via Open Live API**: Croma, Reliance Digital, Vijay Sales, Robu.in, Evelta, and ElectronicsComp do **not** offer open public live-pricing APIs.

### Q2. Which providers offer product identifiers and exact variants?
- **Strong exact identifiers**: **Digi-Key v4**, **Mouser**, and **Element14** all provide **Manufacturer Part Number (MPN)**, distributor SKU, manufacturer name, and often GTIN/EAN alongside structured parametric specs.
- **Books**: **Open Library** provides **ISBN-10/ISBN-13** and edition metadata (no prices).
- **Consumer retail (Tier 2)**: **Amazon Creators API** provides ASIN, brand, model, and EAN/UPC when populated by sellers. **Flipkart** provides FSN and brand/attributes with variable spec completeness.
- **Weak/noisy identifiers**: **SerpApi Google Shopping** returns merchant titles and shopping IDs where RAM/GPU/edition differences may be buried in text, requiring strict quarantine before merging.

### Q3. Which providers supply shipping and availability?
- **Stock/availability**: Digi-Key v4, Mouser, Element14, Amazon Creators API, and Flipkart Affiliate API return stock/availability flags or quantities.
- **Shipping charges**: Official component APIs return warehouse/lead-time context and regional shipping policies; actual student-address shipping depends on cart/order value (often **not** exact per single unit!). Amazon/Flipkart APIs expose Prime/COD/availability indicators rather than guaranteed checkout shipping for every pincode.
- **Rule**: When exact shipping is not returned by the provider API, store `shipping_charge = NULL` and display **"Shipping not confirmed"** — never silently treat unknown shipping as `₹0`.

### Q4. Which sources are free?
1. Digi-Key Product Info API v4 (free tier: 120 RPM / 1,000 req/day).
2. Mouser Search API (free tier: 30 RPM / 1,000 req/day).
3. Element14 India Partner API (free courtesy allowance).
4. Open Library API + monthly bulk dumps (free, metadata only).
5. Partner campus store CSV/JSON feeds (free by direct agreement).
6. Verified student `community_verified` price submissions (free, first-party).

### Q5. Which sources require affiliate approval?
- **Amazon India Creators API** (Associates approval + rolling 30-day qualifying sales requirement).
- **Flipkart Affiliate API 1.0** (portal registration & quality/traffic review).
- **Admitad India / Cuelinks** (publisher onboarding + per-merchant approval for Croma, Reliance Digital, Vijay Sales, Flipkart, etc.).
- **ElectronicsComp** direct affiliate program.

### Q6. Which sources require paid subscriptions?
- **SerpApi** (beyond 250 free test searches/mo): Starter **\$25/mo**, Developer **\$75/mo**, Production **\$150/mo**.
- **Keepa API** (no free tier): starts at **€49/mo** (20 tokens/min) up to Developer **€459/mo**.
- *(Optional future textbook pricing API like ISBNdb is also paid ~\$14.99/mo, not required in MVP.)*

### Q7. Can the MVP operate without SerpApi or Keepa?
**Yes.** Phase 4 MVP can launch cleanly at **\$0 / ₹0 API spend** using:
- Digi-Key v4 + Mouser + Element14 (real INR engineering component prices & specs),
- Open Library (ISBN-13 textbook metadata),
- Curated clearly-labeled demo seed records (`is_demo_seed=true`) solely for dev/testing and unpopulated consumer categories (laptops, calculators), and
- Verified student `community_verified` price submissions + partner CSV feeds for local/Indian maker stores.
Consumer retail live pricing (Amazon/Flipkart laptops) transparently displays `unavailable` or `community_verified` until Tier-2 affiliate accounts are approved (or user explicitly authorizes a Tier-3 SaaS budget).

### Q8. What is the minimum viable product catalogue?
A focused, high-trust **engineering student starter catalogue of ~150–300 canonical variants** aligned to the 3 demo college archetypes from Phase 3:
- **~80–120 electronics components & dev kits** (Arduino Uno/Nano, ESP32/NodeMCU, sensors, breadboards, multimeters, soldering basics — matched to real Digi-Key/Mouser/Element14 MPNs).
- **~40–60 prescribed reference textbooks** (Open Library ISBN-13 metadata, Indian vs international editions strictly separated).
- **~15–25 scientific calculators** (e.g., Casio fx-991EX/CW, fx-82MS, TI-36X Pro — exact model suffixes + exam-policy disclaimers).
- **~15–30 engineering tools** (digital multimeters, calipers, drafting kits, safety gear with CAT/accuracy specs).
- **~10–20 reference laptop SKUs** (structured spec schema validated; live offers clearly `unavailable` until Tier-2 approval or `community_verified` reports arrive).

### Q9. How will product duplicates and variants be resolved?
Using a deterministic, category-aware **`sku_fingerprint` (SHA-256)** and a **5-tier identity resolution pipeline** (see [`PHASE_4_PRODUCT_IDENTITY.md`](./PHASE_4_PRODUCT_IDENTITY.md)):
- `exact_match` (MPN / ISBN-13 + Edition / GTIN / exact model + differentiator hash) → **auto-merge**.
- `probable_match` (high fuzzy title similarity without verified hard ID) → **quarantine in `seller_product_mappings` for admin review**.
- `similar_product` → cross-linked alternative, **never merged**.
- `incompatible_variant` (e.g., 8 GB vs 16 GB RAM, US vs Indian book edition) → **hard-reject merge**.
- `insufficient_evidence` → quarantined / unlinked.

### Q10. How will cached prices avoid appearing live?
Enforced at **both the database/API contract layer and UI layer** (ADR-014):
- Orthogonal fields `price_state` (`live`, `cached`, `community_verified`, `unavailable`) and `freshness_tier` (`live_lt_15m`, `recent_24h`, `aging_7d`, `stale_gt_7d`, `unavailable`) computed server-side against `provider_configs.live_ttl_minutes`.
- **Only** `official_api`, `affiliate_feed`, or real-time `campus_store_feed` observations within `live_ttl_minutes` may return `price_state = "live"`.
- API responses always include `last_verified_at` (ISO 8601 UTC), `age_seconds`, and `source_label`.
- UI visually separates live green dot, cached amber clock badge + timestamp, community-verified blue badge + confirmation count, and unavailable neutral badge with **no** active "Buy Now" claim.

### Q11. How will price history be collected without excessive API calls?
Using **demand-tiered incremental collection**:
1. **Tier A (On-demand view-through)**: When a student opens a product detail page and its Redis cache (`TTL = 15m`) is expired, refresh once (subject to provider circuit breaker & quota guard) and append to `price_history` **only if price/stock changed or ≥ 6 hours elapsed since the last stored snapshot** (prevents table bloat while retaining full inflection accuracy).
2. **Tier B (High-priority scheduled)**: Watchlisted / alerted variants synced 1×–2×/day within remaining quota budget.
3. **Tier C (Long-tail scheduled)**: Unwatched catalog items refreshed 1×/week or purely on-demand.
4. **Zero fabricated history**: Missing days render honestly as gaps (`missing_data`) — never forward-filled or interpolated as fake daily prices.

### Q12. What are the likely operating costs?
See full breakdown in [`PHASE_4_COST_ESTIMATION.md`](./PHASE_4_COST_ESTIMATION.md):
- **Local Dev (16 GB RAM, Docker Compose)**: **\$0 / ₹0/mo** (verified free tiers).
- **Campus Beta (500–2,000 users, Free-First)**: **~\$15–\$35/mo** (~₹1,250–₹2,950/mo **estimated** infra only; APIs remain \$0). Optional SerpApi Starter adds \$25/mo if explicitly approved.
- **Multi-College (10,000–25,000 users)**: **~\$120–\$280/mo** infra **estimated**, plus optional SerpApi Developer (\$75/mo) and/or Keepa (€49/mo) **only if explicitly approved**.

### Q13. Which capabilities are genuinely achievable by a solo developer?
Fully achievable in Phase 4 with clean modular design:
- Normalized catalog, variant fingerprinting, and quarantine admin queue (`51 -> 56` tables).
- Free Tier-1 adapters (Digi-Key v4, Mouser, Element14, Open Library) + partner CSV/JSON importer + community price reporter.
- Redis rate limiting, circuit breakers, Celery incremental sync workers.
- Deterministic TAC normalization, 4-winner comparison engine, honest price history charts, EMI calculator, basic budget planner, watchlists, and price-drop alerts.
- Clean Next.js 15 student & admin dashboards.

**Not realistic for a solo developer in Phase 4**: Maintaining reverse-engineered scrapers across Indian retail sites (high legal/maintenance burden), negotiating custom enterprise feeds from Croma/Reliance/Vijay Sales before traction, or building a bespoke search-engine cluster (Elasticsearch).

### Q14. What should be deferred to Phases 5–8?
- **Phase 5 (Trust & Review Intelligence)**: Fake/paid review ML classifier, SHAP TreeExplainer, verified student reviews, brand reliability & durability scoring (`#21`–`#27`, `#29`–`#30`).
- **Phase 6 (Engineering Intelligence & Compatibility)**: Full Arduino/ESP32/sensor/robotics/soldering/3D-printing parametric KB, pinout/voltage/current solver, software compatibility checker (`#31`–`#40`, `#43`–`#44`).
- **Phase 7 (AI Assistant & Personalized MCDA Ranking)**: Natural-language LLM shopping assistant (`#10`, `#41`, `#42`, `#45`), full laptop/PC MCDA ranker (`#7`), budget-based ML recommendations (`#4`, `#19`, `#47`, `#48`, `#50`), lifespan prediction (`#46`), maintenance reminders (`#49`).
- **Phase 8 (Student Ecosystem & Discounts)**: Student/college-ID discount marketplace (`#11`, `#12`), peer second-hand/rental/group-buy marketplace (`#14`, `#15`, `#18`), lab bookings, college-to-college exchange, AR showroom, subscription boxes, campus store deep integration (`#51`–`#60`).
