"""Full Phase 3 S1+S2 end-to-end 15-step student journey & checklist-evolution integration tests."""

from __future__ import annotations

import re
import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, func, select, text

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.email import InMemoryEmailProvider, set_email_provider_override
from app.core.security import CSRF_COOKIE_NAME, REFRESH_COOKIE_NAME
from app.modules.academic.models import AcademicResource, College, Course
from app.modules.academic.seed import run_seed
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User

DEV_ORIGIN = "http://localhost:3000"


@pytest.fixture
async def integration_env(monkeypatch: pytest.MonkeyPatch) -> InMemoryEmailProvider:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    provider = InMemoryEmailProvider()
    set_email_provider_override(provider)
    async with async_session_factory() as session:
        await run_seed(session)
    return provider


@pytest.fixture(autouse=True)
def _reset_email_override():
    yield
    set_email_provider_override(None)


async def test_complete_15_step_student_journey_and_dpdp_safety(
    client: AsyncClient,
    integration_env: InMemoryEmailProvider,
) -> None:
    provider = integration_env
    email = f"journey-{uuid.uuid4().hex[:8]}@gmail.com"
    admin_email = f"journey-adm-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Journey!Password2026"
    temp_resource_id: uuid.UUID | None = None
    erased_id: str | None = None
    erased_email: str | None = None

    try:
        # Resolve real mapped curriculum: Autonomous Institute Sample — Bengaluru, ECE, BE, 2026-27, Sem 3
        colleges = (await client.get("/api/v1/academic/colleges?state=Karnataka")).json()["data"]
        col = next(c for c in colleges if "Autonomous Institute Sample" in c["name"])
        assert col["is_demo_seed"] is True and col["is_verified"] is False
        branches = (
            await client.get(f"/api/v1/academic/branches?college_id={col['id']}")
        ).json()["data"]
        ece = next(b for b in branches if b["code"] == "ECE")
        degrees = (await client.get("/api/v1/academic/degrees")).json()["data"]
        be_deg = next(d for d in degrees if d["code"] == "BE")
        years = (await client.get("/api/v1/academic/years?is_current=true")).json()["data"]
        cur_year = years[0]

        # Snapshot shared academic counts before journey
        async with async_session_factory() as session:
            col_cnt_before = (await session.execute(select(func.count(College.id)))).scalar_one()
            crs_cnt_before = (await session.execute(select(func.count(Course.id)))).scalar_one()
            res_cnt_before = (
                await session.execute(select(func.count(AcademicResource.id)))
            ).scalar_one()

        # 1. Register student
        reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": pw,
                "full_name": "Riya Journey",
                "dpdp_consent": True,
            },
        )
        assert reg.status_code == 201
        user_id = reg.json()["data"]["user"]["id"]
        erased_id = user_id

        # 2. Log in & verify institutional email via OTP
        login1 = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login1.status_code == 200
        tok1 = login1.json()["data"]["access_token"]
        hdr1 = {"Authorization": f"Bearer {tok1}"}

        otp_req = await client.post(
            "/api/v1/verification/email/request",
            headers=hdr1,
            json={"college_id": col["id"], "institutional_email": "riya@sample-auto-blr.edu.in"},
        )
        assert otp_req.status_code == 202
        otp_match = re.search(r"(\d{6})", provider.sent[-1].body_text)
        assert otp_match is not None
        otp_confirm = await client.post(
            "/api/v1/verification/email/confirm",
            headers=hdr1,
            json={"otp": otp_match.group(1)},
        )
        assert otp_confirm.status_code == 200
        assert otp_confirm.json()["data"]["verification_status"] == "email_verified"

        # 3-6. Complete student profile (college, branch, degree, academic year, semester 3)
        prof = await client.patch(
            "/api/v1/profile",
            headers=hdr1,
            json={
                "college_id": col["id"],
                "branch_id": ece["id"],
                "degree_programme_id": be_deg["id"],
                "academic_year_id": cur_year["id"],
                "current_semester": 3,
                "graduation_year": 2028,
                "semester_budget_inr": "14500.00",
                "bio": "ECE hardware & IoT student",
                "complete_onboarding": True,
            },
        )
        assert prof.status_code == 200
        assert prof.json()["data"]["user"]["onboarding_completed"] is True
        assert prof.json()["data"]["user"]["role"] == "verified_student"

        # 7-8. Browse available subjects, courses & academic resources for ECE Sem 3
        subjs = await client.get(
            f"/api/v1/academic/subjects?college_id={col['id']}&branch_id={ece['id']}&semester_number=3"
        )
        assert subjs.status_code == 200 and len(subjs.json()["data"]) >= 1
        courses = await client.get(
            f"/api/v1/academic/courses?college_id={col['id']}&branch_id={ece['id']}&semester_number=3"
        )
        assert courses.status_code == 200 and len(courses.json()["data"]) >= 1
        course_id = courses.json()["data"][0]["id"]
        ress = await client.get(f"/api/v1/academic/courses/{course_id}/resources")
        assert ress.status_code == 200 and len(ress.json()["data"]) >= 2

        # 9. Generate semester checklist
        sync1 = await client.post("/api/v1/checklist/sync", headers=hdr1)
        assert sync1.status_code == 200
        initial_total = sync1.json()["data"]["total"]
        assert sync1.json()["data"]["added"] == initial_total and initial_total >= 3

        # 10-11. Update item statuses and verify deterministic readiness %
        cl1 = (await client.get("/api/v1/checklist", headers=hdr1)).json()["data"]
        all_items = [it for g in cl1["groups"] for it in g["items"]]
        mand_items = [it for it in all_items if it["requirement_level"] == "mandatory"]
        opt_items = [it for it in all_items if it["requirement_level"] != "mandatory"]
        assert len(mand_items) >= 2 and len(opt_items) >= 1

        owned_id = mand_items[0]["id"]
        planned_id = opt_items[0]["id"]
        assert (
            await client.patch(
                f"/api/v1/checklist/items/{owned_id}", headers=hdr1, json={"status": "owned"}
            )
        ).status_code == 200
        assert (
            await client.patch(
                f"/api/v1/checklist/items/{planned_id}", headers=hdr1, json={"status": "planned"}
            )
        ).status_code == 200

        cl2 = (await client.get("/api/v1/checklist", headers=hdr1)).json()["data"]
        assert cl2["counts"]["readiness_pct"] == round((1 / len(mand_items)) * 100.0, 1)

        # Checklist sync invariant: re-sync adds 0 duplicates & preserves statuses
        sync2 = await client.post("/api/v1/checklist/sync", headers=hdr1)
        assert sync2.json()["data"]["added"] == 0
        assert sync2.json()["data"]["total"] == initial_total

        # Curriculum evolution: admin adds a new mandatory resource -> sync adds ONLY 1 missing item
        await client.post(
            "/api/v1/auth/register",
            json={
                "email": admin_email,
                "password": pw,
                "full_name": "Platform Admin",
                "dpdp_consent": True,
            },
        )
        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE users SET role = 'platform_admin' WHERE email = :e"),
                {"e": admin_email},
            )
            await session.commit()
        adm_tok = (
            await client.post("/api/v1/auth/login", json={"email": admin_email, "password": pw})
        ).json()["data"]["access_token"]
        new_res = await client.post(
            "/api/v1/admin/academic/resources",
            headers={"Authorization": f"Bearer {adm_tok}"},
            json={
                "course_id": course_id,
                "title": "Temp Logic Analyzer Probe Set",
                "resource_category": "tool",
                "requirement_level": "mandatory",
                "academic_rationale": "Added mid-semester to verify safe incremental checklist sync.",
                "is_demo_seed": True,
            },
        )
        assert new_res.status_code == 201
        temp_resource_id = uuid.UUID(new_res.json()["data"]["id"])

        sync3 = await client.post("/api/v1/checklist/sync", headers=hdr1)
        assert sync3.json()["data"]["added"] == 1
        assert sync3.json()["data"]["total"] == initial_total + 1

        cl3 = (await client.get("/api/v1/checklist", headers=hdr1)).json()["data"]
        assert cl3["counts"]["readiness_pct"] == round((1 / (len(mand_items) + 1)) * 100.0, 1)
        status_by_id = {it["id"]: it["status"] for g in cl3["groups"] for it in g["items"]}
        assert status_by_id[owned_id] == "owned"
        assert status_by_id[planned_id] == "planned"

        # 12. Refresh session with dual CSRF
        # Restore student's refresh cookie context via fresh login before refresh/logout verification
        login_r = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        csrf_r = login_r.json()["data"]["csrf_token"]
        ref = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": DEV_ORIGIN, "X-CSRF-Token": csrf_r},
        )
        assert ref.status_code == 200
        old_rotated_cookie = ref.cookies.get(REFRESH_COOKIE_NAME)
        csrf_after = ref.json()["data"]["csrf_token"]
        assert old_rotated_cookie is not None

        # 13. Logout revokes active session
        out = await client.post(
            "/api/v1/auth/logout",
            headers={"Origin": DEV_ORIGIN, "X-CSRF-Token": csrf_after},
        )
        assert out.status_code == 204
        # Restore both cookies so we assert the revoked refresh token itself returns 401
        client.cookies.set(REFRESH_COOKIE_NAME, old_rotated_cookie, path="/api/v1/auth")
        client.cookies.set(CSRF_COOKIE_NAME, csrf_after, path="/api/v1/auth")
        post_out = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": DEV_ORIGIN, "X-CSRF-Token": csrf_after},
        )
        assert post_out.status_code == 401

        # 14-15. Log in again and confirm academic profile & checklist persisted
        login2 = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login2.status_code == 200
        tok2 = login2.json()["data"]["access_token"]
        hdr2 = {"Authorization": f"Bearer {tok2}"}

        prof2 = (await client.get("/api/v1/profile", headers=hdr2)).json()["data"]
        assert prof2["profile"]["college_id"] == col["id"]
        assert prof2["profile"]["branch_id"] == ece["id"]
        assert prof2["profile"]["degree_programme_id"] == be_deg["id"]
        assert prof2["profile"]["academic_year_id"] == cur_year["id"]
        assert prof2["profile"]["current_semester"] == 3

        cl_persist = (await client.get("/api/v1/checklist", headers=hdr2)).json()["data"]
        assert cl_persist["counts"]["total"] == initial_total + 1
        persisted_statuses = {
            it["id"]: it["status"] for g in cl_persist["groups"] for it in g["items"]
        }
        assert persisted_statuses[owned_id] == "owned"
        assert persisted_statuses[planned_id] == "planned"

        # DPDP erasure anonymizes PII without damaging shared academic records
        del_res = await client.request(
            "DELETE",
            "/api/v1/profile",
            headers=hdr2,
            json={"confirm_delete": True, "password": pw},
        )
        assert del_res.status_code == 200

        # Remove temporary admin resource before checking shared baseline counts
        await client.delete(
            f"/api/v1/admin/academic/resources/{temp_resource_id}",
            headers={"Authorization": f"Bearer {adm_tok}"},
        )
        temp_resource_id = None

        async with async_session_factory() as session:
            u = (
                await session.execute(select(User).where(User.id == uuid.UUID(user_id)))
            ).scalar_one()
            erased_email = u.email
            assert u.email.endswith("@erased.invalid")
            assert u.full_name is None
            assert (await session.execute(select(func.count(College.id)))).scalar_one() == col_cnt_before
            assert (await session.execute(select(func.count(Course.id)))).scalar_one() == crs_cnt_before
            assert (
                await session.execute(select(func.count(AcademicResource.id)))
            ).scalar_one() == res_cnt_before
    finally:
        async with async_session_factory() as session:
            if temp_resource_id is not None:
                await session.execute(
                    delete(AcademicResource).where(AcademicResource.id == temp_resource_id)
                )
            target_emails = [email, admin_email] + ([erased_email] if erased_email else [])
            rows = await session.execute(select(User.id).where(User.email.in_(target_emails)))
            uids = [r[0] for r in rows.all()]
            if erased_id:
                await session.execute(delete(AuditLog).where(AuditLog.resource_id == erased_id))
            if uids:
                await session.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(uids)))
                await session.execute(
                    delete(AuditLog).where(AuditLog.resource_id.in_([str(u) for u in uids]))
                )
            await session.execute(delete(User).where(User.email.in_(target_emails)))
            await session.commit()
