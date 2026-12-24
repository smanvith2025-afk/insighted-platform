# InsightEd — Phase 4 Security, Privacy & Compliance Review

**Document Status**: Checkpoint 4B Implemented & Audit-Remediated (`B-01`–`B-13`: `httpcore` translation, `certifi` bundle, redirect SSRF logging, recursive container secret redaction, atomic Redis Lua quota + `SET NX` probe lock, leading-whitespace CSV formula rejection, disabled Tier-3 stub lock); `R-19` Remains **HIGH**  
**Date**: `2026-12-24`  
**Preserved Baseline**: Phase 3 Argon2id auth, short-lived JWT + opaque hashed refresh rotation, dual CSRF protection, RBAC, DPDP erasure, AES-256-GCM ephemeral ID storage, and **`R-19` retained as HIGH**.

---

## 1. Threat Surface Added in Phase 4

Phase 4 introduces **outbound third-party HTTP integrations**, **external untrusted product/seller data**, **student-submitted URLs/prices**, **affiliate links**, and **private watchlists/alerts**. Each requires explicit controls before code merges.

| Threat / Control Domain | Risk | Mandatory Phase 4 Security Control |
|---|---|---|
| **API Credential Protection** | Secret leakage into DB, Git, frontend bundle, or logs | Store secrets **solely** in environment variables (never in `provider_configs`, frontend `NEXT_PUBLIC_*`, or API responses). DB stores only `credentials_env_prefix` and exposes boolean `credentials_configured`. Scrub `Authorization`, `api_key`, `client_secret`, and `Fk-Affiliate-Token` from structured logs and `provider_sync_runs.error_summary`. |
| **SSRF & DNS Rebinding** | Malicious URL in provider redirect, community report, or partner CSV hits localhost/cloud metadata (`169.254.169.254`, `127.0.0.0/8`, `10.0.0.0/8`, `172.16.0.0/12`, `192.168.0.0/16`, `::1`, `fc00::/7`) | Single shared `SafeHttpClient`: HTTPS-only; strict hostname allowlist (`provider_configs.allowed_hosts`); resolve DNS and reject any private/loopback/link-local/multicast/reserved IP **before** connecting; disable blind redirects (re-validate every redirect target against allowlist + public IP); `timeout <= 8s`; hard `max_bytes = 2 MB` response cap. Community report URLs are **validated syntactically & stored as outbound links only — backend never fetches arbitrary user-submitted URLs!** |
| **Product URL & Image Validation** | Phishing links, `javascript:` URIs, hotlink tracking, malicious SVG/oversized media | Reject any non-`https://` scheme (`javascript:`, `data:`, `file:`, `http://` disallowed in stored links except explicitly allowlisted dev fixtures). Render all external seller links with `rel="noopener noreferrer nofollow sponsored"`. Allowlist product image hosts (Digi-Key, Mouser, Element14, Open Library CDN); never proxy untrusted remote SVGs inline (prefer `<img>` + CSP `img-src` allowlist); enforce `Content-Type` + magic-byte checks if caching thumbnails locally. |
| **XSS & HTML Injection** | Seller descriptions/titles contain `<script>` or event handlers | Strip **all** HTML tags & control characters during ingestion into plain UTF-8 text (e.g., strict sanitizer / plain-text parser). Never render external product content with `dangerouslySetInnerHTML`. React auto-escaping remains mandatory everywhere. |
| **Prompt Injection Isolation** | Malicious seller titles/notes contain instructions targeting downstream AI (`S9` Phase 7) | Store external content in dedicated plain-text fields with provenance `is_untrusted_external = true` (contract metadata for Phase 7). Enforce explicit XML delimiter isolation and read-only tool boundaries when `S9` consumes catalog fields later. Zero LLM calls run against raw seller content in Phase 4. |
| **Affiliate Disclosure & ToS** | Undisclosed commissions or Terms of Service breach | Every offer response carries `is_affiliate: bool` and `affiliate_disclosure`. UI displays clear disclosure banner near outbound merchant/affiliate links (*"InsightEd may earn a small commission at no extra cost; rankings remain strictly deterministic"*). Preserve provider attribution requirements and never bypass WAF/CAPTCHA/robots.txt. |
| **Watchlist & Alert Privacy (DPDP 2023)** | Unauthorized reading of another student's watchlist/budget or unconsented alert emails | Strict owner-only authorization (`user_id == current_user.id`; non-owned returns `404` to prevent IDOR enumeration). Email price alerts default `channel_email = false` (explicit opt-in + one-click pause/delete). Extend Phase 3 DPDP erasure workflow so deleting a user cascades `student_watchlists` and `price_alerts` while preserving shared `products`, `offers`, and `price_history`. |
| **Community Price Abuse / Poisoning** | Fake low prices manipulate student buying decisions or trigger spam alerts | Restrict `POST /api/v1/offers/community-report` to verified students (`is_student_verified == true`), rate limit `10/day` & `5/min` (fail-closed), segregate strictly under `price_state='community_verified'`, **never** overwrite official API offers, **never** trigger automated price alerts, and apply the >45% anomaly guard (`offer_conflict_logs`). |
| **Partner CSV Upload Safety** | Oversized file DoS, CSV formula injection (`=CMD|...`), malicious URLs | `platform_admin` only + CSRF; max `5 MB`; dry-run default; strict header/type validation; neutralize leading `=`, `+`, `-`, `@` on export; atomic DB transaction rollback on validation failure. |
| **Admin RBAC & Audit Trail** | Privilege escalation to enable paid APIs or approve bad merges | All `/api/v1/admin/providers/*` and `/api/v1/admin/data-quality/*` require `platform_admin` (`college_admin` and `student` → `403`). Enabling Tier-3 paid providers requires explicit `paid_approval_confirmed=true` + configured env key. Every config change, sync trigger, quarantine merge/rejection, and CSV import writes to `audit_logs` (no secrets). |

---

## 2. Preservation of Phase 3 Security Controls & `R-19`

1. **Zero Auth Regressions**: Phase 4 adds **no** changes to Argon2id hashing, JWT lifetimes, opaque refresh-token rotation/family revocation, HttpOnly/SameSite/Secure cookie flags, or dual CSRF verification.
2. **Fail-Closed Rate Limiting**: Write endpoints (`community-report`, `watchlist`, `price-alerts`, `/admin/*`) enforce Redis rate limiting under existing fail-closed production semantics.
3. **`R-19` Status Unchanged — Remains `HIGH`**: Phase 4 does **NOT** resolve or downgrade `R-19`. The four operational requirements remain tracked for Phase 10 production deployment:
   1. Redis Sentinel or managed Redis HA.
   2. Automated alerting on `rate_limit_redis_unavailable`.
   3. Bounded in-process token-bucket fallback for non-auth reads.
   4. Edge / WAF rate limiting.

---

## 3. Outbound Security Checklist for Checkpoint Reviews

- [x] No hardcoded API keys or `.env` entries committed.
- [x] All outbound provider calls flow exclusively through `SafeHttpClient` (verified by unit tests blocking `127.0.0.1`, `169.254.169.254`, `10.0.0.1`, `::1`, `::ffff:127.0.0.1`, CGNAT `100.64.0.1`, DNS rebinding, non-allowlisted hosts, and malicious `302` redirects).
- [ ] `POST /api/v1/offers/community-report` never performs server-side HTTP fetch of user-supplied `seller_url` *(Phase 4C)*.
- [x] `platform_admin` RBAC verified against anonymous, `student`, and `college_admin` tokens across every 4B `/admin/providers*` & 4A `/admin/data-quality/*` route.
- [ ] Cross-user IDOR tests confirm Student A cannot read/edit/delete Student B's watchlist or price alerts *(Phase 4C)*.
- [x] External strings containing `<script>` / HTML tags are stripped via `sanitize_text` during ingestion (frontend Vitest escaping deferred to 4D).
- [x] Tier-1, Tier-2, and Tier-3 providers all remain `is_enabled=false` in DB seed and defaults.
