# InsightEd — AI-Powered Engineering Student Resource & Shopping Intelligence Platform

> **Status**: Phase 0, Phase 1, Phase 2, & **Phase 3 (Checkpoints A, B, C)** — **COMPLETE**  
> **Implementation Status**: **Branch `feat/phase-3-identity-academic`** — S1 (`auth_profiles`), S2 (`academic`), and S13 (`audit_logs`) implemented, migrated (**51 tables** at `20261224_0003`), seeded with 3 clearly labeled unverified sample college archetypes (`is_demo_seed=true`, `is_verified=false`), hardened with R-19 fail-closed rate-limiting safeguards, integration-tested, and verified via Docker Compose. **Phase 4 (Product Discovery & Price Intelligence) has NOT started and awaits explicit human approval.**

---

## 1. Greenfield Declaration

`insighted-platform` is a **100% clean greenfield project**.

- Root directory: `C:\Users\smanv\.gemini\antigravity\scratch\insighted-platform` (verified nonexistent prior to initialization).
- **Zero legacy reuse**: No code, schemas, Streamlit apps, ranking engines, configurations, or assets have been inspected, imported, copied, or referenced from any pre-existing directory.
- This repository currently contains **specification and architecture documentation only**.

---

## 2. Product Summary

InsightEd is an AI-powered engineering student resource finder and shopping intelligence platform. It combines seven interconnected pillars into a single, explainable platform:

1. **Academic Intelligence** — College/university curriculum mapping (AICTE, VTU, Anna, Mumbai, autonomous/IIT/NIT models) across branches, semesters, subjects, and labs.
2. **Product Discovery** — Multi-source search covering textbooks, laptops, calculators, workshop tools, Arduino/ESP32 kits, sensors, robotics, and 3D-printing materials.
3. **Price Intelligence** — Variant-safe multi-seller comparison, Total Acquisition Cost (TAC), historical price tracking, staleness-labeled observations, student discounts, rentals, and price-drop alerts.
4. **Review Verification** — Multi-signal NLP + calibrated ML review authenticity assessment (`likely_genuine`, `suspicious`, `insufficient_evidence`) with SHAP explanations and first-party verified student reviews.
5. **Engineering Compatibility** — Deterministic constraint solver for voltage, current draw, communication buses, pin allocation, required accessories, and software hardware-requirements.
6. **Personalized AI** — Provider-agnostic LLM assistant grounded strictly in database facts (never inventing specs or prices), paired with configurable multi-criteria ranking.
7. **Student Ecosystem** — Student discounts, peer second-hand marketplace, rentals, lab booking, group purchasing, college-to-college exchange, AR/3D showroom readiness, and one-click project kit builder.

---

## 3. Architecture At-a-Glance

- **Frontend**: Next.js 15 (App Router), React 19, TypeScript (strict), Tailwind CSS v4, dark-first accessible UI (Radix UI / owned primitives), TanStack Query, Recharts.
- **Backend**: Modular Monolith on **Python 3.12**, FastAPI, Pydantic v2 — **13 bounded domain modules** under `backend/app/modules/`.
- **Database**: PostgreSQL 16 (`pg_trgm`; optional `pgvector` in Phase 7), SQLAlchemy 2.0 (async via `asyncpg`), Alembic migrations.
- **Async & Cache**: Redis 7 + Celery workers & Celery Beat.
- **AI / ML**: LightGBM + Scikit-learn + SHAP TreeExplainer; compact Sentence-Transformers (PyTorch, justified only where dense semantics outperform TF-IDF); deterministic constraint graph for compatibility; `LLMProvider` abstraction (Gemini default, OpenAI optional, Ollama local fallback).
- **Currency & Locale**: INR (`INR`) initial default; schema ready for multi-currency ISO 4217.

---

## 4. Documentation Index

| # | Document | Purpose |
|---|----------|---------|
| 1 | [README.md](./README.md) | Project overview, greenfield declaration, index, status dashboard |
| 2 | [VISION.md](./docs/VISION.md) | Product thesis, 5 personas, 6 modules, principles, non-goals |
| 3 | [PRD.md](./docs/PRD.md) | Complete requirements for 50 core + 10 ecosystem features, 18 pages, NFRs, gap resolutions |
| 4 | [FEATURE_TRACEABILITY.md](./docs/FEATURE_TRACEABILITY.md) | Complete 60-feature specification matrix (all 8 required fields per feature) |
| 5 | [SYSTEM_ARCHITECTURE.md](./docs/SYSTEM_ARCHITECTURE.md) | Modular monolith design, 13 services, Mermaid C4/sequence/extension diagrams |
| 6 | [DATABASE_DESIGN.md](./docs/DATABASE_DESIGN.md) | Normalized PostgreSQL 16 schema (46 physical tables), UUIDv7 contract, ERDs, constraints, indexes |
| 7 | [API_SPECIFICATION.md](./docs/API_SPECIFICATION.md) | REST `/api/v1` contracts, auth, RBAC, RFC 7807 errors, endpoint catalog |
| 8 | [AI_ML_STRATEGY.md](./docs/AI_ML_STRATEGY.md) | Review ML + SHAP, MCDA ranking, compatibility solver, grounded LLM RAG |
| 9 | [PRICE_INTELLIGENCE.md](./docs/PRICE_INTELLIGENCE.md) | Multi-provider adapters, verified API feasibility matrix, TAC/EMI, staleness tiers |
| 10 | [SECURITY_DESIGN.md](./docs/SECURITY_DESIGN.md) | STRIDE threat model, auth, DPDP Act 2023, prompt-injection defense, audit logs |
| 11 | [DEVELOPMENT_ROADMAP.md](./docs/DEVELOPMENT_ROADMAP.md) | Phases 0–10 plan, entry/exit gates, Phase 2 prerequisites |
| 12 | [TECHNICAL_DECISIONS.md](./docs/TECHNICAL_DECISIONS.md) | 14 Architecture Decision Records (ADR-001 through ADR-014) + Phase 2 Authorization Record |
| 13 | [RISK_REGISTER.md](./docs/RISK_REGISTER.md) | 18+ technical/legal/data/ML risks, mitigations, prompt ambiguities & resolutions |
| 14 | [TESTING_STRATEGY.md](./docs/TESTING_STRATEGY.md) | Pytest, Vitest, Playwright, axe-core, ML eval, provenance, security & load testing |
| 15 | [COST_ESTIMATION.md](./docs/COST_ESTIMATION.md) | Stage 0/1/2 cloud, API, and LLM cost breakdown with guardrails |

---

## 5. Local Development Environment Findings

Verified on host machine (Windows PowerShell, 2026-12-24):

| Tool | Status | Path / Notes |
|------|--------|--------------|
| `git` | FOUND | `C:\Program Files\Git\cmd\git.exe` |
| `python` | FOUND | `C:\Python314\python.exe` (Python 3.14 — **pin backend to Python 3.12** via Docker/pyenv/venv for ML wheel compatibility) |
| `node` | FOUND | `C:\Program Files\nodejs\node.exe` |
| `npm` | FOUND | `C:\Program Files\nodejs\npm.ps1` |
| `docker` | NOT FOUND | **Phase 2 prerequisite**: Install Docker Desktop (or native PostgreSQL 16 + Redis 7) |
| `uv` | NOT FOUND | Optional Python package manager (Phase 2 can use `pip` or install `uv`) |

---

## 6. Phase Progress Dashboard

| Phase | Name | Status |
|-------|------|--------|
| **Phase 0** | Product Research and Requirements | **Complete** |
| **Phase 1** | Architecture and Technical Design | **Complete** |
| **Phase 2** | Project Foundation | **Complete** |
| **Phase 3** | Student Identity & Academic Intelligence | **Complete** (Checkpoints A, B, C verified; awaiting Phase 4 approval) |
| Phase 4 | Product Discovery & Price Intelligence | Planned |
| Phase 5 | Trust & Review Intelligence | Planned |
| Phase 6 | Engineering Intelligence | Planned |
| Phase 7 | AI & Recommendation Engine | Planned |
| Phase 8 | Student Ecosystem | Planned |
| Phase 9 | Integration & Quality Assurance | Planned |
| Phase 10 | Deployment | Planned |

---

## 7. Local Startup (Docker Compose) & Next Step

```powershell
# Start full stack (PostgreSQL 16, Redis 7, FastAPI, Celery Worker & Beat, Next.js 15)
docker compose up -d

# Apply / verify database migrations
docker compose exec backend alembic upgrade head

# Health & module endpoints
# Frontend: http://127.0.0.1:3000
# API Docs: http://127.0.0.1:8000/docs
# Readiness: http://127.0.0.1:8000/health/ready
# Modules: http://127.0.0.1:8000/api/v1/modules
```

Phase 2 is complete and verified. **Do not begin Phase 3 without explicit approval.**

### Approved Phase 2 Decisions (2026-12-24)
1. Official repository: `C:\Users\smanv\.gemini\antigravity\scratch\insighted-platform`.
2. Modular monolith with 13 bounded logical modules (no independent microservices).
3. Python 3.12, FastAPI, Next.js 15, React 19, PostgreSQL 16, Redis 7, Celery.
4. Docker Desktop & Docker Compose required (stop if unavailable).
5. Institutional email OTP + privacy-preserving manual ID verification with strict deletion controls.
6. Four-tier compliant review architecture (no unauthorized scraping or fabricated experiences).
7. Non-custodial marketplace MVP (no escrow).
8. Gemini initial cloud LLM + Ollama local fallback behind interchangeable `LLMProvider`.
9. Free and authorized price data sources only (no paid subscriptions without approval).
