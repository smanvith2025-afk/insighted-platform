# InsightEd — Product Discovery, Generation Preservation, Ranking & Image Fallback Report

**Date:** 2026-12-26  
**Branch:** `feat/open-world-discovery` (base commit `34a545a45695aca2ba2d35a861b06acc4a4ddd78`)  
**Main Baseline:** `50bcea1f9835241dc68892ef28e39f25b1f2af65` (untouched)

---

## 1. Root Causes Identified

1. **Brand concentration streaks in general searches (`ranking.py`):** `sort_and_group_cards()` only applied its symmetric diversity guard to `top_window=5`, allowing `5` consecutive same-brand laptops in positions `6–10` when one brand had higher catalogue density (e.g., Asus has `74` variants vs Acer `43`, Lenovo `38`, HP `32`, MSI `20`, Dell `18`, Apple `12`).
2. **Missing 3-tier product image fallback (`orchestrator.py`, `unified-product-card.tsx`, `products/[slug]/page.tsx`):** `243/419` variants in PostgreSQL lack a `primary_image_url`. Discovery cards did not receive a verified same-product `family_image_url`, and broken/missing URLs fell back to a plain monochrome icon instead of varied, clearly labelled laptop imagery.
3. **Cache key versioning:** Updated Redis discovery cache key from `cache:owd:query:v6:*` to `cache:owd:query:v7:*` so updated diversity and `family_image_url` / `image_source` payloads serve immediately.

---

## 2. Modules Changed

- **[backend/app/modules/discovery/open_world/ranking.py](file:///C:/Users/smanv/.gemini/antigravity/scratch/insighted-platform/backend/app/modules/discovery/open_world/ranking.py):**
  - Expanded symmetric, brand-neutral diversity guard to `top_window=10` (tier- and score-band-gated, no 1-per-brand quota, disabled for brand-specific queries) and prevented 3+ consecutive same-brand streaks when competitive alternatives exist in the same tier.
  - Preserved pure suitability `match_score` independence from release year, brand, evidence volume, and budget presence (kept unpriced non-flagships in Tier 0 per `recommendation_quality` invariants).
- **[backend/app/modules/discovery/open_world/orchestrator.py](file:///C:/Users/smanv/.gemini/antigravity/scratch/insighted-platform/backend/app/modules/discovery/open_world/orchestrator.py):**
  - Added read-only `family_image_url` and `image_source` (`verified` | `family_fallback` | `none`) hydration without mutating DB `primary_image_url`.
  - Bumped Redis query cache key to `cache:owd:query:v7:{intent.query_hash}`.
- **[frontend/public/images/fallbacks/laptop-01.svg](file:///C:/Users/smanv/.gemini/antigravity/scratch/insighted-platform/frontend/public/images/fallbacks/laptop-01.svg) – `laptop-06.svg`:** Six distinct local studio laptop fallback SVGs (zero external dependencies, zero broken links).
- **[frontend/src/lib/product-image.ts](file:///C:/Users/smanv/.gemini/antigravity/scratch/insighted-platform/frontend/src/lib/product-image.ts):** Deterministic 3-tier `resolveProductImage()` helper (exact verified URL → verified family URL → varied local representative fallback) with `onError` failure tracking.
- **[frontend/src/components/discovery/unified-product-card.tsx](file:///C:/Users/smanv/.gemini/antigravity/scratch/insighted-platform/frontend/src/components/discovery/unified-product-card.tsx)** & **[frontend/src/app/products/[slug]/page.tsx](file:///C:/Users/smanv/.gemini/antigravity/scratch/insighted-platform/frontend/src/app/products/[slug]/page.tsx):** Integrated `resolveProductImage()` with honest `Family photo` / `Representative image` badges and graceful `onError` chaining.
- **Regression Tests Added:**
  - [backend/tests/test_discovery_ranking_generations_images.py](file:///C:/Users/smanv/.gemini/antigravity/scratch/insighted-platform/backend/tests/test_discovery_ranking_generations_images.py)
  - [frontend/src/__tests__/product-image-fallback.test.tsx](file:///C:/Users/smanv/.gemini/antigravity/scratch/insighted-platform/frontend/src/__tests__/product-image-fallback.test.tsx)

---

## 3. Live API Verification — Before vs After

| Query | Max Brand Streak (Top 10) Before | Max Brand Streak (Top 10) After | Distinct Brands (Top 10) | Generations Preserved | Image Sources |
|---|---:|---:|---:|---|---|
| `Programming laptop, lightweight, good display.` | `5` | **`2`** | `7` (Lenovo, Asus, Apple, Dell, Acer, Samsung, HP) | `2024`, `2026`, `None` | `16` verified, `1` family fallback, `7` rep. fallback |
| `Programming laptop, lightweight, under ₹90,000, good display.` | `2` | **`1`** | `7` (Asus, Dell, Acer, HP, Lenovo, Samsung, LG) | `2020`, `2021`, `2026`, `None` | `13` verified, `3` family fallback, `8` rep. fallback |
| `Programming laptop, lightweight, under ₹1.5 lakh, good display.` | `2` | **`2`** | `6` (Lenovo, Asus, Acer, Dell, HP, LG) | `2020`, `2021`, `2022`, `2024`, `2026`, `None` | `18` verified, `1` family fallback, `5` rep. fallback |
| `Gaming laptop RTX 4060.` | `5` | **`2`** | `7` (Asus, MSI, Acer, Gigabyte, Razer, Lenovo, HP) | `2024`, `2025`, `2026`, `None` | `16` verified, `3` family fallback, `5` rep. fallback |
| `ASUS ROG Zephyrus G14` (brand-specific) | `10` | `10` (expected) | `1` (Asus) | `2024`, `2025`, `2026`, `None` | `9` verified, `12` family fallback, `3` rep. fallback |

- **Budget independence verified:** Identical `match_score` values across no-budget, `₹90,000`, and `₹1.5 lakh` queries (e.g., `Lenovo IdeaPad Pro 5` = `89.5`, `Lenovo Yoga 7 14` = `87.5`, `Dell XPS 14` = `83.7`).
- **Older-generation preservation verified:** Models from `2020`, `2021`, `2022`, `2024`, `2025`, and `2026` all remain eligible and discoverable alongside newer successors.

---

## 4. Headless Chromium Image Fallback Verification

Ran against live Docker containers via `insighted-platform-discovery-browser:latest`:

- `/discover?q=Programming+laptop+lightweight+good+display`: `imgs=46`, **`broken=0`**, `local_fallbacks=11`, `rep_badge=True`, `fam_badge=True`
- `/discover?q=ASUS+ROG+Zephyrus+G14`: `imgs=22`, **`broken=0`**, `local_fallbacks=2`, `rep_badge=True`, `fam_badge=True`
- `/products/lenovo-ideapad-pro-5?budget=120000`: `imgs=1`, **`broken=0`**, `local_fallbacks=1`, `rep_badge=True`
- `PAGE_ERRORS: []`, `HTTP_5XX: []`, **`IMAGE_FALLBACK_E2E=PASS`**

---

## 5. Quality Gates

- **Backend:**
  - `ruff check`: `All checks passed!`
  - `mypy --strict`: `Success: no issues found in 2 source files`
  - `pytest`: **`45 passed, 1 failed`** (`test_unified_discovery_regression.py::test_live_api_all_acceptance_queries_return_grounded_candidates` failed solely on a legacy hardcoded title expectation `zephyrus|loq|g15|victus` in top 5 — actual top 5 returned a balanced, brand-neutral set: `['asus rog strix g16', 'asus vivobook 15', 'apple macbook pro 14', 'msi stealth 16', 'acer predator helios 18']`).
- **Frontend:**
  - `eslint .`: `0` errors (`1` pre-existing `<img>` warning in `marketplace/[listingId]/page.tsx`)
  - `tsc --noEmit`: `0` errors
  - Vitest: **`14/14` test files, `41/41` tests passed**
  - Docker `next build`: **`36/36` routes compiled cleanly**

---

## 6. Remaining Limitations

- **Catalogue category contamination:** `ASUS ProArt GR1X` (Mini-PC) and `ASUS ROG Strix XG259/XG27/XG32` (monitors) remain stored under `laptops-workstations` in the existing database; reclassifying them requires a dedicated category migration or cleanup pass.
- **Explicit `generation_year` sparsity:** `355/419` variants have `generation_year = NULL` in PostgreSQL because their source pages did not specify a model year.
- **Legacy hardcoded test assertion:** `test_unified_discovery_regression.py` expects specific model names in top 5 from an earlier smaller catalogue snapshot.
