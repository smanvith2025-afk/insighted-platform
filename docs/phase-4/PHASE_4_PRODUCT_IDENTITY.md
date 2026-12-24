# InsightEd — Phase 4 Product Identity & Variant Resolution

**Document Status**: Planning Draft (No Implementation Authorized)  
**Date**: `2026-12-24`  
**Core Rule**: *Never silently merge two items that might be different variants.* False-negative separation is recoverable via admin review; false-positive merging corrupts price history and destroys student trust (`R-12`).

---

## 1. Identity Hierarchy by Product Category

| Category Family | Primary Hard Identifier | Mandatory Variant Differentiators (Included in `sku_fingerprint`) | Common Trap to Prevent |
|---|---|---|---|
| **Electronics Components / ICs / Sensors / Dev Boards** | Manufacturer + exact **MPN** (normalized uppercase, strip non-alphanumeric delimiters only for lookup, preserve raw) | Package/footprint (e.g., DIP vs SMD, module vs bare IC), voltage variant (`3.3V` vs `5V`), flash/PSRAM (`ESP32-WROOM-32E` 4MB vs 16MB), pin header soldered vs unsoldered | Merging bare ESP32 module with a full devkit or 30-pin vs 38-pin board |
| **Textbooks & Reference Books** | **ISBN-13** (validated check digit; convert ISBN-10 → ISBN-13 deterministically) | Edition number, print region (`IN` Indian reprint vs `US`/`INTL`), binding (`paperback` vs `hardcover`), author-adapted suffix | Merging ₹650 Indian paperback edition with ₹6,500 imported hardcover |
| **Laptops & PCs** | Brand + exact **Model / SKU Code** (e.g., OEM part number) | CPU SKU (exact gen + suffix), GPU + VRAM/TGP, RAM size + soldered/slot, SSD size, display size/resolution/refresh, OS (`Win11` vs `DOS`), region (`IN` keyboard/warranty) | Merging 8GB/512GB variant with 16GB/1TB variant sharing the same marketing name |
| **Scientific Calculators** | Brand + exact **Model Suffix** (e.g., `CASIO-FX-991CW`, `CASIO-FX-991EX`) | Programmable vs non-programmable class, regional edition (`-2nd Edition` vs original), packaging (`solar+battery`) | Confusing `fx-991ES Plus` (1st vs 2nd ed.) or `fx-82MS` with `fx-991CW` |
| **Engineering Tools (Multimeters, Calipers, Soldering)** | Brand + exact **Model Number** | Safety rating (`CAT II` vs `CAT III`), True-RMS flag, measurement range/jaw size (`150mm` vs `200mm`), tip wattage/plug region (`IN` 230V 50Hz) | Merging cheap non-True-RMS clone with original True-RMS model |
| **Engineering / IoT Project Kits** | Brand/Seller + **Kit SKU + Revision** | Exact BOM item count, microcontroller revision (`Uno R3` vs `R4`, `ESP32` board type), included sensor list hash | Merging a 37-in-1 basic kit with a 45-in-1 revised kit |

---

## 2. Deterministic Canonical `sku_fingerprint` Recipe

Stored on `product_variants.sku_fingerprint` (`UNIQUE`):

```text
canonical_string = "{category_family}|{norm_brand}|{norm_primary_id}|{sorted_diff_kv}|{norm_region}"
sku_fingerprint  = sha256(canonical_string.encode("utf-8")).hexdigest()
```

### Normalization Rules
1. Lowercase and trim whitespace for keys/values; collapse internal spaces.
2. Standardize units strictly: `RAM/SSD` → integer `GB` (`1TB` → `1024GB`), `display` → rounded 1 decimal inch, `weight` → grams, `voltage` → volts.
3. Strip marketing fluff tokens before comparison (`"Original"`, `"Best Seller"`, `"2026 New"`, `"Combo Offer"`, `"Free Shipping"`, `"With Warranty"`).
4. **Never** normalize away hyphens or suffixes inside OEM model numbers/MPNs that designate electrical/memory variants (e.g., `-4MB` vs `-16MB`, `R3` vs `R4`, `EX` vs `CW`).
5. Validate check digits: **ISBN-13** modulo-10 check; **GTIN/EAN-13/UPC-12** GS1 check digit. Invalid check digits are **ignored** as hard identifiers (logged as warning, never auto-merged!).

---

## 3. Five-Tier Match Classification Policy

| Classification | Qualifying Criteria | Automated Action | Offer / History Impact |
|---|---|---|---|
| **`exact_match`** | Matching **valid** hard identifier (MPN + brand, ISBN-13 + binding/region, GTIN/EAN, OR exact OEM model + 100% identical differentiator hash) with **zero** conflicting specs | **Auto-merge** into `canonical_variant_id`; record `seller_product_mappings` (`match_status='exact_match'`) | Eligible to publish live/cached offers & append `price_history` |
| **`probable_match`** | Same brand + high title/token similarity (`pg_trgm >= 0.75` or model prefix match) AND missing hard identifier, with **zero** known spec conflicts | **Quarantine** (`match_status='probable_match'`, store `candidate_variant_id`, confidence score, matched/missing signals) | **NOT** published onto canonical variant until `platform_admin` approves |
| **`similar_product`** | Same category & overlapping use case (e.g., same series, different RAM/edition/revision) | Record as **distinct variant** or linked alternative; **never merged** | Keeps independent offers & independent `price_history` |
| **`incompatible_variant`** | Matching title/series BUT **any hard conflict** on differentiators (RAM 8GB≠16GB, ISBN edition mismatch, 3.3V≠5V, non-programmable≠programmable, condition mismatch treated separately) | **Hard-reject merge** (`match_status='rejected'` if forced against candidate); allow creating a new variant | Strictly isolated — zero cross-variant price pollution |
| **`insufficient_evidence`** | Missing brand, missing model/MPN/ISBN, generic title (e.g., `"Arduino Sensor Kit"`), or unverified seller claims | **Quarantine** (`match_status='insufficient_evidence'`) | Hidden from canonical comparisons; visible only in `/admin/data-quality` |

---

## 4. Diagram — Product Identity Resolution Pipeline

```mermaid
flowchart TD
    In["Normalized RawProviderItem\n(sanitized title, brand, MPN/ISBN/GTIN, specs, SKU)"] --> Strip["Clean Marketing Fluff &\nValidate Check Digits (ISBN-13 / GTIN)"]
    Strip --> HardMap{"Existing mapping for\n(provider, seller, external_item_id)?"}
    HardMap -- "Yes (exact or admin-approved)" --> Bound["Route to Bound canonical_variant_id"]
    HardMap -- "Yes (admin-rejected)" --> Drop["Skip Offer Merge (Log)"]
    HardMap -- "No" --> ExactCheck{"Hard ID Match\n(Brand+MPN / ISBN-13 / GTIN)\nAND Zero Spec Conflicts?"}
    ExactCheck -- "Yes" --> Exact["exact_match\nCompute sku_fingerprint & Auto-Link"]
    ExactCheck -- "No" --> ConflictCheck{"Candidate Found BUT\nHard Differentiator Conflict?\n(RAM, Edition, Voltage, Rev)"}
    ConflictCheck -- "Yes" --> Reject["incompatible_variant\nHard Reject Merge -> New Variant Candidate"]
    ConflictCheck -- "No" --> FuzzyCheck{"Missing Hard ID AND\nBrand Match + trigram >= 0.75?"}
    FuzzyCheck -- "Yes" --> Prob["probable_match\nQuarantine in seller_product_mappings"]
    FuzzyCheck -- "No" --> Insuff["insufficient_evidence\nQuarantine (Needs Admin Triage)"]
    Exact --> Anomaly["Check Price-Jump Anomaly\n(>45% 1-day delta vs latest verified?)"]
    Bound --> Anomaly
    Anomaly -- "Flagged" --> ConflictLog["Log offer_conflict_logs\n(pending_review) — Hold Alert Trigger"]
    Anomaly -- "OK" --> Commit["Update offers & Append price_history"]
```

---

## 5. Duplicate Offer Detection & Anomaly Guards

1. **Duplicate Offer Key**: Enforced at PostgreSQL level via `UNIQUE (variant_id, seller_id, offer_url_hash)` (with URL canonicalization stripping tracking query params like `utm_*`, `ref`, `tag` before hashing — **while preserving affiliate outbound URL separately** for attribution!).
2. **Variant-Level Cross-Seller Equivalence**: Two sellers offering the exact same `variant_id` remain separate rows in `offers` so students can compare sellers directly.
3. **Price-Jump Anomaly Guard (`R-12`)**: If an incoming offer differs by **> 45%** from the latest verified median of that exact variant within 24 hours:
   - Still store provenance & log `offer_conflict_logs` (`conflict_type='price_jump_anomaly'`, `resolved_status='pending_review'`).
   - Suppress automatic price-drop alert firing until either a second independent observation confirms it or an admin confirms it.
4. **Condition Mismatch Guard**: If a seller listing contains `"Renewed"`, `"Refurbished"`, `"Open Box"`, `"Used"`, `"Pre-owned"`, or `"Second Hand"` in title/attributes, force `item_condition` to `'refurbished'` or `'used'` — never silently store it as `'new'`.
5. **Admin Resolution Actions (`/admin/data-quality`)**:
   - **Approve Merge**: binds `canonical_variant_id`, sets `match_status='exact_match'`, records `reviewed_by_id` + `reviewed_at`, writes `audit_logs`, activates offers.
   - **Create New Variant**: inserts distinct `product_variants` row with unique `sku_fingerprint`, binds mapping to it.
   - **Reject Mapping**: sets `match_status='rejected'` so future syncs do not re-queue the noisy listing.

---

## 6. Checkpoint 4A Remediation Invariants (F-01, F-02, F-03, F-05)
- `compute_sku_fingerprint()` raises `ValueError` on missing/blank `primary_id` (no placeholder collision).
- One-sided or missing hard differentiators trigger `incomplete_variant_differentiators` quarantine (never auto-merged).
- Sibling-variant conflicts (same parent `product_id`) do not block a unique exact match against another sibling.
- Region (`region_code`) and category (`category_slug`) mismatch checks apply uniformly to **all** hard matches including GTIN-only matches.
- Exact hard-ID snapshot lookup runs separately from the bounded lexical pool (`LIMIT 250`) and fetches sibling variants.
- `approve_merge` acquires `FOR UPDATE`, verifies active/non-deleted product, re-evaluates compatibility, and requires `force_override=true` + rationale (≥ 10 chars) to override any conflict or quarantine status.
- `create_new_variant` computes canonical fingerprints strictly from `(category.slug, brand.name)`.

*Note*: Minor audit items `F-09` (constraint naming & `provider_configs.source_type` check) and `F-10` (`ids` query `max_length`, skip spec fetch when `include_specs=false`, admin rate limit by user ID) remain tracked as deferred LOW items.
