"""Phase 4C-C test suite: immutable append-only price history, dedup, lineage, and trends.

Covers all Phase 4C-C test areas using real PostgreSQL constraints, concurrent transactions,
and FastAPI HTTP endpoints.
"""

from __future__ import annotations

import asyncio
import contextlib
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from app.core import rate_limit
from app.core.config import settings
from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.redis import close_redis, get_redis
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import Product, ProductCategory, ProductVariant, SellerProductMapping
from app.modules.pricing.fx import MAX_INR_AMOUNT
from app.modules.pricing.history import (
    HISTORY_NORMALIZATION_VERSION,
    PriceHistoryConflictError,
    PriceHistoryCycleError,
    PriceHistoryNotFoundError,
    PriceHistoryValidationError,
    PriceObservationInput,
    append_history_correction,
    append_history_retraction,
    compute_observation_dedup_hash,
    compute_price_history_analytics,
    record_price_observation,
    validate_lineage_chain,
)
from app.modules.pricing.models import (
    FxRateSnapshot,
    Offer,
    OfferConfirmation,
    OfferConflictLog,
    PriceHistory,
    ProviderConfig,
    Seller,
)
from app.modules.pricing.normalizer import NormalizedOfferInput, normalize_and_upsert_offer
from app.modules.specifications.models import SourceProvenance


@pytest.fixture(autouse=True)
async def _test_env(monkeypatch: pytest.MonkeyPatch) -> AsyncGenerator[None, None]:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    yield
    await close_redis()


async def _mk_user(
    client: AsyncClient,
    prefix: str,
    *,
    role: str = "student",
    verification_status: str = "unverified",
) -> tuple[uuid.UUID, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": pw, "full_name": prefix, "dpdp_consent": True},
    )
    assert reg.status_code in (200, 201), reg.text
    async with async_session_factory() as session:
        await session.execute(
            text("UPDATE users SET role = :r, verification_status = :vs WHERE email = :e"),
            {"r": role, "vs": verification_status, "e": email},
        )
        uid = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
        await session.commit()
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200, login.text
    return uid, str(login.json()["data"]["access_token"])


async def _create_base_fixture(
    *,
    seller_name: str = "Test Seller 4CC",
    source_type: str = "official_api",
    product_active: bool = True,
    deleted_at: datetime | None = None,
) -> dict[str, uuid.UUID]:
    tag = uuid.uuid4().hex[:8]
    cat_id, prod_id, var_id = new_uuid7(), new_uuid7(), new_uuid7()
    seller_id, prov_id, map_id = new_uuid7(), new_uuid7(), new_uuid7()
    async with async_session_factory() as session:
        prov_cfg_id = (
            await session.execute(select(ProviderConfig.id).limit(1))
        ).scalar_one()
        session.add(ProductCategory(id=cat_id, slug=f"t4cc-cat-{tag}", name=f"Test4CC {tag}"))
        await session.flush()
        session.add(
            Product(
                id=prod_id,
                category_id=cat_id,
                slug=f"t4cc-prod-{tag}",
                title=f"Test4CC Product {tag}",
                is_demo_seed=True,
                is_active=product_active,
                deleted_at=deleted_at,
            )
        )
        await session.flush()
        session.add(
            ProductVariant(
                id=var_id,
                product_id=prod_id,
                sku_fingerprint=f"t4cc-fp-{var_id.hex}",
                variant_label="Standard",
                is_demo_seed=True,
            )
        )
        session.add(
            Seller(
                id=seller_id,
                name=f"{seller_name} {tag}",
                seller_type="retailer",
                domain=f"{tag}.example.com",
            )
        )
        session.add(
            SourceProvenance(
                id=prov_id,
                source_type=source_type,
                provider_name="test_4cc_provider",
                external_ref=f"ref-{tag}",
                source_url=f"https://{tag}.example.com/item",
                fetched_at=datetime.now(UTC),
                normalization_version=HISTORY_NORMALIZATION_VERSION,
            )
        )
        await session.flush()
        session.add(
            SellerProductMapping(
                id=map_id,
                provider_config_id=prov_cfg_id,
                seller_id=seller_id,
                external_item_id=f"ext-{tag}",
                raw_title=f"Exact ext-{tag}",
                match_status="exact_match",
                candidate_variant_id=var_id,
                canonical_variant_id=var_id,
                raw_payload_hash=uuid.uuid4().hex + uuid.uuid4().hex,
            )
        )
        await session.commit()
    return {
        "cat_id": cat_id,
        "prod_id": prod_id,
        "var_id": var_id,
        "seller_id": seller_id,
        "prov_id": prov_id,
        "map_id": map_id,
        "provider_config_id": prov_cfg_id,
    }


async def _add_provenance(source_type: str = "official_api") -> uuid.UUID:
    prov_id = new_uuid7()
    async with async_session_factory() as session:
        session.add(
            SourceProvenance(
                id=prov_id,
                source_type=source_type,
                provider_name="test_4cc_prov_extra",
                external_ref=uuid.uuid4().hex[:12],
                source_url="https://example.com/extra",
                fetched_at=datetime.now(UTC),
                normalization_version=HISTORY_NORMALIZATION_VERSION,
            )
        )
        await session.commit()
    return prov_id


async def _add_seller(name: str = "Extra Seller") -> uuid.UUID:
    sid = new_uuid7()
    tag = uuid.uuid4().hex[:8]
    async with async_session_factory() as session:
        session.add(
            Seller(
                id=sid,
                name=f"{name} {tag}",
                seller_type="retailer",
                domain=f"{tag}.example.org",
            )
        )
        await session.commit()
    return sid


async def _cleanup_fixture(
    fx: dict[str, uuid.UUID],
    *,
    extra_seller_ids: list[uuid.UUID] | None = None,
    extra_prov_ids: list[uuid.UUID] | None = None,
    fx_snapshot_ids: list[uuid.UUID] | None = None,
    user_ids: list[uuid.UUID] | None = None,
) -> None:
    var_id = fx["var_id"]
    with contextlib.suppress(Exception):
        redis = get_redis()
        rkeys = [str(k) async for k in redis.scan_iter(match=f"cache:compare:{var_id}*")]
        if rkeys:
            await redis.delete(*rkeys)
    async with async_session_factory() as session:
        hist_provs = set(
            (
                await session.execute(
                    select(PriceHistory.provenance_id).where(PriceHistory.variant_id == var_id)
                )
            )
            .scalars()
            .all()
        )
        offer_rows = (
            await session.execute(
                select(Offer.id, Offer.provenance_id, Offer.seller_id).where(Offer.variant_id == var_id)
            )
        ).all()
        offer_ids = [r[0] for r in offer_rows]
        offer_provs = {r[1] for r in offer_rows}
        offer_sellers = {r[2] for r in offer_rows}

        conflict_provs = (
            await session.execute(
                select(
                    OfferConflictLog.source_a_provenance_id,
                    OfferConflictLog.source_b_provenance_id,
                ).where(OfferConflictLog.variant_id == var_id)
            )
        ).all()
        c_prov_set: set[uuid.UUID] = set()
        for a, b in conflict_provs:
            if a is not None:
                c_prov_set.add(a)
            if b is not None:
                c_prov_set.add(b)

        if offer_ids:
            conf_provs = set(
                (
                    await session.execute(
                        select(OfferConfirmation.provenance_id).where(
                            OfferConfirmation.offer_id.in_(offer_ids)
                        )
                    )
                )
                .scalars()
                .all()
            )
            c_prov_set.update(conf_provs)
            await session.execute(
                delete(OfferConfirmation).where(OfferConfirmation.offer_id.in_(offer_ids))
            )

        # Delete lineage leaves iteratively to respect ON DELETE RESTRICT on supersedes_history_id.
        while True:
            res = await session.execute(
                text(
                    "DELETE FROM price_history WHERE variant_id = :vid AND id NOT IN ("
                    "SELECT supersedes_history_id FROM price_history "
                    "WHERE variant_id = :vid AND supersedes_history_id IS NOT NULL)"
                ),
                {"vid": var_id},
            )
            if not getattr(res, "rowcount", 0):
                break

        await session.execute(delete(OfferConflictLog).where(OfferConflictLog.variant_id == var_id))
        await session.execute(delete(Offer).where(Offer.variant_id == var_id))
        await session.execute(
            delete(SellerProductMapping).where(SellerProductMapping.canonical_variant_id == var_id)
        )
        all_provs = hist_provs | offer_provs | c_prov_set | {fx["prov_id"]} | set(extra_prov_ids or [])
        if all_provs:
            await session.execute(delete(SourceProvenance).where(SourceProvenance.id.in_(all_provs)))
        all_sellers = offer_sellers | {fx["seller_id"]} | set(extra_seller_ids or [])
        if all_sellers:
            await session.execute(delete(Seller).where(Seller.id.in_(all_sellers)))
        if fx_snapshot_ids:
            await session.execute(delete(FxRateSnapshot).where(FxRateSnapshot.id.in_(fx_snapshot_ids)))
        await session.execute(delete(ProductVariant).where(ProductVariant.id == var_id))
        await session.execute(delete(Product).where(Product.id == fx["prod_id"]))
        await session.execute(delete(ProductCategory).where(ProductCategory.id == fx["cat_id"]))
        if user_ids:
            await session.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(user_ids)))
            await session.execute(delete(User).where(User.id.in_(user_ids)))
        await session.commit()


def _make_obs(
    fx: dict[str, uuid.UUID],
    *,
    amount: Decimal = Decimal("1000.00"),
    observed_at: datetime,
    shipping_charge: Decimal | None = Decimal("50.00"),
    other_charges: Decimal = Decimal("0.00"),
    mrp: Decimal | None = Decimal("1200.00"),
    tax_status: str = "included",
    availability: str = "in_stock",
    item_condition: str = "new",
    price_state: str = "live",
    freshness_tier: str = "live_lt_15m",
    provenance_id: uuid.UUID | None = None,
    seller_id: uuid.UUID | None = None,
    native_amount: Decimal | None = None,
    native_currency: str | None = None,
    fx_rate_to_inr: Decimal | None = None,
    fx_observed_at: datetime | None = None,
    is_anomaly_flagged: bool = False,
    is_expired: bool = False,
) -> PriceObservationInput:
    return PriceObservationInput(
        variant_id=fx["var_id"],
        seller_id=seller_id or fx["seller_id"],
        provenance_id=provenance_id or fx["prov_id"],
        amount=amount,
        shipping_charge=shipping_charge,
        other_charges=other_charges,
        mrp=mrp,
        tax_status=tax_status,
        availability=availability,
        item_condition=item_condition,
        price_state=price_state,
        freshness_tier=freshness_tier,
        product_url="https://store.example.com/item",
        observed_at=observed_at,
        native_amount=native_amount,
        native_currency=native_currency,
        fx_rate_to_inr=fx_rate_to_inr,
        fx_observed_at=fx_observed_at,
        is_anomaly_flagged=is_anomaly_flagged,
        is_expired=is_expired,
    )


# ---------------------------------------------------------------------------
# 1 & 2. First Observation, Field Changes, 6h Heartbeat, Cached Read No-Op
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_first_observation_and_offer_upsert_hook(client: AsyncClient) -> None:
    fx = await _create_base_fixture()
    t0 = datetime.now(UTC) - timedelta(hours=2)
    try:
        async with async_session_factory() as session:
            up = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=fx["seller_id"],
                    provenance_id=fx["prov_id"],
                    provider_config_id=fx["provider_config_id"],
                    mapping_id=fx["map_id"],
                    source_type="official_api",
                    seller_url="https://store.example.com/p1",
                    current_price=Decimal("2499.00"),
                    mrp=Decimal("2999.00"),
                    shipping_charge=Decimal("99.00"),
                    tax_status="included",
                    item_condition="new",
                    availability="in_stock",
                    observed_at=t0,
                ),
                now=t0,
            )
            await session.commit()
            assert up.created is True
            assert up.history_recorded is True
            assert up.history_id is not None

        # Cached reads MUST write zero price_history rows.
        for _ in range(3):
            r = await client.get(f"/api/v1/variants/{fx['var_id']}/offers")
            assert r.status_code == 200
            rc = await client.get(f"/api/v1/variants/{fx['var_id']}/compare")
            assert rc.status_code == 200

        async with async_session_factory() as session:
            cnt = int(
                (
                    await session.execute(
                        select(func.count(PriceHistory.id)).where(PriceHistory.variant_id == fx["var_id"])
                    )
                ).scalar_one()
            )
            assert cnt == 1
    finally:
        await _cleanup_fixture(fx)


@pytest.mark.asyncio
async def test_field_change_and_six_hour_heartbeat_rules() -> None:
    fx = await _create_base_fixture()
    base = datetime.now(UTC) - timedelta(days=2)
    try:
        async with async_session_factory() as session:
            r1 = await record_price_observation(
                session, _make_obs(fx, amount=Decimal("1000.00"), observed_at=base)
            )
            assert r1.recorded is True and r1.reason == "first_observation"

            # Unchanged within <6h (5h59m) -> skipped
            r_skip = await record_price_observation(
                session,
                _make_obs(fx, amount=Decimal("1000.00"), observed_at=base + timedelta(hours=5, minutes=59)),
            )
            assert r_skip.recorded is False and r_skip.reason == "unchanged_within_heartbeat"

            # Exact 6h heartbeat -> recorded
            t_hb = base + timedelta(hours=6)
            r_hb = await record_price_observation(
                session, _make_obs(fx, amount=Decimal("1000.00"), observed_at=t_hb)
            )
            assert r_hb.recorded is True and r_hb.reason == "heartbeat_6h"

            # Price change within 10m -> recorded
            r_price = await record_price_observation(
                session, _make_obs(fx, amount=Decimal("950.00"), observed_at=t_hb + timedelta(minutes=10))
            )
            assert r_price.recorded is True and r_price.reason == "field_changed"

            # Shipping change -> recorded
            r_ship = await record_price_observation(
                session,
                _make_obs(
                    fx,
                    amount=Decimal("950.00"),
                    shipping_charge=None,
                    observed_at=t_hb + timedelta(minutes=20),
                ),
            )
            assert r_ship.recorded is True and r_ship.reason == "field_changed"

            # Tax status change -> recorded
            r_tax = await record_price_observation(
                session,
                _make_obs(
                    fx,
                    amount=Decimal("950.00"),
                    shipping_charge=None,
                    tax_status="excluded",
                    observed_at=t_hb + timedelta(minutes=30),
                ),
            )
            assert r_tax.recorded is True and r_tax.reason == "field_changed"

            # Availability change -> recorded
            r_avail = await record_price_observation(
                session,
                _make_obs(
                    fx,
                    amount=Decimal("950.00"),
                    shipping_charge=None,
                    tax_status="excluded",
                    availability="limited_stock",
                    observed_at=t_hb + timedelta(minutes=40),
                ),
            )
            assert r_avail.recorded is True and r_avail.reason == "field_changed"
            await session.commit()

            total = int(
                (
                    await session.execute(
                        select(func.count(PriceHistory.id)).where(PriceHistory.variant_id == fx["var_id"])
                    )
                ).scalar_one()
            )
            assert total == 6
    finally:
        await _cleanup_fixture(fx)


# ---------------------------------------------------------------------------
# 3, 4 & 5. Dedup Hash, Concurrent Duplicate Ingestion & Retry Idempotency
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_dedup_hash_uniqueness_and_retry_idempotency() -> None:
    fx = await _create_base_fixture()
    t0 = datetime(2026, 12, 20, 10, 15, 10, tzinfo=UTC)
    t0_same_min = datetime(2026, 12, 20, 10, 15, 50, tzinfo=UTC)
    try:
        h1 = compute_observation_dedup_hash(
            variant_id=fx["var_id"],
            seller_id=fx["seller_id"],
            provenance_id=fx["prov_id"],
            amount=Decimal("500.004"),
            shipping_charge=None,
            availability="in_stock",
            item_condition="new",
            tax_status="included",
            observed_at=t0,
        )
        h2 = compute_observation_dedup_hash(
            variant_id=fx["var_id"],
            seller_id=fx["seller_id"],
            provenance_id=fx["prov_id"],
            amount=Decimal("500.00"),
            shipping_charge=None,
            availability="in_stock",
            item_condition="new",
            tax_status="included",
            observed_at=t0_same_min,
        )
        assert h1 == h2

        async with async_session_factory() as session:
            # First insert succeeds
            ins1 = (
                await session.execute(
                    pg_insert(PriceHistory)
                    .values(
                        id=new_uuid7(),
                        variant_id=fx["var_id"],
                        seller_id=fx["seller_id"],
                        provenance_id=fx["prov_id"],
                        amount=Decimal("500.00"),
                        shipping_charge=None,
                        currency="INR",
                        availability="in_stock",
                        price_state="live",
                        freshness_tier="live_lt_15m",
                        product_url="https://store.example.com/item",
                        observed_at=t0,
                        item_condition="new",
                        tax_status="included",
                        observation_dedup_hash=h1,
                        record_kind="observation",
                    )
                    .returning(PriceHistory.id)
                )
            ).scalar_one()
            assert ins1 is not None
            await session.commit()

            # Direct duplicate insert violates uq_price_history_dedup
            with pytest.raises(IntegrityError):
                async with session.begin_nested():
                    session.add(
                        PriceHistory(
                            id=new_uuid7(),
                            variant_id=fx["var_id"],
                            seller_id=fx["seller_id"],
                            provenance_id=fx["prov_id"],
                            amount=Decimal("500.00"),
                            shipping_charge=None,
                            currency="INR",
                            availability="in_stock",
                            price_state="live",
                            freshness_tier="live_lt_15m",
                            product_url="https://store.example.com/item",
                            observed_at=t0_same_min,
                            item_condition="new",
                            tax_status="included",
                            observation_dedup_hash=h2,
                            record_kind="observation",
                        )
                    )
                    await session.flush()

            # Retry via record_price_observation is idempotent (no duplicate row)
            retry = await record_price_observation(
                session,
                _make_obs(fx, amount=Decimal("500.00"), shipping_charge=None, observed_at=t0_same_min),
            )
            assert retry.recorded is False
            await session.commit()

            cnt = int(
                (
                    await session.execute(
                        select(func.count(PriceHistory.id)).where(PriceHistory.variant_id == fx["var_id"])
                    )
                ).scalar_one()
            )
            assert cnt == 1
    finally:
        await _cleanup_fixture(fx)


@pytest.mark.asyncio
async def test_concurrent_duplicate_observation_ingestion() -> None:
    fx = await _create_base_fixture()
    t0 = datetime.now(UTC) - timedelta(hours=1)
    try:

        async def _worker() -> bool:
            async with async_session_factory() as session:
                res = await record_price_observation(
                    session, _make_obs(fx, amount=Decimal("1299.00"), observed_at=t0)
                )
                await session.commit()
                return res.recorded

        outcomes = await asyncio.gather(*[_worker() for _ in range(6)])
        assert outcomes.count(True) == 1
        assert outcomes.count(False) == 5

        async with async_session_factory() as session:
            cnt = int(
                (
                    await session.execute(
                        select(func.count(PriceHistory.id)).where(PriceHistory.variant_id == fx["var_id"])
                    )
                ).scalar_one()
            )
            assert cnt == 1
    finally:
        await _cleanup_fixture(fx)


# ---------------------------------------------------------------------------
# 6, 7, 8, 9 & 10. Immutable Corrections, Retractions, Cycles, Races, Rollback
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_immutable_correction_and_retraction_with_cross_window_lineage(client: AsyncClient) -> None:
    fx = await _create_base_fixture()
    admin_id, admin_tok = await _mk_user(client, "adm-4cc", role="platform_admin")
    headers = {"Authorization": f"Bearer {admin_tok}"}
    now = datetime.now(UTC)
    t_in_window = now - timedelta(days=10)
    t_retract_target = now - timedelta(days=5)
    t_out_of_window = now - timedelta(days=60)
    try:
        async with async_session_factory() as session:
            r1 = await record_price_observation(
                session, _make_obs(fx, amount=Decimal("10000.00"), observed_at=t_in_window)
            )
            r2 = await record_price_observation(
                session, _make_obs(fx, amount=Decimal("999.00"), observed_at=t_retract_target)
            )
            await session.commit()
            assert r1.history_id is not None and r2.history_id is not None
            obs1_id, obs2_id = r1.history_id, r2.history_id

        # Correct obs1 (with observed_at placed OUTSIDE the 30d window to test cross-boundary lookup!)
        corr_resp = await client.post(
            f"/api/v1/admin/pricing/price-history/{obs1_id}/correct",
            headers=headers,
            json={
                "amount_inr": "1000.00",
                "reason": "Typo in original feed decimal point",
                "observed_at": t_out_of_window.isoformat(),
            },
        )
        assert corr_resp.status_code == 201, corr_resp.text
        corr_id = uuid.UUID(corr_resp.json()["data"]["id"])
        assert corr_resp.json()["data"]["record_kind"] == "correction"
        assert corr_resp.json()["data"]["supersedes_history_id"] == str(obs1_id)

        # Retract obs2
        ret_resp = await client.post(
            f"/api/v1/admin/pricing/price-history/{obs2_id}/retract",
            headers=headers,
            json={"reason": "Confirmed spoofed entry"},
        )
        assert ret_resp.status_code == 201, ret_resp.text
        ret_id = uuid.UUID(ret_resp.json()["data"]["id"])

        # Original rows remain untouched in PostgreSQL
        async with async_session_factory() as session:
            orig1 = await session.get(PriceHistory, obs1_id)
            orig2 = await session.get(PriceHistory, obs2_id)
            assert orig1 is not None and orig1.amount == Decimal("10000.00")
            assert orig2 is not None and orig2.amount == Decimal("999.00")
            audits = (
                await session.execute(
                    select(AuditLog.action).where(AuditLog.actor_user_id == admin_id)
                )
            ).scalars().all()
            assert "pricing.history_corrected" in audits
            assert "pricing.history_retracted" in audits

        # 30d effective series excludes BOTH corrected obs1 (even though correction is 60d ago!) and retracted obs2
        h30 = await client.get(f"/api/v1/variants/{fx['var_id']}/price-history?range=30d")
        assert h30.status_code == 200, h30.text
        assert h30.json()["data"]["series"] == []
        assert h30.json()["data"]["summary"]["observation_count"] == 0

        # 30d with include_superseded=true shows obs1 as corrected & obs2 as retracted with links
        h30_sup = await client.get(
            f"/api/v1/variants/{fx['var_id']}/price-history?range=30d&include_superseded=true"
        )
        assert h30_sup.status_code == 200
        by_id = {pt["id"]: pt for pt in h30_sup.json()["data"]["series"]}
        assert by_id[str(obs1_id)]["effective_status"] == "corrected"
        assert by_id[str(obs1_id)]["superseded_by_id"] == str(corr_id)
        assert by_id[str(obs2_id)]["effective_status"] == "retracted"
        assert by_id[str(obs2_id)]["superseded_by_id"] == str(ret_id)

        # 'all' effective series includes ONLY the corrected 1000.00 observation
        hall = await client.get(f"/api/v1/variants/{fx['var_id']}/price-history?range=all")
        assert hall.status_code == 200
        s_all = hall.json()["data"]["series"]
        assert len(s_all) == 1
        assert s_all[0]["id"] == str(corr_id)
        assert Decimal(s_all[0]["amount_inr"]) == Decimal("1000.00")
    finally:
        await _cleanup_fixture(fx, user_ids=[admin_id])


@pytest.mark.asyncio
async def test_invalid_lineage_db_constraints_cycles_and_concurrent_race(client: AsyncClient) -> None:
    fx = await _create_base_fixture()
    admin_id, admin_tok = await _mk_user(client, "adm-lin", role="platform_admin")
    headers = {"Authorization": f"Bearer {admin_tok}"}
    t0 = datetime.now(UTC) - timedelta(days=3)
    try:
        # 404 missing target
        missing = new_uuid7()
        r_404 = await client.post(
            f"/api/v1/admin/pricing/price-history/{missing}/correct",
            headers=headers,
            json={"amount_inr": "100.00", "reason": "Missing target test"},
        )
        assert r_404.status_code == 404

        async with async_session_factory() as session:
            obs = await record_price_observation(session, _make_obs(fx, amount=Decimal("800.00"), observed_at=t0))
            await session.commit()
            assert obs.history_id is not None
            obs_id = obs.history_id

            # DB CHECK constraint: observation with supersedes_history_id must fail
            with pytest.raises(IntegrityError):
                async with session.begin_nested():
                    session.add(
                        PriceHistory(
                            id=new_uuid7(),
                            variant_id=fx["var_id"],
                            seller_id=fx["seller_id"],
                            provenance_id=fx["prov_id"],
                            amount=Decimal("800.00"),
                            currency="INR",
                            availability="in_stock",
                            price_state="live",
                            freshness_tier="live_lt_15m",
                            product_url="https://store.example.com/item",
                            observed_at=t0,
                            item_condition="new",
                            tax_status="included",
                            record_kind="observation",
                            supersedes_history_id=obs_id,
                        )
                    )
                    await session.flush()

            # DB CHECK constraint: correction without supersedes_history_id must fail
            with pytest.raises(IntegrityError):
                async with session.begin_nested():
                    session.add(
                        PriceHistory(
                            id=new_uuid7(),
                            variant_id=fx["var_id"],
                            seller_id=fx["seller_id"],
                            provenance_id=fx["prov_id"],
                            amount=Decimal("790.00"),
                            currency="INR",
                            availability="in_stock",
                            price_state="live",
                            freshness_tier="live_lt_15m",
                            product_url="https://store.example.com/item",
                            observed_at=t0,
                            item_condition="new",
                            tax_status="included",
                            record_kind="correction",
                            supersedes_history_id=None,
                        )
                    )
                    await session.flush()

            # Self-reference cycle rejected
            with pytest.raises(PriceHistoryCycleError):
                await validate_lineage_chain(session, obs_id, candidate_child_id=obs_id)

        # Concurrent corrections on the same target -> strictly one 201 and one 409!
        async def _corr(amt: str) -> int:
            resp = await client.post(
                f"/api/v1/admin/pricing/price-history/{obs_id}/correct",
                headers=headers,
                json={"amount_inr": amt, "reason": f"Concurrent test {amt}"},
            )
            return resp.status_code

        statuses = sorted(await asyncio.gather(_corr("750.00"), _corr("760.00")))
        assert statuses == [201, 409]

        # Fetch the winning correction id and verify double-retraction/retract-retraction rejected
        async with async_session_factory() as session:
            corr_row = (
                await session.execute(
                    select(PriceHistory).where(PriceHistory.supersedes_history_id == obs_id)
                )
            ).scalar_one()
            # Retract the correction (valid chain: obs -> corr -> ret)
            ret = await append_history_retraction(
                session,
                target_history_id=corr_row.id,
                actor_user_id=admin_id,
                reason="Retracting bad correction",
            )
            await session.commit()

            # Cannot correct or retract a retraction record (400)
            with pytest.raises(PriceHistoryValidationError):
                await append_history_correction(
                    session,
                    target_history_id=ret.id,
                    actor_user_id=admin_id,
                    amount_inr=Decimal("100.00"),
                    reason="Should fail",
                )
            with pytest.raises(PriceHistoryConflictError):
                await append_history_retraction(
                    session,
                    target_history_id=obs_id,
                    actor_user_id=admin_id,
                    reason="Already superseded",
                )
            with pytest.raises(PriceHistoryNotFoundError):
                await append_history_retraction(
                    session,
                    target_history_id=new_uuid7(),
                    actor_user_id=admin_id,
                    reason="Does not exist",
                )

            # Max depth guard (depth=2 fails on a 3-node chain: obs -> corr -> ret)
            with pytest.raises(PriceHistoryCycleError):
                await validate_lineage_chain(session, ret.id, max_depth=2)

            # 2-node cycle guard verified inside a rolled-back savepoint
            async with session.begin_nested() as sp:
                await session.execute(
                    text(
                        "UPDATE price_history SET record_kind='correction', "
                        "supersedes_history_id=:c WHERE id=:o"
                    ),
                    {"c": corr_row.id, "o": obs_id},
                )
                with pytest.raises(PriceHistoryCycleError):
                    await validate_lineage_chain(session, obs_id)
                await sp.rollback()

        r_bad = await client.post(
            f"/api/v1/admin/pricing/price-history/{ret.id}/retract",
            headers=headers,
            json={"reason": "Cannot retract retraction"},
        )
        assert r_bad.status_code == 400
    finally:
        await _cleanup_fixture(fx, user_ids=[admin_id])


@pytest.mark.asyncio
async def test_transaction_rollback_leaves_zero_partial_rows() -> None:
    fx = await _create_base_fixture()
    t0 = datetime.now(UTC) - timedelta(hours=1)
    try:
        async with async_session_factory() as session:
            up = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=fx["seller_id"],
                    provenance_id=fx["prov_id"],
                    provider_config_id=fx["provider_config_id"],
                    mapping_id=fx["map_id"],
                    source_type="official_api",
                    seller_url="https://store.example.com/rollback",
                    current_price=Decimal("1499.00"),
                    shipping_charge=Decimal("0.00"),
                    tax_status="included",
                    availability="in_stock",
                    observed_at=t0,
                ),
                now=t0,
            )
            assert up.history_recorded is True
            await session.rollback()

        async with async_session_factory() as session:
            o_cnt = int(
                (
                    await session.execute(
                        select(func.count(Offer.id)).where(Offer.variant_id == fx["var_id"])
                    )
                ).scalar_one()
            )
            h_cnt = int(
                (
                    await session.execute(
                        select(func.count(PriceHistory.id)).where(PriceHistory.variant_id == fx["var_id"])
                    )
                ).scalar_one()
            )
            assert o_cnt == 0 and h_cnt == 0
    finally:
        await _cleanup_fixture(fx)


# ---------------------------------------------------------------------------
# 11, 12, 14, 15 & 16. Pagination, Downsampling, Filters, Gaps & Trends
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_gap_detection_trend_eligibility_and_insufficient_data(client: AsyncClient) -> None:
    fx = await _create_base_fixture()
    now = datetime.now(UTC)
    try:
        # 0 observations -> insufficient data
        r0 = await client.get(f"/api/v1/variants/{fx['var_id']}/price-history?range=all")
        assert r0.status_code == 200
        d0 = r0.json()["data"]
        assert d0["series"] == []
        assert d0["has_sufficient_data"] is False
        assert d0["summary"]["trend_direction"] is None
        assert d0["summary"]["price_percentile"] is None
        assert d0["summary"]["insufficient_data_reason"] is not None

        # 3 observations across 5 days -> insufficient span (<7d)
        async with async_session_factory() as session:
            for offset_d, amt in [(5, "1000.00"), (3, "950.00"), (0, "900.00")]:
                await record_price_observation(
                    session,
                    _make_obs(fx, amount=Decimal(amt), observed_at=now - timedelta(days=offset_d)),
                )
            await session.commit()

        r_short = await client.get(f"/api/v1/variants/{fx['var_id']}/price-history?range=all")
        ds = r_short.json()["data"]
        assert ds["has_sufficient_data"] is False
        assert ds["summary"]["distinct_days"] == 3
        assert ds["summary"]["trend_direction"] is None
        assert ds["gap_notice"] is not None
        # Check exact 49h gap = True vs 47h gap = False
        assert ds["series"][0]["gap_after"] is False  # 48h exact = False (strict > 48h)
        assert ds["series"][1]["gap_after"] is True   # 72h > 48h = True

        # Add point at -10d with higher price -> span=10d, distinct=4, falling trend
        async with async_session_factory() as session:
            await record_price_observation(
                session,
                _make_obs(fx, amount=Decimal("1200.00"), observed_at=now - timedelta(days=10)),
            )
            await session.commit()

        r_ok = await client.get(f"/api/v1/variants/{fx['var_id']}/price-history?range=all")
        dok = r_ok.json()["data"]
        assert dok["has_sufficient_data"] is True
        assert dok["summary"]["trend_direction"] == "falling"
        assert dok["summary"]["min_observed_inr"] == "900.00"
        assert dok["summary"]["max_observed_inr"] == "1200.00"
        assert dok["summary"]["price_percentile"] == 25  # 1 of 4 <= 900.00
    finally:
        await _cleanup_fixture(fx)


def test_trend_rising_stable_and_exact_gap_boundary_unit() -> None:
    vid, sid, pid = new_uuid7(), new_uuid7(), new_uuid7()
    base = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)

    def _row(hours: int, amt: str) -> tuple[PriceHistory, str]:
        return (
            PriceHistory(
                id=new_uuid7(),
                variant_id=vid,
                seller_id=sid,
                provenance_id=pid,
                amount=Decimal(amt),
                other_charges=Decimal("0.00"),
                currency="INR",
                availability="in_stock",
                price_state="live",
                freshness_tier="live_lt_15m",
                product_url="https://example.com",
                observed_at=base + timedelta(hours=hours),
                item_condition="new",
                tax_status="included",
                record_kind="observation",
                normalization_version=HISTORY_NORMALIZATION_VERSION,
            ),
            "official_api",
        )

    # 47h gap -> False; 49h gap -> True; rising trend
    rows_rising = [_row(0, "1000.00"), _row(47, "1000.00"), _row(96, "1100.00"), _row(200, "1200.00")]
    res_r = compute_price_history_analytics(rows_rising, [])
    assert res_r.has_sufficient_data is True
    assert res_r.summary.trend_direction == "rising"
    assert res_r.series[0].gap_after is False
    assert res_r.series[1].gap_after is True
    assert res_r.gap_notice is not None

    # Stable trend (within +/-3%)
    rows_stable = [_row(0, "1000.00"), _row(96, "1010.00"), _row(200, "1020.00")]
    res_s = compute_price_history_analytics(rows_stable, [])
    assert res_s.has_sufficient_data is True
    assert res_s.summary.trend_direction == "stable"
    assert res_s.summary.price_percentile == 100

    # Same-day 3 points -> insufficient distinct days
    rows_same_day = [_row(0, "1000.00"), _row(1, "900.00"), _row(2, "1100.00")]
    res_sd = compute_price_history_analytics(rows_same_day, [])
    assert res_sd.has_sufficient_data is False
    assert res_sd.summary.trend_direction is None


@pytest.mark.asyncio
async def test_pagination_downsampling_and_filters_with_community_isolation(client: AsyncClient) -> None:
    fx = await _create_base_fixture(source_type="official_api")
    comm_prov = await _add_provenance(source_type="community_verified")
    other_seller = await _add_seller("Second Seller")
    now = datetime.now(UTC)
    try:
        # Insert 520 points across 20 days (26/day) preserving spikes & dips
        rows: list[PriceHistory] = []
        for day in range(20):
            for idx in range(26):
                amt = Decimal("500.00")
                if idx == 5:
                    amt = Decimal("100.00")  # daily min spike
                elif idx == 20:
                    amt = Decimal("999.00")  # daily max spike
                rows.append(
                    PriceHistory(
                        id=new_uuid7(),
                        variant_id=fx["var_id"],
                        seller_id=fx["seller_id"],
                        provenance_id=fx["prov_id"],
                        amount=amt,
                        other_charges=Decimal("0.00"),
                        currency="INR",
                        availability="in_stock",
                        price_state="cached",
                        freshness_tier="recent_24h",
                        product_url="https://store.example.com/ds",
                        observed_at=now - timedelta(days=day, minutes=idx * 10),
                        item_condition="new",
                        tax_status="included",
                        record_kind="observation",
                        normalization_version=HISTORY_NORMALIZATION_VERSION,
                    )
                )
        # Add 1 community_verified row (extreme low ₹10) + 1 used row + 1 other-seller row
        rows.append(
            PriceHistory(
                id=new_uuid7(),
                variant_id=fx["var_id"],
                seller_id=fx["seller_id"],
                provenance_id=comm_prov,
                amount=Decimal("10.00"),
                other_charges=Decimal("0.00"),
                currency="INR",
                availability="in_stock",
                price_state="community_verified",
                freshness_tier="recent_24h",
                product_url="https://store.example.com/comm",
                observed_at=now - timedelta(days=1),
                item_condition="new",
                tax_status="unknown",
                record_kind="observation",
                normalization_version=HISTORY_NORMALIZATION_VERSION,
            )
        )
        rows.append(
            PriceHistory(
                id=new_uuid7(),
                variant_id=fx["var_id"],
                seller_id=other_seller,
                provenance_id=fx["prov_id"],
                amount=Decimal("777.00"),
                other_charges=Decimal("0.00"),
                currency="INR",
                availability="in_stock",
                price_state="cached",
                freshness_tier="recent_24h",
                product_url="https://store.example.com/used",
                observed_at=now - timedelta(days=1),
                item_condition="used",
                tax_status="unknown",
                record_kind="observation",
                normalization_version=HISTORY_NORMALIZATION_VERSION,
            )
        )
        async with async_session_factory() as session:
            session.add_all(rows)
            await session.commit()

        # Default official query: downsampled daily min/max, excludes community ₹10.00 and used ₹777.00
        r_def = await client.get(f"/api/v1/variants/{fx['var_id']}/price-history?range=30d")
        assert r_def.status_code == 200
        dd = r_def.json()["data"]
        assert dd["downsampled"] is True
        assert dd["summary"]["observation_count"] == 520
        assert dd["summary"]["min_observed_inr"] == "100.00"
        assert dd["summary"]["max_observed_inr"] == "999.00"
        assert any("Community-verified" in n for n in dd["notices"])
        assert len(dd["series"]) == 40  # 20 days * (min, max)

        # Pagination page_size=10 preserves full summary
        r_pg = await client.get(f"/api/v1/variants/{fx['var_id']}/price-history?range=30d&page=2&page_size=10")
        assert r_pg.status_code == 200
        assert len(r_pg.json()["data"]["series"]) == 10
        assert r_pg.json()["data"]["summary"]["observation_count"] == 520
        assert r_pg.json()["meta"]["total_series_points"] == 40

        # page_size=501 rejected -> 422
        r_501 = await client.get(f"/api/v1/variants/{fx['var_id']}/price-history?page_size=501")
        assert r_501.status_code == 422

        # Inverted date range -> 400 (pass via params so '+' in '+00:00' is URL-encoded)
        r_inv = await client.get(
            f"/api/v1/variants/{fx['var_id']}/price-history",
            params={
                "start_date": now.isoformat(),
                "end_date": (now - timedelta(days=2)).isoformat(),
            },
        )
        assert r_inv.status_code == 400

        # Explicit source_type=community_verified isolates ₹10.00
        r_comm = await client.get(
            f"/api/v1/variants/{fx['var_id']}/price-history?range=30d&source_type=community_verified"
        )
        assert r_comm.status_code == 200
        assert r_comm.json()["data"]["summary"]["observation_count"] == 1
        assert r_comm.json()["data"]["series"][0]["amount_inr"] == "10.00"

        # Condition=used + seller_id filter
        r_used = await client.get(
            f"/api/v1/variants/{fx['var_id']}/price-history?range=30d&condition=used&seller_id={other_seller}"
        )
        assert r_used.status_code == 200
        assert r_used.json()["data"]["summary"]["observation_count"] == 1
        assert r_used.json()["data"]["series"][0]["amount_inr"] == "777.00"
    finally:
        await _cleanup_fixture(fx, extra_seller_ids=[other_seller], extra_prov_ids=[comm_prov])


# ---------------------------------------------------------------------------
# 13, 17, 18 & 19. Auth/RBAC/Fail-Closed, FX Provenance, Tax/Shipping, Expired/Anomaly
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_auth_rbac_extra_forbid_and_fail_closed(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fx = await _create_base_fixture()
    stu_id, stu_tok = await _mk_user(client, "stu-4cc", role="student")
    cadm_id, cadm_tok = await _mk_user(client, "cadm-4cc", role="college_admin")
    adm_id, adm_tok = await _mk_user(client, "adm-rbac-4cc", role="platform_admin")
    try:
        # Anonymous GET succeeds; invalid JWT GET returns 401
        assert (await client.get(f"/api/v1/variants/{fx['var_id']}/price-history")).status_code == 200
        assert (
            await client.get(
                f"/api/v1/variants/{fx['var_id']}/price-history",
                headers={"Authorization": "Bearer invalid.jwt.token"},
            )
        ).status_code == 401

        fake_id = new_uuid7()
        # Anonymous -> 401, student/college_admin -> 403
        assert (
            await client.post(
                f"/api/v1/admin/pricing/price-history/{fake_id}/correct",
                json={"amount_inr": "100.00", "reason": "No auth"},
            )
        ).status_code == 401
        assert (
            await client.post(
                f"/api/v1/admin/pricing/price-history/{fake_id}/correct",
                headers={"Authorization": f"Bearer {stu_tok}"},
                json={"amount_inr": "100.00", "reason": "Student attempt"},
            )
        ).status_code == 403
        assert (
            await client.post(
                f"/api/v1/admin/pricing/price-history/{fake_id}/retract",
                headers={"Authorization": f"Bearer {cadm_tok}"},
                json={"reason": "College admin attempt"},
            )
        ).status_code == 403

        # extra="forbid" -> 422
        assert (
            await client.post(
                f"/api/v1/admin/pricing/price-history/{fake_id}/correct",
                headers={"Authorization": f"Bearer {adm_tok}"},
                json={"amount_inr": "100.00", "reason": "Extra field", "unexpected": True},
            )
        ).status_code == 422

        # Fail-closed 503 when Redis is unavailable on admin mutation
        class _DownRedis:
            async def eval(self, *args: object, **kwargs: object) -> None:
                raise RedisConnectionError("Redis offline")

        with monkeypatch.context() as mp:
            mp.setattr(settings, "rate_limit_enabled", True)
            mp.setattr(rate_limit, "get_redis", lambda: _DownRedis())
            r_503 = await client.post(
                f"/api/v1/admin/pricing/price-history/{fake_id}/retract",
                headers={"Authorization": f"Bearer {adm_tok}"},
                json={"reason": "Redis down test"},
            )
            assert r_503.status_code == 503
    finally:
        await _cleanup_fixture(fx, user_ids=[stu_id, cadm_id, adm_id])


@pytest.mark.asyncio
async def test_fx_provenance_tax_shipping_and_invalid_decimals(client: AsyncClient) -> None:
    fx = await _create_base_fixture()
    now = datetime.now(UTC)
    fx_snap_id = new_uuid7()
    try:
        async with async_session_factory() as session:
            session.add(
                FxRateSnapshot(
                    id=fx_snap_id,
                    base_currency="USD",
                    quote_currency="INR",
                    rate=Decimal("84.500000"),
                    source_name="rbi_ref_test",
                    observed_at=now - timedelta(hours=1),
                    expires_at=now + timedelta(hours=24),
                    is_verified=True,
                )
            )
            await session.flush()

            up = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=fx["seller_id"],
                    provenance_id=fx["prov_id"],
                    provider_config_id=fx["provider_config_id"],
                    mapping_id=fx["map_id"],
                    source_type="official_api",
                    seller_url="https://store.example.com/usd-item",
                    current_price=Decimal("10.00"),
                    currency="USD",
                    shipping_charge=None,
                    tax_status="unknown",
                    availability="in_stock",
                    observed_at=now,
                ),
                now=now,
            )
            assert up.history_recorded is True
            # Invalid Decimal inputs rejected
            for bad in (Decimal("NaN"), Decimal("Infinity"), Decimal("-1.00"), MAX_INR_AMOUNT + Decimal("1")):
                with pytest.raises(PriceHistoryValidationError):
                    await record_price_observation(session, _make_obs(fx, amount=bad, observed_at=now))
            await session.commit()

        resp = await client.get(f"/api/v1/variants/{fx['var_id']}/price-history?range=all")
        assert resp.status_code == 200
        pt = resp.json()["data"]["series"][0]
        assert pt["amount_inr"] == "845.00"
        assert pt["native_amount"] == "10.00"
        assert pt["native_currency"] == "USD"
        assert Decimal(pt["fx_rate_to_inr"]) == Decimal("84.500000")
        assert pt["fx_observed_at"] is not None
        assert pt["shipping_charge_inr"] is None  # NULL preserved, never 0.00
        assert pt["tax_status"] == "unknown"
    finally:
        await _cleanup_fixture(fx, fx_snapshot_ids=[fx_snap_id])


@pytest.mark.asyncio
async def test_expired_anomalous_and_inactive_product_handling(client: AsyncClient) -> None:
    fx = await _create_base_fixture()
    fx_inactive = await _create_base_fixture(product_active=False)
    fx_deleted = await _create_base_fixture(deleted_at=datetime.now(UTC))
    now = datetime.now(UTC)
    try:
        async with async_session_factory() as session:
            r_anom = await record_price_observation(
                session, _make_obs(fx, amount=Decimal("9999.00"), observed_at=now, is_anomaly_flagged=True)
            )
            r_exp = await record_price_observation(
                session, _make_obs(fx, amount=Decimal("500.00"), observed_at=now, is_expired=True)
            )
            r_unavail = await record_price_observation(
                session,
                _make_obs(fx, amount=Decimal("500.00"), observed_at=now, price_state="unavailable"),
            )
            assert r_anom.recorded is False and r_anom.reason == "anomaly_flagged"
            assert r_exp.recorded is False and r_exp.reason == "expired"
            assert r_unavail.recorded is False and r_unavail.reason == "unavailable"
            await session.commit()

        assert (await client.get(f"/api/v1/variants/{fx_inactive['var_id']}/price-history")).status_code == 404
        assert (await client.get(f"/api/v1/variants/{fx_deleted['var_id']}/price-history")).status_code == 404

        # Ensure zero history rows were written for skipped observations
        async with async_session_factory() as session:
            cnt = int(
                (
                    await session.execute(
                        select(func.count(PriceHistory.id)).where(PriceHistory.variant_id == fx["var_id"])
                    )
                ).scalar_one()
            )
            assert cnt == 0
    finally:
        await _cleanup_fixture(fx)
        await _cleanup_fixture(fx_inactive)
        await _cleanup_fixture(fx_deleted)
