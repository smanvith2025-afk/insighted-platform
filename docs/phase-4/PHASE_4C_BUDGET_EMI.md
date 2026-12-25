# InsightEd — Phase 4C Deterministic EMI & Budget Planner

**Document Status**: Formally Accepted (`PASS`) — Accepted at commit `393d4d2758cb0d48bcba931de2ffc5ca72074155`  
**Date**: `2026-12-25`  
**Acceptance Summary**: **PHASE 4C-D: ACCEPTED** · `CD-01`–`CD-04` independently verified **RESOLVED** · `0` new CRITICAL/HIGH/MEDIUM/LOW defects · `165 passed`, Ruff & strict mypy (`135` source files) clean · EMI numerical & boundary verification passed · `58` tables @ `20261224_0006`, all `6` Docker services healthy, `0/11` providers enabled, clean working tree, `main` untouched @ `50bcea1` · Retained deferred LOW: `CD-05`, `CB-10`–`CB-12`, `CC-08`–`CC-09` · `R-19` remains **HIGH**.  
**Implementation**: `backend/app/modules/budget/{emi,planner,repository,schemas,service,router}.py` (+ DPDP budget purge compatibility hook in `auth_profiles/service.py`)  
**Database Migration**: Reuses `#32 budgets` and `semesters (1..10)` @ `20261224_0006` (`58` application tables; zero new migrations)

---

## 1. Deterministic EMI Calculator (`GET /api/v1/budget/emi-calculate`, Feature `#16`)

All calculations use Python `Decimal` (`prec = 28`, quantized to `Decimal("0.01")` via `ROUND_HALF_UP`). Zero floating-point arithmetic.

### Inputs & Validation Bounds (`422` on Invalid)
| Parameter | Bounds | Default | Notes |
|---|---|---|---|
| `item_price_inr` | `100.00 .. 1,000,000.00` | Required | Cash price of item/cart |
| `down_payment_inr` | `0.00 .. < item_price_inr` | `0.00` | Reject `>= item_price_inr` |
| `annual_rate_pct` | `0.00 .. 48.00` | `0.00` | `0` selects `zero_interest` mode |
| `tenure_months` | `1 .. 60` (int) | Required | Monthly installments |
| `processing_fee_inr` | `0.00 .. 50,000.00` | `0.00` | Upfront bank/merchant fee |
| `fee_gst_pct` | `0.00 .. 28.00` | `18.00` | Indian GST rate on processing fee |

All min/max bounds are enforced against raw unrounded `Decimal` inputs before quantization (e.g., `99.995`, `1000000.004`, `50000.004`, `48.004`, and `28.004` are rejected with `422`). Positive `annual_rate_pct` values below `0.005%` (which would round to `0.00%`) are rejected with `422` rather than silently downgrading to `zero_interest`. Signed zero (`-0.00`) is normalized to `0.00` before serialization.

### Exact Formulas
```text
financed_principal_inr = item_price_inr - down_payment_inr
fee_gst_inr            = round2(processing_fee_inr * fee_gst_pct / 100)
total_fees_with_gst    = processing_fee_inr + fee_gst_inr

IF annual_rate_pct == 0:
    emi_mode        = "zero_interest"
    monthly_emi_inr = round2(financed_principal_inr / tenure_months)
ELSE:
    emi_mode        = "standard_reducing_balance"
    r               = annual_rate_pct / 1200                    (high-precision Decimal)
    factor          = (1 + r) ** tenure_months
    monthly_emi_inr = round2(financed_principal_inr * r * factor / (factor - 1))
```

### Amortization Schedule & Last-Month Paisa Reconciliation
For months `m = 1 .. tenure_months`:
- `interest_m = round2(opening_balance * r)` (`0.00` in `zero_interest` mode)
- If `m < tenure_months`: `principal_m = monthly_emi_inr - interest_m`, `payment_m = monthly_emi_inr`
- If `m == tenure_months`: **`principal_m = opening_balance`**, `payment_m = principal_m + interest_m` (guarantees **`sum(principal_m) == financed_principal_inr` identically with zero rounding drift!**)
- `closing_balance = opening_balance - principal_m`

### Derived Summary Outputs
- `total_interest_inr = sum(interest_m)`
- `total_payable_inr = down_payment_inr + sum(payment_m) + total_fees_with_gst`
- `effective_cost_vs_cash_inr = total_payable_inr - item_price_inr` *(exposes hidden fees/GST even on "0% No-Cost EMI"!)*
- `effective_annualized_cost_pct = round2((effective_cost_vs_cash_inr / financed_principal_inr) * (12 / tenure_months) * 100)` *(simple educational indicator; clearly labeled approximate vs bank IRR)*
- **Mandatory Disclaimer**: `"Educational estimate only — not a lender or bank offer. Verify exact APR, foreclosure charges, merchant discounts, and GST on interest/fees directly with your issuer before applying."`

---

## 2. Semester Budget & Shopping Planner (`S10`, Feature `#17`)

### Data Sources (Zero Duplication)
- `budgets` (`#32`): student's semester cap (`UNIQUE (user_id, semester_number)`).
- `student_checklist_items` (`S2`): student's own academic checklist statuses (`needed|owned|planned|rented|purchased|skipped`).
- `academic_resources` (`S2`): linked via nullable `product_id` (NOT `variant_id`).
- `S4` active `new` offers: best confirmed `comparable_total_inr` across product's canonical variants (or `base_known_cost_inr` flagged `shipping_unknown=true`).

### Strict Four-Bucket Partitioning (Never Count Missing Prices as ₹0)
| Bucket | Inclusion Rule | Contributes To |
|---|---|---|
| **`items_owned_excluded`** | Checklist status in `('owned','purchased','rented','skipped')` | Excluded count only |
| **`items_unlinked_to_catalog`** | Active checklist item where `academic_resources.product_id IS NULL` | Unlinked count + warning (never ₹0) |
| **`items_unpriced`** | Linked `product_id` with **zero** eligible active `new` offers | Unpriced count + warning (never ₹0) |
| **`items_priced`** | Linked `product_id` with ≥ 1 eligible active `new` offer (selects lowest confirmed `comparable_total_inr`; if none confirm shipping, lowest `base_known_cost_inr` flagged `shipping_unknown=true`) | `total_confirmed_tac_inr` (confirmed only) OR `total_unconfirmed_shipping_base_inr` |

```text
remaining_budget_inr = budget_cap_inr - total_confirmed_tac_inr   (when budget_cap_inr provided)
minimum_known_spend  = total_confirmed_tac_inr + total_unconfirmed_shipping_base_inr
over_budget          = (total_confirmed_tac_inr > budget_cap_inr) OR (minimum_known_spend > budget_cap_inr)
```
Offer selection strictly prefers official verified offers over `community_verified` offers before comparing offer tier (`confirmed` → `unconfirmed_shipping` → `tax_excluded`), lowest price, freshness tier, verification timestamp, and deterministic UUID order.

Response always emits explicit warning whenever:
- `len(items_unpriced) > 0`, `len(items_unlinked_to_catalog) > 0`, or `total_unconfirmed_shipping_base_inr > 0`;
- confirmed delivered costs alone exceed `budget_cap_inr`;
- confirmed delivered costs plus known unconfirmed base costs exceed `budget_cap_inr` (explicitly noting that final affordability remains uncertain); or
- known prices are within `budget_cap_inr`, but unpriced/unlinked/unconfirmed items prevent a definitive affordability conclusion.

*Deferred LOW observation*: `CD-05` (`shopping-plan` `400` vs `422` inconsistency on invalid `budget_cap_inr`, `Cache-Control` headers on authenticated budget routes, minor API-contract doc sync, and DPDP test audit-row cleanup) remains deferred and non-blocking.
