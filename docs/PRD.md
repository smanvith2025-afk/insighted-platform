# InsightEd — Product Requirements Document (PRD)

**Version**: 1.0 (Phase 0 Baseline)  
**Status**: Complete — Awaiting Approval for Phase 2  
**Primary Currency**: INR (`₹` / ISO 4217 `INR`), extensible multi-currency architecture  

---

## 1. Executive Summary

InsightEd is a greenfield, AI-powered engineering student resource and shopping intelligence platform spanning 6 modules, 50 core characteristics, 10 ecosystem expansion goals, 13 logical backend services, and 18 primary web application pages. This PRD specifies functional requirements, UI/UX expectations, explainability standards, non-functional requirements (NFRs), and explicit resolutions to prompt gaps and contradictions discovered during Phase 0 analysis.

---

## 2. Core User Journeys & Use Cases

| ID | Journey | Actors | Outcome |
|----|---------|--------|---------|
| **UC-01** | Semester Onboarding & Checklist Generation | Student | Selects college, branch, semester, existing gear, and budget → receives mandatory vs optional checklist mapped to real courses |
| **UC-02** | Multi-Criteria Product Comparison | Student | Searches laptops/calculators/tools → compares specs, Total Acquisition Cost (TAC), seller reliability, review credibility, and ranking rationale |
| **UC-03** | Price Tracking & Alerting | Student | Inspects historical price trend + staleness timestamp → sets target INR threshold → gets notified on verified price drop |
| **UC-04** | Review Authenticity Audit | Student | Views source-wise review breakdown on a product (or pastes public review text) → sees `likely_genuine` / `suspicious` / `insufficient_evidence` + SHAP evidence |
| **UC-05** | Project Kit & Compatibility Check | Student | Enters project goal (e.g., "ESP32 smart irrigation") → gets validated BOM with voltage/current/pin checks + required cables/shifters/PSU |
| **UC-06** | Conversational AI Companion | Student | Asks natural-language question ("Best laptop under ₹60k for SolidWorks + ML?") → grounded response citing DB records, zero invented specs |
| **UC-07** | Affordable Acquisition (Discount / Used / Rental / Group Buy) | Verified Student | Unlocks `.ac.in`-verified discounts, discovers campus used gear or rentals, joins cohort group buy, checks EMI impact |
| **UC-08** | Lab Booking & Ecosystem Exchange | Student, Lab Admin | Books college lab equipment slot; exchanges gear college-to-college; inspects AR/3D model when available |
| **UC-09** | Curriculum Governance | College Admin / Faculty | Imports versioned JSON/YAML curriculum mapping subjects → labs → required resources |

---

## 3. Functional Requirements Overview (60 Features)

> Full 8-field specification per feature (Description, User Value, Dependencies, Required Data, Backend Responsibility, Frontend Responsibility, Acceptance Criteria, Testing Approach) lives in [FEATURE_TRACEABILITY.md](./FEATURE_TRACEABILITY.md).

### Module 1 — Smart Student Resource Finder (#1–#10)
- **#1** AI-powered engineering resource finder (hybrid semantic + structured filter search).
- **#2** Course-wise equipment recommendations mapped to syllabus/lab experiments.
- **#3** Branch-specific resource suggestions (CSE, ISE, ECE, EEE, Mechanical, Civil, Chemical, AI/ML, extensible custom branches).
- **#4** Budget-based product recommendations honoring hard INR caps and TAC.
- **#5** Semester-wise equipment checklist with **Mandatory / Recommended / Optional** tags and existing-gear deduplication.
- **#6** Subject-wise textbook finder (edition, ISBN-13, Indian low-price edition/library/Open Library lookup).
- **#7** Laptop and PC recommendations (GPU VRAM, RAM upgradability, CPU, thermals, battery, software fit).
- **#8** Scientific calculator finder (exam-approved flags, matrix/complex/stats capabilities).
- **#9** Engineering tool finder (drafting, multimeter, calipers, crimpers, hand tools).
- **#10** AI student shopping assistant (context-aware chat grounded in DB).

### Module 2 — Budget and Affordability (#11–#20)
- **#11** Student discount finder (curated OEM/software/education programs).
- **#12** College ID-based discounts (gated by in-house `.ac.in`/`.edu.in` OTP or moderated ID check).
- **#13** Cheapest price comparison across verified sellers (displaying **Cheapest Seller** and **Best Overall Value** separately).
- **#14** Second-hand equipment marketplace (verified campus peers, condition grade, pickup checklist).
- **#15** Rental equipment finder (daily/weekly/semester rates, deposit, availability).
- **#16** EMI calculator for students (principal, down payment, tenure, interest, processing fee, total cost of ownership vs upfront).
- **#17** Budget-based shopping planner (allocate semester budget across categories, track owned vs planned vs purchased).
- **#18** Group purchasing for students (cohort bulk-buy pledges with min-quantity tier tracking).
- **#19** Affordable alternative suggestions (spec-equivalent lower-cost swaps when over budget).
- **#20** Price drop notifications (target threshold rules evaluated asynchronously with cooldown deduplication).

**Mandatory Price Intelligence Contract**: Every product offer tracks `current_price`, `mrp`, `discount_pct`, `seller_name`, `seller_url`, `shipping_charge`, `other_charges`, `availability`, `student_discount`, `used_price_range`, `rental_price_range`, `price_history`, `last_verified_at`, and `source_provenance`. TAC = `current_price + shipping_charge + other_charges - verified_discount`.

### Module 3 — Trust and Product Verification (#21–#30)
- **#21** Detect fake or paid reviews using multi-signal NLP + LightGBM classifier (`likely_genuine`, `suspicious`, `insufficient_evidence`).
- **#22** Genuine student reviews (first-party verified student submissions).
- **#23** Senior student recommendations (upper-semester/alumni endorsements tagged with branch/year).
- **#24** Product quality verification (composite evidence score separating specs, standards, and field reports).
- **#25** Brand reliability ratings (category-scoped reliability backed by documented failure/ownership reports).
- **#26** Pros and cons summary (aspect-clustered extractive synthesis citing source review IDs).
- **#27** Long-term usage feedback (3/6/12/24-month ownership checkpoints).
- **#28** Compare specifications (side-by-side normalized attribute matrix with delta highlighting).
- **#29** Product durability ratings (survival/failure-mode indicators with sample-size disclosure).
- **#30** Verified student experiences (distinguished explicitly from general customer, expert, manufacturer, and marketplace reviews).

### Module 4 — Engineering Equipment and Resources (#31–#40)
- **#31** Arduino and ESP32 kit recommendations (board variant, USB chip, pinout, included sensors).
- **#32** Sensor and component finder (parametric filter by voltage, interface, range, accuracy).
- **#33** Robotics kit recommendations (chassis, motor drivers, stall current, battery chemistry).
- **#34** IoT project component finder (Wi-Fi/BLE/LoRa/MQTT power and range profiles).
- **#35** Breadboard and circuit accessories finder (gauge, tie-points, dupont wires, logic analyzers).
- **#36** Soldering equipment recommendations (wattage, temp control, ESD safety, fume extraction).
- **#37** Mechanical workshop tool finder (vernier calipers, micrometers, wrenches, tap/die sets).
- **#38** Lab coat and safety equipment finder (fabric GSM, chemical resistance, safety glasses EN/ANSI/IS specs).
- **#39** 3D printing material finder (PLA/PETG/ABS/TPU temp, enclosure requirement, moisture notes).
- **#40** Project-specific component recommendations backed by deterministic compatibility graph.

### Module 5 — AI-Powered Assistance (#41–#50)
- **#41** AI assistant for engineering purchases (NLU + tool-calling over backend services).
- **#42** Explain technical specifications simply (e.g., "What does 6GB VRAM vs 8GB mean for SolidWorks/PyTorch?").
- **#43** Software compatibility checker (OS, CPU, RAM, GPU/CUDA, disk vs tool requirements).
- **#44** Component compatibility checker (voltage levels, current budget, bus/pin conflicts, missing accessories).
- **#45** Project material requirement generator (editable, priced BOM with compatibility validation).
- **#46** Predict equipment lifespan (data-driven range with explicit confidence band & assumptions).
- **#47** Suggest alternatives for unavailable products (in-stock, compatibility-equivalent swaps).
- **#48** Personalized semester shopping list (dynamic merge of curriculum requirements minus owned items).
- **#49** Equipment maintenance reminders (calibration, soldering tip care, filament drying, battery storage).
- **#50** Future academic requirement predictor (curriculum DAG lookahead across upcoming 1–4 semesters to avoid premature upgrades).

### Module 6 — Innovative Student Ecosystem (#51–#60)
- **#51** College-to-college equipment exchange.
- **#52** Student equipment sharing platform (peer lending windows + return checklist).
- **#53** Lab equipment booking system (slot calendar, faculty approval, quota limits).
- **#54** Virtual engineering equipment showroom (3D viewer extension via `product_media`).
- **#55** AR visualization of engineering tools (GLB/USDZ + WebXR/`<model-viewer>` hook).
- **#56** Project budget estimator (multi-scenario BOM costing: New / Mixed-Used / Rental).
- **#57** Used equipment condition checker (structured rubric + photo evidence + grading).
- **#58** Engineering resource subscription boxes (recurring semester kit bundle catalog).
- **#59** Campus store integration (partner inventory feed adapter for college book/hardware stores).
- **#60** One-click engineering project kit builder (bundle BOM into seller-optimized shopping list).

---

## 4. Explainability & Transparency Requirements

### 4.1 Mandatory Recommendation Explanation Fields (All 9)
Every recommendation returned by the API and rendered in the UI **must** expose:
1. Why it was selected (weighted drivers matched to student context).
2. Why alternatives were ranked lower (explicit delta comparison).
3. Specification comparison (normalized key attributes).
4. Budget fit (INR gap vs hard cap & TAC breakdown).
5. Evidence sources (counts and links by source type).
6. Review analysis (credibility distribution & pros/cons).
7. Compatibility status (`compatible`, `compatible_with_accessories`, `incompatible`, `insufficient_spec_data`).
8. Confidence and uncertainty (banded label + explicit data gaps, avoiding false decimal precision).
9. Price verification timestamp (and staleness tier badge).

### 4.2 Mandatory Review & Evidence Transparency Fields (All 11)
1. Total reviews analyzed.
2. Total distinct sources examined.
3. Source-wise review distribution (`verified_student`, `general_customer`, `expert`, `manufacturer`, `marketplace`).
4. Count/share classified `likely_genuine`.
5. Count/share classified `suspicious`.
6. Count/share classified `insufficient_evidence`.
7. Specification comparisons.
8. Price history series (with observation source markers).
9. Ranking criteria & active weights.
10. Model confidence (calibrated probability band + model version).
11. Known data limitations / disclaimers (e.g., "Predictions indicate statistical risk signals, not proof of fake intent").

---

## 5. UX, Design Direction & 18 Application Pages

**Design System Direction**:
- **Dark-first minimalist engineering aesthetic**: Deep charcoal/slate canvas (not pure `#000000`), high-contrast neutral typography (`Inter` / `Geist` + `JetBrains Mono` for specs, prices, pins, timestamps), restrained single accent color (e.g., crisp cyan/teal or amber strictly for semantic status), minimal borders (`1px` subtle dividers), zero heavy neon glows or decorative gradients.
- **Accessibility**: WCAG 2.1 AA contrast, full keyboard navigation, visible focus rings, screen-reader labels on charts & staleness badges.
- **Responsive**: Desktop-first dense engineering comparison tables gracefully collapsing to stacked cards on mobile.

| # | Route | Page Name | Core Function |
|---|-------|-----------|---------------|
| 1 | `/` | Landing Page | Clear value prop, module walkthrough, transparency ethos, CTA to onboarding |
| 2 | `/onboarding` | Student Onboarding | Multi-step wizard: college, branch, semester, owned gear, budget, interests |
| 3 | `/dashboard` | Student Dashboard | Semester readiness score, mandatory gaps, active alerts, upcoming maintenance, quick AI bar |
| 4 | `/finder` | Smart Resource Finder | Hybrid search + academic context filters + mandatory/optional tabs |
| 5 | `/discover` | Product Discovery | Category browse, parametric filters, staleness badges, source provenance chips |
| 6 | `/compare` | Product Comparison | Side-by-side matrix (2–4 variants), TAC vs cheapest vs best value, compatibility diff |
| 7 | `/products/[slug]/pricing` | Price History | Interactive INR time-series by seller/variant, TAC breakdown, EMI calc, drop alert form |
| 8 | `/products/[slug]/reviews` | Review Intelligence Dashboard | Authenticity distribution, source tabs, SHAP feature drivers, user-paste review audit |
| 9 | `/components` | Engineering Component Explorer | Parametric filter (voltage/current/bus/pin), datasheets, compatibility check sandbox |
| 10 | `/projects/kit-builder` | Project Kit Builder | Natural-language or template BOM generator, live constraint validator, 1-click list |
| 11 | `/assistant` | AI Assistant | Grounded chat with inline DB citation cards, spec explainer, software compatibility tool |
| 12 | `/budget` | Budget Planner | Semester cap allocation, owned vs planned vs spent, EMI planner, affordable swaps |
| 13 | `/marketplace` | Marketplace | Verified-student second-hand listings, condition rubric, college-to-college exchange, group buys |
| 14 | `/rentals` | Equipment Rental & Booking | Peer/vendor rentals + college lab equipment slot booking calendar |
| 15 | `/checklist` | Personalized Semester Checklist | Course-by-course mandatory/recommended/optional checklist synced with budget |
| 16 | `/notifications` | Notifications | Price drops, maintenance reminders, booking status, group-buy milestones |
| 17 | `/profile` | User Profile & Preferences | Academic profile, `.ac.in` / ID verification status, ranking weights, privacy/DPDP controls |
| 18 | `/admin` | Admin & Analytics Dashboard | Curriculum import/review, ID verification queue, API connector health, ML calibration drift, audit log |

*(Every visible button, tab, filter, and modal must bind to a working backend contract — zero dead UI controls.)*

---

## 6. Non-Functional Requirements (NFRs)

| Dimension | Requirement / Target |
|-----------|----------------------|
| **API Performance** | p95 ≤ 300ms for cached catalog/comparison reads; p95 ≤ 800ms for compatibility graph checks; streaming TTFB ≤ 1.5s for AI assistant |
| **Async Resilience** | All external API fetches, price refreshes, alert checks, and batch ML scoring execute in Celery workers with retries + exponential backoff |
| **Reliability & Availability** | Target 99.5% uptime for core platform in production; graceful degradation if any external API or LLM provider is down |
| **Data Integrity** | 100% of prices linked to immutable `price_history` row + `source_provenance`; zero mixing of product variants |
| **Security & Privacy** | OWASP Top 10 protections, Argon2id, JWT rotation, Redis rate limits, India DPDP Act 2023 compliance (consent, erasure, ephemeral ID images) |
| **Accessibility & Perf** | Lighthouse Performance ≥ 90, Accessibility ≥ 95, WCAG 2.1 AA |
| **Localization** | `INR` default with Indian number formatting (`₹1,24,999`), Asia/Kolkata display timezone (UTC stored in DB); extensible ISO 4217 multi-currency |
| **Maintainability** | Strict typing (TypeScript strict + Python type hints / mypy), modular monolith boundaries, ≥ 80% test coverage on core domain logic |

---

## 7. Identified Gaps, Contradictions & Design Resolutions (Phase 0 Audit)

| # | Issue Identified in Prompt | Classification | Resolution Adopted |
|---|----------------------------|----------------|--------------------|
| 1 | Prompt demands live prices & reviews across major retailers while prohibiting CAPTCHA/anti-bot bypass & unauthorized scraping. Official Amazon Creators API omits review text; Flipkart closed direct new sign-ups; Indian maker stores (Robu.in/Evelta/ElectronicsComp) lack public APIs and sit behind WAFs. | **Contradiction / External Constraint** | Adopted provider-independent adapter layer + official electronics APIs (Digi-Key/Mouser/Element14) + optional paid aggregators (SerpApi/Keepa) + **4-Tier Compliant Review Architecture** (native verified student reviews first, user-pasted review audit, offline academic ML training datasets only, optional licensed connector disabled by default). Missing live data is always labeled explicitly. |
| 2 | Student/college-ID discount verification must be affordable for development, yet enterprise providers (SheerID ~\$50k–\$100k+/yr; UNiDAYS closed B2B) are financially infeasible at MVP scale. | **Contradiction / Cost** | Two-tier in-house verification: (1) Automated `.ac.in`/`.edu.in` institutional email OTP via open university domain lists, (2) Moderated encrypted ephemeral ID card upload (image purged after review). |
| 3 | Configurable university/college curricula requested with no specified sourcing or governance workflow. | **Missing Requirement** | Seed AICTE model curriculum structure as versioned JSON/YAML templates + Admin/Faculty/Verified-CR import & approval workflow with explicit `curriculum_version`. |
| 4 | Second-hand marketplace, rentals, group buying, and exchange specified without payment, escrow, KYC, or dispute policy. | **Missing Requirement / Legal Risk** | Phase 8 MVP provides **verified-student discovery, messaging, condition rubrics, and campus-pickup safety checklists** with **no custodial payments or escrow liability**. Regulated UPI/Razorpay escrow deferred to v2 with legal counsel. |
| 5 | AR visualization & virtual showroom mandated without specifying 3D asset sourcing pipeline. | **Missing Requirement** | Core schema includes polymorphic `product_media` (`image`, `datasheet`, `glb`, `usdz`) ready for WebXR / `<model-viewer>` integration in Phase 8 without schema rewrites. |
| 6 | Handling Indian students' ID cards, college emails, and budgets triggers India's **DPDP Act 2023** obligations not mentioned in prompt. | **Missing Regulatory Requirement** | Incorporated explicit consent ledger, purpose limitation, right-to-erasure API, encrypted ephemeral ID storage, and audit trail in [SECURITY_DESIGN.md](./SECURITY_DESIGN.md). |
| 7 | Local workstation has Python 3.14 and lacks Docker; scientific ML wheels (PyTorch, SHAP, LightGBM) frequently lag on Python 3.14. | **Environment Constraint** | Pin backend runtime to **Python 3.12** via Docker Compose (primary) or pyenv/venv (fallback); document Docker Desktop installation as Phase 2 prerequisite. |
