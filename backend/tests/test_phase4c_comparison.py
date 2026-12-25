"""Phase 4C-B test suite: deterministic four-winner comparison engine, dynamic weight renormalization,
explanations, Redis comparison cache, freshness transitions, PostgreSQL fallback, and API validation.

Covers all 22 required test areas using real PostgreSQL and Redis where applicable.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import delete, select, text

from app.core import rate_limit
from app.core.config import settings
from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.redis import close_redis, get_redis
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import Product, ProductCategory, ProductVariant, SellerProductMapping
from app.modules.pricing import service as pricing_service
from app.modules.pricing.comparison import (
    BASE_WEIGHTS,
    CachedOfferSnapshot,
    evaluate_variant_comparison,
    score_offer_best_value,
)
from app.modules.pricing.fx import MAX_INR_AMOUNT
from app.modules.pricing.models import (
    Offer,
    OfferConfirmation,
    OfferConflictLog,
    PriceHistory,
    ProviderConfig,
    Seller,
)
from app.modules.pricing.normalizer import NormalizedOfferInput
from app.modules.pricing.schemas import OfferDTO, OfferSellerDTO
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
    return uid, str(login.json()["data"]["access_token"])


async def _create_variant_fixture() -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    tag = uuid.uuid4().hex[:8]
    cat_id, prod_id, var_id = new_uuid7(), new_uuid7(), new_uuid7()
    async with async_session_factory() as session:
        session.add(ProductCategory(id=cat_id, slug=f"t4cb-cat-{tag}", name=f"Test4CB {tag}"))
        await session.flush()
        session.add(
            Product(
                id=prod_id,
                category_id=cat_id,
                slug=f"t4cb-prod-{tag}",
                title=f"Test4CB Product {tag}",
                is_demo_seed=True,
                is_active=True,
            )
        )
        await session.flush()
        session.add(
            ProductVariant(
                id=var_id,
                product_id=prod_id,
                sku_fingerprint=f"t4cb-fp-{var_id.hex}",
                variant_label="Standard Edition",
                is_demo_seed=True,
            )
        )
        await session.commit()
    return cat_id, prod_id, var_id


async def _clear_variant_redis_keys(var_id: uuid.UUID) -> None:
    try:
        redis = get_redis()
        keys: list[str] = []
        async for k in redis.scan_iter(match=f"cache:compare:{var_id}*"):
            keys.append(str(k))
        async for k in redis.scan_iter(match=f"lock:compare:{var_id}*"):
            keys.append(str(k))
        async for k in redis.scan_iter(match=f"cache:offers:{var_id}*"):
            keys.append(str(k))
        if keys:
            await redis.delete(*keys)
    except Exception:
        pass


async def _cleanup_fixture(
    cat_id: uuid.UUID,
    prod_id: uuid.UUID,
    var_id: uuid.UUID,
    seller_ids: list[uuid.UUID],
    prov_ids: list[uuid.UUID],
    *,
    user_ids: list[uuid.UUID] | None = None,
) -> None:
    await _clear_variant_redis_keys(var_id)
    async with async_session_factory() as session:
        # Also sweep any community-created sellers/provenances tied to this variant
        offer_rows = (
            await session.execute(
                select(Offer.id, Offer.seller_id, Offer.provenance_id).where(Offer.variant_id == var_id)
            )
        ).all()
        extra_seller_ids = {r[1] for r in offer_rows}
        extra_prov_ids = {r[2] for r in offer_rows}
        offer_ids = [r[0] for r in offer_rows]

        conflict_prov_rows = (
            await session.execute(
                select(
                    OfferConflictLog.source_a_provenance_id,
                    OfferConflictLog.source_b_provenance_id,
                ).where(OfferConflictLog.variant_id == var_id)
            )
        ).all()
        for a, b in conflict_prov_rows:
            if a is not None:
                extra_prov_ids.add(a)
            if b is not None:
                extra_prov_ids.add(b)

        if offer_ids:
            conf_provs = (
                await session.execute(
                    select(OfferConfirmation.provenance_id).where(OfferConfirmation.offer_id.in_(offer_ids))
                )
            ).scalars().all()
            extra_prov_ids.update(conf_provs)
            await session.execute(delete(OfferConfirmation).where(OfferConfirmation.offer_id.in_(offer_ids)))

        await session.execute(delete(OfferConflictLog).where(OfferConflictLog.variant_id == var_id))
        await session.execute(delete(PriceHistory).where(PriceHistory.variant_id == var_id))
        await session.execute(delete(Offer).where(Offer.variant_id == var_id))
        await session.execute(
            delete(SellerProductMapping).where(SellerProductMapping.canonical_variant_id == var_id)
        )
        all_provs = set(prov_ids) | extra_prov_ids
        if all_provs:
            await session.execute(delete(SourceProvenance).where(SourceProvenance.id.in_(all_provs)))
        all_sellers = set(seller_ids) | extra_seller_ids
        if all_sellers:
            await session.execute(delete(Seller).where(Seller.id.in_(all_sellers)))
        await session.execute(delete(ProductVariant).where(ProductVariant.id == var_id))
        await session.execute(delete(Product).where(Product.id == prod_id))
        await session.execute(delete(ProductCategory).where(ProductCategory.id == cat_id))
        if user_ids:
            await session.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(user_ids)))
            await session.execute(delete(User).where(User.id.in_(user_ids)))
        await session.commit()


async def _add_seller_offer(
    *,
    var_id: uuid.UUID,
    seller_name: str,
    current_price: Decimal,
    shipping_charge: Decimal | None,
    platform_fee: Decimal = Decimal("0.00"),
    other_charges: Decimal = Decimal("0.00"),
    tax_status: str = "included",
    item_condition: str = "new",
    availability: str = "in_stock",
    reliability_score: Decimal | None = None,
    reliability_evidence_basis: str | None = None,
    return_policy_days: int | None = None,
    last_verified_at: datetime | None = None,
    expires_at: datetime | None = None,
    source_type: str = "official_api",
    anomaly_flagged: bool = False,
    provider_config_id: uuid.UUID | None = None,
    offer_id: uuid.UUID | None = None,
) -> tuple[uuid.UUID, uuid.UUID, uuid.UUID]:
    now = datetime.now(UTC)
    verified = last_verified_at if last_verified_at is not None else now
    exp = expires_at if expires_at is not None else (verified + timedelta(days=7))
    seller_id = new_uuid7()
    prov_id = new_uuid7()
    oid = offer_id if offer_id is not None else new_uuid7()
    tag = uuid.uuid4().hex[:8]
    async with async_session_factory() as session:
        session.add(
            Seller(
                id=seller_id,
                name=seller_name,
                seller_type="distributor",
                domain=f"{tag}.example.com",
                reliability_score=reliability_score,
                reliability_evidence_basis=reliability_evidence_basis,
                reliability_verified_at=now if reliability_evidence_basis else None,
                return_policy_days=return_policy_days,
            )
        )
        session.add(
            SourceProvenance(
                id=prov_id,
                source_type=source_type,
                provider_name=f"prov_{tag}",
                fetched_at=verified,
            )
        )
        await session.flush()
        session.add(
            Offer(
                id=oid,
                variant_id=var_id,
                seller_id=seller_id,
                provenance_id=prov_id,
                provider_config_id=provider_config_id,
                offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                seller_url=f"https://{tag}.example.com/item",
                current_price=current_price,
                shipping_charge=shipping_charge,
                platform_fee=platform_fee,
                other_charges=other_charges,
                currency="INR",
                native_price=current_price,
                native_currency="INR",
                availability=availability,
                price_state="live" if (now - verified) <= timedelta(minutes=15) else "cached",
                freshness_tier="live_lt_15m" if (now - verified) <= timedelta(minutes=15) else "recent_24h",
                last_verified_at=verified,
                expires_at=exp,
                item_condition=item_condition,
                tax_included=(tax_status == "included"),
                tax_status=tax_status,
                is_active=True,
                anomaly_flagged=anomaly_flagged,
            )
        )
        await session.commit()
    return oid, seller_id, prov_id


def _mk_snap(
    *,
    var_id: uuid.UUID,
    seller_name: str,
    current_price: Decimal,
    shipping_charge: Decimal | None,
    platform_fee: Decimal = Decimal("0.00"),
    tax_status: str = "included",
    item_condition: str = "new",
    availability: str = "in_stock",
    reliability_score: Decimal | None = None,
    reliability_evidence_basis: str | None = None,
    return_policy_days: int | None = None,
    age: timedelta = timedelta(minutes=2),
    expires_in: timedelta | None = timedelta(days=7),
    source_type: str = "official_api",
    live_ttl_minutes: int = 15,
    anomaly_flagged: bool = False,
    now: datetime,
    offer_id: uuid.UUID | None = None,
) -> CachedOfferSnapshot:
    verified = now - age
    return CachedOfferSnapshot(
        id=offer_id or new_uuid7(),
        variant_id=var_id,
        seller_id=new_uuid7(),
        seller_name=seller_name,
        seller_type="distributor",
        reliability_score=reliability_score,
        reliability_evidence_basis=reliability_evidence_basis,
        return_policy_days=return_policy_days,
        current_price=current_price,
        shipping_charge=shipping_charge,
        platform_fee=platform_fee,
        tax_status=tax_status,
        item_condition=item_condition,
        availability=availability,
        is_active=True,
        anomaly_flagged=anomaly_flagged,
        seller_url=f"https://example.com/{uuid.uuid4().hex}",
        last_verified_at=verified,
        expires_at=(now + expires_in) if expires_in is not None else None,
        source_type=source_type,
        provider_live_ttl_minutes=live_ttl_minutes,
    )


# ---------------------------------------------------------------------------
# Pure Deterministic Unit Tests (Areas 1-17)
# ---------------------------------------------------------------------------


def test_dynamic_weight_renormalization_worked_example_and_missing_criteria() -> None:
    """Matches PHASE_4C_COMPARISON_ALGORITHM.md §4 worked example (NO 0.50 imputation)."""
    now = datetime(2026, 12, 25, 8, 0, 0, tzinfo=UTC)
    var_id = new_uuid7()

    # Offer A: unrated, no return policy, shipping unknown, base=400, live_lt_15m, in_stock
    snap_a = _mk_snap(
        var_id=var_id,
        seller_name="Seller A",
        current_price=Decimal("400.00"),
        shipping_charge=None,
        reliability_score=None,
        reliability_evidence_basis=None,
        return_policy_days=None,
        age=timedelta(minutes=2),
        now=now,
    )
    # Offer B: verified 0.900, 10d return, shipping=50, base=420, comparable_total=470, recent_24h
    snap_b = _mk_snap(
        var_id=var_id,
        seller_name="Seller B",
        current_price=Decimal("420.00"),
        shipping_charge=Decimal("50.00"),
        reliability_score=Decimal("0.900"),
        reliability_evidence_basis="audited_fulfillment_2026",
        return_policy_days=10,
        age=timedelta(hours=2),
        now=now,
    )
    # Offer C: refurbished 300 -> strictly segregated
    snap_c = _mk_snap(
        var_id=var_id,
        seller_name="Seller C Refurb",
        current_price=Decimal("300.00"),
        shipping_charge=Decimal("0.00"),
        item_condition="refurbished",
        now=now,
    )

    res = evaluate_variant_comparison(
        var_id, [snap_a, snap_b, snap_c], budget_cap_inr=Decimal("500.00"), now=now
    )
    assert res.weights_used == BASE_WEIGHTS
    assert len(res.active_new_offers) == 2
    assert len(res.refurbished_and_used) == 1
    assert res.refurbished_and_used[0].seller.name == "Seller C Refurb"

    # Offer A excluded from cheapest & confirmed within_budget; surfaced in lowest_base_price_unconfirmed
    assert res.winners.cheapest is not None
    assert res.winners.cheapest.offer.id == snap_b.id
    assert res.winners.cheapest.offer.comparable_total_inr == Decimal("470.00")
    assert res.lowest_base_price_unconfirmed_shipping is not None
    assert res.lowest_base_price_unconfirmed_shipping.id == snap_a.id
    assert res.lowest_base_price_unconfirmed_shipping.comparable_total_inr is None
    assert res.lowest_base_price_unconfirmed_shipping.shipping_unknown is True

    # Offer A wins best_value with 65% coverage and exact renormalized weights (NO 0.50 imputation!)
    assert res.winners.best_value is not None
    bv = res.winners.best_value
    assert bv.offer.id == snap_a.id
    assert bv.evidence_coverage_pct == 65
    assert bv.score_int == 94
    assert bv.missing_criteria == ["seller_reliability", "return_policy"]
    assert bv.effective_weights == {
        "price_competitiveness": Decimal("0.6154"),
        "freshness_provenance": Decimal("0.2308"),
        "stock_shipping_clarity": Decimal("0.1538"),
    }
    assert bv.component_scores == {
        "price_competitiveness": Decimal("1.0000"),
        "freshness_provenance": Decimal("1.0000"),
        "stock_shipping_clarity": Decimal("0.6000"),
    }
    assert "missing_seller_reliability_evidence" in bv.explanation.limitations
    assert "missing_return_policy_evidence" in bv.explanation.limitations
    assert "shipping_unknown" in bv.explanation.limitations

    # Offer B wins most_reliable and confirmed within_budget
    assert res.winners.most_reliable is not None
    assert res.winners.most_reliable.offer.id == snap_b.id
    assert res.winners.most_reliable.evidence_coverage_pct == 100
    assert res.winners.within_budget is not None
    assert res.winners.within_budget.offer.id == snap_b.id
    assert res.winners.within_budget.explanation.budget_headroom_inr == Decimal("30.00")


def test_missing_stock_shipping_clarity_and_return_policy_exclusion() -> None:
    """Missing return_policy drops 10%; unknown availability drops clarity 10% without imputation."""
    now = datetime(2026, 12, 25, 8, 0, 0, tzinfo=UTC)
    offer_unknown_stock = OfferDTO(
        id=new_uuid7(),
        variant_id=new_uuid7(),
        seller=OfferSellerDTO(
            id=new_uuid7(),
            name="Unverified Clarity Seller",
            seller_type="retailer",
            domain="u.example.com",
            reliability_score=Decimal("0.800"),
            reliability_evidence_basis="partner_sla",
            return_policy_days=None,
        ),
        current_price_inr=Decimal("1000.00"),
        native_price=Decimal("1000.00"),
        native_currency="INR",
        fx_snapshot=None,
        mrp_inr=None,
        discount_amount_inr=None,
        discount_pct=None,
        shipping_charge_inr=Decimal("50.00"),
        shipping_unknown=False,
        platform_fee_inr=Decimal("0.00"),
        other_charges_inr=Decimal("0.00"),
        tax_status="included",
        base_known_cost_inr=Decimal("1000.00"),
        comparable_total_inr=Decimal("1050.00"),
        item_condition="new",
        availability="unknown",
        stock_quantity=None,
        price_state="cached",
        freshness_tier="recent_24h",
        anomaly_flagged=False,
        source_type="official_api",
        seller_url="https://u.example.com/item",
        confirmation_count=0,
        last_verified_at=now - timedelta(hours=1),
        expires_at=now + timedelta(days=5),
    )
    scored = score_offer_best_value(
        offer_unknown_stock,
        min_cost=Decimal("1050.00"),
        max_cost=Decimal("1050.00"),
        use_comparable_total=True,
    )
    # 0.40 price + 0.25 reliability + 0.15 freshness = 0.80 (80%)
    assert scored.evidence_coverage_pct == 80
    assert scored.missing_criteria == ["return_policy", "stock_shipping_clarity"]
    assert "stock_shipping_clarity" not in scored.component_scores
    assert "return_policy" not in scored.component_scores
    assert sum(scored.effective_weights.values(), Decimal("0")) == Decimal("1.0000")

    # In evaluate_variant_comparison, availability="unknown" is excluded from active winners
    var_id = new_uuid7()
    snap_unk = _mk_snap(
        var_id=var_id,
        seller_name="Unknown Stock",
        current_price=Decimal("500.00"),
        shipping_charge=Decimal("0.00"),
        availability="unknown",
        now=now,
    )
    comp = evaluate_variant_comparison(var_id, [snap_unk], now=now)
    assert comp.active_new_offers == []
    assert comp.winners.cheapest is None
    assert comp.ineligible_reasons["cheapest"] == "no_eligible_new_offers"


def test_most_reliable_threshold_below_and_missing_basis() -> None:
    """0.600 with basis qualifies; 0.599 excluded; score with empty/missing basis excluded."""
    now = datetime(2026, 12, 25, 8, 0, 0, tzinfo=UTC)
    var_id = new_uuid7()

    below = _mk_snap(
        var_id=var_id,
        seller_name="Below 0.599",
        current_price=Decimal("500.00"),
        shipping_charge=Decimal("0.00"),
        reliability_score=Decimal("0.599"),
        reliability_evidence_basis="measured_sla",
        now=now,
    )
    no_basis = _mk_snap(
        var_id=var_id,
        seller_name="No Basis 0.990",
        current_price=Decimal("450.00"),
        shipping_charge=Decimal("0.00"),
        reliability_score=Decimal("0.990"),
        reliability_evidence_basis="   ",
        now=now,
    )
    res_none = evaluate_variant_comparison(var_id, [below, no_basis], now=now)
    assert res_none.winners.most_reliable is None
    assert res_none.ineligible_reasons["most_reliable"] == "insufficient_reliability_evidence"

    # Exact threshold 0.600 with valid basis qualifies
    at_floor = _mk_snap(
        var_id=var_id,
        seller_name="At Floor 0.600",
        current_price=Decimal("600.00"),
        shipping_charge=Decimal("0.00"),
        reliability_score=Decimal("0.600"),
        reliability_evidence_basis="verified_delivery_rate_2026",
        now=now,
    )
    res_ok = evaluate_variant_comparison(var_id, [below, no_basis, at_floor], now=now)
    assert res_ok.winners.most_reliable is not None
    assert res_ok.winners.most_reliable.offer.id == at_floor.id
    assert res_ok.winners.most_reliable.explanation.reliability_score == Decimal("0.600")
    assert res_ok.winners.most_reliable.explanation.reliability_evidence_basis == "verified_delivery_rate_2026"


def test_within_budget_exact_boundary_and_unconfirmed_shipping_opt_in() -> None:
    """Exact delivered cost == budget passes (headroom 0.00); cap-0.01 fails; shipping unknown needs opt-in."""
    now = datetime(2026, 12, 25, 8, 0, 0, tzinfo=UTC)
    var_id = new_uuid7()

    confirmed = _mk_snap(
        var_id=var_id,
        seller_name="Confirmed",
        current_price=Decimal("900.00"),
        shipping_charge=Decimal("100.00"),  # total = 1000.00
        now=now,
    )
    unconfirmed = _mk_snap(
        var_id=var_id,
        seller_name="Unconfirmed",
        current_price=Decimal("850.00"),
        shipping_charge=None,  # base = 850.00, delivered unknown
        now=now,
    )

    # Exact boundary 1000.00 includes confirmed only (headroom = 0.00)
    r_exact = evaluate_variant_comparison(
        var_id, [confirmed, unconfirmed], budget_cap_inr=Decimal("1000.00"), now=now
    )
    assert r_exact.winners.within_budget is not None
    assert r_exact.winners.within_budget.offer.id == confirmed.id
    assert r_exact.winners.within_budget.explanation.budget_headroom_inr == Decimal("0.00")

    # 999.99 excludes confirmed AND excludes unconfirmed by default
    r_under = evaluate_variant_comparison(
        var_id, [confirmed, unconfirmed], budget_cap_inr=Decimal("999.99"), now=now
    )
    assert r_under.winners.within_budget is None
    assert r_under.ineligible_reasons["within_budget"] == "no_offer_within_budget"

    # Opt-in allow_unconfirmed_shipping=True surfaces unconfirmed with explicit limitations
    r_opt = evaluate_variant_comparison(
        var_id,
        [confirmed, unconfirmed],
        budget_cap_inr=Decimal("999.99"),
        allow_unconfirmed_shipping=True,
        now=now,
    )
    assert r_opt.winners.within_budget is not None
    assert r_opt.winners.within_budget.offer.id == unconfirmed.id
    assert "unconfirmed_shipping_allowed_by_query" in r_opt.winners.within_budget.explanation.limitations
    assert "shipping_unknown" in r_opt.winners.within_budget.explanation.limitations


def test_tax_condition_stale_anomaly_and_all_shipping_unknown() -> None:
    """Verify tax_status=excluded omission, tax unknown tie-loss, condition/stale/anomaly segregation."""
    now = datetime(2026, 12, 25, 8, 0, 0, tzinfo=UTC)
    var_id = new_uuid7()

    # All shipping unknown -> cheapest is None with no_confirmed_shipping_offers
    unk_only = _mk_snap(
        var_id=var_id,
        seller_name="No Shipping",
        current_price=Decimal("400.00"),
        shipping_charge=None,
        now=now,
    )
    r_unk = evaluate_variant_comparison(var_id, [unk_only], now=now)
    assert r_unk.winners.cheapest is None
    assert r_unk.ineligible_reasons["cheapest"] == "no_confirmed_shipping_offers"
    assert r_unk.lowest_base_price_unconfirmed_shipping is not None
    assert r_unk.lowest_base_price_unconfirmed_shipping.id == unk_only.id

    # Tax excluded excluded from cheapest & within_budget; included wins tie over unknown
    tax_excl = _mk_snap(
        var_id=var_id,
        seller_name="Tax Excluded",
        current_price=Decimal("400.00"),
        shipping_charge=Decimal("0.00"),
        tax_status="excluded",
        now=now,
    )
    tax_unk = _mk_snap(
        var_id=var_id,
        seller_name="Tax Unknown",
        current_price=Decimal("500.00"),
        shipping_charge=Decimal("0.00"),
        tax_status="unknown",
        now=now,
    )
    tax_inc = _mk_snap(
        var_id=var_id,
        seller_name="Tax Included",
        current_price=Decimal("500.00"),
        shipping_charge=Decimal("0.00"),
        tax_status="included",
        now=now,
    )
    used_offer = _mk_snap(
        var_id=var_id,
        seller_name="Used Cheap",
        current_price=Decimal("100.00"),
        shipping_charge=Decimal("0.00"),
        item_condition="used",
        now=now,
    )
    anomaly_offer = _mk_snap(
        var_id=var_id,
        seller_name="Anomaly Cheap",
        current_price=Decimal("50.00"),
        shipping_charge=Decimal("0.00"),
        anomaly_flagged=True,
        now=now,
    )
    stale_offer = _mk_snap(
        var_id=var_id,
        seller_name="Stale Cheap",
        current_price=Decimal("75.00"),
        shipping_charge=Decimal("0.00"),
        age=timedelta(days=8),
        expires_in=timedelta(days=2),
        now=now,
    )

    r_mix = evaluate_variant_comparison(
        var_id,
        [tax_excl, tax_unk, tax_inc, used_offer, anomaly_offer, stale_offer],
        budget_cap_inr=Decimal("450.00"),
        now=now,
    )
    assert r_mix.winners.cheapest is not None
    assert r_mix.winners.cheapest.offer.id == tax_inc.id
    assert r_mix.winners.cheapest.explanation.tie_broken is True
    assert r_mix.winners.cheapest.explanation.tie_break_criterion == "tax_status"
    assert r_mix.winners.within_budget is None  # tax_excl at 400 excluded!
    assert len(r_mix.refurbished_and_used) == 1
    assert len(r_mix.stale_offers) == 1
    assert r_mix.stale_offers[0].id == stale_offer.id

    # include_stale=True brings stale_offer into competition
    r_inc_stale = evaluate_variant_comparison(
        var_id,
        [tax_excl, tax_unk, tax_inc, stale_offer],
        include_stale=True,
        now=now,
    )
    assert r_inc_stale.winners.cheapest is not None
    assert r_inc_stale.winners.cheapest.offer.id == stale_offer.id
    assert "stale_gt_7d" in r_inc_stale.winners.cheapest.explanation.limitations

    # All tax_excluded confirmed offers -> no_tax_compatible_confirmed_offers
    r_only_excl = evaluate_variant_comparison(var_id, [tax_excl], now=now)
    assert r_only_excl.winners.cheapest is None
    assert r_only_excl.ineligible_reasons["cheapest"] == "no_tax_compatible_confirmed_offers"


def test_deterministic_tie_breaking_and_identical_prices() -> None:
    """Identical prices get price=1.0000 and tie-break deterministically down to lowest offer UUID."""
    now = datetime(2026, 12, 25, 8, 0, 0, tzinfo=UTC)
    var_id = new_uuid7()
    id_low = uuid.UUID("01900000-0000-7000-8000-000000000001")
    id_high = uuid.UUID("01900000-0000-7000-8000-000000000002")

    # Identical everything except UUID -> id_low always wins regardless of input order
    a = _mk_snap(
        var_id=var_id,
        seller_name="Identical A",
        current_price=Decimal("1000.00"),
        shipping_charge=Decimal("50.00"),
        reliability_score=Decimal("0.800"),
        reliability_evidence_basis="sla",
        return_policy_days=10,
        age=timedelta(minutes=5),
        now=now,
        offer_id=id_high,
    )
    b = _mk_snap(
        var_id=var_id,
        seller_name="Identical B",
        current_price=Decimal("1000.00"),
        shipping_charge=Decimal("50.00"),
        reliability_score=Decimal("0.800"),
        reliability_evidence_basis="sla",
        return_policy_days=10,
        age=timedelta(minutes=5),
        now=now,
        offer_id=id_low,
    )
    r1 = evaluate_variant_comparison(var_id, [a, b], now=now)
    r2 = evaluate_variant_comparison(var_id, [b, a], now=now)
    for r in (r1, r2):
        assert r.winners.cheapest is not None
        assert r.winners.cheapest.offer.id == id_low
        assert r.winners.cheapest.component_scores["price_competitiveness"] == Decimal("1.0000")
        assert r.winners.cheapest.explanation.tie_broken is True
        assert r.winners.cheapest.explanation.tie_break_criterion == "offer_id"
        assert r.winners.best_value is not None
        assert r.winners.best_value.offer.id == id_low
        assert r.winners.most_reliable is not None
        assert r.winners.most_reliable.offer.id == id_low
        assert r.winners.most_reliable.explanation.tie_break_criterion == "offer_id"

    # Tie-break by return_policy_days on most_reliable
    mr_short = _mk_snap(
        var_id=var_id,
        seller_name="MR Short Return",
        current_price=Decimal("1000.00"),
        shipping_charge=Decimal("50.00"),
        reliability_score=Decimal("0.900"),
        reliability_evidence_basis="sla",
        return_policy_days=7,
        now=now,
    )
    mr_long = _mk_snap(
        var_id=var_id,
        seller_name="MR Long Return",
        current_price=Decimal("1000.00"),
        shipping_charge=Decimal("50.00"),
        reliability_score=Decimal("0.900"),
        reliability_evidence_basis="sla",
        return_policy_days=30,
        now=now,
    )
    r_mr = evaluate_variant_comparison(var_id, [mr_short, mr_long], now=now)
    assert r_mr.winners.most_reliable is not None
    assert r_mr.winners.most_reliable.offer.id == mr_long.id
    assert r_mr.winners.most_reliable.explanation.tie_broken is True
    assert r_mr.winners.most_reliable.explanation.tie_break_criterion == "return_policy_days"


# ---------------------------------------------------------------------------
# Real PostgreSQL + Redis Integration Tests (Areas 12, 13, 16, 18-22)
# ---------------------------------------------------------------------------


async def test_compare_api_empty_inactive_deleted_auth_and_validation(client: AsyncClient) -> None:
    """Empty offers->200; inactive/soft-deleted->404 (even if cached); auth & query/C-14 validation."""
    cat_id, prod_id, var_id = await _create_variant_fixture()
    uid, tok = await _mk_user(client, "t4cb_pub", role="student")
    try:
        # Anonymous public read with zero eligible offers -> 200
        r_empty = await client.get(f"/api/v1/variants/{var_id}/compare")
        assert r_empty.status_code == 200, r_empty.text
        body = r_empty.json()
        assert body["meta"]["cache_status"] == "miss"
        assert body["data"]["winners"] == {
            "cheapest": None,
            "best_value": None,
            "most_reliable": None,
            "within_budget": None,
        }
        assert body["data"]["ineligible_reasons"]["cheapest"] == "no_eligible_new_offers"
        assert body["data"]["ineligible_reasons"]["within_budget"] == "budget_not_provided"

        # Valid Bearer JWT allowed -> 200 (also cache hit!)
        r_auth = await client.get(
            f"/api/v1/variants/{var_id}/compare",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r_auth.status_code == 200, r_auth.text
        assert r_auth.json()["meta"]["cache_status"] == "hit"

        # Invalid Bearer JWT rejected -> 401
        r_bad_tok = await client.get(
            f"/api/v1/variants/{var_id}/compare",
            headers={"Authorization": "Bearer not-a-valid-jwt"},
        )
        assert r_bad_tok.status_code == 401

        # Malformed / C-14 query validation
        assert (await client.get(f"/api/v1/variants/{var_id}/compare?budget_cap_inr=-10")).status_code == 400
        assert (await client.get(f"/api/v1/variants/{var_id}/compare?budget_cap_inr=0")).status_code == 400
        assert (await client.get(f"/api/v1/variants/{var_id}/compare?budget_cap_inr=NaN")).status_code == 422
        assert (
            await client.get(f"/api/v1/variants/{var_id}/compare?budget_cap_inr=Infinity")
        ).status_code == 422
        over = MAX_INR_AMOUNT + Decimal("1.00")
        assert (
            await client.get(f"/api/v1/variants/{var_id}/compare?budget_cap_inr={over}")
        ).status_code == 400
        assert (await client.get(f"/api/v1/variants/{var_id}/compare?budget_cap_inr=abc")).status_code == 422
        assert (await client.get("/api/v1/variants/not-a-uuid/compare")).status_code == 422
        assert (await client.get(f"/api/v1/variants/{new_uuid7()}/compare")).status_code == 404

        # Service-layer C-14 defense-in-depth rejects NaN/sNaN/Inf directly with HTTP 400
        from fastapi import HTTPException

        async with async_session_factory() as session:
            for bad_budget in (Decimal("NaN"), Decimal("sNaN"), Decimal("Infinity"), Decimal("-Infinity")):
                with pytest.raises(HTTPException) as exc_info:
                    await pricing_service.compare_variant_offers(
                        session, var_id, budget_cap_inr=bad_budget
                    )
                assert exc_info.value.status_code == 400

        # Inactive product MUST return 404 even while compare cache is populated!
        async with async_session_factory() as session:
            await session.execute(text("UPDATE products SET is_active = false WHERE id = :p"), {"p": prod_id})
            await session.commit()
        assert (await client.get(f"/api/v1/variants/{var_id}/compare")).status_code == 404

        # Soft-deleted product MUST return 404
        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE products SET is_active = true, deleted_at = now() WHERE id = :p"),
                {"p": prod_id},
            )
            await session.commit()
        assert (await client.get(f"/api/v1/variants/{var_id}/compare")).status_code == 404
    finally:
        await _cleanup_fixture(cat_id, prod_id, var_id, [], [], user_ids=[uid])


async def test_redis_cache_hit_miss_invalidation_all_triggers(client: AsyncClient) -> None:
    """Verify real Redis cache hit/miss and invalidation across upsert, community, conflict, and sweep."""
    cat_id, prod_id, var_id = await _create_variant_fixture()
    admin_id, admin_tok = await _mk_user(client, "t4cb_adm", role="platform_admin")
    stu_id, stu_tok = await _mk_user(
        client,
        "t4cb_stu",
        role="student",
        verification_status="email_verified",
        verification_expires_at=datetime.now(UTC) + timedelta(days=30),
    )
    seller_ids: list[uuid.UUID] = []
    prov_ids: list[uuid.UUID] = []
    try:
        oid1, s1, p1 = await _add_seller_offer(
            var_id=var_id,
            seller_name="Primary Store",
            current_price=Decimal("1000.00"),
            shipping_charge=Decimal("100.00"),
            reliability_score=Decimal("0.850"),
            reliability_evidence_basis="sla_2026",
            return_policy_days=14,
        )
        seller_ids.append(s1)
        prov_ids.append(p1)

        # Cold miss -> warm hit on BOTH base and parameterized budget keys
        r1 = await client.get(f"/api/v1/variants/{var_id}/compare")
        assert r1.status_code == 200 and r1.json()["meta"]["cache_status"] == "miss"
        r1b = await client.get(f"/api/v1/variants/{var_id}/compare?budget_cap_inr=1200.00")
        assert r1b.status_code == 200 and r1b.json()["meta"]["cache_status"] == "miss"
        assert (await client.get(f"/api/v1/variants/{var_id}/compare")).json()["meta"]["cache_status"] == "hit"
        assert (
            await client.get(f"/api/v1/variants/{var_id}/compare?budget_cap_inr=1200.00")
        ).json()["meta"]["cache_status"] == "hit"

        # Verify keys exist in Redis
        redis = get_redis()
        keys_before = [str(k) async for k in redis.scan_iter(match=f"cache:compare:{var_id}:*")]
        assert len(keys_before) == 2

        # Trigger 1: community report invalidates ALL parameterized compare cache keys
        rc = await client.post(
            "/api/v1/offers/community-report",
            headers={"Authorization": f"Bearer {stu_tok}"},
            json={
                "variant_id": str(var_id),
                "seller_name": "Campus Shop",
                "seller_url": "https://campus.example.org/item",
                "observed_price_inr": "1050.00",
                "shipping_charge_inr": "0.00",
                "tax_status": "included",
                "item_condition": "new",
                "availability": "in_stock",
            },
        )
        assert rc.status_code == 201, rc.text
        assert [str(k) async for k in redis.scan_iter(match=f"cache:compare:{var_id}:*")] == []

        # Re-warm cache
        assert (await client.get(f"/api/v1/variants/{var_id}/compare")).json()["meta"]["cache_status"] == "miss"
        assert (await client.get(f"/api/v1/variants/{var_id}/compare")).json()["meta"]["cache_status"] == "hit"

        # Trigger 2: upsert_normalized_offer commits & invalidates cache
        async with async_session_factory() as session:
            cfg = (
                await session.execute(select(ProviderConfig).order_by(ProviderConfig.id.asc()).limit(1))
            ).scalar_one()
            mapping_id = new_uuid7()
            session.add(
                SellerProductMapping(
                    id=mapping_id,
                    provider_config_id=cfg.id,
                    seller_id=s1,
                    external_item_id=f"ext-{uuid.uuid4().hex[:6]}",
                    raw_title="Mapped item",
                    match_status="exact_match",
                    candidate_variant_id=var_id,
                    canonical_variant_id=var_id,
                    raw_payload_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                )
            )
            await session.flush()
            await pricing_service.upsert_normalized_offer(
                session,
                NormalizedOfferInput(
                    seller_id=s1,
                    provenance_id=p1,
                    provider_config_id=cfg.id,
                    mapping_id=mapping_id,
                    source_type="official_api",
                    seller_url="https://primary.example.com/updated",
                    current_price=Decimal("900.00"),
                    shipping_charge=Decimal("50.00"),
                    tax_status="included",
                    item_condition="new",
                    availability="in_stock",
                    observed_at=datetime.now(UTC),
                ),
            )
        r_after_upsert = await client.get(f"/api/v1/variants/{var_id}/compare")
        assert r_after_upsert.json()["meta"]["cache_status"] == "miss"
        assert r_after_upsert.json()["data"]["winners"]["cheapest"]["offer"]["comparable_total_inr"] == "950.00"

        # Trigger 3: admin conflict resolve clearing anomaly invalidates cache
        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE offers SET anomaly_flagged = true WHERE id = :oid"), {"oid": oid1}
            )
            clog_id = new_uuid7()
            session.add(
                OfferConflictLog(
                    id=clog_id,
                    variant_id=var_id,
                    offer_id=oid1,
                    conflict_type="price_jump_anomaly",
                    source_a_provenance_id=p1,
                    source_b_provenance_id=p1,
                    value_a={"current_price_inr": "1000.00"},
                    value_b={"current_price_inr": "300.00"},
                    delta_pct=Decimal("70.00"),
                    resolution_rule="flag_anomaly_pending_review",
                    resolved_status="pending_review",
                )
            )
            await session.commit()
        await pricing_service.invalidate_variant_pricing_caches({var_id})
        r_anom = await client.get(f"/api/v1/variants/{var_id}/compare")
        assert r_anom.json()["meta"]["cache_status"] == "miss"
        assert all(o["id"] != str(oid1) for o in r_anom.json()["data"]["active_new_offers"])

        r_res = await client.post(
            f"/api/v1/admin/data-quality/conflicts/{clog_id}/resolve",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"resolved_status": "dismissed", "clear_offer_anomaly": True},
        )
        assert r_res.status_code == 200, r_res.text
        r_cleared = await client.get(f"/api/v1/variants/{var_id}/compare")
        assert r_cleared.json()["meta"]["cache_status"] == "miss"
        assert any(o["id"] == str(oid1) for o in r_cleared.json()["data"]["active_new_offers"])

        # Trigger 4: expired offer sweep invalidates cache & excludes expired offer
        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE offers SET expires_at = :exp WHERE id = :oid"),
                {"exp": datetime.now(UTC) - timedelta(minutes=5), "oid": oid1},
            )
            await session.commit()
            sw = await pricing_service.sweep_expired_offers_batch(session, now=datetime.now(UTC))
            assert sw["expired_count"] >= 1
        r_after_sweep = await client.get(f"/api/v1/variants/{var_id}/compare")
        assert r_after_sweep.json()["meta"]["cache_status"] == "miss"
        assert all(o["id"] != str(oid1) for o in r_after_sweep.json()["data"]["active_new_offers"])
    finally:
        await _cleanup_fixture(cat_id, prod_id, var_id, seller_ids, prov_ids, user_ids=[admin_id, stu_id])


async def test_freshness_transition_recomputed_after_cache_creation() -> None:
    """When an offer ages past 15m while cached in Redis, compare recomputes recent_24h/cached (no stale live)."""
    cat_id, prod_id, var_id = await _create_variant_fixture()
    t0 = datetime(2026, 12, 25, 10, 0, 0, tzinfo=UTC)
    seller_ids: list[uuid.UUID] = []
    prov_ids: list[uuid.UUID] = []
    try:
        # Offer verified 14m before T0 -> live_lt_15m / live at T0, recent_24h / cached at T0 + 2m
        oid, sid, pid = await _add_seller_offer(
            var_id=var_id,
            seller_name="Aging Live Seller",
            current_price=Decimal("800.00"),
            shipping_charge=Decimal("50.00"),
            reliability_score=Decimal("0.800"),
            reliability_evidence_basis="sla",
            return_policy_days=10,
            last_verified_at=t0 - timedelta(minutes=14),
            expires_at=t0 + timedelta(days=5),
        )
        seller_ids.append(sid)
        prov_ids.append(pid)

        async with async_session_factory() as session:
            c1, st1 = await pricing_service.compare_variant_offers(session, var_id, now=t0)
            assert st1 == "miss"
            assert c1.winners.best_value is not None
            assert c1.winners.best_value.offer.id == oid
            assert c1.winners.best_value.offer.price_state == "live"
            assert c1.winners.best_value.offer.freshness_tier == "live_lt_15m"
            assert c1.winners.best_value.component_scores["freshness_provenance"] == Decimal("1.0000")

            # Advance clock 2 minutes while Redis cache key is STILL present!
            c2, st2 = await pricing_service.compare_variant_offers(
                session, var_id, now=t0 + timedelta(minutes=2)
            )
            assert st2 == "hit"
            assert c2.winners.best_value is not None
            assert c2.winners.best_value.offer.price_state == "cached"
            assert c2.winners.best_value.offer.freshness_tier == "recent_24h"
            assert c2.winners.best_value.component_scores["freshness_provenance"] == Decimal("0.8000")
            assert "cached_price_not_live" in c2.winners.best_value.explanation.limitations
    finally:
        await _cleanup_fixture(cat_id, prod_id, var_id, seller_ids, prov_ids)


async def test_redis_unavailable_graceful_fallback_and_r19_preserved(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Compare cache falls back to PostgreSQL (bypass) on Redis outage; fail-closed RL still returns 503."""
    cat_id, prod_id, var_id = await _create_variant_fixture()
    seller_ids: list[uuid.UUID] = []
    prov_ids: list[uuid.UUID] = []
    try:
        oid, sid, pid = await _add_seller_offer(
            var_id=var_id,
            seller_name="Fallback Seller",
            current_price=Decimal("750.00"),
            shipping_charge=Decimal("50.00"),
            tax_status="included",
        )
        seller_ids.append(sid)
        prov_ids.append(pid)

        class _DownRedis:
            async def get(self, *args: object) -> None:
                raise RedisConnectionError("Simulated Redis outage")

            async def set(self, *args: object, **kwargs: object) -> None:
                raise RedisConnectionError("Simulated Redis outage")

            async def delete(self, *args: object) -> None:
                raise RedisConnectionError("Simulated Redis outage")

            async def eval(self, *args: object) -> None:
                raise RedisConnectionError("Simulated Redis outage")

        # Dev/read fallback: compare still returns 200 with cache_status="bypass"
        with monkeypatch.context() as mp:
            mp.setattr(pricing_service, "get_redis", lambda: _DownRedis())
            r = await client.get(f"/api/v1/variants/{var_id}/compare")
            assert r.status_code == 200, r.text
            assert r.json()["meta"]["cache_status"] == "bypass"
            assert r.json()["data"]["winners"]["cheapest"]["offer"]["id"] == str(oid)

        # R-19 preserved: fail-closed rate limiting MUST still return 503 on Redis outage!
        with monkeypatch.context() as mp:
            mp.setattr(settings, "rate_limit_enabled", True)
            mp.setattr(settings, "rate_limit_fail_closed", True)
            mp.setattr(rate_limit, "get_redis", lambda: _DownRedis())
            r503 = await client.get(f"/api/v1/variants/{var_id}/compare")
            assert r503.status_code == 503
    finally:
        await _cleanup_fixture(cat_id, prod_id, var_id, seller_ids, prov_ids)
