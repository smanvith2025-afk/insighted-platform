# InsightEd — Testing & Quality Assurance Strategy

## 1. Testing Pyramid & Mandatory Principles

- **No untested feature completion**: Every feature in [FEATURE_TRACEABILITY.md](./FEATURE_TRACEABILITY.md) must pass its assigned unit, integration, and acceptance tests before its status changes from `Planned` to `Complete`.
- **Zero fake passes**: Tests run against real ephemeral PostgreSQL 16 + Redis 7 containers in CI (never SQLite-only substitutes that hide `TSTZRANGE`, `EXCLUDE`, `GIN`, or `DECIMAL` bugs).
- **Coverage Targets**: ≥ 80% line coverage on core domain logic (`pricing`, `compatibility`, `recommendations`, `budget`, `reviews`, `auth`); ≥ 90% on financial/TAC/EMI math and security guards.

---

## 2. Test Layers & Tooling Matrix

| Layer | Tooling | Scope & Critical Assertions | Runs In |
|-------|---------|-----------------------------|---------|
| **Backend Unit** | `pytest`, `pytest-asyncio`, `hypothesis` | **UUIDv7 RFC 9562 (`version==7`, variant, 10k-call monotonicity, PG round-trip)**, TAC & EMI math (incl. 0% interest, missing shipping, `DECIMAL` precision), price state machine (`live`/`cached`/`community_verified`/`unavailable`), Bayesian brand shrinkage, condition rubric safety caps, seller-bundle optimizer | Every PR |
| **Backend Integration** | `pytest`, `httpx.AsyncClient`, Testcontainers (Postgres 16 + Redis 7) | Auth/JWT/refresh reuse detection, RBAC matrix across all 5 roles, curriculum import, **double-booking `409 Conflict` race test** (Postgres `EXCLUDE`), group-buy concurrency, Celery alert cooldown deduplication | Every PR |
| **API Contract & Schema** | OpenAPI schema validation, `pydantic` strict mode | Response envelopes, RFC 7807 error payloads, mandatory 9 recommendation explanation fields, mandatory 11 review evidence fields, TypeScript generated-type sync | Every PR |
| **Price & Provenance Integrity** | Dedicated Pytest suite | Zero variant mixing (8GB vs 16GB / Indian vs US ISBN never share history), zero fabricated prices on missing offers, `last_verified_at` & `source_provenance` non-null enforcement, **`cached` and `community_verified` prices never labeled `live`**, `community_verified` never overrides active official API offer | Every PR |
| **Compatibility Solver** | Golden Fixture Matrix (deterministic) | **25+ electrical circuit fixtures** (5V-into-3.3V ESP32, motor stall current, duplicate I2C `0x76`, missing USB-C cable, wide breadboard) + **80 software-laptop truth-table pairs** → **100% defect recall required** | Every PR |
| **ML Evaluation Suite** | `pytest -m ml_eval`, `scikit-learn`, `shap` | Group-stratified + chronological splits on Tier 3 corpora (McAuley Amazon 2023, YelpZip/NYC, Ott, Salminen CG/OR) + domain stress set: **PR-AUC ≥ 0.80, ROC-AUC ≥ 0.85, Macro-F1 ≥ 0.78, 10-bin ECE ≤ 0.06, Brier ≤ 0.14, genuine 5★ FPR ≤ 8%, abstention 10–35%, SHAP additivity `< 1e-5` & 100% determinism, `all-MiniLM-L6-v2` ablation `ΔPR-AUC ≥ +0.03`** | Model change / Weekly |
| **LLM & Prompt-Injection Suite** | `pytest -m ai_safety` (Ollama mock / replay fixtures) | 50 drafts with subtly altered prices/RAM/voltages → **100% numeric verifier catch rate**; adversarial review injection strings (`"Ignore previous instructions..."`) cannot alter ranking, leak system prompt, or invoke forbidden tools | Every PR on `S9` |
| **Frontend Unit & Component** | `vitest`, React Testing Library | Staleness badges, EMI drawer math, comparison diff-only toggle, checklist state updates, empty/error states, `en-IN` INR formatting (`₹1,24,999`) | Every PR |
| **E2E & Accessibility** | `playwright`, `@axe-core/playwright` | Critical flows across all 18 pages (onboarding → checklist → compare → pricing/alert → review audit → kit builder → assistant → marketplace → booking → DPDP delete); **zero critical/serious WCAG 2.1 AA violations** | PR (smoke) / Nightly (full) |
| **Security Testing** | `bandit`, `pip-audit`, `npm audit`, OWASP ZAP baseline | Dependency CVEs, secret scanning (`gitleaks`), ID upload magic-byte rejection & post-decision purge test, CORS/CSP/header checks, SQLi/XSS fuzzing | Every PR / Pre-release |
| **Performance & Load** | `k6` or `locust` | Target p95 ≤ 300ms cached catalog/compare, p95 ≤ 800ms compatibility check, 100 concurrent virtual users sustained, Celery queue backlog recovery | Phase 9 / Pre-release |

---

## 3. Continuous Integration (CI) Quality Gates

Every Pull Request must pass:
1. **Static & Lint**: `ruff`, `mypy --strict` (backend), `eslint`, `tsc --noEmit` (frontend).
2. **Secret Scan**: `gitleaks` (blocks committed API keys/tokens).
3. **Database Migrations**: `alembic upgrade head` → `alembic downgrade base` → `alembic upgrade head` round-trip test.
4. **Unit + Integration + Contract + Integrity + Compatibility + AI Safety Suites**.
5. **Frontend Build + Vitest + Playwright Smoke + axe-core**.
6. **Dependency Audit**: Zero unwaived Critical/High CVEs.

---

## 4. Non-Negotiable Release Blockers (Phase 9 Exit)

- Any failed compatibility safety fixture (missed electrical/software mismatch).
- Any displayed price lacking `last_verified_at` or `source_provenance`, or stale price badged `live`.
- Any `review_authenticity_assessments` output outside `{likely_genuine, suspicious, insufficient_evidence}`.
- Any verified test showing persisted ID verification images after admin decision.
- Any unbacked numeric claim slipping past the AI Assistant verifier.
- Any critical/high security vulnerability or unresolved double-booking race condition.
