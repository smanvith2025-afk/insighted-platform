# InsightEd — Complete Feature Traceability Matrix

Covers **all 50 core characteristics (#1–#50)** across Modules 1–5 and **all 10 mandatory ecosystem capabilities (#51–#60)** in Module 6.  
Every single feature maps to one of the **13 logical backend services**, a **target implementation phase (3–10)**, and defines all 8 required specification fields.

**Status Key**: `Planned` (Phase 0/1 spec complete; zero code implemented yet) | `Checkpoint A Ready` (S1 identity/verification) | `Phase 3 Complete` (S1 + S2 implemented, integration-tested & verified in Checkpoint C; Phase 4+ integrations pending).  
**Phase 3 Checkpoint C Update**: Full 15-step S1+S2 student journey, checklist evolution & persistence, cross-college/horizontal/vertical security regression suite, R-19 fail-closed production rate-limiting safeguards, and disposable DB migration round-trip (`51 -> 49 -> 46 -> 0 -> 51`) verified on `feat/phase-3-identity-academic` (Migration `20261224_0003`, **51 tables**). Features `#2`, `#3`, `#5` updated to `Phase 3 Complete` (S2 scope complete; S8/S10 enhancements remain in Phases 4/7).  
**Service Key**: S1 Auth & Profiles | S2 Academic Curriculum | S3 Product Discovery | S4 Seller & Price Intel | S5 Review Intel | S6 Product Specs | S7 Compatibility | S8 Recommendation & Ranking | S9 AI Assistant | S10 Budget Planning | S11 Student Marketplace | S12 Notifications | S13 Analytics & Explainability.

---

## 1. Master Summary Table (#1–#60)

| ID | Feature | Module | Primary Service | Secondary Services | Target Phase | Status |
|----|---------|--------|-----------------|--------------------|--------------|--------|
| 1 | AI-powered engineering resource finder | M1 | S3 | S8, S9 | Phase 7 | Planned |
| 2 | Course-wise equipment recommendations | M1 | S2 | S8 | Phase 3 | Phase 3 Complete |
| 3 | Branch-specific resource suggestions | M1 | S2 | S3 | Phase 3 | Phase 3 Complete |
| 4 | Budget-based product recommendations | M1 | S8 | S10, S4 | Phase 7 | Planned |
| 5 | Semester-wise equipment checklist | M1 | S2 | S10 | Phase 3 | Phase 3 Complete |
| 6 | Subject-wise textbook finder | M1 | S3 | S2, S4 | Phase 4 | Planned |
| 7 | Laptop and PC recommendations | M1 | S8 | S6, S7 | Phase 7 | Planned |
| 8 | Scientific calculator finder | M1 | S3 | S6, S2 | Phase 4 | Planned |
| 9 | Engineering tool finder | M1 | S3 | S6 | Phase 4 | Planned |
| 10 | AI student shopping assistant | M1 | S9 | S8, S7, S4 | Phase 7 | Planned |
| 11 | Student discount finder | M2 | S4 | S10 | Phase 8 | Planned |
| 12 | College ID-based discounts | M2 | S1 | S4 | Phase 8 | Planned |
| 13 | Cheapest price comparison | M2 | S4 | S3 | Phase 4 | Planned |
| 14 | Second-hand equipment marketplace | M2 | S11 | S1, S4 | Phase 8 | Planned |
| 15 | Rental equipment finder | M2 | S11 | S4 | Phase 8 | Planned |
| 16 | EMI calculator for students | M2 | S10 | S4 | Phase 4 | Planned |
| 17 | Budget-based shopping planner | M2 | S10 | S2 | Phase 4 | Planned |
| 18 | Group purchasing for students | M2 | S11 | S12 | Phase 8 | Planned |
| 19 | Affordable alternative suggestions | M2 | S8 | S6, S7, S4 | Phase 7 | Planned |
| 20 | Price drop notifications | M2 | S12 | S4 | Phase 4 | Planned |
| 21 | Detect fake or paid reviews | M3 | S5 | S13 | Phase 5 | Planned |
| 22 | Genuine student reviews | M3 | S5 | S1 | Phase 5 | Planned |
| 23 | Senior student recommendations | M3 | S5 | S1, S2 | Phase 5 | Planned |
| 24 | Product quality verification | M3 | S5 | S6, S13 | Phase 5 | Planned |
| 25 | Brand reliability ratings | M3 | S5 | S13 | Phase 5 | Planned |
| 26 | Pros and cons summary | M3 | S5 | S9 | Phase 5 | Planned |
| 27 | Long-term usage feedback | M3 | S5 | S12 | Phase 5 | Planned |
| 28 | Compare specifications | M3 | S6 | S13 | Phase 4 | Planned |
| 29 | Product durability ratings | M3 | S5 | S13 | Phase 5 | Planned |
| 30 | Verified student experiences | M3 | S5 | S1 | Phase 5 | Planned |
| 31 | Arduino and ESP32 kit recommendations | M4 | S6 | S7, S3 | Phase 6 | Planned |
| 32 | Sensor and component finder | M4 | S6 | S3 | Phase 6 | Planned |
| 33 | Robotics kit recommendations | M4 | S6 | S7 | Phase 6 | Planned |
| 34 | IoT project component finder | M4 | S6 | S7 | Phase 6 | Planned |
| 35 | Breadboard and circuit accessories finder | M4 | S6 | S7 | Phase 6 | Planned |
| 36 | Soldering equipment recommendations | M4 | S6 | S3 | Phase 6 | Planned |
| 37 | Mechanical workshop tool finder | M4 | S6 | S3 | Phase 6 | Planned |
| 38 | Lab coat and safety equipment finder | M4 | S6 | S2 | Phase 6 | Planned |
| 39 | 3D printing material finder | M4 | S6 | S7 | Phase 6 | Planned |
| 40 | Project-specific component recommendations | M4 | S7 | S6, S8 | Phase 6 | Planned |
| 41 | AI assistant for engineering purchases | M5 | S9 | S8, S7, S4 | Phase 7 | Planned |
| 42 | Explain technical specifications simply | M5 | S9 | S6 | Phase 7 | Planned |
| 43 | Software compatibility checker | M5 | S7 | S6 | Phase 6 | Planned |
| 44 | Component compatibility checker | M5 | S7 | S6 | Phase 6 | Planned |
| 45 | Project material requirement generator | M5 | S9 | S7, S6 | Phase 7 | Planned |
| 46 | Predict equipment lifespan | M5 | S13 | S5, S6 | Phase 7 | Planned |
| 47 | Suggest alternatives for unavailable products | M5 | S8 | S4, S7 | Phase 7 | Planned |
| 48 | Personalized semester shopping list | M5 | S10 | S2, S8 | Phase 7 | Planned |
| 49 | Equipment maintenance reminders | M5 | S12 | S6 | Phase 7 | Planned |
| 50 | Future academic requirement predictor | M5 | S2 | S8, S13 | Phase 7 | Planned |
| 51 | College-to-college equipment exchange | M6 | S11 | S1 | Phase 8 | Planned |
| 52 | Student equipment sharing platform | M6 | S11 | S1, S12 | Phase 8 | Planned |
| 53 | Lab equipment booking system | M6 | S11 | S2, S12 | Phase 8 | Planned |
| 54 | Virtual engineering equipment showroom | M6 | S3 | S6 | Phase 8 | Planned |
| 55 | AR visualization of engineering tools | M6 | S3 | S6 | Phase 8 | Planned |
| 56 | Project budget estimator | M6 | S10 | S7, S4, S11 | Phase 8 | Planned |
| 57 | Used equipment condition checker | M6 | S11 | S6, S9 | Phase 8 | Planned |
| 58 | Engineering resource subscription boxes | M6 | S11 | S2, S10 | Phase 8 | Planned |
| 59 | Campus store integration | M6 | S4 | S11, S3 | Phase 8 | Planned |
| 60 | One-click engineering project kit builder | M6 | S10 | S7, S4, S11 | Phase 8 | Planned |

---

## 2. Detailed Feature Specifications (All 8 Required Fields)

### Module 1 — Smart Student Resource Finder (#1–#10)

#### #1 AI-powered engineering resource finder (S3 | Phase 7)
- **Description**: Unified search accepting natural language or structured filters across products, kits, tools, and textbooks, anchored to student academic context.
- **User Value**: Eliminates keyword guessing and irrelevant generic e-commerce results.
- **Dependencies**: #2, #3, #13, S6 specs, S9 intent parser, `pg_trgm` / optional `pgvector`.
- **Required Data**: Normalized products, variants, specs, curriculum resource links, student profile context.
- **Backend Responsibility**: Parse query intent into structured constraints + hybrid lexical/vector retrieval + invoke S8 ranker.
- **Frontend Responsibility**: `/finder` unified search bar with parsed-filter chips, sort toggles, and context-aware result cards.
- **Acceptance Criteria**: Natural-language query ("cheap Arduino kit for ECE sem 3") extracts branch/sem/category/budget filters and returns ≥ 1 relevant ranked item with rationale or honest empty state.
- **Testing Approach**: Query-parsing unit tests (30+ golden queries), hybrid search integration tests, Playwright flow.

#### #2 Course-wise equipment recommendations (S2 | Phase 3)
- **Description**: Maps university courses and labs to required/recommended/optional equipment resources with written academic justification.
- **User Value**: Students know *exactly* what each course requires before classes start.
- **Dependencies**: Curriculum schema (`colleges`, `branches`, `semesters`, `subjects`, `courses`, `academic_resources`).
- **Required Data**: Versioned syllabus/lab resource mappings per college/curriculum template.
- **Backend Responsibility**: `GET /api/v1/academic/courses/{id}/resources` with mandatory/optional grouping and justification strings.
- **Frontend Responsibility**: Course resource accordion/cards inside `/checklist` and `/finder` displaying mandatory badge + rationale.
- **Acceptance Criteria**: Every mapped resource includes `requirement_level`, `academic_rationale`, and `curriculum_version`.
- **Testing Approach**: Pytest integration tests on multi-college curriculum seeding; UI badge rendering tests.

#### #3 Branch-specific resource suggestions (S2 | Phase 3)
- **Description**: Curated equipment profiles for CSE, ISE, ECE, EEE, Mechanical, Civil, Chemical, AI/ML, and configurable custom branches.
- **User Value**: Prevents irrelevant cross-branch clutter (e.g., drafting sets for AI/ML unless syllabus requires).
- **Dependencies**: `branches` seed catalog + onboarding profile.
- **Required Data**: Branch taxonomy, core resource tags, default semester mappings.
- **Backend Responsibility**: Filter and boost discovery/academic endpoints by `branch_id`; support admin-added custom branches.
- **Frontend Responsibility**: Branch selector in `/onboarding`, `/profile`, and quick switcher in `/finder`.
- **Acceptance Criteria**: Switching branch updates resource suggestions and dashboard checklist without stale cached cross-branch items.
- **Testing Approach**: API matrix test across all 8 default branches + 1 custom branch.

#### #4 Budget-based product recommendations (S8 | Phase 7)
- **Description**: Filters and ranks candidate variants strictly against the student's INR budget cap using Total Acquisition Cost (TAC), flagging near-budget stretch options separately.
- **User Value**: Keeps recommendations financially realistic for students.
- **Dependencies**: S4 TAC computation, S10 budget profile, S8 MCDA ranker.
- **Required Data**: Verified seller offers (price + shipping + fees - student discount), user budget cap.
- **Backend Responsibility**: Hard-filter primary results by `tac <= budget_cap`; place ≤ 10% over-cap items in separate `stretch_options` group.
- **Frontend Responsibility**: Budget slider/input in `/finder`, clear "Within Budget" vs "Stretch (+₹X)" tags.
- **Acceptance Criteria**: Zero primary recommendations exceed the user's configured INR cap when TAC is known; unknown shipping is explicitly flagged.
- **Testing Approach**: Boundary-value unit tests (exact cap, cap ± ₹1, missing shipping).

#### #5 Semester-wise equipment checklist (S2 | Phase 3)
- **Description**: Actionable checklist grouped by semester and subject, tracking `owned`, `needed`, `planned`, `rented`, `purchased`, and `skipped` states.
- **User Value**: Prevents duplicate purchases of gear already owned and avoids last-minute lab shortages.
- **Dependencies**: #2, #3, student profile `existing_equipment`.
- **Required Data**: Academic resource mappings + student checklist item state table.
- **Backend Responsibility**: Generate/sync checklist idempotently on onboarding or semester change; compute readiness %.
- **Frontend Responsibility**: `/checklist` interactive progress view, status toggles, mandatory filter, export/print view.
- **Acceptance Criteria**: Marking an item owned immediately reduces remaining estimated spend and updates dashboard readiness %.
- **Testing Approach**: State-transition integration tests + Playwright checklist persistence test.

#### #6 Subject-wise textbook finder (S3 | Phase 4)
- **Description**: Finds prescribed/reference textbooks per subject with ISBN-13, edition, Indian edition flags, retail offers, and Open Library metadata links.
- **User Value**: Prevents buying outdated or overpriced international editions.
- **Dependencies**: Open Library API / Google Books API adapters (with ToS-compliant attribution), S2 subject mapping.
- **Required Data**: ISBN-13, edition, publisher, subject-book links, seller offers.
- **Backend Responsibility**: Ingest metadata via book adapters; normalize editions; never merge international & Indian edition prices.
- **Frontend Responsibility**: Textbook tab in `/finder` and `/checklist` showing edition warnings, ISBN, retail/used/library links.
- **Acceptance Criteria**: Distinct ISBNs/editions never share price history; missing external cover/metadata degrades gracefully.
- **Testing Approach**: Adapter mock tests (Open Library 200/429), variant-isolation unit tests.

#### #7 Laptop and PC recommendations (S8 | Phase 7)
- **Description**: Specialized hardware ranker evaluating CPU, RAM capacity + upgradability, GPU VRAM/TGP, storage, display, battery, weight, and thermal evidence against branch software needs.
- **User Value**: Guides the single largest purchase most engineering students make.
- **Dependencies**: S6 laptop spec schema, S7 software compatibility rules (#43), S4 pricing, S5 reviews.
- **Required Data**: Normalized laptop variants, software system requirement profiles, verified prices, review evidence.
- **Backend Responsibility**: Score laptops using laptop-preset MCDA weights + hard software compatibility gating + 9-field explanation output.
- **Frontend Responsibility**: Laptop advisor mode in `/finder` and `/compare` with software-target multi-select (e.g., MATLAB, SolidWorks, PyTorch, Docker).
- **Acceptance Criteria**: Integrated-GPU laptops are flagged incompatible/limited for CUDA-mandatory profiles; soldered RAM limits clearly shown.
- **Testing Approach**: Benchmark fixture tests across 4 branch personas (CSE, AI/ML, Mechanical CAD, Budget Freshman).

#### #8 Scientific calculator finder (S3 | Phase 4)
- **Description**: Filterable finder for scientific/programmable calculators highlighting exam-allowed status (non-programmable vs programmable), matrix/complex/equation solvers, and display types.
- **User Value**: Prevents students from buying calculators banned in university exams.
- **Dependencies**: S6 calculator spec schema, S2 college exam policy flags.
- **Required Data**: Model number, exam-permission flags, functions, battery/solar, INR offers.
- **Backend Responsibility**: Parametric filter endpoints supporting `exam_allowed` boolean gated by college policy where configured.
- **Frontend Responsibility**: Calculator preset inside `/finder` with prominent "Exam Policy Check" disclaimer badge.
- **Acceptance Criteria**: Displays clear note when college-specific exam rules are not verified; distinguishes non-programmable vs programmable models.
- **Testing Approach**: Filter API tests + spec disclaimer rendering check.

#### #9 Engineering tool finder (S3 | Phase 4)
- **Description**: Discovery for drafting tools, multimeters, breadboard pliers, vernier calipers, crimpers, and electronics bench gear.
- **User Value**: Structured parameter search (range, accuracy, safety CAT rating) rather than vague retail titles.
- **Dependencies**: S6 normalized tool specs, S4 offers.
- **Required Data**: Tool category specs, safety ratings (e.g., CAT II/III), seller offers.
- **Backend Responsibility**: Category-aware attribute filtering + spec validation.
- **Frontend Responsibility**: Dynamic category facet sidebar in `/discover` & `/finder`.
- **Acceptance Criteria**: Multimeter search supports filtering by True-RMS and CAT rating; missing spec fields display "Not verified" rather than blank/assumed.
- **Testing Approach**: Facet query tests + missing-spec UI rendering test.

#### #10 AI student shopping assistant (S9 | Phase 7)
- **Description**: Conversational interface connected to InsightEd's search, pricing, review, and compatibility tools via strict allowlisted tool calling.
- **User Value**: Natural, fast synthesis of complex multi-factor purchase decisions.
- **Dependencies**: #1, #41, #42, #43, #44, `LLMProvider` abstraction.
- **Required Data**: Student academic context, conversation history, live DB tool outputs.
- **Backend Responsibility**: Orchestrate intent → allowlisted DB tools → grounded prompt → post-generation numeric/spec verification → streaming SSE response.
- **Frontend Responsibility**: `/assistant` chat workspace with inline clickable product/citation cards, tool-trace drawer, and quick prompt chips.
- **Acceptance Criteria**: Every quoted price or spec traces to a cited DB ID; assistant refuses to invent prices for unlisted items.
- **Testing Approach**: Grounding verifier tests, prompt-injection adversarial tests, SSE streaming E2E test.

---

### Module 2 — Budget and Affordability (#11–#20)

#### #11 Student discount finder (S4 | Phase 8)
- **Description**: Curated registry of verified educational discounts across hardware OEMs, cloud credits, CAD/dev software, and electronics suppliers.
- **User Value**: Uncovers hundreds to thousands of INR in legitimate free/discounted student perks.
- **Dependencies**: `discounts` table, admin curation workflow, outbound link verification.
- **Required Data**: Brand, eligible regions (`IN`), verification method, discount value/terms, expiry, official URL, last-verified timestamp.
- **Backend Responsibility**: CRUD + active-expiry filtering + scheduled link-health check.
- **Frontend Responsibility**: Discounts hub tab inside `/budget` and inline badge on qualifying product pages.
- **Acceptance Criteria**: Expired discounts automatically hide from active list; every entry carries official source URL + last-verified date.
- **Testing Approach**: Expiry-filter unit tests, link-checker mocked task tests.

#### #12 College ID-based discounts (S1 | Phase 8)
- **Description**: Unlocks institutional-ID-restricted discounts and partner promo codes after completing InsightEd's two-tier in-house verification (`.ac.in`/`.edu.in` OTP or moderated ID upload).
- **User Value**: Enables student-exclusive deals without paying SheerID enterprise fees.
- **Dependencies**: S1 verification workflow, `discounts.requires_college_verification`, DPDP ephemeral image deletion.
- **Required Data**: User verification status (`unverified|email_verified|id_verified|expired`), college domain registry.
- **Backend Responsibility**: Enforce RBAC gate (`verified_student`), issue/hash OTP, purge ID image immediately after admin decision.
- **Frontend Responsibility**: Verification card in `/profile` + gated unlock button on restricted discounts.
- **Acceptance Criteria**: Unverified users receive `403 Forbidden` when requesting restricted coupon payloads; uploaded ID images are purged from encrypted storage immediately post-decision (automated 7-day sweep backup) leaving zero raw ID bytes — only status, salted hash, college ID, and expiry.
- **Testing Approach**: RBAC bypass security tests, storage purge integration test.

#### #13 Cheapest price comparison (S4 | Phase 4)
- **Description**: Variant-isolated multi-seller comparison computing Total Acquisition Cost (TAC) and separately surfacing **Cheapest Seller** vs **Best Overall Value**.
- **User Value**: Prevents hidden shipping charges or unreliable third-party sellers from tricking students.
- **Dependencies**: `product_variants`, `sellers`, `offers`, `price_history`, `source_provenance`.
- **Required Data**: Amount, currency, MRP, shipping, other charges, seller reliability, availability, observation timestamp.
- **Backend Responsibility**: Normalize variant offers, compute TAC, select `cheapest_offer_id` (lowest TAC in-stock) and `best_value_offer_id` (TAC + seller reliability + shipping speed + return policy).
- **Frontend Responsibility**: Comparison offer table in `/compare` and `/products/[slug]/pricing` clearly separating Cheapest vs Best Value cards + staleness badge.
- **Acceptance Criteria**: Different variants (e.g., 8GB vs 16GB RAM) never appear in the same comparison row; distinct `price_state` values (`live`, `cached` sub-tiered `recent_24h`/`aging_7d`/`stale_gt_7d`, `community_verified`, `unavailable`) are strictly enforced — cached or community-verified prices are never labeled `live`; Cheapest Seller and Best Overall Value cards always render separately.
- **Testing Approach**: Variant-separation tests, TAC formula unit tests, staleness-tier UI tests.

#### #14 Second-hand equipment marketplace (S11 | Phase 8)
- **Description**: Verified-student peer-to-peer listings for used calculators, textbooks, kits, and tools within campus/college clusters (no custodial escrow in v1).
- **User Value**: Recovers 40–70% of equipment costs sustainably within trusted campus networks.
- **Dependencies**: S1 verification, #57 condition checker, messaging endpoint.
- **Required Data**: Listing, variant/category link, condition grade, asking price, campus location, meetup checklist status.
- **Backend Responsibility**: CRUD listings, moderation queue, report/flag API, campus filter, buyer-seller inquiry threads.
- **Frontend Responsibility**: `/marketplace` browse/filter grid, create-listing wizard with condition rubric, safety meetup checklist modal.
- **Acceptance Criteria**: Only verified students can publish/message; listings display clear "No platform escrow — verify in person on campus" notice.
- **Testing Approach**: Auth/moderation API tests, Playwright listing creation & inquiry flow.

#### #15 Rental equipment finder (S11 | Phase 8)
- **Description**: Discovers peer and authorized partner rentals (daily/weekly/semester rates + refundable deposit) for expensive lab/project gear.
- **User Value**: Avoids buying ₹5,000+ equipment needed for only a 2-week lab or hackathon.
- **Dependencies**: `rentals` table, campus availability calendar.
- **Required Data**: Daily/weekly/semester rate, deposit, owner type (`peer|partner|campus_store`), availability window, condition grade.
- **Backend Responsibility**: Search/filter rental offers by dates & college; calculate total rental cost vs purchase TAC break-even.
- **Frontend Responsibility**: `/rentals` listing cards with "Rent vs Buy Break-Even" helper badge.
- **Acceptance Criteria**: Break-even display accurately computes days/semesters where rental exceeds purchase price.
- **Testing Approach**: Break-even formula unit tests, date-overlap filter tests.

#### #16 EMI calculator for students (S10 | Phase 4)
- **Description**: Transparent installment calculator computing monthly EMI, total interest, processing fee, GST on interest, and total payable vs upfront TAC.
- **User Value**: Reveals the true hidden cost of "No-Cost" and standard student EMIs.
- **Dependencies**: S4 TAC baseline.
- **Required Data**: Principal, down payment, annual interest rate, tenure months, processing fee.
- **Backend Responsibility**: Pure deterministic financial math endpoint `POST /api/v1/budget/emi-calculate` returning amortization schedule.
- **Frontend Responsibility**: Interactive EMI calculator drawer on pricing pages and inside `/budget`.
- **Acceptance Criteria**: Standard reducing-balance formula matches financial benchmark to ₹1 rounding; 0% interest edge case works cleanly without division-by-zero.
- **Testing Approach**: Parameterized Pytest math tests (0%, 12%, 18%, 3/6/12/24 mo).

#### #17 Budget-based shopping planner (S10 | Phase 4)
- **Description**: Semester budget workspace allocating funds across categories (computing, books, electronics, tools, safety) with owned/planned/spent tracking.
- **User Value**: Prevents blowing the entire semester budget on one item before lab kits are purchased.
- **Dependencies**: #5 checklist, #13 TAC pricing.
- **Required Data**: `budgets`, `shopping_lists`, `shopping_list_items`.
- **Backend Responsibility**: Compute remaining headroom, category over-allocation warnings, and projected total using current verified TACs.
- **Frontend Responsibility**: `/budget` allocation bars, drag/edit targets, remaining balance summary, warning banners.
- **Acceptance Criteria**: Adding an item that breaches total cap triggers deterministic over-budget alert with deficit amount in INR.
- **Testing Approach**: Aggregation precision tests (`DECIMAL` math — zero float drift), UI alert E2E.

#### #18 Group purchasing for students (S11 | Phase 8)
- **Description**: Coordinates cohort bulk-buy pledges (e.g., 25 Arduino kits for a class batch) with minimum-quantity thresholds and target tier pricing.
- **User Value**: Unlocks bulk wholesale discounts and shared shipping costs.
- **Dependencies**: `group_buys` table, S12 notifications, S1 verification.
- **Required Data**: Target variant, MOQ, tier price (if vendor-confirmed or "estimated"), deadline, pledged headcount.
- **Backend Responsibility**: Pledge/leave transactions with optimistic concurrency locking; trigger notification when MOQ is reached.
- **Frontend Responsibility**: Group Buys tab in `/marketplace` with progress bar, deadline countdown, and pledge CTA.
- **Acceptance Criteria**: Concurrent pledges cannot exceed `max_participants`; unconfirmed vendor bulk discounts are clearly labeled "Indicative / awaiting quote".
- **Testing Approach**: Concurrency integration test, notification trigger test.

#### #19 Affordable alternative suggestions (S8 | Phase 7)
- **Description**: Given any over-budget or poor-value product, surfaces compatibility-equivalent alternatives with lower TAC and clear spec trade-offs.
- **User Value**: Gives practical cheaper choices without breaking lab or software requirements.
- **Dependencies**: S6 normalized specs, S7 compatibility equivalence check, S4 TAC, S8 ranker.
- **Required Data**: Variant specs, compatibility graph edges, TAC offers.
- **Backend Responsibility**: Candidate retrieval within same category enforcing mandatory spec floor + rank by value-per-rupee + generate trade-off diff.
- **Frontend Responsibility**: "Save ₹X with compatible alternatives" strip on product/comparison/budget pages.
- **Acceptance Criteria**: Every suggested alternative strictly costs less (lower TAC) and lists every downgraded specification transparently.
- **Testing Approach**: Unit tests confirming strictly lower TAC and accurate trade-off diff output.

#### #20 Price drop notifications (S12 | Phase 4)
- **Description**: Configurable price alerts (target INR threshold or ≥ X% drop vs 30-day median) evaluated by Celery Beat after each price observation.
- **User Value**: Students buy when prices dip without manually checking retailers daily.
- **Dependencies**: `price_history`, Celery Beat, S12 notification dispatcher (in-app + email).
- **Required Data**: Alert rule (`variant_id`, `target_price`, `cooldown_hours`, `last_triggered_at`).
- **Backend Responsibility**: Evaluate new `price_history` rows; enforce cooldown deduplication; dispatch notification with observation timestamp & seller link.
- **Frontend Responsibility**: Alert bell/form on `/products/[slug]/pricing` + management list in `/notifications`.
- **Acceptance Criteria**: Alerts evaluate ONLY on `price_state='live'` or `cached (recent_24h)` observations (never `stale_gt_7d` cache or unconfirmed `community_verified` reports); duplicate triggers within cooldown window are suppressed; alert links directly to the exact immutable `price_history` observation snapshot.
- **Testing Approach**: Celery task unit tests (cross-threshold, duplicate suppression, stale-data guard).

---

### Module 3 — Trust and Product Verification (#21–#30)

#### #21 Detect fake or paid reviews (S5 | Phase 5)
- **Description**: Hybrid NLP + LightGBM pipeline scoring review clusters/entries into `likely_genuine`, `suspicious`, or `insufficient_evidence` with calibrated confidence and SHAP explanations.
- **User Value**: Protects students from incentivized or bot-generated 5-star reviews.
- **Dependencies**: Offline labeled training datasets (Tier 3), LightGBM + SHAP, Sentence-Transformers (optional dense similarity).
- **Required Data**: Review text, rating, timestamp, source reliability, verified-purchase flag, reviewer history (where available).
- **Backend Responsibility**: Feature extraction → calibrated inference → persist `review_authenticity_assessments` with top SHAP drivers & model version.
- **Frontend Responsibility**: `/products/[slug]/reviews` authenticity breakdown + interactive user-paste review audit tool.
- **Acceptance Criteria**: Outputs ONLY `{likely_genuine, suspicious, insufficient_evidence}`; meets offline gates (`PR-AUC >= 0.80`, `10-bin ECE <= 0.06`, genuine 5★ `FPR <= 8%`, SHAP `TreeExplainer` additivity error `< 1e-5`, 100% determinism); never flags a positive review solely for being 5-star; always displays epistemic disclaimer.
- **Testing Approach**: ML eval suite (PR-AUC, ECE calibration, genuine-positive false-flag rate ≤ 8%, SHAP determinism).

#### #22 Genuine student reviews (S5 | Phase 5)
- **Description**: Native first-party review submission system for InsightEd students capturing structured academic context (branch, semester, course/lab usage, purchase channel).
- **User Value**: Builds high-trust, engineering-specific reviews unavailable on generic retail sites.
- **Dependencies**: S1 auth & verification, moderation queue.
- **Required Data**: `student_experiences` / `reviews` linked to `product_variant_id`, `user_id`, ownership metadata.
- **Backend Responsibility**: Validate submission, run profanity/spam checks, tag `review_source = verified_student` only if user is verified.
- **Frontend Responsibility**: Guided review form requiring usage duration, primary use-case, pros, cons, and optional proof-of-ownership tag.
- **Acceptance Criteria**: Unverified users cannot gain the `verified_student` badge; zero seeded synthetic reviews displayed in production.
- **Testing Approach**: Auth badge enforcement tests, XSS sanitization tests, E2E submission flow.

#### #23 Senior student recommendations (S5 | Phase 5)
- **Description**: Highlights endorsements and cautions from upper-semester (Sem 5+) or alumni verified contributors within the same branch/college.
- **User Value**: Captures practical tribal knowledge ("Buy this caliper, skip that soldering iron").
- **Dependencies**: #22, S1 `senior_contributor` eligibility rule, S2 branch/semester.
- **Required Data**: Reviewer semester/graduation year, branch, endorsement type (`recommended|avoid|conditional`).
- **Backend Responsibility**: Filter and aggregate endorsements scoped by branch/course; require minimum contributor count for aggregate labels.
- **Frontend Responsibility**: "Senior Takeaways" panel on product and checklist pages with contributor cohort badge.
- **Acceptance Criteria**: Clearly labels sample size (e.g., "Based on 3 ECE seniors") and hides aggregate banner when count = 0.
- **Testing Approach**: Cohort aggregation tests + small-sample disclosure test.

#### #24 Product quality verification (S5 | Phase 5)
- **Description**: Evidence-grounded quality profile combining verified standards/certifications, specification completeness, seller authorization, and credible field reports.
- **User Value**: Distinguishes genuinely certified equipment from generic unbranded clones.
- **Dependencies**: S6 datasheets/certifications, S5 credible review subset.
- **Required Data**: Certification flags (CE/RoHS/UL/IS/BIS), datasheet URL, credible review count.
- **Backend Responsibility**: Compute tiered evidence status (`High Evidence`, `Moderate`, `Limited`, `Insufficient`) without false decimal precision.
- **Frontend Responsibility**: Verification checklist badge and expandable evidence drawer in `/discover` & `/compare`.
- **Acceptance Criteria**: Missing datasheet or low review count strictly downgrades evidence confidence tier.
- **Testing Approach**: Rule-matrix unit tests covering all evidence combinations.

#### #25 Brand reliability ratings (S5 | Phase 5)
- **Description**: Category-scoped brand reliability indicators derived from weighted failure reports, warranty support notes, and verified long-term reviews.
- **User Value**: Recognizes brands reliable in one category (e.g., calculators) may differ in another (e.g., laptops).
- **Dependencies**: `brands`, #27 long-term feedback, S13 analytics.
- **Required Data**: Brand-category failure/defect reports, sample size, warranty claim notes.
- **Backend Responsibility**: Periodic aggregation job computing Wilson/Bayesian-shrunk reliability bands scoped to `(brand_id, category_id)`.
- **Frontend Responsibility**: Brand reliability chip with sample size & category scope tooltip.
- **Acceptance Criteria**: Brands below minimum sample threshold display `Insufficient Data` rather than defaulting to 0 or 5 stars.
- **Testing Approach**: Bayesian shrinkage edge-case tests (n=0, n=1, n=100).

#### #26 Pros and cons summary (S5 | Phase 5)
- **Description**: Aspect-clustered pros and cons synthesis weighted by `likely_genuine` reviews, with every bullet linked to supporting review IDs.
- **User Value**: Saves reading hundreds of repetitive reviews while staying auditable.
- **Dependencies**: #21 authenticity weights, #22/#27 reviews, optional S9 grounded summarization.
- **Required Data**: Aspect-extracted snippets + sentiment + `review_id` citations.
- **Backend Responsibility**: Exclude `suspicious` reviews from primary summary (show count excluded); enforce citation IDs on every bullet.
- **Frontend Responsibility**: Two-column Pros / Cons card with expandable "View source reviews (N)" chips.
- **Acceptance Criteria**: Every pro/con bullet cites ≥ 1 real review ID; unbacked LLM claims are rejected by verifier.
- **Testing Approach**: Citation-coverage tests, suspicious-exclusion regression test.

#### #27 Long-term usage feedback (S5 | Phase 5)
- **Description**: Structured follow-up check-ins at 3, 6, 12, and 24 months post-purchase capturing battery/wear/failure/calibration issues.
- **User Value**: Surfaces defects that never appear in day-1 marketplace reviews.
- **Dependencies**: #22, S12 optional check-in prompts.
- **Required Data**: `student_experiences` with `months_owned`, `condition_now`, `failure_occurred`, `failure_component`.
- **Backend Responsibility**: Schedule non-intrusive opt-in reminders; aggregate durability timelines by month bucket.
- **Frontend Responsibility**: Timeline view inside `/products/[slug]/reviews` showing Day-1 vs 6-mo vs 12-mo sentiment deltas.
- **Acceptance Criteria**: Clearly separates Day-1 impressions from ≥ 6-month ownership reports.
- **Testing Approach**: Cohort bucketing tests, opt-out preference enforcement tests.

#### #28 Compare specifications (S6 | Phase 4)
- **Description**: Normalized side-by-side specification comparison for 2–4 product variants with unit standardization (e.g., W, V, mAh, g, GB) and difference highlighting.
- **User Value**: Eliminates mental unit conversion across retailer listings.
- **Dependencies**: `product_specifications` canonical attribute registry.
- **Required Data**: Typed attribute rows (`value_numeric`, `unit`, `value_text`, `provenance_id`).
- **Backend Responsibility**: Align keys across variants, normalize units, flag `missing`/`unverified` values, compute `diff_only` mask.
- **Frontend Responsibility**: Sticky-header comparison table on `/compare` with "Differences Only" toggle and best-in-row highlights.
- **Acceptance Criteria**: Unit mismatch bugs impossible (stored in SI/canonical base units); unverified cells show source icon or "N/A".
- **Testing Approach**: Unit-conversion tests, multi-variant alignment tests, responsive mobile table check.

#### #29 Product durability ratings (S5 | Phase 5)
- **Description**: Durability bands derived from build-material specs, warranty period, repairability notes, and long-term failure-mode reports.
- **User Value**: Helps students choose gear surviving 4 years of daily hostel/bag/lab wear.
- **Dependencies**: #27 long-term feedback, S6 warranty/repairability specs.
- **Required Data**: Failure reports, `months_owned`, chassis/material attributes, official warranty months.
- **Backend Responsibility**: Compute survival/durability band with explicit confidence label (`Evidence-Backed` vs `Spec-Estimated`).
- **Frontend Responsibility**: Durability card with failure-mode breakdown (e.g., "Hinge wear reported by 2/11 owners").
- **Acceptance Criteria**: Never extrapolates durability claims from zero reports without labeling `Spec-Estimated`.
- **Testing Approach**: Survival calculation unit tests, sample-size display checks.

#### #30 Verified student experiences (S5 | Phase 5)
- **Description**: Source-segregated repository distinguishing `verified_student`, `general_customer`, `expert`, `manufacturer`, and `marketplace` review records.
- **User Value**: Prevents conflating marketing blurbs with actual lab-tested student reports.
- **Dependencies**: `review_sources` enum/table, S1 verification.
- **Required Data**: Source type, verification proof flags, timestamps.
- **Backend Responsibility**: Enforce source-type partitioning on all review APIs and aggregate metrics.
- **Frontend Responsibility**: Source-type filter tabs and color-coded provenance badges across `/products/[slug]/reviews`.
- **Acceptance Criteria**: Manufacturer claims are visually excluded from student sentiment scores.
- **Testing Approach**: Source-partitioning query tests, UI legend verification.

---

### Module 4 — Engineering Equipment and Resources (#31–#40)

#### #31 Arduino and ESP32 kit recommendations (S6 | Phase 6)
- **Description**: Curated MCU dev-board and starter kit catalog distinguishing genuine vs clone boards, USB-serial chips (CP2102/CH340/native USB), logic voltage, and included parts.
- **User Value**: Avoids driver headaches (Windows/macOS CH340 quirks) and missing USB-C data cables.
- **Dependencies**: S6 component specs, S7 compatibility rules, Digi-Key/Mouser/Element14 APIs.
- **Required Data**: MCU family, operating/logic voltage, flash/SRAM, Wi-Fi/BLE, USB connector, power pin limits, bundled accessories.
- **Backend Responsibility**: Parametric MCU kit queries + auto-check for USB data cable & breadboard completeness.
- **Frontend Responsibility**: Microcontroller explorer view in `/components` showing pinout summary & required extras.
- **Acceptance Criteria**: Correctly identifies 3.3V ESP32 logic vs 5V Uno logic; warns when kit ships without a power/data cable.
- **Testing Approach**: Component fixture tests covering Uno, Nano, ESP32 DevKit v1, ESP32-S3, Pico.

#### #32 Sensor and component finder (S6 | Phase 6)
- **Description**: Parametric component catalog supporting supply voltage, logic level, interface (I2C/SPI/UART/ADC/PWM), operating temp, and datasheet links.
- **User Value**: Rapidly finds compatible sensors (e.g., "3.3V I2C temp sensor ±0.5°C") for labs/projects.
- **Dependencies**: Digi-Key v4 / Mouser / Element14 ingestion adapters + curated common maker sensors (DHT22, BME280, HC-SR04, MPU6050).
- **Required Data**: Electrical specs, communication protocol, I2C address, pin count, datasheet URL, operating range.
- **Backend Responsibility**: Multi-attribute numeric range & enum filtering via indexed specs + JSONB constraints.
- **Frontend Responsibility**: Parametric filter panel in `/components` with pinout & datasheet drawer.
- **Acceptance Criteria**: Filtering `logic_voltage=3.3V & protocol=I2C` returns zero 5V-only incompatible parts.
- **Testing Approach**: Parametric filter accuracy tests against golden 50-sensor dataset.

#### #33 Robotics kit recommendations (S6 | Phase 6)
- **Description**: Chassis, servo, DC/stepper motor, motor-driver (L298N/TB6612FNG/DRV8825), and LiPo/Li-ion battery matching by stall current and voltage.
- **User Value**: Prevents brownouts and fried motor drivers on robotics builds.
- **Dependencies**: S6 motor/driver/battery schemas, S7 current-budget solver.
- **Required Data**: Motor stall/no-load current, voltage range, driver continuous/peak current, battery C-rating.
- **Backend Responsibility**: Validate driver peak rating ≥ motor stall current × safety margin (default 1.25×) and battery discharge capacity.
- **Frontend Responsibility**: Robotics bundle cards in `/components` & `/projects/kit-builder` displaying current headroom bar.
- **Acceptance Criteria**: Pairing a 2A-stall motor with an under-rated driver raises a blocking `incompatible` error with safe alternative drivers.
- **Testing Approach**: Current-margin constraint solver unit tests.

#### #34 IoT project component finder (S6 | Phase 6)
- **Description**: Discovery spanning Wi-Fi, BLE, LoRa, Zigbee, NB-IoT modules, antennas, deep-sleep regulators, and power banks matched to range & battery goals.
- **User Value**: Helps balance wireless range, power budget, and Indian ISM band regulations (e.g., LoRa 865–867 MHz).
- **Dependencies**: S6 wireless module specs, regional compliance notes.
- **Required Data**: Frequency band, sleep/TX current, antenna connector, interface, supply voltage.
- **Backend Responsibility**: Filter by protocol, band (`IN865`), low-power profile; warn on mismatched regional RF modules.
- **Frontend Responsibility**: IoT tab in `/components` with RF band badge and sleep-current comparison.
- **Acceptance Criteria**: Non-IN865 LoRa modules trigger explicit regulatory warning note for India.
- **Testing Approach**: Regional-tag rule tests on LoRa/wireless fixtures.

#### #35 Breadboard and circuit accessories finder (S6 | Phase 6)
- **Description**: Finds breadboards, jumper wire sets (M-M/M-F/F-F), dupont crimps, resistors/caps kits, power rails, and USB logic analyzers.
- **User Value**: Stops projects stalling over ₹50 missing jumper wires or wide dev-boards blocking breadboard pins.
- **Dependencies**: S6 accessory dimensions, S7 board-width fit check.
- **Required Data**: Tie-points, power rail count, wire gauge/type, board width clearance.
- **Backend Responsibility**: Flag wide MCU boards (e.g., 30-pin ESP32) requiring split/dual breadboards to expose pins.
- **Frontend Responsibility**: Accessories quick-add strip in `/components` & `/projects/kit-builder`.
- **Acceptance Criteria**: Auto-suggests M-F jumpers when pairing breadboard with header-pin sensors.
- **Testing Approach**: Accessory-rule unit tests on ESP32 + BME280 kit.

#### #36 Soldering equipment recommendations (S6 | Phase 6)
- **Description**: Ranks soldering irons, temperature-controlled stations, solder wire (lead-free vs leaded notes), flux, wick, mats, ESD tweaks, and fume extractors.
- **User Value**: Steers students toward temperature-controlled safe kits instead of damaging pads with unregulated irons.
- **Dependencies**: S6 soldering specs, safety guidelines.
- **Required Data**: Wattage, temp range/control, tip compatibility (900M/T12), power plug (`IN Type D/M`), ESD safety.
- **Backend Responsibility**: Filter by budget/skill level; attach required consumables (solder wire, brass sponge, stand).
- **Frontend Responsibility**: Soldering workbench checklist view in `/components`.
- **Acceptance Criteria**: Flags non-Indian plug variants clearly and distinguishes starter vs PCB/SMD precision stations.
- **Testing Approach**: Attribute filter & plug-warning tests.

#### #37 Mechanical workshop tool finder (S6 | Phase 6)
- **Description**: Parametric catalog for vernier calipers, micrometers, torque wrenches, tap/die sets, drafting instruments, and files.
- **User Value**: Helps Mech/Civil students choose durable precision tools matching lab tolerances.
- **Dependencies**: S6 mechanical spec attributes.
- **Required Data**: Measurement range, resolution/least count, material (stainless/brass), analog vs digital, calibration cert flag.
- **Backend Responsibility**: Filter by least count, range, durability rating, and brand reliability.
- **Frontend Responsibility**: Mechanical tools filter view in `/components` & `/discover`.
- **Acceptance Criteria**: Clearly separates plastic hobby calipers from hardened stainless steel precision units.
- **Testing Approach**: Filter & unit-normalization tests (mm/inch).

#### #38 Lab coat and safety equipment finder (S6 | Phase 6)
- **Description**: Finds cotton/FR lab coats, chemical splash goggles, gloves, ESD wrist straps, and workshop boots referencing recognized standards.
- **User Value**: Protects students from unsafe synthetic lab coats in chemistry/welding labs.
- **Dependencies**: S2 lab safety requirements, S6 PPE standard fields.
- **Required Data**: Material composition (e.g., 100% cotton vs poly-cotton), GSM, size guide, standard code (ANSI Z87.1 / EN 166 / IS).
- **Backend Responsibility**: Flag flammable synthetic-blend coats as unsuitable for chemistry/thermal labs.
- **Frontend Responsibility**: Safety gear view with clear standard badges & non-certification disclaimer.
- **Acceptance Criteria**: Displays mandatory warning if standard certification is unverified by manufacturer datasheet.
- **Testing Approach**: Lab-type compatibility rule tests.

#### #39 3D printing material finder (S6 | Phase 6)
- **Description**: Filament guide comparing PLA, PLA+, PETG, ABS, ASA, and TPU across nozzle/bed temp, enclosure requirement, moisture sensitivity, and diameter (1.75/2.85mm).
- **User Value**: Stops students ordering ABS for an open-frame printer or 2.85mm filament for a 1.75mm extruder.
- **Dependencies**: S6 filament specs, S7 printer compatibility rule.
- **Required Data**: Diameter, nozzle/bed temp range, enclosure required, flexible/abrasive flags, spool weight.
- **Backend Responsibility**: Validate filament vs student's printer profile (bed temp, enclosure, direct-drive for TPU).
- **Frontend Responsibility**: 3D printing filter matrix in `/components` with compatibility indicators.
- **Acceptance Criteria**: Flags ABS on open-frame printers and diameter mismatches immediately.
- **Testing Approach**: Printer-filament compatibility matrix unit tests.

#### #40 Project-specific component recommendations (S7 | Phase 6)
- **Description**: Deterministic recommendation engine converting a project template or validated requirement graph into a compatible, accessory-complete component set.
- **User Value**: Turns abstract project ideas into buildable parts lists on the first order.
- **Dependencies**: #31–#39, #44 compatibility solver.
- **Required Data**: Project templates, component compatibility edges, alternative equivalences.
- **Backend Responsibility**: Solve graph constraints, inject mandatory accessories (PSU, cables, level shifters), return ranked variants per slot.
- **Frontend Responsibility**: Interactive slot builder in `/projects/kit-builder` with status pills per slot.
- **Acceptance Criteria**: Returning an ESP32 + 5V HC-SR04 automatically attaches voltage divider / logic level shifter warning and USB-C data cable.
- **Testing Approach**: Golden project-graph test suite (10 canonical student projects).

---

### Module 5 — AI-Powered Assistance (#41–#50)

#### #41 AI assistant for engineering purchases (S9 | Phase 7)
- **Description**: Orchestrated assistant supporting multi-turn shopping research, product comparisons, trade-off analysis, and recommendation explanations.
- **User Value**: Acts like a knowledgeable senior mentor grounded in live platform evidence.
- **Dependencies**: `LLMProvider`, S3, S4, S5, S6, S7, S8, prompt-injection sanitizer.
- **Required Data**: User context, tool outputs, bounded conversation memory.
- **Backend Responsibility**: Tool-calling orchestration with strict JSON schema outputs, timeout fallbacks, and numeric fact verifier.
- **Frontend Responsibility**: `/assistant` with conversation list, citation sidebar, and "Verify Specs" quick links.
- **Acceptance Criteria**: Works identically on Gemini, OpenAI, or Ollama adapters; degrades to structured search links if LLM unavailable.
- **Testing Approach**: Provider contract tests, fallback test, adversarial prompt-injection suite.

#### #42 Explain technical specifications simply (S9 | Phase 7)
- **Description**: Plain-language contextual explainer translating dense datasheets/specs (e.g., ADC bits, PWM, TGP, IPS 100% sRGB, True-RMS) for the student's semester level.
- **User Value**: Removes intimidation from engineering specifications.
- **Dependencies**: S6 canonical spec glossary + S9 LLM enhancer.
- **Required Data**: Spec key/value, canonical glossary definitions, student branch/semester.
- **Backend Responsibility**: Serve verified static glossary first; optionally call LLM to tailor analogy strictly without altering numeric values.
- **Frontend Responsibility**: Inline info/explain popover on every spec row in `/compare`, `/discover`, and `/components`.
- **Acceptance Criteria**: Numeric values in explained output match DB values 100%; instant zero-cost fallback via static glossary.
- **Testing Approach**: Numeric-preservation verifier tests, popover accessibility test.

#### #43 Software compatibility checker (S7 | Phase 6)
- **Description**: Deterministic checker matching engineering software profiles (MATLAB, AutoCAD, SolidWorks, ANSYS, KiCad, Android Studio, Docker, PyTorch/CUDA, Vivado) against laptop/PC specs.
- **User Value**: Confirms hardware runs required semester software smoothly before spending ₹50k+.
- **Dependencies**: S6 laptop specs, curated `software_requirements` dataset.
- **Required Data**: Min/recommended OS, CPU class, RAM, GPU VRAM/CUDA, storage per software tool.
- **Backend Responsibility**: Pure rule evaluation returning `meets_recommended | meets_minimum | limited | incompatible` + exact bottleneck field.
- **Frontend Responsibility**: Software compatibility badge strip on laptop cards and interactive checker in `/assistant` & `/compare`.
- **Acceptance Criteria**: Explicitly identifies exact bottleneck (e.g., "RAM 8GB < SolidWorks recommended 16GB; GPU lacks CUDA").
- **Testing Approach**: Deterministic truth-table tests across 10 engineering apps × 8 laptop profiles.

#### #44 Component compatibility checker (S7 | Phase 6)
- **Description**: Deterministic electrical & interface constraint engine validating voltage tolerance, cumulative current draw vs regulator/PSU, bus/pin contention (I2C addr/SPI CS/UART/ADC), and required accessories.
- **User Value**: Saves burned microcontrollers and wasted shipping fees.
- **Dependencies**: S6 typed electrical specs, `product_compatibility` edges.
- **Required Data**: Supply V, logic V, max sink/source mA, bus protocol, I2C hex addresses, pin counts.
- **Backend Responsibility**: `POST /api/v1/compatibility/check` returning pass/warn/error issues, affected pair IDs, mitigation parts, and missing-data warnings.
- **Frontend Responsibility**: Interactive drag/select checker in `/components` & `/projects/kit-builder` with clear error/warning/fix cards.
- **Acceptance Criteria**: Catches 5V-into-3.3V logic damage, PSU current overload, and duplicate fixed I2C address collisions with 0% miss rate on test suite.
- **Testing Approach**: Comprehensive unit test matrix (25+ valid/invalid/warning circuit combos).

#### #45 Project material requirement generator (S9 | Phase 7)
- **Description**: Converts a natural-language project description into an editable, categorized BOM validated by #44 and priced by S4.
- **User Value**: Jumps from project abstract to buildable, priced shopping plan in under a minute.
- **Dependencies**: #40, #44, S4 pricing, S9 LLM intent extractor.
- **Required Data**: Component catalog, compatibility graph, seller offers.
- **Backend Responsibility**: LLM extracts structured functional requirements only → deterministic catalog matcher & #44 solver select real DB SKUs & accessories → S4 prices each slot.
- **Frontend Responsibility**: Prompt-to-BOM flow inside `/projects/kit-builder` with swap, remove, quantity, and export-CSV controls.
- **Acceptance Criteria**: Zero hallucinated SKU names; every BOM passes deterministic `#44` compatibility validation; every line item maps to a real DB `product_variant_id` (UUIDv7) or explicit `unmatched_requirement` placeholder.
- **Testing Approach**: Unmatched-item handling test, BOM compatibility re-validation test.

#### #46 Predict equipment lifespan (S13 | Phase 7)
- **Description**: Estimates realistic academic lifespan range (years/semesters) using category survival baselines, verified durability reports, and usage intensity.
- **User Value**: Helps compare "cheap 1-year tool" vs "durable 4-year tool" on cost-per-semester basis.
- **Dependencies**: #27 long-term feedback, #29 durability ratings, S6 specs.
- **Required Data**: Ownership duration logs, failure events, warranty months, category baseline priors.
- **Backend Responsibility**: Survival/regression estimate returning `[low_years, high_years]`, `cost_per_semester`, and confidence badge.
- **Frontend Responsibility**: "Cost per Semester / Est. Lifespan" badge on `/compare` and product detail views.
- **Acceptance Criteria**: Never outputs single fake-precise figure (always range + assumption note + sample size).
- **Testing Approach**: Range validity & sparse-data fallback unit tests.

#### #47 Suggest alternatives for unavailable products (S8 | Phase 7)
- **Description**: Automatically suggests in-stock, compatibility-equivalent substitutes when a product goes out of stock or has stale availability.
- **User Value**: Keeps project deadlines on track without scrambling.
- **Dependencies**: S4 availability status, S6 specs, S7 compatibility equivalence, S8 ranker.
- **Required Data**: Offer availability, variant specs, compatibility graph.
- **Backend Responsibility**: Trigger on `availability in ('out_of_stock','discontinued')`; retrieve functional equivalents with `in_stock` offers.
- **Frontend Responsibility**: Inline "Currently unavailable — view N compatible in-stock swaps" banner.
- **Acceptance Criteria**: Out-of-stock item never suggests another out-of-stock item as primary swap.
- **Testing Approach**: Stock-transition integration tests.

#### #48 Personalized semester shopping list (S10 | Phase 7)
- **Description**: Dynamic master shopping list merging current semester mandatory/recommended items minus owned gear, optimized within budget with buy/rent/used tags.
- **User Value**: Single end-to-end execution plan from discovery to acquisition.
- **Dependencies**: #5 checklist, #17 budget planner, #19 alternatives, #50 lookahead.
- **Required Data**: Checklist status, budget cap, offer TACs, rental/used availability.
- **Backend Responsibility**: Generate prioritized shopping plan (Mandatory first → Budget fit → Best acquisition channel).
- **Frontend Responsibility**: Exportable (CSV/print) shopping list view across `/checklist` and `/budget`.
- **Acceptance Criteria**: Total reflects TAC accurately; changing owned status dynamically recalculates list.
- **Testing Approach**: Priority-ordering & total-recalculation integration tests.

#### #49 Equipment maintenance reminders (S12 | Phase 7)
- **Description**: Scheduled opt-in reminders for student-owned gear (filament drying, soldering tip tinning, multimeter fuse/battery check, laptop thermal cleaning, calibration).
- **User Value**: Extends real equipment lifespan and prevents lab failures.
- **Dependencies**: `maintenance_schedules` table, Celery Beat, S12 notifications.
- **Required Data**: Owned item link, maintenance template interval, `next_due_at`, completion history.
- **Backend Responsibility**: Auto-propose category templates when user marks item `owned`; send due alerts via Celery Beat.
- **Frontend Responsibility**: Maintenance tab in `/notifications` & `/checklist` with snooze/complete actions.
- **Acceptance Criteria**: Completing a reminder advances `next_due_at` idempotently; users can mute per-item.
- **Testing Approach**: Celery Beat schedule & snooze/complete state tests.

#### #50 Future academic requirement predictor (S2 | Phase 7)
- **Description**: Looks ahead 1–4 semesters in the college curriculum DAG to alert students when upcoming courses need higher specs (e.g., CUDA/RAM/oscilloscope access) before buying entry-level gear now.
- **User Value**: Prevents costly mid-degree laptop or kit re-purchases.
- **Dependencies**: S2 multi-semester curriculum DAG, S7 software/hardware specs.
- **Required Data**: Branch curriculum courses for Sem `current+1 .. final`, mapped tool/software requirements.
- **Backend Responsibility**: Traverse upcoming semester courses, aggregate max hardware thresholds, return lookahead warnings.
- **Frontend Responsibility**: "Future Semesters Preview" card in `/dashboard` and `/finder` laptop advisor.
- **Acceptance Criteria**: ECE Sem 2 student browsing laptops sees Sem 5/6 simulation/EDA software needs derived from actual curriculum rows.
- **Testing Approach**: DAG traversal unit tests across Sem 1–8 fixtures.

---

### Module 6 — Innovative Student Ecosystem (#51–#60)

#### #51 College-to-college equipment exchange (S11 | Phase 8)
- **Description**: Extends marketplace listings with inter-college exchange/trade flags, campus hub pickup tags, and trade-match suggestions.
- **User Value**: Expands liquidity beyond small single-college pools for niche engineering gear.
- **Dependencies**: #14 marketplace, `colleges` city/region metadata, S1 verification.
- **Required Data**: `listing_type='exchange'`, `desired_trade_category`, `college_id`, `city`.
- **Backend Responsibility**: Match complementary trade offers across nearby verified colleges; enforce safety notices.
- **Frontend Responsibility**: Exchange filter & "Propose Swap" workflow inside `/marketplace`.
- **Acceptance Criteria**: Matches strictly respect verified student status and surface inter-campus distance/city.
- **Testing Approach**: Trade-matching query tests + auth guard tests.

#### #52 Student equipment sharing platform (S11 | Phase 8)
- **Description**: Peer lending workflow for short-term borrowing (e.g., sharing a crimping tool or logic analyzer across dorms) with agreed return dates and overdue reminders.
- **User Value**: Maximizes utilization of infrequently used tools at zero/low cost.
- **Dependencies**: `rentals` / sharing mode (`fee=0`), S12 reminders, condition rubric (#57).
- **Required Data**: Item, lender/borrower IDs, checkout/return dates, condition snapshots.
- **Backend Responsibility**: Manage request/approve/checkout/return lifecycle + trigger overdue reminders.
- **Frontend Responsibility**: "Borrow / Share" toggle in `/rentals` with handover checklist.
- **Acceptance Criteria**: Prevents double-booking overlapping dates for the same listing.
- **Testing Approach**: Date-overlap constraint DB test + lifecycle integration test.

#### #53 Lab equipment booking system (S11 | Phase 8)
- **Description**: College lab resource reservation system (oscilloscopes, 3D printers, CNC slots, PCB mills) with time slots, student quotas, and faculty/TA approval.
- **User Value**: Replaces paper lab registers and reduces queue friction.
- **Dependencies**: `equipment_bookings`, `college_admin` RBAC, S12 notifications.
- **Required Data**: Lab asset, college, slot window, capacity, quota rule, approval status.
- **Backend Responsibility**: Prevent double-booking via PostgreSQL exclusion/unique constraint; enforce weekly quota per student; notify approval/rejection.
- **Frontend Responsibility**: Slot calendar & My Bookings tab inside `/rentals` + approval queue in `/admin`.
- **Acceptance Criteria**: Concurrent booking requests for the same `lab_assets(id)` overlapping time slot grant exactly 1 reservation via PostgreSQL `EXCLUDE USING gist` constraint and return `409 Conflict` to losing requests.
- **Testing Approach**: Parallel concurrency race test, quota rule test.

#### #54 Virtual engineering equipment showroom (S3 | Phase 8)
- **Description**: Interactive 3D inspection gallery displaying `.glb`/`.gltf` models for supported tools/kits directly on product detail views using `product_media` extension records.
- **User Value**: Lets students visually inspect ports, dimensions, and layout before purchasing.
- **Dependencies**: `product_media` table (`media_type='model_3d_glb'`), `@google/model-viewer` or Three.js lazy bundle.
- **Required Data**: Licensed/self-created `.glb` URL, fallback poster image, license attribution.
- **Backend Responsibility**: Serve media metadata + signed/CDN URLs via existing product endpoints (zero core rewrite).
- **Frontend Responsibility**: Lazy-loaded 3D Viewer modal on product detail & `/discover` showroom tab; graceful photo fallback when no 3D asset exists.
- **Acceptance Criteria**: Zero runtime error on devices without WebGL or products without `.glb` assets (graceful photo fallback); 3D viewer bundle is strictly lazy-loaded without blocking initial page load; license attribution shown for every asset.
- **Testing Approach**: Fallback rendering test, lazy-bundle performance check.

#### #55 AR visualization of engineering tools (S3 | Phase 8)
- **Description**: Mobile AR placement hook (WebXR / Quick Look USDZ / Scene Viewer) allowing students to visualize desk/lab equipment scale in real space.
- **User Value**: Verifies real-world footprint (e.g., 3D printer, soldering station, drafting board) in small hostel rooms.
- **Dependencies**: #54 `product_media` (`glb` + `usdz`), physical dimensions from S6 specs.
- **Required Data**: Scale-accurate `.glb`/`.usdz` assets, bounding-box cm dimensions.
- **Backend Responsibility**: Expose scale metadata and AR asset URLs via `product_media`.
- **Frontend Responsibility**: "View in Your Room (AR)" button shown strictly on AR-capable devices with available assets; desktop QR handoff.
- **Acceptance Criteria**: Unsupported devices gracefully hide AR launch and show physical dimension box instead; assets lazy-load on user action only; license attribution displayed alongside `.glb`/`.usdz` references.
- **Testing Approach**: Feature-detection unit test + QR fallback check.

#### #56 Project budget estimator (S10 | Phase 8)
- **Description**: Multi-scenario BOM cost estimator comparing **All-New Retail**, **Mixed New + Used**, and **Rental-Heavy** acquisition strategies including shipping/contingency buffer.
- **User Value**: Supports hackathon/capstone funding proposals and split-cost team budgeting.
- **Dependencies**: #45 BOM, S4 offers, S11 used/rental listings.
- **Required Data**: Project component quantities, offer TACs, used medians, rental duration rates, buffer %.
- **Backend Responsibility**: Calculate 3-scenario totals + per-member split + missing-price warnings.
- **Frontend Responsibility**: Scenario comparison bar & team split control in `/projects/kit-builder`.
- **Acceptance Criteria**: Missing prices clearly flag "Partial estimate (X/Y items priced)" rather than summing missing items as ₹0 silently.
- **Testing Approach**: Partial-price warning test, scenario math tests.

#### #57 Used equipment condition checker (S11 | Phase 8)
- **Description**: Guided rubric checklist (cosmetic wear, functional test steps, included accessories, battery cycles, calibration status) producing a standardized grade (`A/B/C/D`) + optional photo checklist.
- **User Value**: Standardizes trust in peer-to-peer second-hand engineering deals.
- **Dependencies**: Category-specific inspection templates, S11 listing flow.
- **Required Data**: Checklist answers, photo metadata, computed grade rubric.
- **Backend Responsibility**: Deterministic grading formula from weighted checklist responses (zero black-box guessing).
- **Frontend Responsibility**: Step-by-step interactive condition form inside `/marketplace` create/inspect flow.
- **Acceptance Criteria**: Mandatory safety/functional failure (e.g., blown fuse, dead screen) caps grade at `D / For Parts`.
- **Testing Approach**: Rubric capping unit tests, E2E checklist flow.

#### #58 Engineering resource subscription boxes (S11 | Phase 8)
- **Description**: Catalog architecture for recurring semester/workshop starter kits (e.g., consumables refill box: resistors, solder wire, jumper packs, filament samples).
- **User Value**: Convenient predictable semester restocking at bundle pricing.
- **Dependencies**: `projects`/bundle schema, S2 semester mapping, S10 budget integration.
- **Required Data**: Bundle contents, variant refs, cadence, indicative bundle price, stock partner flag.
- **Backend Responsibility**: Expose read/interest-waitlist APIs via extension endpoint; **no recurring billing until partner fulfillment exists**.
- **Frontend Responsibility**: Bundles tab in `/marketplace` clearly marking preview/waitlist status where fulfillment isn't live.
- **Acceptance Criteria**: Waitlist/bundle availability accurately reflects partner fulfillment status (no fake checkout).
- **Testing Approach**: API CRUD/waitlist tests, status-honesty UI test.

#### #59 Campus store integration (S4 | Phase 8)
- **Description**: Standardized CSV/JSON/REST partner-feed adapter letting college bookstores and campus hardware shops publish live stock and student pricing directly into InsightEd's seller table.
- **User Value**: Supports hyper-local same-day campus pickup with zero shipping fee.
- **Dependencies**: S4 `PriceProviderAdapter`, `sellers.seller_type='campus_store'`, `college_admin` RBAC.
- **Required Data**: Store ID, college link, SKU/variant mapping, stock qty, campus price, updated timestamp.
- **Backend Responsibility**: Authenticated partner upload/sync endpoint writing immutable `price_history` rows with `source='campus_store_feed'`.
- **Frontend Responsibility**: "Campus Store Pickup (₹0 shipping)" filter badge in `/compare` & admin feed-health panel.
- **Acceptance Criteria**: Invalid CSV rows fail cleanly with line-level error report; valid rows write immutable `price_history` entries with `source_type='campus_store_feed'` and `price_state='live'` (≤ 15m) or `'cached'` (> 15m); `₹0` campus pickup shipping calculates accurately in TAC.
- **Testing Approach**: CSV ingest validation tests, ₹0-shipping TAC calculation test.

#### #60 One-click engineering project kit builder (S10 | Phase 8)
- **Description**: Packages a compatibility-validated BOM into a seller-grouped shopping list optimizing for lowest combined TAC (including multi-vendor shipping fee consolidation) + optional rental/used swaps.
- **User Value**: Converts complex multi-vendor ordering into an optimized single action plan.
- **Dependencies**: #40, #44, #13, #17, #56.
- **Required Data**: Validated BOM items, seller offers + shipping threshold rules, free-shipping minimums.
- **Backend Responsibility**: Deterministic seller-bundling optimizer minimizing `sum(item_prices) + sum(unique_seller_shipping_fees)`.
- **Frontend Responsibility**: "Build Optimized Kit" CTA in `/projects/kit-builder` generating itemized vendor carts & outbound links inside `/budget`.
- **Acceptance Criteria**: Clearly compares Naive Cheapest-Per-Item (multiple shipping fees) vs Consolidated Seller Bundle savings.
- **Testing Approach**: Bundle-optimizer unit tests with shipping-threshold edge cases.

---

## 3. Acceptance Criteria Verification Audit (#1–#60)

All 60 characteristics were audited against four objective specification gates prior to Phase 2 coding (`2026-12-24`):

| Module | Feature IDs | Count | Quantifiable Pass/Fail Criterion | Automated Test Mapped | Zero-Fabrication & Provenance Compliant | Aligned With Phase 1 Contracts |
|--------|-------------|-------|----------------------------------|-----------------------|-----------------------------------------|--------------------------------|
| **M1 — Smart Student Resource Finder** | `#1`–`#10` | 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 |
| **M2 — Budget & Affordability** | `#11`–`#20` | 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 |
| **M3 — Trust & Product Verification** | `#21`–`#30` | 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 |
| **M4 — Engineering Equipment & Resources** | `#31`–`#40` | 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 |
| **M5 — AI-Powered Assistance** | `#41`–`#50` | 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 |
| **M6 — Innovative Student Ecosystem** | `#51`–`#60` | 10 | 10 / 10 | 10 / 10 | 10 / 10 | 10 / 10 |
| **Total** | **`#1`–`#60`** | **60** | **60 / 60** | **60 / 60** | **60 / 60** | **60 / 60** |

**Key Tightening Applied During Audit**: `#12` (RBAC `403` + immediate image purge + 7-day sweep), `#13` (distinct `live`/`cached`/`community_verified`/`unavailable` states), `#20` (alert eligibility restricted to `live` or `cached recent_24h`), `#21` (exact review ML & SHAP thresholds), `#45` (`#44` validation + UUIDv7 IDs + placeholders), `#53` (PostgreSQL `EXCLUDE USING gist` on `lab_assets(id)` + `409 Conflict`), `#54`/`#55` (lazy-load + fallback + license attribution), `#59` (`campus_store_feed` provenance, `live`/`cached` transition, ₹0 shipping TAC).
