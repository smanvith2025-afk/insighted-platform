"""Regression tests for Open-World Celery worker event-loop & BrowserExtractionPool lifecycle."""

from __future__ import annotations

import asyncio
import os
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import pytest
from celery.exceptions import SoftTimeLimitExceeded
from sqlalchemy import select

from app.core import redis as redis_mod
from app.core.config import settings
from app.modules.discovery.open_world import browser_worker, tasks
from app.modules.discovery.open_world.browser_worker import (
    BrowserExtractionError,
    BrowserExtractionPool,
)
from app.modules.discovery.open_world.models import DiscoverySource
from app.modules.discovery.open_world.tasks import WorkerEventLoopRuntime


async def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


async def _private_resolver(_host: str, _port: int) -> list[str]:
    return ["169.254.169.254"]


@dataclass
class _FakeResponse:
    status: int = 200


class _FakePage:
    def __init__(self, browser: _FakeBrowser) -> None:
        self._browser = browser
        self._url = ""
        self.closed = False

    @property
    def url(self) -> str:
        return self._url

    def _assert_same_loop(self) -> None:
        running = asyncio.get_running_loop()
        if running is not self._browser.owner_loop:
            raise RuntimeError("FakePage used on a different event loop!")

    async def route(self, _pattern: str, _handler: Any) -> None:
        self._assert_same_loop()

    async def goto(self, url: str, **_kwargs: Any) -> _FakeResponse:
        self._assert_same_loop()
        if self._browser.controller.on_goto_hook is not None:
            self._browser.controller.on_goto_hook()
        if self._browser.controller.raise_on_goto is not None:
            exc = self._browser.controller.raise_on_goto
            self._browser.controller.raise_on_goto = None
            raise exc
        if self._browser.controller.crash_next_goto:
            self._browser.controller.crash_next_goto = False
            self._browser.connected = False
            raise RuntimeError("Target page, context or browser has been closed")
        self._url = url
        self._browser.visited_urls.append(url)
        return _FakeResponse(status=self._browser.controller.next_status_code)

    async def content(self) -> str:
        self._assert_same_loop()
        return self._browser.controller.next_html

    async def close(self) -> None:
        self._assert_same_loop()
        self.closed = True


class _FakeContext:
    def __init__(self, browser: _FakeBrowser) -> None:
        self._browser = browser
        self.closed = False

    async def new_page(self) -> _FakePage:
        running = asyncio.get_running_loop()
        if running is not self._browser.owner_loop:
            raise RuntimeError("FakeContext used on a different event loop!")
        self._browser.controller.pages_opened += 1
        return _FakePage(self._browser)

    async def close(self) -> None:
        running = asyncio.get_running_loop()
        if running is not self._browser.owner_loop:
            raise RuntimeError("FakeContext closed on a different event loop!")
        self.closed = True


class _FakeBrowser:
    def __init__(self, controller: _FakePlaywrightController, owner_loop: asyncio.AbstractEventLoop) -> None:
        self.controller = controller
        self.owner_loop = owner_loop
        self.connected = True
        self.closed = False
        self.visited_urls: list[str] = []

    def is_connected(self) -> bool:
        return self.connected

    async def new_context(self, **_kwargs: Any) -> _FakeContext:
        running = asyncio.get_running_loop()
        if running is not self.owner_loop:
            raise RuntimeError("FakeBrowser used on a different event loop!")
        if self.controller.fail_next_new_context:
            self.controller.fail_next_new_context = False
            raise RuntimeError("Failed to create browser context")
        return _FakeContext(self)

    async def close(self) -> None:
        running = asyncio.get_running_loop()
        if running is not self.owner_loop:
            raise RuntimeError("FakeBrowser closed on a different event loop!")
        if self.controller.hang_browser_close:
            await asyncio.sleep(30.0)
        if self.controller.fail_browser_close:
            raise RuntimeError("browser close boom")
        self.connected = False
        self.closed = True
        self.controller.browser_close_count += 1


class _FakeChromium:
    def __init__(self, controller: _FakePlaywrightController) -> None:
        self._controller = controller

    async def launch(self, **_kwargs: Any) -> _FakeBrowser:
        loop = asyncio.get_running_loop()
        self._controller.launch_count += 1
        browser = _FakeBrowser(self._controller, loop)
        self._controller.browsers.append(browser)
        return browser


class _FakePlaywrightHandle:
    def __init__(self, controller: _FakePlaywrightController) -> None:
        self._controller = controller
        self.owner_loop = asyncio.get_running_loop()
        self.chromium = _FakeChromium(controller)
        self.stopped = False

    async def stop(self) -> None:
        running = asyncio.get_running_loop()
        if running is not self.owner_loop:
            raise RuntimeError("FakePlaywright stopped on a different event loop!")
        if self._controller.hang_playwright_stop:
            await asyncio.sleep(30.0)
        self.stopped = True
        self._controller.stop_count += 1


class _FakePlaywrightStarter:
    def __init__(self, controller: _FakePlaywrightController) -> None:
        self._controller = controller

    async def start(self) -> _FakePlaywrightHandle:
        handle = _FakePlaywrightHandle(self._controller)
        self._controller.handles.append(handle)
        return handle


@dataclass
class _FakePlaywrightController:
    next_html: str = "<html><head><title>OK</title></head><body>product ok</body></html>"
    next_status_code: int = 200
    crash_next_goto: bool = False
    fail_next_new_context: bool = False
    raise_on_goto: BaseException | None = None
    fail_browser_close: bool = False
    hang_browser_close: bool = False
    hang_playwright_stop: bool = False
    on_goto_hook: Callable[[], None] | None = None
    launch_count: int = 0
    pages_opened: int = 0
    browser_close_count: int = 0
    stop_count: int = 0
    browsers: list[_FakeBrowser] = field(default_factory=list)
    handles: list[_FakePlaywrightHandle] = field(default_factory=list)

    def factory(self) -> Callable[[], _FakePlaywrightStarter]:
        def _make() -> _FakePlaywrightStarter:
            return _FakePlaywrightStarter(self)

        return _make


def _make_runtime_with_fake_browser(
    controller: _FakePlaywrightController,
) -> tuple[WorkerEventLoopRuntime, BrowserExtractionPool]:
    pool = BrowserExtractionPool(
        max_concurrency=1,
        timeout_seconds=5.0,
        playwright_factory=controller.factory(),
    )
    runtime = WorkerEventLoopRuntime(browser_pool_instance=pool)
    return runtime, pool


def test_sequential_browser_tasks_reuse_loop_db_pool_and_browser(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController()
    runtime, pool = _make_runtime_with_fake_browser(controller)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    worker_loop = runtime.initialize_worker_process()
    checkedout_during_render: list[int] = []

    def _capture_checkedout() -> None:
        if runtime.engine is not None:
            pool_obj: Any = runtime.engine.pool
            checkedout_during_render.append(int(pool_obj.checkedout()))

    controller.on_goto_hook = _capture_checkedout
    try:
        # Lazy launch: browser MUST remain stopped right after worker_process_init
        assert pool.bound_loop is None
        assert controller.launch_count == 0

        r1 = tasks.extract_candidate_browser(
            "https://live.icecat.biz/api/?Brand=HP&ProductCode=85B51EA",
            "open_icecat",
        )
        r2 = tasks.extract_candidate_browser(
            "https://www.wikidata.org/wiki/Q42",
            "wikidata_catalog",
        )
        r3 = tasks.extract_candidate_browser(
            "https://live.icecat.biz/api/?Brand=Dell&ProductCode=9640",
            "open_icecat",
        )

        for res in (r1, r2, r3):
            assert res["status"] == "succeeded"
            assert res["status_code"] == 200
            assert res["html_bytes"] > 0

        # WL-03: DB connection MUST be released before Playwright navigation runs
        assert checkedout_during_render == [0, 0, 0]
        assert runtime.loop is worker_loop
        assert pool.bound_loop is worker_loop
        assert controller.launch_count == 1
        assert controller.pages_opened == 3
        assert controller.browsers[0].owner_loop is worker_loop
    finally:
        runtime.shutdown()

    assert worker_loop.is_closed()
    assert runtime.loop is None
    assert runtime.engine is None
    assert controller.browser_close_count == 1
    assert controller.stop_count == 1
    assert controller.browsers[0].closed is True
    assert controller.handles[0].stopped is True


def test_sequential_db_tasks_no_asyncpg_cross_loop_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController()
    runtime, _pool = _make_runtime_with_fake_browser(controller)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)

    loop = runtime.initialize_worker_process()
    try:

        async def _count_sources() -> int:
            sf = runtime.get_session_factory()
            async with sf() as db:
                rows = (await db.execute(select(DiscoverySource.source_key))).scalars().all()
                return len(rows)

        c1 = runtime.run(_count_sources())
        c2 = runtime.run(_count_sources())
        c3 = runtime.run(_count_sources())
        assert c1 == 27
        assert c2 == 27
        assert c3 == 27

        cleanup_res = tasks.cleanup_expired_discovery_artifacts(retention_days=3650)
        assert cleanup_res == {"deleted_candidates": 0}
        assert runtime.loop is loop
    finally:
        runtime.shutdown()

    assert loop.is_closed()


def test_browser_pool_loop_boundary_and_lazy_startup_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController()
    pool = BrowserExtractionPool(
        max_concurrency=1,
        timeout_seconds=5.0,
        playwright_factory=controller.factory(),
    )
    monkeypatch.setattr(settings, "open_world_browser_enabled", True)

    loop_a = asyncio.new_event_loop()
    loop_b = asyncio.new_event_loop()
    try:
        # Lazy startup check
        hc_idle = loop_a.run_until_complete(pool.health_check())
        assert hc_idle["browser_running"] is False
        assert controller.launch_count == 0

        res_a = loop_a.run_until_complete(
            pool.fetch_rendered_html(
                "https://live.icecat.biz/a",
                allowed_hosts=("live.icecat.biz",),
                resolver=_public_resolver,
            )
        )
        assert res_a.status_code == 200
        assert pool.bound_loop is loop_a

        # Different active loop MUST raise RuntimeError instead of reusing loop_a browser
        with pytest.raises(RuntimeError, match="different active event loops"):
            loop_b.run_until_complete(
                pool.fetch_rendered_html(
                    "https://live.icecat.biz/b",
                    allowed_hosts=("live.icecat.biz",),
                    resolver=_public_resolver,
                )
            )

        with pytest.raises(RuntimeError, match="owning event loop"):
            loop_b.run_until_complete(pool.close())

        # Clean close on owning loop succeeds
        loop_a.run_until_complete(pool.close())
        assert controller.browser_close_count == 1
        assert controller.stop_count == 1
        assert pool.bound_loop is None

        # After closing loop_a, loop_b can bind fresh resources cleanly
        loop_a.close()
        res_b = loop_b.run_until_complete(
            pool.fetch_rendered_html(
                "https://live.icecat.biz/b",
                allowed_hosts=("live.icecat.biz",),
                resolver=_public_resolver,
            )
        )
        assert res_b.status_code == 200
        assert pool.bound_loop is loop_b
        assert controller.launch_count == 2
        loop_b.run_until_complete(pool.close())
    finally:
        if not loop_a.is_closed():
            loop_a.close()
        if not loop_b.is_closed():
            loop_b.close()


def test_prefork_child_does_not_reuse_parent_async_state(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController()
    runtime, pool = _make_runtime_with_fake_browser(controller)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    # Simulate parent process PID 10001
    monkeypatch.setattr(os, "getpid", lambda: 10001)
    parent_loop = runtime.initialize_worker_process()
    parent_res = tasks.extract_candidate_browser(
        "https://live.icecat.biz/parent",
        "open_icecat",
    )
    assert parent_res["status"] == "succeeded"
    parent_engine = runtime.engine
    parent_browser = controller.browsers[0]
    assert parent_engine is not None
    assert not parent_loop.is_closed()
    assert not parent_browser.closed

    # Simulate forked child process PID 20002 calling worker_process_init hook
    monkeypatch.setattr(os, "getpid", lambda: 20002)
    tasks._on_worker_process_init()
    try:
        child_loop = runtime.loop
        assert child_loop is not None
        assert child_loop is not parent_loop
        assert not parent_loop.is_closed()
        assert parent_browser.closed is False
        assert controller.browser_close_count == 0
        assert pool.bound_loop is None
        assert runtime.engine is None

        # Two sequential real DB-backed tasks in child succeed on child's loop
        c1 = tasks.extract_candidate_browser("https://live.icecat.biz/child1", "open_icecat")
        c2 = tasks.extract_candidate_browser("https://www.wikidata.org/wiki/Q42", "wikidata_catalog")
        assert c1["status"] == "succeeded"
        assert c2["status"] == "succeeded"
        assert runtime.engine is not parent_engine
        assert pool.bound_loop is child_loop
        assert controller.launch_count == 2
        assert controller.browsers[1].owner_loop is child_loop

        # Shutting down child must NOT close parent's loop or browser
        tasks._on_worker_process_shutdown()
        assert child_loop.is_closed()
        assert not parent_loop.is_closed()
        assert parent_browser.closed is False
        assert controller.browser_close_count == 1
    finally:
        # Clean up simulated parent loop/browser directly
        if not parent_loop.is_closed():
            parent_loop.run_until_complete(parent_browser.close())
            parent_loop.run_until_complete(controller.handles[0].stop())
            if parent_engine is not None:
                parent_loop.run_until_complete(parent_engine.dispose())
            parent_loop.close()
        asyncio.set_event_loop(None)


def test_exceptions_and_browser_crash_do_not_poison_worker_loop_or_pool(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController()
    runtime, pool = _make_runtime_with_fake_browser(controller)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    loop = runtime.initialize_worker_process()
    try:
        # A. Unhandled exception leaves loop healthy for subsequent task
        async def _boom() -> None:
            raise RuntimeError("transient task boom")

        with pytest.raises(RuntimeError, match="transient task boom"):
            runtime.run(_boom())
        assert not loop.is_closed()

        ok_after_exc = tasks.extract_candidate_browser(
            "https://live.icecat.biz/after-exc",
            "open_icecat",
        )
        assert ok_after_exc["status"] == "succeeded"
        assert controller.launch_count == 1

        # B. Browser crash disconnects browser; pool resets cleanly and next task relaunches
        controller.crash_next_goto = True
        crashed = tasks.extract_candidate_browser(
            "https://live.icecat.biz/crash",
            "open_icecat",
        )
        assert crashed["status"] == "browser_error"
        assert pool._browser is None  # reset after disconnect

        recovered = tasks.extract_candidate_browser(
            "https://live.icecat.biz/recovered",
            "open_icecat",
        )
        assert recovered["status"] == "succeeded"
        assert controller.launch_count == 2
        assert runtime.loop is loop

        # C. WAF/CAPTCHA aborts cleanly without poisoning loop or browser
        controller.next_status_code = 403
        controller.next_html = "<html><title>Attention Required! | Cloudflare</title></html>"
        waf = tasks.extract_candidate_browser(
            "https://live.icecat.biz/waf",
            "open_icecat",
        )
        assert waf["status"] == "access_prohibited"
        assert "WAF or CAPTCHA" in waf["reason"]

        controller.next_status_code = 200
        controller.next_html = "<html><body>healthy again</body></html>"
        after_waf = tasks.extract_candidate_browser(
            "https://live.icecat.biz/post-waf",
            "open_icecat",
        )
        assert after_waf["status"] == "succeeded"
        assert controller.launch_count == 2  # same healthy browser reused
    finally:
        runtime.shutdown()


def test_ssrf_and_source_authorization_controls_intact_through_task(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController()
    runtime, pool = _make_runtime_with_fake_browser(controller)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    runtime.initialize_worker_process()
    try:
        # Empty allowlist / unauthorized source rejected without launching browser
        r_pw = tasks.extract_candidate_browser("https://example.org/p", "playwright_permitted_browser")
        r_amz = tasks.extract_candidate_browser("https://www.amazon.in/dp/B123", "amazon_india")
        assert r_pw["status"] == "access_prohibited"
        assert r_amz["status"] == "access_prohibited"

        # Non-HTTPS metadata IP & disallowed host blocked without launching browser
        r_http = tasks.extract_candidate_browser("http://169.254.169.254/latest/meta-data/", "open_icecat")
        r_host = tasks.extract_candidate_browser("https://evil.invalid/payload", "open_icecat")
        assert r_http["status"] == "ssrf_blocked"
        assert r_host["status"] == "ssrf_blocked"

        # Private DNS resolution blocked without launching browser
        monkeypatch.setattr(browser_worker, "_default_dns_resolver", _private_resolver)
        r_dns = tasks.extract_candidate_browser("https://live.icecat.biz/private-dns", "open_icecat")
        assert r_dns["status"] == "ssrf_blocked"

        assert controller.launch_count == 0
        with pytest.raises(BrowserExtractionError) as exc_info:
            runtime.run(
                pool.fetch_rendered_html(
                    "https://live.icecat.biz/private-dns",
                    allowed_hosts=("live.icecat.biz",),
                    resolver=_private_resolver,
                )
            )
        assert exc_info.value.classification == "ssrf_blocked"
    finally:
        runtime.shutdown()


def test_redis_close_failure_clears_global_and_allows_fresh_client(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    created: list[Any] = []

    class _BadRedis:
        async def aclose(self) -> None:
            raise RuntimeError("redis aclose exploded")

    class _GoodRedis:
        def __init__(self) -> None:
            self.closed = False

        async def ping(self) -> bool:
            return True

        async def aclose(self) -> None:
            self.closed = True

    def _fake_from_url(_url: str, **_kwargs: Any) -> _GoodRedis:
        client = _GoodRedis()
        created.append(client)
        return client

    monkeypatch.setattr(redis_mod.Redis, "from_url", staticmethod(_fake_from_url))
    redis_mod._redis_client = _BadRedis()  # type: ignore[assignment]

    with pytest.raises(RuntimeError, match="redis aclose exploded"):
        asyncio.run(redis_mod.close_redis())

    assert redis_mod._redis_client is None

    async def _use_fresh() -> bool:
        client = redis_mod.get_redis()
        try:
            return bool(await client.ping())
        finally:
            await redis_mod.close_redis()

    assert asyncio.run(_use_fresh()) is True
    assert len(created) == 1
    assert created[0].closed is True
    assert redis_mod._redis_client is None


def test_shutdown_partial_failure_still_disposes_remaining_resources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController(fail_browser_close=True)
    runtime, _pool = _make_runtime_with_fake_browser(controller)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    redis_close_calls = 0

    async def _failing_close_redis() -> None:
        nonlocal redis_close_calls
        redis_close_calls += 1
        raise RuntimeError("redis shutdown failed")

    monkeypatch.setattr(tasks, "close_redis", _failing_close_redis)

    engine_disposed = False

    class _TrackingEngineProxy:
        def __init__(self, inner: Any) -> None:
            self._inner = inner
            self.sync_engine = inner.sync_engine

        async def dispose(self) -> None:
            nonlocal engine_disposed
            await self._inner.dispose()
            engine_disposed = True

    loop = runtime.initialize_worker_process()
    res = tasks.extract_candidate_browser("https://live.icecat.biz/partial", "open_icecat")
    assert res["status"] == "succeeded"
    assert runtime.engine is not None
    runtime._engine = _TrackingEngineProxy(runtime.engine)  # type: ignore[assignment]

    runtime.shutdown()

    assert redis_close_calls == 1
    assert engine_disposed is True
    assert controller.stop_count == 1
    assert loop.is_closed()
    assert runtime.loop is None
    assert runtime.engine is None


def test_interleaved_asyncio_run_and_worker_runtime_tasks_same_process(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.modules.pricing import tasks as pricing_tasks

    controller = _FakePlaywrightController()
    runtime, pool = _make_runtime_with_fake_browser(controller)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    loop = runtime.initialize_worker_process()
    try:
        r1 = tasks.extract_candidate_browser("https://live.icecat.biz/1", "open_icecat")
        assert r1["status"] == "succeeded"

        # Simulate ordinary asyncio.run()-based task from pricing module in same worker process
        p1 = pricing_tasks.scheduled_provider_sync_dispatch()
        assert p1["dispatched"] == 0

        # Worker runtime loop, engine, and browser pool remain healthy on the original loop
        r2 = tasks.extract_candidate_browser("https://www.wikidata.org/wiki/Q42", "wikidata_catalog")
        assert r2["status"] == "succeeded"
        assert runtime.loop is loop
        assert pool.bound_loop is loop
        assert controller.launch_count == 1

        # Second interleaved asyncio.run() task also succeeds
        p2 = pricing_tasks.scheduled_provider_sync_dispatch()
        assert p2["dispatched"] == 0
    finally:
        runtime.shutdown()

    assert loop.is_closed()


def test_new_context_failure_resets_browser_and_recovers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController(fail_next_new_context=True)
    runtime, pool = _make_runtime_with_fake_browser(controller)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    runtime.initialize_worker_process()
    try:
        failed = tasks.extract_candidate_browser("https://live.icecat.biz/ctx-fail", "open_icecat")
        assert failed["status"] == "browser_error"
        assert pool._browser is None
        assert controller.launch_count == 1
        assert controller.browser_close_count == 1

        recovered = tasks.extract_candidate_browser("https://live.icecat.biz/ctx-ok", "open_icecat")
        assert recovered["status"] == "succeeded"
        assert controller.launch_count == 2
    finally:
        runtime.shutdown()


def test_soft_time_limit_exceeded_resets_browser_and_preserves_worker_health(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController()
    runtime, pool = _make_runtime_with_fake_browser(controller)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    loop = runtime.initialize_worker_process()
    try:
        controller.raise_on_goto = SoftTimeLimitExceeded()
        with pytest.raises(SoftTimeLimitExceeded):
            tasks.extract_candidate_browser("https://live.icecat.biz/slow", "open_icecat")

        # Soft timeout MUST NOT leave a wedged browser instance behind
        assert pool._browser is None
        assert controller.browser_close_count == 1
        assert not loop.is_closed()

        recovered = tasks.extract_candidate_browser("https://live.icecat.biz/after-soft", "open_icecat")
        assert recovered["status"] == "succeeded"
        assert controller.launch_count == 2
    finally:
        runtime.shutdown()


def test_lazy_pid_mismatch_detection_in_ensure_loop_without_init_signal(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController()
    runtime, pool = _make_runtime_with_fake_browser(controller)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    monkeypatch.setattr(os, "getpid", lambda: 30001)
    parent_loop = runtime.initialize_worker_process()
    assert tasks.extract_candidate_browser("https://live.icecat.biz/p", "open_icecat")["status"] == "succeeded"
    parent_engine = runtime.engine
    parent_browser = controller.browsers[0]

    # Switch PID WITHOUT calling _on_worker_process_init; ensure_loop() must detect PID mismatch lazily
    monkeypatch.setattr(os, "getpid", lambda: 30002)
    try:
        child_loop = runtime.ensure_loop()
        assert child_loop is not parent_loop
        assert not parent_loop.is_closed()
        assert parent_browser.closed is False
        assert pool.bound_loop is None
        assert runtime.engine is None

        c_res = tasks.extract_candidate_browser("https://live.icecat.biz/c", "open_icecat")
        assert c_res["status"] == "succeeded"
        assert runtime.engine is not parent_engine
        assert pool.bound_loop is child_loop
        runtime.shutdown()
        assert child_loop.is_closed()
        assert parent_browser.closed is False
    finally:
        if not parent_loop.is_closed():
            parent_loop.run_until_complete(parent_browser.close())
            parent_loop.run_until_complete(controller.handles[0].stop())
            if parent_engine is not None:
                parent_loop.run_until_complete(parent_engine.dispose())
            parent_loop.close()
        asyncio.set_event_loop(None)


def test_bounded_teardown_when_browser_close_and_playwright_stop_hang(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController(hang_browser_close=True, hang_playwright_stop=True)
    pool = BrowserExtractionPool(
        max_concurrency=1,
        timeout_seconds=5.0,
        close_timeout_seconds=0.1,
        playwright_factory=controller.factory(),
    )
    runtime = WorkerEventLoopRuntime(browser_pool_instance=pool, shutdown_timeout_seconds=0.2)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    loop = runtime.initialize_worker_process()
    res = tasks.extract_candidate_browser("https://live.icecat.biz/hang-close", "open_icecat")
    assert res["status"] == "succeeded"

    t0 = time.monotonic()
    runtime.shutdown()
    elapsed = time.monotonic() - t0

    # Must complete rapidly despite 30s simulated hangs in browser.close() & playwright.stop()
    assert elapsed < 2.0
    assert loop.is_closed()
    assert runtime.engine is None
    assert pool._browser is None
    assert pool._playwright is None
    assert pool.bound_loop is None


def test_same_pid_repeated_initialization_closes_previous_loop_cleanly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    controller = _FakePlaywrightController()
    runtime, pool = _make_runtime_with_fake_browser(controller)

    monkeypatch.setattr(settings, "open_world_browser_enabled", True)
    monkeypatch.setattr(tasks, "worker_runtime", runtime)
    monkeypatch.setattr(browser_worker, "_default_dns_resolver", _public_resolver)

    first_loop = runtime.initialize_worker_process()
    assert tasks.extract_candidate_browser("https://live.icecat.biz/first", "open_icecat")["status"] == "succeeded"
    first_browser = controller.browsers[0]

    # Second initialize_worker_process() in the SAME PID must shut down the first loop cleanly
    second_loop = runtime.initialize_worker_process()
    try:
        assert second_loop is not first_loop
        assert first_loop.is_closed()
        assert first_browser.closed is True
        assert controller.browser_close_count == 1
        assert controller.stop_count == 1
        assert pool.bound_loop is None

        second_res = tasks.extract_candidate_browser("https://live.icecat.biz/second", "open_icecat")
        assert second_res["status"] == "succeeded"
        assert pool.bound_loop is second_loop
        assert controller.launch_count == 2
    finally:
        runtime.shutdown()

    assert second_loop.is_closed()
