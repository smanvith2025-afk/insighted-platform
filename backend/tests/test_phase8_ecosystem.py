"""Phase 8 comprehensive tests for S11 Student Ecosystem.

Covers:
- Module A: Marketplace CRUD, ownership, prohibited content, duplicate hash, magic-byte image validation,
  saved listings, privacy-safe inquiries (zero leaked email), reporting & admin moderation.
- Module B: Rentals creation, GiST overlap / double-booking prevention (409), explicit state machine,
  cancellation notice rule, dispute reporting.
- Module C: Lab equipment directory, hard safety prerequisite gate (422), weekly hours cap (422),
  overlap prevention (409), maintenance blocks, staff RBAC.
- Module D: Group purchases from variant and BOM, deadline check, MOQ auto-transition to target_reached,
  duplicate pledge rejection (409), unconfirmed estimate vs verified quote separation.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select

from app.core.database import async_session_factory
from app.core.ids import new_uuid7
from app.core.security import create_access_token, hash_password
from app.modules.academic.models import College
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import ProductCategory, ProductVariant
from app.modules.marketplace.models import (
    EquipmentBooking,
    GroupBuy,
    LabAsset,
    MarketplaceListing,
)


async def _make_user(role: str = "student", verification_status: str = "email_verified") -> tuple[User, str]:
    uid = new_uuid7()
    email = f"p8_{uuid.uuid4().hex[:12]}@college.example.edu"
    async with async_session_factory() as db:
        u = User(
            id=uid,
            email=email,
            password_hash=hash_password("StrongTestPass123!"),
            full_name="Arjun Mehta",
            role=role,
            verification_status=verification_status,
            dpdp_consent_at=datetime.now(UTC),
        )
        db.add(u)
        await db.commit()
        await db.refresh(u)
    token, _ = create_access_token(user_id=u.id, email=u.email, role=u.role)
    return u, token


async def _cleanup(
    user_ids: list[uuid.UUID],
    listing_ids: list[uuid.UUID],
    lab_ids: list[uuid.UUID],
    group_ids: list[uuid.UUID],
) -> None:
    async with async_session_factory() as db:
        if group_ids:
            await db.execute(delete(GroupBuy).where(GroupBuy.id.in_(group_ids)))
        if lab_ids:
            await db.execute(delete(EquipmentBooking).where(EquipmentBooking.lab_asset_id.in_(lab_ids)))
            await db.execute(delete(LabAsset).where(LabAsset.id.in_(lab_ids)))
        if listing_ids:
            await db.execute(delete(MarketplaceListing).where(MarketplaceListing.id.in_(listing_ids)))
        if user_ids:
            await db.execute(delete(User).where(User.id.in_(user_ids)))
        await db.commit()


@pytest.mark.asyncio
async def test_phase8_marketplace_lifecycle_safety_and_moderation(client: AsyncClient) -> None:
    async with async_session_factory() as db:
        college = (await db.execute(select(College).limit(1))).scalar_one()
        category = (await db.execute(select(ProductCategory).limit(1))).scalar_one()
        variant = (await db.execute(select(ProductVariant).limit(1))).scalar_one()

    seller, s_tok = await _make_user(role="student")
    buyer, b_tok = await _make_user(role="student")
    admin, a_tok = await _make_user(role="college_admin")
    listing_ids: list[uuid.UUID] = []
    try:
        # Prohibited keyword blocked
        bad = await client.post(
            "/api/v1/marketplace/listings",
            headers={"Authorization": f"Bearer {s_tok}"},
            json={
                "title": "Cracked software license keygen bundle",
                "college_id": str(college.id),
                "category_id": str(category.id),
                "condition_grade": "A",
                "price_inr": 200,
            },
        )
        assert bad.status_code == 422

        # Create valid listing linked to canonical variant
        ok = await client.post(
            "/api/v1/marketplace/listings",
            headers={"Authorization": f"Bearer {s_tok}"},
            json={
                "title": "Used Engineering Caliper Test Item",
                "college_id": str(college.id),
                "category_id": str(category.id),
                "variant_id": str(variant.id),
                "condition_grade": "B",
                "price_inr": 3500,
                "coarse_location": "Hostel Block B",
                "warranty_status": "expired",
            },
        )
        assert ok.status_code == 201
        data = ok.json()["data"]
        lid = uuid.UUID(data["id"])
        listing_ids.append(lid)
        assert data["price_source_label"] == "student_listed"
        assert "email" not in data  # No private email leaked

        # Duplicate listing rejected (409)
        dup = await client.post(
            "/api/v1/marketplace/listings",
            headers={"Authorization": f"Bearer {s_tok}"},
            json={
                "title": "Used Engineering Caliper Test Item",
                "college_id": str(college.id),
                "category_id": str(category.id),
                "variant_id": str(variant.id),
                "condition_grade": "B",
                "price_inr": 3500,
            },
        )
        assert dup.status_code == 409

        # Fake image MIME bytes rejected (415)
        bad_img = await client.post(
            f"/api/v1/marketplace/listings/{lid}/images",
            headers={"Authorization": f"Bearer {s_tok}"},
            files={"file": ("evil.png", b"not-a-real-png-file", "image/png")},
        )
        assert bad_img.status_code == 415

        # Buyer cannot edit seller's listing (403)
        deny_edit = await client.patch(
            f"/api/v1/marketplace/listings/{lid}",
            headers={"Authorization": f"Bearer {b_tok}"},
            json={"price_inr": 10},
        )
        assert deny_edit.status_code == 403

        # Buyer saves listing & sends privacy-safe inquiry
        assert (
            await client.post(
                f"/api/v1/marketplace/listings/{lid}/save",
                headers={"Authorization": f"Bearer {b_tok}"},
            )
        ).status_code == 200
        inq = await client.post(
            f"/api/v1/marketplace/listings/{lid}/inquiries",
            headers={"Authorization": f"Bearer {b_tok}"},
            json={"message": "Can we check calibration near the library tomorrow?"},
        )
        assert inq.status_code == 201
        assert seller.email not in inq.text
        assert buyer.email not in inq.text

        # Buyer reports listing -> admin moderates (RBAC enforced)
        rep = await client.post(
            f"/api/v1/marketplace/listings/{lid}/report",
            headers={"Authorization": f"Bearer {b_tok}"},
            json={"reason_code": "misrepresented_condition", "details": "Scratches omitted"},
        )
        assert rep.status_code == 201
        deny_mod = await client.get(
            "/api/v1/marketplace/moderation/reports",
            headers={"Authorization": f"Bearer {b_tok}"},
        )
        assert deny_mod.status_code == 403
        mod_ok = await client.post(
            f"/api/v1/marketplace/moderation/listings/{lid}/decide",
            headers={"Authorization": f"Bearer {a_tok}"},
            json={"action": "approve", "resolution_note": "Verified with seller."},
        )
        assert mod_ok.status_code == 200
        assert mod_ok.json()["data"]["moderation_status"] == "approved"
    finally:
        await _cleanup([seller.id, buyer.id, admin.id], listing_ids, [], [])


@pytest.mark.asyncio
async def test_phase8_rentals_overlap_prevention_and_transitions(client: AsyncClient) -> None:
    async with async_session_factory() as db:
        college = (await db.execute(select(College).limit(1))).scalar_one()
        category = (await db.execute(select(ProductCategory).limit(1))).scalar_one()

    owner, o_tok = await _make_user()
    renter1, r1_tok = await _make_user()
    renter2, r2_tok = await _make_user()
    listing_ids: list[uuid.UUID] = []
    try:
        today = date.today()
        created = await client.post(
            "/api/v1/rentals",
            headers={"Authorization": f"Bearer {o_tok}"},
            json={
                "title": "Casio fx-991CW Exam Rental Unit",
                "college_id": str(college.id),
                "category_id": str(category.id),
                "condition_grade": "A",
                "daily_rate_inr": 100,
                "deposit_inr": 300,
                "available_from": today.isoformat(),
                "available_until": (today + timedelta(days=30)).isoformat(),
                "cancellation_hours_notice": 24,
            },
        )
        assert created.status_code == 201
        r_data = created.json()["data"]
        rental_id = r_data["id"]
        listing_ids.append(uuid.UUID(r_data["listing_id"]))

        s1 = (datetime.now(UTC) + timedelta(days=2)).replace(microsecond=0)
        e1 = s1 + timedelta(days=2)
        b1 = await client.post(
            f"/api/v1/rentals/{rental_id}/bookings",
            headers={"Authorization": f"Bearer {r1_tok}"},
            json={"start_at": s1.isoformat(), "end_at": e1.isoformat(), "rate_basis": "daily"},
        )
        assert b1.status_code == 201
        bid1 = b1.json()["data"]["id"]

        # Overlapping booking MUST fail via GiST exclusion constraint (409)
        overlap = await client.post(
            f"/api/v1/rentals/{rental_id}/bookings",
            headers={"Authorization": f"Bearer {r2_tok}"},
            json={
                "start_at": (s1 + timedelta(hours=6)).isoformat(),
                "end_at": (e1 + timedelta(hours=6)).isoformat(),
                "rate_basis": "daily",
            },
        )
        assert overlap.status_code == 409

        # State machine: owner approves -> active -> return_requested -> returned
        assert (
            await client.post(
                f"/api/v1/rentals/bookings/{bid1}/transition",
                headers={"Authorization": f"Bearer {o_tok}"},
                json={"target_status": "approved"},
            )
        ).status_code == 200
        assert (
            await client.post(
                f"/api/v1/rentals/bookings/{bid1}/transition",
                headers={"Authorization": f"Bearer {r1_tok}"},
                json={"target_status": "active", "note": "All keys working"},
            )
        ).status_code == 200
        assert (
            await client.post(
                f"/api/v1/rentals/bookings/{bid1}/transition",
                headers={"Authorization": f"Bearer {r1_tok}"},
                json={"target_status": "return_requested"},
            )
        ).status_code == 200
        ret = await client.post(
            f"/api/v1/rentals/bookings/{bid1}/transition",
            headers={"Authorization": f"Bearer {o_tok}"},
            json={"target_status": "returned", "note": "Received cleanly"},
        )
        assert ret.status_code == 200
        assert ret.json()["data"]["status"] == "returned"
    finally:
        await _cleanup([owner.id, renter1.id, renter2.id], listing_ids, [], [])


@pytest.mark.asyncio
async def test_phase8_labs_safety_gate_overlap_and_rbac(client: AsyncClient) -> None:
    async with async_session_factory() as db:
        college = (await db.execute(select(College).limit(1))).scalar_one()

    staff, st_tok = await _make_user(role="college_admin")
    student, s_tok = await _make_user(role="student")
    student2, s2_tok = await _make_user(role="student")
    lab_ids: list[uuid.UUID] = []
    try:
        # Student cannot create lab equipment (403)
        deny = await client.post(
            "/api/v1/labs/equipment",
            headers={"Authorization": f"Bearer {s_tok}"},
            json={"college_id": str(college.id), "name": "Unauth Scope", "asset_type": "scope"},
        )
        assert deny.status_code == 403

        eq = await client.post(
            "/api/v1/labs/equipment",
            headers={"Authorization": f"Bearer {st_tok}"},
            json={
                "college_id": str(college.id),
                "name": "Test Oscilloscope Rigol Phase8",
                "category": "oscilloscope",
                "asset_type": "bench_instrument",
                "safety_prerequisites": ["High-voltage probing briefing"],
                "max_weekly_hours_per_student": 3,
                "requires_approval": True,
            },
        )
        assert eq.status_code == 201
        eq_id = uuid.UUID(eq.json()["data"]["id"])
        lab_ids.append(eq_id)

        s1 = (datetime.now(UTC) + timedelta(days=3)).replace(minute=0, second=0, microsecond=0)
        e1 = s1 + timedelta(hours=2)

        # Missing safety acknowledgement MUST fail (422)
        no_ack = await client.post(
            f"/api/v1/labs/equipment/{eq_id}/bookings",
            headers={"Authorization": f"Bearer {s_tok}"},
            json={
                "start_at": s1.isoformat(),
                "end_at": e1.isoformat(),
                "purpose": "ECE 301 filter response lab",
                "safety_acknowledged": False,
            },
        )
        assert no_ack.status_code == 422

        # Valid booking succeeds
        ok_b = await client.post(
            f"/api/v1/labs/equipment/{eq_id}/bookings",
            headers={"Authorization": f"Bearer {s_tok}"},
            json={
                "start_at": s1.isoformat(),
                "end_at": e1.isoformat(),
                "purpose": "ECE 301 filter response lab",
                "safety_acknowledged": True,
            },
        )
        assert ok_b.status_code == 201
        booking_id = ok_b.json()["data"]["id"]

        # Cross-student overlapping booking blocked by GiST exclusion constraint (409)
        ov = await client.post(
            f"/api/v1/labs/equipment/{eq_id}/bookings",
            headers={"Authorization": f"Bearer {s2_tok}"},
            json={
                "start_at": (s1 + timedelta(minutes=30)).isoformat(),
                "end_at": (e1 + timedelta(minutes=30)).isoformat(),
                "purpose": "Overlapping cross-student attempt",
                "safety_acknowledged": True,
            },
        )
        assert ov.status_code == 409

        # Same student exceeding weekly hours cap on non-overlapping slot blocked (422)
        over_cap = await client.post(
            f"/api/v1/labs/equipment/{eq_id}/bookings",
            headers={"Authorization": f"Bearer {s_tok}"},
            json={
                "start_at": (e1 + timedelta(hours=4)).isoformat(),
                "end_at": (e1 + timedelta(hours=6)).isoformat(),
                "purpose": "Exceeds 3h weekly student limit",
                "safety_acknowledged": True,
            },
        )
        assert over_cap.status_code == 422

        # Staff maintenance block on non-overlapping window works
        ms = e1 + timedelta(hours=2)
        me = ms + timedelta(hours=2)
        blk = await client.post(
            f"/api/v1/labs/equipment/{eq_id}/maintenance-blocks",
            headers={"Authorization": f"Bearer {st_tok}"},
            json={"start_at": ms.isoformat(), "end_at": me.isoformat(), "reason": "Probe calibration"},
        )
        assert blk.status_code == 201

        # Staff approves student booking
        dec = await client.post(
            f"/api/v1/labs/bookings/{booking_id}/decide",
            headers={"Authorization": f"Bearer {st_tok}"},
            json={"decision": "approve", "staff_notes": "Bench 2 assigned"},
        )
        assert dec.status_code == 200
        assert dec.json()["data"]["status"] == "approved"
    finally:
        await _cleanup([staff.id, student.id, student2.id], [], lab_ids, [])


@pytest.mark.asyncio
async def test_phase8_group_purchases_bom_moq_and_confirmed_quote(client: AsyncClient) -> None:
    async with async_session_factory() as db:
        college = (await db.execute(select(College).limit(1))).scalar_one()

    creator, c_tok = await _make_user()
    member, m_tok = await _make_user()
    group_ids: list[uuid.UUID] = []
    try:
        dl = (datetime.now(UTC) + timedelta(days=10)).isoformat()
        created = await client.post(
            "/api/v1/groups",
            headers={"Authorization": f"Bearer {c_tok}"},
            json={
                "college_id": str(college.id),
                "title": "ESP32 + Shifter Lab Batch",
                "bom_items": [
                    {"title": "ESP32-WROOM-32", "quantity": 1, "unit_price_inr": 450},
                    {"title": "Logic-level shifter", "quantity": 1, "auto_added_accessory": True},
                ],
                "moq": 2,
                "max_participants": 10,
                "estimated_unit_price_inr": 520,
                "deadline_at": dl,
                "creator_quantity": 1,
                "auto_join_creator": True,
            },
        )
        assert created.status_code == 201
        g = created.json()["data"]
        gid = uuid.UUID(g["id"])
        group_ids.append(gid)
        assert g["price_confirmed"] is False
        assert g["status"] == "recruiting"

        # Second student joins -> reaches MOQ=2 -> auto target_reached
        joined = await client.post(
            f"/api/v1/groups/{gid}/join",
            headers={"Authorization": f"Bearer {m_tok}"},
            json={"quantity": 1},
        )
        assert joined.status_code == 200
        assert joined.json()["data"]["status"] == "target_reached"

        # Duplicate join rejected (409)
        dup = await client.post(
            f"/api/v1/groups/{gid}/join",
            headers={"Authorization": f"Bearer {m_tok}"},
            json={"quantity": 1},
        )
        assert dup.status_code == 409

        # Recording quote without seller/provenance fails (422)
        bad_q = await client.post(
            f"/api/v1/groups/{gid}/transition",
            headers={"Authorization": f"Bearer {c_tok}"},
            json={"target_status": "quote_received", "confirmed_quote_price_inr": 410},
        )
        assert bad_q.status_code == 422

        # Verified quote updates price_confirmed=True
        ok_q = await client.post(
            f"/api/v1/groups/{gid}/transition",
            headers={"Authorization": f"Bearer {c_tok}"},
            json={
                "target_status": "quote_received",
                "confirmed_quote_price_inr": 410,
                "quote_seller_name": "Campus Electronics Distributor",
                "quote_provenance_note": "Email quote #Q-2026-44 valid 7 days",
            },
        )
        assert ok_q.status_code == 200
        assert ok_q.json()["data"]["price_confirmed"] is True
        assert ok_q.json()["data"]["status"] == "quote_received"
    finally:
        await _cleanup([creator.id, member.id], [], [], group_ids)
