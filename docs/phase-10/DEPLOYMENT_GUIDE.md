# InsightEd — Production Deployment Guide (Phase 10)

> **Do NOT publicly deploy** until every item in [RELEASE_CHECKLIST.md](./RELEASE_CHECKLIST.md) is checked and explicitly approved.

## 1. Prerequisites
- Linux host with Docker Engine 26+ and Docker Compose v2.
- Managed PostgreSQL 16 (with `pg_trgm` and `btree_gist`) and Redis 7 HA / Sentinel (R-19).
- TLS certificate chain placed at `deploy/certs/fullchain.pem` and `deploy/certs/privkey.pem`.
- SMTP credentials for institutional email verification and password reset (`EMAIL_PROVIDER=smtp`).

## 2. Required Environment Variables
Generate cryptographically strong secrets — never reuse development defaults:
- `APP_ENV=production`
- `APP_DEBUG=false`
- `COOKIE_SECURE=true`
- `RATE_LIMIT_ENABLED=true`
- `RATE_LIMIT_FAIL_CLOSED=true`
- `JWT_SECRET_KEY` (≥ 32 random bytes)
- `HASH_SALT` (≥ 32 random bytes)
- `ID_ENCRYPTION_KEY` (base64-encoded 32 random bytes, stored in secret manager separate from DB/volumes)
- `CORS_ORIGINS=https://your-domain.example`
- `NEXT_PUBLIC_API_URL=https://your-domain.example`
- `OPEN_WORLD_BROWSER_ENABLED=false` (keep isolated unless intentionally enabled via `--profile browser`)

## 3. Startup Sequence
```bash
# 1. Verify production config & secrets
docker compose -f docker-compose.yml -f docker-compose.prod.yml config

# 2. Apply migrations (idempotent)
docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm backend alembic upgrade head

# 3. Start services behind TLS reverse proxy
docker compose -f docker-compose.yml -f docker-compose.prod.yml up -d
```

## 4. Observability
- Liveness: `GET /health/live`
- Readiness: `GET /health/ready` (verifies PostgreSQL + Alembic + Redis + Celery broker)
- Prometheus metrics: `GET /metrics` (restricted to internal/private CIDRs in `deploy/nginx.conf`)
