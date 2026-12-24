# InsightEd — Phase 4 Database Design (Additive Extension Plan)

**Document Status**: Checkpoint 4A Implemented (Migration `20261224_0004` created; pending verification report)  
**Date**: `2026-12-24`  
**Previous Schema**: **51 physical tables** @ Alembic revision `20261224_0003` (Migrations `0001`, `0002`, `0003` remain **strictly unmodified**).  
**Checkpoint 4A Schema**: **56 physical tables** (+5 additive tables) via Migration `20261224_0004_phase4_product_price_intelligence.py`.

---

## 1. Reuse Audit of Existing 51-Table Schema

All 12 core product/pricing/spec/alert tables already exist from Phase 2 (`0001`). **Zero redundant replacement tables will be created.**

| # | Existing Table | Module | Existing Key Capabilities | Phase 4 Action |
|---|---|---|---|---|
| 9 | `academic_resources` | S2 | Already includes nullable `product_id -> products.id` and `category_id -> product_categories.id` | **Reuse as-is** (populate links for demo/seed curriculum) |
| 11 | `product_categories` | S3 | Self-referencing tree (`parent_id`), `slug`, `spec_schema_json` | **Reuse as-is** |
| 12 | `brands` | S3 | `name` + `pg_trgm` GIN index | **Add column**: nullable `slug` + partial unique index `ux_brands_slug` |
| 13 | `products` | S3 | `brand_id`, `category_id`, `title`, `slug`, soft delete, `pg_trgm` GIN | **Add columns**: `is_demo_seed`, `search_tsv` (generated `tsvector` + GIN) |
| 14 | `product_variants` | S3 | `product_id`, `sku_fingerprint` (UK), `differentiators JSONB`, `mpn_or_isbn`, `gtin` | **Add columns**: `model_number`, `region_code`, `is_demo_seed` |
| 15 | `product_specifications` | S6 | UK `(variant_id, attr_key)`, numeric/unit/text/bool values, `is_verified` | **Reuse as-is** |
| 16 | `product_media` | S3 | `image|datasheet_pdf|model_3d_glb|model_3d_usdz|pinout_svg` | **Reuse as-is** |
| 17 | `source_provenance` | S6 | `source_type` enum (`official_api|affiliate_feed|campus_store_feed|open_library|google_books|user_submitted|admin_curated|community_verified`) | **Add columns**: `normalization_version`, `confidence`, `http_status`, `provider_request_id` |
| 18 | `sellers` | S4 | `seller_type`, `reliability_score`, `return_policy_days` | **Reuse as-is** |
| 19 | `offers` | S4 | UK `(variant_id, seller_id, offer_url_hash)`, `current_price`, `mrp`, nullable `shipping_charge`, `other_charges`, `currency`, `availability`, `price_state`, `freshness_tier`, `confirmation_count`, `last_verified_at` | **Add columns**: `item_condition`, `tax_included`, `platform_fee`, `delivery_note`, `expires_at`, `is_active`, `provider_offer_ref`, `normalization_version` |
| 20 | `price_history` | S4 | Append-only, BRIN index on `observed_at` | **Add columns**: `item_condition`, `mrp`, `other_charges`, `provider_response_ref`, `normalization_version` |
| 35 | `discounts` | S4 | Active/expiry educational discounts | **Reuse schema** (UI hub deferred to Phase 8; verified discount linkage supported in TAC calc) |
| 42 | `price_alerts` | S12 | `target_price_inr`, `drop_pct_threshold`, `cooldown_hours`, `last_triggered_at` | **Reuse as-is** |
| 43 | `notifications` | S12 | User notification inbox | **Reuse as-is** |

*(Existing UUIDv7 generation contract via `backend/app/core/ids.py: new_uuid7()` applies to all 5 new tables. Zero `gen_random_uuid()` defaults.)*

---

## 2. Targeted Additive Columns on Existing Tables

```sql
-- Illustrative DDL spec for future Migration 0004 (DO NOT create yet)

ALTER TABLE products
  ADD COLUMN is_demo_seed BOOLEAN NOT NULL DEFAULT false,
  ADD COLUMN search_tsv tsvector
    GENERATED ALWAYS AS (
      to_tsvector('english', coalesce(title, '') || ' ' || coalesce(description, ''))
    ) STORED;
CREATE INDEX ix_products_search_tsv ON products USING GIN (search_tsv);

ALTER TABLE product_variants
  ADD COLUMN model_number VARCHAR(120),
  ADD COLUMN region_code VARCHAR(16) NOT NULL DEFAULT 'IN',
  ADD COLUMN is_demo_seed BOOLEAN NOT NULL DEFAULT false;
CREATE INDEX ix_product_variants_model_number ON product_variants (model_number)
  WHERE model_number IS NOT NULL;
CREATE INDEX ix_product_variants_mpn_or_isbn ON product_variants (mpn_or_isbn)
  WHERE mpn_or_isbn IS NOT NULL;

ALTER TABLE offers
  ADD COLUMN item_condition VARCHAR(24) NOT NULL DEFAULT 'new'
    CHECK (item_condition IN ('new', 'refurbished', 'used')),
  ADD COLUMN tax_included BOOLEAN NOT NULL DEFAULT true,
  ADD COLUMN platform_fee NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (platform_fee >= 0),
  ADD COLUMN delivery_note VARCHAR(255),
  ADD COLUMN expires_at TIMESTAMPTZ,
  ADD COLUMN is_active BOOLEAN NOT NULL DEFAULT true,
  ADD COLUMN provider_offer_ref VARCHAR(255),
  ADD COLUMN normalization_version VARCHAR(32) NOT NULL DEFAULT 'v1';
CREATE INDEX ix_offers_variant_active_cond
  ON offers (variant_id, item_condition, availability)
  WHERE is_active = true;

ALTER TABLE price_history
  ADD COLUMN item_condition VARCHAR(24) NOT NULL DEFAULT 'new'
    CHECK (item_condition IN ('new', 'refurbished', 'used')),
  ADD COLUMN mrp NUMERIC(12,2) CHECK (mrp IS NULL OR mrp >= 0),
  ADD COLUMN other_charges NUMERIC(12,2) NOT NULL DEFAULT 0.00 CHECK (other_charges >= 0),
  ADD COLUMN provider_response_ref VARCHAR(255),
  ADD COLUMN normalization_version VARCHAR(32) NOT NULL DEFAULT 'v1';

ALTER TABLE source_provenance
  ADD COLUMN normalization_version VARCHAR(32) NOT NULL DEFAULT 'v1',
  ADD COLUMN confidence NUMERIC(4,3) CHECK (confidence IS NULL OR (confidence >= 0 AND confidence <= 1)),
  ADD COLUMN http_status SMALLINT,
  ADD COLUMN provider_request_id VARCHAR(128);
```

*Note on `offers` existing column check*: Before writing Migration `0004` in Checkpoint 4A, verify exact column names on `products` (e.g., `description` vs `summary`) so `search_tsv` matches the actual ORM definition.

---

## 3. Five Proposed New Additive Tables (`#52`–`#56`)

### Table `#52`: `provider_configs`
- **Columns**: `id` (UUIDv7 PK), `provider_key` (`VARCHAR(64)` UK, e.g., `digikey_v4`, `mouser_in`, `element14_in`, `open_library`, `partner_csv`, `community_report`, `amazon_creators`, `flipkart_affiliate`, `serpapi_shopping`, `keepa_amazon`), `display_name` (`VARCHAR(120)`), `provider_tier` (`VARCHAR(16)` CHECK `tier1_free|tier2_affiliate|tier3_paid`), `source_type` (`VARCHAR(32)`), `is_enabled` (`BOOLEAN` default `false`), `requires_paid_approval` (`BOOLEAN` default `false`), `credentials_env_prefix` (`VARCHAR(64)` — **env var prefix only, NEVER secrets**), `base_url` (`VARCHAR(255)`), `allowed_hosts` (`JSONB` array), `rpm_limit` (`INTEGER`), `daily_quota_limit` (`INTEGER`), `live_ttl_minutes` (`INTEGER` default `15`, CHECK `>= 0`), `sync_interval_minutes` (`INTEGER`), `circuit_state` (`VARCHAR(16)` CHECK `closed|open|half_open` default `closed`), `circuit_opened_at` (`TIMESTAMPTZ`), `last_success_at` (`TIMESTAMPTZ`), `last_error_at` (`TIMESTAMPTZ`), `last_error_code` (`VARCHAR(64)`), `updated_by_id` (`UUID` nullable FK `users.id`), `created_at`, `updated_at`.
1. **Why required**: Centralizes per-provider enable/disable switches, rate limits, daily quotas, configurable `live_ttl_minutes`, host allowlists (SSRF), and circuit-breaker status without hardcoding settings or restarting containers.
2. **Relationships**: Referenced by `provider_sync_runs.provider_config_id` and `seller_product_mappings.provider_config_id`; optional `updated_by_id -> users.id`.
3. **Unique constraints**: `UNIQUE (provider_key)`.
4. **Indexes**: PK UUIDv7, UK `provider_key`, partial index on `(is_enabled)` where `is_enabled = true`.
5. **Lifecycle**: Seeded on migration/startup with Tier-2/Tier-3 explicitly `is_enabled = false`; updated by `platform_admin` and circuit-breaker transitions.
6. **Data retention**: Permanent configuration history (changes mirrored to Phase 3 `audit_logs`).
7. **Source-of-truth rules**: DB governs runtime toggle, quotas, and TTL policy; **environment variables** remain sole source of truth for API keys/secrets.

### Table `#53`: `provider_sync_runs`
- **Columns**: `id` (UUIDv7 PK), `provider_config_id` (`UUID` FK `provider_configs.id`), `trigger_type` (`VARCHAR(24)` CHECK `scheduled|on_demand|admin_manual|import_csv`), `triggered_by_id` (`UUID` nullable FK `users.id`), `status` (`VARCHAR(24)` CHECK `running|succeeded|partial|failed|rate_limited|circuit_open`), `started_at` (`TIMESTAMPTZ`), `finished_at` (`TIMESTAMPTZ`), `duration_ms` (`INTEGER`), `requests_made` (`INTEGER`), `quota_consumed` (`INTEGER`), `items_fetched` (`INTEGER`), `items_exact_matched` (`INTEGER`), `items_quarantined` (`INTEGER`), `items_rejected` (`INTEGER`), `offers_updated` (`INTEGER`), `history_points_added` (`INTEGER`), `conflicts_logged` (`INTEGER`), `error_summary` (`VARCHAR(500)` — sanitized, zero secrets), `celery_task_id` (`VARCHAR(128)`).
1. **Why required**: Powers the Admin Provider Health Dashboard (`/admin/providers`), quota accounting, retry diagnostics, and auditability of every price ingestion batch.
2. **Relationships**: `N:1` → `provider_configs.id`; optional `N:1` → `users.id`.
3. **Unique constraints**: None (append-only run log; optional partial index on `celery_task_id`).
4. **Indexes**: `(provider_config_id, started_at DESC)`, `(status, started_at DESC)`.
5. **Lifecycle**: Inserted as `running` on job start; finalized atomically on completion/error.
6. **Data retention**: Keep full detail **90 days**; archive/prune older successful runs via scheduled maintenance while retaining daily rollups (or 1 year low-volume MVP).
7. **Source-of-truth rules**: Authoritative ledger of ingestion executions; never stores raw API auth headers or full third-party dumps.

### Table `#54`: `seller_product_mappings`
- **Columns**: `id` (UUIDv7 PK), `provider_config_id` (`UUID` FK `provider_configs.id`), `seller_id` (`UUID` FK `sellers.id`), `external_item_id` (`VARCHAR(160)` — ASIN, FSN, Digi-Key PN, Mouser PN, ISBN, partner SKU), `external_url` (`TEXT`), `external_url_hash` (`CHAR(64)` SHA-256), `canonical_variant_id` (`UUID` nullable FK `product_variants.id`), `candidate_variant_id` (`UUID` nullable FK `product_variants.id`), `match_status` (`VARCHAR(24)` CHECK `exact_match|probable_match|quarantined|rejected|insufficient_evidence`), `match_confidence` (`NUMERIC(4,3)`), `match_signals` (`JSONB` — which fields matched/conflicted), `raw_title` (`VARCHAR(500)` — sanitized plain text), `raw_identifiers` (`JSONB` — extracted MPN/GTIN/ISBN/model), `raw_payload_hash` (`CHAR(64)`), `review_notes` (`TEXT`), `reviewed_by_id` (`UUID` nullable FK `users.id`), `reviewed_at` (`TIMESTAMPTZ`), `last_seen_at` (`TIMESTAMPTZ`), `created_at`, `updated_at`.
1. **Why required**: Core anti-duplication & identity-resolution table. Prevents unverified external SKUs from silently merging into wrong variants and powers the Admin Data Quality Quarantine Queue (`/admin/data-quality`).
2. **Relationships**: `N:1` → `provider_configs.id`, `sellers.id`; optional `N:1` → `product_variants.id` (`canonical` & `candidate`), `users.id` (`reviewed_by`).
3. **Unique constraints**: `UNIQUE (provider_config_id, seller_id, external_item_id)`.
4. **Indexes**: `(match_status, last_seen_at DESC)` (partial index for `probable_match|quarantined|insufficient_evidence`), `(canonical_variant_id)`.
5. **Lifecycle**: Upserted on ingestion; `exact_match` links immediately; ambiguous records stay quarantined until `platform_admin` approves merge, creates new variant, or rejects.
6. **Data retention**: Active mappings retained permanently so rejected/merged decisions are not repeated on future syncs.
7. **Source-of-truth rules**: Authoritative link between external provider IDs and canonical `product_variants`; human review overrides automated match confidence and sets `reviewed_by_id`.

### Table `#55`: `student_watchlists`
- **Columns**: `id` (UUIDv7 PK), `user_id` (`UUID` FK `users.id` `ON DELETE CASCADE`), `variant_id` (`UUID` FK `product_variants.id` `ON DELETE CASCADE`), `target_budget_inr` (`NUMERIC(12,2)` nullable CHECK `> 0`), `notes` (`VARCHAR(300)`), `created_at` (`TIMESTAMPTZ`), `updated_at` (`TIMESTAMPTZ`).
1. **Why required**: Allows students to track specific exact variants without conflating saved items with semester `student_checklist_items` or active `price_alerts` rules. Also drives Tier-B Celery sync prioritization.
2. **Relationships**: `N:1` → `users.id` (DPDP cascading erase), `N:1` → `product_variants.id`.
3. **Unique constraints**: `UNIQUE (user_id, variant_id)`.
4. **Indexes**: `(user_id, created_at DESC)`, `(variant_id)` (for sync priority counts).
5. **Lifecycle**: Created/updated/deleted directly by owning student.
6. **Data retention**: Retained until user removes item or invokes **DPDP Account Erasure** (`ON DELETE CASCADE` deletes personal rows cleanly while leaving shared `product_variants` & `price_history` untouched).
7. **Source-of-truth rules**: User-owned private preference; never exposed publicly or in aggregate with PII.

### Table `#56`: `offer_conflict_logs`
- **Columns**: `id` (UUIDv7 PK), `variant_id` (`UUID` FK `product_variants.id`), `offer_id` (`UUID` nullable FK `offers.id`), `conflict_type` (`VARCHAR(32)` CHECK `price_disagreement|stock_disagreement|price_jump_anomaly|currency_mismatch|spec_disagreement|identity_conflict`), `source_a_provenance_id` (`UUID` nullable FK `source_provenance.id`), `source_b_provenance_id` (`UUID` nullable FK `source_provenance.id`), `value_a` (`JSONB`), `value_b` (`JSONB`), `delta_pct` (`NUMERIC(8,2)`), `resolution_rule` (`VARCHAR(64)` — e.g., `prefer_official_api`, `quarantine_pending_review`, `flag_anomaly_gt_45pct`, `hard_reject_auto_merge_quarantine`), `resolved_status` (`VARCHAR(24)` CHECK `auto_resolved|pending_review|confirmed|dismissed`), `resolved_by_id` (`UUID` nullable FK `users.id`), `resolved_at` (`TIMESTAMPTZ`), `detected_at` (`TIMESTAMPTZ`).
1. **Why required**: Transparently retains disagreements across sources (e.g., Digi-Key vs community report or >45% single-day price jump anomaly `R-12`) without overwriting provenance evidence.
2. **Relationships**: `N:1` → `product_variants.id`; optional `N:1` → `offers.id`, `source_provenance.id` (A & B), `users.id`.
3. **Unique constraints**: None (immutable audit events).
4. **Indexes**: `(resolved_status, detected_at DESC)`, `(variant_id, detected_at DESC)`.
5. **Lifecycle**: Appended when normalization detects conflict or anomaly; status updated on admin resolution.
6. **Data retention**: Retained **180 days** (or 1 year for resolved anomalies) for auditability and future ML calibration.
7. **Source-of-truth rules**: Immutable evidence log of multi-source divergence; never mutates the underlying `source_provenance` rows.

---

## 4. Diagram — Phase 4 Database Relationships (ERD)

```mermaid
erDiagram
    PRODUCT_CATEGORIES ||--o{ PRODUCT_CATEGORIES : "parent"
    PRODUCT_CATEGORIES ||--o{ PRODUCTS : "categorizes"
    BRANDS ||--o{ PRODUCTS : "brands"
    PRODUCTS ||--o{ PRODUCT_VARIANTS : "has_variants"
    PRODUCTS ||--o{ ACADEMIC_RESOURCES : "linked_via_S2"
    PRODUCT_VARIANTS ||--o{ PRODUCT_SPECIFICATIONS : "has_specs"
    PRODUCT_VARIANTS ||--o{ PRODUCT_MEDIA : "has_media"
    PRODUCT_VARIANTS ||--o{ OFFERS : "sold_as"
    PRODUCT_VARIANTS ||--o{ PRICE_HISTORY : "tracks"
    PRODUCT_VARIANTS ||--o{ STUDENT_WATCHLISTS : "watched_in"
    PRODUCT_VARIANTS ||--o{ PRICE_ALERTS : "alerted_on"
    PRODUCT_VARIANTS ||--o{ SELLER_PRODUCT_MAPPINGS : "maps_to"
    PRODUCT_VARIANTS ||--o{ OFFER_CONFLICT_LOGS : "has_conflicts"
    SELLERS ||--o{ OFFERS : "publishes"
    SELLERS ||--o{ SELLER_PRODUCT_MAPPINGS : "lists"
    OFFERS ||--o{ OFFER_CONFLICT_LOGS : "involved_in"
    SOURCE_PROVENANCE ||--o{ PRODUCT_SPECIFICATIONS : "evidences"
    SOURCE_PROVENANCE ||--o{ OFFERS : "evidences"
    SOURCE_PROVENANCE ||--o{ OFFER_CONFLICT_LOGS : "compares"
    PROVIDER_CONFIGS ||--o{ PROVIDER_SYNC_RUNS : "executes"
    PROVIDER_CONFIGS ||--o{ SELLER_PRODUCT_MAPPINGS : "ingests"
    USERS ||--o{ STUDENT_WATCHLISTS : "owns"
    USERS ||--o{ PRICE_ALERTS : "configures"
    USERS ||--o{ NOTIFICATIONS : "receives"
```

---

## 5. Migration & Rollback Strategy (Future Migration `0004`)

- **Naming**: `backend/alembic/versions/20261224_0004_phase4_product_price_intelligence.py` (`down_revision = '20261224_0003'`).
- **Immutability Guarantee**: Migrations `0001`, `0002`, and `0003` are **never edited**.
- **Table Count Transition**: `51` → `56` (exact).
- **Testing Requirement (Checkpoint 4A)**: Run `upgrade head` → `downgrade 20261224_0003` → `upgrade head` strictly on a **disposable test database** — never destructively downgrade the shared dev DB.
- **Seed Idempotency**: Demo seed script (`is_demo_seed=true`) uses upsert on `slug` / `sku_fingerprint` / `provider_key` and never overwrites live provider rows or user watchlists.
