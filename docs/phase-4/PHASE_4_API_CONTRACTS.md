# InsightEd — Phase 4 API Contracts (`/api/v1`)

**Document Status**: Checkpoint 4A & 4B Endpoints Implemented (Catalog, Spec Compare, Identity Resolve, Quarantine, Conflicts, and Admin Providers/Sync/Partner Import); 4C Offer/Compare/History/Budget/Alert Endpoints Remain Planned  
**Date**: `2026-12-24`  
**Conventions**: FastAPI + Pydantic v2, RFC 7807-style structured errors (`{"error": {"code": "...", "message": "...", "details": ...}}`), UUIDv7 IDs, ISO 8601 UTC timestamps, cursor/offset pagination (`page`, `page_size` max `50`), existing Phase 3 auth (HttpOnly JWT cookie + dual CSRF for state-changing requests).

> **Universal Rate Limit & R-19 Note**: Rate limits use existing Redis sliding-window limiter (`app/core/rate_limit.py`). Auth/write/admin routes preserve fail-closed enforcement in staging/production (`R-19` remains **HIGH** until HA/alerting/WAF are deployed).

---

## 1. Public Discovery & Catalog Endpoints (`S3` / `S6`)

### 1.1 `GET /api/v1/products/search`
- **Method & Path**: `GET /api/v1/products/search`
- **Authentication**: Optional (attaches S2 academic relevance boost when authenticated).
- **Authorization**: Public catalog only; zero student PII ever leaked in response or cache key.
- **Request Schema (Query)**: `q` (str, max 200), `category_slug` (str?), `brand_slug` (str?), `min_price_inr` (Decimal?), `max_price_inr` (Decimal?), `condition` (`new|refurbished|used`, default `new`), `price_state` (`live|cached|community_verified|any`), `in_stock_only` (bool, default `false`), `exam_allowed` (bool? — calculator facet), `academic_context` (bool, default `true`), `include_demo` (bool, default `true` in dev / config-controlled in prod).
- **Response Schema (`200`)**: `{ items: ProductSearchCard[], parsed_filters: ParsedFilterEcho, facets: { categories, brands, price_range_inr }, total: int, page: int, page_size: int, data_notices: string[] }`. Each card includes `default_variant_id`, `best_offer_summary` (`tac_inr`, `currency`, `price_state`, `freshness_tier`, `last_verified_at`, `shipping_unknown`), `is_demo_seed`, and `academic_badge` (when authenticated).
- **Pagination**: `page` (≥ 1, default `1`), `page_size` (`1..50`, default `20`).
- **Filtering**: Category, brand, price range (on active `new` TAC), availability, condition, `exam_allowed`, `price_state`.
- **Sorting**: `relevance` (default), `price_asc`, `price_desc`, `freshness_desc`, `academic_first` (auth only).
- **Errors**: `400` invalid filter range (`min_price > max_price`), `422` schema error, `429` rate limited.
- **Rate Limit**: `60 req/min` per IP (anon) / `120 req/min` per user.

### 1.2 `GET /api/v1/products/categories`
- **Method & Path**: `GET /api/v1/products/categories`
- **Authentication**: Public. **Authorization**: Public read.
- **Request Schema**: Query `parent_id` (UUID?), `include_counts` (bool, default `true`).
- **Response Schema (`200`)**: `{ items: CategoryTreeNode[] }` including `id`, `slug`, `name`, `parent_id`, `spec_schema_json`, `product_count`.
- **Pagination**: Full tree (bounded small catalog < 200 categories) or `page`/`page_size`.
- **Filtering**: By `parent_id`. **Sorting**: `display_order ASC, name ASC`.
- **Errors**: `404` if `parent_id` not found, `429`. **Rate Limit**: `120 req/min` per IP.

### 1.3 `GET /api/v1/products/brands`
- **Method & Path**: `GET /api/v1/products/brands`
- **Authentication**: Public. **Authorization**: Public read.
- **Request Schema**: Query `q` (str? prefix/trigram), `category_slug` (str?).
- **Response Schema (`200`)**: `{ items: BrandDTO[], total: int, page: int, page_size: int }`.
- **Pagination**: `page` (default `1`), `page_size` (`1..50`, default `30`).
- **Filtering**: Search `q`, `category_slug`. **Sorting**: `name ASC`.
- **Errors**: `422`, `429`. **Rate Limit**: `120 req/min` per IP.

### 1.4 `GET /api/v1/products/{product_id_or_slug}`
- **Method & Path**: `GET /api/v1/products/{product_id_or_slug}`
- **Authentication**: Optional. **Authorization**: Public read (soft-deleted products return `404`).
- **Request Schema**: Path `product_id_or_slug`; query `include_media` (bool, default `true`).
- **Response Schema (`200`)**: `{ product: ProductDetailDTO, brand, category, media: MediaItem[], variants_summary: VariantSummaryDTO[], academic_links: AcademicLinkBadge[], is_demo_seed: bool, affiliate_disclosure: string }`.
- **Pagination**: N/A (single entity; `variants_summary` bounded).
- **Filtering**: `include_media`. **Sorting**: Variants ordered by default/featured then lowest active price.
- **Errors**: `404` not found, `429`. **Rate Limit**: `60 req/min` per IP.

### 1.5 `GET /api/v1/products/{product_id}/variants`
- **Method & Path**: `GET /api/v1/products/{product_id}/variants`
- **Authentication**: Optional. **Authorization**: Public read.
- **Request Schema**: Path `product_id` (UUID); query `include_specs` (bool, default `true`).
- **Response Schema (`200`)**: `{ items: VariantDetailDTO[], available_differentiators: dict[str, list[str]] }` (`sku_fingerprint`, `mpn_or_isbn`, `gtin`, `model_number`, `region_code`, `differentiators`, `specs`, `best_offer_summary`, `is_demo_seed`).
- **Pagination**: Bounded per product (`page`, `page_size` max `50`).
- **Filtering**: Optional differentiator key match. **Sorting**: `price_asc` or `model_number ASC`.
- **Errors**: `404`, `422`, `429`. **Rate Limit**: `60 req/min` per IP.

### 1.6 `POST /api/v1/products/compare-specs` (Feature `#28`)
- **Method & Path**: `POST /api/v1/products/compare-specs`
- **Authentication**: Optional. **Authorization**: Public read (stateless read-only comparison; no CSRF required for anonymous POST? — *Note*: follow Phase 3 rule: expose read-only variant comparison via `GET /api/v1/products/compare-specs?variant_ids=a,b,c` **preferred** OR exempt strictly read-only stateless query from CSRF while keeping strict validation. **Contract decision: use `GET` or confirm CSRF exemption in Checkpoint 4A** — specifying `POST` here with body `{ variant_ids: UUID[2..4] }` OR `GET` query param; **recommended `POST` only if CSRF-safe** — let's adopt **`GET /api/v1/variants/compare-specs?ids=uuid1,uuid2`** for clean cacheability and zero CSRF friction!).
- **Request Schema**: Query `ids` (comma-separated 2–4 UUIDs).
- **Response Schema (`200`)**: `{ variants: VariantHeader[], attribute_rows: [{ attr_key, label, unit, values: [{ variant_id, display_value, is_verified, source_type }], all_equal: bool }], unverified_warnings: string[] }`.
- **Pagination**: N/A (max 4 variants). **Filtering**: Query `diff_only` (bool, default `false`). **Sorting**: Category `spec_schema_json` order then alphabetical.
- **Errors**: `400` (< 2 or > 4 IDs, or duplicate IDs), `404` unknown variant, `429`. **Rate Limit**: `40 req/min` per IP.

---

## 2. Offers, Price Comparison & Price History (`S4`)

### 2.1 `GET /api/v1/variants/{variant_id}/offers`
- **Method & Path**: `GET /api/v1/variants/{variant_id}/offers`
- **Authentication**: Optional. **Authorization**: Public read.
- **Request Schema**: Path `variant_id` (UUID); query `condition` (`new|refurbished|used|all`, default `new`), `include_unavailable` (bool, default `false`), `include_stale` (bool, default `false`), `refresh_if_stale` (bool, default `true` — triggers at most 1 non-blocking fast on-demand lookup if Redis TTL expired).
- **Response Schema (`200`)**: `{ variant_id, items: OfferDTO[], total: int, page: int, page_size: int, affiliate_disclosure: string }`. Each `OfferDTO` carries `current_price`, `currency`, `native_amount`, `fx_snapshot?`, `mrp`, `discount_amount`, `discount_pct`, `shipping_charge` (nullable), `shipping_unknown`, `platform_fee`, `tax_included`, `tac_inr`, `item_condition`, `availability`, `price_state`, `freshness_tier`, `source_type`, `seller`, `offer_url`, `is_affiliate`, `confirmation_count`, `last_verified_at`, `expires_at`.
- **Pagination**: `page` (default `1`), `page_size` (`1..50`, default `20`).
- **Filtering**: `condition`, `availability`, `price_state`, `include_stale`, `include_unavailable`.
- **Sorting**: `tac_asc` (default), `reliability_desc`, `freshness_desc`.
- **Errors**: `404` variant not found, `422`, `429`. **Rate Limit**: `40 req/min` per IP (on-demand refresh gated separately by provider RPM/quota).

### 2.2 `GET /api/v1/variants/{variant_id}/compare`
- **Method & Path**: `GET /api/v1/variants/{variant_id}/compare`
- **Authentication**: Optional. **Authorization**: Public read.
- **Request Schema**: Path `variant_id` (UUID); query `budget_cap_inr` (Decimal?), `include_stale` (bool, default `false`).
- **Response Schema (`200`)**: `{ variant_id, winners: { cheapest: ScoredOfferDTO | null, best_value: ScoredOfferDTO | null, most_reliable: ScoredOfferDTO | null, within_budget: ScoredOfferDTO | null }, active_new_offers: ScoredOfferDTO[], refurbished_and_used: OfferDTO[], stale_offers: OfferDTO[], weights_used: dict, notices: string[], affiliate_disclosure: string }`.
- **Pagination**: N/A (bounded seller offers per variant, max 50).
- **Filtering**: `budget_cap_inr`, `include_stale`. **Sorting**: Winners fixed per deterministic rules; `active_new_offers` sorted by `best_value` score desc.
- **Errors**: `404`, `400` negative budget, `429`. **Rate Limit**: `40 req/min` per IP.

### 2.3 `GET /api/v1/variants/{variant_id}/price-history`
- **Method & Path**: `GET /api/v1/variants/{variant_id}/price-history`
- **Authentication**: Optional. **Authorization**: Public read.
- **Request Schema**: Path `variant_id` (UUID); query `range` (`30d|90d|180d|all`, default `90d`), `condition` (`new|refurbished|used`, default `new`), `seller_id` (UUID?), `source_type` (str?).
- **Response Schema (`200`)**: `{ variant_id, range, condition, series: PricePointDTO[], summary: { observation_count, first_observed_at, last_observed_at, min_observed_inr, max_observed_inr, median_observed_inr }, has_sufficient_data: bool, gap_notice: string | null }`. Each `PricePointDTO` includes `observed_at`, `price_inr`, `tac_inr`, `mrp`, `seller_id`, `source_type`, `price_state`, `gap_after: bool`.
- **Pagination**: Bounded time-series (max `500` real points; downsampled honestly by day min/max when > 500).
- **Filtering**: `range`, `condition`, `seller_id`, `source_type`. **Sorting**: `observed_at ASC`.
- **Errors**: `404`, `422`, `429`. **Rate Limit**: `60 req/min` per IP.

### 2.4 `POST /api/v1/offers/community-report`
- **Method & Path**: `POST /api/v1/offers/community-report`
- **Authentication**: **Required** (access cookie + CSRF).
- **Authorization**: **Verified Student** only (`is_student_verified == true` from `S1`).
- **Request Schema**: `{ variant_id: UUID, seller_name: str, seller_url: HttpUrl, observed_price_inr: Decimal (>0), mrp_inr?: Decimal, shipping_charge_inr?: Decimal, item_condition: "new"|"refurbished"|"used", availability: "in_stock"|"out_of_stock", note?: str (max 240) }`.
- **Response Schema (`201`)**: `{ offer_id, price_state: "community_verified", confirmation_count: int, anomaly_flagged: bool, message: str }`.
- **Pagination / Filtering / Sorting**: N/A (create).
- **Errors**: `401` unauth, `403` unverified student, `400` disallowed/private URL (SSRF check), `404` unknown variant, `422` validation, `429` (> 10 reports/student/day).
- **Rate Limit**: `10 req/day` & `5 req/min` per user (fail-closed).

---

## 3. Student Watchlists, Alerts & Budget Tools (`S10` / `S12`)

### 3.1 `GET / POST / PATCH / DELETE /api/v1/watchlist`
- **Methods & Paths**: `GET /api/v1/watchlist`, `POST /api/v1/watchlist`, `PATCH /api/v1/watchlist/{variant_id}`, `DELETE /api/v1/watchlist/{variant_id}`.
- **Authentication**: **Required** (+ CSRF for POST/PATCH/DELETE).
- **Authorization**: Owner-only (`user_id == current_user.id`; IDOR returns `404`).
- **Request Schemas**: POST `{ variant_id: UUID, target_budget_inr?: Decimal, notes?: str }`; PATCH `{ target_budget_inr?: Decimal | null, notes?: str | null }`.
- **Response Schema (`200`/`201`/`204`)**: List returns `{ items: WatchlistItemDTO[], total, page, page_size }` with live/cached best offer snapshot + `target_delta_inr`.
- **Pagination**: `page`, `page_size` (default `20`, max `50`). **Filtering**: `under_target_only` (bool). **Sorting**: `created_at DESC`, `delta_asc`.
- **Errors**: `401`, `404` (missing variant or non-owned item), `409` duplicate variant on POST, `422`, `429`.
- **Rate Limit**: `60 req/min` read / `30 req/min` write per user.

### 3.2 `GET / POST / PATCH / DELETE /api/v1/price-alerts`
- **Methods & Paths**: `GET /api/v1/price-alerts`, `POST /api/v1/price-alerts`, `PATCH /api/v1/price-alerts/{alert_id}`, `DELETE /api/v1/price-alerts/{alert_id}`.
- **Authentication**: **Required** (+ CSRF for writes).
- **Authorization**: Owner-only (`user_id == current_user.id`).
- **Request Schemas**: POST `{ variant_id: UUID, target_price_inr?: Decimal, drop_pct_threshold?: Decimal (1..90), cooldown_hours: int (6..168, default 24), channel_in_app: bool (default true), channel_email: bool (default false), is_active: bool (default true) }` (at least one of `target_price_inr` or `drop_pct_threshold` required).
- **Response Schema (`200`/`201`/`204`)**: `PriceAlertDTO` with `last_triggered_at`, `trigger_count`, `current_best_eligible_price`.
- **Pagination**: `page`, `page_size` (default `20`, max `50`). **Filtering**: `is_active`, `variant_id`. **Sorting**: `created_at DESC`.
- **Errors**: `400` missing threshold, `401`, `404`, `409` cap reached (max `25` active alerts/student in MVP), `422`, `429`.
- **Rate Limit**: `30 req/min` write per user.

### 3.3 `GET /api/v1/budget/emi-calculate` (Feature `#16`)
- **Method & Path**: `GET /api/v1/budget/emi-calculate`
- **Authentication**: Public. **Authorization**: Public stateless calculation.
- **Request Schema**: Query `principal_inr` (Decimal `100..500000`), `annual_rate_pct` (Decimal `0..48`), `tenure_months` (int `1..60`), `processing_fee_inr` (Decimal `>=0`, default `0`).
- **Response Schema (`200`)**: `{ monthly_emi_inr, total_interest_inr, processing_fee_inr, total_payable_inr, effective_cost_vs_cash_inr, schedule_preview: MonthRow[], disclaimer: "Educational estimate only — verify exact bank/NBFC terms and GST before applying." }`.
- **Pagination / Filtering / Sorting**: N/A (`schedule_preview` ≤ 60 rows).
- **Errors**: `422` out-of-range inputs, `429`. **Rate Limit**: `60 req/min` per IP.

### 3.4 `GET /api/v1/budget/shopping-plan` (Feature `#17`)
- **Method & Path**: `GET /api/v1/budget/shopping-plan`
- **Authentication**: **Required**. **Authorization**: Authenticated student (reads own `S2` `student_checklist_items` only).
- **Request Schema**: Query `semester_number` (int? `1..10`, defaults to student's active semester), `budget_cap_inr` (Decimal?).
- **Response Schema (`200`)**: `{ semester_number, budget_cap_inr, total_estimated_tac_inr, remaining_budget_inr, items_priced: PlannerItemDTO[], items_unpriced: PlannerItemDTO[], items_owned_excluded: int, warnings: string[] }`.
- **Pagination**: Full semester checklist (bounded). **Filtering**: `mandatory_only` (bool). **Sorting**: `requirement_level`, then `tac_desc`.
- **Errors**: `401`, `404` if onboarding incomplete, `422`, `429`. **Rate Limit**: `60 req/min` per user.

---

## 4. Administrative Endpoints (`platform_admin` RBAC Only)

All `/api/v1/admin/*` endpoints require valid auth + CSRF (for mutations) + `role == 'platform_admin'` (students & `college_admin` receive `403`). Every mutation writes to Phase 3 `audit_logs` without exposing secrets.

### 4.1 `GET /api/v1/admin/providers`, `GET /.../{provider_key}/health` & `PATCH /.../{provider_key}` *(Implemented in 4B)*
- **Method & Path**: `GET /api/v1/admin/providers`, `GET /api/v1/admin/providers/{provider_key}/health`, `PATCH /api/v1/admin/providers/{provider_key}`.
- **Authentication & Authz**: Required (`Authorization: Bearer` JWT, matching Phase 3/4A admin routes), `platform_admin` only.
- **Request Schema (PATCH)**: `{ is_enabled?: bool, rpm_limit?: int, daily_quota_limit?: int, live_ttl_minutes?: int, sync_interval_minutes?: int, reset_circuit_breaker?: bool, paid_approval_confirmed?: bool }`. *(All non-implemented stubs — Tier-2 affiliate, Tier-3 paid even with `paid_approval_confirmed=true` & env keys, and `community_report` — are blocked from enabling in Phase 4B; credentialed Tier-1 providers require env keys present before `is_enabled=true` is accepted!)*
- **Response Schema (`200`)**: `ProviderConfigAdminDTO` (includes `credentials_configured: bool` — **never** returns secret values! — plus live Redis quota used/remaining/cap & circuit state).
- **Pagination / Filtering / Sorting**: Small list (< 20 providers); filter `provider_tier`, `is_enabled`; sort `provider_tier ASC, provider_key ASC`.
- **Errors**: `400` enabling disabled stub / missing credentials, `401`, `403`, `404`, `422`, `429`, `503`. **Rate Limit**: `60 read / 30 write req/min` (fail-closed).

### 4.2 `POST /api/v1/admin/providers/{provider_key}/sync`, `GET /sync-runs` & `POST /sync-runs/{sync_run_id}/cancel` *(Implemented in 4B)*
- **Methods & Paths**: `POST /api/v1/admin/providers/{provider_key}/sync` (`202 Accepted` enqueue Celery task on `pricing_sync`); `GET /api/v1/admin/providers/sync-runs`; `POST /api/v1/admin/providers/sync-runs/{sync_run_id}/cancel`.
- **Authentication & Authz**: Required (`Authorization: Bearer` JWT), `platform_admin` only.
- **Concurrency & Commit Semantics**: Locks `provider_configs` via `SELECT ... FOR UPDATE`, commits `ProviderSyncRun` **before** calling Celery `apply_async`, and finalizes the run as `failed` returning HTTP `503` if task publication fails.
- **Request Schema (POST sync)**: `{ query?: str, identifiers?: [{ id_type: "mpn"|"isbn"|"sku"|"part_number", value: str }], max_pages?: int (1..5), page_size?: int (1..50) }`.
- **Response Schema**: POST `202` `{ sync_run_id, provider_key, celery_task_id, status: "running" }`; GET `200` `{ data: SyncRunDTO[], meta: { page, page_size, total, total_pages } }`.
- **Pagination**: `page`, `page_size` (default `25`, max `50`). **Filtering**: `provider_key`, `status`. **Sorting**: `started_at DESC`.
- **Errors**: `400` provider disabled / missing credentials / circuit open, `401`, `403`, `404`, `409` overlapping run active or non-running cancel, `422`, `429`, `503` broker publish failure or rate-limiter outage. **Rate Limit**: `10 sync triggers/min` (fail-closed).

### 4.3 `POST /api/v1/admin/data-quality/identity/resolve-candidate` *(Implemented in 4A)*
- **Method & Path**: `POST /api/v1/admin/data-quality/identity/resolve-candidate`
- **Authentication & Authz**: Required, `platform_admin` only.
- **Purpose**: Deterministic offline identity evaluation & quarantine ingestion for admin/test verification (zero outbound HTTP calls).
- **Request Schema**: `{ provider_key, seller_name, seller_type, seller_domain?, external_item_id, external_url?, raw_title, brand_name?, category_slug?, mpn?, isbn?, gtin?, model_number?, region_code?, differentiators? }`.
- **Response Schema (`201`)**: `{ mapping: SellerProductMappingDTO, classification, idempotent_replay, conflict_logged, conflict_log_id? }`.
- **Errors**: `401`, `403`, `404` unknown provider_key, `422`, `429`, `503` (fail-closed). **Rate Limit**: `30 req/min` per IP.

### 4.4 `GET /api/v1/admin/data-quality/quarantine`, `GET /.../{mapping_id}` & `POST /.../resolve` *(Implemented in 4A)*
- **Methods & Paths**: `GET /api/v1/admin/data-quality/quarantine`, `GET /api/v1/admin/data-quality/quarantine/{mapping_id}`, `POST /api/v1/admin/data-quality/quarantine/{mapping_id}/resolve`.
- **Authentication & Authz**: Required, `platform_admin` only.
- **Request Schema (POST resolve)**: `{ action: "approve_merge"|"create_new_variant"|"reject", target_variant_id?: UUID, new_product_id?: UUID, new_variant_label?: str, review_notes?: str }`.
- **Response Schema**: GET `200` `{ items: QuarantineMappingDTO[], total, page, page_size }`; POST `200` updated `SellerProductMappingDTO`.
- **Pagination**: `page`, `page_size` (default `25`, max `50`). **Filtering**: `match_status`, `provider_key`. **Sorting**: `last_seen_at DESC` or `match_confidence DESC`.
- **Errors**: `400` invalid target variant / conflict mismatch without explicit override flag, `401`, `403`, `404`, `409` already resolved, `422`. **Rate Limit**: `60 req/min` per admin (`30 req/min` resolve, fail-closed).

### 4.4 `GET /api/v1/admin/data-quality/conflicts` & `POST /.../resolve`
- **Methods & Paths**: `GET /api/v1/admin/data-quality/conflicts`, `POST /api/v1/admin/data-quality/conflicts/{conflict_id}/resolve`.
- **Authentication & Authz**: Required, `platform_admin` only.
- **Request Schema (POST resolve)**: `{ status: "confirmed"|"dismissed", resolution_note?: str }`.
- **Response Schema**: GET `200` `{ items: OfferConflictDTO[], total, page, page_size }` with both provenance values side-by-side.
- **Pagination**: `page`, `page_size` (default `25`, max `50`). **Filtering**: `conflict_type`, `resolved_status`. **Sorting**: `detected_at DESC`.
- **Errors**: `401`, `403`, `404`, `409`, `422`. **Rate Limit**: `60 req/min` per admin.

### 4.5 `POST /api/v1/admin/providers/partner-csv/import` *(Implemented in 4B)*
- **Method & Path**: `POST /api/v1/admin/providers/partner-csv/import`
- **Authentication & Authz**: Required (`Authorization: Bearer` JWT), `platform_admin` only.
- **Enablement Governance**: `dry_run=true` preview is read-only and allowed while `partner_csv` is disabled; live imports (`dry_run=false`) require `partner_csv.is_enabled=true` (`400` otherwise).
- **Request Schema**: `multipart/form-data` (`file` CSV/JSON max `5 MB`, `seller_name` str, `seller_domain?` str, `dry_run` bool default `true`).
- **Response Schema (`200`)**: `{ dry_run, sync_run_id, rows_total, rows_exact_matched, rows_quarantined, rows_replayed, rows_rejected, validation_errors: RowError[] }`.
- **Errors**: `400` provider disabled for live import / malformed file / formula injection (incl. leading whitespace) / bad headers / disallowed URLs / invalid ISBN or GTIN, `401`, `403`, `413` > 5 MB, `422`, `429`, `503`. **Rate Limit**: `10 imports/hour` (fail-closed).
