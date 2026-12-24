# InsightEd — Phase 4C Database Design (Additive Migration `0005`)

**Document Status**: Planning Only — **Migration `0005` NOT Created or Applied**  
**Date**: `2026-12-24`  
**Current Schema**: `56` application tables @ Alembic `20261224_0004` (migrations `0001`–`0004` **strictly immutable**)  
**Proposed Schema**: `57` application tables @ Alembic `20261224_0005` (+1 table `#57 fx_rate_snapshots` + additive columns/constraints/indexes)

---

## 1. Reuse Audit of Existing 56-Table Schema

| # | Table | Module | Phase 4C Action |
|---|---|---|---|
| 14 | `product_variants` | S3 | **Reuse as-is** (exact variant target) |
| 17 | `source_provenance` | S6 | **Reuse as-is** (tracks `official_api`, `community_verified`, etc.) |
| 18 | `sellers` | S4 | **Extend** (+`reliability_evidence_basis`, +`reliability_verified_at`) |
| 19 | `offers` | S4 | **Extend** (+`provider_config_id`, +FX columns, +`stock_quantity`, +`tax_status`, +`anomaly_flagged`; widen unique key to include `item_condition`) |
| 20 | `price_history` | S4 | **Extend** (+`observation_dedup_hash`, +`record_kind`, +`supersedes_history_id`, +FX columns, +`tax_status`) |
| 32 | `budgets` | S10 | **Reuse as-is** (explicit DPDP `DELETE` added in `4C-E`) |
| 33 | `shopping_lists` | S10 | **Reuse as-is** (explicit DPDP `DELETE` added in `4C-E`) |
| 34 | `shopping_list_items` | S10 | **Reuse as-is** (cascades on `shopping_lists` delete) |
| 35 | `discounts` | S4 | **Reuse as-is** (verified discount linkage) |
| 42 | `price_alerts` | S12 | **Extend** (+8 columns, threshold check constraint, `(user_id, is_active)` index) |
| 43 | `notifications` | S12 | **Reuse as-is** (explicit DPDP `DELETE` added in `4C-E`) |
| 52 | `provider_configs` | S4 | **Reuse as-is** (`live_ttl_minutes`, `is_enabled=false`) |
| 54 | `seller_product_mappings` | S3 | **Reuse as-is** (exact-match gate) |
| 55 | `student_watchlists` | S10 | **Reuse as-is** (explicit DPDP `DELETE` added in `4C-E`) |
| 56 | `offer_conflict_logs` | S4 | **Reuse as-is** (conflicts & >45% anomalies) |
| 57 | **`fx_rate_snapshots`** | S4 | **NEW** — dated, auditable FX conversion rates |

---

## 2. Proposed Migration `20261224_0005_phase4c_pricing_intelligence.py` (Illustrative SQL DDL)

```sql
-- down_revision = '20261224_0004'  |  DO NOT APPLY DURING PLANNING

-- 1. New Table #57: fx_rate_snapshots
CREATE TABLE fx_rate_snapshots (
    id              UUID PRIMARY KEY,                     -- UUIDv7 via new_uuid7()
    base_currency   CHAR(3) NOT NULL CHECK (base_currency ~ '^[A-Z]{3}$'),
    quote_currency  CHAR(3) NOT NULL DEFAULT 'INR' CHECK (quote_currency ~ '^[A-Z]{3}$'),
    rate            NUMERIC(12,6) NOT NULL CHECK (rate > 0),
    source_name     VARCHAR(64) NOT NULL,
    source_url      TEXT,
    observed_at     TIMESTAMPTZ NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    is_verified     BOOLEAN NOT NULL DEFAULT false,
    created_by_id   UUID REFERENCES users(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now(),
    CONSTRAINT uq_fx_rate_snapshots_pair_source_ts
        UNIQUE (base_currency, quote_currency, source_name, observed_at),
    CONSTRAINT ck_fx_rate_snapshots_expiry_after_obs
        CHECK (expires_at >= observed_at)
);
CREATE INDEX ix_fx_rate_snapshots_lookup
    ON fx_rate_snapshots (base_currency, quote_currency, observed_at DESC)
    WHERE is_verified = true;

-- 2. sellers: evidence basis for reliability_score (no invented scores)
ALTER TABLE sellers
    ADD COLUMN reliability_evidence_basis VARCHAR(120),
    ADD COLUMN reliability_verified_at    TIMESTAMPTZ,
    ADD CONSTRAINT ck_sellers_reliability_range
        CHECK (reliability_score IS NULL OR (reliability_score >= 0 AND reliability_score <= 1)),
    ADD CONSTRAINT ck_sellers_reliability_requires_basis
        CHECK (reliability_score IS NULL OR reliability_evidence_basis IS NOT NULL);

-- 3. offers: FX provenance, 3-state tax_status, stock qty, anomaly flag, direct provider FK
ALTER TABLE offers
    ADD COLUMN provider_config_id UUID REFERENCES provider_configs(id) ON DELETE SET NULL,
    ADD COLUMN native_price       NUMERIC(12,2) CHECK (native_price IS NULL OR native_price >= 0),
    ADD COLUMN native_currency    CHAR(3),
    ADD COLUMN fx_rate_to_inr     NUMERIC(12,6) CHECK (fx_rate_to_inr IS NULL OR fx_rate_to_inr > 0),
    ADD COLUMN fx_source          VARCHAR(64),
    ADD COLUMN fx_observed_at     TIMESTAMPTZ,
    ADD COLUMN stock_quantity     INTEGER CHECK (stock_quantity IS NULL OR stock_quantity >= 0),
    ADD COLUMN tax_status         VARCHAR(16) NOT NULL DEFAULT 'unknown'
        CHECK (tax_status IN ('included', 'excluded', 'unknown')),
    ADD COLUMN anomaly_flagged    BOOLEAN NOT NULL DEFAULT false;

-- Widen unique constraint so new/refurbished/used offers at the same URL never collide
ALTER TABLE offers DROP CONSTRAINT uq_offers_unique_url;
ALTER TABLE offers ADD CONSTRAINT uq_offers_unique_url_cond
    UNIQUE (variant_id, seller_id, offer_url_hash, item_condition);

CREATE INDEX ix_offers_sweep_active_expires
    ON offers (expires_at)
    WHERE is_active = true AND expires_at IS NOT NULL;
CREATE INDEX ix_offers_provider_config
    ON offers (provider_config_id)
    WHERE provider_config_id IS NOT NULL;

-- 4. price_history: DB-enforced dedup hash, immutable correction/retraction lineage, FX metadata
ALTER TABLE price_history
    ADD COLUMN observation_dedup_hash CHAR(64),
    ADD COLUMN record_kind            VARCHAR(16) NOT NULL DEFAULT 'observation'
        CHECK (record_kind IN ('observation', 'correction', 'retraction')),
    ADD COLUMN supersedes_history_id  UUID REFERENCES price_history(id) ON DELETE RESTRICT,
    ADD COLUMN native_amount          NUMERIC(12,2) CHECK (native_amount IS NULL OR native_amount >= 0),
    ADD COLUMN native_currency        CHAR(3),
    ADD COLUMN fx_rate_to_inr         NUMERIC(12,6) CHECK (fx_rate_to_inr IS NULL OR fx_rate_to_inr > 0),
    ADD COLUMN fx_observed_at         TIMESTAMPTZ,
    ADD COLUMN tax_status             VARCHAR(16) NOT NULL DEFAULT 'unknown'
        CHECK (tax_status IN ('included', 'excluded', 'unknown')),
    ADD CONSTRAINT ck_price_history_correction_links_prior
        CHECK (
            (record_kind = 'observation' AND supersedes_history_id IS NULL)
            OR (record_kind IN ('correction', 'retraction') AND supersedes_history_id IS NOT NULL)
        );

CREATE UNIQUE INDEX uq_price_history_dedup
    ON price_history (variant_id, seller_id, observation_dedup_hash)
    WHERE observation_dedup_hash IS NOT NULL;
CREATE INDEX ix_price_history_variant_cond_observed
    ON price_history (variant_id, item_condition, observed_at DESC);

-- 5. price_alerts: complete contract columns & constraints
ALTER TABLE price_alerts
    ADD COLUMN baseline_price_inr       NUMERIC(12,2) CHECK (baseline_price_inr IS NULL OR baseline_price_inr > 0),
    ADD COLUMN item_condition           VARCHAR(24) NOT NULL DEFAULT 'new'
        CHECK (item_condition IN ('new', 'refurbished', 'used')),
    ADD COLUMN channel_in_app           BOOLEAN NOT NULL DEFAULT true,
    ADD COLUMN channel_email            BOOLEAN NOT NULL DEFAULT false,
    ADD COLUMN trigger_count            INTEGER NOT NULL DEFAULT 0 CHECK (trigger_count >= 0),
    ADD COLUMN last_triggered_price_inr NUMERIC(12,2) CHECK (last_triggered_price_inr IS NULL OR last_triggered_price_inr >= 0),
    ADD COLUMN last_triggered_offer_id  UUID REFERENCES offers(id) ON DELETE SET NULL,
    ADD COLUMN created_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD COLUMN updated_at               TIMESTAMPTZ NOT NULL DEFAULT now(),
    ADD CONSTRAINT ck_price_alerts_has_threshold
        CHECK (target_price_inr IS NOT NULL OR drop_pct_threshold IS NOT NULL),
    ADD CONSTRAINT ck_price_alerts_valid_cooldown
        CHECK (cooldown_hours BETWEEN 6 AND 168),
    ADD CONSTRAINT ck_price_alerts_valid_drop_pct
        CHECK (drop_pct_threshold IS NULL OR (drop_pct_threshold >= 1 AND drop_pct_threshold <= 90));

CREATE INDEX ix_price_alerts_user_active
    ON price_alerts (user_id, is_active);
CREATE INDEX ix_price_alerts_eval_due
    ON price_alerts (is_active, last_triggered_at)
    WHERE is_active = true;
```

*Note on existing `offers.tax_included`*: Kept untouched during additive Migration `0005` for backwards compatibility with Phase 2/4A tests; Phase 4C code treats `tax_status` as the authoritative source of truth and only sets `tax_included = (tax_status == 'included')`.

---

## 3. Entity Relationship Diagram

```mermaid
erDiagram
    PRODUCT_VARIANTS ||--o{ OFFERS : "priced_by"
    PRODUCT_VARIANTS ||--o{ PRICE_HISTORY : "observed_in"
    PRODUCT_VARIANTS ||--o{ STUDENT_WATCHLISTS : "watched_in"
    PRODUCT_VARIANTS ||--o{ PRICE_ALERTS : "monitored_by"
    SELLERS ||--o{ OFFERS : "lists"
    SELLERS ||--o{ PRICE_HISTORY : "recorded_for"
    PROVIDER_CONFIGS ||--o{ OFFERS : "governs_ttl"
    SOURCE_PROVENANCE ||--o{ OFFERS : "evidences"
    SOURCE_PROVENANCE ||--o{ PRICE_HISTORY : "evidences"
    OFFERS ||--o{ OFFER_CONFLICT_LOGS : "flagged_in"
    OFFERS ||--o{ PRICE_ALERTS : "last_triggered_by"
    PRICE_HISTORY ||--o{ PRICE_HISTORY : "supersedes"
    USERS ||--o{ STUDENT_WATCHLISTS : "owns"
    USERS ||--o{ PRICE_ALERTS : "owns"
    USERS ||--o{ NOTIFICATIONS : "receives"
    USERS ||--o{ BUDGETS : "sets"
    USERS ||--o{ FX_RATE_SNAPSHOTS : "records"
```

---

## 4. Migration Round-Trip & Safety Protocol (Checkpoint `4C-A`)

1. Execute `upgrade 20261224_0005` → `downgrade 20261224_0004` → `upgrade 20261224_0005` strictly on a **disposable test database** (never on the shared dev DB).
2. Confirm migrations `0001`–`0004` remain byte-for-byte unchanged (`git diff --stat backend/alembic/versions/20261224_000[1-4]*` empty).
3. Verify exact table count transitions `56 → 57 → 56 → 57` and zero loss of the 168 demo products / 178 demo variants / 20 retained `model_number`s.
4. Keep `price_history` ready for future monthly range partitioning when row counts exceed ~5M rows (documented in `PHASE_4C_COST_ESTIMATION.md`).
