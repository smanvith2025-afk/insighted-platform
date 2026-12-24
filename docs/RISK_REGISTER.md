# InsightEd — Risk Register & Phase 0 Ambiguity Audit

## 1. Risk Severity Scale

- **Critical**: Blocks launch, causes legal liability, hardware damage, or severe security/data breach.
- **High**: Major feature degradation, broken trust, or cost blowout if unmitigated.
- **Medium**: Noticeable UX friction or operational overhead with clean workarounds.
- **Low**: Minor inconvenience or deferred optimization.

---

## 2. Project Risk Matrix (19 Tracked Risks)

| ID | Category | Risk Description | Likelihood | Impact | Severity | Prevention / Mitigation | Fallback / Contingency | Trigger Signal |
|----|----------|------------------|------------|--------|----------|-------------------------|------------------------|----------------|
| **R-01** | API / Data | Amazon Creators API access revoked ("access cliff": <3 qualifying sales in rolling 30 days) | High | High | **High** | Treat Amazon Creators API as optional adapter; diversify with Digi-Key/Mouser/Element14 & campus stores | SerpApi (`gl=in`) / Keepa paid tier / timestamped cached snapshots with honest staleness badge | HTTP 403 / revoked creds alert |
| **R-02** | API / Data | Flipkart Affiliate API direct sign-ups remain closed to new developers | Certain | Medium | **High** | Do not build core reliance on direct Flipkart API tokens | Route monetization via Cuelinks/Admitad/EarnKaro + SerpApi discovery | Onboarding rejection |
| **R-03** | Legal / Scraping | Indian maker stores (Robu.in, Evelta, ElectronicsComp) have no public APIs and sit behind Cloudflare/WAF | Certain | High | **High** | Strictly forbid WAF/CAPTCHA bypass; implement partner CSV/JSON feed adapter | Direct store outreach + `community_verified` timestamped user submissions | 403/Turnstile responses |
| **R-04** | API / Data | Official retail APIs omit customer review text, causing cold-start for Module 3 | Certain | High | **High** | 4-Tier Compliant Review Architecture: prioritize verified student reviews + user-paste review audit | Honest `Insufficient Evidence` badges; optional licensed connector (disabled until approved) | <3 reviews on >70% top items |
| **R-05** | Legal / ToS | Google Books API ToS prohibits charging user fees for apps built on it without written agreement | Medium | High | **High** | Prefer **Open Library API** as primary textbook metadata source; isolate Google Books behind adapter | Swap to Open Library bulk dump or paid ISBNdb ($14.99/mo) before introducing any paid tier | Monetization plan review |
| **R-06** | Legal / Privacy | India DPDP Act 2023 breach from leaked college ID card images or unconsented student PII | Low | Critical | **Critical** | Encrypted private ephemeral bucket; purge ID images immediately post-decision; consent timestamp; erasure API | Automated 7-day sweep job; incident response runbook | Any unauthorized storage read |
| **R-07** | AI / Safety | LLM hallucinates product prices, voltages, pinouts, or nonexistent SKUs | High | Critical | **Critical** | Deterministic solver for compatibility; LLM never owns specs/prices; post-generation numeric & ID verifier | Fall back to structured DB template card when verifier fails | Numeric verifier rejection rate >2% |
| **R-08** | Security | Prompt injection embedded inside pasted/external reviews manipulates ranking or assistant responses | Medium | High | **High** | XML untrusted-data isolation, character sanitization, read-only tool allowlist, zero SQL/shell tools | Adversarial regression suite blocking CI merges | Suspicious tool-call anomaly |
| **R-09** | ML Quality | Review authenticity model flags genuine enthusiastic 5-star student reviews as `suspicious` | Medium | High | **High** | Balanced training loss, threshold tuning capping genuine-positive FPR ≤ 8%, abstention class `insufficient_evidence` | Human appeal/override queue; epistemic disclaimer always visible | User disputes >5% or FPR >8% |
| **R-10** | ML Quality | Domain shift between offline academic review datasets (Tier 3) and Indian engineering student phrasing | High | Medium | **Medium** | Treat Tier 3 as pre-training baseline; track ECE calibration drift; retrain incrementally once native corpus grows | Default to `insufficient_evidence` on low-confidence out-of-distribution text | Calibration ECE >0.08 |
| **R-11** | Compatibility | Missing or noisy component specs cause false-safe compatibility result (user burns ESP32) | Medium | Critical | **Critical** | Output `insufficient_spec_data` (never `compatible`) when voltage/current/bus specs are unverified; conservative 1.25× motor & 0.8× PSU derating | Prominent manual datasheet verification link on every build | Any reported hardware mismatch |
| **R-12** | Data Integrity | Variant mixing corrupts price history (e.g., 8GB vs 16GB laptop or Indian vs US book edition) | Medium | High | **High** | Enforce strict `sku_fingerprint` key on `product_variants`; quarantine ambiguous offers for review | Automated anomaly detector blocking >45% single-day jumps pending manual confirm | Sudden implausible price jump |
| **R-13** | Financial | Unexpected LLM API or SerpApi/Upstash bill spike from abuse or background polling loops | Medium | High | **High** | Redis rate limits, daily LLM user quotas, Upstash fixed tier for Celery, hard cloud budget caps | Automatic circuit breaker switching assistant to static glossary/search mode | Spend ≥ 80% monthly cap |
| **R-14** | Cost / Scope | Enterprise student verification (SheerID ~\$50k+/yr) breaks MVP budget | Certain | High | **High** | In-house `.ac.in`/`.edu.in` OTP + moderated ID upload queue (ADR-010) | Upgrade only if revenue/partner volume justifies SheerID | Partner explicitly requires SheerID |
| **R-15** | Marketplace | Fraud/no-show/unsafe meetup or defective gear disputes in peer second-hand/rental deals | Medium | High | **High** | Verified students only; mandatory condition rubric; non-escrow disclaimer; campus public-spot meetup checklist | Listing freeze/ban moderation workflow; report button | Spike in flagged listings |
| **R-16** | Environment | Local dev host runs Python 3.14 & lacks Docker, causing ML wheel install failures | High | Medium | **Medium** | Pin backend runtime to **Python 3.12** via Docker Compose (ADR-003) | Secondary local Python 3.12 venv + native PostgreSQL 16 | Wheel compilation error |
| **R-17** | Scope Creep | 60 features across 6 modules cause delayed launch or half-finished mocks | High | High | **High** | Strict phased delivery (Milestones M1–M4); **no fake mockups**; clear module exit gates | Ship Milestone M1 (Phase 4) early before Phase 8 ecosystem | Slippage >2 weeks in a phase |
| **R-18** | Data Freshness | Third-party API downtime leaves stale prices looking misleadingly current | Medium | Medium | **Medium** | Strict 5-tier staleness badges (`live`, `recent`, `aging`, `stale`, `unavailable`); Celery backoff & circuit breaker | Auto-demote unrefreshed offers >7 days out of "Live Cheapest" claims | Connector error rate >25% |
| **R-19** | Security / Availability | Redis rate limiter (`app/core/rate_limit.py`) currently fails open if Redis is unreachable, allowing brute-force/flood traffic during Redis outages | Medium | High | **High** | Acceptable only in local dev/test. **Required before staging/production**: (1) add `RATE_LIMIT_FAIL_CLOSED=true` default on `/auth/*` and `/verification/*` in non-dev envs, (2) run Redis Sentinel / managed HA, (3) bounded in-process token-bucket fallback for non-auth endpoints, (4) alert on `rate_limit_redis_unavailable` log spikes | Edge/WAF/reverse-proxy IP rate limiting (Cloudflare / Nginx) as secondary guard | Any `rate_limit_redis_unavailable` log event |

---

## 3. Summary of Prompt Contradictions & Ambiguities Resolved in Phase 0

1. **Free/Legal Data Collection vs Live Retail Prices & Reviews**: Resolved via provider-independent adapters, official electronics distributor APIs, 4-tier compliant review architecture, and honest staleness/unavailability badges.
2. **Enterprise Student Verification vs Affordable Dev Budget**: Resolved via in-house `.ac.in`/`.edu.in` OTP + moderated ephemeral ID uploads instead of \$50k+/yr SheerID.
3. **Curriculum Maintenance Governance**: Unspecified in prompt; resolved via versioned JSON/YAML curriculum imports, AICTE baseline templates, and College Admin moderation workflow.
4. **Marketplace Payment/Escrow Liability**: Unspecified in prompt; resolved via non-custodial MVP discovery + messaging + campus meetup safety checklists (escrow deferred to v2 with legal counsel).
5. **AR/3D Showroom Asset Sourcing**: Unspecified in prompt; resolved via polymorphic `product_media` (`glb`, `usdz`) ready for progressive WebXR enhancement without core rewrites.
6. **India DPDP Act 2023 Compliance**: Omitted in prompt; proactively embedded into `SECURITY_DESIGN.md` and `DATABASE_DESIGN.md`.
7. **Free-Tier LLM Privacy**: Verified Gemini free tier may use inputs to improve models — explicitly prohibited for user/PII payloads (paid tier required for staging/prod).
