"""Phase 4C-F end-to-end backend integration tests & cross-module financial invariants.

Covers Workflows A-F across discovery, provider ingestion, FX/offer normalization,
comparison, price history/corrections/retractions, budget/EMI/planner, watchlists,
price alerts, notifications, ownership/IDOR, and DPDP erasure, plus explicit assertions
for all 11 cross-module financial invariants. 100% offline with 0/11 enabled DB providers.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx
import pytest
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import delete, func, or_, select, text

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.redis import close_redis, get_redis
from app.core.safe_http import ProviderRateLimitError, ProviderTimeoutError
from app.modules.academic.models import (
    AcademicResource,
    Branch,
    College,
    Course,
    StudentChecklistItem,
    Subject,
)
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import StudentProfile, User
from app.modules.budget.emi import calculate_emi
from app.modules.budget.models import Budget, ShoppingList, ShoppingListItem, StudentWatchlist
from app.modules.budget.watchlist import WATCHLIST_MAX_ITEMS
from app.modules.discovery.identity import (
    ExistingVariantSnapshot,
    build_candidate_identity,
    compute_sku_fingerprint,
    evaluate_candidate_match,
)
from app.modules.discovery.models import (
    Brand,
    Product,
    ProductCategory,
    ProductVariant,
    SellerProductMapping,
)
from app.modules.notifications import service as notif_service
from app.modules.notifications.models import Notification, PriceAlert
from app.modules.notifications.price_alerts import (
    MAX_ACTIVE_ALERTS_PER_USER,
    MAX_TOTAL_ALERTS_PER_USER,
)
from app.modules.pricing.fx import FxUnavailableError, admin_create_fx_snapshot
from app.modules.pricing.history import (
    PriceHistoryValidationError,
    PriceObservationInput,
    append_history_correction,
    append_history_retraction,
    record_price_observation,
    validate_lineage_chain,
)
from app.modules.pricing.ingestion import ingest_provider_item
from app.modules.pricing.models import (
    FxRateSnapshot,
    Offer,
    OfferConflictLog,
    PriceHistory,
    ProviderConfig,
    ProviderSyncRun,
    Seller,
)
from app.modules.pricing.normalizer import (
    NormalizedOfferInput,
    OfferNormalizationError,
    normalize_and_upsert_offer,
)
from app.modules.pricing.providers.base import (
    MalformedProviderResponseError,
    ProviderDisabledError,
    RawProviderItem,
    RawProviderOffer,
)
from app.modules.pricing.providers.mouser import MouserAdapter
from app.modules.pricing.resilience import (
    ProviderCircuitOpenError,
    ProviderQuotaExhaustedError,
    ProviderResilienceGuard,
)
from app.modules.pricing.service import (
    invalidate_variant_pricing_caches,
    sweep_expired_offers_drain,
)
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
    semester: int | None = None,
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
        if semester is not None:
            prof = (
                await session.execute(select(StudentProfile).where(StudentProfile.user_id == uid))
            ).scalar_one_or_none()
            if prof is None:
                session.add(StudentProfile(id=new_uuid7(), user_id=uid, current_semester=semester))
            else:
                prof.current_semester = semester
        await session.commit()
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    assert login.status_code == 200, login.text
    return uid, str(login.json()["data"]["access_token"]), pw, email


async def _cleanup_entities(
    *,
    user_ids: list[uuid.UUID] | None = None,
    variant_ids: list[uuid.UUID] | None = None,
    product_ids: list[uuid.UUID] | None = None,
    category_ids: list[uuid.UUID] | None = None,
    brand_ids: list[uuid.UUID] | None = None,
    seller_ids: list[uuid.UUID] | None = None,
    provenance_ids: list[uuid.UUID] | None = None,
    fx_ids: list[uuid.UUID] | None = None,
    provider_keys: list[str] | None = None,
    college_ids: list[uuid.UUID] | None = None,
    branch_ids: list[uuid.UUID] | None = None,
    subject_ids: list[uuid.UUID] | None = None,
) -> None:
    if variant_ids:
        await invalidate_variant_pricing_caches(variant_ids)
    async with async_session_factory() as session:
        if user_ids:
            await session.execute(delete(Notification).where(Notification.user_id.in_(user_ids)))
            await session.execute(delete(PriceAlert).where(PriceAlert.user_id.in_(user_ids)))
            await session.execute(delete(StudentWatchlist).where(StudentWatchlist.user_id.in_(user_ids)))
            await session.execute(
                delete(ShoppingListItem).where(
                    ShoppingListItem.shopping_list_id.in_(
                        select(ShoppingList.id).where(ShoppingList.user_id.in_(user_ids))
                    )
                )
            )
            await session.execute(delete(ShoppingList).where(ShoppingList.user_id.in_(user_ids)))
            await session.execute(delete(Budget).where(Budget.user_id.in_(user_ids)))
            await session.execute(
                delete(StudentChecklistItem).where(StudentChecklistItem.user_id.in_(user_ids))
            )
            await session.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(user_ids)))
        if variant_ids:
            await session.execute(delete(PriceAlert).where(PriceAlert.variant_id.in_(variant_ids)))
            await session.execute(
                delete(StudentWatchlist).where(StudentWatchlist.variant_id.in_(variant_ids))
            )
            await session.execute(delete(OfferConflictLog).where(OfferConflictLog.variant_id.in_(variant_ids)))
            await session.execute(
                delete(PriceHistory).where(
                    PriceHistory.supersedes_history_id.is_not(None),
                    PriceHistory.variant_id.in_(variant_ids),
                )
            )
            await session.execute(delete(PriceHistory).where(PriceHistory.variant_id.in_(variant_ids)))
            await session.execute(delete(Offer).where(Offer.variant_id.in_(variant_ids)))
            await session.execute(
                delete(SellerProductMapping).where(
                    or_(
                        SellerProductMapping.canonical_variant_id.in_(variant_ids),
                        SellerProductMapping.candidate_variant_id.in_(variant_ids),
                    )
                )
            )
        if seller_ids:
            await session.execute(
                delete(SellerProductMapping).where(SellerProductMapping.seller_id.in_(seller_ids))
            )
        if product_ids:
            await session.execute(
                delete(StudentChecklistItem).where(
                    StudentChecklistItem.academic_resource_id.in_(
                        select(AcademicResource.id).where(AcademicResource.product_id.in_(product_ids))
                    )
                )
            )
            await session.execute(
                delete(AcademicResource).where(AcademicResource.product_id.in_(product_ids))
            )
        if college_ids:
            c_ids = select(Course.id).where(Course.college_id.in_(college_ids))
            r_ids = select(AcademicResource.id).where(AcademicResource.course_id.in_(c_ids))
            await session.execute(
                delete(StudentChecklistItem).where(StudentChecklistItem.academic_resource_id.in_(r_ids))
            )
            await session.execute(delete(AcademicResource).where(AcademicResource.course_id.in_(c_ids)))
            await session.execute(delete(Course).where(Course.college_id.in_(college_ids)))
            await session.execute(delete(College).where(College.id.in_(college_ids)))
        if branch_ids:
            await session.execute(delete(Branch).where(Branch.id.in_(branch_ids)))
        if subject_ids:
            await session.execute(delete(Subject).where(Subject.id.in_(subject_ids)))
        if variant_ids:
            await session.execute(delete(ProductVariant).where(ProductVariant.id.in_(variant_ids)))
        if product_ids:
            await session.execute(delete(Product).where(Product.id.in_(product_ids)))
        if category_ids:
            await session.execute(delete(ProductCategory).where(ProductCategory.id.in_(category_ids)))
        if brand_ids:
            await session.execute(delete(Brand).where(Brand.id.in_(brand_ids)))
        if seller_ids:
            await session.execute(delete(Seller).where(Seller.id.in_(seller_ids)))
        if provenance_ids:
            await session.execute(
                delete(SourceProvenance).where(SourceProvenance.id.in_(provenance_ids))
            )
        if fx_ids:
            await session.execute(delete(FxRateSnapshot).where(FxRateSnapshot.id.in_(fx_ids)))
        if provider_keys:
            await session.execute(
                delete(ProviderSyncRun).where(
                    ProviderSyncRun.provider_config_id.in_(
                        select(ProviderConfig.id).where(ProviderConfig.provider_key.in_(provider_keys))
                    )
                )
            )
            await session.execute(
                delete(ProviderConfig).where(ProviderConfig.provider_key.in_(provider_keys))
            )
        if user_ids:
            await session.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(user_ids)))
            await session.execute(delete(User).where(User.id.in_(user_ids)))
        await session.commit()


# ---------------------------------------------------------------------------
# Workflow A — Product Discovery & Identity E2E
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_workflow_a_discovery_identity_e2e(client: AsyncClient) -> None:
    tag = uuid.uuid4().hex[:8]
    cat_id, brand_id = new_uuid7(), new_uuid7()
    prod_id, prod_inactive_id, prod_deleted_id = new_uuid7(), new_uuid7(), new_uuid7()
    var1_id, var2_id, var_inact_id, var_del_id = new_uuid7(), new_uuid7(), new_uuid7(), new_uuid7()
    seller_id, prov_id = new_uuid7(), new_uuid7()
    pkey = f"p4cf_wfa_{tag}"
    now = datetime.now(UTC)

    fp_v1 = compute_sku_fingerprint(
        category_family="electronics",
        brand_name="TestBrand",
        primary_id=f"TB-{tag}-16G",
        differentiators={"ram_gb": "16", "storage_gb": "512"},
        region_code="IN",
    )
    fp_v2 = compute_sku_fingerprint(
        category_family="electronics",
        brand_name="TestBrand",
        primary_id=f"TB-{tag}-32G",
        differentiators={"ram_gb": "32", "storage_gb": "1024"},
        region_code="IN",
    )
    uid, tok, _, _ = await _mk_user(client, "p4cf-wfa")
    hdr = {"Authorization": f"Bearer {tok}"}

    try:
        async with async_session_factory() as session:
            session.add(ProductCategory(id=cat_id, slug=f"wfa-cat-{tag}", name=f"WFA Cat {tag}"))
            session.add(Brand(id=brand_id, name=f"WFA Brand {tag}", slug=f"wfa-brand-{tag}"))
            session.add(
                Seller(id=seller_id, name=f"WFASeller-{tag}", seller_type="retailer", domain=f"{tag}.ex.in")
            )
            session.add(
                SourceProvenance(
                    id=prov_id, source_type="official_api", provider_name=pkey, fetched_at=now
                )
            )
            await session.flush()
            session.add_all(
                [
                    Product(
                        id=prod_id,
                        category_id=cat_id,
                        brand_id=brand_id,
                        slug=f"wfa-prod-{tag}",
                        title=f"DevKit Pro {tag}",
                        is_active=True,
                    ),
                    Product(
                        id=prod_inactive_id,
                        category_id=cat_id,
                        brand_id=brand_id,
                        slug=f"wfa-inact-{tag}",
                        title=f"Inactive Kit {tag}",
                        is_active=False,
                    ),
                    Product(
                        id=prod_deleted_id,
                        category_id=cat_id,
                        brand_id=brand_id,
                        slug=f"wfa-del-{tag}",
                        title=f"Deleted Kit {tag}",
                        is_active=True,
                        deleted_at=now,
                    ),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    ProductVariant(
                        id=var1_id,
                        product_id=prod_id,
                        sku_fingerprint=fp_v1,
                        variant_label="16GB / 512GB",
                        model_number=f"TB-{tag}-16G",
                        region_code="IN",
                        differentiators={"ram_gb": "16", "storage_gb": "512"},
                    ),
                    ProductVariant(
                        id=var2_id,
                        product_id=prod_id,
                        sku_fingerprint=fp_v2,
                        variant_label="32GB / 1TB",
                        model_number=f"TB-{tag}-32G",
                        region_code="IN",
                        differentiators={"ram_gb": "32", "storage_gb": "1024"},
                    ),
                    ProductVariant(
                        id=var_inact_id,
                        product_id=prod_inactive_id,
                        sku_fingerprint=f"fp-inact-{tag}",
                        variant_label="Inactive",
                    ),
                    ProductVariant(
                        id=var_del_id,
                        product_id=prod_deleted_id,
                        sku_fingerprint=f"fp-del-{tag}",
                        variant_label="Deleted",
                    ),
                ]
            )
            await session.commit()

        # 1. Exact model-number matching succeeds deterministically
        existing = [
            ExistingVariantSnapshot(
                variant_id=str(var1_id),
                product_id=str(prod_id),
                product_title=f"DevKit Pro {tag}",
                brand_name=f"WFA Brand {tag}",
                category_slug=f"wfa-cat-{tag}",
                mpn_or_isbn=None,
                gtin=None,
                model_number=f"TB-{tag}-16G",
                sku_fingerprint=fp_v1,
                region_code="IN",
                differentiators={"ram_gb": "16", "storage_gb": "512"},
            ),
            ExistingVariantSnapshot(
                variant_id=str(var2_id),
                product_id=str(prod_id),
                product_title=f"DevKit Pro {tag}",
                brand_name=f"WFA Brand {tag}",
                category_slug=f"wfa-cat-{tag}",
                mpn_or_isbn=None,
                gtin=None,
                model_number=f"TB-{tag}-32G",
                sku_fingerprint=fp_v2,
                region_code="IN",
                differentiators={"ram_gb": "32", "storage_gb": "1024"},
            ),
        ]
        exact_cand = build_candidate_identity(
            raw_title=f"DevKit Pro {tag} 16GB 512GB",
            brand_name=f"WFA Brand {tag}",
            category_slug=f"wfa-cat-{tag}",
            raw_mpn=None,
            raw_isbn=None,
            raw_gtin=None,
            raw_model_number=f"TB-{tag}-16G",
            region_code="IN",
            differentiators={"ram_gb": "16", "storage_gb": "512"},
        )
        exact_dec = evaluate_candidate_match(exact_cand, existing)
        assert exact_dec.mapping_status == "exact_match"
        assert exact_dec.canonical_variant_id == str(var1_id)

        # 2. Ambiguous family-level matching (missing differentiators) -> quarantined, never auto-merged
        ambig_cand = build_candidate_identity(
            raw_title=f"DevKit Pro {tag}",
            brand_name=f"WFA Brand {tag}",
            category_slug=f"wfa-cat-{tag}",
            raw_mpn=None,
            raw_isbn=None,
            raw_gtin=None,
            raw_model_number=f"TB-{tag}-16G",
            region_code="IN",
            differentiators={},
        )
        ambig_dec = evaluate_candidate_match(ambig_cand, existing)
        assert ambig_dec.mapping_status != "exact_match"
        assert ambig_dec.canonical_variant_id is None

        # 3. Incompatible variant differentiators -> quarantined, never merged
        incompat_cand = build_candidate_identity(
            raw_title=f"DevKit Pro {tag} 64GB",
            brand_name=f"WFA Brand {tag}",
            category_slug=f"wfa-cat-{tag}",
            raw_mpn=None,
            raw_isbn=None,
            raw_gtin=None,
            raw_model_number=f"TB-{tag}-16G",
            region_code="IN",
            differentiators={"ram_gb": "64", "storage_gb": "512"},
        )
        incompat_dec = evaluate_candidate_match(incompat_cand, existing)
        assert incompat_dec.mapping_status != "exact_match"
        assert incompat_dec.canonical_variant_id is None

        # 4. Provider ingestion persists exact match, quarantines ambiguous, idempotent replay
        provider_cfg = ProviderConfig(
            id=new_uuid7(),
            provider_key=pkey,
            display_name=f"WFA Mock {tag}",
            provider_tier="tier1_free",
            source_type="official_api",
            is_enabled=False,
            rpm_limit=30,
            daily_quota_limit=1000,
        )
        exact_item = RawProviderItem(
            provider_key=pkey,
            external_item_id=f"SKU-EXACT-{tag}",
            seller_name=f"WFASeller-{tag}",
            seller_domain=f"{tag}.ex.in",
            seller_type="retailer",
            raw_title=f"DevKit Pro {tag} 16GB 512GB",
            brand_name=f"WFA Brand {tag}",
            category_slug=f"wfa-cat-{tag}",
            model_number=f"TB-{tag}-16G",
            region_code="IN",
            differentiators={"ram_gb": "16", "storage_gb": "512"},
            external_url=f"https://{tag}.ex.in/v1",
            raw_payload_hash=f"hash_exact_{tag}",
            raw_payload_excerpt={"sku": f"SKU-EXACT-{tag}"},
            retrieved_at=now,
            offer=RawProviderOffer(
                selling_price=Decimal("45000.00"),
                currency="INR",
                availability="in_stock",
                observed_at=now,
            ),
        )
        ambig_item = exact_item.model_copy(
            update={
                "external_item_id": f"SKU-AMBIG-{tag}",
                "differentiators": {},
                "raw_payload_hash": f"hash_ambig_{tag}",
            }
        )
        async with async_session_factory() as session:
            session.add(provider_cfg)
            await session.commit()

            r_exact = await ingest_provider_item(session, provider=provider_cfg, item=exact_item)
            r_replay = await ingest_provider_item(session, provider=provider_cfg, item=exact_item)
            r_ambig = await ingest_provider_item(session, provider=provider_cfg, item=ambig_item)
            await session.commit()

            assert r_exact.match_status == "exact_match"
            assert r_exact.canonical_variant_id == var1_id
            assert r_replay.idempotent_replay is True
            assert r_replay.mapping_id == r_exact.mapping_id
            assert r_ambig.match_status != "exact_match"
            assert r_ambig.canonical_variant_id is None
            assert r_ambig.mapping_id is not None

            # 5. Quarantined mapping cannot create offers
            with pytest.raises(OfferNormalizationError):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        seller_id=seller_id,
                        provenance_id=prov_id,
                    source_type="official_api",
                                    seller_url=f"https://{tag}.ex.in/quar",
                        current_price=Decimal("44000.00"),
                        mapping_id=r_ambig.mapping_id,
                        observed_at=now,
                    ),
                    now=now,
                )

            # 6. Exact mapping creates offer on var1 only (cross-variant isolation)
            res_offer = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=seller_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                            seller_url=f"https://{tag}.ex.in/v1",
                    current_price=Decimal("45000.00"),
                    shipping_charge=Decimal("0.00"),
                    tax_status="included",
                    availability="in_stock",
                    mapping_id=r_exact.mapping_id,
                    observed_at=now,
                ),
                now=now,
            )
            await session.commit()
            assert res_offer.offer.variant_id == var1_id

            # 7. Inactive & soft-deleted products rejected from offer creation
            for bad_vid in (var_inact_id, var_del_id):
                bad_map = SellerProductMapping(
                    id=new_uuid7(),
                    provider_config_id=provider_cfg.id,
                    seller_id=seller_id,
                    external_item_id=f"SKU-BAD-{bad_vid.hex}",
                    canonical_variant_id=bad_vid,
                    match_status="exact_match",
                    raw_title="Bad",
                    raw_payload_hash=f"h_{bad_vid.hex}",
                )
                session.add(bad_map)
                await session.flush()
                with pytest.raises(OfferNormalizationError):
                    await normalize_and_upsert_offer(
                        session,
                        NormalizedOfferInput(
                            seller_id=seller_id,
                            provenance_id=prov_id,
                    source_type="official_api",
                                            seller_url=f"https://{tag}.ex.in/bad/{bad_vid.hex[:6]}",
                            current_price=Decimal("1000.00"),
                            mapping_id=bad_map.id,
                            observed_at=now,
                        ),
                        now=now,
                    )
            await session.rollback()

        # Inactive/deleted rejected from watchlists & alerts
        assert (
            await client.post("/api/v1/watchlist", headers=hdr, json={"variant_id": str(var_inact_id)})
        ).status_code in (400, 404, 422)
        assert (
            await client.post("/api/v1/watchlist", headers=hdr, json={"variant_id": str(var_del_id)})
        ).status_code in (400, 404, 422)
        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr,
                json={"variant_id": str(var_inact_id), "target_price_inr": "900.00"},
            )
        ).status_code in (400, 404, 422)

        # Cross-variant isolation over HTTP
        r_v1 = await client.get(f"/api/v1/variants/{var1_id}/offers")
        r_v2 = await client.get(f"/api/v1/variants/{var2_id}/offers")
        assert r_v1.status_code == 200 and r_v2.status_code == 200
        assert len(r_v1.json()["data"]) == 1
        assert len(r_v2.json()["data"]) == 0
    finally:
        await _cleanup_entities(
            user_ids=[uid],
            variant_ids=[var1_id, var2_id, var_inact_id, var_del_id],
            product_ids=[prod_id, prod_inactive_id, prod_deleted_id],
            category_ids=[cat_id],
            brand_ids=[brand_id],
            seller_ids=[seller_id],
            provenance_ids=[prov_id],
            provider_keys=[pkey],
        )


# ---------------------------------------------------------------------------
# Workflow B — Provider Ingestion to Price Comparison E2E
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_workflow_b_ingestion_to_comparison_e2e(client: AsyncClient) -> None:
    tag = uuid.uuid4().hex[:8]
    cat_id, prod_id, var_id = new_uuid7(), new_uuid7(), new_uuid7()
    s1_id, s2_id, s3_id = new_uuid7(), new_uuid7(), new_uuid7()
    prov_id, fx_fresh_id, fx_stale_id = new_uuid7(), new_uuid7(), new_uuid7()
    m1_id, m2_id, m3_id = new_uuid7(), new_uuid7(), new_uuid7()
    ing_prov_id: uuid.UUID | None = None
    ing_seller_id: uuid.UUID | None = None
    ing_seller_created = False
    ti_brand_created = False
    wfb_brand_id: uuid.UUID | None = None
    mouser_mpn = f"LM358N-P4CF-{tag}".upper()
    mouser_detail_url = f"https://www.mouser.in/ProductDetail/{mouser_mpn}"
    now = datetime.now(UTC)

    admin_id, _, _, _ = await _mk_user(client, "p4cf-wfb-adm", role="platform_admin")

    try:
        # 1. Verify ALL 11 seeded DB providers remain disabled
        async with async_session_factory() as session:
            db_provs = (await session.execute(select(ProviderConfig))).scalars().all()
            assert len(db_provs) == 11
            assert sum(1 for p in db_provs if p.is_enabled) == 0
            db_mouser_cfg = next(p for p in db_provs if p.provider_key == "mouser_in")
            assert db_mouser_cfg.is_enabled is False

            # Disabled adapter raises ProviderDisabledError immediately
            disabled_adapter = MouserAdapter(db_mouser_cfg, api_key="dummy-key")
            with pytest.raises(ProviderDisabledError):
                await disabled_adapter.search("ESP32")

        # 2. Mocked MouserAdapter + SafeHttpClient (offline MockTransport)
        in_mem_cfg = ProviderConfig(
            id=db_mouser_cfg.id,
            provider_key="mouser_in",
            display_name="Mouser Test",
            provider_tier="tier1_free",
            source_type="official_api",
            is_enabled=True,
            allowed_hosts=["api.mouser.com"],
            rpm_limit=30,
            daily_quota_limit=1000,
        )

        # Valid response matching exact canonical variant MPN
        def _ok_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                headers={"Content-Type": "application/json"},
                json={
                    "SearchResults": {
                        "NumberOfResult": 1,
                        "Parts": [
                            {
                                "MouserPartNumber": f"512-{mouser_mpn}",
                                "ManufacturerPartNumber": mouser_mpn,
                                "Manufacturer": "Texas Instruments",
                                "Description": f"Dual Op-Amp DIP-8 {mouser_mpn}",
                                "ProductDetailUrl": mouser_detail_url,
                                "Availability": "50 In Stock",
                                "PriceBreaks": [{"Quantity": 1, "Price": "₹920.00", "Currency": "INR"}],
                            }
                        ],
                    }
                },
            )

        ok_adapter = MouserAdapter(
            in_mem_cfg,
            api_key="secret-test-key",
            transport=httpx.MockTransport(_ok_handler),
            resolver=_public_resolver,
        )
        res_ok = await ok_adapter.search(mouser_mpn)
        assert len(res_ok.items) == 1
        adapter_item = res_ok.items[0]
        assert adapter_item.offer is not None
        assert adapter_item.offer.selling_price == Decimal("920.00")
        assert adapter_item.mpn == mouser_mpn

        # Malformed response
        bad_adapter = MouserAdapter(
            in_mem_cfg,
            api_key="secret-test-key",
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, headers={"Content-Type": "application/json"}, text="{bad")
            ),
            resolver=_public_resolver,
        )
        with pytest.raises(MalformedProviderResponseError):
            await bad_adapter.search("LM358N")

        # Timeout
        def _timeout_handler(_req: httpx.Request) -> httpx.Response:
            raise httpx.ReadTimeout("timed out")

        to_adapter = MouserAdapter(
            in_mem_cfg,
            api_key="secret-test-key",
            transport=httpx.MockTransport(_timeout_handler),
            resolver=_public_resolver,
        )
        with pytest.raises(ProviderTimeoutError):
            await to_adapter.search("LM358N")

        # Rate limit (429)
        rl_adapter = MouserAdapter(
            in_mem_cfg,
            api_key="secret-test-key",
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(429, headers={"Retry-After": "12"}, text="too many")
            ),
            resolver=_public_resolver,
        )
        with pytest.raises(ProviderRateLimitError):
            await rl_adapter.search("LM358N")

        # Resilience guard: Redis quota & circuit breaker
        guard = ProviderResilienceGuard(
            get_redis(),
            failure_threshold=2,
            cooldown_seconds=60,
        )
        await guard.consume_rate_and_quota(f"p4cf_q_{tag}", rpm_limit=1, daily_quota_limit=10)
        with pytest.raises((ProviderQuotaExhaustedError, ProviderRateLimitError)):
            await guard.consume_rate_and_quota(f"p4cf_q_{tag}", rpm_limit=1, daily_quota_limit=10)
        await guard.record_transient_failure(f"p4cf_b_{tag}")
        await guard.record_transient_failure(f"p4cf_b_{tag}")
        with pytest.raises(ProviderCircuitOpenError):
            await guard.consume_rate_and_quota(f"p4cf_b_{tag}", rpm_limit=30, daily_quota_limit=100)

        # 3. Seed catalog + FX + offers through normalizer -> compare
        async with async_session_factory() as session:
            admin_user = await session.get(User, admin_id)
            assert admin_user is not None
            session.add(ProductCategory(id=cat_id, slug=f"wfb-{tag}", name=f"WFB {tag}"))
            ti_brand = (
                await session.execute(select(Brand).where(Brand.name == "Texas Instruments"))
            ).scalar_one_or_none()
            ti_brand_created = ti_brand is None
            if ti_brand is None:
                ti_brand = Brand(id=new_uuid7(), name="Texas Instruments", slug="texas-instruments")
                session.add(ti_brand)
                await session.flush()
            wfb_brand_id = ti_brand.id
            session.add_all(
                [
                    Seller(
                        id=s1_id,
                        name=f"WFB-Conf-{tag}",
                        seller_type="distributor",
                        domain=f"s1-{tag}.ex.in",
                        reliability_score=Decimal("0.910"),
                        reliability_evidence_basis="Authorized distributor test",
                    ),
                    Seller(id=s2_id, name=f"WFB-NoShip-{tag}", seller_type="retailer", domain=f"s2-{tag}.ex.in"),
                    Seller(id=s3_id, name=f"WFB-TaxEx-{tag}", seller_type="retailer", domain=f"s3-{tag}.ex.in"),
                ]
            )
            session.add(
                SourceProvenance(
                    id=prov_id, source_type="official_api", provider_name="mouser", fetched_at=now
                )
            )
            await session.flush()
            session.add(
                Product(
                    id=prod_id,
                    category_id=cat_id,
                    brand_id=wfb_brand_id,
                    slug=f"wfb-p-{tag}",
                    title="OpAmp Kit",
                )
            )
            await session.flush()
            session.add(
                ProductVariant(
                    id=var_id,
                    product_id=prod_id,
                    sku_fingerprint=compute_sku_fingerprint(
                        category_family=f"wfb-{tag}",
                        brand_name="Texas Instruments",
                        primary_id=mouser_mpn,
                        differentiators={},
                        region_code="IN",
                    ),
                    variant_label="DIP-8",
                    mpn_or_isbn=mouser_mpn,
                    region_code="IN",
                    differentiators={},
                )
            )
            await session.flush()

            # CF-03: Connected pipeline — pass MouserAdapter's actual RawProviderItem directly
            # into ingest_provider_item() -> normalize_and_upsert_offer() -> /compare.
            pre_seller = (
                await session.execute(select(Seller).where(Seller.name == adapter_item.seller_name))
            ).scalar_one_or_none()
            db_mouser_in_sess = (
                await session.execute(select(ProviderConfig).where(ProviderConfig.provider_key == "mouser_in"))
            ).scalar_one()
            ing_res = await ingest_provider_item(
                session, provider=db_mouser_in_sess, item=adapter_item
            )
            assert ing_res.match_status == "exact_match"
            assert ing_res.canonical_variant_id == var_id
            assert ing_res.mapping_id is not None
            assert ing_res.provenance_id is not None
            ing_prov_id = ing_res.provenance_id
            ing_mapping = await session.get(SellerProductMapping, ing_res.mapping_id)
            assert ing_mapping is not None
            ing_seller_id = ing_mapping.seller_id
            ing_seller_created = pre_seller is None
            ing_prov = await session.get(SourceProvenance, ing_prov_id)
            assert ing_prov is not None
            assert ing_prov.provider_name == "mouser_in"
            assert ing_prov.source_type == "official_api"

            assert adapter_item.offer is not None
            assert adapter_item.offer.selling_price is not None
            assert adapter_item.external_url is not None
            r_adapter_offer = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=ing_mapping.seller_id,
                    provenance_id=ing_prov_id,
                    source_type=ing_prov.source_type,
                    seller_url=adapter_item.external_url,
                    current_price=adapter_item.offer.selling_price,
                    currency=adapter_item.offer.currency or "INR",
                    shipping_charge=adapter_item.offer.shipping_charge,
                    tax_status="unknown",
                    availability=adapter_item.offer.availability,  # type: ignore[arg-type]
                    mapping_id=ing_mapping.id,
                    observed_at=adapter_item.offer.observed_at,
                ),
                now=now,
            )
            assert r_adapter_offer.offer.variant_id == var_id
            assert r_adapter_offer.offer.current_price == Decimal("920.00")
            assert r_adapter_offer.offer.seller_id == ing_mapping.seller_id
            assert r_adapter_offer.offer.provenance_id == ing_prov_id
            assert r_adapter_offer.offer.seller_url == adapter_item.external_url
            adapter_offer_id = r_adapter_offer.offer.id

            wfb_pc = (await session.execute(select(ProviderConfig).limit(1))).scalar_one()
            session.add_all(
                [
                    SellerProductMapping(
                        id=m1_id,
                        provider_config_id=wfb_pc.id,
                        seller_id=s1_id,
                        external_item_id="S1-1",
                        canonical_variant_id=var_id,
                        match_status="exact_match",
                        raw_title="OpAmp",
                        raw_payload_hash=f"wfbm1_{tag}",
                    ),
                    SellerProductMapping(
                        id=m2_id,
                        seller_id=s2_id,
                        provider_config_id=wfb_pc.id,
                        external_item_id="S2-1",
                        canonical_variant_id=var_id,
                        match_status="exact_match",
                        raw_title="OpAmp",
                        raw_payload_hash=f"wfbm2_{tag}",
                    ),
                    SellerProductMapping(
                        id=m3_id,
                        seller_id=s3_id,
                        provider_config_id=wfb_pc.id,
                        external_item_id="S3-1",
                        canonical_variant_id=var_id,
                        match_status="exact_match",
                        raw_title="OpAmp",
                        raw_payload_hash=f"wfbm3_{tag}",
                    ),
                ]
            )
            await session.commit()

            # Fresh USD FX snapshot
            fx_ok = await admin_create_fx_snapshot(
                session,
                admin_user=admin_user,
                base_currency="USD",
                quote_currency="INR",
                rate=Decimal("84.0000"),
                source_name="RBI-Test",
                source_url=None,
                observed_at=now - timedelta(hours=1),
                expires_at=now + timedelta(hours=23),
                is_verified=True,
                client_ip="127.0.0.1",
            )
            fx_fresh_id = fx_ok.id

            # Valid USD offer normalized to INR
            r1 = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=s1_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                            seller_url=f"https://s1-{tag}.ex.in/opamp",
                    current_price=Decimal("10.00"),
                    currency="USD",
                    shipping_charge=Decimal("1.00"),
                    tax_status="included",
                    availability="in_stock",
                    mapping_id=m1_id,
                    observed_at=now,
                ),
                now=now,
            )
            assert r1.offer.current_price == Decimal("840.00")
            assert r1.offer.shipping_charge == Decimal("84.00")

            # Duplicate replay (same timestamp) -> created=False, 0 duplicate offers
            r1_dup = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=s1_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                            seller_url=f"https://s1-{tag}.ex.in/opamp",
                    current_price=Decimal("10.00"),
                    currency="USD",
                    shipping_charge=Decimal("1.00"),
                    tax_status="included",
                    availability="in_stock",
                    mapping_id=m1_id,
                    observed_at=now,
                ),
                now=now,
            )
            assert r1_dup.created is False

            # Out-of-order older observation -> ignored_stale=True
            r1_old = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=s1_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                            seller_url=f"https://s1-{tag}.ex.in/opamp",
                    current_price=Decimal("5.00"),
                    currency="USD",
                    shipping_charge=Decimal("1.00"),
                    tax_status="included",
                    availability="in_stock",
                    mapping_id=m1_id,
                    observed_at=now - timedelta(hours=2),
                ),
                now=now,
            )
            assert r1_old.ignored_stale is True
            assert r1_old.offer.current_price == Decimal("840.00")

            # CF-03: Separate, independent ANOMALY-FLAGGED offer (unexpired, active)
            await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=s1_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                    seller_url=f"https://s1-{tag}.ex.in/opamp-anomaly",
                    current_price=Decimal("840.00"),
                    currency="INR",
                    shipping_charge=Decimal("0.00"),
                    tax_status="included",
                    availability="in_stock",
                    mapping_id=m1_id,
                    observed_at=now,
                ),
                now=now,
            )
            r_anomaly = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=s1_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                    seller_url=f"https://s1-{tag}.ex.in/opamp-anomaly",
                    current_price=Decimal("1800.00"),
                    currency="INR",
                    shipping_charge=Decimal("0.00"),
                    tax_status="included",
                    availability="in_stock",
                    mapping_id=m1_id,
                    observed_at=now + timedelta(seconds=1),
                ),
                now=now,
            )
            assert r_anomaly.anomaly_flagged is True
            assert r_anomaly.offer.is_active is True
            assert r_anomaly.offer.expires_at is not None and r_anomaly.offer.expires_at > now

            # CF-03: Separate, independent EXPIRED offer (non-anomalous, otherwise eligible)
            r_expired = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=s1_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                    seller_url=f"https://s1-{tag}.ex.in/opamp-expired",
                    current_price=Decimal("400.00"),
                    currency="INR",
                    shipping_charge=Decimal("0.00"),
                    tax_status="included",
                    availability="in_stock",
                    mapping_id=m1_id,
                    observed_at=now,
                ),
                now=now,
            )
            assert r_expired.anomaly_flagged is False
            r_expired.offer.expires_at = now - timedelta(minutes=1)
            await session.flush()
            r_expired_id = r_expired.offer.id
            r_anomaly_id = r_anomaly.offer.id

            # Unknown shipping offer (shipping_charge=None)
            r2 = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=s2_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                            seller_url=f"https://s2-{tag}.ex.in/opamp",
                    current_price=Decimal("500.00"),
                    currency="INR",
                    shipping_charge=None,
                    tax_status="unknown",
                    availability="in_stock",
                    mapping_id=m2_id,
                    observed_at=now,
                ),
                now=now,
            )
            assert r2.offer.shipping_charge is None

            # Tax-excluded offer
            r3 = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=s3_id,
                    provenance_id=prov_id,
                    source_type="official_api",
                            seller_url=f"https://s3-{tag}.ex.in/opamp",
                    current_price=Decimal("700.00"),
                    currency="INR",
                    shipping_charge=Decimal("0.00"),
                    tax_status="excluded",
                    availability="in_stock",
                    mapping_id=m3_id,
                    observed_at=now,
                ),
                now=now,
            )
            assert r3.offer.tax_status == "excluded"

            # Stale FX (>72h) & unsupported currency refused
            stale_snap = FxRateSnapshot(
                id=fx_stale_id,
                base_currency="EUR",
                quote_currency="INR",
                rate=Decimal("90.0000"),
                source_name="OldFX",
                observed_at=now - timedelta(hours=80),
                expires_at=now + timedelta(hours=10),
                is_verified=True,
            )
            session.add(stale_snap)
            await session.flush()
            with pytest.raises((FxUnavailableError, OfferNormalizationError)):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        seller_id=s2_id,
                        provenance_id=prov_id,
                    source_type="official_api",
                                    seller_url=f"https://s2-{tag}.ex.in/eur",
                        current_price=Decimal("10.00"),
                        currency="EUR",
                        mapping_id=m2_id,
                        observed_at=now,
                    ),
                    now=now,
                )
            with pytest.raises((FxUnavailableError, OfferNormalizationError)):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        seller_id=s2_id,
                        provenance_id=prov_id,
                    source_type="official_api",
                                    seller_url=f"https://s2-{tag}.ex.in/jpy",
                        current_price=Decimal("1000.00"),
                        currency="JPY",
                        mapping_id=m2_id,
                        observed_at=now,
                    ),
                    now=now,
                )

            await session.commit()

        # Sweep marks ONLY the expired offer unavailable (anomaly offer stays active & unexpired)
        sweep = await sweep_expired_offers_drain(batch_size=50, now=now)
        assert sweep["expired_count"] >= 1
        async with async_session_factory() as session:
            exp_row = await session.get(Offer, r_expired_id)
            anom_row = await session.get(Offer, r_anomaly_id)
            assert exp_row is not None and exp_row.is_active is False
            assert exp_row.price_state == "unavailable"
            assert anom_row is not None and anom_row.is_active is True
            assert anom_row.anomaly_flagged is True

        # Compare endpoint verifies adapter-ingested offer + both independent exclusions
        cmp_resp = await client.get(f"/api/v1/variants/{var_id}/compare")
        assert cmp_resp.status_code == 200, cmp_resp.text
        data = cmp_resp.json()["data"]
        assert data["winners"]["cheapest"]["offer"]["comparable_total_inr"] == "924.00"
        assert data["winners"]["most_reliable"]["offer"]["seller"]["id"] == str(s1_id)
        assert data["lowest_base_price_unconfirmed_shipping"]["base_known_cost_inr"] == "500.00"
        # Verify the actual MouserAdapter-ingested offer surfaced in /compare
        adapter_in_compare = next(
            (o for o in data["active_new_offers"] if o["id"] == str(adapter_offer_id)),
            None,
        )
        assert adapter_in_compare is not None
        assert adapter_in_compare["current_price_inr"] == "920.00"
        assert adapter_in_compare["source_type"] == "official_api"
        assert adapter_in_compare["seller"]["name"] == "Mouser Electronics India"
        assert adapter_in_compare["shipping_unknown"] is True

        winner_ids = {
            data["winners"][k]["offer"]["id"]
            for k in ("cheapest", "best_value", "most_reliable")
            if data["winners"][k] is not None
        }
        active_ids = {o["id"] for o in data["active_new_offers"]}
        anomaly_ids = {o["id"] for o in data["excluded_anomaly_offers"]}

        # Expired offer excluded because expired (NOT in winners, active, or anomaly bucket)
        assert str(r_expired_id) not in winner_ids
        assert str(r_expired_id) not in active_ids
        assert str(r_expired_id) not in anomaly_ids

        # Unexpired anomaly offer excluded specifically via excluded_anomaly_offers bucket
        assert str(r_anomaly_id) not in winner_ids
        assert str(r_anomaly_id) not in active_ids
        assert str(r_anomaly_id) in anomaly_ids
    finally:
        r = get_redis()
        for pat in (f"prov:rpm:p4cf_q_{tag}:*", f"prov:quota:p4cf_q_{tag}:*", f"prov:cb:p4cf_b_{tag}:*"):
            keys = [k async for k in r.scan_iter(match=pat)]
            if keys:
                await r.delete(*keys)
        cleanup_sellers = [s1_id, s2_id, s3_id]
        if ing_seller_created and ing_seller_id is not None:
            cleanup_sellers.append(ing_seller_id)
        cleanup_provs = [prov_id]
        if ing_prov_id is not None:
            cleanup_provs.append(ing_prov_id)
        await _cleanup_entities(
            user_ids=[admin_id],
            variant_ids=[var_id],
            product_ids=[prod_id],
            category_ids=[cat_id],
            brand_ids=[wfb_brand_id] if (ti_brand_created and wfb_brand_id is not None) else None,
            seller_ids=cleanup_sellers,
            provenance_ids=cleanup_provs,
            fx_ids=[fx_fresh_id, fx_stale_id],
        )


# ---------------------------------------------------------------------------
# Workflow C — Price History & Correction Lifecycle E2E
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_workflow_c_price_history_and_corrections_e2e(client: AsyncClient) -> None:
    tag = uuid.uuid4().hex[:8]
    cat_id, prod_id, var1_id, var2_id = new_uuid7(), new_uuid7(), new_uuid7(), new_uuid7()
    seller_id, prov_off_id, prov_comm_id = new_uuid7(), new_uuid7(), new_uuid7()
    admin_id, _, _, _ = await _mk_user(client, "p4cf-wfc-adm", role="platform_admin")
    base_ts = datetime.now(UTC).replace(second=0, microsecond=0) - timedelta(days=12)

    try:
        async with async_session_factory() as session:
            session.add(ProductCategory(id=cat_id, slug=f"wfc-{tag}", name=f"WFC {tag}"))
            session.add(Seller(id=seller_id, name=f"WFCSeller-{tag}", seller_type="retailer"))
            session.add_all(
                [
                    SourceProvenance(
                        id=prov_off_id, source_type="official_api", provider_name="wfc_off", fetched_at=base_ts
                    ),
                    SourceProvenance(
                        id=prov_comm_id,
                        source_type="community_verified",
                        provider_name="wfc_comm",
                        fetched_at=base_ts,
                    ),
                ]
            )
            await session.flush()
            session.add(Product(id=prod_id, category_id=cat_id, slug=f"wfc-p-{tag}", title="Logic Analyzer"))
            await session.flush()
            session.add_all(
                [
                    ProductVariant(
                        id=var1_id, product_id=prod_id, sku_fingerprint=f"wfc-1-{tag}", variant_label="8ch"
                    ),
                    ProductVariant(
                        id=var2_id, product_id=prod_id, sku_fingerprint=f"wfc-2-{tag}", variant_label="16ch"
                    ),
                ]
            )
            await session.commit()

            url = f"https://{tag}.ex.in/la8"
            # 1. First observation
            o1 = await record_price_observation(
                session,
                PriceObservationInput(
                    variant_id=var1_id,
                    seller_id=seller_id,
                    provenance_id=prov_off_id,
                    amount=Decimal("2000.00"),
                    product_url=url,
                    observed_at=base_ts,
                ),
            )
            # 2. Identical replay -> deduplicated
            o1_dup = await record_price_observation(
                session,
                PriceObservationInput(
                    variant_id=var1_id,
                    seller_id=seller_id,
                    provenance_id=prov_off_id,
                    amount=Decimal("2000.00"),
                    product_url=url,
                    observed_at=base_ts,
                ),
            )
            # 3. Same-minute A -> B -> A preserved
            o_b = await record_price_observation(
                session,
                PriceObservationInput(
                    variant_id=var1_id,
                    seller_id=seller_id,
                    provenance_id=prov_off_id,
                    amount=Decimal("1900.00"),
                    product_url=url,
                    observed_at=base_ts,
                ),
            )
            o_a2 = await record_price_observation(
                session,
                PriceObservationInput(
                    variant_id=var1_id,
                    seller_id=seller_id,
                    provenance_id=prov_off_id,
                    amount=Decimal("2000.00"),
                    product_url=url,
                    observed_at=base_ts,
                ),
            )
            # 4. Community observation within 5m never suppresses or mixes with official
            o_comm = await record_price_observation(
                session,
                PriceObservationInput(
                    variant_id=var1_id,
                    seller_id=seller_id,
                    provenance_id=prov_comm_id,
                    amount=Decimal("999.00"),
                    product_url=url,
                    price_state="community_verified",
                    observed_at=base_ts + timedelta(minutes=2),
                ),
            )
            await session.commit()

            assert o1.recorded is True and o1.history_id is not None
            assert o1_dup.recorded is False
            assert o_b.recorded is True and o_a2.recorded is True
            assert o_comm.recorded is True

            # Insufficient history (<3 distinct days) -> has_sufficient_data=False
            h_short = await client.get(f"/api/v1/variants/{var1_id}/price-history?range=30d")
            assert h_short.status_code == 200
            assert h_short.json()["data"]["has_sufficient_data"] is False
            assert h_short.json()["data"]["summary"]["trend_direction"] is None
            # Community 999.00 must NOT appear in official summary min
            assert Decimal(h_short.json()["data"]["summary"]["min_observed_inr"]) >= Decimal("1900.00")

            # Add day 5 & day 10 observations (gap > 48h, falling trend)
            o_d5 = await record_price_observation(
                session,
                PriceObservationInput(
                    variant_id=var1_id,
                    seller_id=seller_id,
                    provenance_id=prov_off_id,
                    amount=Decimal("1800.00"),
                    product_url=url,
                    observed_at=base_ts + timedelta(days=5),
                ),
            )
            o_d10 = await record_price_observation(
                session,
                PriceObservationInput(
                    variant_id=var1_id,
                    seller_id=seller_id,
                    provenance_id=prov_off_id,
                    amount=Decimal("1500.00"),
                    product_url=url,
                    observed_at=base_ts + timedelta(days=10),
                ),
            )
            # Out-of-order observation for variant 2
            o_v2 = await record_price_observation(
                session,
                PriceObservationInput(
                    variant_id=var2_id,
                    seller_id=seller_id,
                    provenance_id=prov_off_id,
                    amount=Decimal("5000.00"),
                    product_url=f"https://{tag}.ex.in/la16",
                    observed_at=base_ts,
                ),
            )
            await session.commit()
            assert o_d5.history_id is not None and o_d10.history_id is not None
            assert o_v2.history_id is not None

            # Correction preserves original row immutably
            corr = await append_history_correction(
                session,
                target_history_id=o_d5.history_id,
                actor_user_id=admin_id,
                amount_inr=Decimal("1750.00"),
                reason="Verified invoice adjustment",
                client_ip="127.0.0.1",
            )
            # Retraction preserves original row immutably
            retract = await append_history_retraction(
                session,
                target_history_id=o_b.history_id,  # type: ignore[arg-type]
                actor_user_id=admin_id,
                reason="Duplicate typo observation",
                client_ip="127.0.0.1",
            )
            await session.commit()
            assert corr.supersedes_history_id == o_d5.history_id
            assert retract.supersedes_history_id == o_b.history_id
            orig_d5 = await session.get(PriceHistory, o_d5.history_id)
            assert orig_d5 is not None and orig_d5.amount == Decimal("1800.00")

            # Invalid cross-variant lineage rejected by validate_lineage_chain
            cross_child = PriceHistory(
                id=new_uuid7(),
                variant_id=var2_id,
                seller_id=seller_id,
                provenance_id=prov_off_id,
                amount=Decimal("100.00"),
                currency="INR",
                availability="in_stock",
                price_state="cached",
                freshness_tier="recent_24h",
                product_url=url,
                item_condition="new",
                tax_status="unknown",
                observed_at=base_ts + timedelta(days=11),
                record_kind="correction",
                supersedes_history_id=o_d5.history_id,
            )
            session.add(cross_child)
            await session.flush()
            with pytest.raises(PriceHistoryValidationError, match="crosses variant"):
                await validate_lineage_chain(session, cross_child.id)
            await session.delete(cross_child)
            await session.flush()

            # Check API series: gap_after=True, falling trend, retracted row excluded
            h_full = await client.get(f"/api/v1/variants/{var1_id}/price-history?range=30d")
            assert h_full.status_code == 200
            hdata = h_full.json()["data"]
            assert hdata["has_sufficient_data"] is True
            assert hdata["summary"]["trend_direction"] == "falling"
            assert any(pt["gap_after"] is True for pt in hdata["series"])
            assert all(pt["amount_inr"] != "1900.00" for pt in hdata["series"])
            assert any(pt["amount_inr"] == "1750.00" for pt in hdata["series"])
    finally:
        await _cleanup_entities(
            user_ids=[admin_id],
            variant_ids=[var1_id, var2_id],
            product_ids=[prod_id],
            category_ids=[cat_id],
            seller_ids=[seller_id],
            provenance_ids=[prov_off_id, prov_comm_id],
        )


# ---------------------------------------------------------------------------
# Workflow D — Comparison, Budget, EMI & Shopping Planner E2E
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_workflow_d_comparison_budget_emi_planner_e2e(client: AsyncClient) -> None:
    tag = uuid.uuid4().hex[:8]
    uid, tok, _, _ = await _mk_user(client, "p4cf-wfd", semester=3)
    hdr = {"Authorization": f"Bearer {tok}"}

    college_id, branch_id, subj_id, course_id = new_uuid7(), new_uuid7(), new_uuid7(), new_uuid7()
    cat_id, s_unrated_id, s_rated_id, prov_id = new_uuid7(), new_uuid7(), new_uuid7(), new_uuid7()
    p_priced, p_unpriced = new_uuid7(), new_uuid7()
    v_priced, v_unpriced = new_uuid7(), new_uuid7()
    now = datetime.now(UTC)

    try:
        async with async_session_factory() as session:
            session.add(College(id=college_id, name=f"WFD College {tag}", city="Bengaluru"))
            session.add(Branch(id=branch_id, code=f"WD{tag[:6]}", name=f"WFD Branch {tag}"))
            session.add(Subject(id=subj_id, code=f"WS{tag[:6]}", title="Circuits", category="lab"))
            session.add(ProductCategory(id=cat_id, slug=f"wfd-{tag}", name=f"WFD {tag}"))
            session.add_all(
                [
                    Seller(id=s_unrated_id, name=f"Unrated-{tag}", seller_type="retailer"),
                    Seller(
                        id=s_rated_id,
                        name=f"Rated-{tag}",
                        seller_type="distributor",
                        reliability_score=Decimal("0.880"),
                        reliability_evidence_basis="Authorized test",
                    ),
                ]
            )
            session.add(
                SourceProvenance(
                    id=prov_id, source_type="official_api", provider_name="wfd_off", fetched_at=now
                )
            )
            await session.flush()
            session.add(
                Course(
                    id=course_id,
                    college_id=college_id,
                    branch_id=branch_id,
                    semester_number=3,
                    subject_id=subj_id,
                )
            )
            session.add_all(
                [
                    Product(id=p_priced, category_id=cat_id, slug=f"wfd-p1-{tag}", title="DMM"),
                    Product(id=p_unpriced, category_id=cat_id, slug=f"wfd-p2-{tag}", title="Soldering Kit"),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    ProductVariant(
                        id=v_priced, product_id=p_priced, sku_fingerprint=f"wfd-v1-{tag}", variant_label="TrueRMS"
                    ),
                    ProductVariant(
                        id=v_unpriced, product_id=p_unpriced, sku_fingerprint=f"wfd-v2-{tag}", variant_label="60W"
                    ),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    Offer(
                        id=new_uuid7(),
                        variant_id=v_priced,
                        seller_id=s_unrated_id,
                        provenance_id=prov_id,
                        offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                        seller_url=f"https://u-{tag}.ex.in/dmm",
                        current_price=Decimal("2000.00"),
                        shipping_charge=Decimal("100.00"),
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
                    ),
                    Offer(
                        id=new_uuid7(),
                        variant_id=v_priced,
                        seller_id=s_rated_id,
                        provenance_id=prov_id,
                        offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                        seller_url=f"https://r-{tag}.ex.in/dmm",
                        current_price=Decimal("2200.00"),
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
                    ),
                ]
            )
            for title, pid, st in [
                ("DMM Tool", p_priced, "needed"),
                ("Soldering Kit", p_unpriced, "needed"),
                ("Lab Coat", None, "needed"),
                ("Owned Calc", p_priced, "owned"),
            ]:
                rid = new_uuid7()
                session.add(
                    AcademicResource(
                        id=rid,
                        course_id=course_id,
                        product_id=pid,
                        title=title,
                        resource_category="tool",
                        requirement_level="mandatory",
                        academic_rationale="Test",
                        is_demo_seed=True,
                    )
                )
                await session.flush()
                session.add(
                    StudentChecklistItem(
                        id=new_uuid7(), user_id=uid, academic_resource_id=rid, status=st
                    )
                )
            await session.commit()

        # 1. Comparison: 4 winners + dynamic renormalization (missing reliability never imputed as 0.50)
        cmp_r = await client.get(f"/api/v1/variants/{v_priced}/compare?budget_cap_inr=2150.00")
        assert cmp_r.status_code == 200
        cdata = cmp_r.json()["data"]
        assert cdata["winners"]["cheapest"]["offer"]["comparable_total_inr"] == "2100.00"
        assert cdata["winners"]["within_budget"]["offer"]["comparable_total_inr"] == "2100.00"
        assert cdata["winners"]["most_reliable"]["offer"]["seller"]["id"] == str(s_rated_id)
        # Verify unrated seller's best_value missing_criteria includes seller_reliability
        bv_entries = cdata["active_new_offers"]
        unrated_entry = next(e for e in bv_entries if e["seller"]["id"] == str(s_unrated_id))
        assert unrated_entry["seller"]["reliability_score"] is None
        bv_winner = cdata["winners"]["best_value"]
        assert bv_winner is not None
        if bv_winner["offer"]["seller"]["id"] == str(s_unrated_id):
            assert "seller_reliability" in bv_winner["missing_criteria"]
            assert bv_winner["evidence_coverage_pct"] < 100

        # 2. Semester budget CRUD + overflow boundary -> 422
        r_ovf = await client.put(
            "/api/v1/budget/semester/3",
            headers=hdr,
            json={
                "total_cap_inr": "9999999999.99",
                "category_allocations": {
                    "tools": "6000000000.00",
                    "books": "6000000000.00",
                },
            },
        )
        assert r_ovf.status_code == 422
        r_b = await client.put(
            "/api/v1/budget/semester/3",
            headers=hdr,
            json={
                "total_cap_inr": "5000.00",
                "category_allocations": {"tools": "3000.00", "books": "2000.00"},
            },
        )
        assert r_b.status_code == 200

        # 3. EMI calculator: reducing balance + 0% + exact principal reconciliation
        emi_res = calculate_emi(
            item_price_inr=Decimal("12000.00"),
            down_payment_inr=Decimal("2000.00"),
            annual_rate_pct=Decimal("12.00"),
            tenure_months=12,
            processing_fee_inr=Decimal("100.00"),
            fee_gst_pct=Decimal("18.00"),
        )
        assert emi_res.financed_principal_inr == Decimal("10000.00")
        assert sum(row.principal_inr for row in emi_res.schedule_preview) == Decimal("10000.00")
        assert emi_res.schedule_preview[-1].closing_balance_inr == Decimal("0.00")

        # 4. Shopping planner: 4 buckets with zero fabricated ₹0
        r_plan = await client.get("/api/v1/budget/shopping-plan", headers=hdr)
        assert r_plan.status_code == 200
        pdata = r_plan.json()["data"]
        assert len(pdata["items_priced"]) == 1
        assert pdata["items_priced"][0]["comparable_total_inr"] == "2100.00"
        assert len(pdata["items_unpriced"]) == 1
        assert len(pdata["items_unlinked_to_catalog"]) == 1
        assert pdata["items_owned_excluded"] == 1
        assert pdata["total_confirmed_tac_inr"] == "2100.00"
    finally:
        await _cleanup_entities(
            user_ids=[uid],
            variant_ids=[v_priced, v_unpriced],
            product_ids=[p_priced, p_unpriced],
            category_ids=[cat_id],
            seller_ids=[s_unrated_id, s_rated_id],
            provenance_ids=[prov_id],
            college_ids=[college_id],
            branch_ids=[branch_id],
            subject_ids=[subj_id],
        )


# ---------------------------------------------------------------------------
# Workflow E — Watchlists, Price Alerts & Notifications E2E
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_workflow_e_watchlist_alerts_notifications_e2e(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    tag = uuid.uuid4().hex[:8]
    uid, tok, _, _ = await _mk_user(client, "p4cf-wfe")
    uid_cap, tok_cap, _, _ = await _mk_user(client, "p4cf-wfe-cap")
    uid_pct, tok_pct, _, _ = await _mk_user(client, "p4cf-wfe-pct")
    uid_wrap, _tok_wrap, _, _ = await _mk_user(client, "p4cf-wfe-wrap")
    hdr = {"Authorization": f"Bearer {tok}"}
    hdr_cap = {"Authorization": f"Bearer {tok_cap}"}
    hdr_pct = {"Authorization": f"Bearer {tok_pct}"}
    cat_id, prod_id = new_uuid7(), new_uuid7()
    seller1_id, seller2_id, prov_id, prov_comm_id = new_uuid7(), new_uuid7(), new_uuid7(), new_uuid7()
    var_ids = [new_uuid7() for _ in range(WATCHLIST_MAX_ITEMS + 2)]
    var_pct_id = new_uuid7()
    wrap_var_ids = [new_uuid7(), new_uuid7(), new_uuid7()]
    now = datetime.now(UTC)

    try:
        async with async_session_factory() as session:
            session.add(ProductCategory(id=cat_id, slug=f"wfe-{tag}", name=f"WFE {tag}"))
            session.add_all(
                [
                    Seller(id=seller1_id, name=f"WFES1-{tag}", seller_type="retailer"),
                    Seller(id=seller2_id, name=f"WFES2-{tag}", seller_type="retailer"),
                    SourceProvenance(
                        id=prov_id, source_type="official_api", provider_name="wfe_off", fetched_at=now
                    ),
                    SourceProvenance(
                        id=prov_comm_id,
                        source_type="community_verified",
                        provider_name="wfe_comm",
                        fetched_at=now,
                    ),
                ]
            )
            await session.flush()
            session.add(Product(id=prod_id, category_id=cat_id, slug=f"wfe-p-{tag}", title="Scope"))
            await session.flush()
            session.add_all(
                [
                    ProductVariant(
                        id=vid,
                        product_id=prod_id,
                        sku_fingerprint=f"wfe-{tag}-{i}",
                        variant_label=f"V{i}",
                    )
                    for i, vid in enumerate([*var_ids, var_pct_id, *wrap_var_ids])
                ]
            )
            await session.flush()
            # Eligible live INR offer on var_ids[0], stale USD offer on var_ids[1],
            # valid fresh-FX USD offer on var_ids[2]
            session.add_all(
                [
                    Offer(
                        id=new_uuid7(),
                        variant_id=var_ids[0],
                        seller_id=seller1_id,
                        provenance_id=prov_id,
                        offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                        seller_url=f"https://s1-{tag}.ex.in/v0",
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
                    ),
                    Offer(
                        id=new_uuid7(),
                        variant_id=var_ids[1],
                        seller_id=seller1_id,
                        provenance_id=prov_id,
                        offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                        seller_url=f"https://s1-{tag}.ex.in/v1",
                        current_price=Decimal("800.00"),
                        native_price=Decimal("10.00"),
                        native_currency="USD",
                        fx_rate_to_inr=Decimal("80.0000"),
                        fx_observed_at=now - timedelta(hours=80),  # stale >72h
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
                    ),
                    Offer(
                        id=new_uuid7(),
                        variant_id=var_ids[2],
                        seller_id=seller1_id,
                        provenance_id=prov_id,
                        offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                        seller_url=f"https://s1-{tag}.ex.in/v2-fresh-usd",
                        current_price=Decimal("840.00"),
                        native_price=Decimal("10.00"),
                        native_currency="USD",
                        fx_rate_to_inr=Decimal("84.0000"),
                        fx_observed_at=now - timedelta(hours=1),  # fresh <72h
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
                    ),
                ]
            )
            # Bulk insert 99 watchlist items to test exact cap 100 -> 409
            session.add_all(
                [
                    StudentWatchlist(
                        id=new_uuid7(),
                        user_id=uid,
                        variant_id=var_ids[i],
                        target_budget_inr=Decimal("1500.00") if i in (1, 2) else None,
                    )
                    for i in range(1, WATCHLIST_MAX_ITEMS)
                ]
            )
            await session.commit()

        # 100th watchlist item succeeds; 101st returns 409
        assert (
            await client.post(
                "/api/v1/watchlist",
                headers=hdr,
                json={"variant_id": str(var_ids[0]), "target_budget_inr": "1200.00"},
            )
        ).status_code == 201
        assert (
            await client.post(
                "/api/v1/watchlist", headers=hdr, json={"variant_id": str(var_ids[-1])}
            )
        ).status_code == 409

        # CF-02A: Inspect actual watchlist JSON payload — stale FX excluded, fresh FX retained
        all_wl_items: list[dict[str, Any]] = []
        for pg in (1, 2):
            wl_r = await client.get(f"/api/v1/watchlist?page={pg}&page_size=50", headers=hdr)
            assert wl_r.status_code == 200
            all_wl_items.extend(wl_r.json()["data"])
        by_var = {item["variant_id"]: item for item in all_wl_items}
        stale_item = by_var[str(var_ids[1])]
        assert stale_item["best_offer_id"] is None
        assert stale_item["comparable_total_inr"] is None
        assert stale_item["base_known_cost_inr"] is None
        assert stale_item["target_delta_inr"] is None
        fresh_item = by_var[str(var_ids[2])]
        assert fresh_item["best_offer_id"] is not None
        assert fresh_item["comparable_total_inr"] == "840.00"
        assert fresh_item["target_delta_inr"] == "-660.00"
        wl_under = await client.get("/api/v1/watchlist?under_target_only=true&page_size=50", headers=hdr)
        assert wl_under.status_code == 200
        under_ids = {item["variant_id"] for item in wl_under.json()["data"]}
        assert str(var_ids[1]) not in under_ids
        assert str(var_ids[2]) in under_ids
        assert str(var_ids[0]) in under_ids
        # Verify caps on alerts: create 1 target alert on v0, test concurrent SKIP LOCKED
        a_r = await client.post(
            "/api/v1/price-alerts",
            headers=hdr,
            json={
                "variant_id": str(var_ids[0]),
                "target_price_inr": "1100.00",
                "cooldown_hours": 6,
            },
        )
        assert a_r.status_code == 201
        alert_id = uuid.UUID(a_r.json()["data"]["id"])

        # Seed MAX_ACTIVE-1 active alerts and verify active cap -> 409
        async with async_session_factory() as session:
            session.add_all(
                [
                    PriceAlert(
                        id=new_uuid7(),
                        user_id=uid,
                        variant_id=var_ids[i],
                        target_price_inr=Decimal("100.00"),
                        is_active=True,
                    )
                    for i in range(1, MAX_ACTIVE_ALERTS_PER_USER)
                ]
            )
            await session.commit()

        assert (
            await client.post(
                "/api/v1/price-alerts",
                headers=hdr,
                json={"variant_id": str(var_ids[30]), "target_price_inr": "100.00"},
            )
        ).status_code == 409

        # Concurrent SKIP LOCKED evaluation -> exactly 1 notification
        r1, r2 = await asyncio.gather(
            notif_service.evaluate_all_due_price_alerts(batch_size=50, max_batches=5, now=now),
            notif_service.evaluate_all_due_price_alerts(batch_size=50, max_batches=5, now=now),
        )
        assert (r1["triggered"] + r2["triggered"]) == 1

        # Add higher-price offer from seller2 after cooldown -> MUST NOT re-fire (CE-02)
        async with async_session_factory() as session:
            session.add(
                Offer(
                    id=new_uuid7(),
                    variant_id=var_ids[0],
                    seller_id=seller2_id,
                    provenance_id=prov_id,
                    offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    seller_url=f"https://s2-{tag}.ex.in/v0-high",
                    current_price=Decimal("1050.00"),
                    shipping_charge=Decimal("0.00"),
                    currency="INR",
                    availability="in_stock",
                    price_state="live",
                    freshness_tier="live_lt_15m",
                    last_verified_at=now + timedelta(hours=7),
                    expires_at=now + timedelta(days=7),
                    item_condition="new",
                    tax_status="included",
                    tax_included=True,
                    is_active=True,
                )
            )
            await session.commit()

        r_high = await notif_service.evaluate_all_due_price_alerts(
            batch_size=50, max_batches=5, now=now + timedelta(hours=7)
        )
        assert r_high["triggered"] == 0

        # Add strictly lower offer from seller2 after cooldown -> DOES fire
        async with async_session_factory() as session:
            session.add(
                Offer(
                    id=new_uuid7(),
                    variant_id=var_ids[0],
                    seller_id=seller2_id,
                    provenance_id=prov_id,
                    offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    seller_url=f"https://s2-{tag}.ex.in/v0-low",
                    current_price=Decimal("900.00"),
                    shipping_charge=Decimal("0.00"),
                    currency="INR",
                    availability="in_stock",
                    price_state="live",
                    freshness_tier="live_lt_15m",
                    last_verified_at=now + timedelta(hours=8),
                    expires_at=now + timedelta(days=7),
                    item_condition="new",
                    tax_status="included",
                    tax_included=True,
                    is_active=True,
                )
            )
            await session.commit()

        r_low = await notif_service.evaluate_all_due_price_alerts(
            batch_size=50, max_batches=5, now=now + timedelta(hours=8)
        )
        assert r_low["triggered"] == 1

        # CF-02B: Total alert cap (100 active + inactive) enforced via API + advisory lock
        async with async_session_factory() as session:
            session.add_all(
                [
                    PriceAlert(
                        id=new_uuid7(),
                        user_id=uid_cap,
                        variant_id=var_ids[i % len(var_ids)],
                        target_price_inr=Decimal("100.00"),
                        is_active=(i < 20),
                    )
                    for i in range(MAX_TOTAL_ALERTS_PER_USER - 1)
                ]
            )
            await session.commit()

        race_res = await asyncio.gather(
            client.post(
                "/api/v1/price-alerts",
                headers=hdr_cap,
                json={"variant_id": str(var_ids[0]), "target_price_inr": "100.00", "is_active": False},
            ),
            client.post(
                "/api/v1/price-alerts",
                headers=hdr_cap,
                json={"variant_id": str(var_ids[1]), "target_price_inr": "100.00", "is_active": False},
            ),
        )
        race_codes = sorted(resp.status_code for resp in race_res)
        assert race_codes == [201, 409]
        r_over_100 = next(resp for resp in race_res if resp.status_code == 409)
        assert "100" in r_over_100.text
        async with async_session_factory() as session:
            total_cap_cnt = int(
                (
                    await session.execute(
                        select(func.count(PriceAlert.id)).where(PriceAlert.user_id == uid_cap)
                    )
                ).scalar_one()
            )
            assert total_cap_cnt == MAX_TOTAL_ALERTS_PER_USER

        # CF-02C: Percentage-drop trigger (drop_pct_threshold) and boundary enforcement
        async with async_session_factory() as session:
            session.add(
                Offer(
                    id=new_uuid7(),
                    variant_id=var_pct_id,
                    seller_id=seller1_id,
                    provenance_id=prov_id,
                    offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    seller_url=f"https://s1-{tag}.ex.in/pct-base",
                    current_price=Decimal("1000.00"),
                    shipping_charge=Decimal("0.00"),
                    currency="INR",
                    availability="in_stock",
                    price_state="live",
                    freshness_tier="live_lt_15m",
                    last_verified_at=now + timedelta(hours=10),
                    expires_at=now + timedelta(days=7),
                    item_condition="new",
                    tax_status="included",
                    tax_included=True,
                    is_active=True,
                )
            )
            await session.commit()

        pct_alert_r = await client.post(
            "/api/v1/price-alerts",
            headers=hdr_pct,
            json={
                "variant_id": str(var_pct_id),
                "drop_pct_threshold": "15.00",
                "cooldown_hours": 6,
            },
        )
        assert pct_alert_r.status_code == 201, pct_alert_r.text
        pct_alert_id = uuid.UUID(pct_alert_r.json()["data"]["id"])
        assert pct_alert_r.json()["data"]["baseline_price_inr"] == "1000.00"

        # Non-qualifying 14% drop (860.00) must NOT trigger
        async with async_session_factory() as session:
            session.add(
                Offer(
                    id=new_uuid7(),
                    variant_id=var_pct_id,
                    seller_id=seller2_id,
                    provenance_id=prov_id,
                    offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    seller_url=f"https://s2-{tag}.ex.in/pct-860",
                    current_price=Decimal("860.00"),
                    shipping_charge=Decimal("0.00"),
                    currency="INR",
                    availability="in_stock",
                    price_state="live",
                    freshness_tier="live_lt_15m",
                    last_verified_at=now + timedelta(hours=10),
                    expires_at=now + timedelta(days=7),
                    item_condition="new",
                    tax_status="included",
                    tax_included=True,
                    is_active=True,
                )
            )
            await session.commit()
        r_pct_miss = await notif_service.evaluate_all_due_price_alerts(
            batch_size=50, max_batches=5, now=now + timedelta(hours=10)
        )
        assert r_pct_miss["triggered"] == 0
        async with async_session_factory() as session:
            pct_row = await session.get(PriceAlert, pct_alert_id)
            assert pct_row is not None and pct_row.trigger_count == 0

        # Qualifying exact 15% drop (850.00) MUST trigger exactly once
        async with async_session_factory() as session:
            session.add(
                Offer(
                    id=new_uuid7(),
                    variant_id=var_pct_id,
                    seller_id=seller2_id,
                    provenance_id=prov_id,
                    offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    seller_url=f"https://s2-{tag}.ex.in/pct-850",
                    current_price=Decimal("850.00"),
                    shipping_charge=Decimal("0.00"),
                    currency="INR",
                    availability="in_stock",
                    price_state="live",
                    freshness_tier="live_lt_15m",
                    last_verified_at=now + timedelta(hours=11),
                    expires_at=now + timedelta(days=7),
                    item_condition="new",
                    tax_status="included",
                    tax_included=True,
                    is_active=True,
                )
            )
            await session.commit()
        r_pct_hit = await notif_service.evaluate_all_due_price_alerts(
            batch_size=50, max_batches=5, now=now + timedelta(hours=11)
        )
        assert r_pct_hit["triggered"] == 1
        async with async_session_factory() as session:
            pct_row = await session.get(PriceAlert, pct_alert_id)
            assert pct_row is not None and pct_row.trigger_count == 1
            assert pct_row.last_triggered_price_inr == Decimal("850.00")
        pct_inbox = await client.get("/api/v1/notifications", headers=hdr_pct)
        assert pct_inbox.status_code == 200
        assert pct_inbox.json()["data"]["unread_count"] == 1
        assert "850.00" in json.dumps(pct_inbox.json()["data"]["items"])

        # CF-02D: Explicit Redis cursor wrap-around (wrapped is True) & exact trigger set
        wrap_now = now + timedelta(hours=12)
        wrap_alert_ids: list[uuid.UUID] = []
        async with async_session_factory() as session:
            # Mark prior active alerts inactive so wrap sweep observes ONLY these 3 alerts
            await session.execute(
                text("UPDATE price_alerts SET is_active = false WHERE user_id IN (:u1, :u2, :u3)"),
                {"u1": uid, "u2": uid_cap, "u3": uid_pct},
            )
            for wvid in wrap_var_ids:
                session.add(
                    Offer(
                        id=new_uuid7(),
                        variant_id=wvid,
                        seller_id=seller1_id,
                        provenance_id=prov_id,
                        offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                        seller_url=f"https://s1-{tag}.ex.in/wrap-{wvid.hex}",
                        current_price=Decimal("500.00"),
                        shipping_charge=Decimal("0.00"),
                        currency="INR",
                        availability="in_stock",
                        price_state="live",
                        freshness_tier="live_lt_15m",
                        last_verified_at=wrap_now,
                        expires_at=wrap_now + timedelta(days=7),
                        item_condition="new",
                        tax_status="included",
                        tax_included=True,
                        is_active=True,
                    )
                )
                wid = new_uuid7()
                wrap_alert_ids.append(wid)
                session.add(
                    PriceAlert(
                        id=wid,
                        user_id=uid_wrap,
                        variant_id=wvid,
                        target_price_inr=Decimal("600.00"),
                        is_active=True,
                    )
                )
            await session.commit()
        wrap_alert_ids.sort()
        r_redis = get_redis()
        await r_redis.set("cursor:price_alerts:after_id", str(wrap_alert_ids[-1]), ex=3600)
        notif_service.reset_sweep_cursor_fallback()
        r_wrap = await notif_service.evaluate_all_due_price_alerts(
            batch_size=2, max_batches=5, now=wrap_now
        )
        assert r_wrap["wrapped"] is True
        assert r_wrap["status"] == "completed"
        assert r_wrap["scanned"] == 3
        assert r_wrap["triggered"] == 3
        assert await r_redis.get("cursor:price_alerts:after_id") is None
        async with async_session_factory() as session:
            wrap_rows = (
                await session.execute(select(PriceAlert).where(PriceAlert.id.in_(wrap_alert_ids)))
            ).scalars().all()
            assert {wr.id for wr in wrap_rows if wr.trigger_count == 1} == set(wrap_alert_ids)
        r_wrap_dup = await notif_service.evaluate_all_due_price_alerts(
            batch_size=2, max_batches=5, now=wrap_now
        )
        assert r_wrap_dup["triggered"] == 0

        # Verify Redis outage fallback cursor still evaluates cleanly
        class _DownRedis:
            async def get(self, *_a: object, **_kw: object) -> None:
                raise RedisConnectionError("offline")

            async def set(self, *_a: object, **_kw: object) -> None:
                raise RedisConnectionError("offline")

            async def delete(self, *_a: object, **_kw: object) -> None:
                raise RedisConnectionError("offline")

        with monkeypatch.context() as mp:
            mp.setattr(notif_service, "get_redis", lambda: _DownRedis())
            r_fb = await notif_service.evaluate_all_due_price_alerts(
                batch_size=10, max_batches=5, now=wrap_now + timedelta(hours=25)
            )
            assert r_fb["scanned"] >= 1

        # Notification inbox pagination & mark-all-read
        inbox = await client.get("/api/v1/notifications?page=1&page_size=20", headers=hdr)
        assert inbox.status_code == 200
        assert inbox.json()["data"]["unread_count"] == 2
        assert (await client.post("/api/v1/notifications/read-all", headers=hdr)).status_code == 200
        inbox2 = await client.get("/api/v1/notifications?unread_only=true", headers=hdr)
        assert inbox2.json()["data"]["unread_count"] == 0
        assert alert_id is not None
    finally:
        r_clean = get_redis()
        await r_clean.delete("cursor:price_alerts:after_id")
        await _cleanup_entities(
            user_ids=[uid, uid_cap, uid_pct, uid_wrap],
            variant_ids=[*var_ids, var_pct_id, *wrap_var_ids],
            product_ids=[prod_id],
            category_ids=[cat_id],
            seller_ids=[seller1_id, seller2_id],
            provenance_ids=[prov_id, prov_comm_id],
        )


# ---------------------------------------------------------------------------
# Workflow F — Identity, Ownership & DPDP Erasure E2E
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_workflow_f_ownership_and_dpdp_e2e(client: AsyncClient) -> None:
    tag = uuid.uuid4().hex[:8]
    uid_a, tok_a, pw_a, email_a = await _mk_user(client, "p4cf-wff-a", semester=2)
    uid_b, tok_b, _, _ = await _mk_user(client, "p4cf-wff-b", semester=2)
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}

    cat_id, prod_id, var_id, seller_id, prov_id = (
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
    )
    now = datetime.now(UTC)

    try:
        async with async_session_factory() as session:
            session.add(ProductCategory(id=cat_id, slug=f"wff-{tag}", name=f"WFF {tag}"))
            session.add(Seller(id=seller_id, name=f"WFFSeller-{tag}", seller_type="retailer"))
            session.add(
                SourceProvenance(
                    id=prov_id, source_type="official_api", provider_name="wff_off", fetched_at=now
                )
            )
            await session.flush()
            session.add(Product(id=prod_id, category_id=cat_id, slug=f"wff-p-{tag}", title="Caliper"))
            await session.flush()
            session.add(
                ProductVariant(
                    id=var_id, product_id=prod_id, sku_fingerprint=f"wff-fp-{tag}", variant_label="150mm"
                )
            )
            await session.flush()
            session.add(
                Offer(
                    id=new_uuid7(),
                    variant_id=var_id,
                    seller_id=seller_id,
                    provenance_id=prov_id,
                    offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    seller_url=f"https://wff-{tag}.ex.in/c150",
                    current_price=Decimal("4500.00"),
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
            )
            session.add(
                PriceHistory(
                    id=new_uuid7(),
                    variant_id=var_id,
                    seller_id=seller_id,
                    provenance_id=prov_id,
                    amount=Decimal("4500.00"),
                    currency="INR",
                    availability="in_stock",
                    price_state="live",
                    freshness_tier="live_lt_15m",
                    product_url=f"https://wff-{tag}.ex.in/c150",
                    item_condition="new",
                    tax_status="included",
                    observed_at=now,
                    observation_dedup_hash=f"wff_h_{tag}",
                )
            )
            session.add(
                ShoppingList(id=new_uuid7(), user_id=uid_a, title="Sem 2 List", list_type="semester")
            )
            session.add(
                Notification(
                    id=new_uuid7(),
                    user_id=uid_a,
                    notif_type="price_drop",
                    title="Price drop",
                    body="Caliper dropped to INR 4500.00",
                    payload={"variant_id": str(var_id)},
                    channel="in_app",
                )
            )
            await session.commit()

        # User A creates budget, watchlist, and alert
        assert (
            await client.put("/api/v1/budget/semester/2", headers=hdr_a, json={"total_cap_inr": "8000.00"})
        ).status_code == 200
        assert (
            await client.post(
                "/api/v1/watchlist",
                headers=hdr_a,
                json={"variant_id": str(var_id), "notes": f"Secret note {email_a}"},
            )
        ).status_code == 201
        ar = await client.post(
            "/api/v1/price-alerts",
            headers=hdr_a,
            json={"variant_id": str(var_id), "target_price_inr": "4000.00"},
        )
        assert ar.status_code == 201
        alert_id = ar.json()["data"]["id"]

        # Invalid JWT -> 401
        r_bad_jwt = await client.get(
            "/api/v1/watchlist", headers={"Authorization": "Bearer bad.jwt.tok"}
        )
        assert r_bad_jwt.status_code == 401
        assert (await client.get("/api/v1/price-alerts")).status_code == 401

        # Cross-user IDOR -> 404 (not 403)
        assert (await client.get("/api/v1/budget/semester/2", headers=hdr_b)).status_code == 404
        assert (await client.delete(f"/api/v1/watchlist/{var_id}", headers=hdr_b)).status_code == 404
        r_idor_pa = await client.patch(
            f"/api/v1/price-alerts/{alert_id}", headers=hdr_b, json={"is_active": False}
        )
        assert r_idor_pa.status_code == 404
        assert (await client.delete(f"/api/v1/price-alerts/{alert_id}", headers=hdr_b)).status_code == 404

        # Zero PII leaked in notification body
        inbox_a = await client.get("/api/v1/notifications", headers=hdr_a)
        assert email_a not in json.dumps(inbox_a.json())

        # DPDP erasure deletes all 5 personal tables, preserves shared catalog & price_history
        er = await client.request(
            "DELETE",
            "/api/v1/profile",
            headers=hdr_a,
            json={"confirm_delete": True, "password": pw_a},
        )
        assert er.status_code in (200, 204), er.text

        async with async_session_factory() as session:
            for model in (StudentWatchlist, PriceAlert, Notification, Budget, ShoppingList):
                cnt = int(
                    (
                        await session.execute(
                            select(func.count(model.id)).where(model.user_id == uid_a)
                        )
                    ).scalar_one()
                )
                assert cnt == 0, f"Expected 0 rows in {model.__tablename__} after DPDP erase"
            # Shared catalog & price_history preserved
            assert await session.get(ProductVariant, var_id) is not None
            ph_cnt = int(
                (
                    await session.execute(
                        select(func.count(PriceHistory.id)).where(PriceHistory.variant_id == var_id)
                    )
                ).scalar_one()
            )
            assert ph_cnt == 1
            # Audit log contains zero plaintext email or personal note
            audits = (
                await session.execute(select(AuditLog).where(AuditLog.actor_user_id == uid_a))
            ).scalars().all()
            blob = json.dumps([a.metadata_json for a in audits])
            assert email_a not in blob
            assert "Secret note" not in blob
    finally:
        await _cleanup_entities(
            user_ids=[uid_a, uid_b],
            variant_ids=[var_id],
            product_ids=[prod_id],
            category_ids=[cat_id],
            seller_ids=[seller_id],
            provenance_ids=[prov_id],
        )


# ---------------------------------------------------------------------------
# Cross-Module Financial Invariants (All 11 Mandatory Assertions)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_cross_module_financial_invariants(client: AsyncClient) -> None:
    """Explicit end-to-end verification of all 11 mandatory cross-module financial invariants."""
    tag = uuid.uuid4().hex[:8]
    uid, tok, pw, _ = await _mk_user(client, "p4cf-inv", role="platform_admin", verification_status="id_verified")
    hdr = {"Authorization": f"Bearer {tok}"}

    cat_id, prod_id, var_id = new_uuid7(), new_uuid7(), new_uuid7()
    s_off_id, s_noship_id, s_taxex_id = new_uuid7(), new_uuid7(), new_uuid7()
    prov_off_id, prov_comm_id = new_uuid7(), new_uuid7()
    m_exact_id, m_quar_id = new_uuid7(), new_uuid7()
    fx_stale_id = new_uuid7()
    now = datetime.now(UTC)

    try:
        async with async_session_factory() as session:
            session.add(ProductCategory(id=cat_id, slug=f"inv-{tag}", name=f"INV {tag}"))
            session.add_all(
                [
                    Seller(id=s_off_id, name=f"InvOff-{tag}", seller_type="retailer"),
                    Seller(id=s_noship_id, name=f"InvNoShip-{tag}", seller_type="retailer"),
                    Seller(id=s_taxex_id, name=f"InvTaxEx-{tag}", seller_type="retailer"),
                    SourceProvenance(
                        id=prov_off_id, source_type="official_api", provider_name="inv_off", fetched_at=now
                    ),
                    SourceProvenance(
                        id=prov_comm_id,
                        source_type="community_verified",
                        provider_name="inv_comm",
                        fetched_at=now,
                    ),
                ]
            )
            await session.flush()
            session.add(Product(id=prod_id, category_id=cat_id, slug=f"inv-p-{tag}", title="Invariant Probe"))
            await session.flush()
            session.add(
                ProductVariant(
                    id=var_id, product_id=prod_id, sku_fingerprint=f"inv-fp-{tag}", variant_label="Std"
                )
            )
            await session.flush()
            inv_pc = (await session.execute(select(ProviderConfig).limit(1))).scalar_one()
            session.add_all(
                [
                    SellerProductMapping(
                        id=m_exact_id,
                        provider_config_id=inv_pc.id,
                        seller_id=s_off_id,
                        external_item_id="INV-EX",
                        canonical_variant_id=var_id,
                        match_status="exact_match",
                        raw_title="Probe",
                        raw_payload_hash=f"invm1_{tag}",
                    ),
                    SellerProductMapping(
                        id=m_quar_id,
                        seller_id=s_off_id,
                        provider_config_id=inv_pc.id,
                        external_item_id="INV-Q",
                        canonical_variant_id=None,
                        candidate_variant_id=var_id,
                        match_status="quarantined",
                        raw_title="Probe maybe",
                        raw_payload_hash=f"invm2_{tag}",
                    ),
                ]
            )
            session.add(
                FxRateSnapshot(
                    id=fx_stale_id,
                    base_currency="GBP",
                    quote_currency="INR",
                    rate=Decimal("105.0000"),
                    source_name="StaleGBP",
                    observed_at=now - timedelta(hours=90),
                    expires_at=now + timedelta(hours=5),
                    is_verified=True,
                )
            )
            await session.flush()

            # Invariant 1 & 2: quarantined identity rejected; exact match attaches to exact variant
            with pytest.raises(OfferNormalizationError):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        seller_id=s_off_id,
                        provenance_id=prov_off_id,
                    source_type="official_api",
                                    seller_url=f"https://inv-{tag}.ex.in/quar",
                        current_price=Decimal("100.00"),
                        mapping_id=m_quar_id,
                        observed_at=now,
                    ),
                    now=now,
                )
            off_ok = await normalize_and_upsert_offer(
                session,
                NormalizedOfferInput(
                    seller_id=s_off_id,
                    provenance_id=prov_off_id,
                    source_type="official_api",
                            seller_url=f"https://inv-{tag}.ex.in/ok",
                    current_price=Decimal("1500.00"),
                    shipping_charge=Decimal("50.00"),
                    tax_status="included",
                    availability="in_stock",
                    mapping_id=m_exact_id,
                    observed_at=now,
                ),
                now=now,
            )
            assert off_ok.offer.variant_id == var_id

            # Invariant 3: unknown shipping never yields confirmed comparable_total_inr
            off_ns = Offer(
                id=new_uuid7(),
                variant_id=var_id,
                seller_id=s_noship_id,
                provenance_id=prov_off_id,
                offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                seller_url=f"https://inv-{tag}.ex.in/ns",
                current_price=Decimal("900.00"),
                shipping_charge=None,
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
            # Invariant 4: tax_status='excluded' preserved, never treated as tax-inclusive
            off_te = Offer(
                id=new_uuid7(),
                variant_id=var_id,
                seller_id=s_taxex_id,
                provenance_id=prov_off_id,
                offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                seller_url=f"https://inv-{tag}.ex.in/te",
                current_price=Decimal("1200.00"),
                shipping_charge=Decimal("0.00"),
                currency="INR",
                availability="in_stock",
                price_state="live",
                freshness_tier="live_lt_15m",
                last_verified_at=now,
                expires_at=now + timedelta(days=7),
                item_condition="new",
                tax_status="excluded",
                tax_included=False,
                is_active=True,
            )
            # Invariant 6 & 7: community, expired & anomaly offers
            off_comm = Offer(
                id=new_uuid7(),
                variant_id=var_id,
                seller_id=s_off_id,
                provenance_id=prov_comm_id,
                offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                seller_url=f"https://inv-{tag}.ex.in/comm",
                current_price=Decimal("500.00"),
                shipping_charge=Decimal("0.00"),
                currency="INR",
                availability="in_stock",
                price_state="community_verified",
                freshness_tier="live_lt_15m",
                last_verified_at=now,
                expires_at=now + timedelta(days=7),
                item_condition="new",
                tax_status="included",
                tax_included=True,
                is_active=True,
            )
            off_anom = Offer(
                id=new_uuid7(),
                variant_id=var_id,
                seller_id=s_off_id,
                provenance_id=prov_off_id,
                offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                seller_url=f"https://inv-{tag}.ex.in/anom",
                current_price=Decimal("100.00"),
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
                anomaly_flagged=True,
            )
            session.add_all([off_ns, off_te, off_comm, off_anom])
            await session.flush()

            # Invariant 5: stale FX refused
            with pytest.raises((FxUnavailableError, OfferNormalizationError)):
                await normalize_and_upsert_offer(
                    session,
                    NormalizedOfferInput(
                        seller_id=s_off_id,
                        provenance_id=prov_off_id,
                    source_type="official_api",
                                    seller_url=f"https://inv-{tag}.ex.in/gbp",
                        current_price=Decimal("10.00"),
                        currency="GBP",
                        mapping_id=m_exact_id,
                        observed_at=now,
                    ),
                    now=now,
                )

            # Invariant 9: correction preserves original immutable row
            assert off_ok.history_id is not None
            await append_history_retraction(
                session,
                target_history_id=off_ok.history_id,
                actor_user_id=uid,
                reason="Invariant check",
                client_ip="127.0.0.1",
            )
            await session.commit()

            orig_hist = await session.get(PriceHistory, off_ok.history_id)
            assert orig_hist is not None and orig_hist.record_kind == "observation"

        # Compare verifies Invariants 3, 4, 6, 7, 8 together:
        # Per accepted 4C-B contract, community_verified retains its explicit label (never
        # masquerading as official); unknown-shipping, tax-excluded, and anomaly offers never win.
        cmp_r = await client.get(f"/api/v1/variants/{var_id}/compare")
        assert cmp_r.status_code == 200
        d = cmp_r.json()["data"]
        cheapest_off = d["winners"]["cheapest"]["offer"]
        assert cheapest_off["id"] not in {str(off_ns.id), str(off_te.id), str(off_anom.id)}
        if cheapest_off["id"] == str(off_comm.id):
            assert cheapest_off["price_state"] == "community_verified"
            assert cheapest_off["source_type"] == "community_verified"
        else:
            assert cheapest_off["id"] == str(off_ok.offer.id)
        assert d["winners"]["most_reliable"] is None  # Invariant 8: no fake 0.50 reliability
        assert d["lowest_base_price_unconfirmed_shipping"]["comparable_total_inr"] is None

        # Invariant 10: Alert at 1000.00 MUST NOT fire on community(500), anom(100), or noship
        ar = await client.post(
            "/api/v1/price-alerts",
            headers=hdr,
            json={"variant_id": str(var_id), "target_price_inr": "1000.00"},
        )
        assert ar.status_code == 201
        res_eval = await notif_service.evaluate_all_due_price_alerts(batch_size=50, max_batches=5, now=now)
        assert res_eval["triggered"] == 0

        # Invariant 11: DPDP erasure preserves shared catalog & price_history
        er = await client.request(
            "DELETE", "/api/v1/profile", headers=hdr, json={"confirm_delete": True, "password": pw}
        )
        assert er.status_code in (200, 204)
        async with async_session_factory() as session:
            assert (
                await session.execute(select(func.count(PriceAlert.id)).where(PriceAlert.user_id == uid))
            ).scalar_one() == 0
            assert (
                await session.execute(select(func.count(PriceHistory.id)).where(PriceHistory.variant_id == var_id))
            ).scalar_one() == 2  # original + retraction preserved
    finally:
        await _cleanup_entities(
            user_ids=[uid],
            variant_ids=[var_id],
            product_ids=[prod_id],
            category_ids=[cat_id],
            seller_ids=[s_off_id, s_noship_id, s_taxex_id],
            provenance_ids=[prov_off_id, prov_comm_id],
            fx_ids=[fx_stale_id],
        )
