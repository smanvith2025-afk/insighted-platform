# InsightEd — Phase 4C API Contracts (`/api/v1`)

**Document Status**: Synced Against Live OpenAPI Schema (`47` Phase 4A–E routes; 4C-F Awaiting Independent Read-Only Audit)  
**Date**: `2026-12-25`  
**Conventions**: FastAPI + Pydantic v2 (`extra="forbid"`), `{"data": ..., "meta": ...}` envelope, RFC 7807 errors, UUIDv7 IDs, ISO 8601 UTC timestamps, **`Authorization: Bearer <JWT>`** matching live Phase 3/4A/4B backend (`get_current_user`, `require_roles("platform_admin")`).

---

## 1. Public & Verified-Student Offer / Comparison / History Endpoints (`S4`)

### 1.1 `GET /api/v1/variants/{variant_id}/offers`
- **Auth**: Optional (public read).
- **Query Params**: `condition` (`new|refurbished|used|all`, default `new`), `include_unavailable` (bool, default `false`), `include_stale` (bool, default `false`), `sort` (`tac_asc|base_price_asc|reliability_desc|freshness_desc`, default `tac_asc`), `page` (`>= 1`, default `1`), `page_size` (`1..50`, default `20`).
- **Response (`200`)**: `data: OfferDTO[]`, `meta: { page, page_size, total, total_pages, variant_id, currency: "INR", notices[] }`.
  - `OfferDTO`: `id`, `variant_id`, `seller { id, name, seller_type, domain, reliability_score, reliability_evidence_basis, return_policy_days }`, `current_price_inr`, `native_price`, `native_currency`, `fx_snapshot { rate, source_name, observed_at, disclaimer } | null`, `mrp_inr`, `discount_amount_inr`, `discount_pct`, `shipping_charge_inr` (nullable), `shipping_unknown`, `platform_fee_inr`, `other_charges_inr`, `tax_status` (`included|excluded|unknown`), `base_known_cost_inr`, `comparable_total_inr` (nullable when `shipping_unknown=true`), `item_condition`, `availability`, `stock_quantity`, `price_state`, `freshness_tier`, `anomaly_flagged`, `source_type`, `seller_url`, `confirmation_count`, `last_verified_at`, `expires_at`.
- **Errors**: `404` unknown variant, `422` invalid params, `429`. **Rate Limit**: `40 req/min` per IP.

### 1.2 `GET /api/v1/variants/{variant_id}/compare`
- **Auth**: Optional (public read).
- **Query Params**: `budget_cap_inr` (Decimal `> 0`, optional), `include_stale` (bool, default `false`), `allow_unconfirmed_shipping` (bool, default `false`).
- **Response (`200`)**:
  ```json
  {
    "data": {
      "variant_id": "019...",
      "winners": {
        "cheapest": { "offer": "...", "ineligible_reason": null },
        "best_value": { "offer": "...", "score_int": 84, "evidence_coverage_pct": 90, "effective_weights": {}, "component_scores": {}, "missing_criteria": [] },
        "most_reliable": null,
        "within_budget": null
      },
      "lowest_base_price_unconfirmed_shipping": null,
      "ineligible_reasons": { "most_reliable": "insufficient_reliability_evidence" },
      "active_new_offers": [],
      "refurbished_and_used": [],
      "stale_offers": [],
      "weights_used": { "price_competitiveness": "0.40", "seller_reliability": "0.25", "freshness_provenance": "0.15", "return_policy": "0.10", "stock_shipping_clarity": "0.10" },
      "notices": []
    },
    "meta": { "request_id": "...", "currency": "INR", "cache_status": "miss", "generated_at": "..." }
  }
  ```
- **Errors**: `400` negative budget, `404` unknown variant, `422`, `429`. **Rate Limit**: `40 req/min` per IP.

### 1.3 `GET /api/v1/variants/{variant_id}/price-history`
- **Auth**: Optional (public read).
- **Query Params**: `range` (`30d|90d|180d|all`, default `90d`), `condition` (`new|refurbished|used`, default `new`), `seller_id` (UUID?), `source_type` (str?).
- **Response (`200`)**: `{ variant_id, range, condition, series: PricePointDTO[], summary: { observation_count, distinct_days, first_observed_at, last_observed_at, min_observed_inr, max_observed_inr, median_observed_inr, trend_direction, price_percentile }, has_sufficient_data: bool, downsampled: bool, gap_notice: str | null }`.
  - Each `PricePointDTO`: `id`, `observed_at`, `record_kind`, `supersedes_history_id`, `amount_inr`, `native_amount`, `native_currency`, `shipping_charge_inr`, `tax_status`, `availability`, `price_state`, `source_type`, `seller_id`, `gap_after: bool`.
- **Errors**: `404`, `422`, `429`. **Rate Limit**: `60 req/min` per IP.

### 1.4 `POST /api/v1/offers/community-report`
- **Auth**: Required (`Bearer JWT`), **Verified Student only** (`user.verification_status == "verified"`).
- **Request**: `{ variant_id: UUID, seller_name: str (2..180), seller_url: https URL, observed_price_inr: Decimal (>0), mrp_inr?: Decimal, shipping_charge_inr?: Decimal, tax_status?: "included"|"excluded"|"unknown" (default "unknown"), item_condition: "new"|"refurbished"|"used", availability: "in_stock"|"limited_stock"|"out_of_stock", note?: str (max 240) }`.
- **Response (`201`)**: `{ offer_id, price_state: "community_verified", confirmation_count: int, anomaly_flagged: bool, conflict_log_id: UUID | null }`.
- **Errors**: `400` disallowed/private URL, `401`, `403` unverified student, `404` unknown variant, `422`, `429`, `503` (fail-closed). **Rate Limit**: `5 req/min` & `10 req/day` per user (fail-closed).

---

## 2. Budget, EMI, Watchlist, Price Alert & Notification Endpoints (`S10` / `S12`)

### 2.1 `GET /api/v1/budget/emi-calculate`
- **Auth**: Public stateless calculation.
- **Query Params**: `item_price_inr` (Decimal `100..1000000`), `down_payment_inr` (Decimal `>= 0`, default `0`), `annual_rate_pct` (Decimal `0..48`, default `0`), `tenure_months` (int `1..60`), `processing_fee_inr` (Decimal `>= 0`, default `0`), `fee_gst_pct` (Decimal `0..28`, default `18`).
- **Response (`200`)**: `{ emi_mode: "zero_interest"|"standard_reducing_balance", item_price_inr, down_payment_inr, financed_principal_inr, annual_rate_pct, tenure_months, monthly_emi_inr, total_interest_inr, processing_fee_inr, fee_gst_inr, total_fees_with_gst_inr, total_payable_inr, effective_cost_vs_cash_inr, effective_annualized_cost_pct, schedule_preview: MonthRow[], disclaimer }`.
- **Errors**: `422` (`down_payment_inr >= item_price_inr` or out-of-range), `429`. **Rate Limit**: `60 req/min` per IP.

### 2.2 `GET /api/v1/budget/semesters` & `GET / PUT / DELETE /api/v1/budget/semester/{semester_number}`
- **Auth**: Required (`Bearer JWT`, owner-only).
- **Path**: `semester_number` (`1..10`).
- **PUT Request**: `{ total_cap_inr: Decimal (>= 0), category_allocations?: dict[str, Decimal] }`.
- **Response (`200` / `204` on DELETE)**: `{ semester_number, total_cap_inr, currency: "INR", category_allocations }`.
- **Errors**: `401`, `404` unknown semester, `422` (including `category_allocations` sum overflow per `CD-01`), `429`, `503` (fail-closed on write). **Rate Limit**: `60 write req/min` per IP (`fail_closed_on_outage=True`).

### 2.3 `GET /api/v1/budget/shopping-plan`
- **Auth**: Required (`Bearer JWT`, owner-only).
- **Query Params**: `semester_number` (int? `1..10`, defaults to student's active semester), `budget_cap_inr` (Decimal? override), `mandatory_only` (bool, default `false`).
- **Response (`200`)**: `{ semester_number, budget_cap_inr, total_confirmed_tac_inr, total_unconfirmed_shipping_base_inr, remaining_budget_inr, items_priced: PlannerItemDTO[], items_unpriced: PlannerItemDTO[], items_unlinked_to_catalog: PlannerItemDTO[], items_owned_excluded: int, warnings: string[] }`.
- **Errors**: `401`, `404` onboarding incomplete, `422`, `429`. **Rate Limit**: `60 req/min` per user.

### 2.4 `GET / POST / PATCH / DELETE /api/v1/watchlist` & `/watchlist/{variant_id}`
- **Auth**: Required (`Bearer JWT`, owner-only; IDOR returns `404`).
- **Limits**: Max `100` items/student (`409` when exceeded).
- **POST Body**: `{ variant_id: UUID, target_budget_inr?: Decimal (>0), notes?: str (max 300) }`.
- **PATCH Body**: `{ target_budget_inr?: Decimal | null, notes?: str | null }`.
- **GET Query**: `under_target_only` (bool), `sort` (`created_at_desc|delta_asc`), `page` (`>= 1`), `page_size` (`1..50`, default `20`).
- **Errors**: `401`, `404`, `409` duplicate or cap reached, `422`, `429`, `503` (fail-closed on write). **Rate Limit**: `60 read / 30 write req/min`.

### 2.5 `GET / POST /api/v1/price-alerts` & `PATCH / DELETE /api/v1/price-alerts/{alert_id}`
*(Note: No single-resource `GET /api/v1/price-alerts/{alert_id}` route exists; clients list/filter via `GET /api/v1/price-alerts` with `is_active`, `variant_id`, `page`, `page_size` `1..50`.)*
- **Auth**: Required (`Bearer JWT`, owner-only; IDOR returns `404`).
- **Limits**: Max **`25` active** and **`100` total** alerts/student (`409` when exceeded, enforced under `price_alert_cap` advisory lock per `CE-03`).
- **POST Body**: `{ variant_id: UUID, item_condition: "new"|"refurbished"|"used" (default "new"), target_price_inr?: Decimal (>0), drop_pct_threshold?: Decimal (1..90), cooldown_hours: int (6..168, default 24), channel_in_app: bool (default true), channel_email: bool (default false), is_active: bool (default true) }`. *(At least one threshold required; `baseline_price_inr` snapshotted from current eligible offer if `drop_pct_threshold` set, else returns `400` if no baseline price exists.)*
- **Errors**: `400` missing threshold or missing baseline price, `401`, `404`, `409` cap reached, `422`, `429`, `503` (fail-closed on write). **Rate Limit**: `60 write req/min` per IP (`fail_closed_on_outage=True`).

### 2.6 `GET /api/v1/notifications`, `POST /{notification_id}/read`, `POST /read-all`
- **Auth**: Required (`Bearer JWT`, owner-only; IDOR returns `404`).
- **GET Query**: `unread_only` (bool), `notif_type` (str?), `page`, `page_size` (`1..50`, default `20`).
- **Response (`200`)**: `{ items: NotificationDTO[], unread_count: int }`.
- **Errors**: `401`, `404`, `429`. **Rate Limit**: `60 read / 30 write req/min`.

---

## 3. Administrative Endpoints (`platform_admin` Only, Fail-Closed Rate Limits)

### 3.1 `POST /api/v1/admin/data-quality/conflicts/{conflict_id}/resolve`
*(Pairs with already-implemented `GET /api/v1/admin/data-quality/conflicts` in `discovery/router.py:276`.)*
- **Auth**: `platform_admin` (`Bearer JWT`).
- **Body**: `{ resolved_status: "confirmed"|"dismissed", resolution_note?: str (max 500), clear_offer_anomaly?: bool (default false) }`.
- **Concurrency**: `SELECT ... FOR UPDATE` on conflict row (`409` if already resolved); writes `audit_logs`.
- **Rate Limit**: `30 req/min` (fail-closed).

### 3.2 `GET / POST /api/v1/admin/pricing/fx-rates`
- **Auth**: `platform_admin` (`Bearer JWT`).
- **POST Body**: `{ base_currency: CHAR(3), quote_currency: "INR", rate: Decimal (>0), source_name: str, source_url?: https URL, observed_at: datetime, expires_at: datetime, is_verified: bool }`.
- **Purpose**: Explicit manual/authorized FX snapshot entry while external FX APIs remain disabled. Writes `audit_logs` and invalidates `cache:fx:{base_currency}:INR`.
- **Rate Limit**: `60 read / 20 write req/min` (fail-closed).

### 3.3 `POST /api/v1/admin/pricing/price-history/{history_id}/correct` & `/retract`
- **Auth**: `platform_admin` (`Bearer JWT`).
- **Purpose**: Append immutable `correction` or `retraction` rows linked via `supersedes_history_id` (serialized by `FOR UPDATE` + advisory lock; original row untouched; cycle/depth & identity boundaries enforced). Writes `audit_logs`.
- **Rate Limit**: Fail-closed admin write limiter.

### 3.4 Phase 4C-F API Contract Audit Notes (Deferred Untouched)
- `GET /api/v1/budget/shopping-plan` returns HTTP `400` on negative `budget_cap_inr` (tracked under deferred LOW `CD-05`).
- Authenticated budget routes `Cache-Control: private, no-store` header consistency remains under deferred LOW `CD-05`.
- `pricing/router.py` references deprecated `status.HTTP_422_UNPROCESSABLE_ENTITY` (sole pytest deprecation warning, deferred LOW `CB-11`).
- `GET /api/v1/variants/{variant_id}/compare` explicitly retains `price_state="community_verified"` / `source_type="community_verified"` labels (`freshness_provenance=0.60` per accepted `PHASE_4C_COMPARISON_ALGORITHM.md`); `history`, `planner`, and `price_alerts` strictly isolate/exclude community observations.
