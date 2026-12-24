"""Redis 7 sliding-window rate limiter dependency returning RFC 7807 HTTP 429.

R-19 Safeguard:
- In staging/production (`APP_ENV` outside `development`/`test`), startup config
  validation enforces both `RATE_LIMIT_ENABLED=true` and `RATE_LIMIT_FAIL_CLOSED=true`.
  Any Redis outage raises HTTP 503 with `Retry-After: 30` instead of failing open.
- In local `development`/`test`, `RATE_LIMIT_FAIL_CLOSED=false` allows transient
  container restarts to fail open with a structured `rate_limit_redis_unavailable`
  warning log.
- Production HA deployment still requires Redis Sentinel / managed HA, alerting on
  `rate_limit_redis_unavailable` log events, and edge/WAF rate limiting (R-19).
"""

from __future__ import annotations

import math
import time
import uuid
from collections.abc import Callable, Coroutine
from typing import Any

import structlog
from fastapi import HTTPException, Request, Response, status

from app.core.config import settings
from app.core.redis import get_redis
from app.core.security import extract_client_ip, salted_hash

logger = structlog.get_logger(__name__)


async def enforce_rate_limit(
    *,
    scope: str,
    identifier: str,
    limit: int,
    window_seconds: int,
    response: Response | None = None,
    fail_closed_on_outage: bool | None = None,
) -> None:
    """Apply a Redis sliding-window rate limit using a sorted set."""
    if not settings.rate_limit_enabled:
        return

    should_fail_closed = (
        fail_closed_on_outage
        if fail_closed_on_outage is not None
        else (not settings.is_dev_or_test) or settings.rate_limit_fail_closed
    )

    hashed_id = salted_hash(identifier)[:32]
    key = f"rl:{scope}:{hashed_id}"
    now_ms = int(time.time() * 1000)
    window_start_ms = now_ms - (window_seconds * 1000)
    member = f"{now_ms}:{uuid.uuid4().hex[:8]}"

    try:
        redis = get_redis()
        pipe = redis.pipeline(transaction=True)
        pipe.zremrangebyscore(key, 0, window_start_ms)
        pipe.zcard(key)
        pipe.zadd(key, {member: now_ms})
        pipe.expire(key, window_seconds + 5)
        results = await pipe.execute()
        current_count = int(results[1]) + 1
    except Exception as exc:
        logger.warning(
            "rate_limit_redis_unavailable",
            scope=scope,
            error=type(exc).__name__,
            fail_closed=should_fail_closed,
        )
        if should_fail_closed:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Rate limiting service temporarily unavailable. Please try again shortly.",
                headers={"Retry-After": "30"},
            ) from exc
        return

    remaining = max(0, limit - current_count)
    if response is not None:
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(remaining)

    if current_count > limit:
        retry_after = max(1, math.ceil(window_seconds / 2))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Rate limit exceeded. Please try again later.",
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )


def rate_limit_ip(
    scope: str,
    limit: int,
    window_seconds: int,
    *,
    fail_closed_on_outage: bool | None = None,
) -> Callable[[Request, Response], Coroutine[Any, Any, None]]:
    """FastAPI dependency rate-limiting requests by client IP address."""

    async def _dependency(request: Request, response: Response) -> None:
        ip = extract_client_ip(request) or "unknown"
        await enforce_rate_limit(
            scope=scope,
            identifier=ip,
            limit=limit,
            window_seconds=window_seconds,
            response=response,
            fail_closed_on_outage=fail_closed_on_outage,
        )

    return _dependency
