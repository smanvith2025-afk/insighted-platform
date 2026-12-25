"""Phase 4C-A test suite: Migration 0005/0006 constraints, FX, normalizer, offers, community reports,
conflict resolution, expired-offer sweep, and C-01 through C-09 remediation regressions.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from app.core import rate_limit
from app.core.config import settings
from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.redis import close_redis, get_redis
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import Product, ProductCategory, ProductVariant, SellerProductMapping
from app.modules.pricing.fx import (
    MAX_FX_RATE,
    MAX_INR_AMOUNT,
    MIN_FX_RATE,
    FxDuplicateError,
    FxUnavailableError,
    _is_snapshot_usable,
    admin_create_fx_snapshot,
    convert_to_inr,
    ensure_finite_decimal,
    quantize_inr,
    quantize_rate,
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
from app.modules.pricing.normalizer import (
    NormalizedOfferInput,
    OfferNormalizationError,
    compute_cost_breakdown,
    compute_discount,
    compute_effective_price_state,
    normalize_and_upsert_offer,
)
from app.modules.pricing.service import sweep_expired_offers_batch, sweep_expired_offers_drain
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
    verification_expires_at: datetime | None = None,
) -> tuple[uuid.UUID, str, str]:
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
                "UPDATE users SET role = :r, verification_status = :vs, verification_expires_at = :exp "
                "WHERE email = :e"
            ),
            {"r": role, "vs": verification_status, "exp": verification_expires_at, "e": email},
        )
        uid = (await session.execute(select(User.id).where(User.email == email))).scalar_one()
        await session.commit()
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200, login.text
    return uid, email, str(login.json()["data"]["access_token"])


async def _cleanup_users(user_ids: list[uuid.UUID]) -> None:
    if not user_ids:
        return
    async with async_session_factory() as session:
        await session.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(user_ids)))
        await session.execute(delete(User).where(User.id.in_(user_ids)))
        await session.commit()


async def _create_fixture_catalog() -> tuple[uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID, uuid.UUID]:
    """Create isolated category/product/variant/seller/provenance rows for a test."""
    tag = uuid.uuid4().hex[:8]
    cat_id, prod_id, var_id, seller_id, prov_id = (new_uuid7() for _ in range(5))
    async with async_session_factory() as session:
        session.add(ProductCategory(id=cat_id, slug=f"t4ca-cat-{tag}", name=f"Test4CA {tag}"))
        await session.flush()
        session.add(
            Product(
                id=prod_id,
                category_id=cat_id,
                slug=f"t4ca-prod-{tag}",
                title=f"Test4CA Product {tag}",
                is_demo_seed=True,
            )
        )
        await session.flush()
        session.add(
            ProductVariant(
                id=var_id,
                product_id=prod_id,
                sku_fingerprint=f"t4ca-fp-{var_id.hex}",
                variant_label="Base 16GB",
                is_demo_seed=True,
            )
        )
        session.add(Seller(id=seller_id, name=f"Test4CA Seller {tag}", seller_type="distributor"))
        session.add(
            SourceProvenance(
                id=prov_id,
                source_type="official_api",
                provider_name=f"t4ca_prov_{tag}",
            )
        )
        await session.commit()
    return cat_id, prod_id, var_id, seller_id, prov_id


async def _mk_exact_mapping(
    session: object,
    *,
    seller_id: uuid.UUID,
    variant_id: uuid.UUID,
    external_item_id: str,
    provider_config_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, uuid.UUID]:
    """Create a real exact_match SellerProductMapping bound to seller_id + canonical variant_id."""
    from sqlalchemy.ext.asyncio import AsyncSession

    assert isinstance(session, AsyncSession)
    if provider_config_id is None:
        cfg = (
            await session.execute(select(ProviderConfig).order_by(ProviderConfig.id.asc()).limit(1))
        ).scalar_one()
        provider_config_id = cfg.id
    mapping_id = new_uuid7()
    session.add(
        SellerProductMapping(
            id=mapping_id,
            provider_config_id=provider_config_id,
            seller_id=seller_id,
            external_item_id=external_item_id,
            raw_title=f"Exact {external_item_id}",
            match_status="exact_match",
            candidate_variant_id=variant_id,
            canonical_variant_id=variant_id,
            raw_payload_hash=uuid.uuid4().hex + uuid.uuid4().hex,
        )
    )
    await session.flush()
    return mapping_id, provider_config_id


async def _cleanup_fixture_catalog(
    cat_id: uuid.UUID,
    prod_id: uuid.UUID,
    var_id: uuid.UUID,
    seller_ids: list[uuid.UUID],
    prov_ids: list[uuid.UUID],
    *,
    extra_user_ids: list[uuid.UUID] | None = None,
) -> None:
    async with async_session_factory() as session:
        offer_ids = list(
            (await session.execute(select(Offer.id).where(Offer.variant_id == var_id))).scalars().all()
        )
        auto_prov_ids: set[uuid.UUID] = set(prov_ids)
        if offer_ids:
            conf_provs = (
                await session.execute(
                    select(OfferConfirmation.provenance_id).where(OfferConfirmation.offer_id.in_(offer_ids))
                )
            ).scalars().all()
            auto_prov_ids.update(conf_provs)
            await session.execute(delete(OfferConfirmation).where(OfferConfirmation.offer_id.in_(offer_ids)))
        c_provs = (
            await session.execute(
                select(OfferConflictLog.source_a_provenance_id, OfferConflictLog.source_b_provenance_id).where(
                    OfferConflictLog.variant_id == var_id
                )
            )
        ).all()
        for pa, pb in c_provs:
            if pa:
                auto_prov_ids.add(pa)
            if pb:
                auto_prov_ids.add(pb)
        await session.execute(delete(PriceHistory).where(PriceHistory.variant_id == var_id))
        await session.execute(delete(OfferConflictLog).where(OfferConflictLog.variant_id == var_id))
        await session.execute(
            delete(SellerProductMapping).where(SellerProductMapping.canonical_variant_id == var_id)
        )
        await session.execute(
            delete(SellerProductMapping).where(SellerProductMapping.candidate_variant_id == var_id)
        )
        await session.execute(delete(Offer).where(Offer.variant_id == var_id))
        await session.execute(delete(ProductVariant).where(ProductVariant.id == var_id))
        await session.execute(delete(Product).where(Product.id == prod_id))
        await session.execute(delete(ProductCategory).where(ProductCategory.id == cat_id))
        if seller_ids:
            await session.execute(delete(Seller).where(Seller.id.in_(seller_ids)))
        if auto_prov_ids:
            await session.execute(delete(SourceProvenance).where(SourceProvenance.id.in_(auto_prov_ids)))
        if extra_user_ids:
            await session.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(extra_user_ids)))
            await session.execute(delete(User).where(User.id.in_(extra_user_ids)))
        await session.commit()


# ---------------------------------------------------------------------------
# 1. Pure Decimal Math, Discounts, Tax Status & Shipping Breakdown
# ---------------------------------------------------------------------------


def test_decimal_round_half_up_and_discount_rules() -> None:
    assert quantize_inr(Decimal("100.005")) == Decimal("100.01")
    assert quantize_inr(Decimal("100.004")) == Decimal("100.00")
    assert quantize_inr(Decimal("1234.565")) == Decimal("1234.57")
    with pytest.raises(TypeError):
        quantize_inr(100.0)  # type: ignore[arg-type]

    # Positive discount
    d = compute_discount(Decimal("899.00"), Decimal("1000.00"))
    assert d.discount_amount_inr == Decimal("101.00")
    assert d.discount_pct == Decimal("10.10")

    # No discount when MRP missing, equal, or below price
    assert compute_discount(Decimal("500.00"), None).discount_amount_inr is None
    assert compute_discount(Decimal("500.00"), Decimal("500.00")).discount_pct is None
    assert compute_discount(Decimal("500.00"), Decimal("450.00")).discount_amount_inr is None


def test_cost_breakdown_honest_unknown_shipping() -> None:
    unknown = compute_cost_breakdown(
        current_price_inr=Decimal("1000.00"),
        shipping_charge_inr=None,
        platform_fee_inr=Decimal("10.00"),
        other_charges_inr=Decimal("5.00"),
        tax_status="unknown",
    )
    assert unknown.shipping_unknown is True
    assert unknown.shipping_charge_inr is None
    assert unknown.base_known_cost_inr == Decimal("1015.00")
    assert unknown.comparable_total_inr is None
    assert unknown.tax_status == "unknown"

    confirmed = compute_cost_breakdown(
        current_price_inr=Decimal("1000.00"),
        shipping_charge_inr=Decimal("49.50"),
        platform_fee_inr=Decimal("10.00"),
        other_charges_inr=Decimal("0.00"),
        tax_status="included",
    )
    assert confirmed.shipping_unknown is False
    assert confirmed.base_known_cost_inr == Decimal("1010.00")
    assert confirmed.comparable_total_inr == Decimal("1059.50")


def test_dynamic_freshness_state_transitions() -> None:
    base = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
    exp = base + timedelta(days=7)

    # 5 min ago -> live & live_lt_15m
    assert compute_effective_price_state(
        last_verified_at=base, expires_at=exp, availability="in_stock",
        is_active=True, source_type="official_api", live_ttl_minutes=15,
        now=base + timedelta(minutes=5),
    ) == ("live", "live_lt_15m")

    # 20 min ago -> cached & recent_24h
    assert compute_effective_price_state(
        last_verified_at=base, expires_at=exp, availability="in_stock",
        is_active=True, source_type="official_api", live_ttl_minutes=15,
        now=base + timedelta(minutes=20),
    ) == ("cached", "recent_24h")

    # 2 days ago -> cached & aging_7d
    assert compute_effective_price_state(
        last_verified_at=base, expires_at=exp, availability="in_stock",
        is_active=True, source_type="official_api", live_ttl_minutes=15,
        now=base + timedelta(days=2),
    ) == ("cached", "aging_7d")

    # 8 days ago with longer expiry -> cached & stale_gt_7d
    assert compute_effective_price_state(
        last_verified_at=base, expires_at=base + timedelta(days=30), availability="in_stock",
        is_active=True, source_type="official_api", live_ttl_minutes=15,
        now=base + timedelta(days=8),
    ) == ("cached", "stale_gt_7d")

    # Past expires_at -> unavailable
    assert compute_effective_price_state(
        last_verified_at=base, expires_at=base + timedelta(hours=1), availability="in_stock",
        is_active=True, source_type="official_api", live_ttl_minutes=15,
        now=base + timedelta(hours=2),
    ) == ("unavailable", "unavailable")

    # Community report stays community_verified until expired
    assert compute_effective_price_state(
        last_verified_at=base, expires_at=base + timedelta(days=14), availability="in_stock",
        is_active=True, source_type="community_verified", live_ttl_minutes=15,
        now=base + timedelta(days=3),
    ) == ("community_verified", "aging_7d")


# ---------------------------------------------------------------------------
# 2. Migration 0005 DB Constraints (including widened unique URL + condition)
# ---------------------------------------------------------------------------


async def test_migration_0005_constraints_enforced() -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    fx_ids: list[uuid.UUID] = []
    try:
        async with async_session_factory() as session:
            # sellers.reliability_requires_basis
            with pytest.raises(IntegrityError):
                await session.execute(
                    text(
                        "INSERT INTO sellers (id, name, seller_type, reliability_score) "
                        "VALUES (:id, 'BadRel', 'retailer', 0.850)"
                    ),
                    {"id": new_uuid7()},
                )
            await session.rollback()

            # fx_rate_snapshots positive rate check
            with pytest.raises(IntegrityError):
                await session.execute(
                    text(
                        "INSERT INTO fx_rate_snapshots (id, base_currency, quote_currency, rate, "
                        "source_name, observed_at, expires_at, is_verified) "
                        "VALUES (:id, 'USD', 'INR', 0, 'bad', now(), now() + interval '1 day', false)"
                    ),
                    {"id": new_uuid7()},
                )
            await session.rollback()

            # fx_rate_snapshots lowercase currency rejected
            with pytest.raises(IntegrityError):
                await session.execute(
                    text(
                        "INSERT INTO fx_rate_snapshots (id, base_currency, quote_currency, rate, "
                        "source_name, observed_at, expires_at, is_verified) "
                        "VALUES (:id, 'usd', 'INR', 84.5, 'bad', now(), now() + interval '1 day', false)"
                    ),
                    {"id": new_uuid7()},
                )
            await session.rollback()

            # offers widened unique key allows new & used at same URL hash
            now = datetime.now(UTC)
            o_new = Offer(
                variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                offer_url_hash="samehash" + "0" * 56, seller_url="https://store.example.com/p1",
                current_price=Decimal("1000.00"), price_state="cached", freshness_tier="live_lt_15m",
                last_verified_at=now, item_condition="new", tax_status="included",
            )
            o_used = Offer(
                variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                offer_url_hash="samehash" + "0" * 56, seller_url="https://store.example.com/p1",
                current_price=Decimal("700.00"), price_state="cached", freshness_tier="live_lt_15m",
                last_verified_at=now, item_condition="used", tax_status="unknown",
            )
            session.add_all([o_new, o_used])
            await session.commit()

            # Duplicate (variant, seller, url_hash, item_condition) rejected
            with pytest.raises(IntegrityError):
                session.add(
                    Offer(
                        variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                        offer_url_hash="samehash" + "0" * 56, seller_url="https://store.example.com/p1",
                        current_price=Decimal("999.00"), price_state="cached", freshness_tier="live_lt_15m",
                        last_verified_at=now, item_condition="new", tax_status="unknown",
                    )
                )
                await session.flush()
            await session.rollback()

            # price_history correction must link supersedes_history_id
            with pytest.raises(IntegrityError):
                session.add(
                    PriceHistory(
                        variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                        amount=Decimal("1000.00"), price_state="cached", freshness_tier="live_lt_15m",
                        product_url="https://store.example.com/p1", record_kind="correction",
                        supersedes_history_id=None,
                    )
                )
                await session.flush()
            await session.rollback()

            # price_alerts requires threshold
            uid = new_uuid7()
            await session.execute(
                text("INSERT INTO users (id, email, password_hash) VALUES (:id, :e, 'h')"),
                {"id": uid, "e": f"pa-{uid.hex[:8]}@example.ac.in"},
            )
            await session.commit()
            try:
                with pytest.raises(IntegrityError):
                    await session.execute(
                        text(
                            "INSERT INTO price_alerts (id, user_id, variant_id, cooldown_hours) "
                            "VALUES (:id, :u, :v, 24)"
                        ),
                        {"id": new_uuid7(), "u": uid, "v": var_id},
                    )
                    await session.flush()
                await session.rollback()
            finally:
                await session.execute(delete(User).where(User.id == uid))
                await session.commit()
    finally:
        if fx_ids:
            async with async_session_factory() as session:
                await session.execute(delete(FxRateSnapshot).where(FxRateSnapshot.id.in_(fx_ids)))
                await session.commit()
        await _cleanup_fixture_catalog(cat_id, prod_id, var_id, [seller_id], [prov_id])


# ---------------------------------------------------------------------------
# 3. FX Snapshots, 72h Staleness Refusal & Admin Endpoints
# ---------------------------------------------------------------------------


async def test_fx_staleness_refusal_and_admin_endpoints(client: AsyncClient) -> None:
    admin_id, _, admin_tok = await _mk_user(client, "fxadmin", role="platform_admin")
    stu_id, _, stu_tok = await _mk_user(client, "fxstu", role="student")
    created_fx_ids: list[uuid.UUID] = []
    try:
        now = datetime.now(UTC)
        # Non-admin denied
        r403 = await client.get(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {stu_tok}"},
        )
        assert r403.status_code == 403

        # Create an unverified snapshot -> must NOT be used for conversion
        r_unv = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "base_currency": "GBP",
                "quote_currency": "INR",
                "rate": "106.500000",
                "source_name": "test_unverified",
                "observed_at": (now - timedelta(hours=1)).isoformat(),
                "expires_at": (now + timedelta(days=2)).isoformat(),
                "is_verified": False,
            },
        )
        assert r_unv.status_code == 201, r_unv.text
        created_fx_ids.append(uuid.UUID(r_unv.json()["data"]["id"]))

        # Create a stale (>72h old) verified snapshot -> must be refused
        r_stale = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "base_currency": "EUR",
                "quote_currency": "INR",
                "rate": "90.123456",
                "source_name": "test_stale_eur",
                "observed_at": (now - timedelta(hours=73)).isoformat(),
                "expires_at": (now + timedelta(days=1)).isoformat(),
                "is_verified": True,
            },
        )
        assert r_stale.status_code == 201, r_stale.text
        created_fx_ids.append(uuid.UUID(r_stale.json()["data"]["id"]))

        # Create a fresh verified USD snapshot -> usable
        r_usd = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "base_currency": "USD",
                "quote_currency": "INR",
                "rate": "84.500000",
                "source_name": "test_rbi_ref",
                "observed_at": (now - timedelta(hours=2)).isoformat(),
                "expires_at": (now + timedelta(hours=22)).isoformat(),
                "is_verified": True,
            },
        )
        assert r_usd.status_code == 201, r_usd.text
        created_fx_ids.append(uuid.UUID(r_usd.json()["data"]["id"]))

        async with async_session_factory() as session:
            with pytest.raises(FxUnavailableError):
                await convert_to_inr(session, Decimal("10.00"), "GBP", now=now)
            with pytest.raises(FxUnavailableError):
                await convert_to_inr(session, Decimal("10.00"), "EUR", now=now)
            conv = await convert_to_inr(session, Decimal("10.00"), "USD", now=now)
            assert conv.amount_inr == Decimal("845.00")
            assert conv.native_currency == "USD"
            assert conv.native_amount == Decimal("10.00")
            assert conv.fx_rate_to_inr == Decimal("84.500000")
            assert conv.fx_source == "test_rbi_ref"

        # List returns snapshots
        r_list = await client.get(
            "/api/v1/admin/pricing/fx-rates?base_currency=USD",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert r_list.status_code == 200
        assert any(row["source_name"] == "test_rbi_ref" for row in r_list.json()["data"])
    finally:
        async with async_session_factory() as session:
            if created_fx_ids:
                await session.execute(delete(FxRateSnapshot).where(FxRateSnapshot.id.in_(created_fx_ids)))
                await session.commit()
        await _cleanup_users([admin_id, stu_id])


# ---------------------------------------------------------------------------
# 4. Exact-Variant Gate, Anomaly (>45%) & Cross-Source Conflict (>5% / stock)
# ---------------------------------------------------------------------------


async def test_normalizer_exact_gate_anomaly_and_conflicts() -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    prov2_id = new_uuid7()
    cfg_id = None
    mapping_id = new_uuid7()
    exact_mapping_id = new_uuid7()
    try:
        async with async_session_factory() as session:
            cfg = (
                await session.execute(select(ProviderConfig).order_by(ProviderConfig.id.asc()).limit(1))
            ).scalar_one()
            cfg_id = cfg.id
            session.add(
                SourceProvenance(
                    id=prov2_id,
                    source_type="official_api",
                    provider_name="t4ca_prov_2",
                )
            )
            # Quarantined probable_match mapping MUST be rejected
            session.add(
                SellerProductMapping(
                    id=mapping_id,
                    provider_config_id=cfg_id,
                    seller_id=seller_id,
                    external_item_id="ext-ambig-1",
                    raw_title="Ambiguous item",
                    match_status="probable_match",
                    candidate_variant_id=var_id,
                    canonical_variant_id=None,
                    raw_payload_hash="a" * 64,
                )
            )
            # Exact-match mapping referencing canonical variant MUST succeed
            session.add(
                SellerProductMapping(
                    id=exact_mapping_id,
                    provider_config_id=cfg_id,
                    seller_id=seller_id,
                    external_item_id="ext-exact-1",
                    raw_title="Exact matched item",
                    match_status="exact_match",
                    candidate_variant_id=var_id,
                    canonical_variant_id=var_id,
                    raw_payload_hash="b" * 64,
                )
            )
            await session.commit()

        now = datetime.now(UTC)
        async with async_session_factory() as session:
            with pytest.raises(OfferNormalizationError):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        mapping_id=mapping_id,
                        seller_id=seller_id,
                        provenance_id=prov_id,
                        source_type="official_api",
                        seller_url="https://seller.example.com/item-1",
                        current_price=Decimal("1000.00"),
                        availability="in_stock",
                        observed_at=now,
                    ),
                    now=now,
                )

            # Insert baseline official offer via exact_match mapping_id
            r1 = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    mapping_id=exact_mapping_id,
                    seller_id=seller_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                    seller_url="https://seller.example.com/item-1",
                    current_price=Decimal("1000.00"),
                    mrp=Decimal("1200.00"),
                    shipping_charge=None,
                    tax_status="excluded",
                    availability="in_stock",
                    observed_at=now - timedelta(hours=2),
                ),
                now=now,
            )
            assert r1.created is True
            assert r1.offer.variant_id == var_id
            assert r1.anomaly_flagged is False
            assert r1.offer.tax_status == "excluded"
            assert r1.offer.tax_included is False
            assert r1.offer.shipping_charge is None

            # Same offer jumps +60% within 24h -> anomaly flagged + conflict logged
            r2 = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    mapping_id=exact_mapping_id,
                    provider_config_id=cfg_id,
                    variant_id=var_id,
                    seller_id=seller_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                    seller_url="https://seller.example.com/item-1",
                    current_price=Decimal("1600.00"),
                    shipping_charge=Decimal("50.00"),
                    tax_status="included",
                    availability="in_stock",
                    observed_at=now - timedelta(hours=1),
                ),
                now=now,
            )
            assert r2.created is False
            assert r2.anomaly_flagged is True
            assert r2.offer.tax_status == "included"
            assert r2.offer.tax_included is True
            assert len(r2.conflict_log_ids) == 1

            # Subsequent minor update (<1%) MUST preserve sticky anomaly_flagged until admin clears it
            r2b = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    mapping_id=exact_mapping_id,
                    provider_config_id=cfg_id,
                    variant_id=var_id,
                    seller_id=seller_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                    seller_url="https://seller.example.com/item-1",
                    current_price=Decimal("1610.00"),
                    shipping_charge=Decimal("50.00"),
                    tax_status="included",
                    availability="in_stock",
                    observed_at=now - timedelta(minutes=30),
                ),
                now=now,
            )
            assert r2b.created is False
            assert r2b.anomaly_flagged is True
            assert r2b.offer.anomaly_flagged is True
            assert len(r2b.conflict_log_ids) == 0

            # Second URL for same variant/seller with >5% diff AND stock mismatch -> both conflicts logged
            r3 = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    mapping_id=exact_mapping_id,
                    provider_config_id=cfg_id,
                    variant_id=var_id,
                    seller_id=seller_id,
                    provenance_id=prov2_id,
                    source_type="official_api",
                    seller_url="https://seller.example.com/item-1-alt",
                    current_price=Decimal("1200.00"),
                    availability="out_of_stock",
                    observed_at=now,
                ),
                now=now,
            )
            assert r3.created is True
            assert len(r3.conflict_log_ids) == 2
            await session.commit()

            types = set(
                (
                    await session.execute(
                        select(OfferConflictLog.conflict_type).where(OfferConflictLog.variant_id == var_id)
                    )
                )
                .scalars()
                .all()
            )
            assert types == {"price_jump_anomaly", "price_disagreement", "stock_disagreement"}
    finally:
        await _cleanup_fixture_catalog(cat_id, prod_id, var_id, [seller_id], [prov_id, prov2_id])


# ---------------------------------------------------------------------------
# 5. GET /variants/{id}/offers Sorting & Route Ordering vs compare-specs
# ---------------------------------------------------------------------------


async def test_variant_offers_endpoint_and_route_ordering(client: AsyncClient) -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    try:
        # Confirm /variants/compare-specs is NOT shadowed by /variants/{variant_id}/offers
        r_cmp = await client.get(f"/api/v1/variants/compare-specs?ids={var_id}")
        assert r_cmp.status_code in (400, 422), r_cmp.text
        assert "not found" not in r_cmp.text.lower() or "variant" in r_cmp.text.lower()

        now = datetime.now(UTC)
        async with async_session_factory() as session:
            map_id, cfg_id = await _mk_exact_mapping(
                session, seller_id=seller_id, variant_id=var_id, external_item_id="ext-sort-1"
            )
            # Offer A: lower base price (800), UNKNOWN shipping
            await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    mapping_id=map_id, provider_config_id=cfg_id,
                    variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                    source_type="official_api", seller_url="https://store.example.com/unknown-ship",
                    current_price=Decimal("800.00"), shipping_charge=None,
                    availability="in_stock", observed_at=now,
                ),
                now=now,
            )
            # Offer B: higher base price (900), CONFIRMED shipping (40) -> TAC 940
            await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    mapping_id=map_id, provider_config_id=cfg_id,
                    variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                    source_type="official_api", seller_url="https://store.example.com/confirmed-ship",
                    current_price=Decimal("900.00"), shipping_charge=Decimal("40.00"),
                    mrp=Decimal("1000.00"), availability="in_stock", observed_at=now,
                ),
                now=now,
            )
            await session.commit()

        res = await client.get(f"/api/v1/variants/{var_id}/offers?sort=tac_asc")
        assert res.status_code == 200, res.text
        rows = res.json()["data"]
        assert len(rows) == 2
        # Confirmed TAC MUST sort before unknown shipping even though 800 < 940!
        assert rows[0]["shipping_unknown"] is False
        assert Decimal(rows[0]["comparable_total_inr"]) == Decimal("940.00")
        assert Decimal(rows[0]["discount_amount_inr"]) == Decimal("100.00")
        assert rows[1]["shipping_unknown"] is True
        assert rows[1]["comparable_total_inr"] is None
        assert Decimal(rows[1]["base_known_cost_inr"]) == Decimal("800.00")
        assert any("unknown shipping" in n.lower() for n in res.json()["meta"]["notices"])
    finally:
        await _cleanup_fixture_catalog(cat_id, prod_id, var_id, [seller_id], [prov_id])


# ---------------------------------------------------------------------------
# 6. Community Reports: RBAC, SSRF, Rate Limit & Official Segregation
# ---------------------------------------------------------------------------


async def test_community_report_rbac_ssrf_segregation_and_ratelimit(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    u_unv_id, _, u_unv_tok = await _mk_user(client, "cr_unv", verification_status="unverified")
    u_exp_id, _, u_exp_tok = await _mk_user(
        client,
        "cr_exp",
        verification_status="email_verified",
        verification_expires_at=datetime.now(UTC) - timedelta(days=1),
    )
    u_ok_id, _, u_ok_tok = await _mk_user(
        client,
        "cr_ok",
        verification_status="email_verified",
        verification_expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    created_seller_ids: list[uuid.UUID] = [seller_id]
    created_prov_ids: list[uuid.UUID] = [prov_id]
    try:
        body = {
            "variant_id": str(var_id),
            "seller_name": "Campus Electronics",
            "seller_url": "https://shop.example.org/board",
            "observed_price_inr": "500.00",
            "tax_status": "included",
            "item_condition": "new",
            "availability": "in_stock",
        }

        # Unauth -> 401
        assert (await client.post("/api/v1/offers/community-report", json=body)).status_code == 401
        # Unverified -> 403
        assert (
            await client.post(
                "/api/v1/offers/community-report",
                json=body,
                headers={"Authorization": f"Bearer {u_unv_tok}"},
            )
        ).status_code == 403
        # Expired verification -> 403
        assert (
            await client.post(
                "/api/v1/offers/community-report",
                json=body,
                headers={"Authorization": f"Bearer {u_exp_tok}"},
            )
        ).status_code == 403

        # SSRF / unsafe URL rejection (zero network calls)
        for bad_url in (
            "http://shop.example.org/board",
            "https://localhost/admin",
            "https://127.0.0.1/secret",
            "https://169.254.169.254/latest/meta-data",
            "https://user:pass@shop.example.org/board",
        ):
            r_bad = await client.post(
                "/api/v1/offers/community-report",
                json={**body, "seller_url": bad_url},
                headers={"Authorization": f"Bearer {u_ok_tok}"},
            )
            assert r_bad.status_code == 400, f"Expected 400 for {bad_url}, got {r_bad.status_code}"

        # Seed an official offer at the EXACT same URL and seller name
        async with async_session_factory() as session:
            off_seller = Seller(
                name="Campus Electronics", seller_type="retailer", domain="shop.example.org"
            )
            session.add(off_seller)
            await session.flush()
            created_seller_ids.append(off_seller.id)
            off_map_id, off_cfg_id = await _mk_exact_mapping(
                session, seller_id=off_seller.id, variant_id=var_id, external_item_id="ext-seg-1"
            )
            official = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    mapping_id=off_map_id,
                    provider_config_id=off_cfg_id,
                    variant_id=var_id,
                    seller_id=off_seller.id,
                    provenance_id=prov_id,
                    source_type="official_api",
                    seller_url="https://shop.example.org/board",
                    current_price=Decimal("1000.00"),
                    availability="in_stock",
                    observed_at=datetime.now(UTC),
                ),
            )
            official_id = official.offer.id
            await session.commit()

        # Submit community report at same URL with 500 vs official 1000 -> segregated + conflict logged!
        r1 = await client.post(
            "/api/v1/offers/community-report",
            json=body,
            headers={"Authorization": f"Bearer {u_ok_tok}"},
        )
        assert r1.status_code == 201, r1.text
        d1 = r1.json()["data"]
        assert d1["price_state"] == "community_verified"
        assert d1["confirmation_count"] == 1
        assert uuid_neq(d1["offer_id"], str(official_id))
        assert d1["conflict_log_id"] is not None

        # Confirm official offer price was NOT overwritten
        async with async_session_factory() as session:
            still_official = await session.get(Offer, official_id)
            assert still_official is not None
            assert still_official.current_price == Decimal("1000.00")
            assert still_official.price_state == "live"
            prov_rows = list(
                (
                    await session.execute(
                        select(SourceProvenance.id).where(SourceProvenance.source_url == body["seller_url"])
                    )
                )
                .scalars()
                .all()
            )
            created_prov_ids.extend(prov_rows)

        # Second agreeing report from the SAME student MUST NOT inflate confirmation_count (C-01)!
        r2 = await client.post(
            "/api/v1/offers/community-report",
            json=body,
            headers={"Authorization": f"Bearer {u_ok_tok}"},
        )
        assert r2.status_code == 201, r2.text
        assert r2.json()["data"]["confirmation_count"] == 1

        # Rate limit enforcement: 5/min fail-closed, rejected 429 MUST NOT pollute Redis ZSET (C-08)
        monkeypatch.setattr(settings, "rate_limit_enabled", True)
        redis = get_redis()
        async for key in redis.scan_iter(match="rl:community_report_*"):
            await redis.delete(key)
        statuses: list[int] = []
        for _ in range(7):
            resp = await client.post(
                "/api/v1/offers/community-report",
                json=body,
                headers={"Authorization": f"Bearer {u_ok_tok}"},
            )
            statuses.append(resp.status_code)
        assert statuses[:5] == [201, 201, 201, 201, 201]
        assert statuses[5:] == [429, 429]
        min_keys = [k async for k in redis.scan_iter(match="rl:community_report_min:*")]
        assert len(min_keys) == 1
        assert await redis.zcard(min_keys[0]) == 5

        async with async_session_factory() as session:
            prov_rows = list(
                (
                    await session.execute(
                        select(SourceProvenance.id).where(SourceProvenance.source_url == body["seller_url"])
                    )
                )
                .scalars()
                .all()
            )
            created_prov_ids.extend(prov_rows)
        async for key in redis.scan_iter(match="rl:community_report_*"):
            await redis.delete(key)
    finally:
        await _cleanup_fixture_catalog(
            cat_id,
            prod_id,
            var_id,
            list(set(created_seller_ids)),
            list(set(created_prov_ids)),
            extra_user_ids=[u_unv_id, u_exp_id, u_ok_id],
        )


def uuid_neq(a: str, b: str) -> bool:
    return uuid.UUID(a) != uuid.UUID(b)


# ---------------------------------------------------------------------------
# 7. Conflict Resolution (RBAC, Concurrency [200,409], Audit & Clear Anomaly)
# ---------------------------------------------------------------------------


async def test_conflict_resolve_rbac_concurrency_and_clear_anomaly(client: AsyncClient) -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    admin_id, _, admin_tok = await _mk_user(client, "cf_admin", role="platform_admin")
    stu_id, _, stu_tok = await _mk_user(client, "cf_stu", role="student")
    try:
        async with async_session_factory() as session:
            offer = Offer(
                variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                offer_url_hash="cfhash" + "0" * 58, seller_url="https://store.example.com/anom",
                current_price=Decimal("2000.00"), price_state="cached", freshness_tier="live_lt_15m",
                last_verified_at=datetime.now(UTC), anomaly_flagged=True,
            )
            session.add(offer)
            await session.flush()
            conflict = OfferConflictLog(
                variant_id=var_id,
                offer_id=offer.id,
                conflict_type="price_jump_anomaly",
                source_a_provenance_id=prov_id,
                value_a={"current_price_inr": "1000.00"},
                value_b={"current_price_inr": "2000.00"},
                delta_pct=Decimal("100.00"),
                resolution_rule="flag_anomaly_pending_review",
                resolved_status="pending_review",
            )
            session.add(conflict)
            await session.commit()
            offer_id = offer.id
            conflict_id = conflict.id

        # Student denied
        r403 = await client.post(
            f"/api/v1/admin/data-quality/conflicts/{conflict_id}/resolve",
            json={"resolved_status": "dismissed"},
            headers={"Authorization": f"Bearer {stu_tok}"},
        )
        assert r403.status_code == 403

        # Concurrent resolve -> exactly one 200 and one 409
        payload = {
            "resolved_status": "dismissed",
            "resolution_note": "Verified flash sale adjustment",
            "clear_offer_anomaly": True,
        }
        headers = {"Authorization": f"Bearer {admin_tok}"}
        r_a, r_b = await asyncio.gather(
            client.post(
                f"/api/v1/admin/data-quality/conflicts/{conflict_id}/resolve",
                json=payload,
                headers=headers,
            ),
            client.post(
                f"/api/v1/admin/data-quality/conflicts/{conflict_id}/resolve",
                json=payload,
                headers=headers,
            ),
        )
        assert sorted([r_a.status_code, r_b.status_code]) == [200, 409]
        winner = r_a if r_a.status_code == 200 else r_b
        assert winner.json()["data"]["value_a"] == {"current_price_inr": "1000.00"}
        assert winner.json()["data"]["value_b"] == {"current_price_inr": "2000.00"}

        async with async_session_factory() as session:
            refreshed_offer = await session.get(Offer, offer_id)
            assert refreshed_offer is not None
            assert refreshed_offer.anomaly_flagged is False
            audit_cnt = int(
                (
                    await session.execute(
                        select(func.count(AuditLog.id)).where(
                            AuditLog.action == "data_quality.conflict_resolved",
                            AuditLog.resource_id == str(conflict_id),
                        )
                    )
                ).scalar_one()
            )
            assert audit_cnt == 1
    finally:
        await _cleanup_fixture_catalog(
            cat_id, prod_id, var_id, [seller_id], [prov_id], extra_user_ids=[admin_id, stu_id]
        )


# ---------------------------------------------------------------------------
# 8. sweep_expired_offers Idempotency, Concurrency & price_history Intact
# ---------------------------------------------------------------------------


async def test_sweep_expired_offers_idempotent_concurrent_preserves_history() -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    try:
        now = datetime.now(UTC)
        async with async_session_factory() as session:
            expired_offer = Offer(
                variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                offer_url_hash="exphash" + "0" * 57, seller_url="https://store.example.com/exp",
                current_price=Decimal("500.00"), price_state="cached", freshness_tier="aging_7d",
                last_verified_at=now - timedelta(days=8),
                expires_at=now - timedelta(minutes=1),
                is_active=True,
            )
            live_offer = Offer(
                variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                offer_url_hash="livehash" + "0" * 56, seller_url="https://store.example.com/live",
                current_price=Decimal("550.00"), price_state="live", freshness_tier="live_lt_15m",
                last_verified_at=now,
                expires_at=now + timedelta(days=7),
                is_active=True,
            )
            hist = PriceHistory(
                variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                amount=Decimal("500.00"), price_state="cached", freshness_tier="aging_7d",
                product_url="https://store.example.com/exp",
                observed_at=now - timedelta(days=8),
            )
            session.add_all([expired_offer, live_offer, hist])
            await session.commit()
            exp_id, live_id, hist_id = expired_offer.id, live_offer.id, hist.id

        # Concurrent sweep sessions (FOR UPDATE SKIP LOCKED)
        async def _run_sweep() -> dict[str, int]:
            async with async_session_factory() as s:
                return await sweep_expired_offers_batch(s, batch_size=100, now=now)

        res1, res2 = await asyncio.gather(_run_sweep(), _run_sweep())
        assert res1["expired_count"] + res2["expired_count"] == 1

        # Third run is idempotent no-op
        res3 = await _run_sweep()
        assert res3["expired_count"] == 0

        async with async_session_factory() as session:
            o_exp = await session.get(Offer, exp_id)
            o_live = await session.get(Offer, live_id)
            ph = await session.get(PriceHistory, hist_id)
            assert o_exp is not None and o_exp.is_active is False and o_exp.price_state == "unavailable"
            assert o_exp.freshness_tier == "unavailable"
            assert o_live is not None and o_live.is_active is True
            assert ph is not None  # price_history NEVER deleted
    finally:
        await _cleanup_fixture_catalog(cat_id, prod_id, var_id, [seller_id], [prov_id])


# ---------------------------------------------------------------------------
# 9. Audit Remediation Regression Tests (C-01 through C-09)
# ---------------------------------------------------------------------------


async def test_c01_c04_community_confirmation_dedup_and_concurrency(client: AsyncClient) -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    u1_id, _, u1_tok = await _mk_user(
        client, "c01_u1", verification_status="email_verified",
        verification_expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    u2_id, _, u2_tok = await _mk_user(
        client, "c01_u2", verification_status="id_verified",
        verification_expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    u3_id, _, u3_tok = await _mk_user(
        client, "c01_u3", verification_status="email_verified",
        verification_expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    tag = uuid.uuid4().hex[:8]
    seller_name = f"Concurrent Shop {tag}"
    seller_url = f"https://concurrent-{tag}.example.org/kit"
    extra_sellers: list[uuid.UUID] = []
    try:
        body = {
            "variant_id": str(var_id),
            "seller_name": seller_name,
            "seller_url": seller_url,
            "observed_price_inr": "1000.00",
            "tax_status": "included",
            "item_condition": "new",
            "availability": "in_stock",
        }
        # 5x concurrent first-insert submissions from SAME student -> zero 500, 1 seller, 1 offer, count=1
        resps = await asyncio.gather(
            *[
                client.post(
                    "/api/v1/offers/community-report",
                    json=body,
                    headers={"Authorization": f"Bearer {u1_tok}"},
                )
                for _ in range(5)
            ]
        )
        assert all(r.status_code == 201 for r in resps), [r.text for r in resps]
        assert all(r.json()["data"]["confirmation_count"] == 1 for r in resps)
        offer_id = uuid.UUID(resps[0].json()["data"]["offer_id"])
        assert all(uuid.UUID(r.json()["data"]["offer_id"]) == offer_id for r in resps)

        # Distinct id_verified student submitting agreeing price (+3% <= 5%) -> count=2
        r_u2 = await client.post(
            "/api/v1/offers/community-report",
            json={**body, "observed_price_inr": "1030.00"},
            headers={"Authorization": f"Bearer {u2_tok}"},
        )
        assert r_u2.status_code == 201, r_u2.text
        assert r_u2.json()["data"]["confirmation_count"] == 2

        # Same second student repeating -> stays 2
        r_u2_dup = await client.post(
            "/api/v1/offers/community-report",
            json={**body, "observed_price_inr": "1010.00"},
            headers={"Authorization": f"Bearer {u2_tok}"},
        )
        assert r_u2_dup.status_code == 201
        assert r_u2_dup.json()["data"]["confirmation_count"] == 2

        # Distinct third student submitting conflicting price (+60% > 5%) -> NO increment, conflict logged
        r_u3 = await client.post(
            "/api/v1/offers/community-report",
            json={**body, "observed_price_inr": "1600.00"},
            headers={"Authorization": f"Bearer {u3_tok}"},
        )
        assert r_u3.status_code == 201, r_u3.text
        d_u3 = r_u3.json()["data"]
        assert d_u3["confirmation_count"] == 2
        assert d_u3["conflict_log_id"] is not None
        assert d_u3["anomaly_flagged"] is True

        async with async_session_factory() as session:
            seller_rows = (
                await session.execute(
                    select(Seller.id).where(func.lower(Seller.name) == seller_name.lower())
                )
            ).scalars().all()
            assert len(seller_rows) == 1
            extra_sellers.extend(seller_rows)
            conf_cnt = int(
                (
                    await session.execute(
                        select(func.count(OfferConfirmation.id)).where(OfferConfirmation.offer_id == offer_id)
                    )
                ).scalar_one()
            )
            assert conf_cnt == 2
            refreshed = await session.get(Offer, offer_id)
            assert refreshed is not None and refreshed.current_price == Decimal("1000.00")

            # Direct DB uniqueness check on offer_confirmations
            with pytest.raises(IntegrityError):
                session.add(
                    OfferConfirmation(
                        offer_id=offer_id,
                        user_id=u1_id,
                        provenance_id=refreshed.provenance_id,
                        reported_price_inr=Decimal("1000.00"),
                    )
                )
                await session.flush()
            await session.rollback()
    finally:
        await _cleanup_fixture_catalog(
            cat_id, prod_id, var_id, [seller_id, *extra_sellers], [prov_id],
            extra_user_ids=[u1_id, u2_id, u3_id],
        )


async def test_c02_decimal_finite_value_rejection() -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    try:
        bad_vals = [Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")]
        for bad in bad_vals:
            with pytest.raises(ValueError):
                ensure_finite_decimal(bad, "x")
            with pytest.raises(ValueError):
                quantize_inr(bad)
            with pytest.raises(ValueError):
                quantize_rate(bad)
            with pytest.raises(OfferNormalizationError):
                compute_discount(bad, Decimal("1000.00"))
            with pytest.raises(OfferNormalizationError):
                compute_discount(Decimal("100.00"), bad)
            with pytest.raises(OfferNormalizationError):
                compute_cost_breakdown(
                    current_price_inr=bad, shipping_charge_inr=None,
                    platform_fee_inr=Decimal("0"), other_charges_inr=Decimal("0"), tax_status="unknown",
                )

        # -0.00 normalizes cleanly to non-negative zero
        assert quantize_inr(Decimal("-0.00")) == Decimal("0.00")

        async with async_session_factory() as session:
            map_id, cfg_id = await _mk_exact_mapping(
                session, seller_id=seller_id, variant_id=var_id, external_item_id="ext-c02"
            )
            await session.commit()
            for bad in bad_vals:
                with pytest.raises(ValueError):
                    await convert_to_inr(session, bad, "INR")
                with pytest.raises(OfferNormalizationError):
                    await normalize_and_upsert_offer(
                        session,
                        NormalizedOfferInput(
                            mapping_id=map_id, provider_config_id=cfg_id,
                            seller_id=seller_id, provenance_id=prov_id,
                            source_type="official_api", seller_url="https://store.example.com/nan",
                            current_price=bad, availability="in_stock",
                        ),
                    )
    finally:
        await _cleanup_fixture_catalog(cat_id, prod_id, var_id, [seller_id], [prov_id])


async def test_c03_commercial_identity_boundary_and_active_product(client: AsyncClient) -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    other_seller_id = new_uuid7()
    u_ok_id, _, u_ok_tok = await _mk_user(
        client, "c03_stu", verification_status="email_verified",
        verification_expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    try:
        async with async_session_factory() as session:
            session.add(
                Seller(id=other_seller_id, name=f"Other {other_seller_id.hex[:6]}", seller_type="retailer")
            )
            await session.flush()
            map_id, cfg_id = await _mk_exact_mapping(
                session, seller_id=seller_id, variant_id=var_id, external_item_id="ext-c03"
            )
            other_cfg = (
                await session.execute(
                    select(ProviderConfig).where(ProviderConfig.id != cfg_id).limit(1)
                )
            ).scalar_one()
            await session.commit()

            # 1. Commercial offer without mapping_id MUST be rejected
            with pytest.raises(OfferNormalizationError, match="mapping_id"):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                        source_type="official_api", seller_url="https://store.example.com/bypass",
                        current_price=Decimal("500.00"), availability="in_stock",
                    ),
                )
            # 2. Seller mismatch on mapping MUST be rejected
            with pytest.raises(OfferNormalizationError, match="seller_id"):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        mapping_id=map_id, provider_config_id=cfg_id,
                        seller_id=other_seller_id, provenance_id=prov_id,
                        source_type="official_api", seller_url="https://store.example.com/wrong-seller",
                        current_price=Decimal("500.00"), availability="in_stock",
                    ),
                )
            # 3. Provider config mismatch MUST be rejected
            with pytest.raises(OfferNormalizationError, match="provider_config_id"):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        mapping_id=map_id, provider_config_id=other_cfg.id,
                        seller_id=seller_id, provenance_id=prov_id,
                        source_type="official_api", seller_url="https://store.example.com/wrong-cfg",
                        current_price=Decimal("500.00"), availability="in_stock",
                    ),
                )
            # 4. Deactivate parent product -> rejected everywhere
            await session.execute(
                text("UPDATE products SET is_active = false WHERE id = :p"), {"p": prod_id}
            )
            await session.commit()
            with pytest.raises(OfferNormalizationError, match="inactive"):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        mapping_id=map_id, provider_config_id=cfg_id,
                        seller_id=seller_id, provenance_id=prov_id,
                        source_type="official_api", seller_url="https://store.example.com/inactive",
                        current_price=Decimal("500.00"), availability="in_stock",
                    ),
                )

        assert (await client.get(f"/api/v1/variants/{var_id}/offers")).status_code == 404
        assert (
            await client.post(
                "/api/v1/offers/community-report",
                json={
                    "variant_id": str(var_id),
                    "seller_name": "Campus Shop",
                    "seller_url": "https://shop.example.org/inactive-item",
                    "observed_price_inr": "500.00",
                },
                headers={"Authorization": f"Bearer {u_ok_tok}"},
            )
        ).status_code == 404
    finally:
        await _cleanup_fixture_catalog(
            cat_id, prod_id, var_id, [seller_id, other_seller_id], [prov_id], extra_user_ids=[u_ok_id]
        )


async def test_c04_concurrent_first_insert_official_offer() -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    try:
        async with async_session_factory() as session:
            map_id, cfg_id = await _mk_exact_mapping(
                session, seller_id=seller_id, variant_id=var_id, external_item_id="ext-c04"
            )
            await session.commit()

        now = datetime.now(UTC)

        async def _insert(idx: int) -> bool:
            async with async_session_factory() as s:
                res = await normalize_and_upsert_offer(
                    s,
                    NormalizedOfferInput(
                        mapping_id=map_id, provider_config_id=cfg_id,
                        seller_id=seller_id, provenance_id=prov_id,
                        source_type="official_api",
                        seller_url="https://store.example.com/race-offer",
                        current_price=Decimal("1000.00") + Decimal(idx),
                        availability="in_stock",
                        observed_at=now + timedelta(seconds=idx),
                    ),
                    now=now + timedelta(seconds=10),
                )
                await s.commit()
                return res.created

        results = await asyncio.gather(*[_insert(i) for i in range(5)])
        assert results.count(True) == 1
        assert results.count(False) == 4
        async with async_session_factory() as session:
            cnt = int(
                (
                    await session.execute(select(func.count(Offer.id)).where(Offer.variant_id == var_id))
                ).scalar_one()
            )
            assert cnt == 1
    finally:
        await _cleanup_fixture_catalog(cat_id, prod_id, var_id, [seller_id], [prov_id])


async def test_c05_fx_future_same_pair_duplicate_and_end_to_end_usd(client: AsyncClient) -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    admin_id, _, admin_tok = await _mk_user(client, "c05_adm", role="platform_admin")
    created_fx: list[uuid.UUID] = []
    try:
        now = datetime.now(UTC)
        # Future-dated snapshot (>5m) rejected in helper AND admin API
        future_snap = FxRateSnapshot(
            base_currency="USD", quote_currency="INR", rate=Decimal("84.000000"),
            source_name="future_test", observed_at=now + timedelta(days=30),
            expires_at=now + timedelta(days=31), is_verified=True,
        )
        assert _is_snapshot_usable(future_snap, now) is False
        r_fut = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "base_currency": "USD", "quote_currency": "INR", "rate": "84.000000",
                "source_name": "fut_api", "observed_at": (now + timedelta(minutes=10)).isoformat(),
                "expires_at": (now + timedelta(days=1)).isoformat(), "is_verified": True,
            },
        )
        assert r_fut.status_code == 400

        # INR/INR rejected
        r_same = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "base_currency": "INR", "quote_currency": "INR", "rate": "1.000000",
                "source_name": "same_pair", "observed_at": now.isoformat(),
                "expires_at": (now + timedelta(days=1)).isoformat(), "is_verified": True,
            },
        )
        assert r_same.status_code == 400

        # Valid USD/INR snapshot; duplicate returns 409
        obs = (now - timedelta(minutes=10)).replace(microsecond=0)
        fx_body = {
            "base_currency": "USD", "quote_currency": "INR", "rate": "85.000000",
            "source_name": "c05_rbi_ref", "observed_at": obs.isoformat(),
            "expires_at": (now + timedelta(hours=12)).isoformat(), "is_verified": True,
        }
        r_ok = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"}, json=fx_body,
        )
        assert r_ok.status_code == 201, r_ok.text
        created_fx.append(uuid.UUID(r_ok.json()["data"]["id"]))
        r_dup = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"}, json=fx_body,
        )
        assert r_dup.status_code == 409
        assert issubclass(FxDuplicateError, ValueError)

        # End-to-end USD offer normalization -> GET /variants/{id}/offers exposes fx_snapshot
        async with async_session_factory() as session:
            map_id, cfg_id = await _mk_exact_mapping(
                session, seller_id=seller_id, variant_id=var_id, external_item_id="ext-c05-usd"
            )
            await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    mapping_id=map_id, provider_config_id=cfg_id,
                    seller_id=seller_id, provenance_id=prov_id,
                    source_type="official_api", seller_url="https://store.example.com/usd-item",
                    current_price=Decimal("10.00"), currency="USD", shipping_charge=Decimal("2.00"),
                    availability="in_stock", observed_at=now,
                ),
                now=now,
            )
            await session.commit()

        res = await client.get(f"/api/v1/variants/{var_id}/offers")
        assert res.status_code == 200
        row = res.json()["data"][0]
        assert Decimal(row["current_price_inr"]) == Decimal("850.00")
        assert Decimal(row["shipping_charge_inr"]) == Decimal("170.00")
        assert Decimal(row["comparable_total_inr"]) == Decimal("1020.00")
        assert row["native_currency"] == "USD"
        assert row["fx_snapshot"]["source_name"] == "c05_rbi_ref"
    finally:
        async with async_session_factory() as session:
            if created_fx:
                await session.execute(delete(FxRateSnapshot).where(FxRateSnapshot.id.in_(created_fx)))
                await session.commit()
        await _cleanup_fixture_catalog(
            cat_id, prod_id, var_id, [seller_id], [prov_id], extra_user_ids=[admin_id]
        )


async def test_c06_conflict_resolution_rules_and_cache_invalidation(client: AsyncClient) -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    admin_id, _, admin_tok = await _mk_user(client, "c06_adm", role="platform_admin")
    headers = {"Authorization": f"Bearer {admin_tok}"}
    try:
        # 404 on unknown conflict
        assert (
            await client.post(
                f"/api/v1/admin/data-quality/conflicts/{new_uuid7()}/resolve",
                json={"resolved_status": "dismissed"}, headers=headers,
            )
        ).status_code == 404

        async with async_session_factory() as session:
            offer = Offer(
                variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                offer_url_hash="c06h" + "0" * 60, seller_url="https://store.example.com/c06",
                current_price=Decimal("2000.00"), price_state="cached", freshness_tier="live_lt_15m",
                last_verified_at=datetime.now(UTC), anomaly_flagged=True,
            )
            session.add(offer)
            await session.flush()
            c1 = OfferConflictLog(
                variant_id=var_id, offer_id=offer.id, conflict_type="price_jump_anomaly",
                source_a_provenance_id=prov_id, value_a={"p": "1000"}, value_b={"p": "2000"},
                delta_pct=Decimal("100.00"), resolution_rule="flag", resolved_status="pending_review",
            )
            c2 = OfferConflictLog(
                variant_id=var_id, offer_id=offer.id, conflict_type="price_jump_anomaly",
                source_a_provenance_id=prov_id, value_a={"p": "2000"}, value_b={"p": "4000"},
                delta_pct=Decimal("100.00"), resolution_rule="flag", resolved_status="pending_review",
            )
            session.add_all([c1, c2])
            await session.commit()
            offer_id, c1_id, c2_id = offer.id, c1.id, c2.id

        # Cannot clear anomaly while confirming conflict
        r_bad = await client.post(
            f"/api/v1/admin/data-quality/conflicts/{c1_id}/resolve",
            json={"resolved_status": "confirmed", "clear_offer_anomaly": True}, headers=headers,
        )
        assert r_bad.status_code == 400

        redis = get_redis()
        await redis.set(f"cache:offers:{var_id}", "stale-payload", ex=60)

        # Dismissing c1 while c2 is still pending keeps anomaly_flagged=True
        r1 = await client.post(
            f"/api/v1/admin/data-quality/conflicts/{c1_id}/resolve",
            json={"resolved_status": "dismissed", "clear_offer_anomaly": True}, headers=headers,
        )
        assert r1.status_code == 200
        async with async_session_factory() as session:
            o1 = await session.get(Offer, offer_id)
            assert o1 is not None and o1.anomaly_flagged is True

        # Dismissing c2 clears anomaly_flagged AND invalidates cache
        r2 = await client.post(
            f"/api/v1/admin/data-quality/conflicts/{c2_id}/resolve",
            json={"resolved_status": "dismissed", "clear_offer_anomaly": True}, headers=headers,
        )
        assert r2.status_code == 200
        async with async_session_factory() as session:
            o2 = await session.get(Offer, offer_id)
            assert o2 is not None and o2.anomaly_flagged is False
        assert await redis.get(f"cache:offers:{var_id}") is None
    finally:
        await _cleanup_fixture_catalog(
            cat_id, prod_id, var_id, [seller_id], [prov_id], extra_user_ids=[admin_id]
        )


async def test_c07_out_of_order_and_expired_peer_exclusion() -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    try:
        now = datetime.now(UTC)
        async with async_session_factory() as session:
            map_id, cfg_id = await _mk_exact_mapping(
                session, seller_id=seller_id, variant_id=var_id, external_item_id="ext-c07"
            )
            # Expired-but-unswept peer offer (is_active=True, expires_at < now)
            session.add(
                Offer(
                    variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                    offer_url_hash="exppeer" + "0" * 57, seller_url="https://store.example.com/old",
                    current_price=Decimal("500.00"), price_state="cached", freshness_tier="aging_7d",
                    last_verified_at=now - timedelta(days=10), expires_at=now - timedelta(hours=1),
                    is_active=True, availability="out_of_stock",
                )
            )
            await session.commit()

            # Insert newer offer -> MUST ignore expired peer (0 conflicts!)
            r_new = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    mapping_id=map_id, provider_config_id=cfg_id,
                    seller_id=seller_id, provenance_id=prov_id,
                    source_type="official_api", seller_url="https://store.example.com/cur",
                    current_price=Decimal("1000.00"), availability="in_stock",
                    observed_at=now,
                ),
                now=now,
            )
            assert len(r_new.conflict_log_ids) == 0

            # Out-of-order older update MUST be ignored without overwriting price or timestamp
            r_stale = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    mapping_id=map_id, provider_config_id=cfg_id,
                    seller_id=seller_id, provenance_id=prov_id,
                    source_type="official_api", seller_url="https://store.example.com/cur",
                    current_price=Decimal("100.00"), availability="out_of_stock",
                    observed_at=now - timedelta(hours=2),
                ),
                now=now,
            )
            assert r_stale.ignored_stale is True
            assert r_stale.offer.current_price == Decimal("1000.00")
            assert r_stale.offer.availability == "in_stock"
            await session.commit()
    finally:
        await _cleanup_fixture_catalog(cat_id, prod_id, var_id, [seller_id], [prov_id])


async def test_c08_extra_forbid_concurrent_ratelimit_and_redis_503(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    admin_id, _, admin_tok = await _mk_user(client, "c08_adm", role="platform_admin")
    stu_id, _, stu_tok = await _mk_user(
        client, "c08_stu", verification_status="email_verified",
        verification_expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    try:
        # extra="forbid" returns 422 on all 4C-A POST payloads
        assert (
            await client.post(
                "/api/v1/offers/community-report",
                headers={"Authorization": f"Bearer {stu_tok}"},
                json={
                    "variant_id": str(var_id), "seller_name": "Shop",
                    "seller_url": "https://shop.example.org/p", "observed_price_inr": "500.00",
                    "unexpected_field": 123,
                },
            )
        ).status_code == 422
        assert (
            await client.post(
                "/api/v1/admin/pricing/fx-rates",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={
                    "base_currency": "USD", "rate": "84.0", "source_name": "rbi",
                    "observed_at": datetime.now(UTC).isoformat(),
                    "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                    "extra_nope": True,
                },
            )
        ).status_code == 422
        assert (
            await client.post(
                f"/api/v1/admin/data-quality/conflicts/{new_uuid7()}/resolve",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"resolved_status": "dismissed", "extra_nope": True},
            )
        ).status_code == 422

        # Concurrent Lua rate-limiter burst: limit=3, 10 concurrent -> exactly 3 allowed, ZCARD == 3
        monkeypatch.setattr(settings, "rate_limit_enabled", True)
        scope = f"c08_burst_{uuid.uuid4().hex[:6]}"
        redis = get_redis()
        async def _try_rl() -> bool:
            try:
                await rate_limit.enforce_rate_limit(
                    scope=scope, identifier="same-user", limit=3, window_seconds=60,
                    fail_closed_on_outage=True,
                )
                return True
            except Exception:
                return False

        outcomes = await asyncio.gather(*[_try_rl() for _ in range(10)])
        assert outcomes.count(True) == 3
        assert outcomes.count(False) == 7
        keys = [k async for k in redis.scan_iter(match=f"rl:{scope}:*")]
        assert len(keys) == 1
        assert await redis.zcard(keys[0]) == 3
        for k in keys:
            await redis.delete(k)

        # Redis outage returns HTTP 503 fail-closed across all 4C-A write routes
        class _BrokenEvalRedis:
            async def eval(self, *args: object) -> None:
                raise RedisConnectionError("Simulated Redis outage")

        monkeypatch.setattr(rate_limit, "get_redis", lambda: _BrokenEvalRedis())
        assert (
            await client.post(
                "/api/v1/offers/community-report",
                headers={"Authorization": f"Bearer {stu_tok}"},
                json={
                    "variant_id": str(var_id), "seller_name": "Shop",
                    "seller_url": "https://shop.example.org/p", "observed_price_inr": "500.00",
                },
            )
        ).status_code == 503
        assert (
            await client.post(
                "/api/v1/admin/pricing/fx-rates",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={
                    "base_currency": "USD", "rate": "84.0", "source_name": "rbi",
                    "observed_at": datetime.now(UTC).isoformat(),
                    "expires_at": (datetime.now(UTC) + timedelta(days=1)).isoformat(),
                },
            )
        ).status_code == 503
        assert (
            await client.post(
                f"/api/v1/admin/data-quality/conflicts/{new_uuid7()}/resolve",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={"resolved_status": "dismissed"},
            )
        ).status_code == 503
    finally:
        await _cleanup_fixture_catalog(
            cat_id, prod_id, var_id, [seller_id], [prov_id], extra_user_ids=[admin_id, stu_id]
        )


async def test_c09_sweep_expired_offers_drains_multiple_batches() -> None:
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    try:
        now = datetime.now(UTC)
        async with async_session_factory() as session:
            # 550 expired offers (must take 2 batches of 500)
            expired_batch = [
                Offer(
                    variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                    offer_url_hash=f"{i:064x}", seller_url=f"https://store.example.com/e/{i}",
                    current_price=Decimal("100.00"), price_state="cached", freshness_tier="aging_7d",
                    last_verified_at=now - timedelta(days=8),
                    expires_at=now - timedelta(minutes=1, seconds=i),
                    is_active=True,
                )
                for i in range(550)
            ]
            null_exp = Offer(
                variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                offer_url_hash="null" + "0" * 60, seller_url="https://store.example.com/null-exp",
                current_price=Decimal("200.00"), price_state="cached", freshness_tier="recent_24h",
                last_verified_at=now, expires_at=None, is_active=True,
            )
            hist = PriceHistory(
                variant_id=var_id, seller_id=seller_id, provenance_id=prov_id,
                amount=Decimal("100.00"), price_state="cached", freshness_tier="aging_7d",
                product_url="https://store.example.com/e/0", observed_at=now - timedelta(days=8),
            )
            session.add_all([*expired_batch, null_exp, hist])
            await session.commit()
            null_id, hist_id = null_exp.id, hist.id

        res = await sweep_expired_offers_drain(batch_size=500, max_batches=10, now=now)
        assert res["expired_count"] == 550
        assert res["batches_processed"] == 2
        assert res["truncated"] is False

        # Second drain is idempotent no-op
        res2 = await sweep_expired_offers_drain(batch_size=500, max_batches=10, now=now)
        assert res2["expired_count"] == 0
        assert res2["batches_processed"] == 0

        async with async_session_factory() as session:
            o_null = await session.get(Offer, null_id)
            assert o_null is not None and o_null.is_active is True
            assert (await session.get(PriceHistory, hist_id)) is not None
    finally:
        await _cleanup_fixture_catalog(cat_id, prod_id, var_id, [seller_id], [prov_id])


# ---------------------------------------------------------------------------
# C-14: Decimal Magnitude Bounds, Sub-Precision FX Rates & Narrow Duplicate Check
# ---------------------------------------------------------------------------


def test_c14_decimal_magnitude_and_sub_precision_bounds() -> None:
    """Verify exact NUMERIC(12,2)/NUMERIC(12,6) ceilings, zero-quantization refusal, and non-finite rejection."""
    # 1. Max valid and just-over-limit INR amounts
    assert quantize_inr(MAX_INR_AMOUNT) == Decimal("9999999999.99")
    assert ensure_finite_decimal(MAX_INR_AMOUNT, "amount_inr", allow_zero=True) == MAX_INR_AMOUNT
    for over_inr in (Decimal("10000000000.00"), Decimal("9999999999.995"), Decimal("1e12")):
        with pytest.raises(ValueError):
            quantize_inr(over_inr)
        with pytest.raises(ValueError):
            ensure_finite_decimal(over_inr, "amount_inr", allow_zero=True)

    # Combined sum overflow in compute_cost_breakdown (base_known + shipping > MAX_INR_AMOUNT)
    with pytest.raises(OfferNormalizationError):
        compute_cost_breakdown(
            current_price_inr=MAX_INR_AMOUNT,
            shipping_charge_inr=Decimal("0.00"),
            platform_fee_inr=Decimal("1.00"),
            other_charges_inr=Decimal("0.00"),
            tax_status="included",
        )
    with pytest.raises(OfferNormalizationError):
        compute_cost_breakdown(
            current_price_inr=MAX_INR_AMOUNT,
            shipping_charge_inr=Decimal("1.00"),
            platform_fee_inr=Decimal("0.00"),
            other_charges_inr=Decimal("0.00"),
            tax_status="included",
        )
    # compute_discount over-limit rejection
    with pytest.raises(OfferNormalizationError):
        compute_discount(Decimal("100.00"), Decimal("1e30"))

    # 2. Max valid and just-over-limit FX rates
    assert quantize_rate(MAX_FX_RATE) == Decimal("999999.999999")
    for over_rate in (Decimal("1000000.000000"), Decimal("999999.9999995")):
        with pytest.raises(ValueError):
            quantize_rate(over_rate)

    # 3. Very large finite values rejected cleanly as ValueError / OfferNormalizationError (never InvalidOperation)
    for huge in (Decimal("1e30"), Decimal("1e100")):
        with pytest.raises(ValueError):
            quantize_inr(huge)
        with pytest.raises(ValueError):
            quantize_rate(huge)
        with pytest.raises(OfferNormalizationError):
            compute_cost_breakdown(
                current_price_inr=huge,
                shipping_charge_inr=None,
                platform_fee_inr=Decimal("0.00"),
                other_charges_inr=Decimal("0.00"),
                tax_status="unknown",
            )
        with pytest.raises(OfferNormalizationError):
            compute_discount(huge, Decimal("100.00"))

    # 4. Smallest valid positive FX rates accepted; sub-precision zero-quantizing rates rejected
    assert quantize_rate(MIN_FX_RATE) == Decimal("0.000001")
    # ROUND_HALF_UP: 0.0000005 rounds up to 0.000001 (strictly positive)
    assert quantize_rate(Decimal("0.0000005")) == Decimal("0.000001")
    for tiny in (Decimal("0.0000004"), Decimal("0.0000001"), Decimal("1e-20")):
        with pytest.raises(ValueError, match="quantizes to zero"):
            quantize_rate(tiny)

    # 5. NaN, sNaN, +Infinity, -Infinity rejected across all boundaries
    for bad in (Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")):
        with pytest.raises(ValueError):
            ensure_finite_decimal(bad, "x", allow_zero=True)
        with pytest.raises(ValueError):
            quantize_inr(bad)
        with pytest.raises(ValueError):
            quantize_rate(bad)
        with pytest.raises(OfferNormalizationError):
            compute_discount(Decimal("100.00"), bad)
        with pytest.raises(OfferNormalizationError):
            compute_cost_breakdown(
                current_price_inr=bad,
                shipping_charge_inr=None,
                platform_fee_inr=Decimal("0.00"),
                other_charges_inr=Decimal("0.00"),
                tax_status="unknown",
            )


async def test_c14_fx_snapshot_validation_duplicate_vs_other_constraint(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Sub-precision/over-limit FX rejected pre-DB; duplicate->409; unrelated constraint->400 (NOT 409)."""
    admin_id, _, admin_tok = await _mk_user(client, "c14adm", role="platform_admin")
    fx_ids: list[uuid.UUID] = []
    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    try:
        now = datetime.now(UTC)
        obs = (now - timedelta(minutes=10)).isoformat()
        exp = (now + timedelta(days=2)).isoformat()
        src = f"c14_src_{uuid.uuid4().hex[:6]}"

        # Sub-precision zero-quantizing FX rate rejected via API (400) with zero DB row written
        r_tiny = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "base_currency": "USD",
                "quote_currency": "INR",
                "rate": "0.0000001",
                "source_name": src,
                "observed_at": obs,
                "expires_at": exp,
                "is_verified": True,
            },
        )
        assert r_tiny.status_code == 400, r_tiny.text
        assert "quantizes to zero" in r_tiny.text

        # Over-limit FX rate rejected via API (422 from Pydantic bound)
        r_over = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "base_currency": "USD",
                "quote_currency": "INR",
                "rate": "1000000.000000",
                "source_name": src,
                "observed_at": obs,
                "expires_at": exp,
                "is_verified": True,
            },
        )
        assert r_over.status_code == 422, r_over.text

        # Valid USD/INR snapshot succeeds (201) and converts cleanly with ROUND_HALF_UP
        r_ok = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "base_currency": "USD",
                "quote_currency": "INR",
                "rate": "84.123456",
                "source_name": src,
                "observed_at": obs,
                "expires_at": exp,
                "is_verified": True,
            },
        )
        assert r_ok.status_code == 201, r_ok.text
        fx_ids.append(uuid.UUID(r_ok.json()["data"]["id"]))

        # Genuine duplicate snapshot -> HTTP 409 (uq_fx_rate_snapshots_pair_source_ts)
        r_dup = await client.post(
            "/api/v1/admin/pricing/fx-rates",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={
                "base_currency": "USD",
                "quote_currency": "INR",
                "rate": "84.123456",
                "source_name": src,
                "observed_at": obs,
                "expires_at": exp,
                "is_verified": True,
            },
        )
        assert r_dup.status_code == 409, r_dup.text

        # Verify valid USD -> INR conversion + converted INR overflow refusal before DB write
        async with async_session_factory() as session:
            snap_obj = await session.get(FxRateSnapshot, fx_ids[0])
            assert snap_obj is not None
            conv = await convert_to_inr(
                session, Decimal("10.00"), "USD", snapshot=snap_obj, now=now
            )
            assert conv.amount_inr == Decimal("841.23")
            assert conv.fx_rate_to_inr == Decimal("84.123456")

            # Overflow after multiplication: 200,000,000 * 84.123456 > 9,999,999,999.99
            with pytest.raises(ValueError, match="out of supported range"):
                await convert_to_inr(
                    session, Decimal("200000000.00"), "USD", snapshot=snap_obj, now=now
                )

            # Sub-precision in-memory snapshot is unusable and rejected by convert_to_inr
            tiny_snap = FxRateSnapshot(
                id=new_uuid7(),
                base_currency="USD",
                quote_currency="INR",
                rate=Decimal("0.0000001"),
                source_name="bad_tiny",
                observed_at=now - timedelta(minutes=1),
                expires_at=now + timedelta(days=1),
                is_verified=True,
            )
            assert _is_snapshot_usable(tiny_snap, now) is False
            with pytest.raises(FxUnavailableError):
                await convert_to_inr(session, Decimal("10.00"), "USD", snapshot=tiny_snap, now=now)

            # Unrelated offer normalization overflow rejected BEFORE DB write
            mapping_id, pcfg_id = await _mk_exact_mapping(
                session, seller_id=seller_id, variant_id=var_id, external_item_id=f"c14-{uuid.uuid4().hex[:6]}"
            )
            with pytest.raises(OfferNormalizationError):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        seller_id=seller_id,
                        provenance_id=prov_id,
                        provider_config_id=pcfg_id,
                        mapping_id=mapping_id,
                        source_type="official_api",
                        seller_url="https://store.example.com/c14-overflow",
                        current_price=Decimal("200000000.00"),
                        currency="USD",
                        observed_at=now,
                    ),
                    now=now,
                )
            # Zero offer rows persisted
            offer_cnt_stmt = select(func.count(Offer.id)).where(Offer.variant_id == var_id)
            offer_cnt = int((await session.execute(offer_cnt_stmt)).scalar_one())
            assert offer_cnt == 0
            await session.rollback()

            # Unrelated IntegrityError (CHECK constraint) MUST raise ValueError, NOT FxDuplicateError
            admin_user = await session.get(User, admin_id)
            assert admin_user is not None

            async def _fake_check_failure() -> None:
                raise IntegrityError(
                    statement="INSERT INTO fx_rate_snapshots ...",
                    params={},
                    orig=Exception('new row violates check constraint "ck_fx_rate_snapshots_positive_rate"'),
                )

            with monkeypatch.context() as mp:
                mp.setattr(session, "flush", _fake_check_failure)
                with pytest.raises(ValueError, match="ck_fx_rate_snapshots_positive_rate") as exc_info:
                    await admin_create_fx_snapshot(
                        session,
                        admin_user=admin_user,
                        base_currency="EUR",
                        quote_currency="INR",
                        rate=Decimal("90.000000"),
                        source_name=f"{src}_chk",
                        source_url=None,
                        observed_at=now - timedelta(minutes=5),
                        expires_at=now + timedelta(days=1),
                        is_verified=True,
                    )
                assert not isinstance(exc_info.value, FxDuplicateError)

        # Re-verify real unrelated DB constraint via API -> 400 (NOT 409) using scoped monkeypatch
        from sqlalchemy.ext.asyncio import AsyncSession

        async def _check_err_flush(self: AsyncSession, objects: object = None) -> None:
            raise IntegrityError(
                statement="INSERT INTO fx_rate_snapshots ...",
                params={},
                orig=Exception('new row violates check constraint "ck_fx_rate_snapshots_expiry_after_obs"'),
            )

        with monkeypatch.context() as mp:
            mp.setattr(AsyncSession, "flush", _check_err_flush)
            r_chk = await client.post(
                "/api/v1/admin/pricing/fx-rates",
                headers={"Authorization": f"Bearer {admin_tok}"},
                json={
                    "base_currency": "GBP",
                    "quote_currency": "INR",
                    "rate": "105.000000",
                    "source_name": f"{src}_api_chk",
                    "observed_at": obs,
                    "expires_at": exp,
                    "is_verified": True,
                },
            )
        assert r_chk.status_code == 400, r_chk.text
        assert "ck_fx_rate_snapshots_expiry_after_obs" in r_chk.text

        # Confirm only the single valid snapshot exists
        async with async_session_factory() as session:
            rows = list(
                (
                    await session.execute(
                        select(FxRateSnapshot).where(FxRateSnapshot.source_name.like(f"{src}%"))
                    )
                )
                .scalars()
                .all()
            )
            assert len(rows) == 1
    finally:
        if fx_ids:
            async with async_session_factory() as session:
                await session.execute(delete(FxRateSnapshot).where(FxRateSnapshot.id.in_(fx_ids)))
                await session.commit()
        await _cleanup_fixture_catalog(
            cat_id, prod_id, var_id, [seller_id], [prov_id], extra_user_ids=[admin_id]
        )


# ---------------------------------------------------------------------------
# CB-01: Sub-Paisa Positive INR Post-Quantization Validation
# ---------------------------------------------------------------------------


async def test_cb01_sub_paisa_inr_validation_and_zero_preservation(client: AsyncClient) -> None:
    """Reject sub-paisa INR inputs when allow_zero=False; preserve valid 0.00 and ROUND_HALF_UP."""
    # Unit checks: allow_zero=False vs allow_zero=True
    for tiny in (Decimal("0.001"), Decimal("0.004")):
        with pytest.raises(ValueError, match="quantizes to zero"):
            quantize_inr(tiny, allow_zero=False)
        assert quantize_inr(tiny, allow_zero=True) == Decimal("0.00")

    assert quantize_inr(Decimal("0.005"), allow_zero=False) == Decimal("0.01")
    assert quantize_inr(Decimal("0.01"), allow_zero=False) == Decimal("0.01")
    assert quantize_inr(Decimal("0"), allow_zero=True) == Decimal("0.00")
    assert quantize_inr(Decimal("-0"), allow_zero=True) == Decimal("0.00")

    for invalid in (
        Decimal("0"),
        Decimal("-0"),
        Decimal("-0.01"),
        Decimal("NaN"),
        Decimal("sNaN"),
        Decimal("Infinity"),
        Decimal("-Infinity"),
        MAX_INR_AMOUNT + Decimal("0.01"),
    ):
        with pytest.raises(ValueError):
            quantize_inr(invalid, allow_zero=False)

    cat_id, prod_id, var_id, seller_id, prov_id = await _create_fixture_catalog()
    stu_id, _, stu_tok = await _mk_user(
        client,
        "cb01stu",
        role="student",
        verification_status="email_verified",
        verification_expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    extra_seller_ids: list[uuid.UUID] = []
    extra_prov_ids: list[uuid.UUID] = []
    redis = get_redis()
    try:
        # /compare rejects sub-paisa budgets (400) and writes ZERO Redis cache keys
        for bad_budget in ("0.001", "0.004"):
            r_cmp = await client.get(f"/api/v1/variants/{var_id}/compare?budget_cap_inr={bad_budget}")
            assert r_cmp.status_code == 400, r_cmp.text
            assert "quantizes to zero" in r_cmp.text
        assert [str(k) async for k in redis.scan_iter(match=f"cache:compare:{var_id}:*")] == []

        # 0.005 rounds half-up to 0.01 and succeeds cleanly
        r_cmp_ok = await client.get(f"/api/v1/variants/{var_id}/compare?budget_cap_inr=0.005")
        assert r_cmp_ok.status_code == 200, r_cmp_ok.text

        # community-report rejects sub-paisa observed_price_inr and mrp_inr with 422 (never 500)
        tag = uuid.uuid4().hex[:6]
        for bad_payload in (
            {
                "variant_id": str(var_id),
                "seller_name": f"CB01 Bad {tag}",
                "seller_url": f"https://cb01-{tag}.example.org/p1",
                "observed_price_inr": "0.001",
            },
            {
                "variant_id": str(var_id),
                "seller_name": f"CB01 Bad {tag}",
                "seller_url": f"https://cb01-{tag}.example.org/p2",
                "observed_price_inr": "0.004",
            },
            {
                "variant_id": str(var_id),
                "seller_name": f"CB01 Bad {tag}",
                "seller_url": f"https://cb01-{tag}.example.org/p3",
                "observed_price_inr": "100.00",
                "mrp_inr": "0.004",
            },
        ):
            r_bad = await client.post(
                "/api/v1/offers/community-report",
                headers={"Authorization": f"Bearer {stu_tok}"},
                json=bad_payload,
            )
            assert r_bad.status_code == 422, r_bad.text
            assert "quantizes to zero" in r_bad.text

        # Verify zero offers/confirmations/sellers/provenances created by rejected reports
        async with async_session_factory() as session:
            assert (
                await session.execute(select(func.count(Offer.id)).where(Offer.variant_id == var_id))
            ).scalar_one() == 0
            assert (
                await session.execute(
                    select(func.count(Seller.id)).where(Seller.name == f"CB01 Bad {tag}")
                )
            ).scalar_one() == 0

        # Valid 0.005 price (rounds to 0.01) + legitimate 0.00 shipping succeeds (201)
        r_ok = await client.post(
            "/api/v1/offers/community-report",
            headers={"Authorization": f"Bearer {stu_tok}"},
            json={
                "variant_id": str(var_id),
                "seller_name": f"CB01 Good {tag}",
                "seller_url": f"https://cb01-{tag}.example.org/good",
                "observed_price_inr": "0.005",
                "shipping_charge_inr": "0.00",
                "tax_status": "included",
                "item_condition": "new",
                "availability": "in_stock",
            },
        )
        assert r_ok.status_code == 201, r_ok.text
        created_offer_id = uuid.UUID(r_ok.json()["data"]["offer_id"])

        async with async_session_factory() as session:
            o = await session.get(Offer, created_offer_id)
            assert o is not None
            assert o.current_price == Decimal("0.01")
            assert o.shipping_charge == Decimal("0.00")
            extra_seller_ids.append(o.seller_id)
            extra_prov_ids.append(o.provenance_id)

            # Direct DB CHECK constraint protection on offer_confirmations.reported_price_inr > 0
            with pytest.raises(IntegrityError):
                async with session.begin_nested():
                    session.add(
                        OfferConfirmation(
                            id=new_uuid7(),
                            offer_id=created_offer_id,
                            user_id=stu_id,
                            provenance_id=o.provenance_id,
                            reported_price_inr=Decimal("0.00"),
                        )
                    )
                    await session.flush()
            await session.rollback()
    finally:
        keys = [str(k) async for k in redis.scan_iter(match=f"cache:compare:{var_id}*")]
        if keys:
            await redis.delete(*keys)
        await _cleanup_fixture_catalog(
            cat_id,
            prod_id,
            var_id,
            [seller_id, *extra_seller_ids],
            [prov_id, *extra_prov_ids],
            extra_user_ids=[stu_id],
        )


def test_cb06_discount_quantized_rounding_and_edge_cases() -> None:
    """CB-06: compute_discount compares after 2dp quantization; zero/negative discounts return (None, None)."""
    # Sub-paisa differences rounding to zero discount -> (None, None)
    assert compute_discount(Decimal("100.00"), Decimal("100.004")) == compute_discount(
        Decimal("100.00"), Decimal("100.00")
    )
    res_sub = compute_discount(Decimal("100.00"), Decimal("100.004"))
    assert res_sub.discount_amount_inr is None
    assert res_sub.discount_pct is None

    # Sub-paisa difference rounding half-up to 0.01 -> valid positive discount
    res_up = compute_discount(Decimal("100.00"), Decimal("100.005"))
    assert res_up.discount_amount_inr == Decimal("0.01")
    assert res_up.discount_pct == Decimal("0.01")

    # Exact equality & MRP < price -> (None, None)
    res_eq = compute_discount(Decimal("500.00"), Decimal("500.00"))
    assert res_eq.discount_amount_inr is None and res_eq.discount_pct is None
    res_lt = compute_discount(Decimal("500.00"), Decimal("499.99"))
    assert res_lt.discount_amount_inr is None and res_lt.discount_pct is None

    # Ordinary positive discount preserved
    res_ord = compute_discount(Decimal("750.00"), Decimal("1000.00"))
    assert res_ord.discount_amount_inr == Decimal("250.00")
    assert res_ord.discount_pct == Decimal("25.00")

    # Invalid values rejected
    for bad in (Decimal("-1.00"), Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity")):
        with pytest.raises(OfferNormalizationError):
            compute_discount(Decimal("100.00"), bad)
        with pytest.raises(OfferNormalizationError):
            compute_discount(bad, Decimal("100.00"))
