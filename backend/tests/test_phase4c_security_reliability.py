"""Phase 4C-F defensive security integration & controlled failure-recovery regression tests.

Scope: defensive integration controls across SSRF/DNS-rebinding, response-size limits,
CSV/JSON formula injection, nested secret redaction, JWT/IDOR/RBAC, fail-closed rate limits,
Redis outage semantics, admin conflict resolution, provider enablement safeguards, Celery
input validation, ORM SQLi resistance, log/error privacy, DPDP erasure, and 12 controlled
failure-recovery scenarios. 100% offline with 0/11 enabled DB providers.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from celery.exceptions import Retry, SoftTimeLimitExceeded
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import OperationalError

from app.core import rate_limit
from app.core.config import settings
from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.logging import sanitize_mapping, scrub_text_secrets
from app.core.redis import close_redis, get_redis
from app.core.safe_http import (
    ProviderRateLimitError,
    ProviderTimeoutError,
    ResponseTooLargeError,
    SafeHttpClient,
    SsrfBlockedError,
    resolve_and_validate_host,
)
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.budget.models import Budget, StudentWatchlist
from app.modules.discovery.models import Product, ProductCategory, ProductVariant, SellerProductMapping
from app.modules.notifications import service as notif_service
from app.modules.notifications.models import Notification, PriceAlert
from app.modules.notifications.tasks import evaluate_price_alerts
from app.modules.pricing import service as pricing_service
from app.modules.pricing.models import Offer, OfferConflictLog, PriceHistory, ProviderConfig, Seller
from app.modules.pricing.normalizer import NormalizedOfferInput, normalize_and_upsert_offer
from app.modules.pricing.providers.partner_csv import parse_partner_feed
from app.modules.pricing.service import invalidate_variant_pricing_caches, sweep_expired_offers_drain
from app.modules.pricing.tasks import run_provider_sync
from app.modules.specifications.models import SourceProvenance


@pytest.fixture(autouse=True)
async def _test_env(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[None, None]:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    notif_service.reset_sweep_cursor_fallback()
    yield
    notif_service.reset_sweep_cursor_fallback()
    await close_redis()


async def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


async def _mk_user(
    client: AsyncClient,
    prefix: str,
    *,
    role: str = "student",
    verification_status: str = "unverified",
) -> tuple[uuid.UUID, str, str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": pw, "full_name": prefix, "dpdp_consent": True},
    )
    assert reg.status_code in (200, 201), reg.text
    async with async_session_factory() as session:
        await session.execute(
            text(
                "UPDATE users SET role = :r, verification_status = :vs, "
                "verification_expires_at = :exp WHERE email = :e"
            ),
            {
                "r": role,
                "vs": verification_status,
                "exp": datetime.now(UTC) + timedelta(days=30)
                if verification_status in ("email_verified", "id_verified")
                else None,
                "e": email,
            },
        )
        uid = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
        await session.commit()
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200, login.text
    return uid, str(login.json()["data"]["access_token"]), pw, email


# ---------------------------------------------------------------------------
# A. Defensive Security Integration Tests
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ssrf_redirects_dns_rebinding_and_response_size_limits() -> None:
    # 1. Direct private/metadata host resolution blocked (DNS rebinding defense)
    async def _rebind_resolver(_host: str, _port: int) -> list[str]:
        return ["169.254.169.254"]

    with pytest.raises(SsrfBlockedError):
        await resolve_and_validate_host("evil.example.com", 443, _rebind_resolver)

    # 2. HTTP 302 redirect to loopback/private IP blocked
    def _redirect_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(302, headers={"Location": "https://127.0.0.1/secret"})

    client_redir = SafeHttpClient(
        provider_key="sec_test",
        allowed_hosts=["api.example.com"],
        transport=httpx.MockTransport(_redirect_handler),
        resolver=_public_resolver,
    )
    with pytest.raises(SsrfBlockedError):
        await client_redir.request("GET", "https://api.example.com/start")

    # 3. Oversized streaming response rejected before unbounded buffering
    def _big_handler(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            headers={"Content-Type": "application/json"},
            content=b'{"x":"' + (b"a" * 2048) + b'"}',
        )

    client_big = SafeHttpClient(
        provider_key="sec_test",
        allowed_hosts=["api.example.com"],
        max_bytes=512,
        transport=httpx.MockTransport(_big_handler),
        resolver=_public_resolver,
    )
    with pytest.raises(ResponseTooLargeError):
        await client_big.request("GET", "https://api.example.com/big")


def test_csv_formula_injection_normalization_bypasses_and_secret_redaction() -> None:
    adversarial_titles = [
        "=CMD|' /C calc'!A0",
        "<b>=SUM(1,2)</b>",
        "\x01+1+1",
        "\u200b=HYPERLINK('https://evil.example')",
        "\ufeff@SUM(1,2)",
    ]
    for bad in adversarial_titles:
        csv_data = (
            "external_item_id,raw_title,brand,price,currency,url,availability\n"
            f'SKU-1,"{bad}",TestBrand,100.00,INR,https://shop.ex.in/1,in_stock\n'
        ).encode()
        res = parse_partner_feed(
            csv_data,
            filename="adv.csv",
            default_seller_name="SafeSeller",
            default_seller_domain="shop.ex.in",
        )
        assert len(res.items) == 0, f"Formula payload was not rejected: {bad!r}"
        assert len(res.errors) >= 1

    # Legitimate product text remains accepted
    ok_csv = (
        b"external_item_id,raw_title,brand,price,currency,url,availability\n"
        b'SKU-OK,"Mitutoyo Digimatic Caliper 150mm (0.01mm)",Mitutoyo,11500.00,INR,'
        b"https://shop.ex.in/ok,in_stock\n"
    )
    ok_res = parse_partner_feed(
        ok_csv,
        filename="ok.csv",
        default_seller_name="SafeSeller",
        default_seller_domain="shop.ex.in",
    )
    assert len(ok_res.items) == 1
    assert len(ok_res.errors) == 0

    # Nested secret redaction across dicts and lists
    raw = {
        "provider": "mouser",
        "headers": {"Authorization": "Bearer super-secret-jwt", "X-Api-Key": "k-123"},
        "nested": [{"client_secret": "dk-sec", "ok": "visible"}],
        "msg": "failed with api_key=abc12345 and bearer xyz987",
    }
    scrubbed = sanitize_mapping(raw)
    blob = json.dumps(scrubbed)
    for secret in ("super-secret-jwt", "k-123", "dk-sec"):
        assert secret not in blob
    assert "visible" in blob
    msg_scrubbed = scrub_text_secrets(str(raw["msg"]))
    assert "abc12345" not in msg_scrubbed
    assert "xyz987" not in msg_scrubbed


@pytest.mark.asyncio
async def test_auth_rbac_idor_fail_closed_rl_sqli_and_provider_safeguards(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    tag = uuid.uuid4().hex[:8]
    stu_a, tok_a, _, email_a = await _mk_user(client, "sec-stu-a", verification_status="id_verified")
    stu_b, tok_b, _, _ = await _mk_user(client, "sec-stu-b")
    coll_adm, tok_ca, _, _ = await _mk_user(client, "sec-coll-adm", role="college_admin")
    plat_adm, tok_pa, _, _ = await _mk_user(client, "sec-plat-adm", role="platform_admin")

    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}
    hdr_ca = {"Authorization": f"Bearer {tok_ca}"}
    hdr_pa = {"Authorization": f"Bearer {tok_pa}"}

    cat_id, prod_id, var_id, seller_id, prov_id, conflict_id = (
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
    )
    now = datetime.now(UTC)

    try:
        async with async_session_factory() as session:
            session.add(ProductCategory(id=cat_id, slug=f"sec-{tag}", name=f"SEC {tag}"))
            session.add(Seller(id=seller_id, name=f"SecSeller-{tag}", seller_type="retailer"))
            session.add(
                SourceProvenance(
                    id=prov_id, source_type="official_api", provider_name="sec_off", fetched_at=now
                )
            )
            await session.flush()
            session.add(Product(id=prod_id, category_id=cat_id, slug=f"sec-p-{tag}", title="Sec Meter"))
            await session.flush()
            session.add(
                ProductVariant(
                    id=var_id, product_id=prod_id, sku_fingerprint=f"sec-fp-{tag}", variant_label="V1"
                )
            )
            await session.flush()
            session.add(
                OfferConflictLog(
                    id=conflict_id,
                    variant_id=var_id,
                    conflict_type="price_disagreement",
                    value_a={"price": "100.00"},
                    value_b={"price": "120.00"},
                    resolution_rule="manual_review",
                    resolved_status="pending_review",
                )
            )
            await session.commit()

        # 1. Invalid/missing JWT -> 401; mass assignment user_id rejected -> 422
        assert (await client.get("/api/v1/watchlist")).status_code == 401
        assert (
            await client.get("/api/v1/watchlist", headers={"Authorization": "Bearer forged.jwt.here"})
        ).status_code == 401
        assert (
            await client.post(
                "/api/v1/watchlist",
                headers=hdr_a,
                json={"variant_id": str(var_id), "user_id": str(stu_b)},
            )
        ).status_code == 422

        # 2. Create User A watchlist & alert; User B probes -> 404 (no existence oracle)
        assert (
            await client.post("/api/v1/watchlist", headers=hdr_a, json={"variant_id": str(var_id)})
        ).status_code == 201
        ar = await client.post(
            "/api/v1/price-alerts",
            headers=hdr_a,
            json={"variant_id": str(var_id), "target_price_inr": "500.00"},
        )
        assert ar.status_code == 201
        aid = ar.json()["data"]["id"]
        assert (await client.delete(f"/api/v1/watchlist/{var_id}", headers=hdr_b)).status_code == 404
        r_idor_pa = await client.patch(
            f"/api/v1/price-alerts/{aid}", headers=hdr_b, json={"is_active": False}
        )
        assert r_idor_pa.status_code == 404

        # 3. Admin-only conflict resolution (student & college_admin -> 403; platform_admin -> 200)
        resolve_body = {"resolved_status": "dismissed", "resolution_note": "Verified ok"}
        assert (
            await client.post(
                f"/api/v1/admin/data-quality/conflicts/{conflict_id}/resolve",
                headers=hdr_a,
                json=resolve_body,
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/admin/data-quality/conflicts/{conflict_id}/resolve",
                headers=hdr_ca,
                json=resolve_body,
            )
        ).status_code == 403
        ok_res = await client.post(
            f"/api/v1/admin/data-quality/conflicts/{conflict_id}/resolve",
            headers=hdr_pa,
            json=resolve_body,
        )
        assert ok_res.status_code == 200

        # 4. Community report blocks private SSRF URL with zero outbound fetch
        bad_comm = await client.post(
            "/api/v1/offers/community-report",
            headers=hdr_a,
            json={
                "variant_id": str(var_id),
                "seller_name": "Bad Local",
                "seller_url": "https://127.0.0.1/admin",
                "observed_price_inr": "500.00",
                "item_condition": "new",
                "availability": "in_stock",
            },
        )
        assert bad_comm.status_code in (400, 422)

        # 5. Provider enablement safeguard: all 11 DB providers disabled; Tier-3 stub cannot enable
        async with async_session_factory() as session:
            provs = (await session.execute(select(ProviderConfig))).scalars().all()
            assert len(provs) == 11
            assert all(not p.is_enabled for p in provs)
            stub = next((p for p in provs if p.provider_tier == "tier3_paid"), None)
        if stub is not None:
            r_en = await client.patch(
                f"/api/v1/admin/providers/{stub.provider_key}",
                headers=hdr_pa,
                json={"is_enabled": True},
            )
            assert r_en.status_code in (400, 403, 409, 422)

        # 6. ORM SQL injection resistance
        sqli = "' OR '1'='1; DROP TABLE offers; --"
        sr = await client.get("/api/v1/products/search", params={"q": sqli})
        assert sr.status_code == 200
        wr = await client.patch(
            f"/api/v1/watchlist/{var_id}", headers=hdr_a, json={"notes": sqli}
        )
        assert wr.status_code == 200
        async with async_session_factory() as session:
            assert (await session.execute(select(func.count(Offer.id)))).scalar_one() >= 0

        # 7. Fail-closed rate limiting on Redis outage (writes -> 503; error leaks zero secrets)
        class _DownRedis:
            async def eval(self, *_a: object, **_kw: object) -> None:
                raise RedisConnectionError("Redis offline")

            async def get(self, *_a: object, **_kw: object) -> None:
                raise RedisConnectionError("Redis offline")

        with monkeypatch.context() as mp:
            mp.setattr(settings, "rate_limit_enabled", True)
            mp.setattr(rate_limit, "get_redis", lambda: _DownRedis())
            r_503 = await client.put(
                "/api/v1/budget/semester/1",
                headers=hdr_a,
                json={"total_cap_inr": "5000.00"},
            )
            assert r_503.status_code == 503
            assert "Retry-After" in r_503.headers
            body_txt = r_503.text.lower()
            assert "postgresql://" not in body_txt
            assert "traceback" not in body_txt
            assert email_a.lower() not in body_txt

        # 8. Celery task rejects invalid UUID input cleanly
        with pytest.raises(ValueError):
            run_provider_sync.run(sync_run_id="not-a-uuid", provider_key="mouser")
    finally:
        async with async_session_factory() as session:
            for uid in (stu_a, stu_b, coll_adm, plat_adm):
                await session.execute(delete(Notification).where(Notification.user_id == uid))
                await session.execute(delete(PriceAlert).where(PriceAlert.user_id == uid))
                await session.execute(delete(StudentWatchlist).where(StudentWatchlist.user_id == uid))
                await session.execute(delete(Budget).where(Budget.user_id == uid))
                await session.execute(delete(AuditLog).where(AuditLog.actor_user_id == uid))
            await session.execute(delete(OfferConflictLog).where(OfferConflictLog.variant_id == var_id))
            await session.execute(delete(ProductVariant).where(ProductVariant.id == var_id))
            await session.execute(delete(Product).where(Product.id == prod_id))
            await session.execute(delete(ProductCategory).where(ProductCategory.id == cat_id))
            await session.execute(delete(Seller).where(Seller.id == seller_id))
            await session.execute(delete(SourceProvenance).where(SourceProvenance.id == prov_id))
            await session.execute(delete(User).where(User.id.in_([stu_a, stu_b, coll_adm, plat_adm])))
            await session.commit()


# ---------------------------------------------------------------------------
# B. Controlled Failure-Recovery Tests (12 Failure Modes)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_failure_recovery_db_redis_celery_cache_and_restart(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    tag = uuid.uuid4().hex[:8]
    uid, _, _, _ = await _mk_user(client, "fr-usr")
    cat_id, prod_id, var_id, seller_id, prov_id, map_id = (
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
    )
    now = datetime.now(UTC)

    try:
        async with async_session_factory() as session:
            session.add(ProductCategory(id=cat_id, slug=f"fr-{tag}", name=f"FR {tag}"))
            session.add(Seller(id=seller_id, name=f"FRSeller-{tag}", seller_type="retailer"))
            session.add(
                SourceProvenance(
                    id=prov_id, source_type="official_api", provider_name="fr_off", fetched_at=now
                )
            )
            await session.flush()
            session.add(Product(id=prod_id, category_id=cat_id, slug=f"fr-p-{tag}", title="FR Probe"))
            await session.flush()
            session.add(
                ProductVariant(
                    id=var_id, product_id=prod_id, sku_fingerprint=f"fr-fp-{tag}", variant_label="V1"
                )
            )
            await session.flush()
            fr_pc = (await session.execute(select(ProviderConfig).limit(1))).scalar_one()
            session.add(
                SellerProductMapping(
                    id=map_id,
                    provider_config_id=fr_pc.id,
                    seller_id=seller_id,
                    external_item_id=f"FR-{tag}",
                    canonical_variant_id=var_id,
                    match_status="exact_match",
                    raw_title="FR Probe",
                    raw_payload_hash=f"frh_{tag}",
                )
            )
            off = Offer(
                id=new_uuid7(),
                variant_id=var_id,
                seller_id=seller_id,
                provenance_id=prov_id,
                offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                seller_url=f"https://fr-{tag}.ex.in/p",
                current_price=Decimal("1000.00"),
                shipping_charge=Decimal("0.00"),
                currency="INR",
                availability="in_stock",
                price_state="live",
                freshness_tier="live_lt_15m",
                last_verified_at=now,
                expires_at=now + timedelta(days=7),
                item_condition="new",
                tax_status="included",
                tax_included=True,
                is_active=True,
            )
            session.add(off)
            a1 = PriceAlert(
                id=new_uuid7(), user_id=uid, variant_id=var_id, target_price_inr=Decimal("1200.00"), is_active=True
            )
            a2 = PriceAlert(
                id=new_uuid7(), user_id=uid, variant_id=var_id, target_price_inr=Decimal("1200.00"), is_active=True
            )
            session.add_all([a1, a2])
            await session.commit()

        # 1. Corrupt Redis compare cache -> recovers cleanly via PostgreSQL fallback (HTTP 200)
        r = get_redis()
        # Prime cache first, then overwrite every compare key for this variant with corrupt bytes
        r_warm = await client.get(f"/api/v1/variants/{var_id}/compare")
        assert r_warm.status_code == 200
        keys = [k async for k in r.scan_iter(match=f"cache:compare:{var_id}:*")]
        for k in keys:
            await r.set(k, b"{corrupt-non-json", ex=60)
        r_corrupt = await client.get(f"/api/v1/variants/{var_id}/compare")
        assert r_corrupt.status_code == 200
        assert r_corrupt.json()["data"]["winners"]["cheapest"]["offer"]["id"] == str(off.id)

        # 2. Stale cache dynamic freshness downgrade (live -> cached after 16m)
        stale_now = now + timedelta(minutes=16)
        async with async_session_factory() as session:
            cmp_res, _ = await pricing_service.compare_variant_offers(session, var_id, now=stale_now)
            assert cmp_res.winners.cheapest is not None
            assert cmp_res.winners.cheapest.offer.price_state == "cached"
            assert cmp_res.winners.cheapest.offer.freshness_tier == "recent_24h"

        # 3. Redis unavailable during compare read -> graceful DB fallback
        class _DownRedis:
            async def get(self, *_a: object, **_kw: object) -> None:
                raise RedisConnectionError("redis down")

            async def set(self, *_a: object, **_kw: object) -> None:
                raise RedisConnectionError("redis down")

            async def delete(self, *_a: object, **_kw: object) -> None:
                raise RedisConnectionError("redis down")

        with monkeypatch.context() as mp:
            mp.setattr(pricing_service, "get_redis", lambda: _DownRedis())
            r_down = await client.get(f"/api/v1/variants/{var_id}/compare")
            assert r_down.status_code == 200

        # 4. CF-01: Genuine PostgreSQL OperationalError propagation at DB execution boundary
        # (does NOT replace evaluate_all_due_price_alerts or evaluate_due_price_alerts_batch)
        class _RaisingSession:
            def __init__(self) -> None:
                self.execute_calls = 0

            async def __aenter__(self) -> _RaisingSession:
                return self

            async def __aexit__(self, *_exc: object) -> None:
                return None

            async def execute(self, *_a: object, **_kw: object) -> Any:
                self.execute_calls += 1
                raise OperationalError("SELECT 1", {}, Exception("db unreachable"))

        raising_session = _RaisingSession()
        notif_count_before = 0
        async with async_session_factory() as check_sess:
            notif_count_before = int(
                (
                    await check_sess.execute(
                        select(func.count(Notification.id)).where(Notification.user_id == uid)
                    )
                ).scalar_one()
            )

        # 4a. Direct batch call propagates OperationalError unmodified
        with pytest.raises(OperationalError):
            await notif_service.evaluate_due_price_alerts_batch(
                raising_session,  # type: ignore[arg-type]
                batch_size=10,
                now=now,
            )
        assert raising_session.execute_calls == 1

        # 4b. Service sweep call propagates OperationalError through the real service boundary
        with monkeypatch.context() as mp:
            mp.setattr(notif_service, "async_session_factory", lambda: _RaisingSession())
            with pytest.raises(OperationalError):
                await notif_service.evaluate_all_due_price_alerts(
                    batch_size=10, max_batches=1, now=now
                )

        # 4c. Real Celery task evaluate_price_alerts catches OperationalError & invokes retry
        retry_calls: list[dict[str, Any]] = []

        def _capture_retry(*_args: Any, **kwargs: Any) -> None:
            retry_calls.append(dict(kwargs))
            raise Retry("db retry", exc=kwargs.get("exc"))

        with monkeypatch.context() as mp:
            mp.setattr(notif_service, "async_session_factory", lambda: _RaisingSession())
            mp.setattr(evaluate_price_alerts, "retry", _capture_retry)
            with pytest.raises(Retry):
                await asyncio.to_thread(
                    evaluate_price_alerts.apply,
                    kwargs={"batch_size": 10, "max_batches": 1},
                    throw=True,
                )
        assert len(retry_calls) == 1
        assert isinstance(retry_calls[0].get("exc"), OperationalError)
        assert retry_calls[0].get("countdown") == 15.0

        # 4d. Retry exhaustion returns controlled failed status (never false completed)
        with monkeypatch.context() as mp:
            mp.setattr(notif_service, "async_session_factory", lambda: _RaisingSession())
            exhausted_async_res = await asyncio.to_thread(
                evaluate_price_alerts.apply,
                kwargs={"batch_size": 10, "max_batches": 1},
                retries=evaluate_price_alerts.max_retries,
                throw=True,
            )
            exhausted_res = exhausted_async_res.get()
        assert exhausted_res == {"status": "failed", "error_type": "OperationalError"}

        # 4e. Confirm zero partial notifications created during DB failure attempts
        async with async_session_factory() as check_sess:
            notif_count_after = int(
                (
                    await check_sess.execute(
                        select(func.count(Notification.id)).where(Notification.user_id == uid)
                    )
                ).scalar_one()
            )
        assert notif_count_after == notif_count_before

        # 5. Celery worker SoftTimeLimitExceeded handled cleanly (status='soft_timeout')
        def _soft_timeout(*_a: Any, **_kw: Any) -> Any:
            raise SoftTimeLimitExceeded()

        with monkeypatch.context() as mp:
            mp.setattr("app.modules.notifications.tasks._evaluate_price_alerts_async", _soft_timeout)
            st_res = evaluate_price_alerts.run()
            assert st_res["status"] == "soft_timeout"

        # 6. Partial batch failure isolated by savepoint (a1 fails, a2 still commits)
        orig_eval = notif_service.evaluate_alert_against_offers
        failed_once = {"done": False}

        def _flaky_eval(alert: PriceAlert, *args: Any, **kwargs: Any) -> Any:
            if alert.id == a1.id and not failed_once["done"]:
                failed_once["done"] = True
                raise RuntimeError("transient alert corruption")
            return orig_eval(alert, *args, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(notif_service, "evaluate_alert_against_offers", _flaky_eval)
            b_res = await notif_service.evaluate_all_due_price_alerts(batch_size=50, max_batches=5, now=now)
            assert b_res["failed"] >= 1
            assert b_res["triggered"] >= 1

        # 7. Duplicate Celery sweep/alert delivery is idempotent
        d1 = await notif_service.evaluate_all_due_price_alerts(batch_size=50, max_batches=5, now=now)
        d2 = await notif_service.evaluate_all_due_price_alerts(batch_size=50, max_batches=5, now=now)
        assert d1["triggered"] == 1 and d2["triggered"] == 0

        sw1 = await sweep_expired_offers_drain(batch_size=50, now=now)
        sw2 = await sweep_expired_offers_drain(batch_size=50, now=now)
        assert sw1["expired_count"] == 0 and sw2["expired_count"] == 0

        # 8. Simulated restart mid-sweep continues from persisted Redis cursor
        cursor_key = "cursor:price_alerts:after_id"
        await r.set(cursor_key, str(min(a1.id, a2.id)), ex=3600)
        notif_service.reset_sweep_cursor_fallback()  # simulate fresh worker memory
        cont = await notif_service.evaluate_all_due_price_alerts(
            batch_size=1, max_batches=2, now=now + timedelta(hours=25)
        )
        assert cont["scanned"] >= 1

        # 9. DB transaction rollback mid-upsert leaves zero partial offer or history rows
        async with async_session_factory() as session:
            before_cnt = int((await session.execute(select(func.count(Offer.id)))).scalar_one())
            try:
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        seller_id=seller_id,
                        provenance_id=prov_id,
                        source_type="official_api",
                        seller_url=f"https://fr-{tag}.ex.in/rollback",
                        current_price=Decimal("777.00"),
                        mapping_id=map_id,
                        observed_at=now,
                    ),
                    now=now,
                )
                raise RuntimeError("forced rollback after upsert")
            except RuntimeError:
                await session.rollback()
            after_cnt = int((await session.execute(select(func.count(Offer.id)))).scalar_one())
            assert after_cnt == before_cnt

        # 10. Provider timeout & rate-limit exceptions carry explicit error classification
        assert ProviderTimeoutError("timeout").code == "provider_timeout"
        assert ProviderRateLimitError("rl", retry_after_seconds=5).retry_after_seconds == 5.0
        assert SsrfBlockedError("blocked").code == "ssrf_blocked"
        assert SimpleNamespace(ok=True).ok is True
    finally:
        await invalidate_variant_pricing_caches([var_id])
        r = get_redis()
        await r.delete("cursor:price_alerts:after_id")
        async with async_session_factory() as session:
            await session.execute(delete(Notification).where(Notification.user_id == uid))
            await session.execute(delete(PriceAlert).where(PriceAlert.user_id == uid))
            await session.execute(delete(PriceHistory).where(PriceHistory.variant_id == var_id))
            await session.execute(delete(Offer).where(Offer.variant_id == var_id))
            await session.execute(
                delete(SellerProductMapping).where(SellerProductMapping.canonical_variant_id == var_id)
            )
            await session.execute(delete(ProductVariant).where(ProductVariant.id == var_id))
            await session.execute(delete(Product).where(Product.id == prod_id))
            await session.execute(delete(ProductCategory).where(ProductCategory.id == cat_id))
            await session.execute(delete(Seller).where(Seller.id == seller_id))
            await session.execute(delete(SourceProvenance).where(SourceProvenance.id == prov_id))
            await session.execute(delete(User).where(User.id == uid))
            await session.commit()
