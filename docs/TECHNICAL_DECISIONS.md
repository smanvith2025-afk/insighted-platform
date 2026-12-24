# InsightEd — Technical Decisions (Architecture Decision Records)

Every major architectural, stack, ML, data, and policy choice is documented here. Silent technology drift is prohibited; changing any decision requires a new ADR superseding the prior entry.

---

### ADR-001: Modular Monolith Backend Over Microservices
- **Status**: Accepted
- **Context**: InsightEd has 13 logical domain services and a small/early engineering team building a greenfield platform.
- **Decision**: Implement as a single FastAPI codebase organized into 13 strictly isolated domain modules (`backend/app/modules/<domain>/`) communicating through typed Python interfaces and an internal domain event bus.
- **Alternatives Considered**: Distributed microservices (Kubernetes/gRPC/Kafka) from day 1.
- **Justification**: Preserves ACID transactions across pricing, alerts, and lab bookings; cuts infra/DevOps cost and latency dramatically; keeps clean seams for future extraction if scale demands.
- **Trade-offs**: Shared deployment lifecycle and single runtime scaling unit until a module is split out.
- **Revisit Trigger**: Sustained worker/module bottleneck (>50k MAU or isolated GPU inference scaling needs).

### ADR-002: Next.js 15 + React 19 + TypeScript (Strict) + Tailwind CSS v4
- **Status**: Accepted
- **Context**: Need fast SEO-friendly landing/discovery pages, dense interactive comparison tables, dark-first accessible UI, and mobile responsiveness.
- **Decision**: Next.js 15 App Router, React 19, TypeScript strict mode, Tailwind CSS v4, Radix UI accessible owned primitives, TanStack Query, Recharts.
- **Alternatives Considered**: Streamlit (rejected — unsuitable for multi-page consumer UX, auth, mobile, and SEO), SvelteKit, Vite SPA.
- **Justification**: Industry-standard React ecosystem, native SSR/ISR for catalog pages, first-class Vercel deployment, strong accessibility primitives.
- **Trade-offs**: Higher initial setup than a Python-only UI; mitigated by clear OpenAPI-generated TypeScript client types.
- **Revisit Trigger**: None expected.

### ADR-003: Pin Backend Runtime to Python 3.12 (Despite Host Having Python 3.14)
- **Status**: Accepted
- **Context**: Local Windows host runs Python 3.14 (`C:\Python314\python.exe`) and lacks Docker. ML wheels (PyTorch, LightGBM, SHAP) routinely lag new Python releases.
- **Decision**: Pin backend runtime and Docker images to **Python 3.12.x**; install Docker Desktop (or isolated Python 3.12 venv + native Postgres/Redis) as a Phase 2 prerequisite.
- **Alternatives Considered**: Developing directly on Python 3.14.
- **Justification**: Prevents fragile C-extension build failures and guarantees CI/prod parity.
- **Trade-offs**: Requires installing Docker Desktop or a secondary Python 3.12 toolchain on dev machine.
- **Revisit Trigger**: Full binary wheel availability for PyTorch, LightGBM, and SHAP on Python 3.14+.

### ADR-004: PostgreSQL 16 + SQLAlchemy 2.0 Async + Alembic (No Separate Vector DB in MVP)
- **Status**: Accepted
- **Context**: Platform requires complex relational constraints (variants, curriculum DAGs, booking exclusions), fuzzy text search, time-series price history, and optional semantic search.
- **Decision**: PostgreSQL 16 as single primary datastore with `pg_trgm`, `btree_gist`, and optional `pgvector` extension in Phase 7; SQLAlchemy 2.0 async (`asyncpg`); Alembic migrations.
- **Alternatives Considered**: Separate MongoDB / Pinecone / InfluxDB from day 1.
- **Justification**: Avoids multi-database sync bugs and extra SaaS bills; `BRIN` indexes + monthly partitioning handle millions of price observations; `pgvector` handles <1M product embeddings comfortably.
- **Trade-offs**: Extremely large semantic corpora (>10M vectors) would eventually benefit from dedicated HNSW infrastructure.
- **Revisit Trigger**: Semantic index > 1M vectors or p95 vector query > 150ms.

### ADR-005: Redis 7 + Celery Workers & Celery Beat
- **Status**: Accepted
- **Context**: External API refreshes, price-drop alerts, batch ML scoring, and maintenance reminders must not block HTTP requests.
- **Decision**: Redis 7 for caching, sliding-window rate limits, and Celery broker; Celery workers + Celery Beat for background and scheduled jobs.
- **Alternatives Considered**: FastAPI `BackgroundTasks` (loses jobs on restart), Kafka + custom workers (overkill for MVP).
- **Justification**: Durable retries, exponential backoff, rate-limited queues per external API provider, battle-tested Python ecosystem.
- **Trade-offs**: Adds 1 broker + worker processes (mitigated in dev via Docker Compose).
- **Revisit Trigger**: Event replay/streaming analytics requirements exceeding Celery patterns.

### ADR-006: LightGBM + Calibrated Probabilities + SHAP TreeExplainer for Review Intelligence
- **Status**: Accepted
- **Context**: Prompt requires explainable ML for review authenticity with SHAP where meaningful — never decorative charts.
- **Decision**: Train a calibrated LightGBM classifier on tabular + text/semantic-derived signals outputting `{likely_genuine, suspicious, insufficient_evidence}`, explained via exact **SHAP TreeExplainer** feature attributions. PyTorch compact Sentence-Transformers (`all-MiniLM-L6-v2`) used strictly for embedding similarity/contradiction features *only if* offline eval shows gain over TF-IDF.
- **Alternatives Considered**: Fine-tuned black-box LLM classifier (expensive, uncalibrated, weak SHAP story); rule-only heuristics (brittle).
- **Justification**: Fast CPU inference, strong tabular performance, native exact Shapley values, calibrated probabilities, low cost.
- **Trade-offs**: Requires careful offline dataset curation and regular drift checks.
- **Revisit Trigger**: Significant domain shift once native verified student review corpus exceeds 25k entries.

### ADR-007: Provider-Agnostic `LLMProvider` Interface (Gemini Default, OpenAI Optional, Ollama Dev)
- **Status**: Accepted
- **Context**: LLM pricing and free-tier terms change frequently; zero vendor lock-in desired.
- **Decision**: Define `LLMProvider` abstract interface supporting structured JSON output and SSE streaming, with adapters for Google Gemini (Flash default), OpenAI (mini/economy optional), and local Ollama (zero-cost offline tests). **Hard rule**: Never send PII or student IDs to free-tier endpoints whose terms allow training use.
- **Alternatives Considered**: Direct hard-coded SDK calls to one vendor.
- **Justification**: Protects against rate limits/outages/pricing shifts and enables offline CI testing.
- **Trade-offs**: Lowest-common-denominator tool-calling wrapper layer to maintain.
- **Revisit Trigger**: None expected.

### ADR-008: Deterministic Compatibility Solver (Zero LLM Guessing)
- **Status**: Accepted
- **Context**: Electrical mismatches (5V into 3.3V pins, motor stall current overload) damage real hardware.
- **Decision**: Implement compatibility checking (hardware & software) as a pure deterministic constraint graph in Python (`S7`) over typed DB specifications. LLMs may only extract intent or explain solver outputs.
- **Alternatives Considered**: Prompting an LLM to judge compatibility directly.
- **Justification**: Reproducible, unit-testable, auditable, 0% hallucination risk on known specs.
- **Trade-offs**: Requires structured spec curation for components/software profiles.
- **Revisit Trigger**: Never replace solver; only expand automated datasheet ingestion feeding verified specs.

### ADR-009: 4-Tier Compliant Review Architecture
- **Status**: Accepted
- **Context**: Official Amazon Creators API omits review text; Flipkart closed direct sign-ups; scraping protected sites violates ToS/anti-bot rules.
- **Decision**: Adopt (1) First-party Verified Student Reviews, (2) On-demand User-Submitted Review Audit, (3) Public academic datasets strictly for offline ML training (never displayed live), (4) Disabled-by-default pluggable adapter for licensed third-party review providers.
- **Alternatives Considered**: Scraping Amazon/Flipkart behind anti-bot bypasses (rejected — violates rules & legal terms).
- **Justification**: Legally compliant, resilient, builds proprietary defensible student trust data.
- **Trade-offs**: Cold-start review volume at launch — mitigated by honest "Insufficient Evidence" labels and senior contributor onboarding.
- **Revisit Trigger**: Securing official commercial review licensing or partnership.

### ADR-010: In-House Two-Tier Student Verification (Deferred SheerID / UNiDAYS)
- **Status**: Accepted
- **Context**: SheerID (~\$50k–\$100k+/yr custom quotes) and UNiDAYS (closed B2B) are infeasible for MVP.
- **Decision**: Implement (1) automated `.ac.in`/`.edu.in` email OTP using open university domain registries, and (2) moderated encrypted ephemeral College ID upload (image purged immediately after review; only status/hash/expiry stored).
- **Alternatives Considered**: SheerID/UNiDAYS enterprise contracts at launch.
- **Justification**: Near-zero cost, India-friendly, DPDP-aligned ephemeral storage.
- **Trade-offs**: Manual moderation overhead for colleges without `.ac.in` email addresses.
- **Revisit Trigger**: Revenue-backed scale (>25,000 active verified students) or brand partner mandating SheerID.

### ADR-011: Non-Custodial Marketplace & Rental MVP (No Escrow in v1)
- **Status**: Accepted
- **Context**: Module 2 & 6 include peer second-hand sales, rentals, and group buys without specifying KYC, RBI payment compliance, or escrow dispute resolution.
- **Decision**: Phase 8 MVP provides verified-student discovery, structured condition rubrics, moderated messaging, and campus-pickup safety checklists — **no platform payment custody or escrow**.
- **Alternatives Considered**: Building wallet/escrow via payment gateway before launch.
- **Justification**: Eliminates financial/regulatory/chargeback liability during MVP while still delivering core student value.
- **Trade-offs**: Less buyer protection than managed escrow; explicitly disclosed in UI.
- **Revisit Trigger**: Post-beta traction + legal review for Razorpay Route / regulated escrow integration.

### ADR-012: INR-First Monetary Model with ISO 4217 Multi-Currency Readiness
- **Status**: Accepted
- **Context**: Initial target audience is Indian engineering students, with prompt requiring multi-currency readiness.
- **Decision**: Store all amounts as `DECIMAL(12,2)` alongside `CHAR(3)` ISO 4217 currency (`INR` default). Display Indian numbering (`₹1,24,999`) via `Intl.NumberFormat('en-IN')`; keep conversion tables decoupled so foreign distributors (Digi-Key USD) convert via dated FX snapshots without overwriting native amounts.
- **Alternatives Considered**: Hard-coding bare numbers assuming INR everywhere.
- **Justification**: Prevents subtle currency mixing bugs and preserves auditability for international electronics distributors.
- **Trade-offs**: Small extra column overhead and explicit FX-timestamp labeling when showing converted INR prices.
- **Revisit Trigger**: Expanding outside India.

### ADR-013: RFC 9562 UUIDv7 Primary Keys via `uuid6` on Python 3.12
- **Status**: Accepted
- **Context**: PostgreSQL primary keys require globally unique, time-sortable identifiers for B-tree locality, while backend runtime is pinned to Python 3.12 (`ADR-003`), which lacks Python 3.14's stdlib `uuid.uuid7()`.
- **Decision**: Generate all entity IDs in the application layer (`backend/app/core/ids.py: new_uuid7()`) using the pure-Python MIT-licensed `uuid6` library (`uuid6.uuid7()`). Explicitly forbid `server_default=func.gen_random_uuid()` (UUIDv4).
- **Alternatives Considered**: PostgreSQL random UUIDv4 (`gen_random_uuid()`), sequential `BIGINT` IDs (exposes enumeration count), custom bit-packing implementation.
- **Justification**: Preserves B-tree append locality, avoids enumeration leaks, zero native compile deps, standard `uuid.UUID` interop with SQLAlchemy 2.0 + `asyncpg`.
- **Trade-offs**: Tiny extra dependency (`uuid6`) until migrating past Python 3.12.
- **Revisit Trigger**: Upgrading backend runtime to Python 3.14+ (switch internal call to stdlib `uuid.uuid7()`).

### ADR-014: Distinct `live`, `cached`, `community_verified`, and `unavailable` Price State Machine
- **Status**: Accepted
- **Context**: InsightEd mixes free official distributor APIs, previously cached snapshots, and verified-student reports (for WAF-protected Indian maker stores without APIs). Collapsing these into a single age badge risks misleading students.
- **Decision**: Track orthogonal `price_state` (`live|cached|community_verified|unavailable`) and `freshness_tier` (`live_lt_15m|recent_24h|aging_7d|stale_gt_7d|unavailable`) on both `offers` and immutable `price_history`. Only `official_api`/`affiliate_feed`/real-time `campus_store_feed` observations ≤ 15m old qualify as `live`.
- **Alternatives Considered**: Single `is_live` boolean or age-only badge.
- **Justification**: Guarantees provenance honesty, prevents `community_verified` reports from overwriting official API prices, and enforces alert-trigger eligibility cleanly.
- **Trade-offs**: Slightly richer API payload and UI badge grammar.
- **Revisit Trigger**: None expected.

---

## Phase 2 Human Authorization Record (2026-12-24)

Approved decisions applied prior to Phase 2 coding:
1. Official repository: `C:\Users\smanv\.gemini\antigravity\scratch\insighted-platform`.
2. Architecture: Modular monolith with 13 bounded logical modules (no independent microservices).
3. Technology: Python 3.12, FastAPI, Next.js 15, React 19, PostgreSQL 16, Redis 7, Celery.
4. Infrastructure: Docker Desktop and Docker Compose required (**currently blocked pending Docker Desktop installation on host**).
5. Student verification: Institutional email OTP + privacy-preserving manual ID verification with strict retention/deletion controls.
6. Review intelligence: Four-tier compliant review architecture; zero unauthorized scraping or fabricated student experiences.
7. Marketplace: Non-custodial MVP (no escrow/payment custody).
8. LLM: Gemini initial cloud provider + Ollama local fallback behind interchangeable `LLMProvider`.
9. Price intelligence: Free and authorized data sources only; paid subscriptions strictly disabled without explicit approval.
