# InsightEd — Phase 3 Security & Privacy Review (S1 & S2)

**Scope**: Authentication, session/token lifecycle, password reset, student profile & DPDP erasure, `.ac.in` OTP + ephemeral College ID verification, RBAC, rate limiting, and S2 admin academic management.

---

## 1. Threat Model (STRIDE — Phase 3 Specific)

| Threat | Concrete Attack Vector | Mitigation Control |
|--------|------------------------|--------------------|
| **Spoofing** | Credential stuffing, brute-force login, forged JWT, stolen refresh cookie | Argon2id (`argon2-cffi`), account lockout (`5` failures → temp lock), Redis sliding-window rate limit (`429`), short-lived JWT (`15m`), CSPRNG opaque refresh token stored SHA-256 hashed with family rotation |
| **Tampering** | Mass-assignment (`role="platform_admin"` in `PATCH /profile`), CSRF on cookie refresh/logout, tampered ID upload | Pydantic v2 `extra="forbid"`, explicit allowlisted update DTOs, `SameSite=Lax` + strict `Origin` check on cookie endpoints, magic-byte MIME validation |
| **Repudiation** | Disputed admin verification approval/rejection or curriculum modification | Immutable append-only `audit_logs` capturing `actor_user_id`, `action`, `resource_type`, `resource_id`, salted `ip_hash`, metadata, `created_at` |
| **Information Disclosure** | Leaked password hashes/OTPs/tokens in API or logs; exposed College ID images; user enumeration | Strict response DTOs, `structlog` redaction processor, AES-256-GCM encrypted non-webroot volume (`0700`), `Cache-Control: no-store` on admin document streaming, immediate post-decision deletion, anti-enumeration generic responses + dummy Argon2 verify |
| **Denial of Service** | Flooded `/auth/login`, `/auth/password-reset/request`, giant ID uploads, unbounded pagination | Redis rate limiting per IP/email/user, `5 MB` hard upload cap (`413`), `page_size` max `100`, bounded DB pools |
| **Elevation of Privilege** | Horizontal IDOR (reading/editing another user's checklist/session) or vertical RBAC bypass (`student` → `/admin/*`, cross-college `college_admin`) | Default-deny `require_roles(...)` guards, `college_id` scope filter for `college_admin`, ownership predicate (`WHERE user_id = :current_user_id`) returning `404` |

---

## 2. Authentication & Rotating Refresh Session Flow

```mermaid
sequenceDiagram
    participant Browser as "Next.js Client (In-Memory Access JWT)"
    participant API as "FastAPI S1 (/api/v1/auth)"
    participant Redis as "Redis 7 (Rate Limiter)"
    participant PG as "PostgreSQL 16 (auth_refresh_tokens)"

    Browser->>API: "POST /auth/login (email, password)"
    API->>Redis: "Check sliding-window limit (10/15m)"
    API->>PG: "Fetch user (dummy Argon2 if missing)"
    API->>PG: "Verify Argon2id + lockout check"
    API->>PG: "INSERT auth_refresh_tokens (SHA-256 hash, new family_id)"
    API-->>Browser: "200 Access JWT (15m) + HttpOnly Refresh Cookie (14d)"

    Browser->>API: "POST /auth/refresh (Cookie + Origin header)"
    API->>PG: "Lookup SHA-256(cookie)"
    alt "Token already revoked (REPLAY DETECTED)"
        API->>PG: "UPDATE auth_refresh_tokens SET revoked_at=now() WHERE family_id=..."
        API->>PG: "INSERT audit_logs (auth.refresh_replay_detected)"
        API-->>Browser: "401 Unauthorized (clear cookie)"
    else "Token valid & unexpired"
        API->>PG: "Revoke old row + INSERT rotated row (same family_id)"
        API-->>Browser: "200 New Access JWT + Rotated HttpOnly Cookie"
    end
```

---

## 3. Privacy-Preserving Student Verification Flow

```mermaid
flowchart TB
    Start["Student Requests Verification"]
    T1["Tier 1: Institutional Email OTP (.ac.in / .edu.in)"]
    T2["Tier 2: Manual College ID Upload (Fallback)"]

    T1 --> O1["Validate domain matches selected college"]
    O1 --> O2["Generate CSPRNG 6-digit OTP; store SHA-256 hash (10m TTL, max 5 tries)"]
    O2 --> O3["Verify OTP -> role=verified_student, email_verified"]

    T2 --> I1["Check <= 5 MB + JPEG/PNG/PDF magic bytes"]
    I1 --> I2["Encrypt bytes with AES-256-GCM (ID_ENCRYPTION_KEY)"]
    I2 --> I3["Store in private Docker volume (mode 0700) + salted id_hash in DB"]
    I3 --> I4["Admin reviews via /admin/verifications/{id}/document (no-store, audited)"]
    I4 --> I5["Admin decides approve/reject -> DELETE file immediately & NULL DB key"]
    I3 -.->|"Safety Net"| Sweep["Daily Celery Beat 7-day purge sweep"]
    Sweep --> I5
```

**Data Retained After Decision**: `verification_status`, `college_id`, salted `id_hash` (prevents same card reusing across accounts), `decided_at`, `expires_at`. **Zero raw ID image bytes retained.**

---

## 4. Cryptography, Password Policy & Rate Limiting

- **Password Hashing**: `Argon2id` via `argon2-cffi` (OWASP defaults: `time_cost=3`, `memory_cost=65536 KiB`, `parallelism=4`, `hash_len=32`). Rehash automatically on login if parameters upgrade.
- **Password Policy**: Min `10` / max `128` chars; reject whitespace-only, email local-part substring, and small built-in top-common password blocklist.
- **Token Hashing**: All refresh tokens, password-reset tokens, and OTPs are generated via `secrets.token_urlsafe(32)` / `secrets.randbelow(1_000_000)` and stored exclusively as **SHA-256 hashes** in PostgreSQL.
- **Brute-Force Lockout**: `5` consecutive failed logins → `15 min` temporary `locked_until` (`423 Locked`), reset on successful login.
- **Ephemeral Encryption**: `AES-256-GCM` (`cryptography.hazmat.primitives.ciphers.aead.AESGCM`) with fresh 96-bit random nonce per upload and `ID_ENCRYPTION_KEY` loaded strictly from env (never hardcoded).
- **Rate Limits (Redis Sliding Window)**:
  - `POST /auth/register`: `5 / 15m` per IP
  - `POST /auth/login`: `10 / 15m` per IP + email hash
  - `POST /auth/password-reset/request`: `5 / 15m` per IP + email hash
  - `POST /verification/email/request`: `3 / hr` per user
  - `POST /verification/id-upload`: `3 / day` per user
  - All other authenticated mutating endpoints: `30 / min` per user
- **Implemented Fail-Closed Safeguard (`R-19`, Checkpoint C)**: `Settings` startup validation now **enforces `RATE_LIMIT_ENABLED=true` and `RATE_LIMIT_FAIL_CLOSED=true`** whenever `APP_ENV` is outside `development`/`test`. On Redis outage, `app/core/rate_limit.py` logs `rate_limit_redis_unavailable` (`fail_closed=True`) and returns `HTTP 503` with `Retry-After: 30`. Local `development`/`test` retains `RATE_LIMIT_FAIL_CLOSED=false` resilience. Production HA (Redis Sentinel/managed), alerting on `rate_limit_redis_unavailable`, and edge/WAF rate limiting remain tracked as **High** risk `R-19` until Phase 10.

---

## 5. Anti-Enumeration & Timing-Safety Matrix

| Endpoint | Unknown Email Behavior | Known Email Behavior |
|----------|------------------------|----------------------|
| `POST /auth/login` | Runs dummy Argon2id verify, returns `401` `"Invalid email or password."` | Runs real Argon2id verify, returns `401` `"Invalid email or password."` (same message) |
| `POST /auth/password-reset/request` | Returns `202` generic `"If an account matches, reset instructions have been sent."` | Same `202` & identical body (sends email internally) |
| `POST /auth/register` | Creates account (`201`) | Returns `409 Conflict` *(accepted UX trade-off so legitimate returning students know to sign in or reset; strictly rate-limited at 5/15m/IP)* |
| `PATCH /checklist/items/{id}`, `DELETE /auth/sessions/{id}` | Returns `404` | Returns `404` if owned by another user (no IDOR existence leak) |

---

## 6. Cookies, CORS, CSRF & Security Headers

- **Access Token Storage**: Held **in memory** inside React `AuthProvider` — **never** written to `localStorage` or `sessionStorage` (neutralizes XSS token theft).
- **Refresh Cookie**: `HttpOnly`, `SameSite=Lax`, `Path=/api/v1/auth`, `Max-Age=1209600`.
  - `COOKIE_SECURE=True` **enforced by config validator whenever `APP_ENV != "development"`**.
  - Local HTTP dev explicitly sets `COOKIE_SECURE=false` in `.env` (documented caveat).
- **CSRF Defense**: Cookie-authenticated endpoints (`/auth/refresh`, `/auth/logout`) validate `Origin` (or `Referer` fallback) against `CORS_ORIGINS`.
- **CORS**: Explicit origin list only (`allow_credentials=True`, never `*`).
- **Headers**: Preserve `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`; add `Cache-Control: no-store` on all `/auth/*` and `/admin/verifications/*/document` responses.

---

## 7. RBAC Authorization Matrix (All 5 Roles)

| Capability | `student` | `verified_student` | `senior_contributor` | `college_admin` | `platform_admin` |
|------------|-----------|--------------------|----------------------|-----------------|------------------|
| Register / Login / Reset / Own Profile / DPDP Delete | ✓ | ✓ | ✓ | ✓ | ✓ |
| Public Academic Catalogue & Search | ✓ | ✓ | ✓ | ✓ | ✓ |
| Own Checklist Sync & Update | ✓ | ✓ | ✓ | ✓ | ✓ |
| Submit Email OTP / ID Verification | ✓ | ✓ (re-verify) | ✓ | — | — |
| Review ID Queue & View Docs | ✗ (`403`) | ✗ (`403`) | ✗ (`403`) | ✓ *(own college)* | ✓ *(all)* |
| Academic Catalogue Writes / Import | ✗ (`403`) | ✗ (`403`) | ✗ (`403`) | ✓ *(own college)* | ✓ *(all)* |
| Read `audit_logs` | ✗ (`403`) | ✗ (`403`) | ✗ (`403`) | ✗ (`403`) | ✓ |

---

## 8. DPDP Act 2023 Checklist & Audit Event Catalog

- **Explicit Consent**: Mandatory unchecked `dpdp_consent` checkbox at registration (`dpdp_consent_at` persisted).
- **Data Minimization**: No Aadhaar, PAN, phone number, or permanent ID storage.
- **Right to Erasure**: `DELETE /api/v1/profile` irreversibly anonymizes PII, deletes pending ID files, and revokes all sessions.
- **Zero Sensitive Log Leakage**: `structlog` redactor strips `password`, `password_hash`, `token`, `otp`, `cookie`, `authorization`, `id_encryption_key`, and hashes IP addresses (`SHA-256` with server salt).
- **Audited Events (`audit_logs.action`)**: `auth.registered`, `auth.login_succeeded`, `auth.login_failed`, `auth.account_locked`, `auth.refresh_replay_detected`, `auth.logout`, `auth.password_reset_requested`, `auth.password_reset_completed`, `auth.password_changed`, `profile.erased_dpdp`, `verification.email_requested`, `verification.email_confirmed`, `verification.id_uploaded`, `verification.document_viewed`, `verification.decided`, `verification.id_purged`, `academic.admin_created`, `academic.admin_updated`, `academic.admin_deleted`, `academic.curriculum_imported`.
