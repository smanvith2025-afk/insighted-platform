# InsightEd — Master Implementation Status

**Release State:** Product-Ready Local / Internal Release (v1.0)  
**Primary Branch:** `main` (synced with `feat/open-world-discovery`)  
**Database Schema:** Alembic `20261229_0011` (PostgreSQL 16, `pg_trgm`, `btree_gist`)  
**Core Platform:** **Complete & Verified** — All 12 bounded backend modules, Next.js 15 frontend, Apple-silver brand identity, trusted-source live pricing (Official Brand Stores + 5 major Indian retailers), single-source list-to-detail price/variant/image parity, LightGBM + TreeSHAP review authenticity, deterministic commercialized/sponsored review filtering, and full Docker Compose stack are implemented and passing automated verification.

---

## 1. Module Status

| Phase / Module | Scope | Status | Notes |
| :--- | :--- | :--- | :--- |
| Foundation & CI | FastAPI, Next.js 15.5, PostgreSQL 16, Redis 7, Celery, UUIDv7 | Complete | Non-root Docker images, health checks, Prometheus `/metrics` |
| S1 `auth_profiles` | Argon2id, JWT + rotating `HttpOnly` refresh cookies, CSRF, DPDP consent, ID verification | Complete | R-19 fail-closed rate limiting in non-dev environments |
| S2 `academic` | Colleges, branches, semesters, subjects, curriculum checklists | Complete | Role-guarded admin endpoints |
| S3 `discovery` | Unified search, live official/retail adapters, MCDA ranking, best-recommendation & comparison | Complete | Dynamic query-driven weights, brand-neutral scoring, `0` list-to-detail mismatches |
| S4 `pricing` | Multi-seller normalization, FX snapshots, 4-winner compare, history, `trusted_indian_only` | Complete | Official Brand Stores + Amazon India, Flipkart, Croma, Reliance Digital, Vijay Sales only |
| S5 `reviews` | Multi-source collection, LightGBM + TreeSHAP, commercialized detector, 12-topic sentiment | Complete | Filters sponsored, paid, affiliate, incentivized & hype-spam reviews automatically |
| S6 `specifications` | Spec extraction, provenance, conflict detection, enrichment | Complete | Canonical verified specs separated by exact configuration |
| S7 `compatibility` | 10 engineering software profiles, CUDA allowlist, electrical checks | Complete | Deterministic 4-state verdict |
| S8 `recommendations` | Multi-criteria preference scoring & suitability breakdown | Complete | Separates suitability, confidence, evidence & affordability |
| S10 `budget` | EMI calculator, budgets, watchlists, shopping lists | Complete | Exact `?variant=` deep linking |
| S11 `marketplace` | Non-custodial marketplace, rentals, lab bookings, group purchases | Complete | PostgreSQL GiST exclusion constraints for overlap protection |
| S12 `notifications` | Price alerts & in-app notifications | Complete | Per-user alert limits & expiry sweeps |
| S13 `analytics_explainability` | Audit logs, provenance telemetry, data-quality reporting | Complete | Admin RBAC protected |

*(Note: The optional S9 AI Companion module was intentionally removed to keep recommendations grounded strictly in deterministic, verifiable evidence.)*

---

## 2. Trusted Data Sources & Hygiene Policy

- **Authorized pricing & retailer sources ONLY:** Official Brand Stores (Apple, ASUS, Lenovo, Dell, HP, Acer, MSI, Samsung, LG, Microsoft, Gigabyte) plus the 5 major Indian retailers: **Amazon India**, **Flipkart**, **Croma**, **Reliance Digital**, and **Vijay Sales**.
- **Excluded sellers:** Small/unverified third-party sellers (`Vishal Peripherals`, `PrimeABGB`, `MD Computers`, `Vedant Computers`) and review-site pricing (`Notebookcheck`) are permanently excluded from Indian selling prices.
- **Price integrity guards:** Hardened EMI/cashback/exchange parsing, non-product URL blocking, refurbished rejection, hardware sanity floors, and optional `2+` source consensus (`≤ 1.35×` spread).
- **Commercialized review enforcement:** Both heuristic and LightGBM audits override commercialized/sponsored/affiliate/incentivized/promotional-spam reviews to `suspicious` and exclude them from genuine review lists, editorial lists, and topic sentiment aggregates.

---

## 3. Verified Live Database & Test Metrics

- **Active catalogue:** `362` products · `618` variants across `14` categories (`12+` laptop brands: Acer `40`, HP `32`, Lenovo `32`, Asus `30`, Dell `26`, Apple `14`, MSI `10`, Samsung `6`, LG `5`, Microsoft `4`).
- **Pricing verification:** `140` laptop variants verified by `2+` distinct trusted sources (max spread `1.35×`).
- **Image hygiene:** `0` banned-host images (`primeabgb.com` / Vishal Shopify CDN blocked & removed); `0` garbage non-product titles; `0` `"Buy "` title prefixes.
- **Reviews:** `2,153` owner/community reviews (`2,087` `likely_genuine`, `36` `insufficient_evidence`, `30` `suspicious` filtered out) + `913` independent editorial reviews (`Notebookcheck`, `RTINGS`, `Laptop Mag`, `Tom's Hardware`, `TechRadar`, `PCMag`, `Wired`, `UltrabookReview`, `The Verge`, `Dave2D`, `Jarrod'sTech`).
- **List-to-detail parity audit (3 live queries, 243 results):** `0` 404s · `0` price mismatches · `0` `offers[0]` mismatches · `0` image mismatches · `0` title mismatches.
- **Automated tests:**
  - Backend Pytest: **94 passed** across 16 suites (`test_list_detail_price_image_parity.py`, `test_commercialized_reviews_and_enrichment.py`, `test_phase5_review_ml.py`, `test_phase4c_comparison.py`, `test_phase4d_admin_and_reviews.py`, `test_official_brand_and_indian_retail_only.py`, and ranking/security suites).
  - Frontend: `npx tsc --noEmit` **0 errors** · Vitest **15/15 files, 44/44 tests passed** · Next.js production build & lint clean.

---

## 4. Production Deployment Notes

To deploy publicly (beyond local Docker Compose), supply rotated secrets (`JWT_SECRET_KEY`, `HASH_SALT`, `ID_ENCRYPTION_KEY`), SMTP credentials, managed PostgreSQL 16 + Redis 7 HA (`RATE_LIMIT_FAIL_CLOSED=true`), and TLS certificates using `docker-compose.prod.yml` and `deploy/nginx.conf`.
