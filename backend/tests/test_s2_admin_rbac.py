"""S2 admin RBAC, cross-college isolation, mass assignment, and transactional curriculum import tests."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, text

from app.core.config import settings
from app.core.database import async_session_factory
from app.modules.academic.models import College, Subject
from app.modules.academic.seed import run_seed
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import StudentProfile, User


@pytest.fixture(autouse=True)
async def _setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    async with async_session_factory() as session:
        await run_seed(session)


async def _mk_user(client: AsyncClient, prefix: str, role: str, college_id: str | None) -> tuple[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": pw, "full_name": prefix, "dpdp_consent": True},
    )
    if role != "student" or college_id:
        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE users SET role = :r WHERE email = :e"), {"r": role, "e": email}
            )
            if college_id:
                u = (await session.execute(select(User).where(User.email == email))).scalar_one()
                prof = (
                    await session.execute(
                        select(StudentProfile).where(StudentProfile.user_id == u.id)
                    )
                ).scalar_one()
                prof.college_id = uuid.UUID(college_id)
            await session.commit()
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    return email, login.json()["data"]["access_token"]


async def test_admin_rbac_scoping_and_transactional_import(client: AsyncClient) -> None:
    colleges = (await client.get("/api/v1/academic/colleges?page_size=10")).json()["data"]
    col_a = colleges[0]["id"]
    col_b = colleges[1]["id"]
    created_college_id: str | None = None
    imp_code = f"IMP-{uuid.uuid4().hex[:6].upper()}"

    stu_email, stu_tok = await _mk_user(client, "s2stu", "student", None)
    ver_email, ver_tok = await _mk_user(client, "s2ver", "verified_student", None)
    ca_email, ca_tok = await _mk_user(client, "s2ca", "college_admin", col_a)
    pa_email, pa_tok = await _mk_user(client, "s2pa", "platform_admin", None)

    try:
        # Student & verified_student denied on admin writes -> 403
        for tok in (stu_tok, ver_tok):
            r = await client.post(
                "/api/v1/admin/academic/colleges",
                headers={"Authorization": f"Bearer {tok}"},
                json={"name": "Nope", "city": "X"},
            )
            assert r.status_code == 403

        # Mass assignment extra field rejected -> 422
        bad_extra = await client.post(
            "/api/v1/admin/academic/colleges",
            headers={"Authorization": f"Bearer {pa_tok}"},
            json={"name": "Extra Col", "city": "Pune", "unexpected_field": "evil"},
        )
        assert bad_extra.status_code == 422

        # College admin scoped strictly: cannot import into College B -> 403
        branches_a = (
            await client.get(f"/api/v1/academic/branches?college_id={col_a}")
        ).json()["data"]
        br_code_a = branches_a[0]["code"]
        cross_imp = await client.post(
            "/api/v1/academic/curricula/import?dry_run=true",
            headers={"Authorization": f"Bearer {ca_tok}"},
            json={
                "college_id": col_b,
                "curriculum_version": "test-cross",
                "is_demo_seed": True,
                "entries": [
                    {
                        "branch_code": br_code_a,
                        "semester_number": 1,
                        "subject_code": imp_code,
                        "subject_title": "Cross College Should Fail",
                        "subject_category": "theory",
                    }
                ],
            },
        )
        assert cross_imp.status_code == 403

        # Invalid batch rolls back atomically with itemized errors -> 422
        invalid_imp = await client.post(
            "/api/v1/academic/curricula/import",
            headers={"Authorization": f"Bearer {ca_tok}"},
            json={
                "college_id": col_a,
                "curriculum_version": f"ver-{imp_code}",
                "is_demo_seed": True,
                "entries": [
                    {
                        "branch_code": br_code_a,
                        "semester_number": 2,
                        "subject_code": imp_code,
                        "subject_title": "Valid First Entry Should Rollback",
                        "subject_category": "theory",
                    },
                    {
                        "branch_code": "NO_SUCH_BRANCH",
                        "semester_number": 2,
                        "subject_code": f"{imp_code}-BAD",
                        "subject_title": "Bad Branch Entry",
                        "subject_category": "lab",
                    },
                ],
            },
        )
        assert invalid_imp.status_code == 422
        assert len(invalid_imp.json()["errors"]) == 1
        assert invalid_imp.json()["errors"][0]["field"] == "branch_code"

        async with async_session_factory() as session:
            rolled = (
                await session.execute(select(Subject).where(Subject.code == imp_code))
            ).scalar_one_or_none()
            assert rolled is None

        # Valid dry_run=true succeeds and persists 0 rows
        payload = {
            "college_id": col_a,
            "curriculum_version": f"ver-{imp_code}",
            "is_demo_seed": True,
            "entries": [
                {
                    "branch_code": br_code_a,
                    "semester_number": 6,
                    "subject_code": imp_code,
                    "subject_title": "Imported Systems Elective",
                    "subject_category": "elective",
                    "credits": "3.0",
                    "resources": [
                        {
                            "title": f"Imported Manual {imp_code}",
                            "resource_category": "lab_manual",
                            "requirement_level": "recommended",
                            "academic_rationale": "Supports transactional import verification test.",
                        }
                    ],
                }
            ],
        }
        dry = await client.post(
            "/api/v1/academic/curricula/import?dry_run=true",
            headers={"Authorization": f"Bearer {ca_tok}"},
            json=payload,
        )
        assert dry.status_code == 200
        assert dry.json()["data"]["dry_run"] is True
        assert dry.json()["data"]["subjects_created"] == 1
        assert dry.json()["data"]["courses_created"] == 1
        assert dry.json()["data"]["resources_created"] == 1

        async with async_session_factory() as session:
            assert (
                await session.execute(select(Subject).where(Subject.code == imp_code))
            ).scalar_one_or_none() is None

        # Real import commits and writes audit log
        real = await client.post(
            "/api/v1/academic/curricula/import?dry_run=false",
            headers={"Authorization": f"Bearer {ca_tok}"},
            json=payload,
        )
        assert real.status_code == 200
        assert real.json()["data"]["dry_run"] is False
        assert real.json()["data"]["courses_created"] == 1

        async with async_session_factory() as session:
            subj = (
                await session.execute(select(Subject).where(Subject.code == imp_code))
            ).scalar_one_or_none()
            assert subj is not None
            aud = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "academic.curriculum_imported",
                        AuditLog.resource_id == col_a,
                    )
                )
            ).scalars().all()
            assert len(aud) >= 1

        # Platform admin can create & delete a college
        created = await client.post(
            "/api/v1/admin/academic/colleges",
            headers={"Authorization": f"Bearer {pa_tok}"},
            json={
                "name": f"Temp Institute {imp_code}",
                "city": "Mysuru",
                "state": "Karnataka",
                "college_type": "autonomous",
                "is_demo_seed": True,
            },
        )
        assert created.status_code == 201
        created_college_id = created.json()["data"]["id"]
        deleted = await client.delete(
            f"/api/v1/admin/academic/colleges/{created_college_id}",
            headers={"Authorization": f"Bearer {pa_tok}"},
        )
        assert deleted.status_code == 204
        created_college_id = None
    finally:
        async with async_session_factory() as session:
            await session.execute(delete(Subject).where(Subject.code == imp_code))
            if created_college_id:
                await session.execute(
                    delete(College).where(College.id == uuid.UUID(created_college_id))
                )
            await session.execute(
                delete(AuditLog).where(
                    AuditLog.action == "academic.curriculum_imported",
                    AuditLog.resource_id == col_a,
                )
            )
            await session.execute(
                delete(User).where(User.email.in_([stu_email, ver_email, ca_email, pa_email]))
            )
            await session.commit()
