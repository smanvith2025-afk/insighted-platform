"""Sandboxed Playwright Chromium worker pool for permitted JS-rendered pages.

Security invariants:
- Never depends on Antigravity or Chrome DevTools MCP — runs standalone inside backend/Celery.
- Reuses `validate_https_url` and `is_public_ip` from `SafeHttpClient`.
- Intercepts EVERY request via `page.route("**/*", ...)` to block:
  - Non-HTTPS protocols, private/loopback/metadata IPs, and non-allowlisted hosts
  - Unnecessary heavy assets (`image`, `media`, `font`, `stylesheet`)
- Aborts immediately on WAF/CAPTCHA challenges (`access_prohibited`), NEVER bypassing them.
- Enforces bounded concurrency semaphore, navigation timeouts, and max HTML byte ceiling.
"""

from __future__ import annotations

import asyncio
import os
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import structlog
from celery.exceptions import SoftTimeLimitExceeded

from app.core.config import settings
from app.core.safe_http import DnsResolver, SafeHttpError, is_public_ip, validate_https_url
from app.modules.discovery.open_world.extractors import detect_waf_or_captcha

logger = structlog.get_logger(__name__)

_BLOCKED_RESOURCE_TYPES = frozenset({"image", "media", "font", "stylesheet"})
_DEFAULT_PAGE_CLOSE_TIMEOUT_SECONDS = 2.0
_DEFAULT_CONTEXT_CLOSE_TIMEOUT_SECONDS = 2.0
_DEFAULT_BROWSER_CLOSE_TIMEOUT_SECONDS = 3.0


class BrowserExtractionError(Exception):
    """Structured browser worker failure."""

    def __init__(self, message: str, *, classification: str = "extraction_failed") -> None:
        super().__init__(message)
        self.classification = classification


@dataclass(frozen=True)
class BrowserFetchResult:
    url: str
    final_url: str
    status_code: int
    html: str
    elapsed_ms: int


async def _default_dns_resolver(host: str, port: int = 443) -> list[str]:
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list({str(info[4][0]) for info in infos if info[4]})


async def validate_browser_request_url(
    url: str,
    *,
    allowed_hosts: tuple[str, ...],
    resolver: DnsResolver | None = None,
) -> None:
    """Validate URL scheme, host allowlist, and post-DNS public IP invariants."""
    try:
        validate_https_url(url, allowed_hosts=allowed_hosts)
    except SafeHttpError as exc:
        raise BrowserExtractionError(str(exc), classification="ssrf_blocked") from exc
    host = (urlsplit(url).hostname or "").strip().lower().rstrip(".")
    resolve_fn = resolver or _default_dns_resolver
    try:
        ips = await resolve_fn(host, 443)
    except Exception as exc:
        raise BrowserExtractionError(
            f"DNS resolution failed for {host}",
            classification="source_unavailable",
        ) from exc
    if not ips:
        raise BrowserExtractionError(f"Empty DNS resolution for {host}", classification="source_unavailable")
    for ip_str in ips:
        if not is_public_ip(ip_str):
            raise BrowserExtractionError(
                f"Blocked non-public IP {ip_str} for host {host}",
                classification="ssrf_blocked",
            )


class BrowserExtractionPool:
    """Lazy, process- and event-loop-affine Playwright Chromium browser manager."""

    def __init__(
        self,
        *,
        max_concurrency: int | None = None,
        timeout_seconds: float | None = None,
        max_page_bytes: int | None = None,
        close_timeout_seconds: float = _DEFAULT_BROWSER_CLOSE_TIMEOUT_SECONDS,
        playwright_factory: Callable[[], Any] | None = None,
    ) -> None:
        self._max_concurrency = max_concurrency or settings.open_world_browser_max_concurrency
        self._timeout_seconds = timeout_seconds or settings.open_world_browser_timeout_seconds
        self._max_page_bytes = max_page_bytes or settings.open_world_max_page_bytes
        self._close_timeout_seconds = close_timeout_seconds
        self._page_close_timeout_seconds = min(_DEFAULT_PAGE_CLOSE_TIMEOUT_SECONDS, close_timeout_seconds)
        self._context_close_timeout_seconds = min(
            _DEFAULT_CONTEXT_CLOSE_TIMEOUT_SECONDS, close_timeout_seconds
        )
        self._playwright_factory = playwright_factory
        self._pid: int = os.getpid()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock: asyncio.Lock | None = None
        self._semaphore: asyncio.Semaphore | None = None
        self._playwright: Any = None
        self._browser: Any = None
        self._last_used: float = 0.0

    @property
    def bound_loop(self) -> asyncio.AbstractEventLoop | None:
        return self._loop

    @property
    def owner_pid(self) -> int:
        return self._pid

    def reset_after_fork(self) -> None:
        """Detach inherited browser/loop state in a forked child without touching parent sockets."""
        self._browser = None
        self._playwright = None
        self._loop = None
        self._lock = None
        self._semaphore = None
        self._pid = os.getpid()

    def _is_browser_connected(self) -> bool:
        if self._browser is None:
            return False
        if hasattr(self._browser, "is_connected"):
            return bool(self._browser.is_connected())
        return True

    def _ensure_loop_primitives(
        self,
    ) -> tuple[asyncio.AbstractEventLoop, asyncio.Lock, asyncio.Semaphore]:
        running_loop = asyncio.get_running_loop()
        if self._pid != os.getpid():
            self.reset_after_fork()
        if self._loop is not None and self._loop is not running_loop:
            if self._browser is not None or self._playwright is not None:
                if self._loop.is_closed():
                    logger.warning("playwright_pool_detached_closed_loop")
                    self._browser = None
                    self._playwright = None
                else:
                    raise RuntimeError(
                        "BrowserExtractionPool cannot be reused across different active event loops."
                    )
            self._loop = None
            self._lock = None
            self._semaphore = None
        if self._loop is None or self._lock is None or self._semaphore is None:
            self._loop = running_loop
            self._lock = asyncio.Lock()
            self._semaphore = asyncio.Semaphore(self._max_concurrency)
        return running_loop, self._lock, self._semaphore

    async def _close_unlocked(self) -> None:
        browser = self._browser
        playwright = self._playwright
        # Clear handles up front so failed/timed-out teardown never leaves pool falsely healthy.
        self._browser = None
        self._playwright = None
        if browser is not None:
            try:
                await asyncio.wait_for(browser.close(), timeout=self._close_timeout_seconds)
            except TimeoutError:
                logger.warning(
                    "playwright_browser_close_timeout",
                    timeout_seconds=self._close_timeout_seconds,
                    pid=os.getpid(),
                )
            except Exception as exc:
                logger.warning(
                    "playwright_browser_close_failed",
                    error_type=type(exc).__name__,
                    pid=os.getpid(),
                )
        if playwright is not None:
            try:
                await asyncio.wait_for(playwright.stop(), timeout=self._close_timeout_seconds)
            except TimeoutError:
                logger.warning(
                    "playwright_driver_stop_timeout",
                    timeout_seconds=self._close_timeout_seconds,
                    pid=os.getpid(),
                )
            except Exception as exc:
                logger.warning(
                    "playwright_driver_stop_failed",
                    error_type=type(exc).__name__,
                    pid=os.getpid(),
                )

    async def _ensure_browser(
        self,
        running_loop: asyncio.AbstractEventLoop | None = None,
        lock: asyncio.Lock | None = None,
    ) -> Any:
        if running_loop is None or lock is None:
            running_loop, lock, _ = self._ensure_loop_primitives()
        async with lock:
            if self._browser is not None and self._loop is running_loop and self._is_browser_connected():
                return self._browser
            if self._browser is not None or self._playwright is not None:
                await self._close_unlocked()
            pw_factory = self._playwright_factory
            if pw_factory is None:
                try:
                    from playwright.async_api import async_playwright
                except ImportError as exc:
                    raise BrowserExtractionError(
                        "Playwright is not installed in runtime environment.",
                        classification="source_unavailable",
                    ) from exc
                pw_factory = async_playwright
            try:
                self._playwright = await pw_factory().start()
                self._browser = await self._playwright.chromium.launch(
                    headless=True,
                    args=[
                        "--no-sandbox",
                        "--disable-setuid-sandbox",
                        "--disable-dev-shm-usage",
                        "--disable-gpu",
                        "--disable-extensions",
                    ],
                )
            except Exception:
                await self._close_unlocked()
                raise
            self._loop = running_loop
            self._pid = os.getpid()
            self._last_used = time.monotonic()
            logger.info(
                "playwright_browser_started",
                max_concurrency=self._max_concurrency,
                pid=self._pid,
            )
            return self._browser

    async def fetch_rendered_html(
        self,
        url: str,
        *,
        allowed_hosts: tuple[str, ...],
        resolver: DnsResolver | None = None,
        timeout_seconds: float | None = None,
        max_page_bytes: int | None = None,
    ) -> BrowserFetchResult:
        """Render an explicitly permitted URL in headless Chromium with SSRF route guards."""
        if not settings.open_world_browser_enabled:
            raise BrowserExtractionError("Browser extraction is disabled.", classification="source_unavailable")

        try:
            await validate_browser_request_url(url, allowed_hosts=allowed_hosts, resolver=resolver)
        except SafeHttpError as exc:
            raise BrowserExtractionError(str(exc), classification="ssrf_blocked") from exc

        eff_timeout_ms = int((timeout_seconds or self._timeout_seconds) * 1000)
        eff_max_bytes = max_page_bytes or self._max_page_bytes
        start = time.monotonic()

        running_loop, lock, semaphore = self._ensure_loop_primitives()
        async with semaphore:
            context: Any = None
            page: Any = None
            reset_browser = False
            try:
                browser = await self._ensure_browser(running_loop, lock)
                context = await browser.new_context(
                    user_agent=settings.discovery_bot_user_agent,
                    java_script_enabled=True,
                    ignore_https_errors=False,
                )
                page = await context.new_page()

                async def _route_guard(route: Any) -> None:
                    req = route.request
                    if req.resource_type in _BLOCKED_RESOURCE_TYPES:
                        await route.abort()
                        return
                    try:
                        await validate_browser_request_url(
                            req.url,
                            allowed_hosts=allowed_hosts,
                            resolver=resolver,
                        )
                    except (SafeHttpError, BrowserExtractionError):
                        await route.abort()
                        return
                    await route.continue_()

                await page.route("**/*", _route_guard)
                response = await page.goto(url, wait_until="domcontentloaded", timeout=eff_timeout_ms)
                status_code = int(response.status) if response is not None else 0
                final_url = str(page.url or url)
                try:
                    await validate_browser_request_url(
                        final_url,
                        allowed_hosts=allowed_hosts,
                        resolver=resolver,
                    )
                except (SafeHttpError, BrowserExtractionError) as exc:
                    raise BrowserExtractionError(
                        f"Redirect violated SSRF allowlist: {exc}",
                        classification="ssrf_blocked",
                    ) from exc

                html = await page.content()
                if len(html.encode("utf-8")) > eff_max_bytes:
                    raise BrowserExtractionError(
                        f"Rendered page exceeded {eff_max_bytes} byte limit.",
                        classification="response_too_large",
                    )
                if detect_waf_or_captcha(html, status_code=status_code):
                    raise BrowserExtractionError(
                        "WAF or CAPTCHA challenge detected; aborting without bypass.",
                        classification="access_prohibited",
                    )
                self._last_used = time.monotonic()
                elapsed_ms = int((time.monotonic() - start) * 1000)
                return BrowserFetchResult(
                    url=url,
                    final_url=final_url,
                    status_code=status_code,
                    html=html,
                    elapsed_ms=elapsed_ms,
                )
            except SoftTimeLimitExceeded:
                logger.warning("playwright_soft_time_limit_exceeded", url=url, pid=os.getpid())
                reset_browser = True
                raise
            except BrowserExtractionError:
                raise
            except TimeoutError as exc:
                if not self._is_browser_connected():
                    reset_browser = True
                raise BrowserExtractionError("Browser navigation timed out.", classification="timeout") from exc
            except Exception as exc:
                msg = str(exc)
                cls = "timeout" if "timeout" in msg.lower() else "browser_error"
                if context is None or not self._is_browser_connected():
                    reset_browser = True
                raise BrowserExtractionError(f"Browser error: {type(exc).__name__}", classification=cls) from exc
            finally:
                if page is not None:
                    try:
                        await asyncio.wait_for(page.close(), timeout=self._page_close_timeout_seconds)
                    except (TimeoutError, Exception) as close_exc:
                        logger.warning(
                            "playwright_page_close_failed",
                            error_type=type(close_exc).__name__,
                            pid=os.getpid(),
                        )
                        reset_browser = True
                if context is not None:
                    try:
                        await asyncio.wait_for(context.close(), timeout=self._context_close_timeout_seconds)
                    except (TimeoutError, Exception) as close_exc:
                        logger.warning(
                            "playwright_context_close_failed",
                            error_type=type(close_exc).__name__,
                            pid=os.getpid(),
                        )
                        reset_browser = True
                if reset_browser:
                    async with lock:
                        await self._close_unlocked()

    async def health_check(self) -> dict[str, Any]:
        installed = False
        try:
            import playwright.async_api  # noqa: F401

            installed = True
        except ImportError:
            pass
        return {
            "enabled": settings.open_world_browser_enabled,
            "playwright_installed": installed,
            "browser_running": self._is_browser_connected(),
            "max_concurrency": self._max_concurrency,
        }

    async def close(self) -> None:
        if self._pid != os.getpid():
            self.reset_after_fork()
            return
        if self._browser is None and self._playwright is None:
            self._loop = None
            self._lock = None
            self._semaphore = None
            return
        running_loop = asyncio.get_running_loop()
        if self._loop is not None and self._loop is not running_loop:
            if self._loop.is_closed():
                logger.warning("playwright_pool_detached_closed_loop_on_close")
                self._browser = None
                self._playwright = None
                self._loop = None
                self._lock = None
                self._semaphore = None
                return
            raise RuntimeError("BrowserExtractionPool.close() must run on its owning event loop.")
        if self._lock is not None:
            async with self._lock:
                await self._close_unlocked()
        else:
            await self._close_unlocked()
        self._loop = None
        self._lock = None
        self._semaphore = None


browser_pool = BrowserExtractionPool()
