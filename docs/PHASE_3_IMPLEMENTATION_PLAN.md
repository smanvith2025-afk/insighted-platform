# InsightEd — Phase 3 Implementation Plan & Readiness Assessment

**Scope**: S1 (`auth_profiles`) — Identity & Authentication + S2 (`academic`) — Academic Intelligence  
**Status**: **COMPLETE — Checkpoints A (`9bfb35a`), B (`7b59edb`), and C (Integration, Regression & R-19 Safeguards) verified** on `feat/phase-3-identity-academic` (51 tables at revision `20261224_0003`). Phase 4 has NOT started.  
**Baseline Commit**: `main` @ `3fffa3e`  
**Planned Working Branch**: `feat/phase-3-identity-academic` (branched cleanly from `3fffa3e` upon approval)

---

## 1. Verified Phase 2 Baseline Readiness

| Component | Verified State (`3fffa3e`) |
|-----------|------------------------------|
| Git Repository | Clean `main` branch (`d5b178e` → `3791a4e` → `3fffa3e`); `.env` ignored; zero hardcoded secrets |
| Backend Runtime | Python `3.12.16` (Docker), FastAPI `0.168.4`, SQLAlchemy `2.1.10` async (`asyncpg`), Alembic `1.20.1`, Pydantic `2.14.4`, `uuid6 2025.0.1` |
| Database | PostgreSQL `16-alpine` with `pg_trgm` & `btree_gist`; **46 physical tables** at revision `20261224_0001` |
| Async & Cache | Redis `7-alpine` (`--maxmemory 128mb --maxmemory-policy allkeys-lru --appendonly no`), Celery `5.7.0` worker (`--concurrency=2`) & Beat |
| Frontend | Next.js `15.5.31`, React `19.3.1`, React DOM `19.3.1`, TypeScript strict, Tailwind CSS `v4`, `postcss@8.5.35` override deduped |
| Security Audits | `npm audit --omit=dev`: **0 vulnerabilities**; `npm audit`: **0 vulnerabilities** |
| Memory Footprint | **~291 MiB total RAM** across all 6 containers (well within 16 GB Windows host / ~8.3 GB WSL2 cap) |
| Existing S1/S2 Code | Scaffolded stubs only (`router.py` `/status` + Phase 2 ORM `models.py`); zero Phase 3 business logic |

---

## 2. Contradictions & Gaps Identified Between Phase 1/2 Specs and Phase 3 Scope

| # | Gap / Contradiction | Impact | Concrete Resolution |
|---|---------------------|--------|---------------------|
| **G-01** | **Durable Auth Persistence vs Volatile Redis**: `docker-compose.yml` configures Redis with `--maxmemory-policy allkeys-lru --appendonly no`. Storing refresh-token family revocation, password-reset tokens, or email OTP hashes solely in Redis risks silent eviction and lost revocations on restart. | Security (replay / broken revocation) | Add **3 durable PostgreSQL tables** via additive Migration `0002`: `auth_refresh_tokens`, `password_reset_tokens`, and `email_verification_challenges`. Use Redis strictly for **sliding-window rate limiting** and short-lived caching (with safe fail-open/in-DB fallback note). |
| **G-02** | **Missing S2 Entities (`degree_programmes`, `academic_years`) & Phase 4 Coupling on `academic_resources`**: Phase 2 baseline has `colleges`, `branches`, `semesters`, `subjects`, `courses`, and `academic_resources` (referencing Phase 4 `products`/`product_categories`). Phase 3 requires degree programmes, academic years, and browsable academic resources *without* implementing Phase 4's product catalog or inventing fake products. | Functional completeness | Add **2 new tables** (`degree_programmes`, `academic_years`) and additive standalone columns on `academic_resources` (`title`, `description`, `resource_category`, `metadata_json`, `is_demo_seed`) via additive Migration `0003`. `product_id` and `category_id` remain nullable until Phase 4 links them cleanly. |
| **G-03** | **Phase 2 Schema Count Test Assertion Coupling**: `backend/tests/test_schema_and_celery.py` currently asserts `len(Base.metadata.tables) == 46` and `db_tables == 46`. Additive Phase 3 migrations expand the schema to **49 tables** (Checkpoint A) and **51 tables** (Checkpoint B). | CI / regression break | Update the exact table-count assertion transparently at Checkpoint A (`49`) and Checkpoint B (`51`), keeping full `db_tables == orm_tables` parity checks intact. Update `docs/DATABASE_DESIGN.md` at Checkpoint C. |
| **G-04** | **Missing Auth & Crypto Backend Packages**: `backend/pyproject.toml` does not yet include `argon2-cffi`, `PyJWT`, `email-validator`, `python-multipart`, or `cryptography`. | Blocks Argon2id, JWT, strict email DTOs, multipart ID upload, and AES-256-GCM encryption | Add **only these 5 lightweight pure/wheel packages** to `backend/pyproject.toml` in Checkpoint A. **Zero new frontend npm packages** required in Phase 3. |
| **G-05** | **Email Delivery Without Paid APIs or Heavy Containers**: Password reset & `.ac.in` OTP require sending emails, yet Phase 3 prohibits paid APIs, extra containers, and exposing tokens/OTPs in API responses or logs. | Dev/testability vs security | Define `EmailDeliveryProvider` ABC in `app/core/email.py`: (a) `InMemoryEmailProvider` for automated tests, (b) `SmtpEmailProvider` (env-configured SMTP for staging/prod), and (c) `LocalDevFileOutboxProvider` **gated strictly by `APP_ENV=development`** writing to a gitignored `/tmp` outbox directory (`0600`). API responses never leak OTPs or reset tokens. |
| **G-06** | **Ephemeral ID Storage Without Extra MinIO Container (16 GB RAM)**: `SECURITY_DESIGN.md` specifies encrypted private object storage for Tier 2 College ID uploads, but running MinIO/LocalStack adds ~300–500 MiB RAM unnecessarily during local dev. | Resource constraint | Define `EphemeralDocumentStore` ABC (`app/modules/auth_profiles/storage.py`) defaulting to **AES-256-GCM (`cryptography`) encrypted files** stored inside a dedicated non-webroot Docker volume (`ephemeral_uploads`, mode `0700`), with immediate deletion on admin decision + daily Celery Beat 7-day purge sweep. Interface swaps cleanly to S3/R2 in Phase 10. |
| **G-07** | **`Secure` Cookie Flag on Local HTTP vs Production HTTPS**: `SECURITY_DESIGN.md` mandates `HttpOnly; Secure; SameSite=Lax` refresh cookies, which browsers refuse over plain `http://localhost:3000` in certain tools/clients unless TLS is enabled locally. | Local dev usability vs prod safety | Add `COOKIE_SECURE: bool` env setting. Startup validator **enforces `COOKIE_SECURE=True` whenever `APP_ENV != "development"`**. Pair with strict `Origin` header CSRF verification on `/auth/refresh` and `/auth/logout`. |
| **G-08** | **Multi-College Support & Honest Demo Seed Data**: Seed data must support multiple Indian engineering colleges (never hardcoding RVCE only) and must never fabricate official syllabi disguised as verified university data. | Product honesty & flexibility | Seed 3 clearly labeled representative sample college archetypes (e.g., *Autonomous Institute Sample — Bengaluru*, *State Technical University Sample — Chennai*, *National Institute Sample — Warangal*) with **`is_demo_seed = true`**, `is_verified = false`, and explicit **`Sample / Demo Curriculum`** UI badges + API flags. |

*(Note: `PHASE_3` also does **not** retroactively alter `20261224_0001_initial_46_table_schema.py` — all schema changes are strictly additive migrations chained via `down_revision`.)*

---

## 3. Database Table Reuse & Additive Migrations

### 3.1 Existing Baseline Tables Reused (12 Tables — Zero Destructive Changes)
- **S1 Reuses (4)**: `users` (`#1`), `student_profiles` (`#2`), `id_verification_requests` (`#45`), `audit_logs` (`#46` via S13 read/write service interface).
- **S2 Reuses (8)**: `colleges` (`#3`), `branches` (`#4`), `college_branches` (`#5`), `semesters` (`#6`), `subjects` (`#7`), `courses` (`#8`), `academic_resources` (`#9`), `student_checklist_items` (`#10`).

### 3.2 Migration 1 (Checkpoint A): `20261224_0002_phase3_s1_identity_security.py`
`down_revision = "20261224_0001"` | Table count: **46 → 49**

| Change | Table | Details (All PKs use UUIDv7 via `new_uuid7()`) |
|--------|-------|------------------------------------------------|
| **New Table #47** | `auth_refresh_tokens` | `id UUID PK`, `user_id FK->users(id) ON DELETE CASCADE`, `family_id UUID NOT NULL` (rotation/reuse detection), `token_hash VARCHAR(64) UNIQUE NOT NULL` (SHA-256), `user_agent VARCHAR(255)`, `ip_hash VARCHAR(128)`, `expires_at TIMESTAMPTZ NOT NULL`, `revoked_at TIMESTAMPTZ`, `replaced_by_token_id UUID FK->auth_refresh_tokens(id) ON DELETE SET NULL`, `created_at TIMESTAMPTZ NOT NULL`. Indexes: `(user_id, revoked_at)`, `(family_id)`, `(expires_at)`. |
| **New Table #48** | `password_reset_tokens` | `id UUID PK`, `user_id FK->users(id) ON DELETE CASCADE`, `token_hash VARCHAR(64) UNIQUE NOT NULL` (SHA-256), `expires_at TIMESTAMPTZ NOT NULL`, `used_at TIMESTAMPTZ`, `ip_hash VARCHAR(128)`, `created_at TIMESTAMPTZ NOT NULL`. Indexes: `(user_id, used_at)`, `(expires_at)`. |
| **New Table #49** | `email_verification_challenges` | `id UUID PK`, `user_id FK->users(id) ON DELETE CASCADE`, `college_id FK->colleges(id) ON DELETE RESTRICT`, `institutional_email VARCHAR(320) NOT NULL`, `otp_hash VARCHAR(64) NOT NULL` (SHA-256), `attempts SMALLINT NOT NULL DEFAULT 0`, `max_attempts SMALLINT NOT NULL DEFAULT 5`, `expires_at TIMESTAMPTZ NOT NULL`, `consumed_at TIMESTAMPTZ`, `created_at TIMESTAMPTZ NOT NULL`. Check: `attempts BETWEEN 0 AND max_attempts`. Indexes: `(user_id, consumed_at)`, `(expires_at)`. |
| **Additive Columns** | `users` | `full_name VARCHAR(160)`, `is_active BOOLEAN NOT NULL DEFAULT true`, `failed_login_attempts SMALLINT NOT NULL DEFAULT 0`, `locked_until TIMESTAMPTZ`, `institutional_email VARCHAR(320)`, `verification_expires_at TIMESTAMPTZ`. |
| **Additive Columns** | `student_profiles` | `graduation_year SMALLINT`, `bio VARCHAR(500)`, `onboarding_completed_at TIMESTAMPTZ`. Check: `graduation_year IS NULL OR graduation_year BETWEEN 2020 AND 2040`. |

### 3.3 Migration 2 (Checkpoint B): `20261224_0003_phase3_s2_academic_catalogue.py`
`down_revision = "20261224_0002"` | Table count: **49 → 51**

| Change | Table | Details (All PKs use UUIDv7 via `new_uuid7()`) |
|--------|-------|------------------------------------------------|
| **New Table #50** | `degree_programmes` | `id UUID PK`, `code VARCHAR(32) UNIQUE NOT NULL` (e.g., `BTECH`, `BE`, `MTECH`, `BS`), `name VARCHAR(160) NOT NULL`, `duration_years SMALLINT NOT NULL`, `total_semesters SMALLINT NOT NULL`, `description TEXT`, `is_active BOOLEAN NOT NULL DEFAULT true`. Check: `duration_years BETWEEN 1 AND 6`, `total_semesters BETWEEN 1 AND 12`. |
| **New Table #51** | `academic_years` | `id UUID PK`, `label VARCHAR(32) UNIQUE NOT NULL` (e.g., `2025-26`, `2026-27`), `start_year SMALLINT NOT NULL`, `end_year SMALLINT NOT NULL`, `is_current BOOLEAN NOT NULL DEFAULT false`. Check: `end_year = start_year + 1`. |
| **Additive Columns** | `student_profiles` | `degree_programme_id UUID FK->degree_programmes(id) ON DELETE SET NULL`, `academic_year_id UUID FK->academic_years(id) ON DELETE SET NULL`. |
| **Additive Columns** | `colleges` | `state VARCHAR(100)`, `college_type VARCHAR(48)` (`CHECK IN ('autonomous','state_university','national_institute','private_university','deemed','other')`), `is_demo_seed BOOLEAN NOT NULL DEFAULT false`. Index: `(state, college_type)`. |
| **Additive Columns** | `branches` | `department_name VARCHAR(180)`, `description TEXT`. |
| **Additive Columns** | `subjects` | `credits NUMERIC(3,1)`, `description TEXT`, `is_demo_seed BOOLEAN NOT NULL DEFAULT false`. Check: `credits IS NULL OR credits BETWEEN 0 AND 12`. |
| **Additive Columns** | `courses` | `degree_programme_id UUID FK->degree_programmes(id) ON DELETE SET NULL`, `academic_year_id UUID FK->academic_years(id) ON DELETE SET NULL`, `credits NUMERIC(3,1)`, `is_demo_seed BOOLEAN NOT NULL DEFAULT false`. |
| **Additive Columns** | `academic_resources` | `title VARCHAR(255) NOT NULL DEFAULT ''` *(server default removed after backfill if needed, or populated for all new rows)*, `description TEXT`, `resource_category VARCHAR(48) NOT NULL DEFAULT 'general'` (`CHECK IN ('textbook','computing','electronics_kit','tool','safety_gear','software','lab_manual','calculator','general')`), `metadata_json JSONB NOT NULL DEFAULT '{}'`, `is_demo_seed BOOLEAN NOT NULL DEFAULT false`. Index: `(resource_category, requirement_level)`. |

---

## 4. Exact Incremental Execution Sequence (Mandatory Checkpoints)

```mermaid
flowchart LR
    B["Branch: feat/phase-3-identity-academic (from 3fffa3e)"]
    CA["Checkpoint A: S1 Identity & Auth"]
    GA{{"Gate A: Review & Approve S1"}}
    CB["Checkpoint B: S2 Academic Intelligence"]
    GB{{"Gate B: Review & Approve S2"}}
    CC["Checkpoint C: Integration, QA & Docs"]
    GC{{"Gate C: Phase 3 Complete"}}

    B --> CA --> GA --> CB --> GB --> CC --> GC
```

### Step 0 — Branch Setup
- Create `feat/phase-3-identity-academic` from verified `main` @ `3fffa3e`.

### Checkpoint A — S1 Identity & Authentication
1. Add 5 lightweight backend deps (`argon2-cffi`, `PyJWT`, `email-validator`, `python-multipart`, `cryptography`) to `backend/pyproject.toml`.
2. Add env settings to `backend/app/core/config.py` and `.env.example` (`COOKIE_SECURE`, `ID_ENCRYPTION_KEY`, `EMAIL_PROVIDER`, `SMTP_*`, `EPHEMERAL_UPLOAD_DIR`, `RATE_LIMIT_ENABLED`).
3. Create additive Migration `20261224_0002_phase3_s1_identity_security.py` + update S1 ORM models (`auth_profiles/models.py`) + register 3 new models in `app/models/__init__.py`.
4. Add core security infrastructure:
   - `backend/app/core/security.py` (Argon2id hashing/verify + dummy verify for timing safety, JWT encode/decode, SHA-256 token hashing, CSPRNG OTP/reset tokens, FastAPI `get_current_user` & `require_roles(...)` guards).
   - `backend/app/core/rate_limit.py` (Redis sliding-window rate limiter dependency with RFC 7807 `429` + `Retry-After` headers).
   - `backend/app/core/email.py` (`EmailDeliveryProvider` ABC + `InMemoryEmailProvider`, `LocalDevFileOutboxProvider`, `SmtpEmailProvider`).
   - `backend/app/modules/analytics_explainability/service.py` (minimal `record_audit_event()` helper writing immutable `audit_logs` rows with hashed IPs).
5. Implement S1 module (`auth_profiles/`): `schemas.py`, `repository.py`, `storage.py` (AES-256-GCM ephemeral file store), `service.py`, `router.py` (auth, session refresh/revoke, password reset, profile CRUD + DPDP erasure, `.ac.in` OTP + ID upload, admin verification queue/decision + immediate deletion), `events.py`, plus Celery Beat daily 7-day stale ID sweep task.
6. Implement S1 frontend foundation & pages:
   - `frontend/src/lib/auth.ts` + `frontend/src/components/auth-provider.tsx` (in-memory access JWT + silent refresh cookie rotation; zero `localStorage` tokens!).
   - `frontend/src/components/app-shell.tsx` (accessible responsive dark-first navigation).
   - Pages: `/register`, `/login`, `/forgot-password`, `/reset-password`, `/profile` (profile editor, active sessions list, `.ac.in` OTP & ID upload verification, DPDP account deletion), `/admin/verifications` (admin queue + delete-on-decision).
7. Run Checkpoint A test suite, `ruff`, `mypy`, `pytest` (updating table count to `49`), `eslint`, `tsc --noEmit`, `vitest`, `next build`, security checks, Docker rebuild (`backend`, `celery-worker`, `celery-beat`, `frontend`).
8. Commit S1 separately on `feat/phase-3-identity-academic` → **STOP & report Checkpoint A**. Do **NOT** begin S2 until Checkpoint A passes.

### Checkpoint B — S2 Academic Intelligence
1. Create additive Migration `20261224_0003_phase3_s2_academic_catalogue.py` + update S2 ORM models (`academic/models.py`) + register 2 new models in `app/models/__init__.py`.
2. Add **clearly labeled sample seed module** `backend/app/modules/academic/seed.py` (idempotent CLI script `python -m app.modules.academic.seed` — **never auto-overwrites real admin data**):
   - Default branches (`CSE`, `ISE`, `ECE`, `EEE`, `ME`, `CE`, `CHE`, `AIML`), semesters `1..10`, degrees (`B.E.`, `B.Tech`, `M.Tech`, `B.S.`), academic years (`2025-26`, `2026-27`).
   - 3 sample Indian engineering college archetypes across 3 cities/states (`is_demo_seed = true`, `is_verified = false`) with clearly labeled sample courses, subjects, and standalone academic resources.
3. Implement S2 module (`academic/`): `schemas.py`, `repository.py`, `service.py`, `router.py` (public catalogue search/filter/pagination, subject-to-semester & course-to-resource mappings, semester requirements aggregator, checklist sync/update owned by authenticated user, admin CRUD + transactional JSON curriculum import).
4. Update S1 onboarding profile PATCH validation so selected `college_id`, `branch_id`, `degree_programme_id`, `academic_year_id`, and `current_semester` validate cleanly against S2 records (via S2 read service interface — zero cross-module raw SQL!).
5. Implement S2 frontend pages & components:
   - `/onboarding` (multi-step college → degree/branch → year/semester → budget/existing gear → checklist sync).
   - `/dashboard` (authenticated academic summary, real DB checklist readiness %, mandatory gaps — honest empty states if incomplete!).
   - `/academic/colleges` (searchable multi-college catalogue + department/degree details + `Demo / Sample Curriculum` badge).
   - `/academic/subjects` (subject catalogue with `pg_trgm` search, category/semester/branch filters).
   - `/academic/resources` (resource catalogue with category & mandatory/recommended/optional filters).
   - `/checklist` (semester checklist grouped by subject, live status updates, progress calculation, filter controls).
   - `/admin/academic` (RBAC-protected admin UI for colleges, branches, subjects, courses, resources, and JSON curriculum import).
6. Run Checkpoint B test suite, `ruff`, `mypy`, `pytest` (updating table count to `51`), `eslint`, `tsc --noEmit`, `vitest`, `next build`, Docker rebuild.
7. Commit S2 separately on `feat/phase-3-identity-academic` → **STOP & report Checkpoint B**.

### Checkpoint C — Integration, Regression & Documentation Sync
1. Run full S1+S2 integration tests (register → OTP verify → onboarding → curriculum auto-checklist → status updates → logout/refresh/revoke → DPDP erasure).
2. Run full migration round-trip: `upgrade head` → `downgrade 20261224_0001` → `upgrade head` (confirms zero damage to Phase 2 baseline!).
3. Run complete regression + security suite + OpenAPI `/openapi.json` schema verification.
4. Rebuild full Docker Compose stack and record container health + total RAM footprint (target `< 500 MiB`).
5. Update `docs/DATABASE_DESIGN.md` (51 tables), `docs/API_SPECIFICATION.md`, `docs/FEATURE_TRACEABILITY.md` (`#2`, `#3`, `#5` status + test links), and `README.md`.
6. Commit integration & docs separately on `feat/phase-3-identity-academic` → **STOP & report Checkpoint C**.

---

## 5. Frontend Page & Component Inventory (Phase 3)

| Route | Auth | Purpose | Primary Module |
|-------|------|---------|----------------|
| `/login` | Public | Email/password sign-in, lockout/rate-limit feedback, link to recovery | S1 |
| `/register` | Public | Account creation with password-strength hint & explicit DPDP consent checkbox | S1 |
| `/forgot-password` | Public | Anti-enumeration password reset request form | S1 |
| `/reset-password` | Public | Token-based password reset form (reads `?token=` without logging) | S1 |
| `/profile` | Auth | Edit profile, view/revoke sessions, change password, `.ac.in` OTP & ID upload verification, DPDP delete account | S1 |
| `/admin/verifications` | Admin | Review pending ID verification queue, short-lived document preview, approve/reject (triggers purge) | S1 |
| `/onboarding` | Auth | Multi-step college, degree, branch, academic year, semester, budget & checklist sync | S1 + S2 |
| `/dashboard` | Auth | Student academic dashboard (real DB profile, checklist readiness, mandatory gaps, demo badge where applicable) | S1 + S2 |
| `/academic/colleges` | Public | Searchable college catalogue with branches, degrees, states & verification/demo badges | S2 |
| `/academic/subjects` | Public | Filterable subject catalogue & semester mappings | S2 |
| `/academic/resources` | Public | Categorized academic resource browser with requirement level & rationale | S2 |
| `/checklist` | Auth | Interactive semester-wise equipment/resource checklist synced to profile | S2 |
| `/admin/academic` | Admin | CRUD management for colleges, branches, degrees, years, subjects, courses, resources & JSON import | S2 |

*Reusable components (`frontend/src/components/`)*: `app-shell.tsx`, `auth-provider.tsx`, `protected-route.tsx`, `form-field.tsx`, `pagination-controls.tsx`, `demo-data-banner.tsx`, `empty-state.tsx`, `status-badge.tsx` (reused). Zero dead controls; every page implements loading, error, empty, and success states.

---

## 6. Resource Impact (16 GB Windows Host), Risks & Rollback Strategy

- **RAM Budget**: Zero new Docker containers added (uses existing `postgres`, `redis`, `backend`, `celery-worker`, `celery-beat`, `frontend`). Estimated total RAM post-Phase 3: **~330–420 MiB** (well within ~8.3 GB WSL2 allocation).
- **Volume Addition**: One lightweight local named volume `ephemeral_uploads` mounted on `backend` & `celery-worker` for AES-256-GCM encrypted ID files (`0700`, purged post-decision).
- **Key Risks**:
  - *Cross-module boundary drift*: Mitigated by S1 calling S2 exclusively through `academic.service` interfaces (never importing S2 SQLAlchemy tables for writes).
  - *Refresh cookie issues on `localhost` vs `127.0.0.1`*: Standardize dev CORS & browser URL on `http://localhost:3000` (with `127.0.0.1:3000` allowed in `CORS_ORIGINS` and clear cookie docs).
  - *Demo seed mistaken for official syllabus*: Mitigated by `is_demo_seed=true` on DB rows, API responses, and mandatory `Sample / Demo Curriculum` banner on UI.
- **Rollback Strategy**:
  - Schema rollback: `docker compose exec backend alembic downgrade 20261224_0001` cleanly removes Migrations `0003` and `0002` leaving the verified 46-table Phase 2 schema untouched.
  - Code rollback: Keep `main` pinned at `3fffa3e` until Checkpoint C passes human review; switching back to `main` restores exact Phase 2 baseline instantly.

---

## 7. Decisions Requiring Human Approval Before Starting Checkpoint A

1. **Additive Migrations (`0002` & `0003`, 46 → 51 tables)**: Approve adding `auth_refresh_tokens`, `password_reset_tokens`, `email_verification_challenges` (S1) and `degree_programmes`, `academic_years` + standalone `academic_resources` columns (S2) without altering `20261224_0001`.
2. **5 New Lightweight Backend Packages**: Approve adding `argon2-cffi`, `PyJWT`, `email-validator`, `python-multipart`, and `cryptography` to `backend/pyproject.toml` (0 new frontend packages).
3. **Zero-Cost Local Dev Email & Ephemeral Storage**: Approve `EmailDeliveryProvider` (in-memory tests + dev outbox gated by `APP_ENV=development` + optional SMTP env) and AES-256-GCM encrypted Docker volume (`ephemeral_uploads`) instead of adding paid email SaaS or a MinIO container.
4. **Refresh Cookie `COOKIE_SECURE` Policy**: Approve `COOKIE_SECURE=false` *only* in `APP_ENV=development` (enforced `true` in all non-dev environments) alongside CSRF `Origin` checks.
5. **Demo Seed Data Scope**: Approve seeding 3 clearly labeled sample Indian engineering college archetypes (`is_demo_seed=true`, `is_verified=false`) plus default branches (`CSE/ISE/ECE/EEE/ME/CE/CHE/AIML`), degrees, academic years, and semesters `1..10` via an explicit idempotent CLI seed script.
6. **Working Branch Name**: Approve branching `feat/phase-3-identity-academic` from `3fffa3e` and executing Checkpoint A (S1) first, stopping for review before S2.
