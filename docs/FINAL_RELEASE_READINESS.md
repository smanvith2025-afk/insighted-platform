# InsightEd — Final Release Readiness Assessment (Release Candidate)

**Assessment Date:** `2026-12-26`  
**Branch:** `feat/open-world-discovery` (`main` untouched at `50bcea1f9835241dc68892ef28e39f25b1f2af65`)  
**Database Revision:** `20261226_0009` (`69` app tables + `alembic_version` = `70` base tables)  
**Overall Completion:** **~96% (Open-World Product Intelligence RC — NOT publicly deployed)**

## Implemented & Verified Safeguards
- **Auth & RBAC:** Argon2id password hashing, short-lived JWT + opaque hashed rotating refresh cookies (`HttpOnly`), dual CSRF checks, server-side RBAC on every admin/staff/owner mutation, zero leaked emails on marketplace/rental/lab/group APIs.
- **No Committed Secrets:** Only `.env.example` tracked in Git; `backend/ml/data/` and `backups/`/`*.dump` gitignored.
- **Production Compose Isolation:** `docker-compose.prod.yml` uses `ports: !reset []` on `postgres`, `redis`, `backend`, `frontend` — verified via `docker compose config` that **only `nginx` publishes `80`/`443`**.
- **Edge & App Security Headers:** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy` verified live on backend and frontend; `deploy/nginx.conf` adds HSTS, TLS 1.2/1.3, 8 MB body cap, and CIDR-restricted `/metrics`. (Removed `/api/v1/assistant/chat/stream` SSE block along with the S9 AI Companion.)
- **Non-Root Containers:** Backend/worker run as `appuser`; frontend runs as `nextjs`.
- **Upload Validation:** Magic-byte checks (JPEG/PNG/WebP ≤ 5 MiB for marketplace; JPEG/PNG/PDF ≤ 5 MiB encrypted AES-256-GCM for ID verification).
- **Rate Limiting:** Redis sliding-window Lua script; fails closed outside dev/test (`RATE_LIMIT_FAIL_CLOSED=true` enforced by `Settings.validate_production_security()`).
- **Data Integrity & Non-Custodial Boundaries:** GiST exclusion constraints prevent overlapping lab and rental bookings; `SELECT ... FOR UPDATE` guards group-buy pledges; `verify_numeric_grounding()` blocks fabricated INR figures (including round-integer `₹90,000` protection).
- **Observability & Recovery:** Dependency-free Prometheus `/metrics` verified live; full PostgreSQL `pg_dump` (`400,311` bytes) restored 1:1 into disposable `insighted_restore_drill` with `alembic current = 20261225_0008 (head)`.
- **Open-World Product Intelligence Engine:** Always-on concurrent internal + external discovery across `9` enabled permitted zero-CAPTCHA sources (`notebookcheck_catalog`, `asus_india_catalog`, `primeabgb_in`, `open_icecat`, `wikidata_catalog`, `hn_owner_reviews`, `youtube_reviewer_feeds`, `manufacturer_sitemap`, `permitted_structured_web`). Reversible migration `20261226_0009` adds `professional_reviews`, `benchmark_measurements`, `review_topic_sentiments` + family/generation/SKU/image/dedup columns. Verified **10/10 LIVE E2E** (`13` real G14 variants across 2024–2026 w/ `151` specs, `11` PrimeABGB INR offers, `9` pro reviews, `37` benchmarks, `13` deduped HN owner reviews scored w/ LightGBM+TreeSHAP, `8` topic-sentiment categories, `12/12` Product Detail sections, `page_err=0`, `5xx=0`).
- **Unified Discovery & Student-First UI/UX:** Natural-language discovery parser supports Indian lakh/k/comma budgets (`₹2,00,000`, `₹1,45,000`, `2 lakhs`), hard vs soft preferences, word-boundary brand/family/use-case/feature matching, F-07 wildcard safety, optional budget with transparent override/conflict banner, single unified `/discover` results list, dark/light editorial design system, simplified student navigation, and 12-section decision-making `/products/[slug]` layout — verified `19/19` UX acceptance + `10/10` live E2E, `24/24` backend pytest, `32/32` frontend Vitest.
- **Product-First Refinement (2026-12-26):** Removed unwanted AI Companion (`S9`) across backend, frontend, config, nginx, and tests (`12` active modules, `36` frontend routes, `/assistant` returns HTTP `404`). Replaced hardcoded family bias lists with brand-neutral MCDA ranking (`ranking.py`), strict hard constraints (`>=` GPU tier, `>=` RAM, verified-in-budget Tier 0), separate `evidence_confidence` & family-vs-exact review scope, normalized family grouping, and symmetric top-5 brand diversity guard. Verified live across 5 laptop brands (`214` products, `320` variants, `1,823` specs, `21` active INR offers, `85` pro reviews, `246` benchmarks) and 8 NL queries (Zephyrus share `97.5%` → `22.5%`, ASUS share `97.5%` → `37.5%`). See `docs/PRODUCT_FIRST_REFINEMENT_REPORT.md`.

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
