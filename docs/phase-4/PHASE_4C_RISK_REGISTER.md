# InsightEd — Phase 4C Risk Register

**Document Status**: Active Risk Register (4C-A–F Accepted & Closed @ `88697c4`, PASS) — **`R-19` Retained Strictly as HIGH**  
**Date**: `2026-12-25`

---

## 1. Phase 4C Risk Matrix (`R4C-01` – `R4C-12`)

| ID | Risk | Likelihood | Impact | Severity | Mitigation | Fallback / Detection |
|---|---|---|---|---|---|---|
| **R4C-01** | Tier-1 distributors omit shipping (`supports_shipping_cost=False`), leaving `winners.cheapest` frequently `null` | High | Medium | **High** | Separate `comparable_total_inr` from `base_known_cost_inr`; surface `lowest_base_price_unconfirmed_shipping` clearly with *"Shipping not confirmed"* badge | Track % of active offers with confirmed shipping in admin metrics |
| **R4C-02** | Unrated sellers leave `winners.most_reliable` empty across early catalog | High | Low | **Medium** | Dynamic weight renormalization (no fake `0.50`); return explicit `insufficient_reliability_evidence` until verified basis exists | Admin curates evidence-backed `reliability_score` + `reliability_evidence_basis` |
| **R4C-03** | Stale FX rate distorts USD/EUR → INR comparison | Medium | Medium | **Medium** | `72h` max age + `expires_at` enforcement; refuse silent conversion (`fx_unavailable=true`); duties/GST disclaimer | Admin updates snapshot via `POST /admin/pricing/fx-rates`; alert if active non-INR offers lack fresh FX |
| **R4C-04** | DPDP erasure fails to purge watchlists/alerts/notifications because `users` row is anonymized in-place | High (if missed!) | High | **High** | Explicit `DELETE` statements in `auth_profiles/service.py:erase_profile_dpdp()` for all 5 personal tables (`T4C-23`) | Automated DPDP regression test asserting `0` remaining rows |
| **R4C-05** | Price alert flapping / repeated spam notifications | Medium | Medium | **Medium** | Dual guard: `cooldown_hours` (`6..168h`) + `last_triggered_price_inr`/`last_triggered_offer_id` novelty check + anomaly suppression | Monitor alerts fired/user/day; pause flapping rules |
| **R4C-06** | Concurrent Celery workers double-fire the same price alert | Low | Medium | **Medium** | `SELECT ... FOR UPDATE SKIP LOCKED` inside transaction committing notification + `last_triggered_*` atomically | Concurrent worker test (`T4C-22`) |
| **R4C-07** | `price_history` unbounded growth at multi-college scale | Low (MVP) / Med (scale) | Medium | **Medium** | Append only on change or `>= 6h` heartbeat + `observation_dedup_hash` + BRIN + composite index | Partition monthly once table approaches `5M` rows |
| **R4C-08** | Stale Redis compare cache displays expired `live` badge | Low | High | **High** | Recompute dynamic `price_state`/`freshness_tier` from `last_verified_at` even on cache hits + explicit invalidation on upsert/sweep | Clock-mocked TTL boundary test (`T4C-15`) |
| **R4C-09** | Decimal rounding drift in EMI schedules or TAC sums | Low | Medium | **Medium** | Python `Decimal` exclusively (`ROUND_HALF_UP`); final-month principal reconciliation guarantees exact zero balance | Unit test `sum(principal_m) == financed_principal_inr` (`T4C-19`) |
| **R4C-10** | Spoofed `community_verified` reports skew rankings or fire fake alerts | Medium | High | **High** | Verified-student-only + `10/day` limit + no outbound URL fetch + `> 45%` anomaly flag + strictly excluded from price alerts & official history stats | Admin conflict resolution + retraction row |
| **R4C-11** | `academic_resources.product_id` often `NULL` in demo seed, making Semester Planner look incomplete | High | Low | **Low** | Honest 4-bucket partition (`items_unlinked_to_catalog` separated from `items_unpriced` & `items_priced`); never counts missing as ₹0 | Surface exact unlinked count + warning |
| **R-19** | Redis rate-limiter outage leaves non-HA deployment degraded/unavailable | Medium | High | **HIGH (UNRESOLVED)** | Retained **HIGH**; fail-closed `503` on writes/admin/staging/prod; compare cache falls back to Postgres | Production requires: (1) Redis Sentinel/managed HA, (2) outage alerting, (3) bounded non-auth fallback, (4) edge/WAF limits |

*Closure Note (`2026-12-25`, Phase 4C-F @ `88697c4`)*: `R-19` remains strictly **HIGH (UNRESOLVED)** and blocks production readiness. Additionally, the mandatory **Open-World Discovery** product requirement (out-of-catalogue discovery via authorized external sources, Indian laptop `₹2L+` coverage, and an out-of-catalogue benchmark) remains **NOT YET IMPLEMENTED** and requires a dedicated authorized architecture and planning milestone before implementation.
