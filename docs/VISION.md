# InsightEd — Product Vision

## 1. Core Thesis

Engineering students make high-stakes, semester-critical purchasing decisions under tight budgets and noisy retail platforms. Generic e-commerce sites optimize for conversion velocity and sponsored placements — not whether an ESP32 sensor kit matches a 3.3V logic budget, whether a laptop satisfies MATLAB/SolidWorks/CUDA requirements for the next three years, or whether a 4.6-star rating is distorted by incentivized reviews.

**InsightEd's thesis:**  
> *Convert a student's real academic context (college, branch, semester, courses, labs, projects, existing gear, and budget) into transparent, compatibility-verified, evidence-backed purchase, rental, or exchange decisions.*

InsightEd is not a store. It is an **academic-first engineering shopping intelligence companion**.

---

## 2. Target User Personas

| Persona | Profile | Primary Goals | Key Pain Points |
|---------|---------|---------------|-----------------|
| **P1: First-Year Fresher ("Aarav")** | B.E./B.Tech CSE/ECE, Sem 1–2, ₹45,000 laptop + ₹4,000 kit budget, hostel resident | Buy a laptop that lasts 4 years, mandatory calculators/drafting tools/lab coat without overspending | Overwhelmed by specs; worried about buying wrong laptop/calculator banned in exams; falls for fake Amazon reviews |
| **P2: Lab & Project Builder ("Diya")** | B.Tech ECE/EEE/Robotics, Sem 5–6, active IoT & embedded capstone projects | Build accurate BOMs, avoid incompatible 5V/3.3V parts, find genuine components in INR | Burns boards due to voltage/current mismatches; wastes shipping across multiple vendors; hidden cable/power-supply omissions |
| **P3: Budget-Conscious Senior ("Rohan")** | Final-year Mechanical/Civil, looking to resell tools/books and rent expensive gear | Sell old calculators, drafting kits, textbooks; rent high-cost gear for short labs; share verified long-term reviews | Fragmented WhatsApp groups; no condition rubric; hard to verify buyers/sellers are genuine students |
| **P4: AI/ML & Systems Student ("Meera")** | B.Tech AI/ML or ISE, Sem 4–7, training local models and running Docker/VMs | Compare GPU VRAM, thermals, RAM upgradability, software compatibility, and student software packs | Retailers obscure RAM soldering/TGP wattage; missing student discount discovery (JetBrains, GitHub, OEM stores) |
| **P5: Curriculum & Lab Coordinator ("Prof. Nair")** | Faculty / Lab In-Charge / Verified Class Representative | Maintain accurate semester equipment lists, manage lab equipment bookings, prevent bad student purchases | Students arrive at labs with incompatible kits; no structured feedback loop on durable lab gear |

---

## 3. Six Interconnected Platform Modules

1. **Module 1 — Smart Student Resource Finder**: Academic-aware discovery for courses, branches, textbooks, laptops, calculators, tools, checklists, and conversational shopping guidance.
2. **Module 2 — Budget and Affordability**: Total acquisition cost (TAC), multi-seller comparison, student/college-ID discounts, second-hand marketplace, rentals, EMI math, budget planning, group buying, affordable alternatives, and price-drop alerts.
3. **Module 3 — Trust and Product Verification**: Multi-signal fake/suspicious review detection, verified student experiences, senior recommendations, brand reliability, durability evidence, pros/cons summaries, and spec comparisons.
4. **Module 4 — Engineering Equipment and Resources**: Parametric component knowledge base (voltage, current, buses, pins, operating conditions), deterministic compatibility checking, auto-accessory detection, robotics/IoT/Arduino/ESP32/soldering/mechanical/safety/3D-printing discovery.
5. **Module 5 — AI-Powered Assistance**: Natural-language query understanding, plain-language spec explainers, software & hardware compatibility checks, project BOM generation, lifespan estimation, out-of-stock alternatives, maintenance reminders, and future-semester requirement lookahead.
6. **Module 6 — Innovative Student Ecosystem**: College-to-college exchange, peer sharing, lab equipment booking, virtual showroom, AR tool visualization, project budget estimator, used condition checker, subscription boxes, campus store integration, and one-click project kit builder.

---

## 4. Founding Product Principles

1. **Academic Relevance First**: Every recommendation starts with *which course, lab, or project requires it* and distinguishes **Mandatory** vs **Recommended** vs **Optional**.
2. **Zero Fabrication**: Never invent product specifications, prices, availability, student reviews, or ratings. If data is missing or stale, surface the gap explicitly.
3. **Provenance & Honesty Over Polish**: Distinguish *Verified Student Experience* from *General Customer Review*, *Expert Review*, *Manufacturer Claim*, and *Marketplace Review*. Never present cached prices as live.
4. **Explainability as a Core Feature**: Every ranked result explains *why it won*, *why alternatives ranked lower*, *its evidence quality*, and *model uncertainty*.
5. **Probabilistic Humility**: ML review classifiers output `likely_genuine`, `suspicious`, or `insufficient_evidence` — never absolute accusations of "fake".
6. **Affordability & Circularity**: Buying new is not always optimal. Surface rentals, verified second-hand gear, group buys, and official student discounts alongside retail offers.
7. **INR-First, Global-Ready**: Optimize initially for the Indian engineering ecosystem (AICTE/state universities, INR, `.ac.in`/`.edu.in`, domestic OEM discounts) while keeping currency and curriculum schemas globally extensible.
8. **Compliance Over Shortcuts**: Respect terms of service, `robots.txt`, and anti-bot protections. Never bypass CAPTCHAs or WAFs.

---

## 5. North-Star & Success Metrics (Post-Launch Targets)

| Metric Category | Metric | MVP Target (Beta) |
|-----------------|--------|-------------------|
| **Student Value** | % of active students completing a verified semester checklist | ≥ 45% within 14 days of onboarding |
| **Savings & Affordability** | Median reported savings per semester via comparison / used / discounts | ≥ ₹1,500 per student/semester |
| **Compatibility Accuracy** | Known electrical/software incompatibility defects missed by engine | **0%** on curated benchmark suite |
| **Trust & Transparency** | % of recommendations displaying provenance, timestamp & evidence count | **100%** (enforced by contract tests) |
| **Price Freshness Integrity** | % of displayed prices accurately badged by staleness tier | **100%** |
| **Review ML Safety** | False-positive rate of flagging genuine positive reviews as `suspicious` | ≤ 8% on labeled validation set |
| **Ecosystem Adoption** | Repeat visits within 30 days during semester start | ≥ 35% |

---

## 6. Explicit Non-Goals (Out of Scope for v1)

- **Not a direct retail merchant or warehouse operator** (InsightEd compares, recommends, and links out — it does not hold retail inventory or fulfill new retail orders).
- **No custodial escrow / payment processing in Phase 8 MVP** (second-hand marketplace and rentals operate via verified-student discovery, messaging, and campus-pickup checklists first; regulated payment escrow is deferred to v2 pending legal review).
- **No unauthorized scraping or CAPTCHA/WAF circumvention** of e-commerce or Indian maker sites.
- **No automated purchasing bots** or checkout automation on third-party sites.
- **No synthetic student testimonials** or LLM-generated fake seed reviews presented as real student feedback.
- **No unverified medical/safety certification claims** for PPE/lab safety equipment (only link verified manufacturer datasheet standards such as EN/ANSI/IS specs).
