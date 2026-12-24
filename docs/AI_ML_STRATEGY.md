# InsightEd — AI / ML Strategy & Explainability Architecture

## 1. Core Architectural Principle: Right Tool for Each Job

InsightEd strictly separates **language understanding/explanation**, **deterministic engineering rules**, and **measurable ML/ranking decisions**:

| Responsibility | Engine | Reason |
|----------------|--------|--------|
| Natural-language query parsing & spec analogies | **LLM (`LLMProvider`)** | Flexible language comprehension; strict JSON output schema |
| Review authenticity risk scoring | **LightGBM + Calibration + SHAP** | Fast CPU inference, calibrated probabilities, exact Shapley attributions |
| Duplicate/near-duplicate & contradiction review signals | **TF-IDF baseline; compact PyTorch embeddings if proven better** | Justified only by measurable offline eval gain |
| Product ranking & alternative selection | **Configurable Multi-Criteria Decision Analysis (MCDA)** | Transparent, auditable weights; zero hidden black-box bias |
| Electrical & software compatibility | **Deterministic Python constraint solver** | 0% hallucination tolerance — wrong voltage fries boards |
| Lifespan estimation | **Survival / empirical category-range model** | Honest ranges + sample-size disclosure |
| Final fact checking before UI display | **Post-generation numeric & citation verifier** | **Never lets an LLM invent specs or prices** |

---

## 2. AI & ML Processing Pipeline Diagram

```mermaid
flowchart LR
    subgraph Reviews["Review Intelligence (S5)"]
        RIn["4-Tier Compliant Inputs (Verified Student, User Audit, Offline Datasets)"]
        RClean["Cleaning, Deduplication & Source Partitioning"]
        RFeat["Multi-Signal Feature Extraction (Linguistic, Burst, Credibility, Similarity)"]
        RModel["Calibrated LightGBM Classifier"]
        RSHAP["SHAP TreeExplainer"]
        ROut["likely_genuine / suspicious / insufficient_evidence + Confidence + Drivers"]
    end

    subgraph Rank["Recommendation Engine (S8)"]
        Cand["Candidate Variants"]
        Gate["Hard Gates (Budget Cap, Compatibility, Stock)"]
        MCDA["Configurable MCDA Scorer + Uncertainty Penalty"]
        Expl["9-Field Structured Explanation"]
    end

    subgraph Assist["Grounded AI Assistant (S9)"]
        Q["Student Query"]
        San["Prompt-Injection Sanitizer"]
        Tools["Allowlisted Read-Only DB Tools"]
        LLM["LLMProvider (Gemini / OpenAI / Ollama)"]
        Ver["Numeric & Citation Verifier"]
    end

    RIn --> RClean --> RFeat --> RModel --> RSHAP --> ROut
    ROut --> MCDA
    Cand --> Gate --> MCDA --> Expl
    Q --> San --> LLM
    LLM <--> Tools
    Expl --> Tools
    LLM --> Ver
```

---

## 3. Review Intelligence System (Module 3)

### 3.1 4-Tier Compliant Review Architecture
Because official Amazon Creators API omits review text and unauthorized scraping violates ToS/anti-bot rules:
1. **Tier 1 (Primary Live Source)**: First-party **Verified Student Reviews & Long-Term Usage Reports** submitted natively on InsightEd (tagged with college verification status, branch, semester, months owned).
2. **Tier 2 (On-Demand Audit)**: **User-Submitted Review Audit** — students paste public review text or review batches into `/products/[slug]/reviews` for instant signal analysis and pros/cons extraction.
3. **Tier 3 (Offline ML Training Only)**: Public academic datasets (e.g., McAuley Lab Amazon Reviews 2023, peer-reviewed deceptive opinion spam corpora) used **strictly for offline model training, calibration, and benchmarking** — **never rendered as live product reviews in InsightEd**.
4. **Tier 4 (Optional Paid Connector, Disabled by Default)**: Pluggable adapter interface for licensed third-party review APIs (e.g., Rainforest API / Outscraper), disabled until legal/ToS review and budget approval.

### 3.2 Five Distinct Review Source Categories
All reviews are partitioned and weighted separately:
1. `verified_student` — Highest domain relevance; verified `.ac.in`/ID + academic context.
2. `expert` — Independent engineering publications/lab teardown benchmarks.
3. `general_customer` — Verified-purchase public consumer reviews (when legally sourced/audited).
4. `marketplace` — Unverified third-party marketplace text.
5. `manufacturer` — Claims/marketing blurbs (**excluded from student sentiment scores**).

### 3.3 Multi-Signal Feature Vector
1. **Text & Linguistic Signals**: Type-token lexical diversity, exclamation/superlative density, specificity score (presence of quantitative/measurement/failure tokens like `mA`, `mm`, `thermal`, `hinge`, `months`), extreme-sentiment-vs-detail ratio.
2. **Repetition & Semantic Similarity**: Near-duplicate Jaccard / TF-IDF cosine similarity across reviews for the same variant; template-phrase cluster count. Compact PyTorch `all-MiniLM-L6-v2` embeddings enabled **only if** ablation proves ≥ +0.03 PR-AUC gain over TF-IDF.
3. **Temporal & Rating Distribution Signals**: Review arrival burstiness (Kolmogorov-Smirnov / rolling window spike vs baseline), bimodal rating skew (extreme 1★/5★ spike lacking 2★–4★ middle).
4. **Reviewer & Source Credibility** *(only where data exists; never imputed as negative if missing)*: Verified-purchase flag, source base trust weight, account age/breadth, review frequency spike.
5. **Contradiction & Long-Term Ownership Signals**: Mismatch between star rating and body polarity; Day-1 vs ≥ 6-month sentiment divergence.

### 3.4 Classification Labels, Safeguards & Epistemic Humility
- **Sanctioned Output Classes ONLY**:
  - `likely_genuine`
  - `suspicious`
  - `insufficient_evidence` (triggered whenever text is too short `<15 tokens`, metadata is sparse, or calibrated probability sits in the abstention band `[0.38, 0.62]`).
- **Anti-Bias Safeguard (Positive Reviews)**: A concise enthusiastic 5-star review is **never** labeled `suspicious` based on rating polarity alone. Training loss & threshold tuning explicitly penalize false-positive flagging of verified positive reviews (target FPR ≤ 8%).
- **SHAP Explanations**: Computed via exact **`shap.TreeExplainer`** over the LightGBM model. Every assessment stores top-5 contributing features (direction + plain-language translation, e.g., `"High cross-review phrase similarity (+0.19 risk)"`). **No decorative SHAP charts on heuristic rules.**
- **Mandatory Epistemic Disclaimer**: *"Statistical risk indicators highlight patterns associated with incentivized or low-credibility text. They are NOT proof that any individual review is fake or paid."*

---

## 4. Configurable Multi-Criteria Recommendation & Ranking Engine (S8)

### 4.1 Hard Gating (Applied Before Scoring)
1. Variant must match category & mandatory compatibility floor (e.g., CUDA requirement or 3.3V sensor logic).
2. Primary list filters `TAC <= budget_cap` (when TAC is known); items up to +10% appear separately in `stretch_options`.
3. Discontinued/out-of-stock items are excluded from primary picks and trigger #47 substitute lookup.

### 4.2 Default Configurable Weights (Documented & User-Editable)

| Criterion | Balanced (Default) | Budget-First | Longevity / Durability | Performance / Lab |
|-----------|-------------------|--------------|------------------------|-------------------|
| Academic Relevance (Course/Branch fit) | 0.22 | 0.20 | 0.18 | 0.20 |
| Spec Fit & Compatibility Margin | 0.18 | 0.14 | 0.16 | 0.28 |
| Total Acquisition Cost (TAC) & Budget Fit | 0.18 | 0.34 | 0.12 | 0.10 |
| Review Credibility (Genuine-weighted) | 0.14 | 0.10 | 0.14 | 0.14 |
| Reliability & Durability Evidence | 0.12 | 0.08 | 0.26 | 0.12 |
| Availability & Seller Reliability | 0.08 | 0.08 | 0.08 | 0.08 |
| Evidence Quality & Freshness | 0.08 | 0.06 | 0.06 | 0.08 |
| **Sum** | **1.00** | **1.00** | **1.00** | **1.00** |

*Rationale*: Academic relevance, spec fit, and TAC dominate because InsightEd serves budget-constrained engineering students; explicit evidence-quality weight prevents thinly reviewed hyped products from outranking well-documented reliable gear.

### 4.3 Avoiding False Precision
- Raw weighted sums (`0.0–1.0`) are converted to **banded tiers** (`Strong Fit`, `Good Fit`, `Conditional Fit`, `Stretch / Limited Fit`) alongside uncertainty bands (`High Confidence`, `Moderate Confidence`, `Low Confidence — Sparse Data`).
- Missing sub-scores are **never silently treated as 0 or 1**; they widen uncertainty and trigger explicit data-limitation notes.
- Every recommendation stores a `recommendation_explanations` record containing all 9 mandatory explanation fields defined in [PRD.md](./PRD.md).

---

## 5. Deterministic Engineering Compatibility Engine (S7)

### 5.1 Hardware & Electrical Constraints
- **Voltage Tolerance**: Verify `source.supply_min_v <= rail_v <= source.supply_max_v` and `sensor.logic_high_v <= mcu.pin_max_v` (catches 5V HC-SR04 Echo → 3.3V ESP32 GPIO damage; auto-suggests voltage divider or bidirectional logic level shifter).
- **Current Budget**: Sum `max_active_current_ma` of all peripherals + board quiescent draw vs regulator/PSU continuous rating × `0.8` safety derating (and motor stall current × `1.25` vs motor driver peak rating).
- **Bus & Pin Allocation**: Track required `I2C` (check fixed hex address collisions, e.g., dual `0x76` BME280), `SPI` CS pins, `UART` pairs, `PWM`, and `ADC` channels against target MCU pin counts.
- **Physical & Accessory Rules**: Auto-inject USB data cables (distinguish charge-only vs data!), breadboards (flag wide 30-pin ESP32 needing split/dual breadboard), jumper gender matching (`M-F` vs `M-M`), Indian plug type (`Type D/M`) for mains tools, and 3D-printer enclosure/filament diameter checks.

### 5.2 Software Compatibility Rules
- Compare structured `software_requirements` profiles (MATLAB, AutoCAD, SolidWorks, ANSYS, KiCad, Android Studio, Docker, PyTorch/CUDA, Vivado) against normalized laptop variant specs (`os`, `cpu_tier`, `ram_gb`, `gpu_vram_gb`, `cuda_capable`, `storage_gb`).
- Output: `meets_recommended | meets_minimum | limited | incompatible` + exact bottleneck fields.

---

## 6. Lifespan & Future Academic Requirement Predictors

- **Lifespan Predictor (#46)**: Uses category survival baselines (e.g., Casio scientific calculator vs budget soldering iron vs gaming laptop battery) updated via Bayesian empirical shrinkage from `student_experiences(months_owned, failure_occurred)`. Always returns a range (`[low_yrs, high_yrs]`), `cost_per_semester`, assumption note, and sample size.
- **Future Academic Predictor (#50)**: Pure deterministic traversal of the student's `courses` DAG for `semester + 1 .. final_semester`, aggregating peak hardware/software needs so freshmen avoid buying undersized laptops or duplicate tools.

---

## 7. LLM Orchestration (`LLMProvider`) & Grounding

- **Supported Providers**:
  - `GeminiProvider` (default — Flash for fast routing/chat, Pro for complex multi-step synthesis; **strictly Paid tier for any user-data flows; free tier only for synthetic non-PII dev tests**).
  - `OpenAIProvider` (optional drop-in via env key).
  - `OllamaProvider` (local zero-cost fallback for offline CI/dev).
- **Strict Grounding Rules**:
  1. LLM outputs **only** structured intents/tool plans first, never raw product prices or specs from parametric memory.
  2. Every factual statement in prose must reference a `[ref:<db_id>]` provided in the context block.
  3. **Post-Generation Numeric Verifier**: Regex/structured parser extracts prices (`₹...`), voltages, currents, RAM/VRAM figures, and IDs from the LLM draft and compares against the exact DB tool payloads. Any mismatch triggers deterministic templated fallback response.
  4. **Prompt-Injection Defense**: Retrieved web/review text is wrapped in clearly delimited untrusted data blocks with instruction-stripping; read-only allowlisted tools prevent state mutation or SQL execution.

---

## 8. Review-Model Datasets, Leakage-Free Splitting & Evaluation Metric Suite

### 8.1 Named Public Offline Training & Benchmark Datasets (Tier 3)

> **Strict Separation Rule**: All Tier 3 datasets below are used **EXCLUSIVELY** for offline model training, probability calibration, ablation testing, and benchmarking. **Zero records from Tier 3 datasets are ever imported into production review tables or displayed as live product reviews.**

| Dataset | Source / Citation | Composition & Scale | Primary Role in InsightEd | Known Caveats / Shift Notes |
|---------|-------------------|---------------------|---------------------------|-----------------------------|
| **McAuley Lab Amazon Reviews 2023** *(sub-domains: `Electronics`, `Industrial_and_Scientific`, `Office_Products`, `Books`)* | UCSD / McAuley Lab (2023) | Verified-purchase vs unverified reviews, star ratings, timestamps, product metadata | Baseline engineering/textbook phrasing, temporal-arrival & rating-distribution priors | Not explicitly labeled fake/genuine; used for unsupervised anomaly baselines & negative distribution calibration |
| **YelpZip & YelpNYC** | Rayana & Akoglu, KDD 2015 | Real-world filtered (suspicious) vs recommended reviews with reviewer, timestamp, and entity graph metadata | Primary supervised benchmark for **behavioral, temporal-burst, and metadata** risk signals | Restaurant domain (not engineering hardware); validates structural/timing features rather than technical nouns |
| **Ott et al. Deceptive Opinion Spam Corpus** | Ott et al., ACL 2011 / 2013 | Balanced gold-standard genuine vs crowdsourced deceptive hotel reviews | Text-only linguistic/specificity feature ablation & calibration check | Small corpus (1,600 reviews); crowdsourced deception differs from incentivized retail spam |
| **Salminen et al. / Kaggle Fake Reviews Dataset (`CG` vs `OR`)** | Salminen et al., 2022 | Computer-generated (`CG`) vs original human (`OR`) retail product reviews | Stress-testing **LLM/template-generated** spam detection & repetition clusters | Synthetic generator style evolves over time; never use alone for production thresholding |
| **Internal Indian Engineering Validation & Adversarial Stress Set** *(Phase 5+)* | Double-blind human-annotated opt-in audit samples + synthetic perturbation suite | Engineering-specific phrasing (`mA`, `VRAM`, `hinge`, `caliper`), injected 5★ bursts, duplicate templates, short genuine 5★ reviews, star-text contradictions | **Authoritative release gate** measuring domain shift, positive-review fairness, and abstention behavior | Built incrementally once Phase 5 begins; never mixes into training fold |

### 8.2 Leakage-Free Evaluation Protocol

1. **Group-Stratified Splits**: Partition train / calibration / validation / test sets grouped by `(product_id, reviewer_id)` so the same product or reviewer never appears across splits (eliminating entity-memorization inflation).
2. **Chronological Holdout**: Maintain a strict forward-time test slice (train on earlier timestamps, evaluate on future timestamps) to quantify temporal drift before release.
3. **Dedicated Calibration Fold**: Fit Platt scaling or isotonic regression **strictly on an unseen calibration fold** (never on training or test folds) before locking the `[0.38, 0.62]` abstention thresholds.
4. **Reproducibility**: Version every dataset snapshot hash, feature pipeline version, random seed, LightGBM hyperparameters, and calibration curve artifact alongside `model_version`.

### 8.3 Review Authenticity Quantitative Metrics & Release Gates

| Dimension | Metric | Release Gate (Phase 5 Exit) | Rationale / Action if Missed |
|-----------|--------|-----------------------------|------------------------------|
| **Discrimination** | `PR-AUC` (suspicious class, imbalanced) | **≥ 0.80** | Primary ranking metric under real class imbalance |
| **Discrimination** | `ROC-AUC` | **≥ 0.85** | Secondary separability check across thresholds |
| **Classification** | `Macro-F1` (non-abstained rows) | **≥ 0.78** | Prevents collapsing onto majority `likely_genuine` class |
| **Probability Calibration** | `10-bin Expected Calibration Error (ECE)` | **≤ 0.06** | Displayed confidence scores must reflect true empirical accuracy |
| **Probability Calibration** | `Brier Score` | **≤ 0.14** | Proper scoring rule penalizing overconfident wrong flags |
| **Selective Abstention** | `Abstention Rate` (`insufficient_evidence`) | **10% – 35%** on sparse/ambiguous sets | Healthy humility without becoming uselessly silent |
| **Selective Accuracy** | `Non-abstained Accuracy` | **≥ 0.86** | High precision on items where platform takes a stance |
| **Anti-Positive-Bias Fairness** | `Genuine 5-star FPR` (flagged `suspicious`) | **≤ 8%** | Prevents punishing authentic enthusiastic owners |
| **Student Domain Fairness** | `Short Genuine Student Review FPR` | **≤ 10%** | Protects terse but genuine hostel/lab reports |
| **SHAP Integrity** | `TreeExplainer Additivity Error` | **`< 1e-5`** | Confirms exact Shapley values sum to model margin |
| **SHAP Determinism** | Repeated runs on fixed fixture | **100% identical** | Auditable, reproducible explanations |
| **SHAP Stability** | `Top-3 Feature Rank Overlap` (minor punctuation/casing edits) | **≥ 0.80** | Prevents erratic explanation flipping |
| **Embedding Ablation Gate** | `all-MiniLM-L6-v2` vs TF-IDF baseline | **Enable ONLY if `ΔPR-AUC ≥ +0.03` & CPU latency `< 50 ms/review`** | Avoids unnecessary PyTorch weight/latency if TF-IDF suffices |

### 8.4 Non-Review Component Benchmarks & Gates

| Component | Dataset / Benchmark | Primary Metric | Acceptance Gate |
|-----------|---------------------|----------------|-----------------|
| **Compatibility Solver** | 25+ golden circuit + 80 software truth-table pairs | Defect Recall | **100% recall** (0 missed critical mismatches) |
| **Query Intent Parser** | 30+ labeled engineering student queries | Slot F1 (category, branch, sem, budget) | **F1 ≥ 0.88** |
| **Grounded Numeric Verifier** | 50 adversarial drafts with altered prices/specs | Hallucination Catch Rate | **100%** catch on altered numbers |
