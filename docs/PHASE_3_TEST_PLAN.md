# InsightEd — Phase 3 Test Plan & Acceptance Criteria

**Quality Rule**: No feature or checkpoint is marked complete solely because an endpoint returns HTTP `200`. Every test asserts **database state, security invariants, side effects, and negative cases**.

---

## 1. Checkpoint A — S1 Identity & Security Test Suite

### 1.1 Backend Automated Tests (PostgreSQL 16 + Redis 7)

| File | Test Case | Expected Verified Outcome |
|------|-----------|---------------------------|
| `tests/test_s1_auth.py` | Register valid student (`dpdp_consent=true`) | `201`; `users.role == 'student'`, `verification_status == 'unverified'`, `dpdp_consent_at` non-null; `student_profiles` row auto-created; `password_hash` starts with `$argon2id$` |
| `tests/test_s1_auth.py` | Register without DPDP consent / weak password | `422`; zero DB rows created |
| `tests/test_s1_auth.py` | Register duplicate email (different casing) | `409`; case-insensitive `uq_users_lower_email` enforced |
| `tests/test_s1_auth.py` | Register attempting `role="platform_admin"` or `verification_status="id_verified"` | `422` (`extra="forbid"`); zero DB rows created |
| `tests/test_s1_auth.py` | Login valid credentials | `200`; returns 15m JWT access token; sets `HttpOnly; SameSite=Lax` refresh cookie; DB stores SHA-256 hash only (never raw cookie) |
| `tests/test_s1_auth.py` | Login invalid password / unknown email | Both return `401` with identical generic message (`"Invalid email or password."`) and verify Argon2 runs on dummy hash for unknown email |
| `tests/test_s1_auth.py` | Brute-force lockout | 5 consecutive failed logins set `locked_until`; 6th valid login returns `423 Locked` |
| `tests/test_s1_auth.py` | Refresh token rotation | Old cookie revoked (`replaced_by_token_id` set); new cookie issued in same `family_id` |
| `tests/test_s1_auth.py` | **Refresh token replay attack** | Re-using old rotated cookie returns `401` **and revokes every active token in that `family_id`** |
| `tests/test_s1_auth.py` | Logout & Logout-all | Session revoked in DB; cookie cleared; subsequent `/auth/refresh` returns `401` |
| `tests/test_s1_auth.py` | Session listing & targeted revoke | User A cannot revoke User B's session (`404`); User A sees sanitized fields only |
| `tests/test_s1_auth.py` | Password reset anti-enumeration | Known & unknown email both return identical `202` payload; only known email produces `InMemoryEmailProvider` message |
| `tests/test_s1_auth.py` | Password reset confirm (single-use + revoke) | Updates Argon2id hash, marks `used_at`, **revokes all refresh sessions**; replay returns `400`/`401` |
| `tests/test_s1_auth.py` | Expired JWT / expired reset token / expired refresh token | Strictly rejected (`401`) |
| `tests/test_s1_profile_rbac.py` | Profile ownership (horizontal IDOR) | Authenticated user reads/edits only own profile; zero cross-user data leakage |
| `tests/test_s1_profile_rbac.py` | Privilege escalation via `PATCH /profile` | Attempting to send `role`, `verification_status`, `is_active`, `email`, `user_id` returns `422`; DB unchanged |
| `tests/test_s1_profile_rbac.py` | Admin endpoint RBAC matrix | `student` & `verified_student` receive `403` on `/admin/verifications` and `/admin/audit-logs`; `college_admin` receives `403` on `/admin/audit-logs` and other colleges' verifications |
| `tests/test_s1_verification_dpdp.py` | Institutional email OTP happy path | Hash stored (`10m` TTL), email matches college domain, confirms → `email_verified` + `verified_student`; OTP reuse rejected |
| `tests/test_s1_verification_dpdp.py` | Institutional email domain mismatch & max attempts | Mismatched domain rejected (`400`); 6th attempt locked even if OTP right |
| `tests/test_s1_verification_dpdp.py` | College ID upload validation | Rejects >5 MB (`413`), rejects fake `.jpg` containing text/HTML magic bytes (`415`); accepts valid PNG/JPEG/PDF encrypted at rest (raw bytes absent on disk!) |
| `tests/test_s1_verification_dpdp.py` | **ID deletion post-decision** | Admin approves/rejects → encrypted file **no longer exists on disk**, `ephemeral_object_key IS NULL`, `audit_logs` records decision |
| `tests/test_s1_verification_dpdp.py` | Celery 7-day sweep task | Removes orphaned encrypted files older than 7 days and nulls DB keys |
| `tests/test_s1_verification_dpdp.py` | **DPDP right to erasure (`DELETE /profile`)** | Anonymizes `email`/`full_name`/`institutional_email`, nulls password/bio, deletes active ID file, revokes all sessions, records anonymized audit event |
| `tests/test_s1_security.py` | Rate limiter (`429` + `Retry-After`) | Exceeding `/auth/login` or `/auth/register` limit returns RFC 7807 `429` with `Retry-After` header |
| `tests/test_s1_security.py` | Zero secret/hash leakage | Asserts no S1 response body or captured `structlog` output ever contains `password`, `$argon2id$`, `token_hash`, `otp_hash`, or `ephemeral_object_key` |
| `tests/test_s1_security.py` | CSRF `Origin` validation | `/auth/refresh` and `/auth/logout` reject disallowed `Origin` headers (`403`/`400`) |

### 1.2 Frontend Vitest Tests (Checkpoint A)
- Registration validation (email format, password length, unchecked DPDP consent blocks submit).
- Login form (invalid creds error banner, lockout `423` message, rate-limit `429` message, successful redirect).
- Forgot/reset password forms (generic `202` confirmation copy, password mismatch validation).
- Profile page (edit fields, rejects empty invalid budget, DPDP delete confirmation requires password + checkbox, session revoke updates list).
- Verification widget (OTP input flow, invalid file type client-side hint + server error render).

### 1.3 Checkpoint A Exit Gate
- `alembic upgrade head` (rev `20261224_0002`, **49 exact tables**).
- `ruff check app tests` → 0 errors; `mypy app` → 0 errors; `pytest -v` → 100% pass.
- `eslint .`, `tsc --noEmit`, `vitest run`, `next build` → 100% pass.
- `npm audit` & `npm audit --omit=dev` → 0 vulnerabilities.

---

## 2. Checkpoint B — S2 Academic Intelligence Test Suite

### 2.1 Backend Automated Tests
| File | Test Case | Expected Verified Outcome |
|------|-----------|---------------------------|
| `tests/test_s2_catalogue.py` | Multi-college catalogue & filtering | Returns ≥ 3 distinct sample colleges (`is_demo_seed=true`); filters by `q`, `city`, `state`, `college_type` accurately |
| `tests/test_s2_catalogue.py` | Pagination bounds & metadata | `page`/`page_size` return accurate slices, `total`, `total_pages`; `page_size=500` clamped/rejected (`422`) |
| `tests/test_s2_catalogue.py` | Branches, degrees, years, semesters relationships | Filtered `branches?college_id=` returns only branches mapped via `college_branches`; `semesters` returns 1–10 |
| `tests/test_s2_catalogue.py` | `pg_trgm` fuzzy subject & resource search | Partial/typo query finds matching subjects/resources; zero SQL injection on special quotes/wildcards |
| `tests/test_s2_curriculum_checklist.py` | Course & requirement grouping | `/academic/requirements` groups `mandatory`, `recommended`, `optional` accurately per `(college, branch, sem)` with zero cross-branch bleed |
| `tests/test_s2_curriculum_checklist.py` | Checklist sync idempotency | Running `POST /checklist/sync` twice creates zero duplicates and preserves existing `owned` statuses |
| `tests/test_s2_curriculum_checklist.py` | Checklist ownership & readiness math | User A updating User B's checklist item returns `404`; marking mandatory item `owned` updates `readiness_pct` deterministically |
| `tests/test_s2_admin_rbac.py` | Admin CRUD authorization | `student` & `verified_student` get `403` on all write endpoints; `college_admin` can manage own college courses/resources but gets `403` for another college |
| `tests/test_s2_admin_rbac.py` | Transactional JSON curriculum import | `dry_run=true` persists zero rows; invalid entry rolls back transaction cleanly with itemized error report; valid import persists courses/resources and logs `audit_logs` |

### 2.2 Frontend Vitest Tests (Checkpoint B)
- Onboarding wizard (cascading college → branch/degree → year/semester selects, submission triggers checklist sync).
- Academic dashboard (shows real counts + `Sample / Demo Curriculum` badge when `has_demo_items=true`; honest empty state when profile incomplete).
- Colleges/Subjects/Resources browsers (search debouncing, filters, pagination controls, empty & error states).
- Checklist page (toggle item status updates UI readiness %, optimistic/rollback error handling).
- Admin academic view (hidden/redirected for non-admins; handles import error report rendering).

### 2.3 Checkpoint B Exit Gate
- `alembic upgrade head` (rev `20261224_0003`, **51 exact tables**).
- Full backend + frontend lint, typecheck, test, build, and Docker rebuild clean.

---

## 3. Checkpoint C — Integration, Migration & Regression Gates

| Test Area | Verification Method | Pass Criterion |
|-----------|--------------------|----------------|
| End-to-End S1 + S2 User Journey | `tests/test_phase3_integration.py` | Register → Login → OTP Verify → Onboarding (`PATCH /profile` valid S2 FKs) → `POST /checklist/sync` → Update checklist → Refresh token → Logout → Revoke verified → DPDP Erase |
| Full Additive Migration Round-Trip | Disposable DB `insighted_migration_test` | `upgrade head` (51) → `downgrade 0002` (49) → `downgrade 0001` (46) → `downgrade base` (0) → `upgrade head` (51) + extensions/FK/CHECK/GIST/GIN & seed idempotency |
| R-19 Rate-Limiter Fail-Closed | `tests/test_phase3_security_regression.py` | Staging/prod startup rejects `rate_limit_fail_closed=False` / `rate_limit_enabled=False`; simulated Redis outage returns `503` (`Retry-After: 30`) when fail-closed and fails open in local dev |
| Phase 2 Regression Preservation | Existing `test_uuid7.py`, `test_health_and_modules.py`, `test_schema_and_celery.py` | 100% pass (table-count assertion updated to 51) |
| OpenAPI Contract Check | Fetch `/openapi.json` | All S1/S2 routes documented with typed Pydantic request/response schemas |
| Docker Stack & RAM Check | `docker compose ps` & `docker stats --no-stream` | All 6 containers running/healthy; total RAM `< 500 MiB` |
| Security & Secret Hygiene | `git diff main`, `npm audit`, `grep` secret scan | Zero `.env`/secrets tracked; `npm audit` = 0 vulns; zero unauthorized changes outside Phase 3 scope |
