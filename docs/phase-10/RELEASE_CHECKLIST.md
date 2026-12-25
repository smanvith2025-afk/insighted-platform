# InsightEd — Production Release Checklist (Phase 10)

- [ ] Explicit approval obtained to merge `feat/open-world-discovery` into `main`
- [ ] All `.env` secrets rotated (no dev defaults for `JWT_SECRET_KEY`, `HASH_SALT`, `ID_ENCRYPTION_KEY`)
- [ ] `APP_ENV=production`, `COOKIE_SECURE=true`, `RATE_LIMIT_ENABLED=true`, `RATE_LIMIT_FAIL_CLOSED=true`
- [ ] Redis Sentinel / managed HA provisioned with alerting on `rate_limit_redis_unavailable` (R-19)
- [ ] Edge WAF & TLS 1.2/1.3 reverse proxy configured (`deploy/nginx.conf`)
- [ ] `/metrics` restricted to private monitoring network CIDRs
- [ ] SMTP provider verified for email verification and password reset (`EMAIL_PROVIDER=smtp`)
- [ ] Commercial provider APIs left disabled unless authorized credentials & contracts are active
- [ ] `OPEN_WORLD_BROWSER_ENABLED=false` unless browser worker intentionally enabled on isolated node
- [ ] Recent `pg_dump` backup tested via disposable restore runbook
- [ ] CI green: Ruff, strict mypy, pytest, ESLint, `tsc --noEmit`, Vitest, `npm audit --omit=dev`, Playwright E2E
- [ ] Explicit owner sign-off prior to public deployment
