"""Phase 4C-A test suite: Migration 0005 constraints, FX, normalizer, offers, community reports,
conflict resolution, and expired-offer sweep.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, func, select, text
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.redis import close_redis, get_redis
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import Product, ProductCategory, ProductVariant, SellerProductMapping
from app.modules.pricing.fx import (
    FxUnavailableError,
    convert_to_inr,
    quantize_inr,
)
from app.modules.pricing.models import (
    FxRateSnapshot,
    Offer,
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
from app.modules.pricing.service import sweep_expired_offers_batch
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
        if prov_ids:
            await session.execute(delete(SourceProvenance).where(SourceProvenance.id.in_(prov_ids)))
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
            # Offer A: lower base price (800), UNKNOWN shipping
            await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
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
            official = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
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

        # Second report increments confirmation_count
        r2 = await client.post(
            "/api/v1/offers/community-report",
            json=body,
            headers={"Authorization": f"Bearer {u_ok_tok}"},
        )
        assert r2.status_code == 201, r2.text
        assert r2.json()["data"]["confirmation_count"] == 2

        # Rate limit enforcement: 5/min fail-closed
        monkeypatch.setattr(settings, "rate_limit_enabled", True)
        redis = get_redis()
        # Flush any prior test rl keys for this user cleanly
        async for key in redis.scan_iter(match="rl:community_report_*"):
            await redis.delete(key)
        statuses: list[int] = []
        for _ in range(6):
            resp = await client.post(
                "/api/v1/offers/community-report",
                json=body,
                headers={"Authorization": f"Bearer {u_ok_tok}"},
            )
            statuses.append(resp.status_code)
        assert statuses[:5] == [201, 201, 201, 201, 201]
        assert statuses[5] == 429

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
