# InsightEd — Final Release Readiness Assessment (Release Candidate)

**Assessment Date:** `2026-12-26`  
**Branch:** `feat/open-world-discovery` (`main` untouched at `50bcea1f9835241dc68892ef28e39f25b1f2af65`)  
**Database Revision:** `20261225_0008` (`66` app tables + `alembic_version` = `67` base tables)  
**Overall Completion:** **~94% (Local Release Candidate — NOT publicly deployed)**

## Implemented & Verified Safeguards
- **Auth & RBAC:** Argon2id password hashing, short-lived JWT + opaque hashed rotating refresh cookies (`HttpOnly`), dual CSRF checks, server-side RBAC on every admin/staff/owner mutation, zero leaked emails on marketplace/rental/lab/group APIs.
- **No Committed Secrets:** Only `.env.example` tracked in Git; `backend/ml/data/` and `backups/`/`*.dump` gitignored.
- **Production Compose Isolation:** `docker-compose.prod.yml` uses `ports: !reset []` on `postgres`, `redis`, `backend`, `frontend` — verified via `docker compose config` that **only `nginx` publishes `80`/`443`**.
- **Edge & App Security Headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy` verified live on backend and frontend; `deploy/nginx.conf` adds HSTS, TLS 1.2/1.3, 8 MB body cap, CIDR-restricted `/metrics`, and unbuffered SSE proxy for `/api/v1/assistant/chat/stream`.
- **Non-Root Containers:** Backend/worker run as `appuser`; frontend runs as `nextjs`.
- **Upload Validation:** Magic-byte checks (JPEG/PNG/WebP ≤ 5 MiB for marketplace; JPEG/PNG/PDF ≤ 5 MiB encrypted AES-256-GCM for ID verification).
- **Rate Limiting:** Redis sliding-window Lua script; fails closed outside dev/test (`RATE_LIMIT_FAIL_CLOSED=true` enforced by `Settings.validate_production_security()`).
- **Data Integrity & Non-Custodial Boundaries:** GiST exclusion constraints prevent overlapping lab and rental bookings; `SELECT ... FOR UPDATE` guards group-buy pledges; `verify_numeric_grounding()` blocks fabricated INR figures (including round-integer `₹90,000` protection).
- **Observability & Recovery:** Dependency-free Prometheus `/metrics` verified live; full PostgreSQL `pg_dump` (`400,311` bytes) restored 1:1 into disposable `insighted_restore_drill` with `alembic current = 20261225_0008 (head)`.
- **Unified Discovery & Student-First UI/UX:** Natural-language discovery parser supports Indian lakh/k/comma budgets (`₹2,00,000`, `₹1,45,000`, `2 lakhs`), word-boundary brand/family/use-case/feature matching (eliminating `"rog"`-in-`"programming"` false positives), F-07 wildcard safety, optional budget with transparent override/conflict banner, single unified `/discover` results list, dark/light editorial design system, simplified student navigation, and 11-section decision-making `/products/[slug]` layout — verified `19/19` live in headless Chromium (`page_err=0`, `5xx=0`), `23/23` backend discovery/AI pytest, `32/32` frontend Vitest.
- **Phase 7 Provider Closure:** Full `GeminiProvider` & `OllamaProvider` adapters with timeouts, bounded retries, typed error classification, zero key leakage, and automatic fallback to `retrieved_evidence_only` (mock-tested via `httpx.MockTransport`; live provider calls unverified without keys/runtime).

## External Infrastructure & Approval Still Required Before Public Launch
| Item | Status | Action Required |
|---|---|---|
| Redis Sentinel / Managed HA (R-19) | Not provisioned | Provision HA Redis + alerts on `rate_limit_redis_unavailable` |
| TLS Certificates & DNS | Template ready (`deploy/nginx.conf`) | Issue certs and attach production domain |
| SMTP Provider | Config ready | Supply SMTP credentials (`EMAIL_PROVIDER=smtp`) |
| Production Secrets | Dev defaults rejected in prod validator | Rotate `JWT_SECRET_KEY`, `HASH_SALT`, `ID_ENCRYPTION_KEY` via secret manager |
| Live LLM Credentials | Optional (`retrieved_evidence_only` works offline) | Supply `GEMINI_API_KEY` or enable local Ollama (`OLLAMA_ENABLED=true`) and run live smoke test |
| Commercial Retailer APIs | Disabled (`enabled_providers=0`) | Supply authorized API contracts/keys if live retail pricing is required |
| Concurrent Cloud Load Test | Single-host sequential benchmark only | Run `k6`/`locust` on staging hardware |
| Git Merge & Public Deploy | Pending | Obtain explicit owner approval |

## Go / No-Go Verdict
- **Local / Internal Release Candidate:** **GO** — all core modules, E2E journeys, full backup/restore drill, static gates, and security headers pass.
- **Public Production Launch:** **CONDITIONAL** — blocked solely on external production infrastructure, rotated secrets, HA Redis (R-19), SMTP/TLS, and explicit owner approval.
