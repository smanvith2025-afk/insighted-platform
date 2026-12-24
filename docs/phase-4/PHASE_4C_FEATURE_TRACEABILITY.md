# InsightEd — Phase 4C Feature Traceability Matrix

**Document Status**: Planning Only — Zero Code Implemented  
**Date**: `2026-12-24`  
**Alignment**: Maps master features (`#13`, `#16`, `#17`, `#20`, plus `S2`/`S3`/`S6` integrations) and `REQ-4C-01`–`REQ-4C-24` to modules, APIs, DB schema, acceptance criteria, tests, and checkpoints.

---

| Feature / Capability | Req IDs | Module & Planned Files | API & DB Contract | Acceptance Criteria | Tests | Checkpoint |
|---|---|---|---|---|---|---|
| **Offer & FX/TAC Normalization** | `REQ-4C-01`–`07`, `09` | `S4`: `pricing/{normalizer,fx,tasks}.py` | `GET /variants/{id}/offers`, `GET/POST /admin/pricing/fx-rates`; `#57 fx_rate_snapshots`, `#19 offers`, `#56 offer_conflict_logs` | Decimal-only INR math; `72h` FX staleness refusal; `tax_status` 3-state; `shipping_charge=NULL` never `₹0`; `>45%` anomaly flagged; `live` never returned when stale | `T4C-01`–`04`, `06`, `07`, `10` | **4C-A** |
| **Exact Variant Gate** | `REQ-4C-10`–`12` | `S4`: `pricing/normalizer.py` + `S3`: `discovery` | `#54 seller_product_mappings`, `#19 offers` (`uq_offers_unique_url_cond`) | Zero offers/history from non-`exact_match` mappings; `new`/`used` coexist at same URL | `T4C-02`, `05` | **4C-A** |
| **Community Price Reports** | `REQ-4C-08` | `S4`: `pricing/{service,router}.py` | `POST /offers/community-report`; `#17 source_provenance`, `#19 offers` | Verified student only (`403` unverified); zero outbound URL fetch; `10/day` fail-closed; segregated as `community_verified` | `T4C-08` | **4C-A** |
| **Conflict Resolution** | `REQ-4C-08` | `S3`: `discovery/{service,router}.py` | `POST /admin/data-quality/conflicts/{id}/resolve`; `#56 offer_conflict_logs`, `audit_logs` | `platform_admin` only; `FOR UPDATE` (`409` duplicate); audit logged | `T4C-09` | **4C-A** |
| **`#13` Cheapest / 4-Winner Comparison** | `REQ-4C-13`–`15` | `S4`: `pricing/{comparison,service,router}.py` | `GET /variants/{id}/compare`; Redis `cache:compare:*` | 4 distinct winners; dynamic renormalization (no `0.50` imputation); `most_reliable=null` if unrated; `shipping_unknown` segregated; 5-level tie-break | `T4C-11`–`15` | **4C-B** |
| **Immutable Price History & Trends** | `REQ-4C-16`–`18` | `S4`: `pricing/{history,service,router}.py` | `GET /variants/{id}/price-history`; `#20 price_history` | Append-only; `observation_dedup_hash` idempotent; correction/retraction lineage; `>48h` gaps; `<3 days / <7d` suppresses trend; `community_verified` isolated | `T4C-16`–`18` | **4C-C** |
| **`#16` EMI Calculator** | `REQ-4C-19` | `S10`: `budget/{emi,router}.py` | `GET /budget/emi-calculate` (stateless) | `zero_interest` vs reducing balance; `down_payment_inr` + `processing_fee_inr` + `fee_gst_pct`; exact zero ending balance; non-lender disclaimer | `T4C-19` | **4C-D** |
| **`#17` Semester Budget Planner** *(enhances `#5`)* | `REQ-4C-20` | `S10`: `budget/{planner,service,router}.py` | `GET/PUT /budget/semester/{n}`, `GET /budget/shopping-plan`; `#32 budgets`, `S2` checklists | Honest 4-bucket partition (`priced`, `unpriced`, `unlinked`, `owned_excluded`); missing prices never `₹0` | `T4C-20` | **4C-D** |
| **Student Watchlists** | `REQ-4C-21` | `S10`: `budget/{watchlist,service,router}.py` | `GET/POST/PATCH/DELETE /watchlist*`; `#55 student_watchlists` | Owner-only (`404` IDOR); cap `100`; live/cached delta enrichment | `T4C-21` | **4C-E** |
| **`#20` Price Alerts & Inbox** | `REQ-4C-21`–`23` | `S12`: `notifications/{price_alerts,service,router,tasks}.py` | `/price-alerts*`, `/notifications*`; `#42 price_alerts`, `#43 notifications` | Cap `25`; cooldown + price novelty dedup; suppresses `community_verified`/`stale`/`anomaly`; `SKIP LOCKED`; opt-in email | `T4C-21`, `22` | **4C-E** |
| **DPDP Erasure Hook** | `REQ-4C-24` | `S1`: `auth_profiles/service.py` | `erase_profile_dpdp()` → `#55`, `#42`, `#43`, `#32`, `#33` | Deletes all 5 user-owned tables; preserves shared `offers`, `price_history`, `product_variants` | `T4C-23` | **4C-E** |
| **E2E, Perf, Security & `R-19`** | All | `backend/tests/test_phase4c_integration.py` | Full `/api/v1` + `EXPLAIN ANALYZE` | Full journey passes; index scan on 50k history rows; `R-19` retained **HIGH**; `0/11` enabled providers | `T4C-24` | **4C-F** |
