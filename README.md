<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="./frontend/public/images/insighted-logo-silver-dark.png" />
  <source media="(prefers-color-scheme: light)" srcset="./frontend/public/images/insighted-logo-silver-light.png" />
  <img alt="InsightEd" src="./frontend/public/images/insighted-logo-silver-dark.png" width="180" />
</picture>

# InsightEd

**Evidence-Backed Product Intelligence, Trusted Pricing & Genuine Review Verification**

[![Next.js 15](https://img.shields.io/badge/Next.js-15-000000?style=flat-square&logo=next.js&logoColor=white)](https://nextjs.org/)
[![FastAPI](https://img.shields.io/badge/FastAPI-Python%203.12-009688?style=flat-square&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![PostgreSQL 16](https://img.shields.io/badge/PostgreSQL-16-4169E1?style=flat-square&logo=postgresql&logoColor=white)](https://www.postgresql.org/)
[![Redis 7](https://img.shields.io/badge/Redis-7-DC382D?style=flat-square&logo=redis&logoColor=white)](https://redis.io/)
[![LightGBM + TreeSHAP](https://img.shields.io/badge/ML-LightGBM%20%2B%20TreeSHAP-5EA8A7?style=flat-square)](https://lightgbm.readthedocs.io/)
[![Docker Compose](https://img.shields.io/badge/Docker-Compose-2496ED?style=flat-square&logo=docker&logoColor=white)](https://docs.docker.com/compose/)

</div>

---

## Overview

**InsightEd** is a full-stack, evidence-first product discovery and buying-intelligence platform built for engineering students and technical buyers in India. Instead of opaque affiliate listicles or single-score rankings, InsightEd separates **suitability**, **evidence confidence**, **price provenance**, and **review authenticity** — recommending products backed by official specifications, trusted Indian pricing, and genuine independent reviews.

### What makes InsightEd different
- **Query-driven recommendations** — Natural-language requests (e.g., *"student laptop with good display and battery under 2 lakh"*) are parsed into constraints, primary priorities, and dynamic feature weights without silently inventing requirements or biasing toward any brand.
- **Trusted-source pricing with strict list-to-detail parity** — Prices are sourced exclusively from **official brand stores** and **5 major Indian retailers** (`Amazon India`, `Flipkart`, `Croma`, `Reliance Digital`, `Vijay Sales`). Hardened EMI/cashback, refurbished, non-product URL, and hardware-floor guards plus optional `2+` source consensus verification (`≤ 1.35×` spread) eliminate bad listings. Both the discovery feed and product detail pages read from the exact same canonical pricing selector (`0` mismatches verified across live queries).
- **Genuine-only review intelligence** — Combines a calibrated **LightGBM + exact TreeSHAP** model (trained on Salminen et al., 2022, CC BY 4.0) with a deterministic **commercialized-review detector** that catches and excludes sponsored posts, paid partnerships, free/gifted units, affiliate links/coupon codes, and promotional hype spam while preserving balanced independent reviews.
- **Exact-variant engineering depth** — Generations, SKUs, GPUs, RAM, and storage are strictly segregated so prices, benchmarks, and reviews never bleed across mismatched configurations.
- **Full student ecosystem** — Side-by-side comparison workbench, software compatibility solver (`MATLAB`, `SolidWorks`, `PyTorch`, `AutoCAD`, etc.), academic curriculum checklists, price history & alerts, non-custodial campus marketplace, rentals, lab booking, and group purchasing.

---

## Product Showcase

### Homepage — Dark & Light Mode (Brushed Apple-Silver Identity)

| Dark Mode | Light Mode |
| :---: | :---: |
| ![InsightEd Homepage — Dark Mode](./docs/screenshots/01-home-dark.png) | ![InsightEd Homepage — Light Mode](./docs/screenshots/02-home-light.png) |

### Live Unified Discovery & Best Overall Recommendation
Parses natural-language queries, assigns transparent dynamic weights (`Display 37%`, `Battery 37%`, `Portability 11%`, `Performance 8%`), distinguishes measured display evidence from unmeasured battery capacity, and surfaces the strongest overall buying decision with verified official Indian pricing.

![InsightEd Discover Results](./docs/screenshots/03-discover-results.png)

### Product Detail Page — Exact Canonical Price & Genuine-Only Reviews
Displays the exact same canonical INR offer, trust tier, and cross-verification status as the main discovery list (`₹1,72,083 · Official Brand Store · Cross-verified across 2 trusted sources`), grouped verified specs, configurations switcher with per-config prices, price history, and genuine-only review analytics.

![InsightEd Product Detail](./docs/screenshots/04-product-detail.png)

### Side-by-Side Comparison Workspace
Evaluates 2–4 exact configurations symmetrically with workload-aware trade-offs, review evidence, spec coverage bars, and uncertainty disclosures.

![InsightEd Side-by-Side Compare Workspace](./docs/screenshots/05-compare-workspace.png)

---

## Core Features

| Area | Implemented Capabilities |
| :--- | :--- |
| **Discovery & Ranking** | Natural-language Indian budget parsing (`lakh`, `k`, commas), brand-neutral MCDA ranking, dynamic query-based weights, strict hard vs. soft constraints, live search orchestration across official & retail APIs |
| **Pricing Intelligence** | Official Brand Stores + 5 Trusted Indian Retailers only, EMI/refurbished/URL/hardware-floor cleansing, optional `2+` source consensus verification, Total Acquisition Cost (TAC), EMI calculator, append-only price history & corrections, watchlists, and price alerts |
| **Review Authenticity** | Platt-calibrated LightGBM + exact TreeSHAP attribution, deterministic commercialized/sponsored/affiliate/incentivized review detector (strips independence disclaimers like *"not sponsored"* first), genuine-only filtering across owner & editorial reviews, 12-topic sentiment aggregation, and interactive Paste-to-Audit checker |
| **Catalogue Coverage** | `362` active products (`618` variants) across `14` engineering & student categories (`12+` laptop brands including Acer `40`, HP `32`, Lenovo `32`, Asus `30`, Dell `26`, Apple `14`, MSI `10`, Samsung `6`, LG `5`, Microsoft `4`) |
| **Engineering Compatibility** | Deterministic constraint solver for 10 engineering software profiles, CUDA allowlist, electrical/power checks, and 4-state verdict |
| **Identity & Academic** | Argon2id password hashing, JWT + rotating `HttpOnly` refresh cookies, dual CSRF protection, DPDP-consent onboarding, encrypted ephemeral college ID verification, RBAC admin console, and curriculum checklists |
| **Student Ecosystem** | Non-custodial peer marketplace, equipment rentals & lab bookings (PostgreSQL GiST exclusion constraints preventing overlaps), and group-buying coordination |
| **Security & Operations** | SSRF-hardened `SafeHttpClient`, API-key log scrubbing, Redis fail-closed sliding-window rate limiting, Prometheus `/metrics`, non-root Docker images, and production Nginx TLS config (`docker-compose.prod.yml`) |

---

## Architecture

```mermaid
flowchart LR
    UI["Next.js 15 + React 19\n(TypeScript, Tailwind v4)"] -->|REST /api/v1| API["FastAPI Modular Monolith\n(Python 3.12, 12 Modules)"]
    API --> PG[("PostgreSQL 16\nUUIDv7 · pg_trgm · btree_gist")]
    API --> RD[("Redis 7\nCache · Rate Limit · Broker")]
    RD --> WK["Celery Worker & Beat\nDiscovery · Pricing · Reviews"]
    WK --> PG
    API --> ML["LightGBM + TreeSHAP\n& Commercialized Filter"]
    WK --> SRC["Trusted Live Sources\nOfficial Brand Stores · 5 IN Retailers\nEditorial Labs · HN · SE · YouTube"]
```

### Tech Stack

| Layer | Technology |
| :--- | :--- |
| **Frontend** | Next.js 15.5 (App Router), React 19, TypeScript (strict), Tailwind CSS v4, Framer Motion, Recharts, Vitest |
| **Backend** | Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2.0 (asyncpg), Alembic, Structlog, Pytest |
| **Data & Queue** | PostgreSQL 16, Redis 7, Celery Worker + Beat |
| **ML & Analytics** | LightGBM, Scikit-learn, TreeSHAP (native exact attributions), deterministic commercialized-review analyzer |
| **Infrastructure** | Docker Compose (local + `docker-compose.prod.yml`), Nginx reverse proxy, non-root containers |

### Bounded Backend Modules (`backend/app/modules/`)

| Module | Code | Responsibility |
| :--- | :--- | :--- |
| `auth_profiles` | S1 | Auth, Argon2id, JWT/refresh rotation, RBAC, DPDP consent, ID verification |
| `academic` | S2 | Colleges, branches, semesters, subjects, curriculum checklists |
| `discovery` | S3 | Catalogue, open-world live adapters, MCDA ranking, best-recommendation & comparison |
| `pricing` | S4 | Offer normalization, FX snapshots, 4-winner compare, history, `trusted_indian_only` filtering |
| `reviews` | S5 | Multi-source collection, LightGBM+TreeSHAP, commercialized detector, 12-topic sentiment |
| `specifications` | S6 | Verified spec extraction, provenance, conflict detection, enrichment |
| `compatibility` | S7 | Deterministic software & electrical compatibility solver |
| `recommendations` | S8 | Multi-criteria preference scoring |
| `budget` | S10 | EMI calculator, budgets, watchlists, shopping lists |
| `marketplace` | S11 | Non-custodial marketplace, rentals, lab bookings, group purchases |
| `notifications` | S12 | Price alerts & in-app notifications |
| `analytics_explainability` | S13 | Audit logs, provenance telemetry, data-quality reporting |

---

## Verified Live Metrics

| Metric | Count / Status |
| :--- | :--- |
| Active products / variants | **362** products · **618** variants across **14** categories |
| Owner / community reviews | **2,153** (`2,087` `likely_genuine`, `36` `insufficient_evidence`, `30` `suspicious` excluded) |
| Independent editorial reviews | **913** (`Notebookcheck`, `RTINGS`, `Laptop Mag`, `Tom's Hardware`, `TechRadar`, `PCMag`, `Wired`, `UltrabookReview`, `The Verge`, `Dave2D`, `Jarrod'sTech`) |
| Variants with 2+ source verified pricing | **140** laptop variants (max spread `1.35×`) |
| List-to-detail parity audit (3 live queries, 243 results) | **`0` 404s · `0` price mismatches · `0` image mismatches · `0` title mismatches** |
| Banned-host images / garbage titles | **`0`** banned retailer images · **`0`** garbage non-product titles |
| Automated test suites | Backend: **94 passed** (16 suites) · Frontend: **44/44 passed** (15 Vitest files) · `tsc --noEmit`: **0 errors** |

---

## Quick Start (Docker Compose)

### 1. Clone and configure environment

```bash
git clone https://github.com/smanvith2025-afk/insighted-platform.git
cd insighted-platform
cp .env.example .env
```

*(Optional)* Add live search/shopping API keys in `backend/.env` or `.env` for live external discovery and enrichment:
- `SERPER_API_KEY`, `SERPAPI_API_KEY`, `EXA_API_KEY`, `TAVILY_API_KEY`

> Never commit `.env` or `backend/.env`. Only `.env.example` is tracked in Git.

### 2. Start the full stack

```bash
docker compose -p insighted-platform up -d --build
docker compose -p insighted-platform exec backend alembic upgrade head
```

### 3. Open the app

| Service | URL |
| :--- | :--- |
| **Frontend** | http://localhost:3000 |
| **API Docs (Swagger)** | http://localhost:8000/docs |
| **Backend Readiness** | http://localhost:8000/health/ready |
| **Prometheus Metrics** | http://localhost:8000/metrics |

### 4. Stop safely (preserving PostgreSQL data)

```bash
docker compose -p insighted-platform stop
```

*(Never run `docker compose down -v` unless you intentionally want to wipe your local database volume.)*

---

## Running Tests & Enrichment CLI

```bash
# Backend unit & integration tests (inside running backend container)
docker exec insighted-backend pytest -q

# Frontend typecheck & Vitest suite
cd frontend
npx tsc --noEmit
npm test -- --run

# Optional bulk catalogue maintenance commands (run inside backend container)
docker exec insighted-backend python -m app.modules.discovery.open_world.catalogue_enrichment --mode verify-prices
docker exec insighted-backend python -m app.modules.discovery.open_world.catalogue_enrichment --mode enrich-images
docker exec insighted-backend python -m app.modules.discovery.open_world.catalogue_enrichment --mode enrich-reviews
docker exec insighted-backend python -m app.modules.discovery.open_world.catalogue_enrichment --mode rectify-catalogue
```

---

## Documentation Index

| Document | Description |
| :--- | :--- |
| [docs/MASTER_STATUS.md](./docs/MASTER_STATUS.md) | Current implementation status, verified metrics, and test summary |
| [docs/FINAL_RELEASE_READINESS.md](./docs/FINAL_RELEASE_READINESS.md) | Release readiness audit, security controls, and production checklist |
| [docs/SYSTEM_ARCHITECTURE.md](./docs/SYSTEM_ARCHITECTURE.md) | Modular monolith design and architectural diagrams |
| [docs/DATABASE_DESIGN.md](./docs/DATABASE_DESIGN.md) | Normalized PostgreSQL 16 schema, constraints, and indexes |
| [docs/API_SPECIFICATION.md](./docs/API_SPECIFICATION.md) | REST `/api/v1` contracts, RBAC, and RFC 7807 errors |
| [docs/AI_ML_STRATEGY.md](./docs/AI_ML_STRATEGY.md) | LightGBM + TreeSHAP review authenticity, MCDA ranking, compatibility solver |
| [docs/PRICE_INTELLIGENCE.md](./docs/PRICE_INTELLIGENCE.md) | Offer normalization, TAC/EMI math, and staleness tiers |
| [docs/SECURITY_DESIGN.md](./docs/SECURITY_DESIGN.md) | Threat model, auth hardening, DPDP Act 2023, and rate limiting |
| [docs/phase-10/DEPLOYMENT_GUIDE.md](./docs/phase-10/DEPLOYMENT_GUIDE.md) | Production deployment guide (`docker-compose.prod.yml` + Nginx) |

---

## Repository Structure

```text
insighted-platform/
├── backend/
│   ├── app/modules/          # 12 bounded FastAPI domain modules
│   ├── alembic/              # Database migrations
│   ├── ml/                   # LightGBM + TreeSHAP training pipeline
│   └── tests/                # Pytest unit, security, ML & parity suites
├── frontend/
│   ├── public/images/        # Silver InsightEd brand logos & fallbacks
│   └── src/                  # Next.js 15 App Router pages, components & Vitest tests
├── deploy/                   # Production Nginx configuration
├── docs/                     # Architecture docs & product screenshots
├── scripts/                  # E2E validation & backup scripts
├── docker-compose.yml        # Local full-stack orchestration
└── docker-compose.prod.yml   # Hardened production Compose template
```
