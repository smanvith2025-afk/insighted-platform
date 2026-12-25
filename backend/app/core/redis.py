"""Async Redis 7 client helpers."""

from __future__ import annotations

from redis.asyncio import Redis

from app.core.config import settings

_redis_client: Redis | None = None


def get_redis() -> Redis:
    """Return lazily initialized async Redis client."""
    global _redis_client
    if _redis_client is None:
        _redis_client = Redis.from_url(settings.redis_url, decode_responses=True)
    return _redis_client


async def close_redis() -> None:
    """Close shared async Redis client on shutdown, clearing global ref before awaiting close."""
    global _redis_client
    client = _redis_client
    _redis_client = None
    if client is not None:
        await client.aclose()


def reset_redis_after_fork() -> None:
    """Drop inherited async Redis client reference in a forked child without closing parent sockets."""
    global _redis_client
    _redis_client = None


async def check_redis_connection() -> tuple[bool, str | None]:
    """Verify Redis connectivity via PING."""
    try:
        client = Redis.from_url(settings.redis_url, decode_responses=True, socket_timeout=2.0)
        try:
            pong = await client.ping()
            return bool(pong), None
        finally:
            await client.aclose()
    except Exception as exc:  # pragma: no cover - verified in readiness tests
        return False, type(exc).__name__
