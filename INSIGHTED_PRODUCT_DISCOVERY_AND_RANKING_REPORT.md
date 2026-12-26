# InsightEd — Product Discovery, Generation Preservation, Ranking & Image Fallback Report

**Date:** 2026-12-26  
**Branch:** `feat/open-world-discovery` (latest pass built on `834b76c690a0bf86076eae3039a2c93b10cd02ca`)  
**Main Baseline:** `50bcea1f9835241dc68892ef28e39f25b1f2af65` (untouched)

---

## 1. Root Causes Found & Fixed

1. **Cross-family specification contamination (188 rows across 12 products):**
   - `ASUS Vivobook 15` (`Standard Config`) carried `AMD Ryzen AI 9 HX 370` + `NVIDIA GeForce RTX 5080 Laptop` specs sourced from a `ROG Zephyrus G14 2025` review URL, causing it to rank `#2` (`fit=86.7`) for lightweight gaming queries.
   - Similar cross-line spec leaks affected `ASUS ProArt GR1X Mini`, `Dell Inspiron 14`, `Dell Latitude 5440`, `ASUS ProArt GR1X 64GB`, `ASUS Zenbook DUO`, `ASUS ROG Zephyrus Duo`, `Acer Travellite`, `Lenovo LOQ`, `ASUS Zenbook A16`, `ASUS Zenbook 14`, and `Lenovo Legion 5`.
   - **Fix:** Deleted all `188` cross-family contaminated `product_specifications` rows while preserving legitimate specs and provenance.
2. **Non-laptops miscategorized under `laptops-workstations`:**
   - **Fix:** Created `monitors-displays` and `mini-pcs-desktops` categories (additive, no schema change) and reclassified `3` monitors (`asus-rog-strix-xg259qnsr-ace`, `asus-rog-strix-oled-xg32uqwms`, `asus-rog-strix-oled-xg27aqdmes`) and `2` mini-PCs (`asus-proart-gr1x-mini`, `asus-proart-gr1x-64gb`).
   - **Result:** `non_laptop_leaks = 0` across all 6 live benchmark queries.
3. **Missing `generation_year` values:**
   - **Fix:** Recovered `11` genuine `generation_year` values strictly from family-matching Notebookcheck provenance URLs (`2020`–`2026`). Unverified variants remain `NULL`.
4. **Workload-suitability & heavy-chassis mismatch guards (`ranking.py`):**
   - When a user explicitly requests a GPU-intensive workload (`gaming`, `ml_ai`, `cad_3d`), integrated-only GPUs (`gpu_compute < 45`) are placed in Tier 2 with an explicit tradeoff instead of inflating via denominator renormalization.
   - When a user explicitly requests `lightweight`, verified heavy chassis (`weight_kg > 2.3`) are placed in Tier 2 with an explicit tradeoff instead of beating portable options.
   - Pure suitability `match_score` remains independent of brand, release year, evidence volume, and budget presence.
5. **Brand concentration streaks (`ranking.py`):**
   - Symmetric, brand-neutral diversity guard expanded to `top_window=10` (tier- and score-band-gated, no 1-per-brand quota, disabled for brand-specific queries).
6. **3-tier product image fallback (`orchestrator.py`, `product-image.ts`, `unified-product-card.tsx`, `products/[slug]/page.tsx`):**
   - Exact verified photo → verified same-product family photo (`Family photo`) → 6 varied local studio SVGs (`Representative image`) with `onError` chaining.
   - Redis query cache bumped to `cache:owd:query:v8:{intent.query_hash}`.

---

## 2. Live 6-Query Ranking Benchmark (Post-Fix)

| Query | Max Brand Streak (Top 10) | Distinct Brands (Top 10) | Non-Laptop Leaks | Generations Present | Top-3 Results |
|---|---:|---:|---:|---|---|
| `gaming laptop with good display light weight and programming oriented under 2 lakhs` | **`2`** | `6` | **`0`** | `2021`, `2024`, `2025`, `2026` | 1. `ASUS ROG Zephyrus G14` (`88.7`, GPU `82`) · 2. `ASUS ROG Strix G16` (`87.0`, GPU `92`) · 3. `Apple MacBook Pro 14` (`84.7`, `₹1,98,300`) |
| `Programming laptop, lightweight, good display.` | **`2`** | `7` | **`0`** | `2020`, `2022`, `2023`, `2024`, `2025`, `2026` | 1. `Lenovo IdeaPad Pro 5` (`89.5`, `₹98,108`) · 2. `ASUS ROG Strix G16` (`87.6`) · 3. `Apple MacBook Pro 14` (`87.5`) |
| `Programming laptop, lightweight, under ₹90,000, good display.` | **`1`** | `7` | **`0`** | `2020`, `2021`, `2026` | 1. `ASUS Zenbook A16` (`86.7`, unpriced) · 2. `Dell XPS 14` (`83.7`, unpriced) · 3. `Acer Swift Go 14` (`83.4`, unpriced) |
| `Programming laptop, lightweight, under ₹1.5 lakh, good display.` | **`2`** | `6` | **`0`** | `2020`, `2021`, `2022`, `2024`, `2026` | 1. `Lenovo IdeaPad Pro 5` (`89.5`, `₹98,108`) · 2. `Lenovo Yoga 7 14` (`87.5`, `₹1,48,700`) · 3. `ASUS Zenbook A16` (`86.7`) |
| `Gaming laptop RTX 4060.` | **`2`** | `7` | **`0`** | `2023`, `2024`, `2025`, `2026` | 1. `ASUS ROG Zephyrus Duo` (`89.7`, GPU `88`) · 2. `ASUS ROG Strix G16` (`89.5`, GPU `92`) · 3. `MSI Stealth 16` (`88.5`, GPU `98`) |
| `ASUS ROG Zephyrus G14` (brand-specific) | `10` (expected) | `1` (Asus) | **`0`** | `2024`, `2025`, `2026` | All Zephyrus G14 variants preserved (`99.3`) |

---

## 3. Quality Gates & Browser Verification

- **Backend:**
  - `ruff check`: `All checks passed!`
  - `mypy --strict` (`ranking.py`, `orchestrator.py`): `Success: no issues found in 2 source files`
  - `pytest` (7 suites including `test_unified_discovery_regression.py` — **no assertions removed!**): **`46 passed in 10.63s`**
- **Frontend:**
  - `eslint .`: `0` errors (`1` pre-existing `<img>` warning)
  - `tsc --noEmit`: `0` errors
  - Vitest: **`14/14` test files, `41/41` tests passed**
  - Docker `next build`: **`36/36` routes**
- **Headless Chromium Image Fallback (`insighted-platform-discovery-browser:latest`):**
  - `/discover?q=Programming+laptop+lightweight+good+display`: `imgs=46`, **`broken=0`**, `local_fallbacks=11`, `rep_badge=True`, `fam_badge=True`
  - `/discover?q=ASUS+ROG+Zephyrus+G14`: `imgs=22`, **`broken=0`**, `local_fallbacks=2`, `rep_badge=True`, `fam_badge=True`
  - `/products/lenovo-ideapad-pro-5?budget=120000`: `imgs=1`, **`broken=0`**, `local_fallbacks=1`, `rep_badge=True`
  - `PAGE_ERRORS: []`, `HTTP_5XX: []`, **`IMAGE_FALLBACK_E2E=PASS`**

---

## 4. Remaining Limitations

- **Unverified weights on some gaming laptops:** A few gaming laptops (`ASUS ROG Strix G16`, `MSI Katana 15`) have `weight_kg = NULL` in PostgreSQL; once weight specs are ingested from authorized sources, the `> 2.3 kg` lightweight guard will apply to them automatically.
- **No ground-truth human NDCG labels yet:** Because InsightEd intentionally avoids fabricating relevance judgments, ranking quality is validated via objective workload/spec/budget invariants, live top-K inspection across 6 query types, and elimination of confirmed spec/category bugs.
- **Missing `generation_year` on older unlabelled imports:** `345/419` variants remain `NULL` where source pages/URLs do not publish an explicit model year.
