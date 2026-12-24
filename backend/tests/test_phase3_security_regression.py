"""Phase 3 security regression suite: R-19 fail-closed rate limit, family isolation, PII & audit."""

from __future__ import annotations

import base64
import secrets
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from redis.exceptions import ConnectionError as RedisConnectionError
from sqlalchemy import delete, select, text

from app.core import rate_limit
from app.core.config import Settings, settings
from app.core.database import async_session_factory
from app.core.email import InMemoryEmailProvider, set_email_provider_override
from app.core.security import CSRF_COOKIE_NAME, REFRESH_COOKIE_NAME, sha256_hex
from app.modules.academic.seed import run_seed
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import (
    AuthRefreshToken,
    EmailVerificationChallenge,
    User,
)

DEV_ORIGIN = "http://localhost:3000"


@pytest.fixture(autouse=True)
async def _seed_and_setup() -> None:
    async with async_session_factory() as session:
        await run_seed(session)


async def _mk_user(
    client: AsyncClient, prefix: str, role: str = "student"
) -> tuple[str, str, str]:
    email = f"{prefix}-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "SecReg!Password2026"
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": pw, "full_name": prefix, "dpdp_consent": True},
    )
    if role != "student":
        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE users SET role = :r WHERE email = :e"), {"r": role, "e": email}
            )
            await session.commit()
    return email, pw, (
        await client.post("/api/v1/auth/login", json={"email": email, "password": pw})
    ).json()["data"]["access_token"]


async def _cleanup(*emails: str) -> None:
    async with async_session_factory() as session:
        rows = await session.execute(select(User.id).where(User.email.in_(list(emails))))
        uids = [r[0] for r in rows.all()]
        if uids:
            await session.execute(delete(AuditLog).where(AuditLog.actor_user_id.in_(uids)))
            await session.execute(
                delete(AuditLog).where(AuditLog.resource_id.in_([str(u) for u in uids]))
            )
        await session.execute(delete(User).where(User.email.in_(list(emails))))
        await session.commit()


def test_r19_startup_rejects_disabled_or_fail_open_rate_limit_in_staging_prod() -> None:
    good_key = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    good_jwt = secrets.token_urlsafe(32)
    good_salt = secrets.token_hex(24)

    for env in ("staging", "production"):
        with pytest.raises(ValueError, match="RATE_LIMIT_FAIL_CLOSED"):
            Settings(
                app_env=env,
                cookie_secure=True,
                email_provider="smtp",
                jwt_secret_key=good_jwt,
                hash_salt=good_salt,
                id_encryption_key=good_key,
                rate_limit_enabled=True,
                rate_limit_fail_closed=False,
            )
        with pytest.raises(ValueError, match="RATE_LIMIT_ENABLED"):
            Settings(
                app_env=env,
                cookie_secure=True,
                email_provider="smtp",
                jwt_secret_key=good_jwt,
                hash_salt=good_salt,
                id_encryption_key=good_key,
                rate_limit_enabled=False,
                rate_limit_fail_closed=True,
            )


async def test_r19_redis_outage_fails_closed_in_prod_and_open_in_dev(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class _BrokenRedis:
        def pipeline(self, transaction: bool = True) -> _BrokenRedis:
            return self

        def zremrangebyscore(self, *args: object) -> None:
            return None

        def zcard(self, *args: object) -> None:
            return None

        def zadd(self, *args: object) -> None:
            return None

        def expire(self, *args: object) -> None:
            return None

        async def execute(self) -> None:
            raise RedisConnectionError("Simulated Redis outage")

    monkeypatch.setattr(rate_limit, "get_redis", lambda: _BrokenRedis())
    monkeypatch.setattr(settings, "rate_limit_enabled", True)

    # 1. Fail-closed mode (staging/production behavior) returns 503 + Retry-After on auth routes
    monkeypatch.setattr(settings, "rate_limit_fail_closed", True)
    reg_503 = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"outage-{uuid.uuid4().hex[:6]}@example.ac.in",
            "password": "Valid!Password2026",
            "full_name": "Outage Check",
            "dpdp_consent": True,
        },
    )
    assert reg_503.status_code == 503
    assert reg_503.headers.get("retry-after") == "30"

    login_503 = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.ac.in", "password": "Valid!Password2026"},
    )
    assert login_503.status_code == 503
    assert login_503.headers.get("retry-after") == "30"

    # 2. Local dev resilience mode fails open cleanly (returns 401 for bad creds, NOT 503)
    monkeypatch.setattr(settings, "rate_limit_fail_closed", False)
    monkeypatch.setattr(settings, "app_env", "development")
    login_dev = await client.post(
        "/api/v1/auth/login",
        json={"email": "nobody@example.ac.in", "password": "Valid!Password2026"},
    )
    assert login_dev.status_code == 401


async def test_surgical_refresh_family_revocation_and_audit_sanitization(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    set_email_provider_override(InMemoryEmailProvider())
    em, pw, _ = await _mk_user(client, "famuser")
    adm_em, _, adm_tok = await _mk_user(client, "famadm", role="platform_admin")
    try:
        # Device 1 -> Family A
        d1 = await client.post("/api/v1/auth/login", json={"email": em, "password": pw})
        d1_old_refresh = d1.cookies.get(REFRESH_COOKIE_NAME)
        d1_csrf = d1.json()["data"]["csrf_token"]
        assert d1_old_refresh is not None

        # Rotate Device 1 once
        d1_rot = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": DEV_ORIGIN, "X-CSRF-Token": d1_csrf},
        )
        assert d1_rot.status_code == 200
        d1_rot_csrf = d1_rot.json()["data"]["csrf_token"]

        # Device 2 -> Family B (completely independent login)
        d2 = await client.post("/api/v1/auth/login", json={"email": em, "password": pw})
        d2_refresh = d2.cookies.get(REFRESH_COOKIE_NAME)
        d2_csrf = d2.json()["data"]["csrf_token"]
        assert d2_refresh is not None

        async with async_session_factory() as session:
            fam_a = (
                await session.execute(
                    select(AuthRefreshToken.family_id).where(
                        AuthRefreshToken.token_hash == sha256_hex(d1_old_refresh)
                    )
                )
            ).scalar_one()
            fam_b = (
                await session.execute(
                    select(AuthRefreshToken.family_id).where(
                        AuthRefreshToken.token_hash == sha256_hex(d2_refresh)
                    )
                )
            ).scalar_one()
            assert fam_a != fam_b

        # Replay Device 1's old rotated token -> revokes Family A ONLY
        client.cookies.set(REFRESH_COOKIE_NAME, d1_old_refresh, path="/api/v1/auth")
        client.cookies.set(CSRF_COOKIE_NAME, d1_rot_csrf, path="/api/v1/auth")
        replay = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": DEV_ORIGIN, "X-CSRF-Token": d1_rot_csrf},
        )
        assert replay.status_code == 401

        # Device 2 (Family B) MUST remain active and refresh cleanly!
        client.cookies.set(REFRESH_COOKIE_NAME, d2_refresh, path="/api/v1/auth")
        client.cookies.set(CSRF_COOKIE_NAME, d2_csrf, path="/api/v1/auth")
        d2_still_ok = await client.post(
            "/api/v1/auth/refresh",
            headers={"Origin": DEV_ORIGIN, "X-CSRF-Token": d2_csrf},
        )
        assert d2_still_ok.status_code == 200

        # Expired email OTP challenge cannot be consumed
        col = (await client.get("/api/v1/academic/colleges?state=Karnataka")).json()["data"][0]
        async with async_session_factory() as session:
            u = (await session.execute(select(User).where(User.email == em))).scalar_one()
            session.add(
                EmailVerificationChallenge(
                    user_id=u.id,
                    college_id=uuid.UUID(col["id"]),
                    institutional_email="exp@sample-auto-blr.edu.in",
                    otp_hash=sha256_hex("123456"),
                    expires_at=datetime.now(UTC) - timedelta(minutes=2),
                )
            )
            await session.commit()
        exp_otp = await client.post(
            "/api/v1/verification/email/confirm",
            headers={"Authorization": f"Bearer {d2_still_ok.json()['data']['access_token']}"},
            json={"otp": "123456"},
        )
        assert exp_otp.status_code == 400

        # Audit logs expose zero raw passwords, hashes, OTPs, tokens, or encryption keys
        aud = await client.get(
            "/api/v1/admin/audit-logs?page=1&page_size=50",
            headers={"Authorization": f"Bearer {adm_tok}"},
        )
        assert aud.status_code == 200
        raw_text = aud.text
        assert "$argon2id$" not in raw_text
        assert pw not in raw_text
        assert d1_old_refresh not in raw_text
        assert "ephemeral_object_key" not in raw_text
    finally:
        set_email_provider_override(None)
        await _cleanup(em, adm_em)


async def test_public_academic_endpoints_leak_zero_student_pii(client: AsyncClient) -> None:
    forbidden_keys = {"email", "password_hash", "institutional_email", "ip_hash", "token_hash"}
    for path in (
        "/api/v1/academic/colleges",
        "/api/v1/academic/branches",
        "/api/v1/academic/degrees",
        "/api/v1/academic/years",
        "/api/v1/academic/semesters",
        "/api/v1/academic/subjects",
        "/api/v1/academic/courses",
        "/api/v1/academic/resources",
        "/api/v1/academic/requirements",
    ):
        resp = await client.get(path)
        assert resp.status_code == 200, f"Public endpoint failed: {path}"
        body = resp.text
        for key in forbidden_keys:
            assert f'"{key}":' not in body, f"Potential PII field '{key}' leaked at {path}"
