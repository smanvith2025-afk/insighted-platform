"""S2 requirements grouping, profile S2 FKs, checklist idempotency, ownership & readiness math."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select

from app.core.config import settings
from app.core.database import async_session_factory
from app.modules.academic.seed import run_seed
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User


@pytest.fixture(autouse=True)
async def _setup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    async with async_session_factory() as session:
        await run_seed(session)


async def _register_and_login(client: AsyncClient, prefix: str) -> tuple[str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": pw, "full_name": "Test Student", "dpdp_consent": True},
    )
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    return email, login.json()["data"]["access_token"]


async def _cleanup_users(*emails: str) -> None:
    async with async_session_factory() as session:
        rows = await session.execute(select(User.id).where(User.email.in_(list(emails))))
        ids = [str(r[0]) for r in rows.all()]
        if ids:
            await session.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(
                [uuid.UUID(i) for i in ids]
            )))
            await session.execute(delete(AuditLog).where(AuditLog.resource_id.in_(ids)))
        await session.execute(delete(User).where(User.email.in_(list(emails))))
        await session.commit()


async def test_requirements_grouping_no_cross_branch_bleed(client: AsyncClient) -> None:
    colleges = (await client.get("/api/v1/academic/colleges?state=Karnataka")).json()["data"]
    col_id = colleges[0]["id"]
    branches = (
        await client.get(f"/api/v1/academic/branches?college_id={col_id}")
    ).json()["data"]
    ece = next(b for b in branches if b["code"] == "ECE")
    cse = next(b for b in branches if b["code"] == "CSE")

    ece_req = (
        await client.get(
            f"/api/v1/academic/requirements?college_id={col_id}&branch_id={ece['id']}&semester_number=3"
        )
    ).json()["data"]
    assert ece_req["has_demo_items"] is True
    assert len(ece_req["mandatory"]) >= 1
    assert all(i["branch_code"] == "ECE" for i in ece_req["mandatory"] + ece_req["recommended"])

    cse_req = (
        await client.get(
            f"/api/v1/academic/requirements?college_id={col_id}&branch_id={cse['id']}&semester_number=3"
        )
    ).json()["data"]
    assert all(i["branch_code"] == "CSE" for i in cse_req["mandatory"] + cse_req["optional"])


async def test_checklist_sync_idempotency_ownership_and_readiness(client: AsyncClient) -> None:
    email_a, tok_a = await _register_and_login(client, "cka")
    email_b, tok_b = await _register_and_login(client, "ckb")
    headers_a = {"Authorization": f"Bearer {tok_a}"}
    headers_b = {"Authorization": f"Bearer {tok_b}"}
    try:
        col = (await client.get("/api/v1/academic/colleges?state=Karnataka")).json()["data"][0]
        branches = (
            await client.get(f"/api/v1/academic/branches?college_id={col['id']}")
        ).json()["data"]
        ece = next(b for b in branches if b["code"] == "ECE")
        degrees = (await client.get("/api/v1/academic/degrees")).json()["data"]
        be_deg = next(d for d in degrees if d["code"] == "BE")
        years = (await client.get("/api/v1/academic/years?is_current=true")).json()["data"]

        # Update profile with S2 FKs (college, branch, degree, year, sem 3)
        prof = await client.patch(
            "/api/v1/profile",
            headers=headers_a,
            json={
                "college_id": col["id"],
                "branch_id": ece["id"],
                "degree_programme_id": be_deg["id"],
                "academic_year_id": years[0]["id"],
                "current_semester": 3,
                "complete_onboarding": True,
            },
        )
        assert prof.status_code == 200
        assert prof.json()["data"]["profile"]["degree_programme_id"] == be_deg["id"]
        assert prof.json()["data"]["profile"]["academic_year_id"] == years[0]["id"]
        assert prof.json()["data"]["user"]["onboarding_completed"] is True

        # First sync populates items
        sync1 = await client.post("/api/v1/checklist/sync", headers=headers_a)
        assert sync1.status_code == 200
        s1_data = sync1.json()["data"]
        assert s1_data["added"] >= 2
        assert s1_data["has_demo_items"] is True

        cl1 = (await client.get("/api/v1/checklist", headers=headers_a)).json()["data"]
        mandatory_items = [
            it
            for grp in cl1["groups"]
            for it in grp["items"]
            if it["requirement_level"] == "mandatory"
        ]
        assert len(mandatory_items) >= 1
        target_item = mandatory_items[0]

        # Mark one mandatory item as owned -> readiness % rises deterministically
        upd = await client.patch(
            f"/api/v1/checklist/items/{target_item['id']}",
            headers=headers_a,
            json={"status": "owned"},
        )
        assert upd.status_code == 200
        assert upd.json()["data"]["status"] == "owned"

        cl2 = (await client.get("/api/v1/checklist", headers=headers_a)).json()["data"]
        expected_pct = round((1 / len(mandatory_items)) * 100.0, 1)
        assert cl2["counts"]["readiness_pct"] == expected_pct

        # Second sync is idempotent (0 added, owned status preserved!)
        sync2 = await client.post("/api/v1/checklist/sync", headers=headers_a)
        assert sync2.status_code == 200
        assert sync2.json()["data"]["added"] == 0
        assert sync2.json()["data"]["total"] == s1_data["total"]

        cl3 = (await client.get("/api/v1/checklist", headers=headers_a)).json()["data"]
        still_owned = [
            it
            for grp in cl3["groups"]
            for it in grp["items"]
            if it["id"] == target_item["id"]
        ][0]
        assert still_owned["status"] == "owned"

        # Horizontal IDOR defense: User B updating User A's item returns 404
        idor = await client.patch(
            f"/api/v1/checklist/items/{target_item['id']}",
            headers=headers_b,
            json={"status": "skipped"},
        )
        assert idor.status_code == 404
    finally:
        await _cleanup_users(email_a, email_b)
