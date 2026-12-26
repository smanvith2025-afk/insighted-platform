# InsightEd — Review Intelligence, Seller Offers & Price History Recovery Report

**Date:** 2026-12-26  
**Branch:** `feat/open-world-discovery` (from base commit `7d0c0424ac868967cbe4a992d4972decec8d3e3c`)  
**Main Baseline:** `50bcea1f9835241dc68892ef28e39f25b1f2af65` (untouched)

---

## 1. Initial Database Counts & Reconciliation

| Data type | Database records (initial) | Valid linked records | API records (before fix) | UI behavior (before fix) |
|---|---:|---:|---:|---|
| **Professional reviews** | `171` | `171` (`136` variant + `35` product-only across `69` products) | Returned in `professional_reviews[]`, **excluded from `total_reviews_collected` / `deduplicated_review_count` / `exact_config_review_count` / `family_level_review_count`** | Displayed `0` whenever owner `reviews` were absent |
| **Owner reviews** (`reviews`) | `343` | `343` (across `28` of `417` variants) | Returned on those `28` variants | Displayed `0` on the other `389` variants |
| **LightGBM + TreeSHAP assessments** | `343` (`lgbm-salminen-v1-calibrated`: `326` `likely_genuine`, `11` `insufficient_evidence`, `6` `suspicious`) | `343` (`100%` of `reviews`) | Returned via `authenticity_distribution` | Displayed on the `28` variants with owner `reviews` |
| **Topic sentiment** (`review_topic_sentiments`) | `168` | `168` (across `28` variants) | Returned via `topic_sentiments[]` | Empty on `389` variants even when `professional_reviews` existed |
| **Indian seller offers** | `67` (`36` Vishal Peripherals + `31` PrimeABGB) | `67` (`43` `in_stock`, `24` `out_of_stock`; `tax_status=unknown`, `shipping=NULL`, `reliability=NULL`) | `/offers` returned all; `/compare` excluded `24` `out_of_stock` offers | Displayed raw enum codes (`no_eligible_new_offers`, `no_confirmed_shipping_offers`, `insufficient_reliability_evidence`, `budget_not_provided`) |
| **International reference offers** | `129` (Notebookcheck) | `129` (`availability=unknown`, `freshness_tier=stale_gt_7d`) | Returned by `/offers`; excluded from Indian winner cards | Mixed into table, excluded from winners |
| **Price observations** (`price_history`) | `219` (`71` Indian live across `2026-12-25`–`26`; `148` Notebookcheck cached on `2026-12-26`) | `200` valid active (`19` orphaned Notebookcheck rows remained from earlier mismatched-offer cleanup) | Mixed Indian & Notebookcheck rows in default series | Rendered `Insufficient verified price history` with `1` or `0` points |

---

## 2. Root Causes Identified

1. **Professional reviews excluded from trust counters (`backend/app/modules/reviews/service.py`):** `get_variant_reviews_summary()` set `total_reviews_collected = len(reviews)` and `exact_config_review_count = exact_cfg_cnt`, ignoring the `171` linked `professional_reviews`.
2. **Missing topic sentiments on variants with professional reviews:** Only `28` variants had owner `reviews` and `review_topic_sentiments`, leaving `48` variants with real `professional_reviews` (`pros_json`, `cons_json`, `summary`) showing empty topic cards.
3. **Orphaned & mixed `price_history` rows:** Deleting `19` cross-family mismatched Notebookcheck offers earlier had checked `normalization_version LIKE 'nb_intl_%'`, while `record_price_observation_from_offer()` writes `normalization_version = 'v2_4cc'`. Default `GET /variants/{vid}/price-history` also mixed Indian retail and Notebookcheck international reference rows.
4. **Raw enum codes & unforwarded budget param on product detail UI:** `/products/[slug]/page.tsx` did not read `?budget=` from URL search params and rendered raw backend reason enums (`no_eligible_new_offers`, `budget_not_provided`, etc.) directly to users.
5. **Minimal single-point `PriceHistoryChart`:** Variants with 1 genuine snapshot showed only a text message instead of `Latest`, `Min`, `Max`, and `Observed Period` cards with honest source labeling.

---

## 3. Fixes & Recovery Executed

- **[backend/app/modules/reviews/service.py](backend/app/modules/reviews/service.py):** Includes deduplicated `professional_reviews` in `total_reviews_collected`, `deduplicated_review_count`, `exact_config_review_count`, and `family_level_review_count`, while keeping owner `review_count` and `category_counts` strictly separated.
- **[backend/app/modules/pricing/service.py](backend/app/modules/pricing/service.py):** Keeps Indian retail `price_history` isolated from Notebookcheck `open_spec_catalog` international reference history by default (emitting explicit `notices` when international rows are segregated or displayed alone). Fixed duplicate `notices=` keyword argument and tuple-indexing bug (`r[1]` instead of `r.source_type`) caught by `mypy`.
- **[scripts/recover_review_and_history_data.py](scripts/recover_review_and_history_data.py):** Executed twice (verified 100% idempotent):
  - Removed **`19`** orphaned Notebookcheck `price_history` rows (Run 2: `0`).
  - Extracted **`101`** genuine 12-topic sentiment rows across **`48`** variants from existing `professional_reviews` (Run 2: `0` created, `76` skipped).
  - Verified **`0`** unassessed `reviews` (`343/343` LightGBM + TreeSHAP assessments intact using `lgbm-salminen-v1-calibrated`).
- **[frontend/src/app/products/[slug]/page.tsx](frontend/src/app/products/[slug]/page.tsx):** Reads `?budget=` URL parameter into `budgetCapInr`, replaces raw enum strings with clear human-readable explanations, and shows seller offer breakdown (`in-stock Indian · out-of-stock Indian · converted intl. ref.`).
- **[frontend/src/components/pricing/price-history-chart.tsx](frontend/src/components/pricing/price-history-chart.tsx):** Displays `Latest`, `Min`, `Max`, and `Observed Period` cards for 1–2 genuine observations while honestly refusing to draw a trend line with `< 3` distinct days, and labels international reference snapshots explicitly.

---

## 4. Post-Recovery Totals

| Metric | Count |
|---|---:|
| `professional_reviews` | `171` |
| `reviews` (owner/community) | `343` |
| `review_authenticity_assessments` (`lgbm-salminen-v1-calibrated`) | `343` (`0` unassessed) |
| `review_topic_sentiments` | **`269`** across **`76`** distinct variants (up from `168` / `28`) |
| Indian seller offers (`Vishal Peripherals` + `PrimeABGB`) | `67` (`36` + `31`, untouched) |
| International reference offers (`Notebookcheck`) | `129` across `119` variants |
| `price_history` total (0 orphans) | **`200`** (`71` Indian retail live + `129` Notebookcheck cached) |

---

## 5. Verification Results

- **Backend quality gates:**
  - `python -m py_compile` on `pricing/service.py` & `reviews/service.py`: exit `0`
  - `ruff check`: `All checks passed!`
  - `mypy app/modules/pricing/service.py app/modules/reviews/service.py`: `Success: no issues found in 2 source files`
  - `pytest` (6 core suites): **`42 passed`** in `10.75s`
  - `/health/ready`: `ready` (`postgres`, `redis`, `celery_broker` all `ok`, Alembic `20261226_0009`)
- **Frontend quality gates:**
  - `eslint .`: `0` errors (`1` pre-existing `<img>` warning in `marketplace/[listingId]/page.tsx`)
  - `tsc --noEmit`: `0` errors
  - Vitest: **`13/13` test files, `38/38` tests passed**
  - `next build` (Docker): **`36/36` routes compiled cleanly**
- **Live API & Headless Chromium E2E (`insighted-platform-discovery-browser:latest`):**
  - `samsung-galaxy-book-2?budget=120000`: `raw_enum=False`, `collected_nonzero=True`, `offers_visible=True`, `ph_visible=True`, `budget_passed=True`, `best_value=True`, Indian `price_history` (`1` point, `0` intl notices)
  - `lenovo-ideapad-pro-5?budget=120000`: `raw_enum=False`, `collected_nonzero=True`, `offers_visible=True`, `ph_visible=True`, `budget_passed=True`, `rev_collected=20` (`exact=1`, `fam=19`, `topics=9`), `price_history` (`1` point, `1` explicit intl ref notice)
  - `acer-aspire-3-15`: `rev_collected=14` (`fam=14`, `topics=7`), `offers=1`, `price_history` (`1` point, Indian live)
  - `PAGE_ERRORS: []`, `HTTP_5XX: []`

---

## 6. Remaining Genuine Data Gaps

- **Seller shipping, tax & reliability metadata:** Indian retailer offers (`Vishal Peripherals`, `PrimeABGB`) do not currently provide verified shipping charges, tax-inclusion status, or historical reliability scores; the UI honestly flags these as unconfirmed rather than fabricating values.
- **Multi-day price history depth:** Only 2 calendar days of genuine observations exist (`2026-12-25` and `2026-12-26`). Trend lines will automatically appear once scheduled Celery collection accumulates `>= 3` distinct days per variant — no synthetic backfill was performed.
- **Owner review breadth:** `343` owner reviews cover `28` variants; expanding beyond `76` topic-covered variants requires additional permitted live collection per brand family.
