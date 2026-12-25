"""Phase 4E end-to-end cross-module user journey tests (Open-World -> Compare -> Review -> Budget -> Admin)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select

from app.core.database import async_session_factory
from app.core.redis import get_redis
from app.core.security import create_access_token
from app.modules.auth_profiles.models import User
from app.modules.budget.models import Budget, StudentWatchlist
from app.modules.discovery.models import Product, ProductVariant, SellerProductMapping
from app.modules.discovery.open_world.extractors import ExtractedOffer
from app.modules.discovery.open_world.models import (
    DiscoveryCandidate,
    DiscoveryJob,
    SpecificationEvidence,
)
from app.modules.discovery.open_world.orchestrator import run_discovery_search
from app.modules.discovery.open_world.search_providers import (
    DiscoveredCandidatePayload,
    SourceDiscoveryBatch,
)
from app.modules.notifications.models import PriceAlert
from app.modules.pricing.models import Offer, PriceHistory, Seller
from app.modules.reviews.models import StudentExperience


class _StaticAdapter:
    def __init__(self, source_key: str, batch: SourceDiscoveryBatch) -> None:
        self.source_key = source_key
        self._batch = batch

    async def discover(self, source: Any, intent: Any) -> SourceDiscoveryBatch:
        _ = (source, intent)
        return self._batch


async def _make_user(*, role: str, verification_status: str) -> tuple[uuid.UUID, str]:
    uid = uuid.uuid4()
    email = f"p4e-{uid.hex[:8]}@example.test"
    async with async_session_factory() as db:
        db.add(
            User(
                id=uid,
                email=email,
                password_hash="argon2-test-placeholder",
                full_name="Phase 4E User",
                role=role,
                verification_status=verification_status,
                is_active=True,
                dpdp_consent_at=datetime.now(UTC),
            )
        )
        await db.commit()
    token, _ = create_access_token(user_id=uid, email=email, role=role)
    return uid, token


@pytest.mark.asyncio
async def test_phase4e_complete_student_and_admin_journey(client: AsyncClient) -> None:
    tag = uuid.uuid4().hex[:6].upper()
    sku_priced = f"P4E-PR-{tag}"
    sku_unpriced = f"P4E-UN-{tag}"

    created_variant_ids: list[uuid.UUID] = []
    created_job_ids: list[uuid.UUID] = []
    student_id, student_token = await _make_user(role="student", verification_status="email_verified")
    admin_id, admin_token = await _make_user(role="platform_admin", verification_status="email_verified")

    try:
        # 1. Discover an out-of-catalogue priced laptop AND an unpriced laptop via Open-World
        priced_cand = DiscoveredCandidatePayload(
            source_key="open_icecat",
            source_url=f"https://live.icecat.biz/api/?Brand=Lenovo&ProductCode={sku_priced}",
            title=f"Lenovo ThinkPad P16s Gen 3 {sku_priced}",
            brand="Lenovo",
            model_number=sku_priced,
            sku=sku_priced,
            specifications={
                "cpu": "Intel Core Ultra 7 155H",
                "ram_gb": "32 GB",
                "storage_gb": "1 TB",
                "display_inches": "16",
            },
            evidence_type="open_spec_catalog",
            source_type="open_spec_catalog",
            offer=ExtractedOffer(
                selling_price=Decimal("149990.00"),
                currency="INR",
                availability="in_stock",
                seller_url=f"https://example.org/p4e/{sku_priced}",
            ),
            seller_name=f"P4E Test Seller {tag}",
            seller_domain="example.org",
        )
        unpriced_cand = DiscoveredCandidatePayload(
            source_key="open_icecat",
            source_url=f"https://live.icecat.biz/api/?Brand=Dell&ProductCode={sku_unpriced}",
            title=f"Dell Precision 3591 {sku_unpriced}",
            brand="Dell",
            model_number=sku_unpriced,
            sku=sku_unpriced,
            specifications={
                "cpu": "Intel Core Ultra 7 165H",
                "ram_gb": "16 GB",
                "storage_gb": "512 GB",
            },
            evidence_type="open_spec_catalog",
            source_type="open_spec_catalog",
            offer=None,
        )

        async with async_session_factory() as db:
            owd_res = await run_discovery_search(
                db,
                raw_query=f"Lenovo ThinkPad {sku_priced} Dell {sku_unpriced}",
                category="laptops-workstations",
                adapters_override={
                    "open_icecat": _StaticAdapter(
                        "open_icecat",
                        SourceDiscoveryBatch(
                            source_key="open_icecat",
                            status="succeeded",
                            candidates=[priced_cand, unpriced_cand],
                            discovered_urls=[priced_cand.source_url, unpriced_cand.source_url],
                        ),
                    ),
                },
                bypass_cache=True,
            )
            await db.commit()
            created_job_ids.append(uuid.UUID(owd_res["job_id"]))
            discoveries = {d["model_number"]: d for d in owd_res["initial_verified_discoveries"]}
            assert sku_priced in discoveries
            assert sku_unpriced in discoveries
            assert discoveries[sku_unpriced]["price_state"] == "unavailable"
            assert discoveries[sku_priced]["shipping_unknown"] is True

            v_priced_id = uuid.UUID(discoveries[sku_priced]["variant_id"])
            v_unpriced_id = uuid.UUID(discoveries[sku_unpriced]["variant_id"])
            created_variant_ids.extend([v_priced_id, v_unpriced_id])

        # 2. Catalogue search + product detail reach both out-of-catalogue items consistently
        srch = await client.get(f"/api/v1/products/search?q={sku_priced}")
        assert srch.status_code == 200
        slug_priced = srch.json()["data"]["items"][0]["slug"]

        det = await client.get(f"/api/v1/products/{slug_priced}")
        assert det.status_code == 200
        assert det.json()["data"]["variants"][0]["id"] == str(v_priced_id)
        assert det.json()["data"]["is_demo_seed"] is False

        # 3. Side-by-side spec compare + offer compare preserve identity & honest states
        cmp_specs = await client.get(f"/api/v1/variants/compare-specs?ids={v_priced_id},{v_unpriced_id}")
        assert cmp_specs.status_code == 200
        assert len(cmp_specs.json()["data"]["variants"]) == 2
        assert len(cmp_specs.json()["data"]["attribute_rows"]) >= 3

        cmp_offers_un = await client.get(f"/api/v1/variants/{v_unpriced_id}/compare")
        assert cmp_offers_un.status_code == 200
        assert cmp_offers_un.json()["data"]["winners"]["cheapest"] is None

        # 4. S5 review intelligence + durability experience + heuristic audit transparency
        audit = await client.post(
            "/api/v1/reviews/audit-text",
            json={"body": "Used 6 months in lab for MATLAB and SolidWorks; good battery, loud fan."},
        )
        assert audit.status_code == 200
        assert audit.json()["data"]["model_version"] in {
            "lgbm-salminen-v1-calibrated",
            "heuristic-v1-transparent",
        }
        assert "advisory" in audit.json()["data"]["disclaimer"].lower()

        exp = await client.post(
            f"/api/v1/reviews/variants/{v_priced_id}/experiences",
            headers={"Authorization": f"Bearer {student_token}"},
            json={
                "months_owned": 6,
                "condition_now": "Solid",
                "endorsement_type": "recommended",
                "pros": "Fast builds",
            },
        )
        assert exp.status_code == 201

        rev_sum = await client.get(f"/api/v1/reviews/variants/{v_priced_id}")
        assert rev_sum.status_code == 200
        assert rev_sum.json()["data"]["student_experience_count"] == 1

        # 5. Watchlist, price alert, EMI calculator, semester budget, shopping planner, notifications
        w_add = await client.post(
            "/api/v1/watchlist",
            headers={"Authorization": f"Bearer {student_token}"},
            json={"variant_id": str(v_priced_id), "target_budget_inr": "140000.00"},
        )
        assert w_add.status_code == 201

        a_add = await client.post(
            "/api/v1/price-alerts",
            headers={"Authorization": f"Bearer {student_token}"},
            json={"variant_id": str(v_priced_id), "target_price_inr": "135000.00"},
        )
        assert a_add.status_code == 201

        emi = await client.get(
            "/api/v1/budget/emi-calculate?item_price_inr=149990&down_payment_inr=19990"
            "&annual_rate_pct=12&tenure_months=12&processing_fee_inr=499&fee_gst_pct=18"
        )
        assert emi.status_code == 200
        assert Decimal(emi.json()["data"]["monthly_emi_inr"]) > Decimal("0")

        bud = await client.put(
            "/api/v1/budget/semester/3",
            headers={"Authorization": f"Bearer {student_token}"},
            json={"total_cap_inr": "160000.00", "category_allocations": {}},
        )
        assert bud.status_code == 200

        plan = await client.get(
            "/api/v1/budget/shopping-plan?semester_number=3",
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert plan.status_code == 200

        inbox = await client.get(
            "/api/v1/notifications",
            headers={"Authorization": f"Bearer {student_token}"},
        )
        assert inbox.status_code == 200

        # 6. Admin providers & data-quality summary enforce platform_admin RBAC
        assert (
            await client.get(
                "/api/v1/admin/providers",
                headers={"Authorization": f"Bearer {student_token}"},
            )
        ).status_code == 403
        assert (
            await client.get(
                "/api/v1/admin/data-quality/summary",
                headers={"Authorization": f"Bearer {student_token}"},
            )
        ).status_code == 403

        admin_prov = await client.get(
            "/api/v1/admin/providers",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert admin_prov.status_code == 200
        assert all("api_key" not in p for p in admin_prov.json()["data"])

        admin_dq = await client.get(
            "/api/v1/admin/data-quality/summary",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert admin_dq.status_code == 200
        assert admin_dq.json()["data"]["products_open_world"] >= 2
    finally:
        async with async_session_factory() as db:
            await db.execute(delete(StudentExperience).where(StudentExperience.user_id == student_id))
            await db.execute(delete(StudentWatchlist).where(StudentWatchlist.user_id == student_id))
            await db.execute(delete(PriceAlert).where(PriceAlert.user_id == student_id))
            await db.execute(delete(Budget).where(Budget.user_id == student_id))
            if created_job_ids:
                await db.execute(delete(DiscoveryCandidate).where(DiscoveryCandidate.job_id.in_(created_job_ids)))
                await db.execute(delete(DiscoveryJob).where(DiscoveryJob.id.in_(created_job_ids)))
            if created_variant_ids:
                prod_ids = (
                    await db.execute(
                        select(ProductVariant.product_id).where(ProductVariant.id.in_(created_variant_ids))
                    )
                ).scalars().all()
                await db.execute(
                    delete(SpecificationEvidence).where(SpecificationEvidence.variant_id.in_(created_variant_ids))
                )
                await db.execute(delete(PriceHistory).where(PriceHistory.variant_id.in_(created_variant_ids)))
                await db.execute(delete(Offer).where(Offer.variant_id.in_(created_variant_ids)))
                await db.execute(
                    delete(SellerProductMapping).where(
                        SellerProductMapping.canonical_variant_id.in_(created_variant_ids)
                    )
                )
                await db.execute(
                    delete(DiscoveryCandidate).where(
                        DiscoveryCandidate.canonical_variant_id.in_(created_variant_ids)
                    )
                )
                await db.execute(delete(ProductVariant).where(ProductVariant.id.in_(created_variant_ids)))
                if prod_ids:
                    await db.execute(
                        delete(Product).where(Product.id.in_(prod_ids), Product.is_demo_seed.is_(False))
                    )
            await db.execute(delete(Seller).where(Seller.name == f"P4E Test Seller {tag}"))
            await db.execute(delete(User).where(User.id.in_([student_id, admin_id])))
            await db.commit()
        r = get_redis()
        keys = [k async for k in r.scan_iter(match="cache:owd:*")]
        if keys:
            await r.delete(*keys)
