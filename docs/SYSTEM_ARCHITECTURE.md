# InsightEd — System Architecture

## 1. Architectural Style & Rationale

InsightEd uses a **Modular Monolith** backend architecture paired with a decoupled **Next.js App Router** frontend, **PostgreSQL 16** primary datastore, **Redis 7** cache/broker, and **Celery** asynchronous workers.

**Why Modular Monolith over premature microservices?**
- Single transactional PostgreSQL boundary guarantees ACID integrity across pricing, checklists, bookings, and recommendation audit trails.
- Zero distributed-tracing/network-serialization tax during Phase 2–8 velocity.
- Strict internal package boundaries (`backend/app/modules/<domain>/`) with typed interfaces and internal domain events allow individual high-load services (e.g., Price Ingestion Worker, Review ML Inference, Compatibility Solver) to be extracted into standalone containers later without rewriting business logic.

---

## 2. C4 System Context Diagram

```mermaid
flowchart TB
    Student["Engineering Student"]
    Senior["Senior / Alumni Contributor"]
    Admin["College Admin / Faculty / Platform Admin"]

    InsightEd["InsightEd Platform (Next.js + FastAPI + PostgreSQL + Celery)"]

    ElectronicsAPIs["Distributor APIs (Digi-Key, Mouser, Element14)"]
    RetailAPIs["Retail & Search Providers (Amazon Creators API, SerpApi, Keepa)"]
    BookAPIs["Textbook APIs (Open Library, Google Books)"]
    LLM["LLM Providers (Gemini / OpenAI / Local Ollama)"]
    Email["Transactional Email / Web Push"]
    CampusStore["Campus Store Feeds (CSV / JSON / REST)"]

    Student -->|"Discovers, compares, verifies, plans"| InsightEd
    Senior -->|"Contributes verified reviews & sells/shares gear"| InsightEd
    Admin -->|"Manages curricula, lab bookings, ID verification"| InsightEd

    InsightEd -->|"Parametric specs, INR stock"| ElectronicsAPIs
    InsightEd -->|"Prices, availability, links"| RetailAPIs
    InsightEd -->|"ISBN & edition metadata"| BookAPIs
    InsightEd -->|"Grounded NLU & explanations"| LLM
    InsightEd -->|"Alerts, OTP, reminders"| Email
    CampusStore -->|"Partner inventory feeds"| InsightEd
```

---

## 3. Container & 13-Service Module Boundary Diagram

```mermaid
flowchart LR
    subgraph Client["Frontend Container"]
        Web["Next.js 15 App Router (React 19 + TS + Tailwind v4)"]
    end

    subgraph API["Backend API Container (Python 3.12 + FastAPI)"]
        GW["REST Gateway (/api/v1) + Auth/RateLimit Middleware"]
        subgraph Core["13 Bounded Domain Modules"]
            S1["S1: Auth & Student Profiles"]
            S2["S2: Academic Curriculum & Mapping"]
            S3["S3: Product Discovery"]
            S4["S4: Seller & Price Intelligence"]
            S5["S5: Review Intelligence"]
            S6["S6: Product Spec Management"]
            S7["S7: Compatibility Checking"]
            S8["S8: Recommendation & Ranking"]
            S9["S9: AI Assistant"]
            S10["S10: Budget Planning"]
            S11["S11: Student Marketplace"]
            S12["S12: Notifications"]
            S13["S13: Analytics & Explainability"]
        end
        EB["Internal Domain Event Bus"]
    end

    subgraph Workers["Async Worker Containers"]
        CW["Celery Workers (Ingestion, ML, Alerts)"]
        CB["Celery Beat (Scheduler)"]
    end

    subgraph Data["Data & Cache Layer"]
        PG[("PostgreSQL 16 (pg_trgm, optional pgvector)")]
        RD[("Redis 7 (Cache, Rate Limit, Broker)")]
        OBJ[("Encrypted Ephemeral Object Store (ID verification)")]
    end

    Web -->|"HTTPS JSON / SSE"| GW
    GW --> Core
    Core --> EB
    EB --> S12
    EB --> S13
    Core --> PG
    Core --> RD
    S1 --> OBJ
    Core -->|"Enqueue jobs"| RD
    RD --> CW
    CB --> RD
    CW --> PG
```

---

## 4. The 13 Logical Backend Services

Each module lives under `backend/app/modules/<name>/` containing strictly `router.py`, `schemas.py`, `service.py`, `repository.py`, `models.py`, and `events.py`. Cross-module writes **must** go through service interfaces or domain events — never raw SQL across another module's private tables.

| Service | Package | Primary Responsibility | Key Dependencies |
|---------|---------|------------------------|------------------|
| **S1** | `auth_profiles` | Registration, Argon2id auth, JWT/refresh rotation, student profile, `.ac.in` email OTP, moderated ephemeral ID verification, RBAC | PostgreSQL, Redis, Email, Object Store |
| **S2** | `academic` | Colleges, branches, semesters, subjects, courses, versioned curriculum JSON/YAML import, mandatory/optional resource mapping, checklist generation, future-semester DAG lookahead | S1 |
| **S3** | `discovery` | Hybrid product search (`pg_trgm` + optional `pgvector`), category browsing, textbook lookup, polymorphic `product_media` (images, datasheets, `.glb`/`.usdz`) | S2, S6, S4 |
| **S4** | `pricing` | `PriceProviderAdapter` registry, variant-safe canonical matching, immutable `price_history`, TAC calculation, Cheapest vs Best Value selection, discounts, campus store feeds, staleness tiers | S6, Celery |
| **S5** | `reviews` | 4-tier compliant review ingestion, source segregation, LightGBM authenticity scoring, SHAP feature drivers, verified student experiences, brand reliability, durability, pros/cons citations | S1, S6, S13, Celery |
| **S6** | `specifications` | Normalized canonical attribute registry, SI unit conversion, datasheets/standards, electrical/mechanical/laptop/software requirement schemas, spec glossary | Provenance ledger |
| **S7** | `compatibility` | Deterministic constraint solver for electrical (V, mA, bus/pin, I2C addr), physical (board width, filament/printer), and software (OS/CPU/RAM/GPU/CUDA) compatibility + accessory injection | S6 |
| **S8** | `recommendations` | Configurable multi-criteria ranking (MCDA), hard budget gating, out-of-stock swaps, affordable alternatives, banded scoring, 9-field explanation objects | S2, S4, S5, S6, S7, S10, S13 |
| **S9** | `ai_assistant` | Provider-agnostic `LLMProvider` (Gemini/OpenAI/Ollama), intent extraction, allowlisted tool calling, grounded RAG, prompt-injection sanitizer, post-generation numeric verifier | S3–S8, S10 |
| **S10** | `budget` | Semester budget caps, category allocation, shopping lists, personalized master list, EMI math, multi-scenario project budget estimator, seller-consolidated kit builder | S2, S4, S7, S11 |
| **S11** | `marketplace` | Verified-student second-hand listings, college-to-college exchange, rentals, peer sharing, lab equipment bookings, group buys, condition rubric checker, subscription box waitlist | S1, S2, S4, S12 |
| **S12** | `notifications` | In-app/email/web-push dispatcher, price-drop alert evaluation, maintenance reminder scheduler, group-buy/booking/verification events, cooldown deduplication | Redis, Celery Beat |
| **S13** | `analytics_explainability` | Recommendation audit snapshots, ML calibration metrics, connector health telemetry, lifespan survival bands, immutable sensitive-action audit logs | All read-only projections |

---

## 5. Key Runtime Sequence Flows

### 5.1 Asynchronous Price Refresh & Alert Flow

```mermaid
sequenceDiagram
    participant Beat as "Celery Beat"
    participant Worker as "Celery Worker"
    participant Adapter as "PriceProviderAdapter"
    participant DB as "PostgreSQL"
    participant Notif as "S12 Notifications"

    Beat->>Worker: Enqueue refresh_variant_prices(batch_ids)
    Worker->>Adapter: Fetch offers (rate-limited, robots-compliant)
    Adapter-->>Worker: NormalizedOffer[] + source_id + observed_at
    Worker->>DB: INSERT source_provenance & price_history (append-only)
    Worker->>DB: UPDATE offers snapshot + staleness metadata
    Worker->>DB: Query active price_alerts for variant_id
    alt Target price met & cooldown expired
        Worker->>Notif: Emit PriceDropDetected event
        Notif->>DB: Persist notification & mark last_triggered_at
        Notif-->>Notif: Dispatch Email / In-App notification
    end
```

### 5.2 Grounded AI Assistant & Compatibility Check Flow

```mermaid
sequenceDiagram
    participant UI as "Next.js /assistant"
    participant S9 as "S9 AI Assistant"
    participant San as "Prompt Sanitizer"
    participant Tools as "Allowlisted Services (S3/S4/S6/S7/S8)"
    participant LLM as "LLMProvider (Gemini/OpenAI/Ollama)"
    participant Ver as "Numeric & Citation Verifier"

    UI->>S9: POST /api/v1/assistant/chat (user query)
    S9->>San: Strip injection markers & enforce length limit
    S9->>LLM: Extract structured intent & tool plan (JSON schema)
    LLM-->>S9: ToolPlan (e.g., search_products, check_compatibility)
    S9->>Tools: Execute read-only parameterized DB calls
    Tools-->>S9: Grounded JSON facts + record IDs + timestamps
    S9->>LLM: Synthesize answer using ONLY provided fact blocks
    LLM-->>S9: Draft response with [ref:id] citations
    S9->>Ver: Verify cited IDs exist & numeric specs/prices match DB
    alt Verification fails
        Ver-->>S9: Fallback to deterministic structured summary
    end
    S9-->>UI: SSE stream (tokens + citation cards + trace metadata)
```

---

## 6. Extensibility Architecture for Module 6 Ecosystem

Module 6 capabilities plug into the platform **without modifying core schemas or ranking pipelines**:

```mermaid
flowchart TB
    Core["Core Platform (S1 Auth, S3 Discovery, S4 Pricing, S6 Specs, S7 Compatibility, S12 Notifications)"]
    EB["Domain Event Bus"]

    Ext1["3D Showroom & AR (#54, #55)"]
    Ext2["Marketplace / Exchange / Sharing (#14, #51, #52, #57)"]
    Ext3["Lab Equipment Booking (#53)"]
    Ext4["Campus Store Feed Adapter (#59)"]
    Ext5["Subscription Box Bundles (#58)"]
    Ext6["Kit Builder & Budget Estimator (#56, #60)"]

    Core -->|"product_media (glb/usdz)"| Ext1
    Core -->|"Polymorphic marketplace_listings + condition rubric"| Ext2
    Core -->|"college_id + RBAC + PostgreSQL exclusion constraint"| Ext3
    Core -->|"PriceProviderAdapter contract"| Ext4
    Core -->|"projects/bundles schema + waitlist"| Ext5
    Core -->|"S7 BOM + S4 TAC optimizer"| Ext6

    Ext2 --> EB
    Ext3 --> EB
    Ext4 --> EB
```

- **Zero Core Rewrite Guarantee**: Adding a new external seller requires only implementing `PriceProviderAdapter`; adding a new AR asset requires only inserting a `product_media` row; adding a new college requires only importing a curriculum JSON payload.

---

## 7. Deployment Topology (Target Production)

- **Edge / Frontend**: Vercel (Next.js App Router, CDN static assets, edge caching for public catalog pages).
- **API & Workers**: Render or Railway Docker containers (separate `web` API service, `celery-worker`, and `celery-beat`).
- **Database**: Managed PostgreSQL 16 (Neon serverless or Render Postgres) with automated daily backups and point-in-time recovery.
- **Cache / Broker**: Upstash Redis (fixed plan recommended for continuous Celery polling to avoid per-command surprises).
- **Secrets & Observability**: Environment variables injected via platform secret stores; structured JSON logs (`structlog`), Sentry error tracking, OpenTelemetry traces, `/health/live` & `/health/ready` probes.
