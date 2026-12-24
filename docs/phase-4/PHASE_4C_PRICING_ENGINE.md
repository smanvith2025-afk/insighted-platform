# InsightEd — Phase 4C Pricing Engine & Normalization Spec

**Document Status**: Planning Only — Zero Code Implemented  
**Date**: `2026-12-24`

---

## 1. Exact Variant Integrity Gate (Hard Prerequisite)

Before `normalizer.py` writes ANY row to `offers` or `price_history`:
1. Verify `seller_product_mappings.match_status == 'exact_match'` **AND** `canonical_variant_id IS NOT NULL` (or verified student community report targeting an existing active, non-deleted `product_variants.id`).
2. `probable_match`, `quarantined`, `insufficient_evidence`, and `rejected` mappings are **strictly blocked** from producing offers or price history points.
3. Preserve `mpn_or_isbn`, `gtin`, `model_number`, `region_code`, and `differentiators` verbatim on the canonical variant — never copy provider labels over canonical variant attributes.

---

## 2. Monetary Precision & FX Normalization

- **Data types**: Python `Decimal` exclusively (zero `float`). INR amounts quantized with `ROUND_HALF_UP` to `Decimal("0.01")`; FX rates stored as `NUMERIC(12,6)`.
- **INR-native offers**: `native_price = selling_price`, `native_currency = "INR"`, `fx_rate_to_inr = NULL`, `fx_source = NULL`, `fx_observed_at = NULL`.
- **Non-INR offers (e.g., USD / EUR)**:
  1. Look up latest `fx_rate_snapshots` row where `base_currency = native_currency AND quote_currency = 'INR' AND is_verified = true`.
  2. **Staleness refusal (`72h` rule)**: If no row exists OR `now() - observed_at > 72 hours` OR `now() > expires_at`, **refuse silent conversion** — return `fx_unavailable=true`, exclude offer from INR comparison winners, and log `currency_mismatch` conflict if an INR offer exists for the same variant.
  3. Otherwise compute `current_price_inr = (native_price * rate).quantize(Decimal("0.01"), ROUND_HALF_UP)`, preserve all FX snapshot fields, and attach notice: `"Converted from {native_currency} using dated FX snapshot ({source_name}, {observed_at}); bank FX markup, customs duties, and GST may apply."`

---

## 3. Tax, Shipping, Discount & Cost Decomposition

Never treat missing values as `₹0.00` or tax-included:

```text
verified_discount_inr = sum(active verified Discount matching variant/brand) or Decimal("0.00")
                        (UNVERIFIED coupons strictly excluded!)

base_known_cost_inr   = current_price_inr
                      + platform_fee_inr          (default 0.00 if disclosed none)
                      + other_charges_inr         (default 0.00 if disclosed none)
                      - verified_discount_inr     (clamped >= 0.00)

comparable_total_inr  = base_known_cost_inr + shipping_charge_inr   IF shipping_charge_inr IS NOT NULL
                      = None                                         IF shipping_charge_inr IS NULL (shipping_unknown=true)
```

- **`tax_status`**:
  - `included`: Provider explicitly states GST/tax included.
  - `excluded`: Provider explicitly states price excludes GST/tax (adds notice *"Tax excluded — final checkout price will be higher"*).
  - `unknown`: Provider did not disclose tax treatment (never silently assumed `included`).
- **Discounts**:
  - `discount_amount_inr = mrp_inr - current_price_inr` **only when** `mrp_inr IS NOT NULL AND mrp_inr > current_price_inr`; else `None`.
  - `discount_pct = ((mrp_inr - current_price_inr) / mrp_inr * 100).quantize(Decimal("0.1"), ROUND_HALF_UP)` (capped `<= Decimal("99.9")`; `None` if `mrp_inr <= current_price_inr`).

---

## 4. Price-State & Freshness Lifecycle

```mermaid
stateDiagram-v2
    [*] --> live : "Authorized source, age <= live_ttl_minutes, in_stock/limited_stock"
    [*] --> cached : "Authorized source, age > live_ttl_minutes OR live_ttl_minutes == 0"
    [*] --> community_verified : "Verified student report (never overwrites API offer)"
    live --> cached : "now() - last_verified_at > live_ttl_minutes"
    cached --> live : "Fresh authorized observation received"
    live --> unavailable : "out_of_stock, discontinued, or now() > expires_at"
    cached --> unavailable : "out_of_stock, discontinued, or now() > expires_at"
    community_verified --> unavailable : "now() - last_verified_at > 14 days"
    unavailable --> live : "Restocked fresh authorized observation"
```

**Dynamic Read-Time Evaluation**: Even before `sweep_expired_offers` runs, `compute_effective_state(offer, provider_ttl_minutes, now)` evaluates:
- If `not offer.is_active` OR `offer.availability in ('out_of_stock','discontinued')` OR `(offer.expires_at and now > offer.expires_at)` → `("unavailable", "unavailable")`.
- Else if `source_type == 'community_verified'` → `("community_verified", age_bucket)` (or `"unavailable"` after `14 days`).
- Else if `provider_ttl_minutes > 0 AND age <= provider_ttl_minutes` → `("live", "live_lt_15m")`.
- Else → `("cached", age_bucket)` where `age_bucket` is `recent_24h` (`<= 24h`), `aging_7d` (`<= 7d`), or `stale_gt_7d` (`> 7d`).

*(Guaranteed invariant: a `cached` or `stale_gt_7d` price can NEVER be returned as `price_state="live"`.)*

---

## 5. Multi-Source Conflict & Anomaly Detection

| Condition | `conflict_type` | Threshold | Action |
|---|---|---|---|
| **Single-offer price jump** | `price_jump_anomaly` | `abs(new - prev) / prev > 0.45` within `24h` | Set `offer.anomaly_flagged = true`, write `offer_conflict_logs` (`pending_review`), suppress from comparison winners & price alerts until admin resolves |
| **Cross-source price disagreement** | `price_disagreement` | `abs(a - b) / min(a, b) > 0.05` same variant/seller | Retain both `source_provenance` IDs in `offer_conflict_logs`; prefer fresher `official_api` over `community_verified` |
| **Stock disagreement** | `stock_disagreement` | One source `in_stock`, another `out_of_stock` within `1h` | Write `offer_conflict_logs` (`pending_review`), prefer fresher `official_api` |
| **Currency mismatch** | `currency_mismatch` | Same offer ref changes currency or FX snapshot `> 72h` stale | Log conflict, refuse silent conversion |
