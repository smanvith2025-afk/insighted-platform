# InsightEd — Phase 9 QA, Security & Performance Report

**Branch:** `feat/open-world-discovery`  
**Environment:** Single-host local Docker Compose stack (PostgreSQL 16, Redis 7, FastAPI, Next.js 15.5.31, headless Chromium via existing `insighted-platform-discovery-browser:latest` image)  
**Date:** `2026-12-25`

## 1. Playwright Headless Chromium E2E Results (`EXIT_E2E=0`)

All **11 routes** passed with **`HTTP=200`, `h1=1`, `nav=1`, `page_err=0`, `5xx=0`, `console_err=0`**:

- `/`
- `/discover`
- `/compare`
- `/compatibility`
- `/assistant`
- `/marketplace`
- `/rentals`
- `/labs`
- `/groups`
- `/budget`
- `/products/mitutoyo-digital-vernier-caliper`

All **3 interactive live journeys** passed:
1. `/labs` loads the seeded Rigol `DS1054Z` Digital Storage Oscilloscope from PostgreSQL.
2. `/compatibility` submits a live compatibility matrix evaluation and renders `Overall Verdict:`.
3. `/assistant` switches to `Prompt-to-BOM`, generates a live BOM, renders `Export CSV`, and verifies auto-injected `logic-level shifter`.

Note: Running Playwright caught a real missing `catch` block in `frontend/src/app/groups/page.tsx`, which has been remediated and verified.

## 2. Security Hardening Verification

- **Backend response headers (verified live on `/metrics` & `/health/live`):** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`.
- **Frontend response headers (verified live on `/compatibility`):** `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy: camera=(), microphone=(), geolocation=()`.
- **Dependency audit:** `npm audit --omit=dev` → **`0 vulnerabilities`**.
- **Rate limiting:** Applied on Phase 8 mutations (`mkt_create`, `mkt_upload`, `mkt_inquiry`, `mkt_report`, `rental_create`, `rental_book`, `lab_book`, `group_create`, `group_join`).

## 3. Bounded Single-Host Latency Benchmark (10 Runs Each + 1 Warm-Up)

| Endpoint | Method | Status | p50 (ms) | Max (ms) |
|---|---|---:|---:|---:|
| `health_live` | GET | 200 | 2.5 | 3.8 |
| `products_search` | GET | 200 | 12.3 | 20.2 |
| `compat_profiles` | GET | 200 | 7.8 | 10.4 |
| `review_treeshap` | POST | 200 | 5.3 | 11.1 |
| `marketplace_list` | GET | 200 | 4.0 | 5.6 |
| `labs_equipment` | GET | 200 | 5.9 | 7.3 |
| `groups_list` | GET | 200 | 3.4 | 4.7 |

**Benchmark caveat:** Measured sequentially on a single local Docker host with the 168-product starter catalogue and 4 seeded lab assets. Re-benchmark under concurrent production load (e.g., `k6`/`locust`) on target hardware before public launch.

## 4. Database Backup Verification (Phase 10)

- Executed `scripts/backup_postgres.ps1 -OutDir .\backups -SchemaOnly` (`EXIT_BACKUP=0`).
- Produced valid PostgreSQL custom-format dump (`214,622` bytes, SHA-256 `560B18D71FA8882D8084B7E28744314472EB223209B34A7DA9E805A07339B93B`); temporary artifact removed afterward.
