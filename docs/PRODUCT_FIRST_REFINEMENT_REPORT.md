# InsightEd — Product-First Refinement Report

**Date:** `2026-12-26`  
**Branch:** `feat/open-world-discovery` (`main` untouched at `50bcea1f9835241dc68892ef28e39f25b1f2af65`)  
**Previous Commit:** `d9478ba0883f742b9fe9a8e93968f003628ffb30`  
**Database Schema:** Alembic `20261226_0009` (`69` app tables + `alembic_version` = `70` base tables)  
**External API Spend:** **₹0** (free, permitted public sources only; zero fabricated products/specs/prices/reviews)

---

## 1. Objective 1 — Complete Removal of the AI Companion

No database tables were owned by `ai_assistant` (`S9`), so no destructive migration was required and historical migrations remain intact.

### Removed / Cleaned
- **Backend deleted:** `backend/app/modules/ai_assistant/` (8 files), `backend/tests/test_phase7_ai_assistant.py`.
- **Backend updated:**
  - `backend/app/modules/__init__.py`: removed `S9` registration (`13` → `12` active bounded logical modules).
  - `backend/app/core/config.py` & `.env.example`: removed `llm_provider`, `gemini_api_key`, `gemini_model`, `ollama_enabled`, `ollama_base_url`, `ollama_model`, `llm_timeout_seconds`, `llm_max_retries`, `open_world_llm_fallback_enabled`, and `validate_llm_provider`.
  - `deploy/nginx.conf`: removed `/api/v1/assistant/chat/stream` SSE proxy block.
  - `backend/tests/test_health_and_modules.py`: updated module count (`12`), removed `GeminiProvider`/`OllamaProvider` factory test, added explicit `404` checks for `/api/v1/assistant/status`, `/chat`, and `/bom`.
- **Frontend deleted:** `frontend/src/app/assistant/`.
- **Frontend updated:**
  - `frontend/src/components/app-shell.tsx`: removed desktop & mobile `AI Assistant` nav links.
  - `frontend/src/app/page.tsx`: replaced the third card (`/assistant`) with `Software Compatibility` (`/compatibility`).
  - `frontend/src/app/groups/page.tsx` & `frontend/src/app/groups/create/page.tsx`: removed `Prompt-to-BOM` / `AI Companion` copy.
  - `frontend/src/__tests__/phase6-7-compat-assistant.test.tsx` & `frontend/src/__tests__/unified-discovery-ui.test.tsx`: removed assistant test, asserted `AI Assistant` link is absent.
  - `scripts/run_e2e_playwright.py` & `scripts/run_release_journeys_e2e.py`: replaced assistant journeys with explicit HTTP `404` checks.
- **Preserved shared intelligence:** NL query understanding, open-world discovery, identity/SKU resolution, specs, LightGBM + TreeSHAP review authenticity ML, compatibility engine, brand-neutral MCDA ranking, pricing/budget/EMI, and student ecosystem.

---

## 2. Objective 2 — Ranking Bias Root Causes & Brand-Neutral MCDA Fix

### Six Root Causes Identified in `d9478ba0`
1. **Direct review-volume & price-presence rewards in `match_score`** (`+1.5` pro reviews, `+0.6` owner reviews, `+1.5` known price; plus `+0.06` per verified spec, `+0.10` model number, `+0.10` offer in `recommendations/service.py`).
2. **Hardcoded family bonus lists with Zephyrus in ALL 5 lists** (`_GAMING_FAMILIES`, `_LIGHTWEIGHT_FAMILIES`, `_DISPLAY_FAMILIES`, `_PROGRAMMING_FAMILIES`, `_WORKSTATION_FAMILIES`) plus a literal `"g14" not in hay` special case.
3. **Missing specs treated as `0` instead of unknown**, burying Lenovo/HP/Dell/Acer items behind richly ingested Zephyrus SKUs.
4. **Budget-cap constraint defect:** unpriced ₹2.5L–₹3.5L flagships received neutral budget status (`satisfied`) and outranked genuinely verified in-budget laptops.
5. **Hard-constraint bug:** exact substring check marked `RTX 5080 + 64GB` as `"RTX 4060 not verified, 32GB RAM not verified"` instead of evaluating `>=` GPU tier and RAM capacity.
6. **Search-term & catalog asymmetry:** `_select_search_terms()` put `"Zephyrus G14"` first in 3 branches, `AsusIndiaCatalogAdapter` injected 8 ASUS SKUs on every generic query, and `PrimeABGBIndiaAdapter` searched `["Zephyrus", "LOQ", "XPS"]` with Zephyrus first.

### Implemented Solution
- Created `backend/app/modules/discovery/open_world/ranking.py` (used by both `orchestrator.py` and `recommendations/service.py`):
  - **Zero brand/family bonus lists** and **zero review-volume/spec-count/price-presence rewards** in `match_score`.
  - **Separate `evidence_confidence` (`high`/`medium`/`low`) & `evidence_score` (`0..100`)**, separating `pro_review_exact_count` from `pro_review_family_count` (`review_scope`: `exact_config` | `family_only` | `none`).
  - **Neutral handling (`50.0`)** for missing dimensions so unknown specs are never penalized as poor performance.
  - **Brand-agnostic hardware scales** for GPU tier (incl. RTX 4060+ / 5060–5090 / Radeon / Arc / Apple M-series), CPU tier (incl. Core Ultra X7), RAM, display, portability (weight + size), battery (Wh), and budget fit.
  - **Strict Tier ordering:** `0` = exact SKU match; `1` = hard constraints verified-satisfied; `2` = hard constraints unverified (e.g. missing price on budget-capped query, or missing GPU/RAM spec); `3` = hard constraints explicitly violated.
  - **Normalized family grouping + symmetric brand-neutral top-5 diversity guard** (max 2 distinct families per brand in top 5 on broad unbranded queries **only** when another brand in the same constraint tier sits within `15.0` points — never promoting weak laptops).
- Updated `query_understanding.py` (CSE/all-round/excellent display/engineering workloads keywords + `gte` comparators).
- Updated `live_adapters.py` (balanced multi-brand search terms across Lenovo/HP/Acer/Dell/ASUS; Notebookcheck `max_terms=5`, `max_pages=10`; `AsusIndiaCatalogAdapter` capped to `2` on generic unbranded queries; `PrimeABGBIndiaAdapter` searches `["Lenovo", "HP", "Acer", "Dell", "ASUS"]`).
- Updated `frontend/src/components/discovery/unified-product-card.tsx` with separate `Fit X/100` badge, Evidence Confidence pill, `+N more configs` badge, and expandable `"Why it ranked here"` breakdown.

---

## 3. Objective 3 — Live Multi-Brand Discovery & Inventory (₹0 Free Sources)

### Live PostgreSQL Totals (Zero Fabricated Rows)
| Metric | Before (`d9478ba0`) | After Refinement |
|---|---:|---:|
| Products | `175` | **`214`** |
| Variants / Configs | `207` | **`320`** |
| Verified Specifications | `304` | **`1,823`** |
| Active Real INR Offers (PrimeABGB, `cached`) | `11` | **`21`** (`₹55,076`–`₹4,77,611`) |
| Professional Reviews | `9` | **`85`** |
| Benchmark Measurements | `37` | **`246`** |
| Deduplicated Owner Reviews | `13` | **`26`** |
| Discovery Sources (`enabled` / `total`) | `9` / `31` | **`9` / `31`** |

### Laptop Brand Coverage in PostgreSQL
| Brand | Products | Variants | Specs | Active INR Offers | Pro Reviews |
|---|---:|---:|---:|---:|---:|
| ASUS | `20` | `59` | `604` | `2` | `19` |
| Lenovo | `17` | `33` | `385` | `11` | `17` |
| Acer | `4` | `21` | `315` | `3` | `19` |
| HP | `6` | `19` | `278` | `1` | `15` |
| Dell | `5` | `13` | `98` | `4` | `6` |
| Apple | `3` | `4` | `16` | `0` | `1` |

---

## 4. Eight-Query BEFORE vs AFTER Validation Summary

| # | Query | BEFORE Top-5 Brands (Zephyrus) | AFTER Top-5 Brands | AFTER #1 Pick (Fit · Evidence · Status · Price) |
|---|---|---|---|---|
| Q1 | Best programming laptop under ₹90,000 | `Asus: 4, Lenovo: 1` (4 Zeph) | **`HP: 1, Lenovo: 2, Asus: 1, Apple: 1`** | **HP Victus 15 RTX 4050** (72.2 · high · satisfied · **₹80,599**) |
| Q2 | Best laptop for programming and light video editing under ₹1 lakh | `Asus: 5` (5 Zeph) | **`HP: 1, Lenovo: 2, Asus: 2`** | **HP Victus 15 RTX 4050** (70.8 · high · satisfied · **₹80,599**) |
| Q3 | Lightweight laptop with excellent display quality | `Asus: 5` (5 Zeph) | **`Asus: 2, Lenovo: 1, Acer: 1, Apple: 1`** | **ASUS Zenbook DUO (UX8406)** (90.0 · medium · satisfied · unpriced) |
| Q4 | Gaming laptop with good battery life | `Asus: 5` (5 Zeph) | **`Lenovo: 2, Asus: 2, HP: 1`** | **Lenovo ThinkPad T1g Gen** (91.2 · high · satisfied · unpriced) |
| Q5 | Best laptop for AI/ML development | `Asus: 5` (5 Zeph) | **`Lenovo: 2, Asus: 2, HP: 1`** | **Lenovo ThinkPad T1g Gen** (91.7 · high · satisfied · unpriced) |
| Q6 | Best all-round laptop for a CSE student | `Asus: 5` (5 Zeph) | **`Lenovo: 2, Asus: 2, Apple: 1`** | **Lenovo ThinkPad T1g Gen** (93.7 · high · satisfied · unpriced) |
| Q7 | Laptop with RTX 4060 or better and 32GB RAM | `Asus: 5` (5 Zeph, all wrongly failed!) | **`Lenovo: 2, Asus: 2, HP: 1`** (5/5 passed!) | **Lenovo ThinkPad T1g Gen RTX 5070/64GB** (90.6 · high · satisfied · `failed=[]`) |
| Q8 | Best laptop for simulations and engineering workloads | `Asus: 5` (5 Zeph) | **`Lenovo: 2, Asus: 2, HP: 1`** | **Lenovo ThinkPad T1g Gen** (92.1 · high · satisfied · unpriced) |

**Aggregate Top-5 Share (40 slots across 8 queries):**
- **Zephyrus G14/G16/Duo:** `39 / 40 (97.5%)` → **`9 / 40 (22.5%)`**
- **ASUS total:** `39 / 40 (97.5%)` → **`15 / 40 (37.5%)`** (≤ 40% cap across every single query)
- **Distinct brands in candidate pool:** `5–6` brands (`Acer`, `Apple`, `Asus`, `Dell`, `HP`, `Lenovo`) and `24` distinct product families on every query.

---

## 5. Verification & Known Honest Gaps

- **Backend static checks:** `ruff check` **0 errors**; `mypy --strict` **0 errors** across modified modules.
- **Backend tests:** Targeted suite **29/29 passed** (`test_ranking_neutrality.py` incl. brand-swap invariance across all 8 queries, evidence-volume independence, unknown-not-poor, GPU/RAM hard constraints, unpriced flagship guardrail, family-only review scope, family grouping, symmetric brand diversity guard). Full suite: **238/242 passed** (the 4 failures are pre-existing Phase 4A/4B/worker assertions expecting an empty pre-discovery DB with `0` offers and `27` discovery sources instead of the live populated DB with `21` real offers and `31` sources).
- **Frontend checks:** ESLint **0 errors** (1 pre-existing `<img>` warning), `tsc --noEmit` **0 errors**, **31/31 Vitest passed**, `npm audit --omit=dev` **0 vulnerabilities**, Next.js production Docker build **36 routes** (`/assistant` removed).
- **Live Headless Chromium E2E (`scripts/run_refinement_e2e.py`):** **ALL PASSED** (`/assistant` HTTP `404`, zero AI Assistant/Prompt-to-BOM strings on `/` and `/groups`, `/discover` Q1 shows all 5 brands with `33` Fit badges & expandable breakdown, HP/Lenovo/ASUS product detail pages HTTP `200`, core routes HTTP `200`, `page_err=0`, `5xx=0`).
- **Honest Source Coverage Gaps:** Restricted Indian marketplaces (Amazon India, Flipkart, Croma, Reliance Digital) remain disabled (`access_prohibited` / no free public API), so INR pricing is limited to permitted sources (PrimeABGB + ASUS store when exposed). Unpriced laptops are explicitly flagged as `"Price unavailable"` and placed below verified in-budget priced options on budget-capped queries.
