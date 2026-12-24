# InsightEd — Phase 4 Test Plan & Acceptance Criteria

**Document Status**: Checkpoint 4A & 4B Automated Backend Tests Implemented (100% offline mocked provider calls; 4C–4E remain planned)  
**Date**: `2026-12-24`  
**Note**: All latency, throughput, and memory numbers below are **design targets** to be verified during Checkpoints `4A`–`4E`, NOT measured benchmark results.

---

## 1. Testing Layers & Tooling

Reuse existing verified Phase 2/3 stack (zero new test frameworks required):
- **Backend**: `pytest` (async SQLAlchemy + `httpx` mocks via fixture/respx-style transport mocking — zero live paid API hits in CI!), `ruff`, `mypy --strict`.
- **Database**: Disposable PostgreSQL 16 test database for destructive migration round-trip (`51 -> 56 -> 51 -> 56`) + constraint & `EXPLAIN ANALYZE` checks.
- **Frontend**: `vitest`, `eslint`, `tsc --noEmit`, `npm audit`, `npm audit --omit=dev`.
- **CI Rule**: **100% deterministic offline tests** — CI must NEVER require live Digi-Key/Mouser/Element14 keys or internet access.

---

## 2. Measurable Acceptance Criteria Matrix (6 Required Domains)

### Domain A — Product Identity & Variant Resolution
| Test Case | Fixture / Input | Measurable Pass Criterion |
|---|---|---|
| Exact MPN auto-merge | Digi-Key & Mouser payloads with identical brand + normalized MPN `ESP32-WROOM-32E-N16` | Both map to **1** `canonical_variant_id`; `match_status='exact_match'` |
| Textbook ISBN-13 check & edition isolation | Indian paperback (`978-...` IN) vs International hardcover (different ISBN-13) | **2 distinct** variants; zero shared offers or `price_history` |
| Invalid ISBN-13 / GTIN check digit | Payload with corrupted check digit | Hard ID ignored; routed to `probable_match` or `insufficient_evidence` (never auto-merged) |
| Laptop variant conflict rejection | Same marketing title, `8GB/512GB` vs `16GB/1TB` | Classified `incompatible_variant`; merge **hard-rejected** |
| Calculator suffix isolation | `Casio fx-991EX` vs `Casio fx-991CW` | Distinct `sku_fingerprint` hashes; never merged |
| Probable-match quarantine | Matching brand, missing MPN, trigram title similarity `>= 0.75` | Stored in `seller_product_mappings` (`probable_match`); **zero** public offer published until admin approves |
| Admin quarantine resolution | Approve merge / create new variant / reject | Updates `reviewed_by_id`, writes `audit_logs`; rejected ID stays skipped on re-sync |
| Duplicate offer canonicalization | Same seller URL with differing `utm_source` / `ref` query params | Deduplicated to **1** `offers` row via canonical `offer_url_hash` |

### Domain B — Price Correctness & Freshness Contract
| Test Case | Fixture / Input | Measurable Pass Criterion |
|---|---|---|
| Live TTL boundary | Clock mocked at `age = 14m59s` vs `age = 15m01s` (`live_ttl_minutes=15`) | `14m59s` returns `price_state='live'`; `15m01s` returns `price_state='cached'`, `freshness_tier='recent_24h'` |
| Daily CSV feed never `live` | `partner_csv` (`live_ttl_minutes=0`) ingested 1 second ago | Returns `price_state='cached'` (never `'live'`) |
| Community price isolation | Verified student submits ₹450 while Digi-Key API reports ₹620 | Community row stays `community_verified`; Digi-Key API row remains intact and un-overwritten |
| Unknown shipping honesty | Offer has `shipping_charge = NULL` | `shipping_unknown=true`; never silently labeled "Free shipping" or `₹0` |
| TAC arithmetic precision | `price=₹1,499.50`, `shipping=₹50.00`, `fee=₹15.25`, verified discount `₹100.00` | Exact `Decimal` `TAC_inr = 1464.75` (zero float rounding drift) |
| Discount math guard | `mrp <= current_price` or `mrp=NULL` | `discount_amount=null`, `discount_pct=null` (never negative) |
| Condition segregation | Offer `"Refurbished"` ₹30,000 + `"New"` ₹42,000 | `winners.cheapest` returns **₹42,000 New**; ₹30,000 appears only in `refurbished_and_used[]` |
| 4-winner separation | Cheapest seller has low reliability (0.4); pricier seller has reliability 0.95 | `winners.cheapest` != `winners.most_reliable`; both clearly populated |
| Expired offer exclusion | Offer with `expires_at < now()` | Swept to `is_active=false`, `freshness_tier='unavailable'`; excluded from purchasable winners |
| EMI calculator accuracy | ₹60,000 @ 12% p.a. for 12 months, fee ₹500 | Monthly EMI matches standard reducing-balance formula within `±₹0.01`; disclaimer present |

### Domain C — Provider Reliability & Resilience
| Test Case | Fixture / Input | Measurable Pass Criterion |
|---|---|---|
| HTTP `429` handling | Mock returns `429` + `Retry-After: 2` | Celery path retries ≤ 3 times honoring delay; HTTP user path returns cached DB snapshot in `< 4s` with 0 retries |
| Timeout isolation | Digi-Key hangs past timeout; Mouser returns `200` | Mouser offers still succeed; Digi-Key falls back to `cached` / `unavailable` |
| Circuit breaker state machine | 5 consecutive `503` responses | Transitions `closed -> open` (15m cooldown); skips outbound calls while `open`; single probe on `half_open` closes on `200` |
| Hard `401`/`403` no-retry | Mock returns `403` | Zero retries; circuit opens immediately; sanitized error logged |
| Daily quota 95% guard | Redis quota hits 950 / 1,000 | Further background sync skips gracefully with `status='rate_limited'`; no quota overrun |
| Tier-2/3 disabled guard | Admin attempts `PATCH` enabling `serpapi_shopping` without `paid_approval_confirmed=true` | Rejected with HTTP `400`; stays `is_enabled=false` |

### Domain D — Price History Integrity
| Test Case | Fixture / Input | Measurable Pass Criterion |
|---|---|---|
| Append-only invariance | Same offer updates ₹500 → ₹480 → ₹520 | All **3** rows retained chronologically in `price_history` |
| Zero redundant bloat | Offer refreshed unchanged after 30 minutes | `offers.last_verified_at` updates; NO duplicate `price_history` row appended until price/stock changes OR ≥ 6h elapses |
| Zero fabricated backfill | Brand-new variant with 1 observation | `summary.observation_count == 1`, `has_sufficient_data == false`; zero synthetic points |
| Gap marker accuracy | Observations on Day 1 and Day 7 (6-day gap) | Day 1 point carries `gap_after: true` |
| 45% price-jump anomaly | Offer drops ₹10,000 → ₹4,000 overnight | Logged in `offer_conflict_logs` (`price_jump_anomaly`, `pending_review`); automatic alert **suppressed** |

### Domain E — Security & Privacy
| Test Case | Input / Attack | Measurable Pass Criterion |
|---|---|---|
| SSRF private IP block | Provider redirect / config pointing to `http://127.0.0.1`, `169.254.169.254`, `10.0.0.5`, `[::1]` | Blocked before socket connect; security event logged |
| Non-HTTPS scheme block | `javascript:alert(1)` or `data:text/html,...` in seller URL / CSV | Rejected with HTTP `400` / validation error |
| User URL never fetched | `community-report` submits external URL | Zero outbound HTTP calls triggered by server |
| Secret non-leakage | Inspect `/admin/providers`, sync run errors, and structured logs | Zero occurrences of test dummy `DIGIKEY_CLIENT_SECRET` / `MOUSER_API_KEY` |
| XSS & prompt injection | Seller title contains `<script>alert(1)</script>` & `Ignore previous instructions` | Script stripped/escaped cleanly; renders as inert text in Vitest |
| Watchlist / Alert IDOR | Student A accesses/mutates Student B's watchlist/alert | Returns HTTP `404` |
| Admin RBAC | Anon, `student`, `college_admin` call `/api/v1/admin/providers` & `/data-quality/*` | `401` (anon), `403` (`student`, `college_admin`) |
| Unverified community block | Unverified student calls `POST /offers/community-report` | Returns HTTP `403` |
| DPDP erasure preservation | Erase Student A who owns watchlist + alerts + 1 community report | Watchlist & alerts deleted; shared `products`, `offers`, and `price_history` remain intact |
| CSV formula neutralization | Malicious cell `=cmd|'/C calc'!A0` in import/export | Rejected or escaped cleanly; oversized (> 5 MB) returns `413` |

### Domain F — Performance & Resource Targets *(Design Targets — Not Observed Benchmarks)*
| Metric | Design Target (Dev 16 GB / Campus Beta) | Verification Method |
|---|---|---|
| Cached `/api/v1/products/search` p95 | `< 250 ms` | Local Locust/httpx timing script (100 req sample) |
| Uncached PG hybrid search p95 (~500–5,000 variants) | `< 400 ms` with GIN indexes, zero sequential scan on >1k rows | `EXPLAIN (ANALYZE, BUFFERS)` |
| Variant `/compare` p95 | `< 200 ms` (cached) / `< 4.5s` worst-case on-demand timeout | Timing assertion in integration test |
| DB N+1 queries on search/compare | `0` N+1 loops (≤ 4 SQL statements per search) | SQLAlchemy query counter fixture |
| Total 6-container Docker RAM under Phase 4 load | `< 1.2 GiB` peak (leaves generous headroom on 16 GB host) | `docker stats --no-stream` |

---

## 3. Frontend Test Plan (`Vitest`)
- `PriceFreshnessBadge`: verifies distinct labels/accessibility text for `live`, `cached`, `community_verified`, and `unavailable` (plus disabled Buy link on `unavailable`).
- `/discover`: query submission, editable parsed-filter chips, loading/empty/error states, `is_demo_seed` badge visibility.
- `/products/[slug]`: variant switcher updates active offers & specs; segregated `Refurbished/Used` tab; Recharts gap-aware empty/sparse history state; affiliate disclosure text rendered.
- `/watchlist` & Alert drawer: form validation (requires target price OR drop %, valid cooldown), optimistic/error handling.
- `/budget`: EMI calculator output check + educational disclaimer; planner shows unpriced items separately.
- `/admin/providers` & `/admin/data-quality`: non-admin redirect/forbidden state, quota bar rendering, quarantine approve/reject action flow.
