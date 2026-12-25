"""Robots.txt + source-permission policy guard for Open-World Discovery.

robots.txt alone is NEVER treated as proof of legal permission: a URL is permitted
only when BOTH source permission metadata AND robots.txt allow fetching.
"""

from __future__ import annotations

import contextlib
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx
import structlog

from app.core.config import settings
from app.core.redis import get_redis
from app.core.safe_http import DnsResolver, SafeHttpClient, SafeHttpError, validate_https_url
from app.modules.discovery.open_world.models import DiscoverySource

logger = structlog.get_logger(__name__)

_ROBOTS_CACHE_TTL_SECONDS = 86_400


def _host_matches_allowlist(host: str, allowed_hosts: list[str]) -> bool:
    norm_host = host.lower().rstrip(".")
    for allowed in allowed_hosts:
        norm_allowed = allowed.lower().rstrip(".")
        if norm_host == norm_allowed:
            return True
    return False


async def fetch_robots_txt(
    host: str,
    *,
    allowed_hosts: tuple[str, ...],
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
) -> str | None:
    """Fetch robots.txt via SSRF-hardened SafeHttpClient and cache in Redis (24h)."""
    norm_host = host.lower().rstrip(".")
    cache_key = f"robots:{norm_host}"
    try:
        cached = await get_redis().get(cache_key)
        if cached is not None:
            return str(cached)
    except Exception:
        pass

    client = SafeHttpClient(
        provider_key="robots_guard",
        allowed_hosts=allowed_hosts,
        read_timeout=5.0,
        max_bytes=262_144,
        max_retries=0,
        transport=transport,
        resolver=resolver,
    )
    url = f"https://{norm_host}/robots.txt"
    try:
        resp = await client.request(
            "GET",
            url,
            headers={"User-Agent": settings.discovery_bot_user_agent},
            allowed_content_types=("text/plain", "application/octet-stream"),
            allow_404=True,
        )
        body = resp.body.decode("utf-8", errors="replace") if resp.status_code == 200 else ""
    except SafeHttpError as exc:
        logger.info("robots_fetch_failed", host=norm_host, code=exc.code)
        return None
    except Exception as exc:
        logger.info("robots_fetch_error", host=norm_host, error_type=type(exc).__name__)
        return None

    with contextlib.suppress(Exception):
        await get_redis().set(cache_key, body, ex=_ROBOTS_CACHE_TTL_SECONDS)
    return body


def evaluate_robots_rules(robots_txt: str, url: str, user_agent: str | None = None) -> bool:
    """Return True if parsed robots.txt allows fetching `url`."""
    if not robots_txt.strip():
        return True
    parser = RobotFileParser()
    parser.parse(robots_txt.splitlines())
    ua = user_agent or settings.discovery_bot_user_agent
    return bool(parser.can_fetch(ua, url))


async def is_source_url_permitted(
    source: DiscoverySource,
    url: str,
    *,
    check_remote_robots: bool = True,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
) -> tuple[bool, str]:
    """Enforce combined permission_status + host allowlist + robots.txt check."""
    if source.permission_status != "permitted":
        return False, f"source_permission_{source.permission_status}"
    if source.terms_review_status == "restricted_by_tos":
        return False, "restricted_by_tos"
    if source.robots_policy_status == "disallowed":
        return False, "robots_policy_disallowed"
    if source.activation_status != "enabled":
        return False, f"source_{source.activation_status}"

    allowed = list(source.allowed_hosts or [])
    if not allowed:
        return False, "no_allowed_hosts_configured"

    try:
        validate_https_url(url, allowed_hosts=tuple(allowed))
    except SafeHttpError as exc:
        return False, exc.code

    host = urlsplit(url).hostname or ""
    if not _host_matches_allowlist(host, allowed):
        return False, "host_not_allowlisted"

    if not check_remote_robots:
        return True, "permitted"

    robots_txt = await fetch_robots_txt(
        host,
        allowed_hosts=tuple(allowed),
        transport=transport,
        resolver=resolver,
    )
    if robots_txt is None:
        return False, "robots_unavailable_fail_closed"
    if not evaluate_robots_rules(robots_txt, url):
        return False, "robots_disallowed"
    return True, "permitted"
