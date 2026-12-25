# InsightEd — Phase 4C Four-Winner Comparison Algorithm

**Document Status**: Formally Closed (`PASS`) — Accepted at commit `79e12e9c5e06f0a9819e8ea343a34db1d76e83f8`  
**Date**: `2026-12-25`  
**Closure Summary**: `C-14` (`d8c4b21`) and `CB-01`–`CB-09` (`fa8070c`, `79e12e9`) resolved · `0` CRITICAL/HIGH/MEDIUM · `CB-10`, `CB-11`, `CB-12` deferred as non-blocking LOW observations · `135 passed` backend tests · Ruff & strict mypy clean · `58` tables @ `20261224_0006` · `0/11` providers enabled · `main` @ `50bcea1` · `R-19` retained **HIGH**.

---

## 1. Selection Pipeline Flowchart

```mermaid
flowchart TD
    In["All Offers for Exact variant_id"] --> Dyn["Recompute dynamic price_state\n& freshness_tier vs now()"]
    Dyn --> Active{"is_active AND\navailability in (in_stock, limited_stock)\nAND price_state != unavailable?"}
    Active -- "No" --> Drop["Exclude from active winners"]
    Active -- "Yes" --> Cond{"item_condition == 'new'?"}
    Cond -- "No (refurbished / used)" --> Used["refurbished_and_used[]\n(strictly segregated)"]
    Cond -- "Yes" --> Anom{"anomaly_flagged?"}
    Anom -- "Yes" --> DropAnom["Excluded + notice added"]
    Anom -- "No" --> Stale{"freshness_tier == stale_gt_7d\nAND NOT include_stale?"}
    Stale -- "Yes" --> StaleB["stale_offers[]\n(excluded from winners)"]
    Stale -- "No" --> Score["Score Evidenced Criteria Only\n(Dynamic Weight Renormalization)"]
    Score --> W1["Winner 1: cheapest\n(shipping_unknown == false)"]
    Score --> W2["Winner 2: best_value\n(highest renormalized score)"]
    Score --> W3["Winner 3: most_reliable\n(evidence basis + score >= 0.600)"]
    Score --> W4["Winner 4: within_budget\n(best_value <= budget_cap_inr)"]
```

---

## 2. Criterion Definitions & Base Weights (Sum = `1.00`)

| Criterion Key | Base Weight | Evidenced When | Deterministic Sub-Score (`Decimal` in `[0, 1]`) |
|---|---:|---|---|
| **`price_competitiveness`** | `0.40` | `base_known_cost_inr` exists (uses `comparable_total_inr` when all compared offers confirm shipping, else `base_known_cost_inr` with notice) | Single offer: `1.00`; multiple offers: `(max_cost - cost) / (max_cost - min_cost)` (`1.00` if `max_cost == min_cost`) |
| **`seller_reliability`** | `0.25` | `sellers.reliability_score IS NOT NULL AND reliability_evidence_basis IS NOT NULL` | `sellers.reliability_score` (`0.000..1.000`). **If NULL: excluded from denominator (ZERO `0.50` imputation!)** |
| **`freshness_provenance`** | `0.15` | Always evidenced | `live_lt_15m = 1.00`, `recent_24h = 0.80`, `community_verified = 0.60`, `aging_7d = 0.45`, `stale_gt_7d = 0.20` |
| **`return_policy`** | `0.10` | `sellers.return_policy_days IS NOT NULL` | `>=30d = 1.00`, `10..29d = 0.85`, `7..9d = 0.60`, `1..6d = 0.40`, `0d = 0.20`. **If NULL: excluded from denominator** |
| **`stock_shipping_clarity`** | `0.10` | Always evidenced | `in_stock` + known shipping = `1.00`; `in_stock` + unknown shipping = `0.60`; `limited_stock` + known shipping = `0.50`; `limited_stock` + unknown shipping = `0.30` |

### Dynamic Weight Renormalization Formula (Zero Missing-Evidence Fabrication)
For offer `o`, let `E(o)` be the subset of criteria with verified evidence:
```text
total_evidenced_weight = sum(base_weight[k] for k in E(o))
effective_weight[k]    = base_weight[k] / total_evidenced_weight    (for k in E(o))
best_value_score       = sum(effective_weight[k] * sub_score[k] for k in E(o))
score_int              = int((best_value_score * 100).quantize(Decimal("1"), ROUND_HALF_UP))
evidence_coverage_pct  = int((total_evidenced_weight * 100).quantize(Decimal("1"), ROUND_HALF_UP))
missing_criteria       = [k for k in ALL_CRITERIA if k not in E(o)]
```
*Tie-breaker note*: Between two offers with equal `best_value_score`, prefer higher `evidence_coverage_pct` before cost.

---

## 3. Four-Winner Eligibility & Tie-Breaking Rules

| Winner Slot | Hard Eligibility Rules | Primary Key | Tie-Breaker Hierarchy | Empty Result |
|---|---|---|---|---|
| **1. `cheapest`** | Eligible `new`, non-stale, non-anomaly, **`shipping_unknown == false`**, **`comparable_total_inr IS NOT NULL`** | Lowest `comparable_total_inr` | (1) Fresher `freshness_tier`, (2) Higher verified `reliability_score`, (3) Newer `last_verified_at`, (4) Lowest UUID `offer.id` | `null` (`ineligible_reason="no_confirmed_shipping_offers"`); populate `lowest_base_price_unconfirmed_shipping` |
| **2. `best_value`** | Eligible `new`, non-stale, non-anomaly, `evidence_coverage_pct >= 50` (price + freshness + stock/shipping = `65%` always present for valid INR offers) | Highest `best_value_score` | (1) Higher `evidence_coverage_pct`, (2) Lower confirmed `comparable_total_inr` (or `base_known_cost_inr`), (3) Fresher `freshness_tier`, (4) Newer `last_verified_at`, (5) Lowest UUID `offer.id` | `null` if zero eligible `new` offers |
| **3. `most_reliable`** | Eligible `new`, non-stale, non-anomaly, **`reliability_score IS NOT NULL AND reliability_evidence_basis IS NOT NULL AND reliability_score >= 0.600`** | Highest `reliability_score` | (1) Lower confirmed `comparable_total_inr`, (2) Higher `return_policy_days`, (3) Fresher `freshness_tier`, (4) Newer `last_verified_at`, (5) Lowest UUID `offer.id` | `null` (`ineligible_reason="insufficient_reliability_evidence"`) |
| **4. `within_budget`** | Eligible `new`, non-stale, non-anomaly, `budget_cap_inr` provided, **`shipping_unknown == false` AND `comparable_total_inr <= budget_cap_inr`** *(or `base_known_cost_inr <= budget_cap_inr` only when `allow_unconfirmed_shipping=true`)* | Highest `best_value_score` | Same as `best_value` | `null` (`ineligible_reason="no_offer_within_budget"` or `"budget_not_provided"`) |

---

## 4. Worked Numerical Example (Zero-Fabrication Behavior)

Suppose a variant has 3 active `new` offers:
- **Offer A** (`Seller A`, unrated, unknown return policy, `shipping_charge=NULL`, `base=₹400.00`, `live_lt_15m`, `in_stock`):
  - `comparable_total_inr = null` (`shipping_unknown=true`). Excluded from `cheapest` and confirmed `within_budget`.
  - Evidenced criteria: `price_competitiveness (0.40)`, `freshness_provenance (0.15)`, `stock_shipping_clarity (0.10)` → `total_evidenced_weight = 0.65` (`evidence_coverage_pct = 65%`, `missing_criteria = ["seller_reliability", "return_policy"]`).
  - Effective weights: `price=0.6154`, `freshness=0.2308`, `clarity=0.1538`.
  - Sub-scores: `price=1.00`, `freshness=1.00`, `clarity=0.60` → `score = 0.6154*1 + 0.2308*1 + 0.1538*0.60 = 0.9385` → **`94`** (flagged `65% evidence`).
  - Appears in `lowest_base_price_unconfirmed_shipping` (`₹400.00 + shipping unknown`).
- **Offer B** (`Seller B`, verified `reliability_score=0.900`, `return_policy_days=10`, `shipping=₹50.00`, `base=₹420.00`, `comparable_total=₹470.00`, `recent_24h`, `in_stock`):
  - Evidenced criteria: **100%** (`total_evidenced_weight = 1.00`).
  - Qualifies as **`cheapest`** (`₹470.00` confirmed), **`most_reliable`** (`0.900` verified), and **`within_budget`** (if `budget_cap >= ₹470.00`).
- **Offer C** (`Seller C`, refurbished, `₹300.00`):
  - Strictly segregated into `refurbished_and_used[]` — never competes with Offers A or B.
