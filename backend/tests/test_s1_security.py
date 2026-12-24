"""S1 security unit tests: config guards, log redaction, JWT checks, outbox gating, and rate limits."""

from __future__ import annotations

import base64
import secrets
from pathlib import Path

import jwt
import pytest
from fastapi import HTTPException

from app.core.config import Settings, settings
from app.core.email import LocalDevFileOutboxProvider
from app.core.logging import sanitize_mapping
from app.core.rate_limit import enforce_rate_limit
from app.core.security import decode_access_token
from app.modules.auth_profiles.storage import EncryptedLocalDocumentStore


def test_production_settings_validator_forbids_insecure_defaults() -> None:
    good_key = base64.b64encode(secrets.token_bytes(32)).decode("ascii")
    good_jwt = secrets.token_urlsafe(32)
    good_salt = secrets.token_hex(24)

    # cookie_secure=False forbidden in production
    with pytest.raises(ValueError, match="COOKIE_SECURE"):
        Settings(
            app_env="production",
            cookie_secure=False,
            email_provider="smtp",
            jwt_secret_key=good_jwt,
            hash_salt=good_salt,
            id_encryption_key=good_key,
        )

    # dev_outbox forbidden in production
    with pytest.raises(ValueError, match="dev_outbox"):
        Settings(
            app_env="production",
            cookie_secure=True,
            email_provider="dev_outbox",
            jwt_secret_key=good_jwt,
            hash_salt=good_salt,
            id_encryption_key=good_key,
        )

    # Missing ID_ENCRYPTION_KEY forbidden in production
    with pytest.raises(ValueError, match="ID_ENCRYPTION_KEY"):
        Settings(
            app_env="production",
            cookie_secure=True,
            email_provider="smtp",
            jwt_secret_key=good_jwt,
            hash_salt=good_salt,
            id_encryption_key="",
        )

    # Valid production config passes
    ok = Settings(
        app_env="production",
        cookie_secure=True,
        email_provider="smtp",
        jwt_secret_key=good_jwt,
        hash_salt=good_salt,
        id_encryption_key=good_key,
        rate_limit_enabled=True,
        rate_limit_fail_closed=True,
    )
    assert ok.is_dev_or_test is False


def test_sanitize_mapping_redacts_nested_secrets() -> None:
    raw = {
        "user": "student",
        "password": "secret-value",
        "id_encryption_key": "abc",
        "nested": {
            "reset_token": "tok",
            "csrf_token": "csrf",
            "ephemeral_object_key": "obj.enc",
            "safe": "kept",
        },
    }
    cleaned = sanitize_mapping(raw)
    assert cleaned["user"] == "student"
    assert cleaned["password"] == "[REDACTED]"
    assert cleaned["id_encryption_key"] == "[REDACTED]"
    assert cleaned["nested"]["reset_token"] == "[REDACTED]"
    assert cleaned["nested"]["csrf_token"] == "[REDACTED]"
    assert cleaned["nested"]["ephemeral_object_key"] == "[REDACTED]"
    assert cleaned["nested"]["safe"] == "kept"


def test_dev_outbox_provider_blocked_outside_dev(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(settings, "app_env", "production")
    with pytest.raises(RuntimeError, match="forbidden"):
        LocalDevFileOutboxProvider(str(tmp_path / "outbox"))


def test_decode_access_token_rejects_wrong_type_and_bad_signature() -> None:
    bad_typ = jwt.encode(
        {
            "sub": "00000000-0000-0000-0000-000000000001",
            "role": "student",
            "typ": "refresh",
            "iss": "insighted-api",
            "iat": 1700000000,
            "exp": 2000000000,
        },
        settings.jwt_secret_key,
        algorithm=settings.jwt_algorithm,
    )
    with pytest.raises(HTTPException) as exc1:
        decode_access_token(bad_typ)
    assert exc1.value.status_code == 401

    forged = jwt.encode(
        {
            "sub": "00000000-0000-0000-0000-000000000001",
            "role": "platform_admin",
            "typ": "access",
            "iss": "insighted-api",
            "iat": 1700000000,
            "exp": 2000000000,
        },
        "completely-wrong-secret-key-at-least-32-chars",
        algorithm="HS256",
    )
    with pytest.raises(HTTPException) as exc2:
        decode_access_token(forged)
    assert exc2.value.status_code == 401


def test_document_store_blocks_path_traversal(tmp_path: Path) -> None:
    store = EncryptedLocalDocumentStore(str(tmp_path / "uploads"))
    with pytest.raises(ValueError, match="Invalid ephemeral object key"):
        store.get_decrypted("../secrets.env")
    assert store.delete_if_exists("../../etc/passwd") is False


async def test_redis_sliding_window_rate_limit_enforced(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "rate_limit_enabled", True)
    scope = f"test_rl_{secrets.token_hex(4)}"
    ident = f"ip-{secrets.token_hex(4)}"
    await enforce_rate_limit(scope=scope, identifier=ident, limit=2, window_seconds=60)
    await enforce_rate_limit(scope=scope, identifier=ident, limit=2, window_seconds=60)
    with pytest.raises(HTTPException) as exc:
        await enforce_rate_limit(scope=scope, identifier=ident, limit=2, window_seconds=60)
    assert exc.value.status_code == 429
    assert exc.value.headers is not None
    assert "Retry-After" in exc.value.headers
