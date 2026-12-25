# InsightEd — Development Roadmap (Phases 0–10)

## 1. Phase Dependency Flowchart

```mermaid
flowchart LR
    P0["Phase 0: Product Research"] --> P1["Phase 1: Architecture & Specs"]
    P1 --> GATE{{"Human Approval Gate"}}
    GATE --> P2["Phase 2: Project Foundation"]
    P2 --> P3["Phase 3: Identity & Academic Intel"]
    P3 --> P4["Phase 4: Discovery & Price Intel"]
    P4 --> P5["Phase 5: Trust & Review Intel"]
    P4 --> P6["Phase 6: Engineering Compatibility"]
    P5 --> P7["Phase 7: AI & Recommendation Engine"]
    P6 --> P7
    P7 --> P8["Phase 8: Student Ecosystem"]
    P8 --> P9["Phase 9: Integration & QA"]
    P9 --> P10["Phase 10: Deployment"]
```

---

## 2. Phase-by-Phase Execution Plan

| Phase | Goal | Key Deliverables | Exit / Verification Gate | Est. Solo-Equiv Effort |
|-------|------|------------------|--------------------------|------------------------|
| **Phase 0** *(Complete)* | Product Research & Requirements | `VISION.md`, `PRD.md`, `FEATURE_TRACEABILITY.md`, API feasibility research, gap audit | All 60 features mapped; zero fabrication; contradictions resolved | 1–2 days |
| **Phase 1** *(Complete)* | Architecture & Technical Design | `SYSTEM_ARCHITECTURE.md`, `DATABASE_DESIGN.md`, `API_SPECIFICATION.md`, `AI_ML_STRATEGY.md`, `PRICE_INTELLIGENCE.md`, `SECURITY_DESIGN.md`, `TECHNICAL_DECISIONS.md`, `RISK_REGISTER.md`, `TESTING_STRATEGY.md`, `COST_ESTIMATION.md`, `DEVELOPMENT_ROADMAP.md` | All 15 docs verified; **hard stop pending user approval** | 1–2 days |
| **Phase 2** *(Complete)* | Project Foundation | Repo init (`git`), Next.js 15 + Tailwind v4 dark-first design system shell, FastAPI Python 3.12 skeleton (13 empty module boundaries), SQLAlchemy/Alembic, Docker Compose (Postgres 16, Redis 7, Celery), GitHub Actions CI, baseline tests | `docker compose up` healthy; `/health/ready` green; CI lint + pytest + vitest pass (`d5b178e` + security fixes `3791a4e`, `3fffa3e`) | 4–6 days |
| **Phase 3** *(Complete — Checkpoints A, B, C)* | Identity & Academic Intelligence (#2, #3, #5) | S1 auth (Argon2id, JWT + rotating refresh cookie, dual CSRF, DPDP erasure, `.ac.in` OTP, AES-256-GCM ephemeral ID verification), S2 colleges/branches/degrees/years/semesters/subjects/courses/resources, 3 unverified demo archetypes, transactional JSON import, semester checklist UI, Onboarding & Dashboard, R-19 fail-closed limiter | **51 tables** (`20261224_0003`); full 15-step integration & security regression suite green; `npm audit` = 0 vulns; awaiting approval for Phase 4 | 1.5–2 weeks |
| **Phase 4** *(Complete — 4A–4E + Open-World)* | Product Discovery & Price Intelligence (#6, #8, #9, #13, #16, #17, #20, #28) | S3 catalog search (`pg_trgm`) + Open-World discovery (27 sources, live Open Icecat, isolated Chromium worker verified), S4 pricing engine, 4-winner compare, immutable `price_history`, EMI calc, shopping planner, watchlist, alerts, all 7 Phase 4D UI routes, Phase 4E E2E suite | **62 tables** (`20261225_0007`); all critical E2E journeys green; `npm audit --omit=dev` = 0 vulns; see `docs/MASTER_STATUS.md` | 2.5–3 weeks |
| **Phase 5** | Trust & Review Intelligence (#21–#27, #29, #30) | S5 4-tier review architecture, verified student experience submission, senior endorsements, offline LightGBM training + calibration + **SHAP TreeExplainer**, user-paste review audit, brand reliability Bayesian stats, durability timeline, citation-backed pros/cons | PR-AUC ≥ 0.80, ECE ≤ 0.06, positive-review FPR ≤ 8%; SHAP determinism; zero synthetic live reviews | 2.5–3 weeks |
| **Phase 6** | Engineering Intelligence (#31–#40, #43, #44) | S6 parametric specs (Arduino/ESP32/sensors/robotics/IoT/soldering/mech/PPE/3D filaments), S7 deterministic electrical & software compatibility solver, auto-accessory injection, Component Explorer & Kit Builder sandbox | 100% defect recall on 25+ circuit & 80 software truth-table tests | 2–2.5 weeks |
| **Phase 7** | AI & Recommendation Engine (#1, #4, #7, #10, #19, #41, #42, #45–#50) | S8 configurable MCDA ranker + 9-field explanations + alternatives/in-stock swaps, S9 `LLMProvider` (Gemini/OpenAI/Ollama), grounded SSE chat + prompt-to-BOM + numeric verifier, lifespan predictor, maintenance reminders, curriculum lookahead | 100% catch rate on altered numeric LLM tests; prompt-injection tests pass; zero invented prices/SKUs | 2.5–3 weeks |
| **Phase 8** | Student Ecosystem (#11, #12, #14, #15, #18, #51–#60) | Student discounts + moderated ID verification purge, second-hand marketplace + condition rubric + college exchange, rentals/sharing, PostgreSQL exclusion lab bookings, group buys, campus store feed adapter, `.glb`/`.usdz` AR/showroom media hook, 3-scenario budget estimator, 1-click kit builder, subscription preview | Booking race test grants exactly 1 (`409` on conflict); ID image purged post-decision; non-escrow notice displayed | 3–3.5 weeks |
| **Phase 9** | Integration & QA | Full Playwright E2E across 18 pages, OWASP security scan, prompt-injection red-teaming, load/latency benchmarks, WCAG axe-core audit, ML drift dashboard | All NFR targets met; zero critical/high security findings; coverage ≥ 80% core logic | 1.5–2 weeks |
| **Phase 10** | Deployment & Operations | Production cloud provisioning (Vercel, Render/Railway, Neon, Upstash), TLS/secrets, automated daily DB backups + restore drill, Sentry/OpenTelemetry monitoring, runbooks & operational docs | Restore drill verified; uptime alerts active; smoke tests green in prod | 1 week |

**Total Estimated Engineering Effort**: ~19–24 developer-weeks (solo full-stack pacing; compresses significantly with parallel frontend/backend/ML contributors).

---

## 3. Phase 2 Local Environment Prerequisites (Before Coding Begins)

Verified on local Windows host (`2026-12-24`):

1. **Docker Desktop** *(Installed & verified: `29.10.2`, Compose `v5.8.1`)* — runs PostgreSQL 16 (`pg_trgm`, `btree_gist`), Redis 7, Celery, and Python 3.12 identically to production.
   - *Fallback if Docker cannot be installed*: Install Python 3.12 alongside Python 3.14 (via `winget install Python.Python.3.12` or `pyenv-win`), native PostgreSQL 16, and Memurai/Redis-compatible local service.
2. **Optional**: Install `uv` (`powershell -c "irm https://astral.sh/uv/install.ps1 | iex"`) for fast deterministic Python dependency locking.
3. **API Keys (Optional in Phase 2, Needed in Phases 4/7)**:
   - Local Ollama (free offline dev) or Gemini API paid key.
   - Free developer keys: Digi-Key, Mouser, Element14, Google Books (optional).
4. **Workspace**: Open `C:\Users\smanv\.gemini\antigravity\scratch\insighted-platform` as active workspace.

---

## 4. Rollout Milestones

- **Milestone M1 (End of Phase 4)**: *Usable Price & Academic MVP* — onboarding, checklists, textbook/electronics discovery, multi-seller TAC comparison, price history & alerts.
- **Milestone M2 (End of Phase 6)**: *Engineering Trust Core* — review authenticity audit + verified student experiences + deterministic hardware/software compatibility engine.
- **Milestone M3 (End of Phase 7)**: *Full AI Companion Beta* — grounded assistant, MCDA explanations, prompt-to-BOM, future-semester lookahead.
- **Milestone M4 (End of Phase 10)**: *Production Multi-Campus Release* — complete ecosystem, QA-hardened, monitored & backed up.
