# InsightEd — Phase 4 Price Intelligence & Normalization

**Document Status**: Planning Draft (No Implementation Authorized)  
**Date**: `2026-12-24`  
**Contract Alignment**: Preserves `ADR-012` (INR-first + ISO 4217), `ADR-014` (`live`/`cached`/`community_verified`/`unavailable`), and `docs/PRICE_INTELLIGENCE.md`.

---

## 1. Mandatory Price-State & Freshness Contract

Phase 4 tracks **two orthogonal dimensions** on `offers` and `price_history`:

### Dimension A — `price_state` (Provenance & Trust)
| State | Meaning | Qualifying Sources | May Trigger "Live Cheapest"? | May Trigger Price Alerts? |
|---|---|---|---|---|
| **`live`** | Fresh, authorized, sufficiently recent price observation | `official_api`, `affiliate_feed`, real-time `campus_store_feed` with `age <= provider_configs.live_ttl_minutes` (default `15m`) | **Yes** | **Yes** |
| **`cached`** | Previously verified official/feed observation that exceeded `live_ttl_minutes` (or batch snapshot feed) | Same authorized sources beyond `live_ttl_minutes`, OR daily snapshot feeds (`live_ttl_minutes = 0`) | **No** (labeled `Cached` + timestamp) | Only `recent_24h` with verified source (never `aging_7d`/`stale_gt_7d`) |
| **`community_verified`** | Price reported by verified students (`S1`); strictly separated from API prices | `community_report` (`confirmation_count >= 1`, flagged with count & reporter verification tier) | **No** (separate badge; never overwrites API offers) | **No** (prevents spam/spoofed alerts) |
| **`unavailable`** | Out of stock, expired (`now > expires_at`), discontinued, or no authorized offer exists | Missing offer / `out_of_stock` / failed fetch with no usable history | **No** (buy CTA disabled) | **No** |

### Dimension B — `freshness_tier` (Age Bucket)
Computed dynamically at read time and swept by Celery:
- `live_lt_15m`: `price_state == 'live'` AND `age <= live_ttl_minutes` (default 15m).
- `recent_24h`: `age <= 24 hours` (and not `unavailable`).
- `aging_7d`: `24 hours < age <= 7 days`.
- `stale_gt_7d`: `age > 7 days` (**never** included in default "Active Best Price" banner without explicit stale warning).
- `unavailable`: `is_active == false` OR `availability == 'out_of_stock'` OR `now > expires_at`.

> [!WARNING]
> **Hard Guarantee**: A `cached` or `stale_gt_7d` price MUST NEVER be returned with `price_state: "live"`, and an expired/unavailable offer MUST NEVER appear as purchasable.

---

## 2. Deterministic Total Acquisition Cost (TAC) & Normalization

All monetary arithmetic uses Python `Decimal` / PostgreSQL `NUMERIC(12,2)` (zero floating-point math).

### Currency & FX Conversion (`ADR-012`)
- Native amount (`current_price`, `currency`) is **always preserved verbatim**.
- When an international distributor returns `USD` or `EUR` (if India storefront INR is unavailable), convert to INR using a dated FX snapshot (cached daily, with `fx_rate`, `fx_source`, and `fx_observed_at` attached in API response). Clearly display *"Converted from USD — import duties/GST may apply at checkout."*

### TAC Formula
```text
TAC_inr = selling_price_inr
        + known_shipping_inr          (if NULL -> shipping_unknown=true; DO NOT assume ₹0!)
        + platform_fee_inr            (default ₹0.00 unless explicitly disclosed)
        + estimated_excluded_tax_inr  (₹0.00 when tax_included=true; explicit flag when false)
        - verified_student_discount_inr (default ₹0.00; UNVERIFIED coupons strictly excluded!)
```

### Discount Calculation Rules
- `discount_amount = mrp - current_price` (only when `mrp IS NOT NULL AND mrp > current_price`).
- `discount_pct = round((mrp - current_price) / mrp * 100, 1)` (capped at `[0, 99.9]`; if `mrp <= current_price`, emit `null` — never show fake negative or inflated discounts).
- Unverified coupon codes are **never** subtracted from `TAC_inr`.

### Strict Condition Segregation
- Active comparisons evaluate **`item_condition == 'new'`** offers as the primary table.
- `'refurbished'` and `'used'` offers appear in a **dedicated segregated tab/list** (`refurbished_and_used`) and NEVER compete directly against `'new'` offers for the "Cheapest New" crown.

---

## 3. Explainable 4-Winner Comparison Engine

For each exact `variant_id`, `GET /api/v1/variants/{id}/compare` computes **4 distinct winners** among active, in-stock, `'new'` offers (with `freshness_tier != 'stale_gt_7d'` by default, unless user opts into stale offers):

| Winner Slot | Deterministic Selection Rule | Tie-Breaker | Transparent Explanation Fields |
|---|---|---|---|
| **1. `cheapest`** | Lowest `TAC_inr` (if any offers have `shipping_unknown=true`, surface a secondary `lowest_listed_price` note without hiding shipping uncertainty!) | Higher `freshness_tier` → higher `reliability_score` | Exact TAC breakdown, shipping status, source timestamp |
| **2. `best_value`** | Highest weighted **Value Score** (0–100, displayed as integer + breakdown bars to avoid false precision) | Lower `TAC_inr` | Component sub-scores + weights JSON |
| **3. `most_reliable`** | Highest `sellers.reliability_score` (must have `reliability_score` recorded) | Lower `TAC_inr` → better return policy days | Reliability score basis, return window, seller type |
| **4. `within_budget`** | Highest `best_value` score where `TAC_inr <= budget_cap_inr` (only computed when `budget_cap` query param or profile budget supplied) | Lower `TAC_inr` | Headroom remaining (`budget_cap - TAC_inr`) |

### Configurable Default `best_value` Weights (Sum = 1.00)
| Criterion | Default Weight | Scoring Logic (Deterministic) |
|---|---|---|
| **Price Competitiveness** | `0.40` | Normalized inverse distance between this offer's `TAC` and the best/worst active offer for the same variant |
| **Seller Reliability** | `0.25` | `sellers.reliability_score` normalized `0..1` (neutral `0.50` flagged if unrated) |
| **Freshness & Provenance** | `0.15` | `live=1.00`, `recent_24h=0.80`, `aging_7d=0.45`, `community_verified=0.60`, `stale_gt_7d=0.20` |
| **Warranty & Return Policy** | `0.10` | Tiered by `return_policy_days` (0d=0.2, 7d=0.6, 10–15d=0.85, 30d+=1.0) |
| **Availability & Shipping Clarity** | `0.10` | `in_stock` + known shipping = `1.0`, `in_stock` + unknown shipping = `0.7`, `low_stock` = `0.5` |

*Future Phases (5 & 7)* cleanly extend this table with review credibility (`S5`) and compatibility (`S7`) without rewriting Phase 4's core interface.

---

## 4. Diagram 1 — Price Collection & Normalization Pipeline

```mermaid
flowchart LR
    Raw["RawProviderOffer\n(amount, currency, mrp, stock,\nshipping?, url, condition)"] --> San["Strip HTML & Canonicalize URL\n(keep affiliate URL separately)"]
    San --> Cond["Condition Classifier\n('new' | 'refurbished' | 'used')"]
    Cond --> FX{"currency == 'INR'?"}
    FX -- "Yes" --> TAC["Compute TAC_inr (Decimal)\nFlag shipping_unknown if NULL"]
    FX -- "No" --> Convert["Apply Dated FX Snapshot\nPreserve native amount+currency"]
    Convert --> TAC
    TAC --> Disc["Compute Discount\n(only if mrp > current_price)"]
    Disc --> State["Assign price_state &\nfreshness_tier vs live_ttl_minutes"]
    State --> Conflict{"Conflicts w/ existing source\nor >45% 1-day jump?"}
    Conflict -- "Yes" --> LogC["Write offer_conflict_logs\n(retain both source provenances)"]
    Conflict -- "No" --> Upsert["Upsert offers Row"]
    LogC --> Upsert
    Upsert --> Hist{"Price/Stock changed OR\n>= 6h since last snapshot?"}
    Hist -- "Yes" --> Append["Append Immutable price_history Row"]
    Hist -- "No" --> SkipH["Skip Redundant Snapshot"]
```

---

## 5. Diagram 2 — Price Freshness & Offer Lifecycle

```mermaid
stateDiagram-v2
    [*] --> Live : Authorized API or Feed ingested within live TTL
    [*] --> CommunityVerified : Verified student report submitted
    [*] --> Cached : Snapshot feed ingested with TTL 0

    Live --> Cached : Age exceeds live TTL (recent 24h to aging 7d to stale)
    Cached --> Live : Fresh authorized API refresh succeeds
    Live --> Unavailable : Out of stock, past expiry, or offer removed
    Cached --> Unavailable : Out of stock or past expiry
    CommunityVerified --> Unavailable : Past 14-day community expiry without re-confirm
    CommunityVerified --> CommunityVerified : Additional student confirms price
    Unavailable --> Live : Restocked and refreshed via authorized API
```

---

## 6. Diagram 3 — Price Comparison & Ranking Flow

```mermaid
flowchart TD
    Offers["All Offers for Exact variant_id"] --> ActiveFilter["Filter: is_active=true\nAND availability != out_of_stock"]
    ActiveFilter --> CondSplit{"item_condition == 'new'?"}
    CondSplit -- "No (refurbished or used)" --> UsedBucket["Segregated Bucket:\nrefurbished_and_used[]"]
    CondSplit -- "Yes" --> StaleSplit{"freshness_tier == 'stale_gt_7d'?"}
    StaleSplit -- "Yes" --> StaleBucket["Separate Stale Notice List\n(excluded from default winners)"]
    StaleSplit -- "No" --> Score["Score Each Active New Offer\n(TAC + Reliability + Freshness +\nReturn Policy + Stock Clarity)"]
    Score --> W1["Winner 1: cheapest\n(Lowest TAC_inr)"]
    Score --> W2["Winner 2: best_value\n(Highest Weighted Score)"]
    Score --> W3["Winner 3: most_reliable\n(Highest reliability_score)"]
    Score --> W4["Winner 4: within_budget\n(Best Value where TAC <= budget_cap)"]
    W1 --> Out["CompareResponse JSON\n(+ provenance, freshness, disclosures)"]
    W2 --> Out
    W3 --> Out
    W4 --> Out
    UsedBucket --> Out
    StaleBucket --> Out
```

---

## 7. Honest Price History Rules

1. **Append-Only**: Never overwrite prior rows in `price_history`.
2. **No Synthetic Backfill**: A newly added product with 1 observation displays **"1 verified observation — trend unavailable yet"**, NOT a fabricated 30-day flat line.
3. **Explicit Gaps**: When consecutive observations are separated by > 48 hours, the chart DTO returns `gap_after: true` (or `null` gap markers for Recharts `connectNulls={false}`).
4. **Separate Series**: Filter history by `item_condition` (`new` default) and optionally `seller_id` or `source_type` so `community_verified` observations never distort official API min/max cards.
5. **Summary Statistics**: Always return `observation_count`, `first_observed_at`, `last_observed_at`, `min_observed_inr`, `max_observed_inr`, and `median_observed_inr` scoped strictly to the selected condition & date window.
