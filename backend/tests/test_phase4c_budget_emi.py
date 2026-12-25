"""Phase 4C-D test suite: Decimal EMI calculator, semester budget CRUD, IDOR, DPDP, and 4-bucket planner."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncGenerator
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, localcontext
from types import SimpleNamespace
from typing import Any

import pytest
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import delete, func, select

from app.core import rate_limit
from app.core.config import settings
from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.redis import close_redis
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
from app.modules.budget.emi import EMI_DISCLAIMER, EmiValidationError, calculate_emi
from app.modules.budget.models import Budget
from app.modules.budget.planner import _select_best_offer, build_semester_shopping_plan
from app.modules.discovery.models import Product, ProductCategory, ProductVariant
from app.modules.pricing.models import Offer, Seller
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
    semester: int | None = None,
) -> tuple[uuid.UUID, str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    reg = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": pw, "full_name": prefix, "dpdp_consent": True},
    )
    assert reg.status_code in (200, 201), reg.text
    async with async_session_factory() as session:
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
    return uid, str(login.json()["data"]["access_token"]), pw


# ---------------------------------------------------------------------------
# 1. Pure Decimal EMI Calculator & HTTP Validation
# ---------------------------------------------------------------------------


def test_emi_zero_interest_and_hidden_fee_gst_exposure() -> None:
    res = calculate_emi(
        item_price_inr=Decimal("12000.00"),
        down_payment_inr=Decimal("0.00"),
        annual_rate_pct=Decimal("0.00"),
        tenure_months=12,
        processing_fee_inr=Decimal("0.00"),
    )
    assert res.emi_mode == "zero_interest"
    assert res.monthly_emi_inr == Decimal("1000.00")
    assert res.total_interest_inr == Decimal("0.00")
    assert res.total_payable_inr == Decimal("12000.00")
    assert res.effective_cost_vs_cash_inr == Decimal("0.00")
    assert res.effective_annualized_cost_pct == Decimal("0.00")
    assert sum(r.principal_inr for r in res.schedule_preview) == Decimal("12000.00")
    assert res.schedule_preview[-1].closing_balance_inr == Decimal("0.00")
    assert res.disclaimer == EMI_DISCLAIMER

    # "No-cost" 0% EMI with processing fee + 18% GST reveals true effective cost vs cash
    res_fee = calculate_emi(
        item_price_inr=Decimal("12000.00"),
        annual_rate_pct=Decimal("0.00"),
        tenure_months=6,
        processing_fee_inr=Decimal("199.00"),
        fee_gst_pct=Decimal("18.00"),
    )
    assert res_fee.fee_gst_inr == Decimal("35.82")
    assert res_fee.total_fees_with_gst_inr == Decimal("234.82")
    assert res_fee.effective_cost_vs_cash_inr == Decimal("234.82")
    assert res_fee.total_payable_inr == Decimal("12234.82")
    assert res_fee.effective_annualized_cost_pct > Decimal("0.00")

    # Odd split reconciles exact final-month paisa residual
    res_odd = calculate_emi(
        item_price_inr=Decimal("10000.00"),
        annual_rate_pct=Decimal("0.00"),
        tenure_months=3,
    )
    assert [r.payment_inr for r in res_odd.schedule_preview] == [
        Decimal("3333.33"),
        Decimal("3333.33"),
        Decimal("3333.34"),
    ]
    assert sum(r.principal_inr for r in res_odd.schedule_preview) == Decimal("10000.00")
    assert res_odd.schedule_preview[-1].closing_balance_inr == Decimal("0.00")


@pytest.mark.parametrize("rate_str", ["12.00", "18.00", "24.00"])
def test_emi_reducing_balance_rates_and_exact_reconciliation(rate_str: str) -> None:
    price = Decimal("80000.00")
    down = Decimal("20000.00")
    financed = price - down
    rate = Decimal(rate_str)
    tenure = 12
    res = calculate_emi(
        item_price_inr=price,
        down_payment_inr=down,
        annual_rate_pct=rate,
        tenure_months=tenure,
        processing_fee_inr=Decimal("500.00"),
        fee_gst_pct=Decimal("18.00"),
    )
    with localcontext() as ctx:
        ctx.prec = 28
        r = rate / Decimal("1200")
        factor = (Decimal("1") + r) ** tenure
        expected_emi = (financed * r * factor / (factor - Decimal("1"))).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
    assert res.emi_mode == "standard_reducing_balance"
    assert res.financed_principal_inr == financed
    assert abs(res.monthly_emi_inr - expected_emi) <= Decimal("0.01")
    assert len(res.schedule_preview) == tenure
    assert sum(row.principal_inr for row in res.schedule_preview) == financed
    assert res.schedule_preview[-1].closing_balance_inr == Decimal("0.00")
    assert res.total_payable_inr == down + sum(
        row.payment_inr for row in res.schedule_preview
    ) + Decimal("590.00")
    assert res.effective_cost_vs_cash_inr == res.total_payable_inr - price


def test_emi_boundaries_and_invalid_inputs() -> None:
    r1 = calculate_emi(
        item_price_inr=Decimal("100.00"), annual_rate_pct=Decimal("12.00"), tenure_months=1
    )
    assert r1.schedule_preview[0].closing_balance_inr == Decimal("0.00")

    r60 = calculate_emi(
        item_price_inr=Decimal("1000000.00"), annual_rate_pct=Decimal("48.00"), tenure_months=60
    )
    assert len(r60.schedule_preview) == 60
    assert sum(row.principal_inr for row in r60.schedule_preview) == Decimal("1000000.00")
    assert r60.schedule_preview[-1].closing_balance_inr == Decimal("0.00")

    for kwargs in (
        {"item_price_inr": Decimal("99.99"), "tenure_months": 6},
        {"item_price_inr": Decimal("1000.00"), "down_payment_inr": Decimal("1000.00"), "tenure_months": 6},
        {"item_price_inr": Decimal("1000.00"), "down_payment_inr": Decimal("999.999"), "tenure_months": 6},
        {"item_price_inr": Decimal("NaN"), "tenure_months": 6},
        {"item_price_inr": Decimal("Infinity"), "tenure_months": 6},
        {"item_price_inr": Decimal("1000.00"), "annual_rate_pct": Decimal("48.01"), "tenure_months": 6},
        {"item_price_inr": Decimal("1000.00"), "fee_gst_pct": Decimal("29.00"), "tenure_months": 6},
        {"item_price_inr": Decimal("1000.00"), "tenure_months": 0},
        {"item_price_inr": Decimal("1000.00"), "tenure_months": 61},
        {"item_price_inr": Decimal("1000.00"), "tenure_months": True},
        {"item_price_inr": 1000.0, "tenure_months": 6},  # type: ignore[arg-type]
    ):
        with pytest.raises(EmiValidationError):
            calculate_emi(**kwargs)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_emi_http_endpoint_and_auth_validation(client: AsyncClient) -> None:
    r_ok = await client.get(
        "/api/v1/budget/emi-calculate",
        params={
            "item_price_inr": "50000.00",
            "down_payment_inr": "10000.00",
            "annual_rate_pct": "12.00",
            "tenure_months": 12,
            "processing_fee_inr": "500.00",
            "fee_gst_pct": "18.00",
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    data = r_ok.json()["data"]
    assert data["emi_mode"] == "standard_reducing_balance"
    assert data["financed_principal_inr"] == "40000.00"
    assert data["fee_gst_inr"] == "90.00"
    assert data["schedule_preview"][-1]["closing_balance_inr"] == "0.00"
    assert "not a lender" in data["disclaimer"]

    # Invalid inputs -> 422
    assert (
        await client.get(
            "/api/v1/budget/emi-calculate",
            params={"item_price_inr": "10000", "down_payment_inr": "10000", "tenure_months": 6},
        )
    ).status_code == 422
    assert (
        await client.get(
            "/api/v1/budget/emi-calculate",
            params={"item_price_inr": "NaN", "tenure_months": 6},
        )
    ).status_code == 422
    assert (
        await client.get(
            "/api/v1/budget/emi-calculate",
            params={"item_price_inr": "10000", "tenure_months": 61},
        )
    ).status_code == 422
    # Invalid Bearer JWT rejected -> 401
    assert (
        await client.get(
            "/api/v1/budget/emi-calculate",
            params={"item_price_inr": "10000", "tenure_months": 6},
            headers={"Authorization": "Bearer invalid.jwt.token"},
        )
    ).status_code == 401


# ---------------------------------------------------------------------------
# 2. Semester Budget CRUD, Ownership, IDOR, Concurrency, Fail-Closed & DPDP
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_semester_budget_crud_idor_concurrency_and_fail_closed(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    uid_a, tok_a, pw_a = await _mk_user(client, "bud-a", semester=3)
    uid_b, tok_b, _ = await _mk_user(client, "bud-b", semester=3)
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}
    try:
        # Anonymous rejected -> 401
        assert (await client.get("/api/v1/budget/semesters")).status_code == 401
        assert (await client.get("/api/v1/budget/semester/3")).status_code == 401
        assert (
            await client.put("/api/v1/budget/semester/3", json={"total_cap_inr": "10000.00"})
        ).status_code == 401
        assert (await client.delete("/api/v1/budget/semester/3")).status_code == 401

        # Semester bounds & mass-assignment / allocation validation
        assert (
            await client.put(
                "/api/v1/budget/semester/0", headers=hdr_a, json={"total_cap_inr": "5000.00"}
            )
        ).status_code == 422
        assert (
            await client.put(
                "/api/v1/budget/semester/11", headers=hdr_a, json={"total_cap_inr": "5000.00"}
            )
        ).status_code == 422
        assert (
            await client.put(
                "/api/v1/budget/semester/3",
                headers=hdr_a,
                json={"total_cap_inr": "5000.00", "user_id": str(uid_b)},
            )
        ).status_code == 422
        assert (
            await client.put(
                "/api/v1/budget/semester/3",
                headers=hdr_a,
                json={
                    "total_cap_inr": "5000.00",
                    "category_allocations": {"textbook": "3000.00", "tool": "3000.00"},
                },
            )
        ).status_code == 422

        # Create -> Get -> List -> Update
        r_put = await client.put(
            "/api/v1/budget/semester/3",
            headers=hdr_a,
            json={
                "total_cap_inr": "15000.00",
                "category_allocations": {"textbook": "4000.00", "electronics_kit": "5000.00"},
            },
        )
        assert r_put.status_code == 200, r_put.text
        assert r_put.json()["data"]["total_cap_inr"] == "15000.00"
        assert r_put.json()["data"]["category_allocations"]["textbook"] == "4000.00"

        r_get = await client.get("/api/v1/budget/semester/3", headers=hdr_a)
        assert r_get.status_code == 200 and r_get.json()["data"]["total_cap_inr"] == "15000.00"

        r_list = await client.get("/api/v1/budget/semesters", headers=hdr_a)
        assert r_list.status_code == 200 and len(r_list.json()["data"]) == 1

        # IDOR: User B cannot see or delete User A's budget
        assert (await client.get("/api/v1/budget/semester/3", headers=hdr_b)).status_code == 404
        assert (await client.delete("/api/v1/budget/semester/3", headers=hdr_b)).status_code == 404
        assert (await client.get("/api/v1/budget/semesters", headers=hdr_b)).json()["data"] == []

        # Concurrent PUT upsert race leaves strictly 1 row with no HTTP 500
        async def _upsert(val: str) -> int:
            resp = await client.put(
                "/api/v1/budget/semester/4",
                headers=hdr_a,
                json={"total_cap_inr": val},
            )
            return resp.status_code

        statuses = await asyncio.gather(*[_upsert(f"{10000 + i}.00") for i in range(5)])
        assert all(s == 200 for s in statuses)
        async with async_session_factory() as session:
            cnt = int(
                (
                    await session.execute(
                        select(func.count(Budget.id)).where(
                            Budget.user_id == uid_a, Budget.semester_number == 4
                        )
                    )
                ).scalar_one()
            )
            assert cnt == 1

        # Delete semester 4 -> 204, subsequent GET -> 404
        assert (await client.delete("/api/v1/budget/semester/4", headers=hdr_a)).status_code == 204
        assert (await client.get("/api/v1/budget/semester/4", headers=hdr_a)).status_code == 404

        # Audit logs recorded
        async with async_session_factory() as session:
            actions = (
                await session.execute(
                    select(AuditLog.action).where(AuditLog.actor_user_id == uid_a)
                )
            ).scalars().all()
            assert "budget.semester_upserted" in actions
            assert "budget.semester_deleted" in actions

        # Fail-closed 503 when Redis is unavailable on budget write
        class _DownRedis:
            async def eval(self, *args: object, **kwargs: object) -> None:
                raise RedisConnectionError("Redis offline")

        with monkeypatch.context() as mp:
            mp.setattr(settings, "rate_limit_enabled", True)
            mp.setattr(rate_limit, "get_redis", lambda: _DownRedis())
            assert (
                await client.put(
                    "/api/v1/budget/semester/3",
                    headers=hdr_a,
                    json={"total_cap_inr": "12000.00"},
                )
            ).status_code == 503
            assert (
                await client.delete("/api/v1/budget/semester/3", headers=hdr_a)
            ).status_code == 503

        # DPDP erasure purges user's budgets while keeping User A's shared catalog safe
        r_erase = await client.request(
            "DELETE",
            "/api/v1/profile",
            headers=hdr_a,
            json={"confirm_delete": True, "password": pw_a},
        )
        assert r_erase.status_code in (200, 204), r_erase.text
        async with async_session_factory() as session:
            rem_budgets = int(
                (
                    await session.execute(
                        select(func.count(Budget.id)).where(Budget.user_id == uid_a)
                    )
                ).scalar_one()
            )
            prof = (
                await session.execute(select(StudentProfile).where(StudentProfile.user_id == uid_a))
            ).scalar_one()
            assert rem_budgets == 0
            assert prof.semester_budget_inr == Decimal("0.00")
    finally:
        async with async_session_factory() as session:
            await session.execute(delete(Budget).where(Budget.user_id.in_([uid_a, uid_b])))
            await session.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_([uid_a, uid_b])))
            await session.execute(delete(User).where(User.id.in_([uid_a, uid_b])))
            await session.commit()


# ---------------------------------------------------------------------------
# 3. Budget-Aware 4-Bucket Shopping Planner
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_shopping_planner_four_buckets_shipping_tax_and_isolation(client: AsyncClient) -> None:
    tag = uuid.uuid4().hex[:8]
    uid_a, tok_a, _ = await _mk_user(client, "plan-a", semester=5)
    uid_b, tok_b, _ = await _mk_user(client, "plan-b", semester=5)
    uid_no_sem, tok_no_sem, _ = await _mk_user(client, "plan-nosem", semester=None)
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}"}
    hdr_no_sem = {"Authorization": f"Bearer {tok_no_sem}"}

    college_id, branch_id, subj_id, course_id = new_uuid7(), new_uuid7(), new_uuid7(), new_uuid7()
    cat_id, seller_id, prov_off_id, prov_comm_id = new_uuid7(), new_uuid7(), new_uuid7(), new_uuid7()
    prod_confirmed, prod_noship, prod_taxex, prod_unpriced, prod_inactive = (
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
        new_uuid7(),
    )
    var_c1, var_c2, var_ns, var_te, var_st, var_in = (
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
            session.add(College(id=college_id, name=f"Plan College {tag}", city="Bengaluru"))
            session.add(Branch(id=branch_id, code=f"PB{tag[:6]}", name=f"Plan Branch {tag}"))
            session.add(
                Subject(id=subj_id, code=f"PS{tag[:6]}", title="Plan Subject", category="theory")
            )
            session.add(ProductCategory(id=cat_id, slug=f"pcat-{tag}", name=f"PCat {tag}"))
            session.add(
                Seller(id=seller_id, name=f"PlanSeller {tag}", seller_type="retailer", domain=f"{tag}.ex.in")
            )
            session.add(
                SourceProvenance(
                    id=prov_off_id,
                    source_type="official_api",
                    provider_name="plan_off",
                    fetched_at=now,
                )
            )
            session.add(
                SourceProvenance(
                    id=prov_comm_id,
                    source_type="community_verified",
                    provider_name="plan_comm",
                    fetched_at=now,
                )
            )
            await session.flush()

            session.add(
                Course(
                    id=course_id,
                    college_id=college_id,
                    branch_id=branch_id,
                    semester_number=5,
                    subject_id=subj_id,
                )
            )
            session.add_all(
                [
                    Product(id=prod_confirmed, category_id=cat_id, slug=f"pc-{tag}", title="ConfirmedItem"),
                    Product(id=prod_noship, category_id=cat_id, slug=f"pn-{tag}", title="NoShipItem"),
                    Product(id=prod_taxex, category_id=cat_id, slug=f"pt-{tag}", title="TaxExItem"),
                    Product(id=prod_unpriced, category_id=cat_id, slug=f"pu-{tag}", title="UnpricedItem"),
                    Product(
                        id=prod_inactive,
                        category_id=cat_id,
                        slug=f"pi-{tag}",
                        title="InactiveItem",
                        is_active=False,
                    ),
                ]
            )
            await session.flush()
            session.add_all(
                [
                    ProductVariant(
                        id=var_c1, product_id=prod_confirmed, sku_fingerprint=f"fp1-{tag}", variant_label="V1"
                    ),
                    ProductVariant(
                        id=var_c2, product_id=prod_confirmed, sku_fingerprint=f"fp2-{tag}", variant_label="V2"
                    ),
                    ProductVariant(
                        id=var_ns, product_id=prod_noship, sku_fingerprint=f"fp3-{tag}", variant_label="NS"
                    ),
                    ProductVariant(
                        id=var_te, product_id=prod_taxex, sku_fingerprint=f"fp4-{tag}", variant_label="TE"
                    ),
                    ProductVariant(
                        id=var_st, product_id=prod_unpriced, sku_fingerprint=f"fp5-{tag}", variant_label="ST"
                    ),
                    ProductVariant(
                        id=var_in, product_id=prod_inactive, sku_fingerprint=f"fp6-{tag}", variant_label="IN"
                    ),
                ]
            )
            await session.flush()

            def _off(
                vid: uuid.UUID,
                price: str,
                ship: str | None,
                *,
                prov: uuid.UUID = prov_off_id,
                tax: str = "included",
                cond: str = "new",
                anom: bool = False,
                age_days: int = 0,
            ) -> Offer:
                ts = now - timedelta(days=age_days)
                return Offer(
                    id=new_uuid7(),
                    variant_id=vid,
                    seller_id=seller_id,
                    provenance_id=prov,
                    offer_url_hash=uuid.uuid4().hex + uuid.uuid4().hex,
                    seller_url=f"https://{tag}.ex.in/{vid.hex}",
                    current_price=Decimal(price),
                    shipping_charge=Decimal(ship) if ship is not None else None,
                    platform_fee=Decimal("0.00"),
                    other_charges=Decimal("0.00"),
                    currency="INR",
                    availability="in_stock",
                    price_state="live" if age_days == 0 else "cached",
                    freshness_tier="live_lt_15m" if age_days == 0 else "stale_gt_7d",
                    last_verified_at=ts,
                    expires_at=now + timedelta(days=30),
                    item_condition=cond,
                    tax_status=tax,
                    tax_included=(tax == "included"),
                    is_active=True,
                    anomaly_flagged=anom,
                )

            session.add_all(
                [
                    # Multi-variant confirmed: var_c2 total = 1000+50 = 1050 < var_c1 total = 1200+0 = 1200
                    _off(var_c1, "1200.00", "0.00"),
                    _off(var_c2, "1000.00", "50.00"),
                    # Unknown shipping offer
                    _off(var_ns, "400.00", None),
                    # Tax-excluded offer
                    _off(var_te, "600.00", "20.00", tax="excluded"),
                    # Stale, anomaly, and used offers on prod_unpriced -> excluded by default!
                    _off(var_st, "300.00", "0.00", age_days=10),
                    _off(var_st, "250.00", "0.00", anom=True),
                    _off(var_st, "200.00", "0.00", cond="used"),
                    # Active offer on inactive product -> must stay unpriced
                    _off(var_in, "150.00", "0.00"),
                ]
            )

            # Academic resources & checklist statuses covering all 4 buckets
            res_specs: list[tuple[str, uuid.UUID | None, str, str]] = [
                ("Confirmed Tool", prod_confirmed, "mandatory", "needed"),
                ("No-Ship Kit", prod_noship, "recommended", "planned"),
                ("Tax-Ex Scope", prod_taxex, "optional", "needed"),
                ("Unpriced Board", prod_unpriced, "mandatory", "needed"),
                ("Inactive Part", prod_inactive, "optional", "needed"),
                ("Unlinked Manual", None, "mandatory", "needed"),
                ("Owned Calc", prod_confirmed, "mandatory", "owned"),
                ("Purchased Book", prod_noship, "optional", "purchased"),
                ("Rented Probe", prod_taxex, "optional", "rented"),
                ("Skipped Cable", None, "optional", "skipped"),
            ]
            for title, pid, level, st in res_specs:
                rid = new_uuid7()
                session.add(
                    AcademicResource(
                        id=rid,
                        course_id=course_id,
                        product_id=pid,
                        title=title,
                        resource_category="tool",
                        requirement_level=level,
                        academic_rationale="Test rationale",
                        is_demo_seed=True,
                    )
                )
                await session.flush()
                session.add(
                    StudentChecklistItem(
                        id=new_uuid7(),
                        user_id=uid_a,
                        academic_resource_id=rid,
                        status=st,
                    )
                )
            await session.commit()

        # Onboarding incomplete -> 404
        assert (await client.get("/api/v1/budget/shopping-plan", headers=hdr_no_sem)).status_code == 404
        # Negative budget override -> 400
        assert (
            await client.get(
                "/api/v1/budget/shopping-plan",
                headers=hdr_a,
                params={"budget_cap_inr": "-100.00"},
            )
        ).status_code == 400

        # Save semester budget cap of 1000.00 -> confirmed 1050.00 exceeds cap by 50.00!
        assert (
            await client.put(
                "/api/v1/budget/semester/5",
                headers=hdr_a,
                json={"total_cap_inr": "1000.00"},
            )
        ).status_code == 200

        resp = await client.get("/api/v1/budget/shopping-plan", headers=hdr_a)
        assert resp.status_code == 200, resp.text
        plan = resp.json()["data"]
        assert plan["semester_number"] == 5
        assert plan["budget_cap_inr"] == "1000.00"
        assert plan["total_confirmed_tac_inr"] == "1050.00"
        assert plan["total_unconfirmed_shipping_base_inr"] == "1000.00"  # 400 (no-ship) + 600 (tax-ex)
        assert plan["remaining_budget_inr"] == "-50.00"
        assert plan["over_budget"] is True
        assert plan["items_owned_excluded"] == 4
        assert len(plan["items_priced"]) == 3
        assert len(plan["items_unpriced"]) == 2
        assert len(plan["items_unlinked_to_catalog"]) == 1

        by_title = {i["title"]: i for i in plan["items_priced"]}
        assert by_title["Confirmed Tool"]["selected_variant_id"] == str(var_c2)
        assert by_title["Confirmed Tool"]["comparable_total_inr"] == "1050.00"
        assert by_title["No-Ship Kit"]["comparable_total_inr"] is None
        assert by_title["No-Ship Kit"]["shipping_unknown"] is True
        assert by_title["Tax-Ex Scope"]["comparable_total_inr"] is None
        assert by_title["Tax-Ex Scope"]["tax_status"] == "excluded"
        assert len(plan["warnings"]) >= 4

        # mandatory_only=true keeps only Confirmed Tool, Unpriced Board, Unlinked Manual (+1 owned)
        r_mand = await client.get(
            "/api/v1/budget/shopping-plan", headers=hdr_a, params={"mandatory_only": "true"}
        )
        pm = r_mand.json()["data"]
        assert pm["items_owned_excluded"] == 1
        assert [i["title"] for i in pm["items_priced"]] == ["Confirmed Tool"]
        assert [i["title"] for i in pm["items_unpriced"]] == ["Unpriced Board"]
        assert [i["title"] for i in pm["items_unlinked_to_catalog"]] == ["Unlinked Manual"]

        # include_stale=true picks up stale offer on Unpriced Board
        r_stale = await client.get(
            "/api/v1/budget/shopping-plan", headers=hdr_a, params={"include_stale": "true"}
        )
        ps = r_stale.json()["data"]
        assert len(ps["items_priced"]) == 4
        assert len(ps["items_unpriced"]) == 1  # Inactive Part stays unpriced

        # Budget override works without modifying saved budget
        r_ovr = await client.get(
            "/api/v1/budget/shopping-plan", headers=hdr_a, params={"budget_cap_inr": "5000.00"}
        )
        assert r_ovr.json()["data"]["remaining_budget_inr"] == "3950.00"
        assert r_ovr.json()["data"]["over_budget"] is False

        # Cross-user isolation: User B sees empty plan
        r_b = await client.get("/api/v1/budget/shopping-plan", headers=hdr_b)
        pb = r_b.json()["data"]
        assert pb["items_priced"] == []
        assert pb["items_unpriced"] == []
        assert pb["items_unlinked_to_catalog"] == []
        assert pb["items_owned_excluded"] == 0
        assert pb["budget_cap_inr"] is None
    finally:
        async with async_session_factory() as session:
            await session.execute(delete(Budget).where(Budget.user_id.in_([uid_a, uid_b, uid_no_sem])))
            await session.execute(
                delete(StudentChecklistItem).where(
                    StudentChecklistItem.user_id.in_([uid_a, uid_b, uid_no_sem])
                )
            )
            await session.execute(delete(AcademicResource).where(AcademicResource.course_id == course_id))
            await session.execute(delete(Course).where(Course.id == course_id))
            await session.execute(delete(Subject).where(Subject.id == subj_id))
            await session.execute(delete(Branch).where(Branch.id == branch_id))
            await session.execute(delete(College).where(College.id == college_id))
            await session.execute(
                delete(Offer).where(
                    Offer.variant_id.in_([var_c1, var_c2, var_ns, var_te, var_st, var_in])
                )
            )
            await session.execute(
                delete(ProductVariant).where(
                    ProductVariant.id.in_([var_c1, var_c2, var_ns, var_te, var_st, var_in])
                )
            )
            await session.execute(
                delete(Product).where(
                    Product.id.in_([prod_confirmed, prod_noship, prod_taxex, prod_unpriced, prod_inactive])
                )
            )
            await session.execute(delete(ProductCategory).where(ProductCategory.id == cat_id))
            await session.execute(delete(Seller).where(Seller.id == seller_id))
            await session.execute(
                delete(SourceProvenance).where(SourceProvenance.id.in_([prov_off_id, prov_comm_id]))
            )
            await session.execute(
                delete(AuditLog).where(AuditLog.actor_user_id.in_([uid_a, uid_b, uid_no_sem]))
            )
            await session.execute(delete(User).where(User.id.in_([uid_a, uid_b, uid_no_sem])))
            await session.commit()


# ---------------------------------------------------------------------------
# 4. Targeted Remediation Regression Tests (CD-01 through CD-04)
# ---------------------------------------------------------------------------


class _PlannerRowTuple(tuple[Any, ...]):
    course_id: uuid.UUID
    subject_code: str
    subject_title: str
    product_is_active: bool | None
    product_deleted_at: datetime | None

    def __new__(
        cls,
        item: Any,
        res: Any,
        *,
        course_id: uuid.UUID,
        subject_code: str = "CS301",
        subject_title: str = "Data Structures",
        product_is_active: bool | None = True,
        product_deleted_at: datetime | None = None,
    ) -> _PlannerRowTuple:
        obj = super().__new__(cls, (item, res))
        obj.course_id = course_id
        obj.subject_code = subject_code
        obj.subject_title = subject_title
        obj.product_is_active = product_is_active
        obj.product_deleted_at = product_deleted_at
        return obj


def _mk_planner_row(
    *,
    product_id: uuid.UUID | None,
    title: str,
    status: str = "needed",
    product_is_active: bool | None = True,
) -> _PlannerRowTuple:
    item = SimpleNamespace(id=new_uuid7(), status=status)
    res = SimpleNamespace(
        id=new_uuid7(),
        product_id=product_id,
        title=title,
        resource_category="tool",
        requirement_level="mandatory",
    )
    return _PlannerRowTuple(
        item,
        res,
        course_id=new_uuid7(),
        product_is_active=product_is_active,
    )


def _mk_offer_join(
    price: str,
    shipping: str | None,
    *,
    offer_id: uuid.UUID | None = None,
    source_type: str = "official_api",
    tax_status: str = "included",
    verified_at: datetime,
    expires_at: datetime,
    seller_name: str | None = None,
) -> Any:
    offer = SimpleNamespace(
        id=offer_id if offer_id is not None else new_uuid7(),
        current_price=Decimal(price),
        shipping_charge=Decimal(shipping) if shipping is not None else None,
        platform_fee=Decimal("0.00"),
        other_charges=Decimal("0.00"),
        tax_status=tax_status,
        last_verified_at=verified_at,
        expires_at=expires_at,
        availability="in_stock",
        is_active=True,
        anomaly_flagged=False,
    )
    variant = SimpleNamespace(id=new_uuid7())
    seller = SimpleNamespace(name=seller_name or f"Seller-{source_type}-{price}")
    prov = SimpleNamespace(source_type=source_type)
    return (offer, variant, seller, prov, None)


@pytest.mark.asyncio
async def test_cd01_category_allocation_sum_overflow_and_max_cap(client: AsyncClient) -> None:
    uid, tok, _ = await _mk_user(client, "cd01-user", semester=3)
    hdr = {"Authorization": f"Bearer {tok}"}
    try:
        # Two individually valid allocations whose sum exceeds MAX_INR_AMOUNT -> 422 (never 500)
        r_overflow = await client.put(
            "/api/v1/budget/semester/3",
            headers=hdr,
            json={
                "total_cap_inr": "9999999999.99",
                "category_allocations": {
                    "a": "9999999999.99",
                    "b": "9999999999.99",
                },
            },
        )
        assert r_overflow.status_code == 422, r_overflow.text
        assert "exceeds total_cap_inr" in r_overflow.json()["detail"]

        # Allocation sum exceeding an ordinary cap -> 422
        r_over_cap = await client.put(
            "/api/v1/budget/semester/3",
            headers=hdr,
            json={
                "total_cap_inr": "5000.00",
                "category_allocations": {"textbooks": "3000.00", "labs": "2000.01"},
            },
        )
        assert r_over_cap.status_code == 422, r_over_cap.text

        async with async_session_factory() as session:
            cnt_before = int(
                (
                    await session.execute(select(func.count(Budget.id)).where(Budget.user_id == uid))
                ).scalar_one()
            )
            assert cnt_before == 0

        # Valid allocations totaling exactly MAX_INR_AMOUNT -> 200 and persisted accurately
        r_exact_max = await client.put(
            "/api/v1/budget/semester/3",
            headers=hdr,
            json={
                "total_cap_inr": "9999999999.99",
                "category_allocations": {
                    "hardware": "5000000000.00",
                    "software": "4999999999.99",
                },
            },
        )
        assert r_exact_max.status_code == 200, r_exact_max.text
        data = r_exact_max.json()["data"]
        assert data["total_cap_inr"] == "9999999999.99"
        assert data["category_allocations"] == {
            "hardware": "5000000000.00",
            "software": "4999999999.99",
        }
    finally:
        async with async_session_factory() as session:
            await session.execute(delete(Budget).where(Budget.user_id == uid))
            await session.execute(delete(AuditLog).where(AuditLog.actor_user_id == uid))
            await session.execute(delete(User).where(User.id == uid))
            await session.commit()


def test_cd02_over_budget_minimum_known_spend_and_uncertainty_warnings() -> None:
    now = datetime.now(UTC)
    exp = now + timedelta(days=10)
    p1, p2, p3 = new_uuid7(), new_uuid7(), new_uuid7()

    # 1. Confirmed costs alone exceed budget -> over_budget=True, confirmed warning
    plan_confirmed_over = build_semester_shopping_plan(
        semester_number=3,
        budget_cap_inr=Decimal("5000.00"),
        checklist_rows=[_mk_planner_row(product_id=p1, title="Laptop Stand")],
        offers_by_product={p1: [_mk_offer_join("5500.00", "0.00", verified_at=now, expires_at=exp)]},
        now=now,
    )
    assert plan_confirmed_over.over_budget is True
    assert plan_confirmed_over.total_confirmed_tac_inr == Decimal("5500.00")
    assert plan_confirmed_over.total_unconfirmed_shipping_base_inr == Decimal("0.00")
    assert plan_confirmed_over.remaining_budget_inr == Decimal("-500.00")
    assert any(
        "Confirmed delivered total exceeds semester budget cap by INR 500.00." in w
        for w in plan_confirmed_over.warnings
    )

    # 2. Confirmed (3000) + unconfirmed base (4000) > cap (5000), confirmed <= cap
    plan_min_over = build_semester_shopping_plan(
        semester_number=3,
        budget_cap_inr=Decimal("5000.00"),
        checklist_rows=[
            _mk_planner_row(product_id=p1, title="Confirmed 3k"),
            _mk_planner_row(product_id=p2, title="NoShip 4k"),
        ],
        offers_by_product={
            p1: [_mk_offer_join("3000.00", "0.00", verified_at=now, expires_at=exp)],
            p2: [_mk_offer_join("4000.00", None, verified_at=now, expires_at=exp)],
        },
        now=now,
    )
    assert plan_min_over.over_budget is True
    assert plan_min_over.total_confirmed_tac_inr == Decimal("3000.00")
    assert plan_min_over.total_unconfirmed_shipping_base_inr == Decimal("4000.00")
    assert plan_min_over.remaining_budget_inr == Decimal("2000.00")
    assert any(
        "INR 7000.00" in w and "INR 2000.00" in w and "final affordability remains uncertain" in w
        for w in plan_min_over.warnings
    )

    # 3. Known minimum spend within budget with all items confirmed -> no uncertainty warning
    plan_clean_under = build_semester_shopping_plan(
        semester_number=3,
        budget_cap_inr=Decimal("5000.00"),
        checklist_rows=[_mk_planner_row(product_id=p1, title="Confirmed 3k")],
        offers_by_product={p1: [_mk_offer_join("3000.00", "0.00", verified_at=now, expires_at=exp)]},
        now=now,
    )
    assert plan_clean_under.over_budget is False
    assert plan_clean_under.remaining_budget_inr == Decimal("2000.00")
    assert plan_clean_under.warnings == []

    # 4. Known minimum spend within budget, but unknown items remain -> explicit uncertainty warning
    plan_uncertain_under = build_semester_shopping_plan(
        semester_number=3,
        budget_cap_inr=Decimal("10000.00"),
        checklist_rows=[
            _mk_planner_row(product_id=p1, title="Confirmed 3k"),
            _mk_planner_row(product_id=p2, title="NoShip 2k"),
            _mk_planner_row(product_id=p3, title="Unpriced Item"),
            _mk_planner_row(product_id=None, title="Unlinked Manual"),
        ],
        offers_by_product={
            p1: [_mk_offer_join("3000.00", "0.00", verified_at=now, expires_at=exp)],
            p2: [_mk_offer_join("2000.00", None, verified_at=now, expires_at=exp)],
        },
        now=now,
    )
    assert plan_uncertain_under.over_budget is False
    assert plan_uncertain_under.total_confirmed_tac_inr == Decimal("3000.00")
    assert plan_uncertain_under.total_unconfirmed_shipping_base_inr == Decimal("2000.00")
    assert any(
        "final affordability cannot be confirmed" in w for w in plan_uncertain_under.warnings
    )


def test_cd03_official_over_community_precedence_and_tie_breaking() -> None:
    now = datetime.now(UTC)
    exp = now + timedelta(days=10)

    # 1. Official with unknown shipping beats community with known shipping (higher OR lower price)
    official_ns = _mk_offer_join(
        "500.00", None, source_type="official_api", verified_at=now, expires_at=exp, seller_name="OffNS"
    )
    comm_high = _mk_offer_join(
        "99999.00",
        "0.00",
        source_type="community_verified",
        verified_at=now,
        expires_at=exp,
        seller_name="CommHigh",
    )
    comm_low = _mk_offer_join(
        "100.00",
        "0.00",
        source_type="community_verified",
        verified_at=now,
        expires_at=exp,
        seller_name="CommLow",
    )
    picked_1a = _select_best_offer([comm_high, official_ns], include_stale=False, ref_now=now)
    assert picked_1a is not None and picked_1a.seller_name == "OffNS" and picked_1a.is_community is False
    picked_1b = _select_best_offer([comm_low, official_ns], include_stale=False, ref_now=now)
    assert picked_1b is not None and picked_1b.seller_name == "OffNS" and picked_1b.is_community is False

    # 2. Official with confirmed shipping beats cheaper community offer
    off_conf = _mk_offer_join(
        "1200.00", "0.00", source_type="official_api", verified_at=now, expires_at=exp, seller_name="OffConf"
    )
    comm_cheap = _mk_offer_join(
        "800.00",
        "0.00",
        source_type="community_verified",
        verified_at=now,
        expires_at=exp,
        seller_name="CommCheap",
    )
    picked_2 = _select_best_offer([comm_cheap, off_conf], include_stale=False, ref_now=now)
    assert picked_2 is not None and picked_2.seller_name == "OffConf"

    # 3. Multiple official offers: tier 0 (confirmed) < tier 1 (no-ship) < tier 2 (tax-excluded), price asc
    off_conf_hi = _mk_offer_join(
        "1500.00", "0.00", source_type="official_api", verified_at=now, expires_at=exp, seller_name="OffHi"
    )
    off_tax_ex = _mk_offer_join(
        "300.00",
        "0.00",
        source_type="official_api",
        tax_status="excluded",
        verified_at=now,
        expires_at=exp,
        seller_name="OffTaxEx",
    )
    picked_3a = _select_best_offer(
        [off_tax_ex, official_ns, off_conf_hi, off_conf], include_stale=False, ref_now=now
    )
    assert picked_3a is not None and picked_3a.seller_name == "OffConf"
    picked_3b = _select_best_offer([off_tax_ex, official_ns], include_stale=False, ref_now=now)
    assert picked_3b is not None and picked_3b.seller_name == "OffNS"

    # 4. Community-only offers still work and surface the community_verified warning
    pid = new_uuid7()
    plan_comm = build_semester_shopping_plan(
        semester_number=3,
        budget_cap_inr=Decimal("2000.00"),
        checklist_rows=[_mk_planner_row(product_id=pid, title="Comm Only Item")],
        offers_by_product={pid: [comm_cheap]},
        now=now,
    )
    assert len(plan_comm.items_priced) == 1
    assert plan_comm.items_priced[0].seller_name == "CommCheap"
    assert any("community_verified" in w for w in plan_comm.warnings)

    # 5. Equal-price deterministic tie-breaking: freshness tier -> timestamp -> UUID string
    id_small = uuid.UUID("00000000-0000-7000-8000-000000000001")
    id_large = uuid.UUID("00000000-0000-7000-8000-000000000002")
    o_recent_24h = _mk_offer_join(
        "1000.00",
        "0.00",
        verified_at=now - timedelta(hours=2),
        expires_at=exp,
        seller_name="Recent24h",
    )
    o_live_older = _mk_offer_join(
        "1000.00",
        "0.00",
        verified_at=now - timedelta(minutes=10),
        expires_at=exp,
        seller_name="LiveOlder",
    )
    o_live_newer_big = _mk_offer_join(
        "1000.00",
        "0.00",
        offer_id=id_large,
        verified_at=now - timedelta(minutes=2),
        expires_at=exp,
        seller_name="LiveNewerBigId",
    )
    o_live_newer_small = _mk_offer_join(
        "1000.00",
        "0.00",
        offer_id=id_small,
        verified_at=now - timedelta(minutes=2),
        expires_at=exp,
        seller_name="LiveNewerSmallId",
    )
    picked_tier = _select_best_offer([o_recent_24h, o_live_older], include_stale=False, ref_now=now)
    assert picked_tier is not None and picked_tier.seller_name == "LiveOlder"
    picked_ts = _select_best_offer(
        [o_live_older, o_live_newer_big], include_stale=False, ref_now=now
    )
    assert picked_ts is not None and picked_ts.seller_name == "LiveNewerBigId"
    picked_uuid = _select_best_offer(
        [o_live_newer_big, o_live_newer_small], include_stale=False, ref_now=now
    )
    assert picked_uuid is not None and picked_uuid.seller_name == "LiveNewerSmallId"


@pytest.mark.asyncio
async def test_cd04_emi_raw_bounds_sub_precision_rate_and_negative_zero(
    client: AsyncClient,
) -> None:
    # A. Raw pre-quantization bounds rejected (unit + HTTP)
    invalid_unit_cases: list[dict[str, Any]] = [
        {"item_price_inr": Decimal("99.995"), "tenure_months": 6},
        {"item_price_inr": Decimal("1000000.004"), "tenure_months": 6},
        {"item_price_inr": Decimal("1e1000"), "tenure_months": 6},
        {"item_price_inr": Decimal("100000.00"), "processing_fee_inr": Decimal("50000.004"), "tenure_months": 6},
        {"item_price_inr": Decimal("10000.00"), "annual_rate_pct": Decimal("48.004"), "tenure_months": 6},
        {"item_price_inr": Decimal("10000.00"), "fee_gst_pct": Decimal("28.004"), "tenure_months": 6},
        # B. Positive sub-0.01% rates rejected rather than silently downgrading to zero_interest
        {"item_price_inr": Decimal("10000.00"), "annual_rate_pct": Decimal("0.004"), "tenure_months": 12},
        {"item_price_inr": Decimal("10000.00"), "annual_rate_pct": Decimal("0.0001"), "tenure_months": 12},
        {"item_price_inr": Decimal("10000.00"), "annual_rate_pct": Decimal("1e-1000"), "tenure_months": 12},
    ]
    for kwargs in invalid_unit_cases:
        with pytest.raises(EmiValidationError):
            calculate_emi(**kwargs)

    # 0.005 rounds to 0.01% and stays in standard_reducing_balance mode
    r_half_bp = calculate_emi(
        item_price_inr=Decimal("10000.00"),
        annual_rate_pct=Decimal("0.005"),
        tenure_months=12,
    )
    assert r_half_bp.emi_mode == "standard_reducing_balance"
    assert r_half_bp.annual_rate_pct == Decimal("0.01")

    # C. Negative zero normalized to unsigned positive Decimal("0.00")
    r_neg0 = calculate_emi(
        item_price_inr=Decimal("10000.00"),
        down_payment_inr=Decimal("-0.00"),
        annual_rate_pct=Decimal("-0.00"),
        tenure_months=6,
        processing_fee_inr=Decimal("-0.00"),
        fee_gst_pct=Decimal("-0.00"),
    )
    assert r_neg0.emi_mode == "zero_interest"
    for zero_val in (
        r_neg0.down_payment_inr,
        r_neg0.annual_rate_pct,
        r_neg0.processing_fee_inr,
        r_neg0.fee_gst_pct,
        r_neg0.fee_gst_inr,
        r_neg0.total_fees_with_gst_inr,
        r_neg0.total_interest_inr,
        r_neg0.effective_cost_vs_cash_inr,
        r_neg0.effective_annualized_cost_pct,
        r_neg0.schedule_preview[-1].closing_balance_inr,
    ):
        assert zero_val == Decimal("0.00")
        assert not zero_val.is_signed()

    # HTTP checks for raw bounds, sub-precision rates, and -0.00 JSON serialization
    invalid_http_params: list[dict[str, Any]] = [
        {"item_price_inr": "99.995", "tenure_months": 6},
        {"item_price_inr": "1000000.004", "tenure_months": 6},
        {"item_price_inr": "1e1000", "tenure_months": 6},
        {"item_price_inr": "100000.00", "processing_fee_inr": "50000.004", "tenure_months": 6},
        {"item_price_inr": "10000.00", "annual_rate_pct": "48.004", "tenure_months": 6},
        {"item_price_inr": "10000.00", "fee_gst_pct": "28.004", "tenure_months": 6},
        {"item_price_inr": "10000.00", "annual_rate_pct": "0.004", "tenure_months": 12},
        {"item_price_inr": "10000.00", "annual_rate_pct": "0.0001", "tenure_months": 12},
        {"item_price_inr": "10000.00", "annual_rate_pct": "1e-1000", "tenure_months": 12},
    ]
    for params in invalid_http_params:
        resp = await client.get("/api/v1/budget/emi-calculate", params=params)
        assert resp.status_code == 422, f"{params} -> {resp.status_code}: {resp.text}"

    r_http_neg0 = await client.get(
        "/api/v1/budget/emi-calculate",
        params={
            "item_price_inr": "10000.00",
            "down_payment_inr": "-0.00",
            "annual_rate_pct": "-0.00",
            "tenure_months": 6,
            "processing_fee_inr": "-0.00",
            "fee_gst_pct": "-0.00",
        },
    )
    assert r_http_neg0.status_code == 200, r_http_neg0.text
    assert '"-0.00"' not in r_http_neg0.text
    body = r_http_neg0.json()["data"]
    assert body["down_payment_inr"] == "0.00"
    assert body["annual_rate_pct"] == "0.00"
    assert body["processing_fee_inr"] == "0.00"
    assert body["fee_gst_pct"] == "0.00"
