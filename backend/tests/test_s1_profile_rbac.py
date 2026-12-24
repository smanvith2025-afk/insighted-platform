"""S1 profile ownership, mass-assignment rejection, RBAC, audit logs, and DPDP erasure tests."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, text

from app.core.config import settings
from app.core.database import async_session_factory
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User


@pytest.fixture(autouse=True)
def _disable_rl(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)


async def _cleanup(emails: list[str], erased_ids: list[str] | None = None) -> None:
    async with async_session_factory() as session:
        rows = await session.execute(select(User.id).where(User.email.in_(emails)))
        ids = [str(r[0]) for r in rows.all()] + (erased_ids or [])
        if ids:
            await session.execute(delete(AuditLog).where(AuditLog.resource_id.in_(ids)))
        await session.execute(delete(User).where(User.email.in_(emails)))
        await session.commit()


async def test_mass_assignment_and_privilege_escalation_rejected(client: AsyncClient) -> None:
    email = f"mass-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    try:
        # Attempt privilege escalation at registration
        esc_reg = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": pw,
                "full_name": "Sneaky User",
                "dpdp_consent": True,
                "role": "platform_admin",
            },
        )
        assert esc_reg.status_code == 422

        ok = await client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": pw, "full_name": "Normal Student", "dpdp_consent": True},
        )
        assert ok.status_code == 201

        login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        token = login.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {token}"}

        # Attempt mass-assignment on PATCH /profile
        for bad_field in (
            {"role": "platform_admin"},
            {"verification_status": "id_verified"},
            {"is_active": False},
            {"email": "admin@insighted.local"},
        ):
            r = await client.patch("/api/v1/profile", headers=headers, json=bad_field)
            assert r.status_code == 422, f"Expected 422 for {bad_field}, got {r.status_code}"

        # Allowlisted profile fields succeed
        patched = await client.patch(
            "/api/v1/profile",
            headers=headers,
            json={
                "full_name": "Updated Student",
                "current_semester": 4,
                "graduation_year": 2028,
                "semester_budget_inr": "15000.00",
                "bio": "Embedded systems and robotics",
            },
        )
        assert patched.status_code == 200
        bundle = patched.json()["data"]
        assert bundle["user"]["full_name"] == "Updated Student"
        assert bundle["user"]["role"] == "student"
        assert bundle["profile"]["current_semester"] == 4
        assert bundle["profile"]["graduation_year"] == 2028
    finally:
        await _cleanup([email])


async def test_rbac_enforcement_and_audit_log_access(client: AsyncClient) -> None:
    student_email = f"stu-{uuid.uuid4().hex[:8]}@example.ac.in"
    admin_email = f"adm-{uuid.uuid4().hex[:8]}@example.ac.in"
    cadmin_email = f"cadm-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    try:
        for em in (student_email, admin_email, cadmin_email):
            await client.post(
                "/api/v1/auth/register",
                json={"email": em, "password": pw, "full_name": "Role User", "dpdp_consent": True},
            )

        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE users SET role = 'platform_admin' WHERE email = :e"),
                {"e": admin_email},
            )
            await session.execute(
                text("UPDATE users SET role = 'college_admin' WHERE email = :e"),
                {"e": cadmin_email},
            )
            await session.commit()

        s_tok = (
            await client.post("/api/v1/auth/login", json={"email": student_email, "password": pw})
        ).json()["data"]["access_token"]
        c_tok = (
            await client.post("/api/v1/auth/login", json={"email": cadmin_email, "password": pw})
        ).json()["data"]["access_token"]
        a_tok = (
            await client.post("/api/v1/auth/login", json={"email": admin_email, "password": pw})
        ).json()["data"]["access_token"]

        # Unauthenticated -> 401
        assert (await client.get("/api/v1/admin/verifications")).status_code == 401
        assert (await client.get("/api/v1/admin/audit-logs")).status_code == 401

        # Student -> 403
        assert (
            await client.get(
                "/api/v1/admin/verifications", headers={"Authorization": f"Bearer {s_tok}"}
            )
        ).status_code == 403
        assert (
            await client.get("/api/v1/admin/audit-logs", headers={"Authorization": f"Bearer {s_tok}"})
        ).status_code == 403

        # College admin cannot read global audit logs -> 403
        assert (
            await client.get("/api/v1/admin/audit-logs", headers={"Authorization": f"Bearer {c_tok}"})
        ).status_code == 403

        # Platform admin can read audit logs -> 200
        audit_res = await client.get(
            "/api/v1/admin/audit-logs?action=auth.registered&page=1&page_size=10",
            headers={"Authorization": f"Bearer {a_tok}"},
        )
        assert audit_res.status_code == 200
        assert audit_res.json()["meta"]["total"] >= 1
    finally:
        await _cleanup([student_email, admin_email, cadmin_email])


async def test_dpdp_right_to_erasure(client: AsyncClient) -> None:
    email = f"erase-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    erased_id: str | None = None
    erased_email: str | None = None
    try:
        reg = await client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": pw, "full_name": "Erase Me", "dpdp_consent": True},
        )
        erased_id = reg.json()["data"]["user"]["id"]
        login = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        tok = login.json()["data"]["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}

        # Wrong password -> 401
        bad = await client.request(
            "DELETE",
            "/api/v1/profile",
            headers=headers,
            json={"confirm_delete": True, "password": "wrong"},
        )
        assert bad.status_code == 401

        # Erase account -> 200
        ok = await client.request(
            "DELETE",
            "/api/v1/profile",
            headers=headers,
            json={"confirm_delete": True, "password": pw},
        )
        assert ok.status_code == 200

        # Old JWT & login no longer work
        assert (await client.get("/api/v1/auth/me", headers=headers)).status_code == 401
        assert (
            await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        ).status_code == 401

        async with async_session_factory() as session:
            u = (await session.execute(select(User).where(User.id == uuid.UUID(erased_id)))).scalar_one()
            erased_email = u.email
            assert u.email.endswith("@erased.invalid")
            assert u.full_name is None
            assert u.is_active is False
            assert u.deleted_at is not None
            assert u.password_hash.startswith("ERASED$")
    finally:
        targets = [email] + ([erased_email] if erased_email else [])
        await _cleanup(targets, [erased_id] if erased_id else None)
