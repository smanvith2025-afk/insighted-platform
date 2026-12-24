"""SSRF-hardened async HTTP client for authorized external provider integrations.

Security invariants (ADR-020):
1. HTTPS-only scheme; embedded userinfo and control characters rejected.
2. Exact hostname allowlist enforcement (case-insensitive, trailing dot stripped).
3. DNS resolution rejects empty results and ANY non-public IP (RFC 1918, loopback,
   link-local/cloud metadata, CGNAT 100.64.0.0/10, multicast, reserved, unspecified,
   and IPv4-mapped IPv6 equivalents).
4. Socket-level DNS-rebinding defense: `_SsrfSafeNetworkBackend` validates DNS at
   connect time and dials the pinned validated IP while preserving TLS SNI and
   certificate hostname verification.
5. Blind redirects disabled (`follow_redirects=False`); every redirect hop is
   re-validated against scheme/allowlist/DNS and strips sensitive headers on host change.
6. Strict connect/read timeouts, streaming response-size ceiling (`max_bytes`),
   and Content-Type allowlist checking.
7. Structured audit logging with correlation IDs and automatic secret/URL redaction.
"""

from __future__ import annotations

import asyncio
import ipaddress
import random
import socket
import ssl
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlencode, urljoin, urlsplit, urlunsplit

import certifi
import httpcore
import httpx
import structlog

from app.core.ids import new_uuid7
from app.core.logging import scrub_text_secrets, scrub_url_secrets

logger = structlog.get_logger(__name__)

_CGNAT_NETWORK = ipaddress.ip_network("100.64.0.0/10")
_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_SENSITIVE_REDIRECT_HEADERS = frozenset(
    {
        "authorization",
        "cookie",
        "proxy-authorization",
        "x-digikey-client-id",
        "x-digikey-client-secret",
        "x-api-key",
        "fk-affiliate-token",
    }
)
_RATE_LIMIT_RESPONSE_HEADERS = frozenset(
    {
        "x-ratelimit-limit",
        "x-ratelimit-remaining",
        "x-ratelimit-reset",
        "x-ratelimit-resettime",
        "retry-after",
    }
)
_DEFAULT_ALLOWED_CONTENT_TYPES = ("application/json", "application/problem+json", "text/json")

DnsResolver = Callable[[str, int], Awaitable[list[str]]]
RateLimitHook = Callable[[], Awaitable[None]]
SleepFn = Callable[[float], Awaitable[None]]


class SafeHttpError(Exception):
    """Structured base error for SafeHttpClient failures."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "safe_http_error",
        status_code: int | None = None,
        retryable: bool = False,
        correlation_id: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.retryable = retryable
        self.correlation_id = correlation_id


class SsrfBlockedError(SafeHttpError):
    """Raised when URL, host allowlist, DNS resolution, or redirect violates SSRF policy."""

    def __init__(self, message: str, *, correlation_id: str | None = None) -> None:
        super().__init__(message, code="ssrf_blocked", retryable=False, correlation_id=correlation_id)


class ProviderTimeoutError(SafeHttpError):
    """Raised when connect or read exceeds configured timeout."""

    def __init__(self, message: str, *, correlation_id: str | None = None) -> None:
        super().__init__(message, code="provider_timeout", retryable=True, correlation_id=correlation_id)


class ResponseTooLargeError(SafeHttpError):
    """Raised when response body exceeds `max_bytes`."""

    def __init__(self, message: str, *, correlation_id: str | None = None) -> None:
        super().__init__(message, code="response_too_large", retryable=False, correlation_id=correlation_id)


class InvalidContentTypeError(SafeHttpError):
    """Raised when a 2xx response returns an unexpected Content-Type."""

    def __init__(self, message: str, *, correlation_id: str | None = None) -> None:
        super().__init__(message, code="invalid_content_type", retryable=False, correlation_id=correlation_id)


class ProviderAuthError(SafeHttpError):
    """Raised on HTTP 401/403 authentication or authorization failure (never retried)."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = 401,
        correlation_id: str | None = None,
    ) -> None:
        super().__init__(
            message,
            code="provider_auth_error",
            status_code=status_code,
            retryable=False,
            correlation_id=correlation_id,
        )


class ProviderRateLimitError(SafeHttpError):
    """Raised on HTTP 429 or local RPM throttle."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: float | None = None,
        status_code: int | None = 429,
        correlation_id: str | None = None,
        is_local_throttle: bool = False,
    ) -> None:
        super().__init__(
            message,
            code="provider_rate_limited",
            status_code=status_code,
            retryable=True,
            correlation_id=correlation_id,
        )
        self.retry_after_seconds = retry_after_seconds
        self.is_local_throttle = is_local_throttle


class ProviderUpstreamError(SafeHttpError):
    """Raised on upstream 4xx/5xx or transport errors."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        retryable: bool = True,
        correlation_id: str | None = None,
    ) -> None:
        super().__init__(
            message,
            code="provider_upstream_error",
            status_code=status_code,
            retryable=retryable,
            correlation_id=correlation_id,
        )


@dataclass(frozen=True)
class SafeHttpResponse:
    """Validated, size-bounded response returned by SafeHttpClient."""

    status_code: int
    headers: dict[str, str]
    body: bytes
    content_type: str
    final_url: str
    correlation_id: str
    elapsed_ms: int
    rate_limit_headers: dict[str, str] = field(default_factory=dict)


def _normalize_host(host: str) -> str:
    return host.strip().lower().rstrip(".")


def is_public_ip(ip_str: str) -> bool:
    """Return True only if `ip_str` is a globally routable public IP address."""
    try:
        addr = ipaddress.ip_address(ip_str.strip())
    except ValueError:
        return False
    if isinstance(addr, ipaddress.IPv6Address) and addr.ipv4_mapped is not None:
        addr = addr.ipv4_mapped
    if isinstance(addr, ipaddress.IPv4Address) and addr in _CGNAT_NETWORK:
        return False
    return bool(
        addr.is_global
        and not addr.is_private
        and not addr.is_loopback
        and not addr.is_link_local
        and not addr.is_multicast
        and not addr.is_reserved
        and not addr.is_unspecified
    )


def validate_https_url(
    url: str,
    *,
    allowed_hosts: Sequence[str],
    correlation_id: str | None = None,
) -> tuple[str, str, int]:
    """Validate URL scheme, userinfo, control chars, and exact host allowlist.

    Returns `(normalized_url, normalized_host, port)`.
    """
    if not url or any(ord(ch) < 32 or ord(ch) == 127 for ch in url):
        raise SsrfBlockedError("URL is empty or contains control characters.", correlation_id=correlation_id)
    try:
        parts = urlsplit(url)
    except ValueError as exc:
        raise SsrfBlockedError("Malformed URL.", correlation_id=correlation_id) from exc

    if parts.scheme.lower() != "https":
        raise SsrfBlockedError(
            f"Disallowed URL scheme '{parts.scheme}'; HTTPS is required.",
            correlation_id=correlation_id,
        )
    if parts.username is not None or parts.password is not None:
        raise SsrfBlockedError("Embedded URL credentials are forbidden.", correlation_id=correlation_id)
    if not parts.hostname:
        raise SsrfBlockedError("URL is missing a hostname.", correlation_id=correlation_id)

    norm_host = _normalize_host(parts.hostname)
    norm_allow = {_normalize_host(h) for h in allowed_hosts if _normalize_host(h)}
    if not norm_allow or norm_host not in norm_allow:
        raise SsrfBlockedError(
            f"Host '{norm_host}' is not in the provider allowlist.",
            correlation_id=correlation_id,
        )

    # Reject raw IP literals unless explicitly verified public (hostnames normally required).
    try:
        ipaddress.ip_address(norm_host)
    except ValueError:
        pass
    else:
        if not is_public_ip(norm_host):
            raise SsrfBlockedError(
                "Target IP literal is non-public and blocked.",
                correlation_id=correlation_id,
            )

    try:
        port = parts.port or 443
    except ValueError as exc:
        raise SsrfBlockedError("Invalid URL port.", correlation_id=correlation_id) from exc
    if port != 443:
        raise SsrfBlockedError(
            f"Disallowed port {port}; only HTTPS port 443 is permitted.",
            correlation_id=correlation_id,
        )
    return url, norm_host, port


async def default_dns_resolver(host: str, port: int) -> list[str]:
    """Resolve hostname to IP strings via the event loop's getaddrinfo."""
    loop = asyncio.get_running_loop()
    infos = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips: list[str] = []
    for info in infos:
        sockaddr = info[4]
        if sockaddr and isinstance(sockaddr[0], str) and sockaddr[0] not in ips:
            ips.append(sockaddr[0])
    return ips


async def resolve_and_validate_host(
    host: str,
    port: int,
    resolver: DnsResolver | None = None,
    *,
    correlation_id: str | None = None,
) -> list[str]:
    """Resolve host and reject if empty or if ANY returned IP is non-public."""
    active_resolver = resolver or default_dns_resolver
    try:
        ips = await active_resolver(host, port)
    except SsrfBlockedError:
        raise
    except Exception as exc:
        raise SsrfBlockedError(
            f"DNS resolution failed for '{_normalize_host(host)}': {type(exc).__name__}",
            correlation_id=correlation_id,
        ) from exc

    if not ips:
        raise SsrfBlockedError(
            f"DNS resolution returned no addresses for '{_normalize_host(host)}'.",
            correlation_id=correlation_id,
        )
    for ip_str in ips:
        if not is_public_ip(ip_str):
            raise SsrfBlockedError(
                f"Resolved IP for '{_normalize_host(host)}' is non-public and blocked.",
                correlation_id=correlation_id,
            )
    return ips


def _parse_retry_after(header_value: str | None, *, cap_seconds: float) -> float | None:
    if not header_value:
        return None
    raw = header_value.strip()
    try:
        parsed = float(raw)
    except ValueError:
        return None
    if parsed < 0:
        return 0.0
    return min(parsed, cap_seconds)


def _extract_media_type(content_type: str | None) -> str:
    if not content_type:
        return ""
    return content_type.split(";", 1)[0].strip().lower()


def _scrub_response_headers(headers: httpx.Headers) -> dict[str, str]:
    scrubbed: dict[str, str] = {}
    for k, v in headers.items():
        kl = k.lower()
        if kl in {"set-cookie", "cookie", "authorization", "proxy-authorization"}:
            scrubbed[k] = "[REDACTED]"
        else:
            scrubbed[k] = v
    return scrubbed


class _SsrfSafeNetworkBackend(httpcore.AnyIOBackend):
    """Connects directly to DNS-validated public IP to defeat TOCTOU DNS rebinding."""

    def __init__(
        self,
        *,
        allowed_hosts: Sequence[str],
        resolver: DnsResolver | None = None,
    ) -> None:
        super().__init__()
        self._allowed_hosts = frozenset(_normalize_host(h) for h in allowed_hosts if _normalize_host(h))
        self._resolver = resolver

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: Iterable[Any] | None = None,
    ) -> httpcore.AsyncNetworkStream:
        norm_host = _normalize_host(host)
        if norm_host not in self._allowed_hosts:
            raise SsrfBlockedError(f"Socket connect blocked for non-allowlisted host '{norm_host}'.")
        if port != 443:
            raise SsrfBlockedError(f"Socket connect blocked for non-443 port {port}.")
        validated_ips = await resolve_and_validate_host(norm_host, port, self._resolver)
        # Dial the pinned validated IP directly; httpcore retains original `host` for TLS SNI/cert verify.
        return await super().connect_tcp(
            validated_ips[0],
            port,
            timeout=timeout,
            local_address=local_address,
            socket_options=socket_options,
        )


_HTTPCORE_EXC_MAP: tuple[tuple[type[BaseException], type[httpx.RequestError]], ...] = (
    (httpcore.ConnectTimeout, httpx.ConnectTimeout),
    (httpcore.ReadTimeout, httpx.ReadTimeout),
    (httpcore.WriteTimeout, httpx.WriteTimeout),
    (httpcore.PoolTimeout, httpx.PoolTimeout),
    (httpcore.TimeoutException, httpx.TimeoutException),
    (httpcore.ConnectError, httpx.ConnectError),
    (httpcore.ReadError, httpx.ReadError),
    (httpcore.WriteError, httpx.WriteError),
    (httpcore.NetworkError, httpx.NetworkError),
    (httpcore.RemoteProtocolError, httpx.RemoteProtocolError),
    (httpcore.LocalProtocolError, httpx.LocalProtocolError),
    (httpcore.ProtocolError, httpx.ProtocolError),
    (httpcore.ProxyError, httpx.ProxyError),
    (httpcore.UnsupportedProtocol, httpx.UnsupportedProtocol),
)


def _translate_httpcore_error(exc: Exception) -> httpx.RequestError | None:
    """Translate httpcore transport/timeout/protocol exceptions to matching httpx subclasses."""
    if isinstance(exc, SsrfBlockedError):
        return None
    for core_cls, httpx_cls in _HTTPCORE_EXC_MAP:
        if isinstance(exc, core_cls):
            return httpx_cls(str(exc))
    return None


class _PinnedAsyncTransport(httpx.AsyncBaseTransport):
    """HTTPX async transport wrapping an httpcore AsyncConnectionPool with DNS pinning."""

    def __init__(
        self,
        *,
        allowed_hosts: Sequence[str],
        resolver: DnsResolver | None = None,
    ) -> None:
        # Use explicit certifi CA bundle to align with standard httpx TLS verification (B-11).
        ssl_ctx = ssl.create_default_context(cafile=certifi.where())
        self._pool = httpcore.AsyncConnectionPool(
            ssl_context=ssl_ctx,
            max_connections=10,
            max_keepalive_connections=5,
            retries=0,
            network_backend=_SsrfSafeNetworkBackend(
                allowed_hosts=allowed_hosts,
                resolver=resolver,
            ),
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        core_req = httpcore.Request(
            method=request.method.encode("ascii"),
            url=httpcore.URL(
                scheme=request.url.raw_scheme,
                host=request.url.raw_host,
                port=request.url.port,
                target=request.url.raw_path,
            ),
            headers=request.headers.raw,
            content=request.stream,
            extensions=request.extensions,
        )
        try:
            core_resp = await self._pool.handle_async_request(core_req)
        except Exception as exc:
            mapped = _translate_httpcore_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise
        return httpx.Response(
            status_code=core_resp.status,
            headers=core_resp.headers,
            stream=_CoreAsyncByteStream(core_resp.stream),
            extensions=core_resp.extensions,
        )

    async def aclose(self) -> None:
        await self._pool.aclose()


class _CoreAsyncByteStream(httpx.AsyncByteStream):
    def __init__(self, stream: Any) -> None:
        self._stream = stream

    async def __aiter__(self) -> Any:
        try:
            async for chunk in self._stream:
                yield chunk
        except Exception as exc:
            mapped = _translate_httpcore_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise

    async def aclose(self) -> None:
        try:
            await self._stream.aclose()
        except Exception as exc:
            mapped = _translate_httpcore_error(exc)
            if mapped is not None:
                raise mapped from exc
            raise


class SafeHttpClient:
    """Reusable SSRF-safe HTTP client for authorized provider API integrations."""

    def __init__(
        self,
        *,
        provider_key: str,
        allowed_hosts: Sequence[str],
        connect_timeout: float = 3.0,
        read_timeout: float = 8.0,
        max_bytes: int = 2 * 1024 * 1024,
        max_redirects: int = 3,
        max_retries: int = 0,
        backoff_base_seconds: float = 1.0,
        max_retry_after_seconds: float = 30.0,
        default_headers: Mapping[str, str] | None = None,
        resolver: DnsResolver | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        rate_limit_hook: RateLimitHook | None = None,
        sleep_fn: SleepFn = asyncio.sleep,
        secrets_to_scrub: Sequence[str] = (),
    ) -> None:
        self.provider_key = provider_key
        self.allowed_hosts = tuple(_normalize_host(h) for h in allowed_hosts if _normalize_host(h))
        self.connect_timeout = connect_timeout
        self.read_timeout = read_timeout
        self.max_bytes = max_bytes
        self.max_redirects = max_redirects
        self.max_retries = max_retries
        self.backoff_base_seconds = backoff_base_seconds
        self.max_retry_after_seconds = max_retry_after_seconds
        self.default_headers = dict(default_headers or {})
        self._resolver = resolver
        self._custom_transport = transport
        self._rate_limit_hook = rate_limit_hook
        self._sleep_fn = sleep_fn
        self._secrets: list[str] = [s for s in secrets_to_scrub if s]

    def register_secret(self, value: str) -> None:
        """Register a dynamically obtained secret (e.g., OAuth2 token) for log/error scrubbing."""
        if value and value not in self._secrets:
            self._secrets.append(value)

    def _scrub(self, text: str) -> str:
        return scrub_text_secrets(text, self._secrets)

    def _build_url_with_params(self, url: str, params: Mapping[str, Any] | None) -> str:
        if not params:
            return url
        parts = urlsplit(url)
        existing_q = parts.query
        added_q = urlencode(
            [(k, v) for k, v in params.items() if v is not None],
            doseq=True,
        )
        merged_q = f"{existing_q}&{added_q}" if existing_q and added_q else (existing_q or added_q)
        return urlunsplit((parts.scheme, parts.netloc, parts.path, merged_q, parts.fragment))

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
        json_body: Any | None = None,
        form_data: Mapping[str, str] | None = None,
        allowed_content_types: Sequence[str] = _DEFAULT_ALLOWED_CONTENT_TYPES,
        correlation_id: str | None = None,
        max_retries: int | None = None,
        read_timeout: float | None = None,
        allow_404: bool = False,
        skip_rate_limit_hook: bool = False,
    ) -> SafeHttpResponse:
        """Execute an SSRF-validated, size-bounded, secret-scrubbed HTTPS request."""
        corr_id = correlation_id or f"prov_{new_uuid7().hex[:20]}"
        retries = self.max_retries if max_retries is None else max_retries
        eff_read_timeout = self.read_timeout if read_timeout is None else read_timeout
        timeout = httpx.Timeout(
            connect=self.connect_timeout,
            read=eff_read_timeout,
            write=self.connect_timeout,
            pool=self.connect_timeout,
        )
        allowed_ct = {ct.strip().lower() for ct in allowed_content_types}
        initial_url = self._build_url_with_params(url, params)
        req_headers = {**self.default_headers, **dict(headers or {})}

        for attempt in range(retries + 1):
            if self._rate_limit_hook is not None and not skip_rate_limit_hook:
                await self._rate_limit_hook()

            try:
                return await self._execute_with_redirects(
                    method=method.upper(),
                    initial_url=initial_url,
                    req_headers=dict(req_headers),
                    json_body=json_body,
                    form_data=form_data,
                    timeout=timeout,
                    allowed_ct=allowed_ct,
                    corr_id=corr_id,
                    allow_404=allow_404,
                )
            except ProviderRateLimitError as exc:
                if attempt >= retries:
                    raise
                delay = (
                    exc.retry_after_seconds
                    if exc.retry_after_seconds is not None
                    else min(
                        self.max_retry_after_seconds,
                        self.backoff_base_seconds * (2**attempt) + random.uniform(0.0, 0.25),
                    )
                )
                logger.info(
                    "safe_http_retry",
                    provider_key=self.provider_key,
                    correlation_id=corr_id,
                    attempt=attempt + 1,
                    delay_seconds=round(delay, 2),
                    reason=exc.code,
                )
                await self._sleep_fn(delay)
            except (ProviderTimeoutError, ProviderUpstreamError) as exc:
                if not exc.retryable or attempt >= retries:
                    raise
                delay = min(
                    self.max_retry_after_seconds,
                    self.backoff_base_seconds * (2**attempt) + random.uniform(0.0, 0.25),
                )
                logger.info(
                    "safe_http_retry",
                    provider_key=self.provider_key,
                    correlation_id=corr_id,
                    attempt=attempt + 1,
                    delay_seconds=round(delay, 2),
                    reason=exc.code,
                )
                await self._sleep_fn(delay)

        raise ProviderUpstreamError("Exhausted retries.", correlation_id=corr_id)

    async def _execute_with_redirects(
        self,
        *,
        method: str,
        initial_url: str,
        req_headers: dict[str, str],
        json_body: Any | None,
        form_data: Mapping[str, str] | None,
        timeout: httpx.Timeout,
        allowed_ct: set[str],
        corr_id: str,
        allow_404: bool,
    ) -> SafeHttpResponse:
        current_url = initial_url
        current_method = method
        current_headers = dict(req_headers)
        current_json = json_body
        current_form = form_data
        start_ts = time.monotonic()

        transport = (
            self._custom_transport
            if self._custom_transport is not None
            else _PinnedAsyncTransport(
                allowed_hosts=self.allowed_hosts,
                resolver=self._resolver,
            )
        )
        owns_transport = self._custom_transport is None

        try:
            async with httpx.AsyncClient(
                transport=transport,
                follow_redirects=False,
                timeout=timeout,
            ) as client:
                for hop in range(self.max_redirects + 1):
                    # Validate scheme, allowlist, AND DNS at every single hop.
                    try:
                        _, current_host, current_port = validate_https_url(
                            current_url,
                            allowed_hosts=self.allowed_hosts,
                            correlation_id=corr_id,
                        )
                        await resolve_and_validate_host(
                            current_host,
                            current_port,
                            self._resolver,
                            correlation_id=corr_id,
                        )
                    except SsrfBlockedError as exc:
                        logger.warning(
                            "safe_http_ssrf_blocked",
                            provider_key=self.provider_key,
                            correlation_id=corr_id,
                            hop=hop,
                            url=scrub_url_secrets(current_url),
                            reason=self._scrub(str(exc)),
                        )
                        raise

                    try:
                        async with client.stream(
                            current_method,
                            current_url,
                            headers=current_headers,
                            json=current_json,
                            data=dict(current_form) if current_form is not None else None,
                        ) as resp:
                            if resp.status_code in _REDIRECT_STATUSES:
                                if hop >= self.max_redirects:
                                    logger.warning(
                                        "safe_http_ssrf_blocked",
                                        provider_key=self.provider_key,
                                        correlation_id=corr_id,
                                        hop=hop,
                                        reason="max_redirects_exceeded",
                                    )
                                    raise SsrfBlockedError(
                                        f"Exceeded maximum redirects ({self.max_redirects}).",
                                        correlation_id=corr_id,
                                    )
                                location = resp.headers.get("location")
                                if not location:
                                    raise ProviderUpstreamError(
                                        "Redirect response missing Location header.",
                                        status_code=resp.status_code,
                                        retryable=False,
                                        correlation_id=corr_id,
                                    )
                                next_url = urljoin(current_url, location)
                                try:
                                    _, next_host, _ = validate_https_url(
                                        next_url,
                                        allowed_hosts=self.allowed_hosts,
                                        correlation_id=corr_id,
                                    )
                                except SsrfBlockedError as exc:
                                    logger.warning(
                                        "safe_http_ssrf_blocked",
                                        provider_key=self.provider_key,
                                        correlation_id=corr_id,
                                        hop=hop,
                                        url=self._scrub(scrub_url_secrets(next_url)),
                                        reason=self._scrub(str(exc)),
                                    )
                                    raise
                                if next_host != current_host:
                                    current_headers = {
                                        k: v
                                        for k, v in current_headers.items()
                                        if k.lower() not in _SENSITIVE_REDIRECT_HEADERS
                                    }
                                if resp.status_code == 303 or (
                                    resp.status_code in (301, 302) and current_method == "POST"
                                ):
                                    current_method = "GET"
                                    current_json = None
                                    current_form = None
                                current_url = next_url
                                continue

                            # Enforce declared Content-Length limit before reading stream.
                            cl_raw = resp.headers.get("content-length")
                            if cl_raw is not None:
                                try:
                                    if int(cl_raw) > self.max_bytes:
                                        raise ResponseTooLargeError(
                                            f"Response Content-Length exceeds {self.max_bytes} bytes.",
                                            correlation_id=corr_id,
                                        )
                                except ValueError:
                                    pass

                            # Stream with hard ceiling even when Content-Length is missing or spoofed.
                            buf = bytearray()
                            async for chunk in resp.aiter_bytes():
                                buf.extend(chunk)
                                if len(buf) > self.max_bytes:
                                    raise ResponseTooLargeError(
                                        f"Response body exceeded {self.max_bytes} bytes.",
                                        correlation_id=corr_id,
                                    )

                            elapsed_ms = int((time.monotonic() - start_ts) * 1000)
                            scrubbed_url = self._scrub(scrub_url_secrets(current_url))
                            ct_media = _extract_media_type(resp.headers.get("content-type"))
                            rl_headers = {
                                k.lower(): v
                                for k, v in resp.headers.items()
                                if k.lower() in _RATE_LIMIT_RESPONSE_HEADERS
                            }

                            if resp.status_code in (401, 403):
                                logger.warning(
                                    "safe_http_request_failed",
                                    provider_key=self.provider_key,
                                    correlation_id=corr_id,
                                    method=current_method,
                                    url=scrubbed_url,
                                    status_code=resp.status_code,
                                    elapsed_ms=elapsed_ms,
                                    error="provider_auth_error",
                                )
                                raise ProviderAuthError(
                                    f"Provider rejected credentials (HTTP {resp.status_code}).",
                                    status_code=resp.status_code,
                                    correlation_id=corr_id,
                                )

                            if resp.status_code == 429:
                                retry_after = _parse_retry_after(
                                    resp.headers.get("retry-after"),
                                    cap_seconds=self.max_retry_after_seconds,
                                )
                                logger.warning(
                                    "safe_http_request_failed",
                                    provider_key=self.provider_key,
                                    correlation_id=corr_id,
                                    method=current_method,
                                    url=scrubbed_url,
                                    status_code=429,
                                    elapsed_ms=elapsed_ms,
                                    error="provider_rate_limited",
                                )
                                raise ProviderRateLimitError(
                                    "Provider rate limit exceeded (HTTP 429).",
                                    retry_after_seconds=retry_after,
                                    status_code=429,
                                    correlation_id=corr_id,
                                )

                            if resp.status_code >= 500:
                                logger.warning(
                                    "safe_http_request_failed",
                                    provider_key=self.provider_key,
                                    correlation_id=corr_id,
                                    method=current_method,
                                    url=scrubbed_url,
                                    status_code=resp.status_code,
                                    elapsed_ms=elapsed_ms,
                                    error="provider_upstream_5xx",
                                )
                                raise ProviderUpstreamError(
                                    f"Provider upstream error (HTTP {resp.status_code}).",
                                    status_code=resp.status_code,
                                    retryable=True,
                                    correlation_id=corr_id,
                                )

                            if resp.status_code >= 400 and not (allow_404 and resp.status_code == 404):
                                logger.warning(
                                    "safe_http_request_failed",
                                    provider_key=self.provider_key,
                                    correlation_id=corr_id,
                                    method=current_method,
                                    url=scrubbed_url,
                                    status_code=resp.status_code,
                                    elapsed_ms=elapsed_ms,
                                    error="provider_client_error",
                                )
                                raise ProviderUpstreamError(
                                    f"Provider returned HTTP {resp.status_code}.",
                                    status_code=resp.status_code,
                                    retryable=False,
                                    correlation_id=corr_id,
                                )

                            if 200 <= resp.status_code < 300 and allowed_ct and ct_media not in allowed_ct:
                                logger.warning(
                                    "safe_http_request_failed",
                                    provider_key=self.provider_key,
                                    correlation_id=corr_id,
                                    method=current_method,
                                    url=scrubbed_url,
                                    status_code=resp.status_code,
                                    elapsed_ms=elapsed_ms,
                                    content_type=ct_media,
                                    error="invalid_content_type",
                                )
                                raise InvalidContentTypeError(
                                    f"Unexpected Content-Type '{ct_media}'.",
                                    correlation_id=corr_id,
                                )

                            logger.info(
                                "safe_http_request_completed",
                                provider_key=self.provider_key,
                                correlation_id=corr_id,
                                method=current_method,
                                url=scrubbed_url,
                                status_code=resp.status_code,
                                elapsed_ms=elapsed_ms,
                                bytes_read=len(buf),
                            )
                            return SafeHttpResponse(
                                status_code=resp.status_code,
                                headers=_scrub_response_headers(resp.headers),
                                body=bytes(buf),
                                content_type=ct_media,
                                final_url=scrubbed_url,
                                correlation_id=corr_id,
                                elapsed_ms=elapsed_ms,
                                rate_limit_headers=rl_headers,
                            )
                    except httpx.TimeoutException as exc:
                        elapsed_ms = int((time.monotonic() - start_ts) * 1000)
                        logger.warning(
                            "safe_http_request_failed",
                            provider_key=self.provider_key,
                            correlation_id=corr_id,
                            method=current_method,
                            url=self._scrub(scrub_url_secrets(current_url)),
                            elapsed_ms=elapsed_ms,
                            error="provider_timeout",
                        )
                        raise ProviderTimeoutError(
                            f"Request timed out after {elapsed_ms}ms.",
                            correlation_id=corr_id,
                        ) from exc
                    except SsrfBlockedError:
                        raise
                    except httpx.RequestError as exc:
                        elapsed_ms = int((time.monotonic() - start_ts) * 1000)
                        logger.warning(
                            "safe_http_request_failed",
                            provider_key=self.provider_key,
                            correlation_id=corr_id,
                            method=current_method,
                            url=self._scrub(scrub_url_secrets(current_url)),
                            elapsed_ms=elapsed_ms,
                            error=type(exc).__name__,
                        )
                        raise ProviderUpstreamError(
                            f"Transport error: {self._scrub(type(exc).__name__)}",
                            retryable=True,
                            correlation_id=corr_id,
                        ) from exc
        finally:
            if owns_transport:
                await transport.aclose()

        raise SsrfBlockedError("Redirect handling terminated unexpectedly.", correlation_id=corr_id)
