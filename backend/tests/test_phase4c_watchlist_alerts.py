"""Phase 4C-E comprehensive test suite: watchlists, price alerts, inbox, SKIP LOCKED, worker retry, DPDP."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace
from typing import Any

import pytest
from celery.exceptions import Retry, SoftTimeLimitExceeded
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import delete, func, insert, or_, select
from sqlalchemy.exc import OperationalError

from app.core import rate_limit
from app.core.celery_app import celery_app
from app.core.config import settings
from app.core.database import async_session_factory
from app.core.email import InMemoryEmailProvider, set_email_provider_override
from app.core.ids import new_uuid7
from app.core.redis import close_redis, get_redis
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.budget.models import Budget, ShoppingList, ShoppingListItem, StudentWatchlist
from app.modules.budget.watchlist import WATCHLIST_MAX_ITEMS, _select_best_watchlist_offer
from app.modules.discovery.models import Product, ProductCategory, ProductVariant
from app.modules.notifications import service as notif_service
from app.modules.notifications.models import Notification, PriceAlert
from app.modules.notifications.price_alerts import (
    MAX_ACTIVE_ALERTS_PER_USER,
    MAX_TOTAL_ALERTS_PER_USER,
    evaluate_alert_against_offers,
    is_fx_fresh_for_offer,
    validate_drop_pct_threshold,
)
from app.modules.notifications.tasks import evaluate_price_alerts
from app.modules.pricing.models import Offer, PriceHistory, Seller
from app.modules.specifications.models import SourceProvenance


@pytest.fixture(autouse=True)
async def _test_env(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[None, None]:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    yield
    set_email_provider_override(None)
    await close_redis()


async def _mk_user(client: AsyncClient, prefix: str) -> tuple[uuid.UUID, str, str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": pw, "full_name": prefix, "dpdp_consent": True},
    )
    assert reg.status_code in (200, 201), reg.text
    async with async_session_factory() as session:
        uid = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200, login.text
    return uid, str(login.json()["data"]["access_token"]), pw, email


async def _seed_catalog_fixture(
    *,
    num_variants: int = 2,
    tag: str | None = None,
) -> dict[str, Any]:
    t = tag or uuid.uuid4().hex[:8]
    cat_id, prod_id, prod_inactive_id, seller_id = new_uuid7(), new_uuid7(), new_uuid7(), new_uuid7()
    prov_off_id, prov_comm_id = new_uuid7(), new_uuid7()
    var_ids = [new_uuid7() for _ in range(num_variants)]
    var_inactive_id = new_uuid7()
    now = datetime.now(UTC)

    async with async_session_factory() as session:
        session.add(ProductCategory(id=cat_id, slug=f"p4ce-{t}", name=f"P4CE Cat {t}"))
        session.add(
            Seller(id=seller_id, name=f"P4CESeller-{t}", seller_type="retailer", domain=f"{t}.ex.in")
        )
        session.add_all(
            [
                SourceProvenance(
                    id=prov_off_id, source_type="official_api", provider_name="p4ce_off", fetched_at=now
                ),
                SourceProvenance(
                    id=prov_comm_id,
                    source_type="community_verified",
                    provider_name="p4ce_comm",
                    fetched_at=now,
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                Product(id=prod_id, category_id=cat_id, slug=f"p4ce-p-{t}", title=f"P4CE Item {t}"),
                Product(
                    id=prod_inactive_id,
                    category_id=cat_id,
                    slug=f"p4ce-in-{t}",
                    title=f"Inactive Item {t}",
                    is_active=False,
                ),
            ]
        )
        await session.flush()
        session.add_all(
            [
                ProductVariant(
                    id=vid,
                    product_id=prod_id,
                    sku_fingerprint=f"p4ce-fp-{t}-{idx}",
                    variant_label=f"Var-{idx}",
                )
                for idx, vid in enumerate(var_ids)
            ]
            + [
                ProductVariant(
                    id=var_inactive_id,
                    product_id=prod_inactive_id,
                    sku_fingerprint=f"p4ce-fp-in-{t}",
                    variant_label="InactiveVar",
                )
            ]
        )
        await session.commit()

    return {
        "tag": t,
        "cat_id": cat_id,
        "prod_id": prod_id,
        "prod_inactive_id": prod_inactive_id,
        "seller_id": seller_id,
        "prov_off_id": prov_off_id,
        "prov_comm_id": prov_comm_id,
        "var_ids": var_ids,
        "var_inactive_id": var_inactive_id,
    }


def _mk_offer(
    *,
    variant_id: uuid.UUID,
    seller_id: uuid.UUID,
    provenance_id: uuid.UUID,
    price: str,
    shipping: str | None,
    tax_status: str = "included",
    condition: str = "new",
    availability: str = "in_stock",
    anomaly_flagged: bool = False,
    age_minutes: int = 5,
    expires_days: int = 30,
    native_currency: str | None = None,
    fx_rate_to_inr: str | None = None,
    fx_age_hours: int | None = None,
    is_active: bool = True,
    now: datetime | None = None,
) -> Offer:
    ref = now or datetime.now(UTC)
    verified = ref - timedelta(minutes=age_minutes)
    fx_obs = ref - timedelta(hours=fx_age_hours) if fx_age_hours is not None else None
    return Offer(
        id=new_uuid7(),
        variant_id=variant_id,
        seller_id=seller_id,
        provenance_id=provenance_id,
        offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        seller_url=f"https://example.in/{variant_id.hex}/{uuid.uuid4().hex[:6]}",
        current_price=Decimal(price),
        shipping_charge=Decimal(shipping) if shipping is not None else None,
        platform_fee=Decimal("0.00"),
        other_charges=Decimal("0.00"),
        currency="INR",
        native_currency=native_currency,
        fx_rate_to_inr=Decimal(fx_rate_to_inr) if fx_rate_to_inr is not None else None,
        fx_observed_at=fx_obs,
        availability=availability,
        price_state="live" if age_minutes < 15 else "cached",
        freshness_tier=(
            "live_lt_15m"
            if age_minutes < 15
            else "recent_24h"
            if age_minutes < 24 * 60
            else "aging_7d"
            if age_minutes < 7 * 24 * 60
            else "stale_gt_7d"
        ),
        last_verified_at=verified,
        expires_at=ref + timedelta(days=expires_days),
        item_condition=condition,
        tax_status=tax_status,
        tax_included=(tax_status == "included"),
        is_active=is_active,
        anomaly_flagged=anomaly_flagged,
    )


async def _cleanup_all(user_ids: list[uuid.UUID], fx: dict[str, Any]) -> None:
    all_var_ids = list(fx["var_ids"]) + [fx["var_inactive_id"]]
    user_id_strs = [str(u) for u in user_ids]
    async with async_session_factory() as session:
        if user_ids:
            await session.execute(delete(Notification).where(Notification.user_id.in_(user_ids)))
            await session.execute(delete(PriceAlert).where(PriceAlert.user_id.in_(user_ids)))
            await session.execute(delete(StudentWatchlist).where(StudentWatchlist.user_id.in_(user_ids)))
            await session.execute(delete(Budget).where(Budget.user_id.in_(user_ids)))
            sl_ids = select(ShoppingList.id).where(ShoppingList.user_id.in_(user_ids))
            await session.execute(
                delete(ShoppingListItem).where(ShoppingListItem.shopping_list_id.in_(sl_ids))
            )
            await session.execute(delete(ShoppingList).where(ShoppingList.user_id.in_(user_ids)))
            await session.execute(
                delete(AuditLog).where(
                    or_(
                        AuditLog.actor_user_id.in_(user_ids),
                        AuditLog.resource_id.in_(user_id_strs),
                    )
                )
            )
        await session.execute(delete(PriceHistory).where(PriceHistory.variant_id.in_(all_var_ids)))
        await session.execute(delete(Offer).where(Offer.variant_id.in_(all_var_ids)))
        await session.execute(delete(ProductVariant).where(ProductVariant.id.in_(all_var_ids)))
        await session.execute(
            delete(Product).where(Product.id.in_([fx["prod_id"], fx["prod_inactive_id"]]))
        )
        await session.execute(delete(ProductCategory).where(ProductCategory.id == fx["cat_id"]))
        await session.execute(delete(Seller).where(Seller.id == fx["seller_id"]))
        await session.execute(
            delete(SourceProvenance).where(
                SourceProvenance.id.in_([fx["prov_off_id"], fx["prov_comm_id"]])
            )
        )
        if user_ids:
            await session.execute(delete(User).where(User.id.in_(user_ids)))
        await session.commit()


# ---------------------------------------------------------------------------
# 1. Watchlist CRUD, Enrichment, Caps, Concurrency, IDOR & Redis Fail-Closed
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_watchlist_crud_enrichment_idor_and_fail_closed(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid_a, tok_a, _, _ = await _mk_user(client, "wl-a")
    uid_b, tok_b, _, _ = await _mk_user(client, "wl-b")
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}
    fx = await _seed_catalog_fixture(num_variants=3)
    v_conf, v_noship, v_taxex = fx["var_ids"]
    try:
        async with async_session_factory() as session:
            session.add_all(
                [
                    _mk_offer(
                        variant_id=v_conf,
                        seller_id=fx["seller_id"],
                        provenance_id=fx["prov_off_id"],
                        price="900.00",
                        shipping="50.00",
                    ),
                    _mk_offer(
                        variant_id=v_noship,
                        seller_id=fx["seller_id"],
                        provenance_id=fx["prov_off_id"],
                        price="400.00",
                        shipping=None,
                    ),
                    _mk_offer(
                        variant_id=v_taxex,
                        seller_id=fx["seller_id"],
                        provenance_id=fx["prov_off_id"],
                        price="500.00",
                        shipping="20.00",
                        tax_status="excluded",
                    ),
                ]
            )
            await session.commit()

        # Auth & invalid JWT
        assert (await client.get("/api/v1/watchlist")).status_code == 401
        assert (
            await client.get("/api/v1/watchlist", headers={"Authorization": "Bearer bad.jwt.token"})
        ).status_code == 401

        # extra=forbid, invalid budget, inactive/unknown variant
        assert (
            await client.post(
                "/api/v1/watchlist",
                headers=hdr_a,
                json={"variant_id": str(v_conf), "user_id": str(uid_b)},
            )
        ).status_code == 422
        for bad_budget in ("0.00", "-10.00", "0.004", "NaN"):
            assert (
                await client.post(
                    "/api/v1/watchlist",
                    headers=hdr_a,
                    json={"variant_id": str(v_conf), "target_budget_inr": bad_budget},
                )
            ).status_code == 422
        assert (
            await client.post(
                "/api/v1/watchlist",
                headers=hdr_a,
                json={"variant_id": str(fx["var_inactive_id"])},
            )
        ).status_code == 404
        assert (
            await client.post(
                "/api/v1/watchlist",
                headers=hdr_a,
                json={"variant_id": str(new_uuid7())},
            )
        ).status_code == 404

        # Add 3 variants (confirmed, shipping-unknown, tax-excluded)
        r1 = await client.post(
            "/api/v1/watchlist",
            headers=hdr_a,
            json={"variant_id": str(v_conf), "target_budget_inr": "1000.00", "notes": " <b>Lab</b> "},
        )
        assert r1.status_code == 201, r1.text
        d1 = r1.json()["data"]
        assert d1["comparable_total_inr"] == "950.00"
        assert d1["target_delta_inr"] == "-50.00"
        assert d1["notes"] == "Lab"

        # Duplicate -> 409
        assert (
            await client.post("/api/v1/watchlist", headers=hdr_a, json={"variant_id": str(v_conf)})
        ).status_code == 409

        r2 = await client.post(
            "/api/v1/watchlist",
            headers=hdr_a,
            json={"variant_id": str(v_noship), "target_budget_inr": "500.00"},
        )
        assert r2.status_code == 201 and r2.json()["data"]["target_delta_inr"] is None
        assert r2.json()["data"]["shipping_unknown"] is True

        r3 = await client.post(
            "/api/v1/watchlist",
            headers=hdr_a,
            json={"variant_id": str(v_taxex), "target_budget_inr": "600.00"},
        )
        assert r3.status_code == 201 and r3.json()["data"]["target_delta_inr"] is None
        assert r3.json()["data"]["comparable_total_inr"] is None

        # List enrichment, under_target_only, sort=delta_asc
        r_list = await client.get("/api/v1/watchlist", headers=hdr_a, params={"sort": "delta_asc"})
        assert r_list.status_code == 200
        assert r_list.json()["meta"]["total"] == 3
        assert r_list.json()["data"][0]["variant_id"] == str(v_conf)

        r_under = await client.get(
            "/api/v1/watchlist", headers=hdr_a, params={"under_target_only": "true"}
        )
        assert r_under.status_code == 200
        assert [i["variant_id"] for i in r_under.json()["data"]] == [str(v_conf)]

        # PATCH empty -> 422, partial update & explicit null clear
        assert (
            await client.patch(f"/api/v1/watchlist/{v_conf}", headers=hdr_a, json={})
        ).status_code == 422
        r_patch = await client.patch(
            f"/api/v1/watchlist/{v_conf}",
            headers=hdr_a,
            json={"target_budget_inr": "900.00"},
        )
        assert r_patch.status_code == 200 and r_patch.json()["data"]["target_delta_inr"] == "50.00"
        assert r_patch.json()["data"]["notes"] == "Lab"
        r_clr = await client.patch(
            f"/api/v1/watchlist/{v_conf}", headers=hdr_a, json={"target_budget_inr": None}
        )
        assert r_clr.status_code == 200 and r_clr.json()["data"]["target_budget_inr"] is None

        # IDOR: User B cannot view, patch, or delete User A's entries
        assert (await client.get("/api/v1/watchlist", headers=hdr_b)).json()["data"] == []
        assert (
            await client.patch(
                f"/api/v1/watchlist/{v_conf}", headers=hdr_b, json={"notes": "hijack"}
            )
        ).status_code == 404
        assert (await client.delete(f"/api/v1/watchlist/{v_conf}", headers=hdr_b)).status_code == 404

        # Fail-closed 503 when Redis is down on writes
        class _DownRedis:
            async def eval(self, *args: object, **kwargs: object) -> None:
                raise RedisConnectionError("Redis offline")

        with monkeypatch.context() as mp:
            mp.setattr(settings, "rate_limit_enabled", True)
            mp.setattr(rate_limit, "get_redis", lambda: _DownRedis())
            assert (
                await client.post(
                    "/api/v1/watchlist", headers=hdr_b, json={"variant_id": str(v_conf)}
                )
            ).status_code == 503
            assert (
                await client.patch(
                    f"/api/v1/watchlist/{v_conf}", headers=hdr_a, json={"notes": "x"}
                )
            ).status_code == 503
            assert (await client.delete(f"/api/v1/watchlist/{v_conf}", headers=hdr_a)).status_code == 503

        # Delete & re-delete
        assert (await client.delete(f"/api/v1/watchlist/{v_conf}", headers=hdr_a)).status_code == 204
        assert (await client.delete(f"/api/v1/watchlist/{v_conf}", headers=hdr_a)).status_code == 404
    finally:
        await _cleanup_all([uid_a, uid_b], fx)


@pytest.mark.asyncio
async def test_watchlist_cap_100_and_concurrent_race(client: AsyncClient) -> None:
    uid, tok, _, _ = await _mk_user(client, "wl-cap")
    hdr = {"Authorization": f"Bearer {tok}"}
    fx = await _seed_catalog_fixture(num_variants=WATCHLIST_MAX_ITEMS + 3)
    try:
        # Pre-seed 99 watchlist rows directly, then fire 5 concurrent POSTs -> strictly 1 succeeds!
        async with async_session_factory() as session:
            session.add_all(
                [
                    StudentWatchlist(id=new_uuid7(), user_id=uid, variant_id=vid)
                    for vid in fx["var_ids"][: WATCHLIST_MAX_ITEMS - 1]
                ]
            )
            await session.commit()

        async def _add(vid: uuid.UUID) -> int:
            r = await client.post("/api/v1/watchlist", headers=hdr, json={"variant_id": str(vid)})
            return r.status_code

        statuses = await asyncio.gather(
            *[_add(vid) for vid in fx["var_ids"][WATCHLIST_MAX_ITEMS - 1 :]]
        )
        assert sorted(statuses) == [201, 409, 409, 409]
        async with async_session_factory() as session:
            cnt = int(
                (
                    await session.execute(
                        select(func.count(StudentWatchlist.id)).where(StudentWatchlist.user_id == uid)
                    )
                ).scalar_one()
            )
            assert cnt == WATCHLIST_MAX_ITEMS
    finally:
        await _cleanup_all([uid], fx)


# ---------------------------------------------------------------------------
# 2. Price Alerts CRUD, Threshold Boundaries, Baseline Snapshot, Cap & IDOR
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_price_alert_crud_thresholds_cap_idor_and_fail_closed(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid_a, tok_a, _, _ = await _mk_user(client, "pa-a")
    uid_b, tok_b, _, _ = await _mk_user(client, "pa-b")
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}
    fx = await _seed_catalog_fixture(num_variants=2)
    v_priced, v_nobase = fx["var_ids"]
    try:
        async with async_session_factory() as session:
            session.add_all(
                [
                    _mk_offer(
                        variant_id=v_priced,
                        seller_id=fx["seller_id"],
                        provenance_id=fx["prov_off_id"],
                        price="2000.00",
                        shipping="100.00",
                    ),
                    # Shipping-unknown offer cannot establish baseline for drop_pct_threshold
                    _mk_offer(
                        variant_id=v_nobase,
                        seller_id=fx["seller_id"],
                        provenance_id=fx["prov_off_id"],
                        price="1500.00",
                        shipping=None,
                    ),
                ]
            )
            await session.commit()

        # Auth, invalid JWT, extra=forbid
        assert (await client.get("/api/v1/price-alerts")).status_code == 401
        assert (
            await client.get("/api/v1/price-alerts", headers={"Authorization": "Bearer invalid.jwt"})
        ).status_code == 401
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={"variant_id": str(v_priced), "target_price_inr": "1500", "trigger_count": 9},
            )
        ).status_code == 422

        # Missing both thresholds -> 400
        assert (
            await client.post("/api/v1/price-alerts", headers=hdr_a, json={"variant_id": str(v_priced)})
        ).status_code == 400

        # drop_pct_threshold without confirmed baseline -> 400
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={"variant_id": str(v_nobase), "drop_pct_threshold": "10.00"},
            )
        ).status_code == 400

        # Raw threshold bounds, sub-paisa, cooldown, channels
        for bad_pct in (Decimal("0.999"), Decimal("90.004"), Decimal("NaN")):
            with pytest.raises(ValueError):
                validate_drop_pct_threshold(bad_pct)
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={"variant_id": str(v_priced), "drop_pct_threshold": "0.999"},
            )
        ).status_code == 422
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={"variant_id": str(v_priced), "target_price_inr": "0.004"},
            )
        ).status_code == 422
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={"variant_id": str(v_priced), "target_price_inr": "1500", "cooldown_hours": 5},
            )
        ).status_code == 422
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={"variant_id": str(v_priced), "target_price_inr": "1500", "cooldown_hours": 169},
            )
        ).status_code == 422
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={
                    "variant_id": str(v_priced),
                    "target_price_inr": "1500",
                    "channel_in_app": False,
                    "channel_email": False,
                },
            )
        ).status_code == 422

        # Valid create snapshots confirmed delivered baseline (2000 + 100 = 2100.00); channel_email=False
        r_ok = await client.post(
            "/api/v1/price-alerts",
            headers=hdr_a,
            json={"variant_id": str(v_priced), "drop_pct_threshold": "10.00"},
        )
        assert r_ok.status_code == 201, r_ok.text
        created = r_ok.json()["data"]
        alert_id = created["id"]
        assert created["baseline_price_inr"] == "2100.00"
        assert created["channel_email"] is False
        assert created["channel_in_app"] is True

        # IDOR: User B cannot patch/delete User A's alert
        assert (await client.get("/api/v1/price-alerts", headers=hdr_b)).json()["data"] == []
        assert (
            await client.patch(
                f"/api/v1/price-alerts/{alert_id}", headers=hdr_b, json={"is_active": False}
            )
        ).status_code == 404
        assert (
            await client.delete(f"/api/v1/price-alerts/{alert_id}", headers=hdr_b)
        ).status_code == 404

        # Cap 25 active alerts: create 24 more, 26th -> 409; inactive allowed; reactivating -> 409
        for _ in range(MAX_ACTIVE_ALERTS_PER_USER - 1):
            r = await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={"variant_id": str(v_priced), "target_price_inr": "1800.00"},
            )
            assert r.status_code == 201
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={"variant_id": str(v_priced), "target_price_inr": "1800.00"},
            )
        ).status_code == 409
        r_inact = await client.post(
            "/api/v1/price-alerts",
            headers=hdr_a,
            json={"variant_id": str(v_priced), "target_price_inr": "1800.00", "is_active": False},
        )
        assert r_inact.status_code == 201
        assert (
            await client.patch(
                f"/api/v1/price-alerts/{r_inact.json()['data']['id']}",
                headers=hdr_a,
                json={"is_active": True},
            )
        ).status_code == 409

        # Redis down -> 503 on write
        class _DownRedis:
            async def eval(self, *args: object, **kwargs: object) -> None:
                raise RedisConnectionError("Redis offline")

        with monkeypatch.context() as mp:
            mp.setattr(settings, "rate_limit_enabled", True)
            mp.setattr(rate_limit, "get_redis", lambda: _DownRedis())
            assert (
                await client.delete(f"/api/v1/price-alerts/{alert_id}", headers=hdr_a)
            ).status_code == 503

        assert (await client.delete(f"/api/v1/price-alerts/{alert_id}", headers=hdr_a)).status_code == 204
    finally:
        await _cleanup_all([uid_a, uid_b], fx)


# ---------------------------------------------------------------------------
# 3. Evaluation Eligibility, Uncertainty, Dedup, Cooldown, Email & Inbox
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_alert_evaluation_eligibility_dedup_email_and_inbox(client: AsyncClient) -> None:
    uid_a, tok_a, _, email_a = await _mk_user(client, "ev-a")
    uid_b, tok_b, _, _ = await _mk_user(client, "ev-b")
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}
    fx = await _seed_catalog_fixture(num_variants=3)
    v_main, v_noship, v_inelig = fx["var_ids"]
    now = datetime.now(UTC)
    email_provider = InMemoryEmailProvider()
    set_email_provider_override(email_provider)
    try:
        # 1. Ineligible offers must NEVER trigger alerts
        inelig_offers = [
            _mk_offer(
                variant_id=v_inelig,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_comm_id"],
                price="100.00",
                shipping="0.00",
                now=now,
            ),
            _mk_offer(
                variant_id=v_inelig,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="100.00",
                shipping="0.00",
                age_minutes=25 * 60,  # aging_7d
                now=now,
            ),
            _mk_offer(
                variant_id=v_inelig,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="100.00",
                shipping="0.00",
                age_minutes=8 * 24 * 60,  # stale_gt_7d
                now=now,
            ),
            _mk_offer(
                variant_id=v_inelig,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="100.00",
                shipping="0.00",
                expires_days=-1,  # expired
                now=now,
            ),
            _mk_offer(
                variant_id=v_inelig,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="100.00",
                shipping="0.00",
                availability="out_of_stock",
                now=now,
            ),
            _mk_offer(
                variant_id=v_inelig,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="100.00",
                shipping="0.00",
                anomaly_flagged=True,
                now=now,
            ),
            _mk_offer(
                variant_id=v_inelig,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="100.00",
                shipping="0.00",
                condition="used",
                now=now,
            ),
            _mk_offer(
                variant_id=v_inelig,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="100.00",
                shipping="0.00",
                tax_status="excluded",
                now=now,
            ),
            _mk_offer(
                variant_id=v_inelig,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="100.00",
                shipping="0.00",
                native_currency="USD",
                fx_rate_to_inr="83.500000",
                fx_age_hours=73,  # stale FX > 72h
                now=now,
            ),
        ]
        # Eligible recent_24h cached official offer for v_main (950 + 50 = 1000)
        off_main = _mk_offer(
            variant_id=v_main,
            seller_id=fx["seller_id"],
            provenance_id=fx["prov_off_id"],
            price="950.00",
            shipping="50.00",
            age_minutes=30,
            now=now,
        )
        # Shipping-unknown offer for v_noship
        off_ns = _mk_offer(
            variant_id=v_noship,
            seller_id=fx["seller_id"],
            provenance_id=fx["prov_off_id"],
            price="700.00",
            shipping=None,
            now=now,
        )
        async with async_session_factory() as session:
            session.add_all(inelig_offers + [off_main, off_ns])
            # Alerts:
            a_inelig = PriceAlert(
                id=new_uuid7(),
                user_id=uid_a,
                variant_id=v_inelig,
                item_condition="new",
                target_price_inr=Decimal("500.00"),
                cooldown_hours=6,
                channel_in_app=True,
                channel_email=False,
                is_active=True,
            )
            a_main = PriceAlert(
                id=new_uuid7(),
                user_id=uid_a,
                variant_id=v_main,
                item_condition="new",
                target_price_inr=Decimal("1000.00"),
                drop_pct_threshold=Decimal("15.00"),
                baseline_price_inr=Decimal("1200.00"),
                cooldown_hours=6,
                channel_in_app=True,
                channel_email=True,
                is_active=True,
            )
            a_ns = PriceAlert(
                id=new_uuid7(),
                user_id=uid_a,
                variant_id=v_noship,
                item_condition="new",
                target_price_inr=Decimal("800.00"),
                cooldown_hours=6,
                channel_in_app=True,
                channel_email=False,
                is_active=True,
            )
            session.add_all([a_inelig, a_main, a_ns])
            await session.commit()

        # First tick: fires a_main and a_ns; strictly suppresses a_inelig
        res1 = await notif_service.evaluate_all_due_price_alerts(now=now)
        assert res1["triggered"] == 2
        assert res1["notifications_created"] == 2
        assert res1["emails_sent"] == 1
        assert len(email_provider.sent) == 1 and email_provider.sent[0].to == email_a

        # Check notification inbox + shipping_unknown warning
        r_inbox = await client.get("/api/v1/notifications", headers=hdr_a)
        assert r_inbox.status_code == 200
        inbox = r_inbox.json()["data"]
        assert inbox["unread_count"] == 2
        ns_notif = next(n for n in inbox["items"] if n["payload"]["variant_id"] == str(v_noship))
        assert ns_notif["payload"]["shipping_unknown"] is True
        assert "Excludes unconfirmed shipping charges" in ns_notif["body"]

        # IDOR: User B cannot see or mark User A's notification read
        assert (await client.get("/api/v1/notifications", headers=hdr_b)).json()["data"]["unread_count"] == 0
        assert (
            await client.post(f"/api/v1/notifications/{ns_notif['id']}/read", headers=hdr_b)
        ).status_code == 404

        # Read single (idempotent) + unread_only + read-all
        r_rd = await client.post(f"/api/v1/notifications/{ns_notif['id']}/read", headers=hdr_a)
        assert r_rd.status_code == 200 and r_rd.json()["data"]["read_at"] is not None
        assert (
            await client.get("/api/v1/notifications", headers=hdr_a, params={"unread_only": "true"})
        ).json()["data"]["unread_count"] == 1
        r_all = await client.post("/api/v1/notifications/read-all", headers=hdr_a)
        assert r_all.status_code == 200 and r_all.json()["data"]["marked_read"] == 1
        assert (
            await client.get("/api/v1/notifications", headers=hdr_a)
        ).json()["data"]["unread_count"] == 0

        # Second tick within cooldown -> 0 fired
        res2 = await notif_service.evaluate_all_due_price_alerts(now=now + timedelta(hours=2))
        assert res2["triggered"] == 0

        # Third tick AFTER cooldown, SAME offer & SAME price -> novelty check suppresses!
        res3 = await notif_service.evaluate_all_due_price_alerts(now=now + timedelta(hours=7))
        assert res3["triggered"] == 0

        # Lower price on same offer after cooldown -> fires cleanly! Email failure does NOT rollback inbox!
        class _BrokenEmail(InMemoryEmailProvider):
            async def send(self, message: Any) -> None:
                raise RuntimeError("SMTP down")

        set_email_provider_override(_BrokenEmail())
        async with async_session_factory() as session:
            row = await session.get(Offer, off_main.id)
            assert row is not None
            row.current_price = Decimal("850.00")
            row.last_verified_at = now + timedelta(hours=7)
            await session.commit()

        res4 = await notif_service.evaluate_all_due_price_alerts(now=now + timedelta(hours=7, minutes=5))
        assert res4["triggered"] == 1
        assert res4["notifications_created"] == 1
        assert res4["emails_failed"] == 1
        assert (
            await client.get("/api/v1/notifications", headers=hdr_a)
        ).json()["data"]["unread_count"] == 1

        # Unit check: shipping-unknown offer never fires drop_pct_threshold (incompatible price base)
        dummy_alert = PriceAlert(
            id=new_uuid7(),
            user_id=uid_a,
            variant_id=v_noship,
            item_condition="new",
            drop_pct_threshold=Decimal("10.00"),
            baseline_price_inr=Decimal("1000.00"),
            cooldown_hours=6,
            is_active=True,
        )
        assert (
            evaluate_alert_against_offers(
                dummy_alert,
                [(off_ns, Seller(name="S"), SourceProvenance(source_type="official_api"), None)],
                product_title="P",
                variant_label="V",
                ref_now=now,
            )
            is None
        )
    finally:
        await _cleanup_all([uid_a, uid_b], fx)


# ---------------------------------------------------------------------------
# 4. Concurrent SKIP LOCKED Evaluation & Celery Worker Registration / Retry
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_concurrent_skip_locked_and_celery_retry_behavior(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid, _, _, _ = await _mk_user(client, "sl-u")
    fx = await _seed_catalog_fixture(num_variants=1)
    vid = fx["var_ids"][0]
    now = datetime.now(UTC)
    try:
        async with async_session_factory() as session:
            session.add(
                _mk_offer(
                    variant_id=vid,
                    seller_id=fx["seller_id"],
                    provenance_id=fx["prov_off_id"],
                    price="500.00",
                    shipping="0.00",
                    now=now,
                )
            )
            alert = PriceAlert(
                id=new_uuid7(),
                user_id=uid,
                variant_id=vid,
                item_condition="new",
                target_price_inr=Decimal("600.00"),
                cooldown_hours=24,
                channel_in_app=True,
                channel_email=False,
                is_active=True,
            )
            session.add(alert)
            await session.commit()

        async def _worker() -> dict[str, Any]:
            async with async_session_factory() as s:
                return await notif_service.evaluate_due_price_alerts_batch(s, batch_size=50, now=now)

        r1, r2 = await asyncio.gather(_worker(), _worker())
        assert r1["notifications_created"] + r2["notifications_created"] == 1
        assert r1["triggered"] + r2["triggered"] == 1

        async with async_session_factory() as session:
            ncnt = int(
                (
                    await session.execute(
                        select(func.count(Notification.id)).where(Notification.user_id == uid)
                    )
                ).scalar_one()
            )
            refreshed = await session.get(PriceAlert, alert.id)
            assert ncnt == 1
            assert refreshed is not None and refreshed.trigger_count == 1
    finally:
        await _cleanup_all([uid], fx)

    # Verify Celery Beat schedule & task registration
    assert "app.modules.notifications.tasks.evaluate_price_alerts" in celery_app.tasks
    beat_entry = celery_app.conf.beat_schedule["s12-evaluate-price-alerts-30m"]
    assert beat_entry["task"] == "app.modules.notifications.tasks.evaluate_price_alerts"
    assert beat_entry["schedule"] == 1800.0

    # Retry on transient SQLAlchemyError with 15s countdown
    def _boom_async(**_kw: Any) -> Any:
        raise OperationalError("SELECT 1", {}, Exception("transient db"))

    monkeypatch.setattr("app.modules.notifications.tasks._evaluate_price_alerts_async", _boom_async)
    captured: dict[str, Any] = {}

    def _fake_retry(*_args: Any, **kwargs: Any) -> None:
        captured.update(kwargs)
        raise Retry("retry")

    monkeypatch.setattr(evaluate_price_alerts, "retry", _fake_retry)
    with pytest.raises(Retry):
        evaluate_price_alerts.apply(kwargs={"batch_size": 10, "max_batches": 1}, throw=True)
    assert captured.get("countdown") == 15.0

    # SoftTimeLimitExceeded returns graceful status
    def _timeout_async(**_kw: Any) -> Any:
        raise SoftTimeLimitExceeded()

    monkeypatch.setattr(
        "app.modules.notifications.tasks._evaluate_price_alerts_async", _timeout_async
    )
    res_to = evaluate_price_alerts.apply(kwargs={"batch_size": 10, "max_batches": 1}, throw=True).get()
    assert res_to["status"] == "soft_timeout"


# ---------------------------------------------------------------------------
# 5. DPDP Right-to-Erasure Full 5-Table Verification (T4C-23)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dpdp_erasure_purges_all_5_personal_tables_preserves_shared_data(
    client: AsyncClient,
) -> None:
    uid, tok, pw, _ = await _mk_user(client, "dpdp-4ce")
    hdr = {"Authorization": f"Bearer {tok}"}
    fx = await _seed_catalog_fixture(num_variants=1)
    vid = fx["var_ids"][0]
    now = datetime.now(UTC)
    try:
        async with async_session_factory() as session:
            offer = _mk_offer(
                variant_id=vid,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="1200.00",
                shipping="50.00",
                now=now,
            )
            session.add(offer)
            session.add(
                PriceHistory(
                    id=new_uuid7(),
                    variant_id=vid,
                    seller_id=fx["seller_id"],
                    provenance_id=fx["prov_off_id"],
                    amount=Decimal("1200.00"),
                    shipping_charge=Decimal("50.00"),
                    item_condition="new",
                    availability="in_stock",
                    price_state="live",
                    freshness_tier="live_lt_15m",
                    product_url=offer.seller_url,
                    tax_status="included",
                    observed_at=now,
                )
            )
            session.add(
                StudentWatchlist(
                    id=new_uuid7(), user_id=uid, variant_id=vid, notes="private note"
                )
            )
            session.add(
                PriceAlert(
                    id=new_uuid7(),
                    user_id=uid,
                    variant_id=vid,
                    target_price_inr=Decimal("1000.00"),
                )
            )
            session.add(
                Notification(
                    id=new_uuid7(),
                    user_id=uid,
                    notif_type="price_drop_alert",
                    title="Private Alert",
                    body="Private Body",
                )
            )
            session.add(
                Budget(
                    id=new_uuid7(),
                    user_id=uid,
                    semester_number=3,
                    total_cap_inr=Decimal("15000.00"),
                    currency="INR",
                    category_allocations={},
                )
            )
            slist = ShoppingList(
                id=new_uuid7(),
                user_id=uid,
                title="My Private Kit",
                list_type="semester",
            )
            session.add(slist)
            await session.flush()
            session.add(
                ShoppingListItem(
                    id=new_uuid7(),
                    shopping_list_id=slist.id,
                    variant_id=vid,
                    quantity=1,
                    acquisition_mode="buy_new",
                )
            )
            await session.commit()

        r_del = await client.request(
            "DELETE",
            "/api/v1/profile",
            headers=hdr,
            json={"confirm_delete": True, "password": pw},
        )
        assert r_del.status_code in (200, 204), r_del.text

        async with async_session_factory() as session:
            for model in (StudentWatchlist, PriceAlert, Notification, Budget, ShoppingList):
                cnt = int(
                    (
                        await session.execute(
                            select(func.count(model.id)).where(model.user_id == uid)
                        )
                    ).scalar_one()
                )
                assert cnt == 0, f"{model.__tablename__} leaked {cnt} rows"

            # Shared catalog/offers/price_history MUST stay completely intact
            assert await session.get(Product, fx["prod_id"]) is not None
            assert await session.get(ProductVariant, vid) is not None
            assert (
                await session.execute(select(func.count(Offer.id)).where(Offer.variant_id == vid))
            ).scalar_one() == 1
            assert (
                await session.execute(
                    select(func.count(PriceHistory.id)).where(PriceHistory.variant_id == vid)
                )
            ).scalar_one() == 1

            # Audit event recorded counts only (no private note/body)
            ev = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "dpdp.pricing_personal_purged",
                        AuditLog.resource_id == str(uid),
                    )
                )
            ).scalar_one()
            assert ev.metadata_json == {
                "purged_watchlists": 1,
                "purged_price_alerts": 1,
                "purged_notifications": 1,
                "purged_budgets": 1,
                "purged_shopping_lists": 1,
            }
    finally:
        await _cleanup_all([uid], fx)


# ---------------------------------------------------------------------------
# 6. Targeted Remediation Regression Tests (CE-01 through CE-04)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_ce01_watchlist_fx_and_currency_validation(client: AsyncClient) -> None:
    now = datetime.now(UTC)

    def _wl_row(
        *,
        currency: str = "INR",
        price: str = "1000.00",
        native_currency: str | None = None,
        fx_rate: Decimal | None = None,
        fx_obs: datetime | None = None,
    ) -> Any:
        off = SimpleNamespace(
            id=new_uuid7(),
            variant_id=new_uuid7(),
            current_price=Decimal(price),
            shipping_charge=Decimal("0.00"),
            platform_fee=Decimal("0.00"),
            other_charges=Decimal("0.00"),
            currency=currency,
            native_currency=native_currency,
            fx_rate_to_inr=fx_rate,
            fx_observed_at=fx_obs,
            availability="in_stock",
            last_verified_at=now - timedelta(minutes=2),
            expires_at=now + timedelta(days=10),
            item_condition="new",
            tax_status="included",
            is_active=True,
            anomaly_flagged=False,
        )
        return (off, SimpleNamespace(name="Sel"), SimpleNamespace(source_type="official_api"), None)

    # Unit matrix
    r_inr = _wl_row()
    r_usd_fresh = _wl_row(
        native_currency="USD", fx_rate=Decimal("83.500000"), fx_obs=now - timedelta(hours=1)
    )
    r_usd_stale = _wl_row(
        native_currency="USD", fx_rate=Decimal("83.500000"), fx_obs=now - timedelta(hours=73)
    )
    r_usd_nofx = _wl_row(native_currency="USD", fx_rate=None, fx_obs=None)
    r_usd_zero = _wl_row(
        native_currency="USD", fx_rate=Decimal("0.000000"), fx_obs=now - timedelta(hours=1)
    )
    r_usd_neg = _wl_row(
        native_currency="USD", fx_rate=Decimal("-83.500000"), fx_obs=now - timedelta(hours=1)
    )
    r_usd_nan = _wl_row(
        native_currency="USD", fx_rate=Decimal("NaN"), fx_obs=now - timedelta(hours=1)
    )
    r_usd_future = _wl_row(
        native_currency="USD", fx_rate=Decimal("83.500000"), fx_obs=now + timedelta(minutes=10)
    )
    r_non_inr_curr = _wl_row(currency="USD", price="10.00")

    assert is_fx_fresh_for_offer(r_inr[0], now) is True
    assert is_fx_fresh_for_offer(r_usd_fresh[0], now) is True
    for bad in (r_usd_stale, r_usd_nofx, r_usd_zero, r_usd_neg, r_usd_nan, r_usd_future, r_non_inr_curr):
        assert is_fx_fresh_for_offer(bad[0], now) is False
        assert _select_best_watchlist_offer([bad], ref_now=now) is None

    assert _select_best_watchlist_offer([r_inr], ref_now=now) is not None
    assert _select_best_watchlist_offer([r_usd_fresh], ref_now=now) is not None

    # HTTP integration: under_target_only excludes stale-FX and non-INR offers
    uid, tok, _, _ = await _mk_user(client, "ce01-u")
    hdr = {"Authorization": f"Bearer {tok}"}
    fx = await _seed_catalog_fixture(num_variants=3)
    v_valid_usd, v_stale_usd, v_raw_usd = fx["var_ids"]
    try:
        async with async_session_factory() as session:
            o_valid = _mk_offer(
                variant_id=v_valid_usd,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="835.00",
                shipping="0.00",
                native_currency="USD",
                fx_rate_to_inr="83.500000",
                fx_age_hours=2,
                now=now,
            )
            o_stale = _mk_offer(
                variant_id=v_stale_usd,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="500.00",
                shipping="0.00",
                native_currency="USD",
                fx_rate_to_inr="83.500000",
                fx_age_hours=73,
                now=now,
            )
            o_raw_usd = _mk_offer(
                variant_id=v_raw_usd,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="10.00",
                shipping="0.00",
                now=now,
            )
            o_raw_usd.currency = "USD"
            session.add_all([o_valid, o_stale, o_raw_usd])
            await session.commit()

        for vid in (v_valid_usd, v_stale_usd, v_raw_usd):
            r = await client.post(
                "/api/v1/watchlist",
                headers=hdr,
                json={"variant_id": str(vid), "target_budget_inr": "1000.00"},
            )
            assert r.status_code == 201, r.text

        r_all = await client.get("/api/v1/watchlist", headers=hdr)
        by_vid = {item["variant_id"]: item for item in r_all.json()["data"]}
        assert by_vid[str(v_valid_usd)]["comparable_total_inr"] == "835.00"
        assert by_vid[str(v_valid_usd)]["target_delta_inr"] == "-165.00"
        assert by_vid[str(v_stale_usd)]["comparable_total_inr"] is None
        assert by_vid[str(v_stale_usd)]["target_delta_inr"] is None
        assert by_vid[str(v_raw_usd)]["comparable_total_inr"] is None
        assert by_vid[str(v_raw_usd)]["target_delta_inr"] is None

        r_under = await client.get(
            "/api/v1/watchlist", headers=hdr, params={"under_target_only": "true"}
        )
        assert [i["variant_id"] for i in r_under.json()["data"]] == [str(v_valid_usd)]
    finally:
        await _cleanup_all([uid], fx)


@pytest.mark.asyncio
async def test_ce02_strict_lower_price_novelty_across_sellers(client: AsyncClient) -> None:
    now = datetime.now(UTC)
    vid = new_uuid7()
    off1_id, off2_id = new_uuid7(), new_uuid7()

    def _row(oid: uuid.UUID, price: str, seller: str, *, minutes_ago: int = 2) -> Any:
        return (
            SimpleNamespace(
                id=oid,
                variant_id=vid,
                current_price=Decimal(price),
                shipping_charge=Decimal("0.00"),
                platform_fee=Decimal("0.00"),
                other_charges=Decimal("0.00"),
                currency="INR",
                native_currency=None,
                fx_rate_to_inr=None,
                fx_observed_at=None,
                availability="in_stock",
                last_verified_at=now - timedelta(minutes=minutes_ago),
                expires_at=now + timedelta(days=10),
                item_condition="new",
                tax_status="included",
                is_active=True,
                anomaly_flagged=False,
            ),
            SimpleNamespace(name=seller),
            SimpleNamespace(source_type="official_api"),
            None,
        )

    # First trigger on target_price alert
    alert = PriceAlert(
        id=new_uuid7(),
        user_id=new_uuid7(),
        variant_id=vid,
        item_condition="new",
        target_price_inr=Decimal("1000.00"),
        cooldown_hours=6,
        is_active=True,
    )
    d1 = evaluate_alert_against_offers(
        alert, [_row(off1_id, "800.00", "SellerA")], product_title="Calc", variant_label="V", ref_now=now
    )
    assert d1 is not None and d1.candidate.eval_price_inr == Decimal("800.00")

    # Simulate persisted trigger state after cooldown elapsed
    alert.last_triggered_at = now - timedelta(hours=7)
    alert.last_triggered_price_inr = Decimal("800.00")
    alert.last_triggered_offer_id = off1_id

    # Different seller, HIGHER price (950 > 800) -> suppressed!
    assert (
        evaluate_alert_against_offers(
            alert,
            [_row(off2_id, "950.00", "SellerB")],
            product_title="Calc",
            variant_label="V",
            ref_now=now,
        )
        is None
    )
    # Different seller, IDENTICAL price (800 == 800) -> suppressed!
    assert (
        evaluate_alert_against_offers(
            alert,
            [_row(off2_id, "800.00", "SellerB")],
            product_title="Calc",
            variant_label="V",
            ref_now=now,
        )
        is None
    )
    # Different seller, LOWER price (750 < 800) -> fires!
    d_lower_alt = evaluate_alert_against_offers(
        alert,
        [_row(off2_id, "750.00", "SellerB")],
        product_title="Calc",
        variant_label="V",
        ref_now=now,
    )
    assert d_lower_alt is not None and d_lower_alt.candidate.eval_price_inr == Decimal("750.00")

    # Same seller, LOWER price (700 < 750) after cooldown -> fires!
    alert.last_triggered_price_inr = Decimal("750.00")
    alert.last_triggered_offer_id = off2_id
    d_lower_same = evaluate_alert_against_offers(
        alert,
        [_row(off2_id, "700.00", "SellerB")],
        product_title="Calc",
        variant_label="V",
        ref_now=now,
    )
    assert d_lower_same is not None and d_lower_same.candidate.eval_price_inr == Decimal("700.00")

    # Cooldown NOT elapsed suppresses even lower price
    alert.last_triggered_at = now - timedelta(hours=2)
    assert (
        evaluate_alert_against_offers(
            alert,
            [_row(off2_id, "600.00", "SellerB")],
            product_title="Calc",
            variant_label="V",
            ref_now=now,
        )
        is None
    )

    # Identical strict rule for drop_pct_threshold alerts
    drop_alert = PriceAlert(
        id=new_uuid7(),
        user_id=new_uuid7(),
        variant_id=vid,
        item_condition="new",
        drop_pct_threshold=Decimal("10.00"),
        baseline_price_inr=Decimal("1000.00"),
        cooldown_hours=6,
        last_triggered_at=now - timedelta(hours=7),
        last_triggered_price_inr=Decimal("850.00"),
        last_triggered_offer_id=off1_id,
        is_active=True,
    )
    assert (
        evaluate_alert_against_offers(
            drop_alert,
            [_row(off2_id, "880.00", "SellerB")],
            product_title="Calc",
            variant_label="V",
            ref_now=now,
        )
        is None
    )
    assert (
        evaluate_alert_against_offers(
            drop_alert,
            [_row(off2_id, "850.00", "SellerB")],
            product_title="Calc",
            variant_label="V",
            ref_now=now,
        )
        is None
    )
    d_drop_lower = evaluate_alert_against_offers(
        drop_alert,
        [_row(off2_id, "840.00", "SellerB")],
        product_title="Calc",
        variant_label="V",
        ref_now=now,
    )
    assert d_drop_lower is not None and d_drop_lower.candidate.eval_price_inr == Decimal("840.00")

    # End-to-end repeated Celery evaluation & concurrent workers produce strictly 1 notification
    uid, _, _, _ = await _mk_user(client, "ce02-e2e")
    fx = await _seed_catalog_fixture(num_variants=1)
    v_db = fx["var_ids"][0]
    try:
        async with async_session_factory() as session:
            o1 = _mk_offer(
                variant_id=v_db,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="800.00",
                shipping="0.00",
                now=now,
            )
            o2 = _mk_offer(
                variant_id=v_db,
                seller_id=fx["seller_id"],
                provenance_id=fx["prov_off_id"],
                price="900.00",
                shipping="0.00",
                now=now,
            )
            al = PriceAlert(
                id=new_uuid7(),
                user_id=uid,
                variant_id=v_db,
                item_condition="new",
                target_price_inr=Decimal("1000.00"),
                cooldown_hours=6,
                channel_in_app=True,
                channel_email=False,
                is_active=True,
            )
            session.add_all([o1, o2, al])
            await session.commit()

        async def _run_batch() -> dict[str, Any]:
            async with async_session_factory() as s:
                return await notif_service.evaluate_due_price_alerts_batch(s, batch_size=50, now=now)

        w1, w2 = await asyncio.gather(_run_batch(), _run_batch())
        assert w1["notifications_created"] + w2["notifications_created"] == 1

        # Remove o1 so only higher-priced alternate offer o2 remains after cooldown
        async with async_session_factory() as session:
            await session.execute(delete(Offer).where(Offer.id == o1.id))
            await session.commit()
        r_after = await notif_service.evaluate_all_due_price_alerts(now=now + timedelta(hours=7))
        assert r_after["triggered"] == 0
    finally:
        await get_redis().delete(notif_service.PRICE_ALERT_SWEEP_CURSOR_KEY)
        notif_service.reset_sweep_cursor_fallback()
        await _cleanup_all([uid], fx)


@pytest.mark.asyncio
async def test_ce03_total_alert_cap_100_and_paginated_filtered_listing(
    client: AsyncClient,
) -> None:
    uid_a, tok_a, _, _ = await _mk_user(client, "ce03-a")
    uid_b, tok_b, _, _ = await _mk_user(client, "ce03-b")
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}
    fx = await _seed_catalog_fixture(num_variants=2)
    v1, v2 = fx["var_ids"]
    try:
        # Pre-seed 24 active + 75 inactive = 99 total alerts for User A
        inact_ids: list[uuid.UUID] = []
        async with async_session_factory() as session:
            rows: list[PriceAlert] = []
            for idx in range(MAX_ACTIVE_ALERTS_PER_USER - 1):
                rows.append(
                    PriceAlert(
                        id=new_uuid7(),
                        user_id=uid_a,
                        variant_id=v1 if idx % 2 == 0 else v2,
                        target_price_inr=Decimal("1000.00"),
                        is_active=True,
                    )
                )
            for _ in range(MAX_TOTAL_ALERTS_PER_USER - MAX_ACTIVE_ALERTS_PER_USER):
                aid = new_uuid7()
                inact_ids.append(aid)
                rows.append(
                    PriceAlert(
                        id=aid,
                        user_id=uid_a,
                        variant_id=v1,
                        target_price_inr=Decimal("900.00"),
                        is_active=False,
                    )
                )
            session.add_all(rows)
            await session.commit()

        # Concurrent reactivation at active boundary 24 -> strictly 1 succeeds, active == 25!
        async def _reactivate(aid: uuid.UUID) -> int:
            r = await client.patch(
                f"/api/v1/price-alerts/{aid}", headers=hdr_a, json={"is_active": True}
            )
            return r.status_code

        re_statuses = await asyncio.gather(*[_reactivate(aid) for aid in inact_ids[:4]])
        assert sorted(re_statuses) == [200, 409, 409, 409]

        # Concurrent inactive creation at total boundary 99 -> strictly 1 succeeds, total == 100!
        async def _create_inactive() -> int:
            r = await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={
                    "variant_id": str(v2),
                    "target_price_inr": "800.00",
                    "is_active": False,
                },
            )
            return r.status_code

        cr_statuses = await asyncio.gather(*[_create_inactive() for _ in range(4)])
        assert sorted(cr_statuses) == [201, 409, 409, 409]

        # Further active or inactive creation at 100 total -> 409
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={"variant_id": str(v1), "target_price_inr": "700.00", "is_active": False},
            )
        ).status_code == 409
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr_a,
                json={"variant_id": str(v1), "target_price_inr": "700.00", "is_active": True},
            )
        ).status_code == 409

        # Pagination boundaries & filters
        assert (
            await client.get("/api/v1/price-alerts", headers=hdr_a, params={"page_size": 51})
        ).status_code == 422
        assert (
            await client.get("/api/v1/price-alerts", headers=hdr_a, params={"page": 0})
        ).status_code == 422

        r_p1 = await client.get(
            "/api/v1/price-alerts", headers=hdr_a, params={"page": 1, "page_size": 30}
        )
        assert r_p1.status_code == 200
        assert len(r_p1.json()["data"]) == 30
        assert r_p1.json()["meta"]["total"] == 100
        assert r_p1.json()["meta"]["total_pages"] == 4

        r_p4 = await client.get(
            "/api/v1/price-alerts", headers=hdr_a, params={"page": 4, "page_size": 30}
        )
        assert len(r_p4.json()["data"]) == 10

        r_active = await client.get(
            "/api/v1/price-alerts", headers=hdr_a, params={"is_active": "true", "page_size": 50}
        )
        assert r_active.json()["meta"]["total"] == MAX_ACTIVE_ALERTS_PER_USER
        assert len(r_active.json()["data"]) == MAX_ACTIVE_ALERTS_PER_USER

        r_v2 = await client.get(
            "/api/v1/price-alerts", headers=hdr_a, params={"variant_id": str(v2), "page_size": 50}
        )
        assert r_v2.json()["meta"]["total"] == 13  # 12 active even-odd + 1 newly created inactive
        assert all(i["variant_id"] == str(v2) for i in r_v2.json()["data"])

        # IDOR: User B sees 0 alerts and total == 0
        r_b = await client.get("/api/v1/price-alerts", headers=hdr_b)
        assert r_b.status_code == 200 and r_b.json()["data"] == []
        assert r_b.json()["meta"]["total"] == 0
    finally:
        await _cleanup_all([uid_a, uid_b], fx)


@pytest.mark.asyncio
async def test_ce04_resumable_sweep_cursor_and_failure_isolation(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid, _, _, _ = await _mk_user(client, "ce04-u")
    fx = await _seed_catalog_fixture(num_variants=2)
    v_trigger, v_idle = fx["var_ids"]
    now = datetime.now(UTC)
    redis = get_redis()
    await redis.delete(notif_service.PRICE_ALERT_SWEEP_CURSOR_KEY)
    notif_service.reset_sweep_cursor_fallback()
    try:
        async with async_session_factory() as session:
            session.add(
                _mk_offer(
                    variant_id=v_trigger,
                    seller_id=fx["seller_id"],
                    provenance_id=fx["prov_off_id"],
                    price="500.00",
                    shipping="0.00",
                    now=now,
                )
            )
            # 1. >10,000 due alerts: 10,004 idle + 1 trailing triggering alert (#10,005)!
            #    Wait: UUIDv7 embeds monotonic timestamps, so we insert idle rows first and trigger row last.
            idle_rows = [
                {
                    "id": new_uuid7(),
                    "user_id": uid,
                    "variant_id": v_idle,
                    "target_price_inr": Decimal("100.00"),
                    "item_condition": "new",
                    "cooldown_hours": 24,
                    "channel_in_app": True,
                    "channel_email": False,
                    "trigger_count": 0,
                    "is_active": True,
                    "created_at": now,
                    "updated_at": now,
                }
                for _ in range(10004)
            ]
            await session.execute(insert(PriceAlert), idle_rows)
            tail_alert = PriceAlert(
                id=new_uuid7(),
                user_id=uid,
                variant_id=v_trigger,
                target_price_inr=Decimal("600.00"),
                item_condition="new",
                cooldown_hours=24,
                channel_in_app=True,
                channel_email=False,
                is_active=True,
            )
            session.add(tail_alert)
            await session.commit()

        # Tick 1: default 50 * 200 = 10,000 cap reached, cursor saved in Redis, tail alert NOT yet reached
        t1 = await notif_service.evaluate_all_due_price_alerts(batch_size=200, max_batches=50, now=now)
        assert t1["status"] == "batch_cap_reached"
        assert t1["scanned"] == 10000
        assert t1["triggered"] == 0
        assert t1["next_cursor"] is not None
        assert await redis.get(notif_service.PRICE_ALERT_SWEEP_CURSOR_KEY) == t1["next_cursor"]

        # Tick 2: resumes past #10,000, scans final 5 alerts, fires tail_alert (#10,005), clears cursor!
        t2 = await notif_service.evaluate_all_due_price_alerts(batch_size=200, max_batches=50, now=now)
        assert t2["status"] == "completed"
        assert t2["scanned"] == 5
        assert t2["triggered"] == 1
        assert t2["notifications_created"] == 1
        assert t2["next_cursor"] is None
        assert await redis.get(notif_service.PRICE_ALERT_SWEEP_CURSOR_KEY) is None

        # Trim back to 5 alerts for wrap-around, deleted-cursor, Redis-outage, and error-isolation checks
        async with async_session_factory() as session:
            await session.execute(delete(PriceAlert).where(PriceAlert.user_id == uid))
            await session.execute(delete(Notification).where(Notification.user_id == uid))
            small_alerts = [
                PriceAlert(
                    id=new_uuid7(),
                    user_id=uid,
                    variant_id=v_trigger,
                    target_price_inr=Decimal("600.00"),
                    cooldown_hours=24,
                    is_active=True,
                )
                for _ in range(2)
            ]
            # 3 idle + 2 triggering at the tail (with deleted-cursor target test)
            idle_small = [
                PriceAlert(
                    id=new_uuid7(),
                    user_id=uid,
                    variant_id=v_idle,
                    target_price_inr=Decimal("100.00"),
                    cooldown_hours=24,
                    is_active=True,
                )
                for _ in range(3)
            ]
            session.add_all(idle_small + small_alerts)
            await session.commit()

        # Deleted cursor target beyond the end -> wraps around cleanly to start and completes
        high_deleted_cursor = uuid.UUID("ffffffff-ffff-7fff-bfff-ffffffffffff")
        await redis.set(notif_service.PRICE_ALERT_SWEEP_CURSOR_KEY, str(high_deleted_cursor))
        tw = await notif_service.evaluate_all_due_price_alerts(batch_size=10, max_batches=2, now=now)
        assert tw["status"] == "completed"
        assert tw["wrapped"] is True
        assert tw["scanned"] == 5
        assert tw["triggered"] == 2
        assert await redis.get(notif_service.PRICE_ALERT_SWEEP_CURSOR_KEY) is None

        # Redis outage fallback continues advancing across ticks cleanly without crashing
        class _DownRedis:
            async def get(self, *_a: Any, **_kw: Any) -> Any:
                raise RedisConnectionError("redis down")

            async def set(self, *_a: Any, **_kw: Any) -> Any:
                raise RedisConnectionError("redis down")

            async def delete(self, *_a: Any, **_kw: Any) -> Any:
                raise RedisConnectionError("redis down")

        async with async_session_factory() as session:
            await session.execute(delete(Notification).where(Notification.user_id == uid))
            await session.execute(delete(PriceAlert).where(PriceAlert.user_id == uid))
            a_err = PriceAlert(
                id=new_uuid7(),
                user_id=uid,
                variant_id=v_trigger,
                target_price_inr=Decimal("600.00"),
                cooldown_hours=24,
                is_active=True,
            )
            a_good = PriceAlert(
                id=new_uuid7(),
                user_id=uid,
                variant_id=v_trigger,
                target_price_inr=Decimal("600.00"),
                cooldown_hours=24,
                is_active=True,
            )
            session.add_all([a_err, a_good])
            await session.commit()

        notif_service.reset_sweep_cursor_fallback()
        with monkeypatch.context() as mp:
            mp.setattr(notif_service, "get_redis", lambda: _DownRedis())
            r_ro = await notif_service.evaluate_all_due_price_alerts(
                batch_size=1, max_batches=1, now=now
            )
            assert r_ro["status"] == "batch_cap_reached" and r_ro["scanned"] == 1
            r_ro2 = await notif_service.evaluate_all_due_price_alerts(
                batch_size=1, max_batches=1, now=now
            )
            assert r_ro2["status"] == "batch_cap_reached" and r_ro2["scanned"] == 1

        # Reset alerts & test isolated per-alert RuntimeError does NOT block sibling alert
        async with async_session_factory() as session:
            await session.execute(delete(Notification).where(Notification.user_id == uid))
            for aid in (a_err.id, a_good.id):
                row = await session.get(PriceAlert, aid)
                assert row is not None
                row.last_triggered_at = None
                row.last_triggered_price_inr = None
                row.last_triggered_offer_id = None
                row.trigger_count = 0
            await session.commit()

        real_eval = notif_service.evaluate_alert_against_offers

        def _flaky_eval(alert: PriceAlert, *args: Any, **kwargs: Any) -> Any:
            if alert.id == a_err.id:
                raise RuntimeError("isolated bug on one alert")
            return real_eval(alert, *args, **kwargs)

        with monkeypatch.context() as mp:
            mp.setattr(notif_service, "evaluate_alert_against_offers", _flaky_eval)
            async with async_session_factory() as session:
                iso_res = await notif_service.evaluate_due_price_alerts_batch(
                    session, batch_size=10, now=now
                )
        assert iso_res["scanned"] == 2
        assert iso_res["failed"] == 1
        assert iso_res["triggered"] == 1
        assert iso_res["notifications_created"] == 1

        # Genuine DB-wide OperationalError propagates out (never silently swallowed)
        def _db_down(*_args: Any, **_kwargs: Any) -> Any:
            raise OperationalError("SELECT 1", {}, Exception("db down"))

        with monkeypatch.context() as mp:
            mp.setattr(notif_service, "evaluate_alert_against_offers", _db_down)
            async with async_session_factory() as session:
                with pytest.raises(OperationalError):
                    await notif_service.evaluate_due_price_alerts_batch(
                        session, batch_size=10, now=now
                    )
    finally:
        await redis.delete(notif_service.PRICE_ALERT_SWEEP_CURSOR_KEY)
        notif_service.reset_sweep_cursor_fallback()
        await _cleanup_all([uid], fx)
