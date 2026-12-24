"""Phase 4B tests: SafeHttpClient SSRF, DNS-rebinding, redirects, limits, retries, and secret scrubbing."""

from __future__ import annotations

import httpx
import pytest
import structlog

from app.core.logging import sanitize_mapping, scrub_text_secrets, scrub_url_secrets
from app.core.safe_http import (
    InvalidContentTypeError,
    ProviderAuthError,
    ProviderRateLimitError,
    ProviderTimeoutError,
    ProviderUpstreamError,
    ResponseTooLargeError,
    SafeHttpClient,
    SsrfBlockedError,
    _CoreAsyncByteStream,
    _PinnedAsyncTransport,
    _SsrfSafeNetworkBackend,
    is_public_ip,
    validate_https_url,
)


async def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


@pytest.mark.parametrize(
    "ip",
    [
        "127.0.0.1",
        "127.255.255.1",
        "10.0.0.1",
        "172.16.0.1",
        "192.168.1.10",
        "169.254.169.254",
        "100.64.0.1",
        "0.0.0.0",
        "224.0.0.1",
        "::1",
        "fc00::1",
        "fe80::1",
        "::ffff:127.0.0.1",
        "::ffff:169.254.169.254",
        "not-an-ip",
    ],
)
def test_is_public_ip_rejects_private_and_internal_addresses(ip: str) -> None:
    assert is_public_ip(ip) is False


def test_is_public_ip_accepts_global_addresses() -> None:
    assert is_public_ip("93.184.216.34") is True
    assert is_public_ip("1.1.1.1") is True
    assert is_public_ip("2606:2800:220:1:248:1893:25c8:1946") is True


def test_validate_https_url_enforces_scheme_allowlist_port_and_userinfo() -> None:
    url, host, port = validate_https_url(
        "https://API.DIGIKEY.COM./products/v4/search/keyword",
        allowed_hosts=["api.digikey.com"],
    )
    assert url.startswith("https://")
    assert host == "api.digikey.com"
    assert port == 443

    for bad_url in [
        "http://api.digikey.com/products",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https://user:pass@api.digikey.com/products",
        "https://evil.example.com/products",
        "https://api.digikey.com:8443/products",
        "https://api.digikey.com/bad\r\nheader",
    ]:
        with pytest.raises(SsrfBlockedError):
            validate_https_url(bad_url, allowed_hosts=["api.digikey.com"])


def test_secret_scrubbing_helpers() -> None:
    raw = "https://user:pw@api.element14.com/catalog/products?callInfo.apiKey=SECRET123&term=any:esp32"
    scrubbed = scrub_url_secrets(raw)
    assert "SECRET123" not in scrubbed
    assert "user:pw" not in scrubbed
    assert "term=any%3Aesp32" in scrubbed

    msg = "Failed calling api_key=MY_SECRET_TOKEN with bearer SUPER_BEARER and literal XYZ999"
    cleaned = scrub_text_secrets(msg, ("XYZ999",))
    assert "MY_SECRET_TOKEN" not in cleaned
    assert "SUPER_BEARER" not in cleaned
    assert "XYZ999" not in cleaned


async def test_ssrf_blocks_private_dns_and_dns_rebinding() -> None:
    calls = 0

    async def rebinding_resolver(_host: str, _port: int) -> list[str]:
        nonlocal calls
        calls += 1
        return ["93.184.216.34"] if calls == 1 else ["169.254.169.254"]

    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True}, headers={"Content-Type": "application/json"})

    client = SafeHttpClient(
        provider_key="test_rebind",
        allowed_hosts=["api.example.com"],
        resolver=rebinding_resolver,
        transport=httpx.MockTransport(handler),
    )
    ok = await client.request("GET", "https://api.example.com/v1/ok")
    assert ok.status_code == 200
    with pytest.raises(SsrfBlockedError):
        await client.request("GET", "https://api.example.com/v1/rebound")


async def test_ssrf_network_backend_blocks_rebind_and_pins_public_ip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    dialed: list[tuple[str, int]] = []

    async def fake_super_connect(
        self: object,
        host: str,
        port: int,
        timeout: float | None = None,
        local_address: str | None = None,
        socket_options: object = None,
    ) -> object:
        dialed.append((host, port))
        return object()

    import httpcore

    monkeypatch.setattr(httpcore.AnyIOBackend, "connect_tcp", fake_super_connect)

    backend_ok = _SsrfSafeNetworkBackend(allowed_hosts=["api.example.com"], resolver=_public_resolver)
    await backend_ok.connect_tcp("api.example.com", 443)
    assert dialed == [("93.184.216.34", 443)]

    async def bad_resolver(_host: str, _port: int) -> list[str]:
        return ["93.184.216.34", "127.0.0.1"]

    backend_bad = _SsrfSafeNetworkBackend(allowed_hosts=["api.example.com"], resolver=bad_resolver)
    with pytest.raises(SsrfBlockedError):
        await backend_bad.connect_tcp("api.example.com", 443)
    assert len(dialed) == 1


async def test_redirect_validation_and_header_stripping() -> None:
    seen_headers: list[dict[str, str]] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen_headers.append(dict(req.headers))
        if req.url.path == "/to-evil":
            return httpx.Response(302, headers={"Location": "https://evil.example.com/leak"})
        if req.url.path == "/to-http":
            return httpx.Response(302, headers={"Location": "http://api.a.com/insecure"})
        if req.url.path == "/loop":
            return httpx.Response(302, headers={"Location": "https://api.a.com/loop"})
        if req.url.path == "/hop":
            return httpx.Response(302, headers={"Location": "https://cdn.b.com/data.json"})
        return httpx.Response(200, json={"done": True}, headers={"Content-Type": "application/json"})

    client = SafeHttpClient(
        provider_key="test_redir",
        allowed_hosts=["api.a.com", "cdn.b.com"],
        max_redirects=2,
        resolver=_public_resolver,
        transport=httpx.MockTransport(handler),
    )

    with pytest.raises(SsrfBlockedError):
        await client.request("GET", "https://api.a.com/to-evil")
    with pytest.raises(SsrfBlockedError):
        await client.request("GET", "https://api.a.com/to-http")
    with pytest.raises(SsrfBlockedError):
        await client.request("GET", "https://api.a.com/loop")

    seen_headers.clear()
    res = await client.request(
        "GET",
        "https://api.a.com/hop",
        headers={"Authorization": "Bearer TOP_SECRET_TOK", "X-DIGIKEY-Client-Id": "CID123"},
    )
    assert res.status_code == 200
    assert "authorization" in seen_headers[0]
    assert "authorization" not in seen_headers[1]
    assert "x-digikey-client-id" not in seen_headers[1]


async def test_timeout_size_limit_and_content_type_guards() -> None:
    def timeout_handler(_req: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("timed out")

    tc = SafeHttpClient(
        provider_key="t_timeout",
        allowed_hosts=["api.example.com"],
        resolver=_public_resolver,
        transport=httpx.MockTransport(timeout_handler),
    )
    with pytest.raises(ProviderTimeoutError):
        await tc.request("GET", "https://api.example.com/slow")

    def big_cl_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b'{"a":1}',
            headers={"Content-Type": "application/json", "Content-Length": "9999"},
        )

    sc = SafeHttpClient(
        provider_key="t_size",
        allowed_hosts=["api.example.com"],
        max_bytes=128,
        resolver=_public_resolver,
        transport=httpx.MockTransport(big_cl_handler),
    )
    with pytest.raises(ResponseTooLargeError):
        await sc.request("GET", "https://api.example.com/big-cl")

    def big_stream_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=b"x" * 200,
            headers={"Content-Type": "application/json"},
        )

    sc2 = SafeHttpClient(
        provider_key="t_stream",
        allowed_hosts=["api.example.com"],
        max_bytes=100,
        resolver=_public_resolver,
        transport=httpx.MockTransport(big_stream_handler),
    )
    with pytest.raises(ResponseTooLargeError):
        await sc2.request("GET", "https://api.example.com/big-stream")

    def html_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>nope</html>", headers={"Content-Type": "text/html"})

    ct_client = SafeHttpClient(
        provider_key="t_ct",
        allowed_hosts=["api.example.com"],
        resolver=_public_resolver,
        transport=httpx.MockTransport(html_handler),
    )
    with pytest.raises(InvalidContentTypeError):
        await ct_client.request("GET", "https://api.example.com/html")


async def test_retry_backoff_no_retry_on_auth_and_zero_secret_logging() -> None:
    attempts = 0
    sleeps: list[float] = []

    async def fake_sleep(delay: float) -> None:
        sleeps.append(delay)

    def flaky_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            return httpx.Response(429, headers={"Retry-After": "3"})
        if attempts == 2:
            return httpx.Response(503)
        return httpx.Response(200, json={"ok": True}, headers={"Content-Type": "application/json"})

    secret_val = "SUPER_SECRET_API_KEY_9876"
    with structlog.testing.capture_logs() as logs:
        client = SafeHttpClient(
            provider_key="t_retry",
            allowed_hosts=["api.example.com"],
            max_retries=3,
            resolver=_public_resolver,
            transport=httpx.MockTransport(flaky_handler),
            sleep_fn=fake_sleep,
            secrets_to_scrub=[secret_val],
        )
        res = await client.request(
            "GET",
            f"https://api.example.com/data?apiKey={secret_val}",
            headers={"Authorization": f"Bearer {secret_val}"},
        )
    assert res.status_code == 200
    assert attempts == 3
    assert sleeps[0] == 3.0
    assert secret_val not in str(logs)
    assert secret_val not in res.final_url

    auth_attempts = 0

    def auth_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal auth_attempts
        auth_attempts += 1
        return httpx.Response(401)

    auth_client = SafeHttpClient(
        provider_key="t_auth",
        allowed_hosts=["api.example.com"],
        max_retries=3,
        resolver=_public_resolver,
        transport=httpx.MockTransport(auth_handler),
        sleep_fn=fake_sleep,
    )
    with pytest.raises(ProviderAuthError):
        await auth_client.request("GET", "https://api.example.com/private")
    assert auth_attempts == 1

    rl_client = SafeHttpClient(
        provider_key="t_rl",
        allowed_hosts=["api.example.com"],
        max_retries=0,
        resolver=_public_resolver,
        transport=httpx.MockTransport(lambda _r: httpx.Response(429, headers={"Retry-After": "12"})),
    )
    with pytest.raises(ProviderRateLimitError) as exc_info:
        await rl_client.request("GET", "https://api.example.com/rl")
    assert exc_info.value.retry_after_seconds == 12.0

    err_client = SafeHttpClient(
        provider_key="t_5xx",
        allowed_hosts=["api.example.com"],
        max_retries=0,
        resolver=_public_resolver,
        transport=httpx.MockTransport(lambda _r: httpx.Response(502)),
    )
    with pytest.raises(ProviderUpstreamError):
        await err_client.request("GET", "https://api.example.com/bad")


async def test_pinned_transport_translates_httpcore_exceptions_b01() -> None:
    import httpcore

    for core_exc, expected_cls in (
        (httpcore.ReadTimeout("read timeout"), ProviderTimeoutError),
        (httpcore.ConnectTimeout("connect timeout"), ProviderTimeoutError),
        (httpcore.ConnectError("conn refused"), ProviderUpstreamError),
        (httpcore.RemoteProtocolError("bad frame"), ProviderUpstreamError),
    ):
        tr = _PinnedAsyncTransport(allowed_hosts=["api.example.com"], resolver=_public_resolver)

        async def _boom(_req: object, _e: Exception = core_exc) -> object:
            raise _e

        tr._pool.handle_async_request = _boom  # type: ignore[method-assign]
        client = SafeHttpClient(
            provider_key="t_pinned",
            allowed_hosts=["api.example.com"],
            resolver=_public_resolver,
            transport=tr,
        )
        with pytest.raises(expected_cls):
            await client.request("GET", "https://api.example.com/v1")

    # Mid-stream httpcore exception inside _CoreAsyncByteStream also translates to httpx.ReadTimeout
    class _ExplodingStream:
        def __aiter__(self) -> object:
            return self

        async def __anext__(self) -> bytes:
            raise httpcore.ReadTimeout("mid-stream timeout")

        async def aclose(self) -> None:
            return None

    wrapped = _CoreAsyncByteStream(_ExplodingStream())
    with pytest.raises(httpx.ReadTimeout):
        async for _chunk in wrapped:
            pass


def test_recursive_sanitize_mapping_nested_containers_b06() -> None:
    payload = {
        "items": [
            {"access_token": "LEAK_A", "nested": [{"api_key": "LEAK_B"}]},
            ("ok", {"client_secret": "LEAK_C"}),
        ],
        "safe": "visible",
    }
    cleaned = sanitize_mapping(payload)
    text = str(cleaned)
    assert "LEAK_A" not in text
    assert "LEAK_B" not in text
    assert "LEAK_C" not in text
    assert cleaned["safe"] == "visible"


async def test_redirect_ssrf_emits_structured_security_log_b10() -> None:
    def handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://evil.example.com/secret?apiKey=HIDE99"})

    client = SafeHttpClient(
        provider_key="t_redir_log",
        allowed_hosts=["api.a.com"],
        resolver=_public_resolver,
        transport=httpx.MockTransport(handler),
        secrets_to_scrub=["HIDE99"],
    )
    with structlog.testing.capture_logs() as logs, pytest.raises(SsrfBlockedError):
        await client.request("GET", "https://api.a.com/start")
    assert any(entry.get("event") == "safe_http_ssrf_blocked" for entry in logs)
    assert "HIDE99" not in str(logs)


def test_pinned_transport_uses_certifi_bundle_b11() -> None:
    tr = _PinnedAsyncTransport(allowed_hosts=["api.example.com"], resolver=_public_resolver)
    assert tr._pool._ssl_context is not None
    assert tr._pool._ssl_context.verify_mode != 0
