"""S1 student verification tests: email OTP, AES-256-GCM ID upload, scoping, immediate purge & 7d sweep."""

from __future__ import annotations

import base64
import re
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from httpx import AsyncClient
from sqlalchemy import delete, select, text

from app.core.config import settings
from app.core.database import async_session_factory
from app.core.email import InMemoryEmailProvider, set_email_provider_override
from app.core.ids import new_uuid7
from app.modules.academic.models import College
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import IdVerificationRequest, StudentProfile, User
from app.modules.auth_profiles.service import purge_expired_id_documents

# Minimal valid PNG magic bytes payload
VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\x18\xdd\x8d\xb0"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


@pytest.fixture
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> tuple[InMemoryEmailProvider, Path]:
    monkeypatch.setattr(settings, "rate_limit_enabled", False)
    monkeypatch.setattr(
        settings,
        "id_encryption_key",
        base64.b64encode(secrets.token_bytes(32)).decode("ascii"),
    )
    upload_dir = tmp_path / "ephemeral"
    monkeypatch.setattr(settings, "ephemeral_upload_dir", str(upload_dir))
    provider = InMemoryEmailProvider()
    set_email_provider_override(provider)
    yield provider, upload_dir
    set_email_provider_override(None)


async def test_email_otp_verification_and_domain_mismatch(
    client: AsyncClient,
    isolated_env: tuple[InMemoryEmailProvider, Path],
) -> None:
    provider, _ = isolated_env
    college_id = new_uuid7()
    email = f"otp-{uuid.uuid4().hex[:8]}@gmail.com"
    pw = "Strong!Password2026"
    domain = f"verify-{uuid.uuid4().hex[:6]}.ac.in"
    try:
        async with async_session_factory() as session:
            session.add(
                College(
                    id=college_id,
                    name=f"Test College {college_id.hex[:6]}",
                    city="Bengaluru",
                    email_domain=domain,
                )
            )
            await session.commit()

        await client.post(
            "/api/v1/auth/register",
            json={"email": email, "password": pw, "full_name": "OTP Student", "dpdp_consent": True},
        )
        tok = (await client.post("/api/v1/auth/login", json={"email": email, "password": pw})).json()[
            "data"
        ]["access_token"]
        headers = {"Authorization": f"Bearer {tok}"}

        # Wrong email domain -> 400
        mismatch = await client.post(
            "/api/v1/verification/email/request",
            headers=headers,
            json={"college_id": str(college_id), "institutional_email": "me@wrong.edu"},
        )
        assert mismatch.status_code == 400

        # Matching domain -> 202 and sends 6-digit OTP
        req = await client.post(
            "/api/v1/verification/email/request",
            headers=headers,
            json={"college_id": str(college_id), "institutional_email": f"student@{domain}"},
        )
        assert req.status_code == 202
        assert len(provider.sent) == 1
        match = re.search(r"(\d{6})", provider.sent[0].body_text)
        assert match is not None
        otp = match.group(1)

        # Wrong OTP -> 400
        bad = await client.post(
            "/api/v1/verification/email/confirm",
            headers=headers,
            json={"otp": "000000" if otp != "000000" else "111111"},
        )
        assert bad.status_code == 400

        # Right OTP -> 200 and upgrades role from student -> verified_student
        good = await client.post(
            "/api/v1/verification/email/confirm",
            headers=headers,
            json={"otp": otp},
        )
        assert good.status_code == 200
        assert good.json()["data"]["verification_status"] == "email_verified"

        me = await client.get("/api/v1/auth/me", headers=headers)
        assert me.json()["data"]["role"] == "verified_student"
    finally:
        async with async_session_factory() as session:
            await session.execute(delete(User).where(User.email == email))
            await session.execute(delete(College).where(College.id == college_id))
            await session.commit()


async def test_id_upload_encryption_scoping_immediate_purge_and_7d_sweep(
    client: AsyncClient,
    isolated_env: tuple[InMemoryEmailProvider, Path],
) -> None:
    _, upload_dir = isolated_env
    college_a, college_b = new_uuid7(), new_uuid7()
    stu_email = f"idstu-{uuid.uuid4().hex[:8]}@example.ac.in"
    cadm_b_email = f"cadmb-{uuid.uuid4().hex[:8]}@example.ac.in"
    padm_email = f"padm-{uuid.uuid4().hex[:8]}@example.ac.in"
    pw = "Strong!Password2026"
    audit_ids: list[str] = []
    try:
        async with async_session_factory() as session:
            session.add(College(id=college_a, name=f"Col A {college_a.hex[:6]}", city="Bengaluru"))
            session.add(College(id=college_b, name=f"Col B {college_b.hex[:6]}", city="Chennai"))
            await session.commit()

        for em in (stu_email, cadm_b_email, padm_email):
            await client.post(
                "/api/v1/auth/register",
                json={"email": em, "password": pw, "full_name": "Verify Test", "dpdp_consent": True},
            )

        async with async_session_factory() as session:
            await session.execute(
                text("UPDATE users SET role = 'college_admin' WHERE email = :e"), {"e": cadm_b_email}
            )
            await session.execute(
                text("UPDATE users SET role = 'platform_admin' WHERE email = :e"), {"e": padm_email}
            )
            cadm_b_user = (
                await session.execute(select(User).where(User.email == cadm_b_email))
            ).scalar_one()
            prof_b = (
                await session.execute(
                    select(StudentProfile).where(StudentProfile.user_id == cadm_b_user.id)
                )
            ).scalar_one()
            prof_b.college_id = college_b
            await session.commit()

        s_tok = (
            await client.post("/api/v1/auth/login", json={"email": stu_email, "password": pw})
        ).json()["data"]["access_token"]
        cb_tok = (
            await client.post("/api/v1/auth/login", json={"email": cadm_b_email, "password": pw})
        ).json()["data"]["access_token"]
        pa_tok = (
            await client.post("/api/v1/auth/login", json={"email": padm_email, "password": pw})
        ).json()["data"]["access_token"]

        # Reject spoofed file claiming image/png with text payload -> 415
        spoof = await client.post(
            "/api/v1/verification/id-upload",
            headers={"Authorization": f"Bearer {s_tok}"},
            data={"college_id": str(college_a), "id_number": "1RV23CS001"},
            files={"document": ("fake.png", b"not actually a png", "image/png")},
        )
        assert spoof.status_code == 415

        # Reject > 5 MB upload -> 413
        too_big = await client.post(
            "/api/v1/verification/id-upload",
            headers={"Authorization": f"Bearer {s_tok}"},
            data={"college_id": str(college_a), "id_number": "1RV23CS001"},
            files={
                "document": ("big.png", VALID_PNG_BYTES + b"0" * (5 * 1024 * 1024), "image/png")
            },
        )
        assert too_big.status_code == 413

        # Valid PNG upload -> 201 and encrypted at rest on disk (NOT plaintext PNG header)
        up = await client.post(
            "/api/v1/verification/id-upload",
            headers={"Authorization": f"Bearer {s_tok}"},
            data={"college_id": str(college_a), "id_number": "1RV23CS001"},
            files={"document": ("id.png", VALID_PNG_BYTES, "image/png")},
        )
        assert up.status_code == 201
        req_id = up.json()["data"]["id"]
        audit_ids.append(req_id)
        assert up.json()["data"]["document_retained"] is True
        assert "ephemeral_object_key" not in up.json()["data"]

        files_on_disk = list(upload_dir.glob("*.enc"))
        assert len(files_on_disk) == 1
        disk_bytes = files_on_disk[0].read_bytes()
        assert not disk_bytes.startswith(b"\x89PNG")

        # Cross-college admin B gets 403 accessing College A request
        cross = await client.get(
            f"/api/v1/admin/verifications/{req_id}/document",
            headers={"Authorization": f"Bearer {cb_tok}"},
        )
        assert cross.status_code == 403

        # Platform admin decrypts & views document with no-store
        doc = await client.get(
            f"/api/v1/admin/verifications/{req_id}/document",
            headers={"Authorization": f"Bearer {pa_tok}"},
        )
        assert doc.status_code == 200
        assert doc.content == VALID_PNG_BYTES
        assert doc.headers["content-type"] == "image/png"
        assert "no-store" in doc.headers["cache-control"]

        # Platform admin approves -> file deleted IMMEDIATELY and key nulled
        dec = await client.post(
            f"/api/v1/admin/verifications/{req_id}/decision",
            headers={"Authorization": f"Bearer {pa_tok}"},
            json={"decision": "approved", "reason": "Verified ID card"},
        )
        assert dec.status_code == 200
        assert dec.json()["data"]["status"] == "approved"
        assert dec.json()["data"]["document_retained"] is False
        assert list(upload_dir.glob("*.enc")) == []

        # Document no longer retrievable -> 404
        gone = await client.get(
            f"/api/v1/admin/verifications/{req_id}/document",
            headers={"Authorization": f"Bearer {pa_tok}"},
        )
        assert gone.status_code == 404

        # Verify student upgraded & audit entries recorded
        me = await client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {s_tok}"})
        assert me.json()["data"]["verification_status"] == "id_verified"
        assert me.json()["data"]["role"] == "verified_student"

        # Upload a second ID and test the 7-day fallback sweep
        up2 = await client.post(
            "/api/v1/verification/id-upload",
            headers={"Authorization": f"Bearer {s_tok}"},
            data={"college_id": str(college_a), "id_number": "1RV23CS002"},
            files={"document": ("id2.png", VALID_PNG_BYTES, "image/png")},
        )
        req2_id = uuid.UUID(up2.json()["data"]["id"])
        audit_ids.append(str(req2_id))
        assert len(list(upload_dir.glob("*.enc"))) == 1

        async with async_session_factory() as session:
            row2 = (
                await session.execute(
                    select(IdVerificationRequest).where(IdVerificationRequest.id == req2_id)
                )
            ).scalar_one()
            row2.expires_at = datetime.now(UTC) - timedelta(hours=1)
            await session.commit()

            purged = await purge_expired_id_documents(session)
            assert purged == 1

            await session.refresh(row2)
            assert row2.status == "expired"
            assert row2.ephemeral_object_key is None
            assert list(upload_dir.glob("*.enc")) == []
    finally:
        async with async_session_factory() as session:
            if audit_ids:
                await session.execute(delete(AuditLog).where(AuditLog.resource_id.in_(audit_ids)))
            await session.execute(delete(User).where(User.email.in_([stu_email, cadm_b_email, padm_email])))
            await session.execute(delete(College).where(College.id.in_([college_a, college_b])))
            await session.commit()
