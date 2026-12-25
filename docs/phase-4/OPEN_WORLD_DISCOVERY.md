# InsightEd — Real-Time Open-World Product Discovery Engine

**Status Summary (Option A Core Validation Complete)**:
- **Core Open-World Discovery Milestone**: **ACCEPTED & VERIFIED (`PASS`)** — `198 passed, 1 warning in 38.43s` · Ruff exit `0` · strict mypy exit `0` (`152` source files).
- **Optional `discovery-browser` Chromium Container Validation**: **DEFERRED (NOT VALIDATED)** — Docker Desktop's containerd unpacker hit EOF (`rpc error: code = Unavailable`) unpacking Chromium on `C:` drive (`~5.13 GB` free). `discovery-browser` remains optional behind `profiles: ["browser"]` and **disabled by default** (`OPEN_WORLD_BROWSER_ENABLED=false`, `playwright_permitted_browser` `activation_status="disabled"`).
- **Production Readiness**: **NOT production-ready** — **`R-19` remains HIGH (UNRESOLVED)**; major Indian retail/OEM commercial feeds remain `approval_required` / `restricted`.
- **Branch**: `feat/open-world-discovery` (from Phase 4C-F closure `d66e78252017d90629ac1e1dc7714cd69ffdc721`; `main` untouched at `50bcea1f9835241dc68892ef28e39f25b1f2af65`).

---

## 1. Architecture & Additive Schema (`20261225_0007`, `58 → 62` Tables)

All new functionality lives inside the existing FastAPI modular monolith (`backend/app/modules/discovery/open_world/` + unified S8 `backend/app/modules/recommendations/`), reusing `SafeHttpClient`, `discovery/identity.py`, `pricing/normalizer.py`, Redis 7, PostgreSQL 16, and Celery:

- **Widened CHECK**: `source_provenance.ck_source_provenance_ck_source_provenance_valid_source_type` adds `'open_spec_catalog'`, `'manufacturer_public'`, `'structured_web'`, `'discovery_feed'`.
- **Added column**: `product_specifications.has_spec_conflict` (`BOOLEAN NOT NULL DEFAULT false`).
- **4 new tables (UUIDv7 PKs, explicit CHECK/UNIQUE/FK constraints, indexes)**:
  - `#59 discovery_sources` — 27 explicit source capability, permission, ToS, robots, health & rate-limit profiles.
  - `#60 discovery_jobs` — query intent, coverage assessment, attempted source outcomes, counts, and estimated USD cost.
  - `#61 discovery_candidates` — intermediate quarantine layer (`discovered → verified → integrated | duplicate | quarantined | rejected | failed`).
  - `#62 specification_evidence` — attribute-level provenance, hierarchy ranks (`1..6`), copy-paste `content_dedup_hash`, and conflict audit trail.
- **Disposable-DB Round-Trip Verified**: `20261224_0006 → 20261225_0007 (62 tables) → 20261224_0006 → 20261225_0007 (62 tables)`.

## 2. Source Capability States (`27` Seeded Profiles; `0/11` Legacy `provider_configs` Enabled)

| State | Count | Sources |
|---|---|---|
| **`enabled`** (permitted open/hybrid) | `4` | `open_icecat`, `wikidata_catalog`, `manufacturer_sitemap` (allowlisted hosts only), `permitted_structured_web` (allowlisted hosts + `robots_guard`) |
| **`disabled`** (opt-in) | `3` | `playwright_permitted_browser` (`--profile browser`), `partner_catalog_feed`, `searxng_search` |
| **`approval_required`** | `18` | `brave_search_api`; OEMs `asus_india`, `lenovo_india`, `hp_india`, `dell_india`, `acer_india`, `msi_india`, `samsung_india`, `lg_india`, `gigabyte_india`; Retailers `amazon_india`, `flipkart_india`, `croma_india`, `reliance_digital_in`, `vijay_sales_in`, `mdcomputers_in`, `vedantcomputers_in`, `primeabgb_in` |
| **`restricted`** | `2` | `apple_india`, `microsoft_surface_in` |

*Public accessibility is never treated as permission for automated extraction. Zero CAPTCHA/WAF bypass, zero unauthorized scraping, zero paid subscriptions enabled.*

## 3. API Endpoints & Celery Queues

- `POST /api/v1/discovery/search` — query understanding (unrestricted INR budgets, no ₹2L cap), local search, coverage check, parallel source fan-out with failure isolation, caching (`cache:owd:query:*`).
- `GET /api/v1/discovery/jobs/{job_id}` — job status, counts, failures, estimated cost.
- `GET /api/v1/discovery/jobs/{job_id}/results` — unified verified canonical discoveries (zero quarantined/rejected items).
- `GET /api/v1/discovery/sources` — filterable 27-source capability & health registry.
- `GET /api/v1/discovery/coverage` — canonical demo vs open-world counts, brand coverage, unrestricted price tiers (`<55k`, `55k–85k`, `85k–200k`, `>=200k`), and observability counters.
- `GET /api/v1/recommendations/products` (existing S8 module) — unified seeded + open-world-discovered variants with **price-independent eligibility** (`price_state="unavailable"` retained honestly when verified specs exist).
- **Celery**: `open_world_discovery` queue on core `celery-worker` (`mem_limit: 512m`); `discovery_browser` queue isolated on optional `discovery-browser` service (`profiles: ["browser"]`, `mem_limit: 1024m`, `Dockerfile.browser`, non-root `appuser`).

## 4. Verified Evidence

### 4.1 54-Case Indian-Market Laptop Benchmark (Deterministic Fixture Run)
All 46 positive configurations were verified absent from the pre-seeded 168-product catalogue (covering entry, mainstream, gaming/creator, **12 premium/enthusiast configs ≥ ₹2,00,000**, sibling pairs, and **7 unpriced verified configs**), plus 4 ambiguous quarantine cases and 4 negative non-existent models:

- `out_of_catalogue_product_recall`: **`1.0`** (`46/46`)
- `exact_model_identification_accuracy`: **`1.0`** (`46/46`)
- `exact_sku_configuration_accuracy`: **`1.0`** (`46/46`)
- `variant_deduplication_accuracy`: **`1.0`** (repeat pass)
- `specification_accuracy`: **`1.0`** · `provenance_completeness`: **`1.0`**
- `false_product_creation_rate`: **`0.0`** (`0/8` ambiguous + negative)
- `false_variant_merge_rate`: **`0.0`**
- `price_state_correctness`: **`1.0`** (`39` `cached`, `7` `unavailable` surviving cleanly)
- `source_success_rate`: **`1.0`** · `mean_latency_ms`: **`54.77 ms`** (offline fixture) · `estimated_cost_per_discovery_usd`: **`$0.00`**

### 4.2 Real Live Open Icecat Smoke Test (`live.icecat.biz`, Single Request)
- **URL**: `https://live.icecat.biz/api/?UserName=openicecat-live&Language=en&Brand=HP&ProductCode=85B51EA`
- **Outcome**: `status=succeeded`, `HTTP 200`, `71,580 bytes`, `1,006 ms`
- **Parsed Title**: `HP 85B51EA laptop Intel® Core™ i7 i7-1355U 35.6 cm (14") Full HD 16 GB DDR4-SDRAM Wi-Fi 6E (802.11ax) Windows 11 Pro Silver`
- **Parsed Identity**: `brand="HP"`, `model_number="85B51EA"` *(proving exact MPN lookup accurately resolves the real 14" spec sheet rather than trusting a generic query title)*
- **Extracted Specs (`10`)**: `display_inches: 35.6 cm (14")`, `resolution: 1920 x 1080 pixels`, `panel_type: IPS`, `cpu: i7-1355U`, `ram_gb: 16 GB`, `ram_type: DDR4-SDRAM`, `gpu: Intel Iris Xe Graphics`, `os: Windows 11 Pro`, `battery_wh: 51 Wh`, `weight_kg: 1.41 kg`.

### 4.3 Quality Gates & Runtime Resource Snapshot
- `ruff check --no-cache app tests`: **PASS** (`All checks passed!`, exit `0`)
- `mypy --cache-dir=/tmp/mypy_cache app`: **PASS** (`Success: no issues found in 152 source files`, exit `0`)
- `pytest -v`: **PASS** (`198 passed, 1 warning in 38.43s`, exit `0`; single pre-existing `CB-11` Starlette deprecation warning)
- **Runtime Memory (`docker stats --no-stream`)**: `backend` `95.72 MiB / 768 MiB` · `celery-worker` `178.2 MiB / 512 MiB` · `celery-beat` `100.8 MiB / 256 MiB` · `frontend` `43.24 MiB / 768 MiB` · `postgres` `53.71 MiB / 512 MiB` · `redis` `8.352 MiB / 256 MiB` (`~480 MiB` total).
- **Host Free Space**: `C:` drive **`5.13 GB` free**.

## 5. Remaining Limitations & Deferred Items
1. **Chromium Container Validation Deferred**: `discovery-browser` (`Dockerfile.browser`) has **not** been successfully built/unpacked or live-launched inside Docker due to insufficient `C:` free space (`~5.13 GB`). Pre-navigation SSRF validation is unit-tested; full Chromium route-interception runtime test awaits ≥15 GB free space on `C:`.
2. **Commercial Retail/OEM Price Feeds**: Major Indian retailers/OEM stores remain `approval_required` / `restricted` pending affiliate/partner onboarding (Amazon Creators, Flipkart Affiliate, Admitad, CJ, Cuelinks).
3. **`R-19` Remains HIGH**: Redis rate-limiter HA/monitoring/WAF prerequisites remain unresolved and block production readiness.
4. **Prior Deferred LOWs Untouched**: `CF-04`–`CF-07`, `CE-05a`–`05d`, `CE-06a`–`06b`, `CD-05`, `CC-08`–`09`, `CB-10`–`12`.
5. **No Comprehensive Market Coverage Claim**: Benchmark validates pipeline mechanics on 54 structured cases + 1 live Open Icecat datasheet; live recall across arbitrary retail listings requires approved feeds/search credentials.
