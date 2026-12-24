# InsightEd — Phase 3 API Contracts (`/api/v1`)

All endpoints adhere to the existing Phase 2 conventions:
- **Base Prefix**: `/api/v1`
- **Success Envelope**: `{ "data": <payload>, "meta": { "request_id": "...", "currency": "INR", "generated_at": "..." } }` (paginated lists add `page`, `page_size`, `total`, `total_pages`).
- **Errors**: RFC 7807 `application/problem+json` (`type`, `title`, `status`, `detail`, `instance`, `errors`, `request_id`).
- **Strict DTO Validation**: Every request model sets `model_config = ConfigDict(extra="forbid")` — unexpected privileged fields (e.g., `role`, `verification_status`, `is_active`) return **`422 Unprocessable Entity`**.
- **IDs**: RFC 9562 UUIDv7 strings on all entity identifiers.
- **No Secret Leakage**: `password_hash`, `token_hash`, `otp_hash`, `ephemeral_object_key`, raw OTPs, and raw reset tokens are **never** returned in any API response.

---

## 1. S1 — Identity & Authentication Endpoints

### 1.1 Auth & Session Lifecycle (`/api/v1/auth`)

| Method | Path | Auth | Rate Limit | Status | Description |
|--------|------|------|------------|--------|-------------|
| `POST` | `/auth/register` | Public | 5 / 15m / IP | `201` | Create `student` account; requires `dpdp_consent: true`; ignores/rejects `role` |
| `POST` | `/auth/login` | Public | 10 / 15m / IP+email | `200` | Verify credentials (timing-safe dummy Argon2 on unknown email); issue access JWT + `HttpOnly` refresh cookie |
| `POST` | `/auth/refresh` | Cookie + Dual CSRF | 20 / 5m / IP | `200` | Rotate refresh token; **if revoked token reused, revoke entire `family_id` & return `401`** (requires `Origin` + `X-CSRF-Token`) |
| `GET` | `/auth/csrf` | Public (CORS-restricted) | — | `200` | Return active double-submit CSRF cookie value (`Cache-Control: no-store`) for cross-port SPA reload sync |
| `POST` | `/auth/logout` | Cookie + Dual CSRF | 20 / 5m / IP | `204` | Revoke active refresh session & clear cookies (`Origin` + `X-CSRF-Token`) |
| `POST` | `/auth/logout-all` | Bearer | 10 / 5m / User | `204` | Revoke all refresh token families for current user |
| `GET` | `/auth/me` | Bearer | 60 / min / User | `200` | Return authenticated user identity (`id`, `email`, `full_name`, `role`, `verification_status`, `onboarding_completed`) |
| `GET` | `/auth/sessions` | Bearer | 30 / min / User | `200` | List active non-revoked refresh sessions (sanitized: `id`, `user_agent`, `created_at`, `expires_at`, `is_current`) |
| `DELETE` | `/auth/sessions/{id}` | Bearer | 20 / min / User | `204` | Revoke a specific session owned by `current_user` (`404` if not owned/missing) |
| `POST` | `/auth/password-reset/request` | Public | 5 / 15m / IP+email | **`202`** | **Always returns identical generic message** regardless of email existence (anti-enumeration) |
| `POST` | `/auth/password-reset/confirm` | Public | 10 / 15m / IP | `200` | Validate single-use unexpired reset token, update Argon2id hash, revoke all active refresh sessions |
| `POST` | `/auth/change-password` | Bearer | 5 / 15m / User | `200` | Verify `current_password`, update hash, revoke all *other* sessions |

#### Key Request / Response Schemas (S1 Auth)
- **`POST /auth/register`**:
  - Body: `{ "email": "student@example.ac.in", "password": "...", "full_name": "Aarav K", "dpdp_consent": true }`
  - Password rules: `10..128` chars, rejects common breached literals / email substring / whitespace-only.
  - Response `201`: `{ "data": { "user": { "id": "...", "email": "...", "full_name": "...", "role": "student", "verification_status": "unverified", "dpdp_consent_at": "..." } } }`
  - Duplicate email: **`409 Conflict`** *(note: see `PHASE_3_SECURITY_REVIEW.md` regarding explicit trade-off note vs enumeration)*.
- **`POST /auth/login`**:
  - Body: `{ "email": "...", "password": "..." }`
  - Response `200`: `{ "data": { "access_token": "<jwt-15m>", "token_type": "bearer", "expires_in": 900, "user": { ... } } }` + `Set-Cookie: insighted_refresh=<opaque>; HttpOnly; SameSite=Lax; Path=/api/v1/auth` (`Secure` enforced outside `APP_ENV=development`).
  - Failed login / locked account: **`401 Unauthorized`** (generic `"Invalid email or password."` for bad creds; **`423 Locked`** after threshold lockout with retry time).

### 1.2 Profile Management & DPDP Erasure (`/api/v1/profile`)

| Method | Path | Auth | Status | Description |
|--------|------|------|--------|-------------|
| `GET` | `/profile` | Bearer | `200` | Return combined user summary + `student_profile` (college, branch, degree, academic year, semester, budget, equipment, interests, onboarding status) |
| `PATCH` | `/profile` | Bearer | `200` | Update allowlisted fields ONLY (`full_name`, `college_id`, `branch_id`, `degree_programme_id`, `academic_year_id`, `current_semester`, `graduation_year`, `semester_budget_inr`, `bio`, `interests`, `existing_equipment`, `ranking_preferences`, `complete_onboarding`). Rejects `role`, `verification_status`, `is_active`, `email`, `user_id` via `extra="forbid"` (`422`) |
| `DELETE` | `/profile` | Bearer | `200` | DPDP Right to Erasure: requires `{ "confirm_delete": true, "password": "..." }`; anonymizes email/name/bio/institutional_email, clears password hash, deletes active ephemeral ID files, revokes all sessions, records anonymized `audit_logs` entry |

### 1.3 Student Verification & Admin Moderation (`/api/v1/verification`, `/api/v1/admin`)

| Method | Path | Auth | Rate Limit | Status | Description |
|--------|------|------|------------|--------|-------------|
| `POST` | `/verification/email/request` | Bearer | 3 / hr / User | `202` | Send 6-digit CSPRNG OTP to college email matching selected college's `email_domain`; stores SHA-256 hash (`10m` TTL) |
| `POST` | `/verification/email/confirm` | Bearer | 10 / 15m / User | `200` | Constant-time verify OTP hash (`max_attempts=5`); transitions `verification_status` → `email_verified` & `role` → `verified_student` (only if currently `student`) |
| `POST` | `/verification/id-upload` | Bearer | 3 / day / User | `201` | Multipart upload (`JPEG`/`PNG`/`PDF`, `<= 5 MB`, magic-byte check); encrypts via AES-256-GCM to `ephemeral_uploads`; stores salted `id_hash`; returns metadata (never path/key) |
| `GET` | `/verification/status` | Bearer | 30 / min / User | `200` | Current `verification_status`, `verification_expires_at`, pending request status & decision timestamps (no file keys!) |
| `GET` | `/admin/verifications` | `college_admin` / `platform_admin` | 30 / min | `200` | Paginated pending queue (`college_admin` scoped strictly to own `college_id`) |
| `GET` | `/admin/verifications/{id}/document` | `college_admin` / `platform_admin` | 20 / min | `200` | Decrypt & stream ID image in memory with `Cache-Control: no-store` (`college_admin` scoped to own college); logs `verification.document_viewed` audit event |
| `POST` | `/admin/verifications/{id}/decision` | `college_admin` / `platform_admin` | 30 / min | `200` | Body: `{ "decision": "approved" | "rejected", "reason": "..." }`; **deletes encrypted file immediately**, sets `ephemeral_object_key = NULL`, updates status/expiry, logs audit event |
| `GET` | `/admin/audit-logs` | `platform_admin` | 30 / min | `200` | Paginated read-only `audit_logs` filterable by `action`, `resource_type`, `actor_user_id`, date range |

---

## 2. S2 — Academic Intelligence Endpoints

### 2.1 Public Catalogue & Browsing (`/api/v1/academic`)

All list endpoints accept `?page=1&page_size=20` (`page_size` clamped `1..100`) and return pagination metadata plus `is_demo_seed` flags honestly on every demo row.

| Method | Path | Auth | Query Filters | Description |
|--------|------|------|---------------|-------------|
| `GET` | `/academic/colleges` | Public | `q`, `city`, `state`, `college_type`, `include_demo` (default `true`) | Search/list colleges with branch count & verification/demo flags |
| `GET` | `/academic/colleges/{id}` | Public | — | College details incl. mapped branches, supported degrees & curriculum versions |
| `GET` | `/academic/branches` | Public | `college_id`, `q` | List engineering branches & departments |
| `GET` | `/academic/degrees` | Public | `is_active` | List degree programmes (`B.E.`, `B.Tech`, `M.Tech`, etc.) |
| `GET` | `/academic/years` | Public | `is_current` | List academic years (`2025-26`, `2026-27`, ...) |
| `GET` | `/academic/semesters` | Public | — | List semesters `1..10` |
| `GET` | `/academic/subjects` | Public | `q` (`pg_trgm`), `category`, `college_id`, `branch_id`, `semester_number` | Searchable subject catalogue |
| `GET` | `/academic/courses` | Public | `college_id`, `branch_id`, `degree_programme_id`, `academic_year_id`, `semester_number`, `curriculum_version` | Mapped subject-to-semester curriculum courses |
| `GET` | `/academic/courses/{id}/resources` | Public | `requirement_level`, `resource_category` | Resources mapped to a course with `academic_rationale` & `is_demo_seed` |
| `GET` | `/academic/resources` | Public | `q`, `resource_category`, `requirement_level`, `college_id`, `branch_id`, `semester_number` | Browse/filter academic resource catalogue across courses |
| `GET` | `/academic/requirements` | Optional Auth | `college_id`, `branch_id`, `semester_number` (defaults to current user profile when authenticated) | Semester-wise grouped requirements (`mandatory`, `recommended`, `optional`) |

### 2.2 Personalized Academic Checklist (`/api/v1/checklist`)

| Method | Path | Auth | Status | Description |
|--------|------|------|--------|-------------|
| `GET` | `/checklist` | Bearer | `200` | Return current user's checklist grouped by course/subject with counts (`total`, `owned`, `needed`, `planned`, `rented`, `purchased`, `skipped`, `readiness_pct`, `has_demo_items`) |
| `POST` | `/checklist/sync` | Bearer | `200` | Idempotently sync checklist rows from student's profile (`college_id`, `branch_id`, `current_semester`, optional `degree_programme_id`); preserves existing item statuses; returns `{ "added": N, "total": M }` |
| `PATCH` | `/checklist/items/{id}` | Bearer | `200` | Update status (`needed|owned|planned|rented|purchased|skipped`); **strict ownership check** (`item.user_id == current_user.id`, returns `404` for other users' items) |

### 2.3 Administrative Academic Management (`/api/v1/admin/academic` & `/api/v1/academic/curricula/import`)

All write endpoints require `role IN ('college_admin', 'platform_admin')` (`college_admin` restricted to own `college_id` for college-scoped writes) and record immutable `audit_logs` events:

| Method | Path | Auth | Description |
|--------|------|------|-------------|
| `POST` / `PATCH` / `DELETE` | `/admin/academic/colleges` (`/{id}`) | `platform_admin` | Manage college catalogue entries |
| `POST` / `DELETE` | `/admin/academic/colleges/{id}/branches` (`/{branch_id}`) | `platform_admin` / own `college_admin` | Map/unmap branches offered at a college |
| `POST` / `PATCH` / `DELETE` | `/admin/academic/branches` (`/{id}`) | `platform_admin` | Manage engineering branches & departments |
| `POST` / `PATCH` / `DELETE` | `/admin/academic/degrees` (`/{id}`) | `platform_admin` | Manage degree programmes |
| `POST` / `PATCH` / `DELETE` | `/admin/academic/years` (`/{id}`) | `platform_admin` | Manage academic years |
| `POST` / `PATCH` / `DELETE` | `/admin/academic/subjects` (`/{id}`) | `platform_admin` / `college_admin` | Manage subject catalogue |
| `POST` / `PATCH` / `DELETE` | `/admin/academic/courses` (`/{id}`) | `platform_admin` / own `college_admin` | Manage course / curriculum mappings |
| `POST` / `PATCH` / `DELETE` | `/admin/academic/resources` (`/{id}`) | `platform_admin` / own `college_admin` | Manage academic resources & requirement levels |
| `POST` | `/academic/curricula/import` | `platform_admin` / own `college_admin` | Transactional JSON curriculum import with strict schema validation, dry-run flag (`?dry_run=true`), `is_demo_seed` support, and line/entry error report |

---

## 3. Standard Error Codes Used in Phase 3

| HTTP | Error `type` Suffix | When Returned |
|------|---------------------|---------------|
| `400` | `bad-request` | Malformed multipart upload, invalid CSRF `Origin`, missing DPDP consent |
| `401` | `unauthorized` | Missing/expired/invalid JWT, bad login credentials, revoked/reused refresh cookie |
| `403` | `forbidden` | Insufficient RBAC role or cross-college admin access attempt |
| `404` | `not-found` | Missing entity or resource owned by another user (prevents IDOR existence leak) |
| `409` | `conflict` | Duplicate email, duplicate college `(name, city)`, duplicate course mapping |
| `413` | `payload-too-large` | ID upload exceeds 5 MB |
| `415` | `unsupported-media-type` | ID upload magic bytes fail JPEG/PNG/PDF check |
| `422` | `validation-error` | Pydantic v2 validation failure or rejected unexpected fields (`extra="forbid"`) |
| `423` | `account-locked` | Temporary brute-force login lockout active |
| `429` | `rate-limited` | Redis sliding-window rate limit exceeded (includes `Retry-After`) |
| `503` | `http-503` | Staging/production fail-closed rate limiter (`R-19`) when Redis is unreachable (`Retry-After: 30`) |
