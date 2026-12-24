# InsightEd — REST API Specification (`/api/v1`)

## 1. Conventions & Cross-Cutting Contracts

- **Base URL**: `/api/v1` (plus unversioned `/health/live`, `/health/ready`, `/metrics`).
- **Media Type**: `application/json; charset=utf-8` (except SSE streaming on `/assistant/chat` using `text/event-stream`).
- **Pagination**: Keyset cursor pagination for unbounded lists (`?limit=20&cursor=<opaque>`) and offset pagination for small admin tables.
- **Standard Response Envelope**:
```json
{
  "data": { ... },
  "meta": {
    "request_id": "req_01J...",
    "currency": "INR",
    "generated_at": "2026-12-24T08:30:00Z"
  }
}
```
- **Error Format (RFC 7807 Problem Details)**:
```json
{
  "type": "https://insighted.local/errors/validation-error",
  "title": "Incompatible Component Configuration",
  "status": 422,
  "detail": "ESP32 DevKit v1 (3.3V logic) connected directly to 5V HC-SR04 echo pin without level shifter.",
  "instance": "/api/v1/compatibility/check",
  "errors": [{ "field": "items[1]", "code": "VOLTAGE_MISMATCH" }]
}
```
- **Authentication**:
  - `Authorization: Bearer <short-lived-jwt-15m>`
  - Rotating refresh token in `HttpOnly; Secure; SameSite=Lax` cookie (`POST /auth/refresh`).
- **RBAC Roles**: `student`, `verified_student`, `senior_contributor`, `college_admin`, `platform_admin`.
- **Rate Limit Headers**: `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, `Retry-After` (`429`). In staging/production (`RATE_LIMIT_FAIL_CLOSED=true` enforced by startup validator), Redis unavailability returns `503 Service Unavailable` with `Retry-After: 30` (`R-19`).
- **Idempotency**: Mutating endpoints supporting retries (bookings, pledges, listing creation, verification submit) accept `Idempotency-Key` header.

---

## 2. Endpoint Catalog by Logical Service

### S1 — Authentication & Student Profiles (`/auth`, `/profile`, `/verification`) — *Implemented (Phase 3 Checkpoint A)*

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `POST` | `/auth/register` | Public (RL) | Create account (Argon2id hash, explicit DPDP consent required, `extra="forbid"`) |
| `POST` | `/auth/login` | Public (RL) | Issue short-lived access JWT + rotating `HttpOnly` refresh cookie + double-submit CSRF token |
| `GET` | `/auth/csrf` | Public | Return active CSRF cookie token for browser SPA reload sync (`Cache-Control: no-store`) |
| `POST` | `/auth/refresh` | Cookie + Dual CSRF | Rotate refresh token & detect token-family replay (`Origin` + `X-CSRF-Token` required) |
| `POST` | `/auth/logout` | Cookie + Dual CSRF | Revoke active refresh session & clear cookies |
| `POST` | `/auth/logout-all` | User | Revoke all refresh sessions across devices |
| `GET` | `/auth/me` | User | Return authenticated user identity summary |
| `GET` | `/auth/sessions` | User | List active non-revoked refresh sessions |
| `DELETE` | `/auth/sessions/{id}` | User | Revoke a specific session owned by the current user (`404` anti-IDOR) |
| `POST` | `/auth/password-reset/request` | Public (RL) | Anti-enumeration `202` generic reset request (single-use hashed token emailed) |
| `POST` | `/auth/password-reset/confirm` | Public (RL) | Validate single-use reset token, update Argon2id hash, revoke all sessions |
| `POST` | `/auth/change-password` | User (RL) | Verify current password, update hash, revoke all other sessions |
| `GET` | `/profile` | User | Retrieve student profile, academic context, preferences |
| `PATCH` | `/profile` | User | Update allowlisted fields only (`extra="forbid"` rejects privileged fields) |
| `DELETE` | `/profile` | User | DPDP right-to-erasure (anonymizes PII, purges retained ID files, revokes sessions) |
| `POST` | `/verification/email/request` | User (RL) | Send 6-digit CSPRNG OTP to matching college `email_domain` |
| `POST` | `/verification/email/confirm` | User (RL) | Constant-time verify OTP hash → upgrade `student` to `verified_student` |
| `POST` | `/verification/id-upload` | User (RL) | Upload JPEG/PNG/PDF (`<=5 MB`, magic-byte validated) encrypted with AES-256-GCM |
| `GET` | `/verification/status` | User | Check current verification status & expiry (no file keys exposed) |
| `GET` | `/admin/verifications` | College/Platform Admin | Paginated moderation queue (`college_admin` scoped to own `college_id`) |
| `GET` | `/admin/verifications/{id}/document` | College/Platform Admin | Decrypt & stream ID image in memory (`no-store`, audit-logged) |
| `POST` | `/admin/verifications/{id}/decision` | College/Platform Admin | Approve/reject & **immediately delete encrypted ID file** |

### S2 — Academic Curriculum & Checklists (`/academic`, `/checklist`, `/admin/academic`) — *Implemented (Phase 3 Checkpoint B)*

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/academic/colleges` | Public | Paginated college catalogue (`q`, `city`, `state`, `college_type`, `include_demo`; zero PII) |
| `GET` | `/academic/colleges/{id}` | Public | College detail with mapped branches, degree programmes, and curriculum versions |
| `GET` | `/academic/branches` | Public | Browse engineering branches & departments (`college_id`, `q`) |
| `GET` | `/academic/degrees` | Public | List degree programmes (`is_active`) |
| `GET` | `/academic/years` | Public | List academic years (`is_current`) |
| `GET` | `/academic/semesters` | Public | List semesters `1..10` |
| `GET` | `/academic/subjects` | Public | Search subject catalogue via `pg_trgm` + escaped ILIKE (`q`, `category`, `college_id`, `branch_id`, `semester_number`) |
| `GET` | `/academic/courses` | Public | Query subject-to-semester curriculum mappings |
| `GET` | `/academic/courses/{id}/resources` | Public | Get mandatory/recommended/optional resources with rationale |
| `GET` | `/academic/resources` | Public | Browse categorized academic resources (`q`, `resource_category`, `requirement_level`, `college_id`, `branch_id`, `semester_number`) |
| `GET` | `/academic/requirements` | Optional Auth | Grouped `mandatory`/`recommended`/`optional` requirements (defaults to profile when authenticated) |
| `POST` | `/academic/curricula/import` | College/Platform Admin | Transactional JSON curriculum import (`?dry_run=true` supported; itemized RFC 7807 `422` rollback on error) |
| `GET` | `/checklist` | User | Personalized semester checklist grouped by course with deterministic `readiness_pct` & `has_demo_items` |
| `POST` | `/checklist/sync` | User | Idempotently sync checklist from profile (preserves existing statuses) |
| `PATCH` | `/checklist/items/{id}` | User | Update status (`needed|owned|planned|rented|purchased|skipped`; strict ownership `404`) |
| `POST/PATCH/DELETE` | `/admin/academic/{colleges,branches,degrees,years}` | Platform Admin | Manage global academic entities (all writes audit-logged) |
| `POST/DELETE` | `/admin/academic/colleges/{id}/branches` | College/Platform Admin | Map/unmap branches offered at a college (own college scope enforced) |
| `POST/PATCH/DELETE` | `/admin/academic/{subjects,courses,resources}` | College/Platform Admin | Manage subjects, courses, and resources (own college scope enforced) |
| `GET` | `/academic/lookahead` | User | Future-semester DAG predictor *(deferred to Phase 7)* |

### S3 — Product Discovery (`/products`, `/discover`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/discover/search` | Public | Hybrid product/component/textbook search with parsed query metadata |
| `GET` | `/discover/categories` | Public | Category tree + dynamic facet schemas |
| `GET` | `/products/{slug}` | Public | Full product overview, variants, `product_media` (incl. `.glb`/`.usdz`), badges |
| `GET` | `/products/{slug}/variants` | Public | List distinct variants & SKU differentiators |
| `GET` | `/products/textbooks/lookup` | Public | ISBN-13 lookup (Open Library / Google Books fallback) |

### S4 — Seller & Price Intelligence (`/pricing`, `/discounts`, `/feeds`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/pricing/variants/{id}/offers` | Public | Multi-seller comparison returning `cheapest_offer`, `best_value_offer`, all offers, TAC, staleness tier, provenance |
| `GET` | `/pricing/variants/{id}/history` | Public | Time-series `price_history` filtered by range (`30d|90d|180d|1y|all`) & seller |
| `GET` | `/discounts` | Public | Curated student discounts (marks gated offers as locked for unverified) |
| `GET` | `/discounts/{id}/claim` | Verified Student | Retrieve gated college-ID discount instructions/code |
| `POST` | `/pricing/community-submit` | Verified Student | Submit timestamped community price report (URL + optional proof; tracked under `price_state=community_verified`) |
| `POST` | `/feeds/campus-store/upload` | College Admin | Upload partner campus store CSV/JSON inventory feed |
| `GET` | `/pricing/connectors/health` | Platform Admin | Status, last fetch, rate-limit budget, and error rates per adapter |

**Sample Response (`GET /pricing/variants/{id}/offers`)**:
```json
{
  "data": {
    "variant_id": "01941234-abcd-7ef0-8000-0123456789ab",
    "currency": "INR",
    "cheapest_offer_id": "off_1",
    "best_value_offer_id": "off_2",
    "offers": [
      {
        "id": "off_1",
        "seller_name": "Example Distributor IN",
        "seller_type": "distributor",
        "current_price": 620.00,
        "mrp": 750.00,
        "discount_pct": 17.3,
        "shipping_charge": 120.00,
        "other_charges": 0.00,
        "total_acquisition_cost": 740.00,
        "availability": "in_stock",
        "price_state": "cached",
        "freshness_tier": "recent_24h",
        "confirmation_count": 0,
        "disclaimer": null,
        "last_verified_at": "2026-12-23T11:20:00Z",
        "source_type": "official_api",
        "seller_url": "https://example-distributor.in/..."
      }
    ],
    "used_price_range": { "min": 380.00, "max": 450.00, "sample_count": 3 },
    "rental_price_range": { "daily": 20.00, "semester": 200.00, "sample_count": 1 }
  }
}
```

### S5 — Review Intelligence (`/reviews`, `/experiences`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/reviews/variants/{id}` | Public | Source-partitioned reviews, authenticity counts (`likely_genuine`, `suspicious`, `insufficient_evidence`), SHAP drivers, epistemic disclaimer |
| `GET` | `/reviews/variants/{id}/summary` | Public | Citation-backed pros/cons, quality verification, brand reliability, durability timeline, senior takeaways |
| `POST` | `/reviews/audit` | User | On-demand authenticity audit of user-pasted public review text |
| `POST` | `/experiences` | User | Submit first-party student review / long-term usage update (auto-tagged `verified_student` only if verified) |
| `GET` | `/brands/{id}/reliability` | Public | Category-scoped brand reliability stats with sample sizes |

### S6 — Product Specification Management (`/specs`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `POST` | `/specs/compare` | Public | Normalized side-by-side matrix for 2–4 `variant_id`s with `diff_only` mask & provenance |
| `GET` | `/specs/glossary/{attr_key}` | Public | Verified static plain-language explanation for technical attribute |
| `GET` | `/specs/components/filter` | Public | Parametric electrical/mechanical/filament filter endpoint |

### S7 — Compatibility Checking (`/compatibility`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `POST` | `/compatibility/check` | Public | Deterministic hardware/electrical/bus/pin/accessory validation for a list of `variant_id`s |
| `POST` | `/compatibility/software` | Public | Match laptop/PC `variant_id` against engineering software slugs |
| `GET` | `/compatibility/software-profiles` | Public | List supported engineering software requirement profiles |

### S8 — Recommendation & Ranking (`/recommendations`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `POST` | `/recommendations/rank` | Optional Auth | Multi-criteria ranking with student context, configurable weights, and full 9-field explanations |
| `GET` | `/recommendations/variants/{id}/alternatives` | Public | Lower-TAC compatible swaps and in-stock substitutes |
| `GET` | `/recommendations/weights/presets` | Public | Transparent documented weight presets (Balanced, Budget-First, Longevity, Performance) |

### S9 — AI Assistant (`/assistant`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `POST` | `/assistant/chat` | User | Grounded SSE streaming shopping assistant with tool trace & DB citation IDs |
| `POST` | `/assistant/explain-spec` | Public (RL) | Plain-language spec explanation preserving verified numeric values |
| `POST` | `/assistant/generate-bom` | User | Natural-language project prompt → validated DB-backed BOM + unmatched placeholders |

### S10 — Budget Planning & Kit Builder (`/budget`, `/projects`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/budget` | User | Current semester budget cap, allocations, committed/spent/remaining INR |
| `PUT` | `/budget` | User | Update semester cap & category allocations |
| `POST` | `/budget/emi-calculate` | Public | Deterministic reducing-balance EMI amortization breakdown |
| `GET` | `/shopping-lists` | User | List user shopping lists (semester/project/custom) |
| `POST` | `/shopping-lists/{id}/items` | User | Add/update list items with acquisition mode |
| `GET` | `/projects` / `POST` `/projects` | User | Manage project BOMs & templates |
| `POST` | `/projects/{id}/estimate` | User | 3-scenario budget estimate (All-New / Mixed-Used / Rental) |
| `POST` | `/projects/{id}/build-kit` | User | Seller-consolidated optimized kit builder comparing naive vs bundled shipping |

### S11 — Student Marketplace & Ecosystem (`/marketplace`, `/rentals`, `/group-buys`, `/bookings`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/marketplace/listings` | Public | Browse used/exchange/share/bundle-preview listings with campus filters |
| `POST` | `/marketplace/listings` | Verified Student | Create listing with mandatory condition rubric check |
| `POST` | `/marketplace/condition-check` | Public | Deterministic rubric grader returning `A/B/C/D` & safety caps |
| `POST` | `/marketplace/listings/{id}/inquire` | Verified Student | Start moderated campus-pickup inquiry thread |
| `GET` | `/rentals` | Public | Search peer/partner rentals + Rent-vs-Buy break-even |
| `GET` | `/group-buys` / `POST` `/group-buys/{id}/pledge` | Verified Student | Join/leave cohort bulk-buy pledges (optimistic locking) |
| `GET` | `/bookings/assets` | Verified Student | List college lab equipment assets & open slots |
| `POST` | `/bookings` | Verified Student | Reserve slot (PostgreSQL exclusion constraint prevents double-booking; returns `409 Conflict` if taken) |
| `PATCH` | `/admin/bookings/{id}` | College Admin | Approve/reject lab equipment reservation |

### S12 — Notifications & Reminders (`/alerts`, `/notifications`, `/maintenance`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/alerts/price` / `POST` `/alerts/price` / `DELETE` `/alerts/price/{id}` | User | Manage target-price & %-drop alerts |
| `GET` | `/notifications` | User | Paginated notification inbox |
| `PATCH` | `/notifications/{id}/read` | User | Mark notification read |
| `GET` | `/maintenance` / `POST` `/maintenance/{id}/complete` | User | Equipment maintenance schedule & completion advancement |

### S13 — Admin, Analytics & Explainability (`/admin`)

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| `GET` | `/admin/verifications` / `POST` `/admin/verifications/{id}/decision` | College/Platform Admin | Approve/reject ID verification & trigger immediate image purge |
| `GET` | `/admin/ml/metrics` | Platform Admin | Review classifier calibration (ECE, label distribution, drift) |
| `GET` | `/admin/audit-logs` | Platform Admin | Read-only immutable audit trail |
| `GET` | `/health/live` & `/health/ready` | Public | Container liveness & DB/Redis readiness probes |
