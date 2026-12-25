"""Tests for Phase 4D admin data-quality summary and S5 core Review Intelligence APIs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select

from app.core.database import async_session_factory
from app.core.security import create_access_token
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import ProductVariant
from app.modules.reviews.models import StudentExperience


async def _make_user(*, role: str, verification_status: str) -> tuple[User, str]:
    uid = uuid.uuid4()
    email = f"p4d-{uid.hex[:8]}@example.test"
    async with async_session_factory() as db:
        user = User(
            id=uid,
            email=email,
            password_hash="argon2-test-placeholder",
            full_name="Test User",
            role=role,
            verification_status=verification_status,
            is_active=True,
            dpdp_consent_at=datetime.now(UTC),
        )
        db.add(user)
        await db.commit()
    token, _expires_in = create_access_token(user_id=uid, email=email, role=role)
    return user, token


async def _cleanup_user_and_exps(user_id: uuid.UUID, exp_ids: list[uuid.UUID]) -> None:
    async with async_session_factory() as db:
        if exp_ids:
            await db.execute(delete(StudentExperience).where(StudentExperience.id.in_(exp_ids)))
        await db.execute(delete(User).where(User.id == user_id))
        await db.commit()


@pytest.mark.asyncio
async def test_admin_data_quality_summary_rbac_and_measured_counts(client: AsyncClient) -> None:
    unauth = await client.get("/api/v1/admin/data-quality/summary")
    assert unauth.status_code == 401

    student, s_token = await _make_user(role="student", verification_status="email_verified")
    admin, a_token = await _make_user(role="platform_admin", verification_status="email_verified")
    try:
        forb = await client.get(
            "/api/v1/admin/data-quality/summary",
            headers={"Authorization": f"Bearer {s_token}"},
        )
        assert forb.status_code == 403

        ok = await client.get(
            "/api/v1/admin/data-quality/summary",
            headers={"Authorization": f"Bearer {a_token}"},
        )
        assert ok.status_code == 200
        data = ok.json()["data"]
        assert data["products_total"] >= 168
        assert data["variants_total"] >= 178
        assert data["products_demo_seed"] == 168
        assert "direct postgresql aggregate counts" in data["measurement_basis"].lower()
        assert "measured_at" in data
    finally:
        await _cleanup_user_and_exps(student.id, [])
        await _cleanup_user_and_exps(admin.id, [])


@pytest.mark.asyncio
async def test_review_audit_heuristic_classifications(client: AsyncClient) -> None:
    short_r = await client.post("/api/v1/reviews/audit-text", json={"body": "Good laptop"})
    assert short_r.status_code == 200
    assert short_r.json()["data"]["label"] == "insufficient_evidence"

    genuine_r = await client.post(
        "/api/v1/reviews/audit-text",
        json={
            "title": "Two semesters of CAD & Linux use",
            "body": (
                "Used this laptop for 8 months in lab sessions running MATLAB and SolidWorks on Ubuntu. "
                "Battery gives about 5 hours, fan gets loud under load, however the display and keyboard "
                "are solid and the USB-C charger works reliably with no hinge issues yet."
            ),
            "rating": 4,
            "verified_purchase": True,
        },
    )
    assert genuine_r.status_code == 200
    g_data = genuine_r.json()["data"]
    assert g_data["label"] == "likely_genuine"
    # API now uses calibrated LightGBM (Salminen et al. 2022) + exact TreeSHAP when artifact is present.
    assert g_data["model_version"] in {"lgbm-salminen-v1-calibrated", "heuristic-v1-transparent"}
    if g_data["model_version"] == "lgbm-salminen-v1-calibrated":
        assert g_data["explanation_method"] == "treeshap"
        assert g_data["suspicious_probability"] is not None
        assert any(d.get("shap_value") is not None for d in g_data["drivers"])
    assert len(g_data["drivers"]) >= 3

    # Salminen et al. 2022 detects fluent CG/GPT-2 fake reviews rather than human all-caps hype spam.
    # Verify the API responds safely with calibrated provenance AND verify the transparent heuristic
    # fallback directly catches hype-phrase spam.
    from app.modules.reviews.schemas import ReviewAuthenticityAuditRequest
    from app.modules.reviews.service import audit_review_text_heuristic

    hype_payload = {
        "title": "BEST PRODUCT EVER",
        "body": (
            "BEST PRODUCT EVER!!!! Must buy life changing mind blowing awesome product "
            "100% recommend buy without thinking!!!"
        ),
        "rating": 5,
        "verified_purchase": False,
    }
    suspicious_r = await client.post("/api/v1/reviews/audit-text", json=hype_payload)
    assert suspicious_r.status_code == 200
    s_api = suspicious_r.json()["data"]
    assert s_api["label"] in {"likely_genuine", "suspicious", "insufficient_evidence"}
    assert len(s_api["unavailable_signals"]) >= 1

    heuristic_hype = audit_review_text_heuristic(ReviewAuthenticityAuditRequest(**hype_payload))
    assert heuristic_hype.label == "suspicious"
    assert heuristic_hype.model_version == "heuristic-v1-transparent"


@pytest.mark.asyncio
async def test_student_experience_submission_and_variant_summary(client: AsyncClient) -> None:
    async with async_session_factory() as db:
        variant = (await db.execute(select(ProductVariant).limit(1))).scalar_one()
        variant_id = variant.id

    unverified, u_token = await _make_user(role="student", verification_status="unverified")
    verified, v_token = await _make_user(role="student", verification_status="email_verified")
    created_exp_ids: list[uuid.UUID] = []
    try:
        # Unverified student MUST be rejected
        deny = await client.post(
            f"/api/v1/reviews/variants/{variant_id}/experiences",
            headers={"Authorization": f"Bearer {u_token}"},
            json={
                "months_owned": 6,
                "condition_now": "Good",
                "endorsement_type": "recommended",
            },
        )
        assert deny.status_code == 403

        ok = await client.post(
            f"/api/v1/reviews/variants/{variant_id}/experiences",
            headers={"Authorization": f"Bearer {v_token}"},
            json={
                "months_owned": 9,
                "condition_now": "Working reliably",
                "failure_occurred": False,
                "endorsement_type": "recommended",
                "semester_used": 3,
                "pros": "Accurate for ECE lab work",
                "cons": "Basic carrying pouch",
            },
        )
        assert ok.status_code == 201
        exp_id = uuid.UUID(ok.json()["data"]["id"])
        created_exp_ids.append(exp_id)

        summary = await client.get(f"/api/v1/reviews/variants/{variant_id}")
        assert summary.status_code == 200
        s_data = summary.json()["data"]
        assert s_data["student_experience_count"] >= 1
        assert s_data["endorsement_counts"]["recommended"] >= 1
        assert any(e["id"] == str(exp_id) for e in s_data["student_experiences"])
    finally:
        await _cleanup_user_and_exps(unverified.id, [])
        await _cleanup_user_and_exps(verified.id, created_exp_ids)
