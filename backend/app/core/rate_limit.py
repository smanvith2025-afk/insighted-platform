"""Redis 7 sliding-window rate limiter dependency returning RFC 7807 HTTP 429."""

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
) -> None:
    """Apply a Redis sliding-window rate limit using a sorted set."""
    if not settings.rate_limit_enabled:
        return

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
        logger.warning("rate_limit_redis_unavailable", scope=scope, error=type(exc).__name__)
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
        )

    return _dependency
