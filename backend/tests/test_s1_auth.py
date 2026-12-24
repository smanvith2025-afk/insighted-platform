"""S1 authentication, rotating refresh tokens, CSRF, password reset, and lockout tests."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, text

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.email import InMemoryEmailProvider, set_email_provider_override
from app.core.security import CSRF_COOKIE_NAME, REFRESH_COOKIE_NAME, sha256_hex
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import AuthRefreshToken, PasswordResetToken, User

DEV_ORIGIN = "http://localhost:3000"


@pytest.fixture(autouse=True)
def _disable_rl_and_use_memory_email(monkeypatch: pytest.MonkeyPatch) -> InMemoryEmailProvider:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    provider = InMemoryEmailProvider()
    set_email_provider_override(provider)
    return provider


@pytest.fixture(autouse=True)
def _cleanup_override():
    yield
    set_email_provider_override(None)


async def _cleanup_users_by_email(*emails: str) -> None:
    async with async_session_factory() as session:
        rows = await session.execute(
            select(User.id).where(User.email.in_([e.lower() for e in emails]))
        )
        uids = [str(r[0]) for r in rows.all()]
        if uids:
            await session.execute(
                delete(AuditLog).where(AuditLog.resource_id.in_(uids))
            )
        await session.execute(delete(User).where(User.email.in_([e.lower() for e in emails])))
        await session.commit()


def _unique_email(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.ac.in"


async def test_register_consent_duplicate_and_weak_password(client: AsyncClient) -> None:
    email = _unique_email("reg")
    try:
        # Missing DPDP consent -> 400
        bad_consent = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "Strong!Password2026",
                "full_name": "Aarav Test",
                "dpdp_consent": False,
            },
        )
        assert bad_consent.status_code == 400

        # Weak password (common literal) -> 422
        weak = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "password1234",
                "full_name": "Aarav Test",
                "dpdp_consent": True,
            },
        )
        assert weak.status_code == 422

        # Valid registration -> 201, no password_hash leaked
        ok = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": "Strong!Password2026",
                "full_name": "Aarav Test",
                "dpdp_consent": True,
            },
        )
        assert ok.status_code == 201
        user_data = ok.json()["data"]["user"]
        assert user_data["role"] == "student"
        assert user_data["verification_status"] == "unverified"
        assert user_data["dpdp_consent_at"] is not None
        assert "password_hash" not in user_data
        assert "no-store" in ok.headers.get("cache-control", "")

        # Case-insensitive duplicate -> 409
        dup = await client.post(
            "/api/v1/auth/register",
            json={
                "email": email.upper(),
                "password": "Strong!Password2026",
                "full_name": "Aarav Dup",
                "dpdp_consent": True,
            },
        )
        assert dup.status_code == 409
    finally:
        await _cleanup_users_by_email(email)


async def test_login_anti_enumeration_refresh_rotation_and_replay_detection(
    client: AsyncClient,
) -> None:
    email = _unique_email("login")
    pw = "Strong!Password2026"
    try:
        await client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": pw, "full_name": "Meera Nair", "dpdp_consent": True},
        )

        # Identical error for unknown email vs wrong password
        unknown = await client.post(
            "/api/v1/auth/login",
            json={"email": _unique_email("missing"), "password": pw},
        )
        wrong = await client.post(
            "/api/v1/auth/login",
            json={"email": email, "password": "Wrong!Password999"},
        )
        assert unknown.status_code == 401
        assert wrong.status_code == 401
        assert unknown.json()["detail"] == wrong.json()["detail"]

        # Valid login issues access JWT + HttpOnly refresh cookie + CSRF token
        login_res = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert login_res.status_code == 200
        body = login_res.json()["data"]
        access_token = body["access_token"]
        csrf_token = body["csrf_token"]
        old_refresh = login_res.cookies.get(REFRESH_COOKIE_NAME)
        assert old_refresh is not None
        set_cookie_hdr = " ".join(login_res.headers.get_list("set-cookie")).lower()
        assert "httponly" in set_cookie_hdr
        assert "path=/api/v1/auth" in set_cookie_hdr
        assert "samesite=lax" in set_cookie_hdr

        # Ensure DB stores SHA-256 hash only (never plaintext refresh token)
        async with async_session_factory() as session:
            row = (
                await session.execute(
                    select(AuthRefreshToken).where(
                        AuthRefreshToken.token_hash == sha256_hex(old_refresh)
                    )
                )
            ).scalar_one()
            assert row.token_hash != old_refresh
            family_id = row.family_id

        # Dual CSRF enforcement on /auth/refresh
        no_origin = await client.post(
            "/api/v1/auth/refresh",
            headers={"X-CSRF-Token": csrf_token},
        )
        assert no_origin.status_code == 403

        evil_origin = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": "https://evil.example", "X-CSRF-Token": csrf_token},
        )
        assert evil_origin.status_code == 403

        missing_csrf = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": DEV_ORIGIN},
        )
        assert missing_csrf.status_code == 403

        bad_csrf = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": DEV_ORIGIN, "X-CSRF-Token": "wrong-csrf-token"},
        )
        assert bad_csrf.status_code == 403

        # Valid rotation succeeds
        rot = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": DEV_ORIGIN, "X-CSRF-Token": csrf_token},
        )
        assert rot.status_code == 200
        rot_body = rot.json()["data"]
        new_refresh = rot.cookies.get(REFRESH_COOKIE_NAME)
        new_csrf = rot_body["csrf_token"]
        assert new_refresh and new_refresh != old_refresh

        # REPLAY ATTACK: reuse old_refresh -> MUST return 401 AND revoke entire family!
        client.cookies.set(REFRESH_COOKIE_NAME, old_refresh, path="/api/v1/auth")
        client.cookies.set(CSRF_COOKIE_NAME, new_csrf, path="/api/v1/auth")
        replay = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": DEV_ORIGIN, "X-CSRF-Token": new_csrf},
        )
        assert replay.status_code == 401

        async with async_session_factory() as session:
            fam_rows = (
                await session.execute(
                    select(AuthRefreshToken).where(AuthRefreshToken.family_id == family_id)
                )
            ).scalars().all()
            assert len(fam_rows) >= 2
            assert all(r.revoked_at is not None for r in fam_rows)
            audit = (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.action == "auth.refresh_replay_detected",
                        AuditLog.resource_id == str(family_id),
                    )
                )
            ).scalar_one_or_none()
            assert audit is not None

        # Verify /auth/me works with access token
        me = await client.get(
            "/api/v1/auth/me", headers={"Authorization": f"Bearer {access_token}"}
        )
        assert me.status_code == 200
        assert me.json()["data"]["email"] == email
    finally:
        await _cleanup_users_by_email(email)


async def test_session_ownership_and_password_reset_lifecycle(
    client: AsyncClient,
    _disable_rl_and_use_memory_email: InMemoryEmailProvider,
) -> None:
    email_a = _unique_email("sessa")
    email_b = _unique_email("sessb")
    pw = "Strong!Password2026"
    new_pw = "BrandNew!Password2027"
    provider = _disable_rl_and_use_memory_email
    try:
        for em in (email_a, email_b):
            await client.post(
                "/api/v1/auth/register",
                json={"email": em, "password": pw, "full_name": "Student", "dpdp_consent": True},
            )

        login_a = await client.post("/api/v1/auth/login", json={"email": email_a, "password": pw})
        tok_a = login_a.json()["data"]["access_token"]
        login_b = await client.post("/api/v1/auth/login", json={"email": email_b, "password": pw})
        tok_b = login_b.json()["data"]["access_token"]

        sess_b = (
            await client.get("/api/v1/auth/sessions", headers={"Authorization": f"Bearer {tok_b}"})
        ).json()["data"]
        assert len(sess_b) >= 1

        # User A cannot revoke User B's session (404 anti-IDOR)
        idor = await client.delete(
            f"/api/v1/auth/sessions/{sess_b[0]['id']}",
            headers={"Authorization": f"Bearer {tok_a}"},
        )
        assert idor.status_code == 404

        # Password reset anti-enumeration: identical 202 payload
        unknown_req = await client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": _unique_email("ghost")},
        )
        known_req = await client.post(
            "/api/v1/auth/password-reset/request",
            json={"email": email_a},
        )
        assert unknown_req.status_code == 202
        assert known_req.status_code == 202
        assert unknown_req.json()["data"]["message"] == known_req.json()["data"]["message"]

        assert len(provider.sent) == 1
        match = re.search(r"token=([A-Za-z0-9_-]+)", provider.sent[0].body_text)
        assert match is not None
        raw_reset_token = match.group(1)

        # Reset confirms once and revokes active sessions
        confirm = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": raw_reset_token, "new_password": new_pw},
        )
        assert confirm.status_code == 200

        # Single-use: reusing reset token fails
        reuse = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": raw_reset_token, "new_password": "Another!Password2028"},
        )
        assert reuse.status_code == 400

        # Expired token fails cleanly
        async with async_session_factory() as session:
            user_a = (await session.execute(select(User).where(User.email == email_a))).scalar_one()
            exp_raw = "expired-reset-token-1234567890"
            session.add(
                PasswordResetToken(
                    user_id=user_a.id,
                    token_hash=sha256_hex(exp_raw),
                    expires_at=datetime.now(UTC) - timedelta(minutes=5),
                )
            )
            await session.commit()
        exp_resp = await client.post(
            "/api/v1/auth/password-reset/confirm",
            json={"token": exp_raw, "new_password": "Another!Password2029"},
        )
        assert exp_resp.status_code == 400

        # Old password rejected, new password succeeds
        old_login = await client.post("/api/v1/auth/login", json={"email": email_a, "password": pw})
        assert old_login.status_code == 401
        new_login = await client.post(
            "/api/v1/auth/login", json={"email": email_a, "password": new_pw}
        )
        assert new_login.status_code == 200

        # Change password rejects same password and succeeds with new one
        tok_new = new_login.json()["data"]["access_token"]
        same_chg = await client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {tok_new}"},
            json={"current_password": new_pw, "new_password": new_pw},
        )
        assert same_chg.status_code == 422
        ok_chg = await client.post(
            "/api/v1/auth/change-password",
            headers={"Authorization": f"Bearer {tok_new}"},
            json={"current_password": new_pw, "new_password": "Final!Password2030"},
        )
        assert ok_chg.status_code == 200
    finally:
        await _cleanup_users_by_email(email_a, email_b)


async def test_brute_force_account_lockout(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    email = _unique_email("lockout")
    pw = "Strong!Password2026"
    monkeypatch.setattr(settings, "login_lockout_threshold", 3)
    try:
        await client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": pw, "full_name": "Lock Test", "dpdp_consent": True},
        )
        for _ in range(2):
            r = await client.post("/api/v1/auth/login", json={"email": email, "password": "wrong"})
            assert r.status_code == 401
        locked = await client.post("/api/v1/auth/login", json={"email": email, "password": "wrong"})
        assert locked.status_code == 423
        # Even the right password is blocked while locked
        blocked = await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
        assert blocked.status_code == 423

        # Ensure DB counter matches and clear lock directly
        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE users SET locked_until = NULL, failed_login_attempts = 0 WHERE email = :e"),
                {"e": email},
            )
            await session.commit()
    finally:
        await _cleanup_users_by_email(email)
