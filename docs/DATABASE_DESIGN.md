# InsightEd — Database Design (PostgreSQL 16)

## 1. Design Principles & Conventions

### 1.1 Core Relational Rules

- **Engine**: PostgreSQL 16 with `pg_trgm` (fuzzy search), `btree_gist` (booking time-range exclusion constraints), and optional `pgvector` (Phase 7 semantic retrieval).
- **Normalization**: Third Normal Form (3NF) across transactional entities; strictly immutable append-only `price_history` and `audit_logs`.
- **Primary Keys**: `UUID` (RFC 9562 **UUIDv7** generated in the application layer — see Section 1.2).
- **Timestamps**: `TIMESTAMPTZ` stored in UTC; displayed in `Asia/Kolkata` on UI.
- **Monetary Values**: `DECIMAL(12,2)` paired with ISO 4217 `CHAR(3)` currency code (`'INR'` default). **Never use floating-point types for prices or budgets.**
- **Variant Separation Guarantee**: Prices (`offers`, `price_history`) and compatibility specs attach to **`product_variants`**, never loosely to parent `products`. Different RAM/storage/edition/pack-size SKUs cannot contaminate each other's price history.
- **Provenance First**: Every API/feed/community-ingested spec, offer, and price row references `source_provenance(id)`.
- **Audit & Retention**: Soft deletes (`deleted_at TIMESTAMPTZ`) on user-editable domain records where audit history matters; DPDP right-to-erasure anonymizes PII while preserving anonymized statistical records.

### 1.2 UUIDv7 Generation & Monotonicity Contract

Because the backend runtime is pinned to **Python 3.12** (`ADR-003`), Python's standard-library `uuid.uuid7()` (introduced in Python 3.14) is **not** available. All primary keys must be generated in the application layer via a single shared helper:

- **Module**: `backend/app/core/ids.py` exposing `new_uuid7() -> uuid.UUID` and `uuid7_to_datetime(value: uuid.UUID) -> datetime`.
- **Library**: Lightweight pure-Python RFC 9562 package **`uuid6`** (`uuid6.uuid7()`), MIT-licensed, zero native build toolchain required, returning standard library `uuid.UUID` instances natively compatible with `asyncpg` and SQLAlchemy 2.0 `PG_UUID(as_uuid=True)`.
- **RFC 9562 Bit Layout**:
  - Bits `0..47`: 48-bit big-endian Unix epoch timestamp in milliseconds.
  - Bits `48..51`: 4-bit version nibble (`0111` = `7`).
  - Bits `52..63`: 12-bit sub-millisecond monotonic sequence/random (`rand_a`) guaranteeing strict ordering within the same millisecond tick.
  - Bits `64..65`: 2-bit RFC 4122/9562 variant (`10`).
  - Bits `66..127`: 62-bit CSPRNG random bits (`rand_b`).
- **SQLAlchemy 2.0 Usage**:
  ```python
  id: Mapped[uuid.UUID] = mapped_column(
      PG_UUID(as_uuid=True),
      primary_key=True,
      default=new_uuid7,
  )
  ```
- **Prohibitions**:
  - **Do NOT** use `server_default=func.gen_random_uuid()` on transactional or time-series tables (PostgreSQL 16's built-in function emits random UUIDv4, which fragments B-tree primary-key indexes and loses creation-time locality).
  - **Do NOT** mix client-supplied UUIDs for server-owned entities (accept idempotency keys via `Idempotency-Key` header instead).
- **Debug / Audit Helper**: `uuid7_to_datetime(value)` extracts bits `0..47` as a UTC `datetime` strictly for debugging/log inspection (business logic always reads explicit `created_at` / `observed_at` columns).
- **Required Phase 2 Unit Tests**:
  1. `value.version == 7` and `value.variant == uuid.RFC_4122`.
  2. Strict monotonic ordering (`ids[i] < ids[i+1]`) across 10,000 tight-loop calls within the same process.
  3. Lossless PostgreSQL 16 `UUID` round-trip via SQLAlchemy async + `asyncpg`.

---

## 2. Entity-Relationship Diagrams

### 2.1 Identity & Academic Curriculum Domain

```mermaid
erDiagram
    users ||--o| student_profiles : has
    colleges ||--o{ student_profiles : enrolls
    branches ||--o{ student_profiles : studies
    colleges ||--o{ college_branches : offers
    branches ||--o{ college_branches : offered_at
    colleges ||--o{ courses : defines
    branches ||--o{ courses : includes
    semesters ||--o{ courses : schedules
    subjects ||--o{ courses : maps_to
    courses ||--o{ academic_resources : requires
    products ||--o{ academic_resources : fulfills

    users {
        uuid id PK
        varchar email UK
        varchar password_hash
        varchar role
        varchar verification_status
        timestamptz created_at
    }
    student_profiles {
        uuid id PK
        uuid user_id FK
        uuid college_id FK
        uuid branch_id FK
        smallint current_semester
        decimal semester_budget_inr
        jsonb interests
        jsonb ranking_preferences
    }
    colleges {
        uuid id PK
        varchar name
        varchar email_domain
        varchar university_system
        varchar curriculum_version
        varchar city
    }
    branches {
        uuid id PK
        varchar code UK
        varchar name
    }
    semesters {
        smallint number PK
        varchar label
    }
    subjects {
        uuid id PK
        varchar code
        varchar title
        varchar category
    }
    courses {
        uuid id PK
        uuid college_id FK
        uuid branch_id FK
        smallint semester_number FK
        uuid subject_id FK
        varchar curriculum_version
    }
    academic_resources {
        uuid id PK
        uuid course_id FK
        uuid product_id FK
        varchar requirement_level
        text academic_rationale
    }
```

### 2.2 Product Catalog, Specs, Pricing, Reviews & Compatibility Domain

```mermaid
erDiagram
    product_categories ||--o{ products : classifies
    brands ||--o{ products : manufactures
    products ||--o{ product_variants : has_variants
    products ||--o{ product_media : has_media
    product_variants ||--o{ product_specifications : describes
    product_variants ||--o{ offers : offered_by
    sellers ||--o{ offers : lists
    product_variants ||--o{ price_history : tracks
    sellers ||--o{ price_history : observes
    source_provenance ||--o{ price_history : grounds
    product_variants ||--o{ reviews : reviewed_in
    review_sources ||--o{ reviews : categorizes
    reviews ||--o| review_authenticity_assessments : assessed_by
    product_variants ||--o{ student_experiences : experienced_in
    product_variants ||--o{ product_compatibility : source_variant

    product_categories {
        uuid id PK
        uuid parent_id FK
        varchar slug UK
        varchar name
    }
    brands {
        uuid id PK
        varchar name UK
        varchar official_url
    }
    products {
        uuid id PK
        uuid category_id FK
        uuid brand_id FK
        varchar slug UK
        varchar title
        boolean is_active
    }
    product_variants {
        uuid id PK
        uuid product_id FK
        varchar sku_fingerprint UK
        varchar variant_label
        jsonb differentiators
        varchar mpn_or_isbn
    }
    product_specifications {
        uuid id PK
        uuid variant_id FK
        varchar attr_key
        numeric value_numeric
        varchar unit
        text value_text
        uuid provenance_id FK
    }
    product_media {
        uuid id PK
        uuid product_id FK
        varchar media_type
        text url
        text license_note
    }
    sellers {
        uuid id PK
        varchar name
        varchar seller_type
        varchar domain
        numeric reliability_score
    }
    offers {
        uuid id PK
        uuid variant_id FK
        uuid seller_id FK
        decimal current_price
        decimal mrp
        decimal shipping_charge
        decimal other_charges
        char currency
        varchar availability
        varchar price_state
        varchar freshness_tier
        int confirmation_count
        timestamptz last_verified_at
    }
    price_history {
        uuid id PK
        uuid variant_id FK
        uuid seller_id FK
        uuid provenance_id FK
        decimal amount
        char currency
        varchar availability
        varchar price_state
        varchar freshness_tier
        timestamptz observed_at
    }
    review_sources {
        uuid id PK
        varchar source_type UK
        numeric base_trust_weight
    }
    reviews {
        uuid id PK
        uuid variant_id FK
        uuid source_id FK
        uuid author_user_id FK
        smallint rating
        text body
        boolean verified_purchase
        timestamptz reviewed_at
    }
    review_authenticity_assessments {
        uuid id PK
        uuid review_id FK
        varchar label
        numeric confidence
        jsonb shap_drivers
        varchar model_version
    }
    student_experiences {
        uuid id PK
        uuid variant_id FK
        uuid user_id FK
        smallint months_owned
        boolean failure_occurred
        varchar endorsement_type
    }
    product_compatibility {
        uuid id PK
        uuid source_variant_id FK
        uuid target_variant_id FK
        varchar relation_type
        text rule_note
    }
```

### 2.3 Recommendations, Projects, Budget, Marketplace & Ecosystem Domain

```mermaid
erDiagram
    users ||--o{ recommendations : receives
    recommendations ||--|| recommendation_explanations : explained_by
    users ||--o{ projects : owns
    projects ||--o{ project_components : contains
    product_variants ||--o{ project_components : assigned_to
    users ||--o{ budgets : configures
    users ||--o{ shopping_lists : owns
    shopping_lists ||--o{ shopping_list_items : contains
    product_variants ||--o{ discounts : eligible_for
    users ||--o{ marketplace_listings : posts
    marketplace_listings ||--o| rentals : extends_as_rental
    group_buys ||--o{ group_buy_pledges : receives
    lab_assets ||--o{ equipment_bookings : scheduled_in
    users ||--o{ equipment_bookings : reserves
    product_variants ||--o{ price_alerts : monitored_by
    users ||--o{ notifications : receives
    users ||--o{ maintenance_schedules : tracks

    recommendations {
        uuid id PK
        uuid user_id FK
        uuid variant_id FK
        varchar context_type
        varchar score_band
        varchar confidence_band
        timestamptz created_at
    }
    recommendation_explanations {
        uuid id PK
        uuid recommendation_id FK
        jsonb drivers
        jsonb alternatives_diff
        jsonb evidence_summary
        jsonb weights_used
    }
    projects {
        uuid id PK
        uuid user_id FK
        varchar title
        varchar status
    }
    project_components {
        uuid id PK
        uuid project_id FK
        uuid variant_id FK
        int quantity
        varchar slot_role
        boolean auto_added_accessory
    }
    budgets {
        uuid id PK
        uuid user_id FK
        smallint semester_number
        decimal total_cap_inr
        jsonb category_allocations
    }
    shopping_lists {
        uuid id PK
        uuid user_id FK
        varchar title
        varchar list_type
    }
    shopping_list_items {
        uuid id PK
        uuid shopping_list_id FK
        uuid variant_id FK
        int quantity
        varchar acquisition_mode
        varchar status
    }
    discounts {
        uuid id PK
        uuid brand_id FK
        uuid variant_id FK
        boolean requires_college_verification
        varchar official_url
        timestamptz expires_at
    }
    marketplace_listings {
        uuid id PK
        uuid seller_user_id FK
        uuid college_id FK
        uuid variant_id FK
        varchar listing_type
        char condition_grade
        decimal price_inr
        varchar status
    }
    rentals {
        uuid id PK
        uuid listing_id FK
        decimal daily_rate_inr
        decimal semester_rate_inr
        decimal deposit_inr
    }
    lab_assets {
        uuid id PK
        uuid college_id FK
        varchar name
        varchar asset_type
        varchar location
        smallint max_weekly_hours_per_student
        boolean requires_approval
        boolean is_active
    }
    group_buys {
        uuid id PK
        uuid variant_id FK
        uuid college_id FK
        int moq
        int max_participants
        decimal tier_price_inr
        boolean price_confirmed
        timestamptz deadline_at
        varchar status
    }
    group_buy_pledges {
        uuid id PK
        uuid group_buy_id FK
        uuid user_id FK
        timestamptz pledged_at
    }
    equipment_bookings {
        uuid id PK
        uuid user_id FK
        uuid college_id FK
        uuid lab_asset_id FK
        tstzrange slot_range
        varchar status
    }
    price_alerts {
        uuid id PK
        uuid user_id FK
        uuid variant_id FK
        decimal target_price_inr
        int cooldown_hours
    }
    notifications {
        uuid id PK
        uuid user_id FK
        varchar notif_type
        varchar title
        jsonb payload
        timestamptz read_at
    }
    maintenance_schedules {
        uuid id PK
        uuid user_id FK
        uuid variant_id FK
        varchar task_title
        int interval_days
        timestamptz next_due_at
    }
```

---

## 3. Complete Table Reference (51 Physical Tables — Phase 3 Checkpoint B)

| # | Table | Key Columns & Constraints | Critical Indexes |
|---|-------|---------------------------|------------------|
| 1 | `users` | PK `id`; UK `email`; CHECK `role IN ('student','verified_student','senior_contributor','college_admin','platform_admin')`; `verification_status`; `dpdp_consent_at` | `UNIQUE(lower(email))`, `(role)` |
| 2 | `student_profiles` | PK `id`; FK `user_id` (`ON DELETE CASCADE`, UK); FK `college_id`, `branch_id`; CHECK `current_semester BETWEEN 1 AND 10`; `semester_budget_inr >= 0` | `(college_id, branch_id, current_semester)` |
| 3 | `colleges` | PK `id`; UK `(name, city)`; `email_domain` (e.g., `vtu.ac.in`), `university_system`, `curriculum_version`, `is_verified` | `(email_domain)`, `(city)` |
| 4 | `branches` | PK `id`; UK `code` (`CSE`, `ISE`, `ECE`, `EEE`, `ME`, `CE`, `CHE`, `AIML`, custom); `name` | UK `code` |
| 5 | `college_branches` | PK `(college_id, branch_id)`; FKs `ON DELETE CASCADE` | composite PK |
| 6 | `semesters` | PK `number` (`1..10`); `label` | PK |
| 7 | `subjects` | PK `id`; `code`, `title`, `category` (`theory|lab|project|elective`) | `GIN (title gin_trgm_ops)` |
| 8 | `courses` | PK `id`; FKs `college_id`, `branch_id`, `semester_number`, `subject_id`; `curriculum_version`; UK `(college_id, branch_id, semester_number, subject_id, curriculum_version)` | `(college_id, branch_id, semester_number)` |
| 9 | `academic_resources` | PK `id`; FK `course_id`, `product_id` (nullable for generic category needs), `category_id`; CHECK `requirement_level IN ('mandatory','recommended','optional')`; `academic_rationale` | `(course_id, requirement_level)` |
| 10 | `student_checklist_items` | PK `id`; FK `user_id`, `academic_resource_id`; UK `(user_id, academic_resource_id)`; CHECK `status IN ('needed','owned','planned','rented','purchased','skipped')` | `(user_id, status)` |
| 11 | `product_categories` | PK `id`; self-FK `parent_id`; UK `slug`; `spec_schema_json` | `(parent_id)` |
| 12 | `brands` | PK `id`; UK `name`; `official_url`, `support_url` | `GIN (name gin_trgm_ops)` |
| 13 | `products` | PK `id`; FK `category_id`, `brand_id`; UK `slug`; `title`, `description`, `is_active`, `deleted_at` | `GIN (title gin_trgm_ops)`, `(category_id, is_active)` |
| 14 | `product_variants` | PK `id`; FK `product_id`; UK `sku_fingerprint`; `variant_label`, `differentiators JSONB`, `mpn_or_isbn`, `gtin` | `(product_id)`, `(mpn_or_isbn)` |
| 15 | `product_specifications` | PK `id`; FK `variant_id`, `provenance_id`; UK `(variant_id, attr_key)`; `value_numeric`, `unit` (SI base), `value_text`, `value_bool`, `is_verified` | `(attr_key, value_numeric)`, `(variant_id)` |
| 16 | `product_media` | PK `id`; FK `product_id`, `variant_id` (nullable); CHECK `media_type IN ('image','datasheet_pdf','model_3d_glb','model_3d_usdz','pinout_svg')`; `url`, `license_note`, `dimensions_cm JSONB` | `(product_id, media_type)` |
| 17 | `source_provenance` | PK `id`; `source_type` (`official_api|affiliate_feed|campus_store_feed|open_library|google_books|user_submitted|admin_curated|community_verified`); `provider_name`, `external_ref`, `source_url`, `fetched_at` | `(provider_name, fetched_at DESC)` |
| 18 | `sellers` | PK `id`; `name`, `seller_type` (`retailer|distributor|campus_store|manufacturer|peer`), `domain`, `college_id` (nullable), `reliability_score`, `return_policy_days` | `(seller_type, domain)` |
| 19 | `offers` | PK `id`; FK `variant_id`, `seller_id`, `provenance_id`; UK `(variant_id, seller_id, offer_url_hash)`; `current_price`, `mrp`, `shipping_charge` (nullable = unknown), `other_charges`, `currency`, `availability`; CHECK `price_state IN ('live','cached','community_verified','unavailable')`; CHECK `freshness_tier IN ('live_lt_15m','recent_24h','aging_7d','stale_gt_7d','unavailable')`; `confirmation_count INT DEFAULT 0`; `last_verified_at` | `(variant_id, availability, price_state, current_price)` |
| 20 | `price_history` | **Append-only**; PK `id`; FK `variant_id`, `seller_id`, `provenance_id`; `amount >= 0`, `currency`, `shipping_charge`, `availability`; CHECK `price_state IN ('live','cached','community_verified','unavailable')`; CHECK `freshness_tier IN ('live_lt_15m','recent_24h','aging_7d','stale_gt_7d','unavailable')`; `product_url`, `observed_at` (partition-ready by month) | `BRIN (observed_at)`, `(variant_id, observed_at DESC)` |
| 21 | `review_sources` | PK `id`; UK `source_type` (`verified_student|general_customer|expert|manufacturer|marketplace`); `base_trust_weight`, `description` | UK `source_type` |
| 22 | `reviews` | PK `id`; FK `variant_id`, `source_id`, `author_user_id` (nullable), `provenance_id`; CHECK `rating BETWEEN 1 AND 5`; `title`, `body`, `verified_purchase`, `reviewed_at`, `content_hash` | `(variant_id, source_id)`, `UNIQUE(content_hash, variant_id)` |
| 23 | `review_authenticity_assessments` | PK `id`; FK `review_id` (UK); CHECK `label IN ('likely_genuine','suspicious','insufficient_evidence')`; `confidence NUMERIC(4,3)`, `shap_drivers JSONB`, `model_version`, `disclaimer`, `assessed_at` | `(label, confidence)` |
| 24 | `student_experiences` | PK `id`; FK `variant_id`, `user_id`, `branch_id`; `semester_used`, `months_owned >= 0`, `condition_now`, `failure_occurred`, `failure_component`, `endorsement_type` (`recommended|conditional|avoid`), `pros`, `cons` | `(variant_id, months_owned)`, `(variant_id, endorsement_type)` |
| 25 | `brand_reliability_stats` | PK `(brand_id, category_id)`; `sample_size`, `reliability_band`, `failure_rate_ci JSONB`, `updated_at` | composite PK |
| 26 | `recommendations` | PK `id`; FK `user_id`, `variant_id`; `context_type`, `score_band`, `confidence_band`, `created_at` | `(user_id, created_at DESC)` |
| 27 | `recommendation_explanations` | PK `id`; FK `recommendation_id` (UK, `ON DELETE CASCADE`); `drivers JSONB`, `alternatives_diff JSONB`, `spec_comparison JSONB`, `budget_fit JSONB`, `evidence_summary JSONB`, `weights_used JSONB`, `data_limitations JSONB` | UK `recommendation_id` |
| 28 | `product_compatibility` | PK `id`; FK `source_variant_id`, `target_variant_id`; CHECK `relation_type IN ('compatible','requires_accessory','incompatible','alternative_equivalent','voltage_mismatch','pin_conflict')`; `rule_code`, `rule_note`, `provenance_id` | `(source_variant_id, relation_type)` |
| 29 | `software_requirements` | PK `id`; UK `software_slug`; `name`, `min_specs JSONB`, `recommended_specs JSONB`, `branch_tags TEXT[]`, `provenance_id` | `GIN (branch_tags)` |
| 30 | `projects` | PK `id`; FK `user_id`, `branch_id` (nullable); `title`, `description`, `is_template`, `status` | `(user_id)`, `(is_template)` |
| 31 | `project_components` | PK `id`; FK `project_id` (`ON DELETE CASCADE`), `variant_id` (nullable for unmatched placeholder), `quantity > 0`, `slot_role`, `auto_added_accessory`, `unmatched_label` | `(project_id)` |
| 32 | `budgets` | PK `id`; FK `user_id`; UK `(user_id, semester_number)`; `total_cap_inr >= 0`, `currency`, `category_allocations JSONB` | `(user_id)` |
| 33 | `shopping_lists` | PK `id`; FK `user_id`; `title`, `list_type` (`semester|project|custom`), `created_at` | `(user_id)` |
| 34 | `shopping_list_items` | PK `id`; FK `shopping_list_id` (`ON DELETE CASCADE`), `variant_id`, `selected_offer_id` (nullable); `quantity > 0`, `acquisition_mode` (`buy_new|buy_used|rent|share|group_buy`), `status` | `(shopping_list_id)` |
| 35 | `discounts` | PK `id`; FK `brand_id`, `variant_id` (nullable), `provenance_id`; `title`, `discount_type`, `value_text`, `requires_college_verification`, `region`, `official_url`, `expires_at`, `last_verified_at` | `(expires_at, requires_college_verification)` |
| 36 | `marketplace_listings` | PK `id`; FK `seller_user_id`, `college_id`, `variant_id` (nullable), `category_id`; CHECK `listing_type IN ('sale_used','exchange','share','rental','subscription_box_preview')`; CHECK `condition_grade IN ('A','B','C','D')`; `condition_checklist JSONB`, `price_inr`, `desired_trade_category`, `status` | `(college_id, listing_type, status)`, `(category_id, price_inr)` |
| 37 | `rentals` | PK `id`; FK `listing_id` (UK, `ON DELETE CASCADE`); `daily_rate_inr`, `weekly_rate_inr`, `semester_rate_inr`, `deposit_inr`, `available_range DATERANGE` | `GIST (available_range)` |
| 38 | `group_buys` | PK `id`; FK `variant_id`, `college_id`; `moq > 0`, `max_participants >= moq`, `tier_price_inr`, `price_confirmed`, `deadline_at`, `status` | `(college_id, status, deadline_at)` |
| 39 | `group_buy_pledges` | PK `id`; FK `group_buy_id` (`ON DELETE CASCADE`), `user_id`; UK `(group_buy_id, user_id)`; `pledged_at` | `(group_buy_id)` |
| 40 | `lab_assets` | PK `id`; FK `college_id`; `name`, `asset_type`, `location`, `max_weekly_hours_per_student`, `requires_approval`, `is_active` | `(college_id, is_active)` |
| 41 | `equipment_bookings` | PK `id`; FK `user_id`, `college_id`, `lab_asset_id` (`-> lab_assets.id`), `approved_by_user_id`; `slot_range TSTZRANGE`; **PostgreSQL `EXCLUDE USING gist (lab_asset_id WITH =, slot_range WITH &&) WHERE (status IN ('pending','approved'))`** prevents double-booking! | `GIST (lab_asset_id, slot_range)` |
| 42 | `price_alerts` | PK `id`; FK `user_id`, `variant_id`; `target_price_inr`, `drop_pct_threshold`, `cooldown_hours`, `last_triggered_at`, `is_active` | `(variant_id, is_active)` |
| 43 | `notifications` | PK `id`; FK `user_id`; `notif_type`, `title`, `body`, `payload JSONB`, `channel`, `read_at`, `created_at` | `(user_id, read_at, created_at DESC)` |
| 44 | `maintenance_schedules` | PK `id`; FK `user_id`, `variant_id`; `task_title`, `interval_days`, `next_due_at`, `is_muted`, `last_completed_at` | `(is_muted, next_due_at)` |
| 45 | `id_verification_requests` | PK `id`; FK `user_id`, `college_id`, `reviewed_by_id`; `ephemeral_object_key` (nulled post-decision!), `id_hash`, `status`, `expires_at` | `(status, created_at)` |
| 46 | `audit_logs` | **Append-only**; PK `id`; FK `actor_user_id` (nullable); `action`, `resource_type`, `resource_id`, `ip_hash`, `metadata JSONB`, `created_at` | `BRIN (created_at)`, `(resource_type, resource_id)` |
| 47 | `auth_refresh_tokens` | *(Migration `0002`, Checkpoint A)* PK `id`; FK `user_id` (`ON DELETE CASCADE`); `family_id` (rotation/reuse detection); UK `token_hash` (SHA-256); `user_agent`, `ip_hash`, `expires_at`, `revoked_at`, self-FK `replaced_by_token_id` | `(user_id, revoked_at)`, `(family_id)`, `(expires_at)` |
| 48 | `password_reset_tokens` | *(Migration `0002`, Checkpoint A)* PK `id`; FK `user_id` (`ON DELETE CASCADE`); UK `token_hash` (SHA-256); `expires_at`, `used_at`, `ip_hash`, `created_at` | `(user_id, used_at)`, `(expires_at)` |
| 49 | `email_verification_challenges` | *(Migration `0002`, Checkpoint A)* PK `id`; FK `user_id` (`CASCADE`), `college_id` (`RESTRICT`); `institutional_email`, `otp_hash` (SHA-256); CHECK `attempts BETWEEN 0 AND max_attempts`; `expires_at`, `consumed_at` | `(user_id, consumed_at)`, `(expires_at)` |
| 50 | `degree_programmes` | *(Migration `0003`, Checkpoint B)* PK `id`; UK `code` (`BE`, `BTECH`, `MTECH`, `BS`); `name`, CHECK `duration_years BETWEEN 1 AND 6`, CHECK `total_semesters BETWEEN 1 AND 12`, `description`, `is_active` | UK `code` |
| 51 | `academic_years` | *(Migration `0003`, Checkpoint B)* PK `id`; UK `label` (`2025-26`, `2026-27`); CHECK `end_year = start_year + 1`; `is_current` | UK `label` |

### 3.1 Phase 3 Additive Column Summary (`0002` & `0003`)
- **`users` (`0002`)**: `full_name`, `is_active`, `failed_login_attempts` (`>= 0`), `locked_until`, `institutional_email`, `verification_expires_at`.
- **`student_profiles` (`0002` + `0003`)**: `graduation_year` (`2020..2040`), `bio`, `onboarding_completed_at`, FK `degree_programme_id -> degree_programmes.id`, FK `academic_year_id -> academic_years.id`.
- **`colleges` (`0003`)**: `state`, `college_type` (`autonomous|state_university|national_institute|private_university|deemed|other`), `is_demo_seed` (`BOOLEAN NOT NULL DEFAULT false`), index `(state, college_type)`.
- **`branches` (`0003`)**: `department_name`, `description`.
- **`subjects` (`0003`)**: `credits` (`0..12`), `description`, `is_demo_seed`.
- **`courses` (`0003`)**: FK `degree_programme_id`, FK `academic_year_id`, `credits` (`0..12`), `is_demo_seed`.
- **`academic_resources` (`0003`)**: `title`, `description`, `resource_category` (`textbook|computing|electronics_kit|tool|safety_gear|software|lab_manual|calculator|general`), `metadata_json JSONB`, `is_demo_seed`, index `(resource_category, requirement_level)`.

---

## 4. Partitioning & Scaling Strategy

- **`price_history` & `audit_logs`**: Ready for declarative monthly range partitioning on `observed_at` / `created_at` once row counts exceed ~10M rows.
- **No Duplication**: Denormalized snapshot columns on `offers` reflect *only* the latest verified `price_history` observation per `(variant_id, seller_id)` for sub-10ms catalog reads; `price_history` remains the single source of truth.
- **Phase 3 Checkpoint C Verification**: Full disposable-database round-trip (`upgrade head` 51 → `downgrade 20261224_0002` 49 → `downgrade 20261224_0001` 46 → `downgrade base` 0 → `upgrade head` 51) verified alongside `pg_trgm`, `btree_gist`, FKs, CHECKs, GIST exclusion, and idempotent sample seeding (`is_demo_seed=true`, `is_verified=false`).
- **Retention**:
  - `id_verification_requests.ephemeral_object_key` deleted from encrypted object storage immediately after approval/rejection (max 7-day TTL safety sweep).
  - Deleted user accounts retain zero email/name/IP PII (GDPR/DPDP erasure compliance).
