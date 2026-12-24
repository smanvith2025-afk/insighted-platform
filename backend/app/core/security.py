"""Core cryptography, Argon2id hashing, JWT, cookies, dual CSRF, and RBAC dependencies."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from argon2.low_level import Type
from fastapi import Depends, HTTPException, Request, Response, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.database import get_db

# OWASP-aligned Argon2id defaults
_password_hasher = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    type=Type.ID,
)

# Precomputed once at import time so unknown-email logins perform equivalent Argon2id work
_DUMMY_PASSWORD_HASH: str = _password_hasher.hash("dummy-timing-equalizer-never-matches-user")

REFRESH_COOKIE_NAME = "insighted_refresh"
CSRF_COOKIE_NAME = "insighted_csrf"
CSRF_HEADER_NAME = "X-CSRF-Token"
AUTH_COOKIE_PATH = "/api/v1/auth"
JWT_ISSUER = "insighted-api"

_bearer_scheme = HTTPBearer(auto_error=False)

_COMMON_WEAK_PASSWORDS = frozenset(
    {
        "password123",
        "password1234",
        "1234567890",
        "12345678901",
        "qwerty12345",
        "qwertyuiop",
        "letmein1234",
        "admin123456",
        "welcome1234",
        "insighted123",
        "engineering123",
    }
)


def hash_password(plain_password: str) -> str:
    """Hash password using Argon2id."""
    return _password_hasher.hash(plain_password)


def verify_password(plain_password: str, password_hash: str) -> tuple[bool, bool]:
    """Verify password against Argon2id hash. Returns (is_valid, needs_rehash)."""
    try:
        valid = _password_hasher.verify(password_hash, plain_password)
        return valid, _password_hasher.check_needs_rehash(password_hash)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False, False


def dummy_verify_password(plain_password: str) -> None:
    """Equalize response timing on login attempts for unknown accounts."""
    try:
        _password_hasher.verify(_DUMMY_PASSWORD_HASH, plain_password)
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return


def validate_password_policy(password: str, email: str | None = None) -> None:
    """Enforce Phase 3 password policy (10..128 chars, non-trivial)."""
    if len(password) < 10:
        raise ValueError("Password must be at least 10 characters long.")
    if len(password) > 128:
        raise ValueError("Password must be at most 128 characters long.")
    if not password.strip():
        raise ValueError("Password cannot be whitespace only.")
    lowered = password.lower()
    if lowered in _COMMON_WEAK_PASSWORDS:
        raise ValueError("This password is too common. Choose a stronger passphrase.")
    if email:
        local_part = email.split("@", 1)[0].strip().lower()
        if len(local_part) >= 4 and local_part in lowered:
            raise ValueError("Password must not contain your email username.")


def generate_opaque_token(nbytes: int = 32) -> str:
    """Generate a high-entropy URL-safe CSPRNG opaque token."""
    return secrets.token_urlsafe(nbytes)


def generate_otp_6() -> str:
    """Generate a 6-digit CSPRNG numeric OTP."""
    return f"{secrets.randbelow(1_000_000):06d}"


def sha256_hex(value: str) -> str:
    """Return lowercase hex SHA-256 digest of value."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def salted_hash(value: str) -> str:
    """Return salted SHA-256 digest for IP addresses and ID deduplication hashes."""
    payload = f"{settings.hash_salt}:{value.strip().lower()}".encode()
    return hashlib.sha256(payload).hexdigest()


def hash_ip(ip_address: str | None) -> str | None:
    """Hash client IP address using server salt for privacy-preserving audit trails."""
    if not ip_address:
        return None
    return salted_hash(ip_address)


def extract_client_ip(request: Request) -> str | None:
    """Return direct client IP (do not blindly trust spoofed X-Forwarded-For in direct mode)."""
    return request.client.host if request.client else None


def create_access_token(
    *,
    user_id: uuid.UUID,
    role: str,
    email: str,
) -> tuple[str, int]:
    """Create a short-lived signed JWT access token. Returns (token, expires_in_seconds)."""
    now = datetime.now(UTC)
    expires_in = settings.access_token_expire_minutes * 60
    exp = now + timedelta(seconds=expires_in)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "role": role,
        "email": email,
        "typ": "access",
        "iss": JWT_ISSUER,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
        "jti": uuid.uuid4().hex,
    }
    token = jwt.encode(payload, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
    return token, expires_in


def decode_access_token(token: str) -> dict[str, Any]:
    """Decode and strictly verify an access JWT."""
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret_key,
            algorithms=[settings.jwt_algorithm],
            issuer=JWT_ISSUER,
            options={"require": ["sub", "role", "exp", "iat", "iss", "typ"]},
        )
    except jwt.PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired access token.",
        ) from exc

    if payload.get("typ") != "access":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type.",
        )
    return payload


def set_auth_cookies(response: Response, refresh_token: str, csrf_token: str) -> None:
    """Set HttpOnly refresh cookie + readable double-submit CSRF cookie scoped to /api/v1/auth."""
    max_age = settings.refresh_token_expire_days * 86400
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=max_age,
        path=AUTH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=max_age,
        path=AUTH_COOKIE_PATH,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
    )


def clear_auth_cookies(response: Response) -> None:
    """Clear both refresh and CSRF cookies using matching attributes."""
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=AUTH_COOKIE_PATH,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME,
        path=AUTH_COOKIE_PATH,
        httponly=False,
        secure=settings.cookie_secure,
        samesite="lax",
    )


def _extract_request_origin(request: Request) -> str | None:
    origin = request.headers.get("Origin")
    if origin:
        return origin.rstrip("/")
    referer = request.headers.get("Referer")
    if referer:
        parsed = urlsplit(referer)
        if parsed.scheme and parsed.netloc:
            return f"{parsed.scheme}://{parsed.netloc}".rstrip("/")
    return None


def verify_dual_csrf(request: Request) -> None:
    """Enforce dual CSRF defense: Origin/Referer allowlist AND double-submit token match."""
    allowed = {o.rstrip("/") for o in settings.cors_origin_list}
    req_origin = _extract_request_origin(request)
    if not req_origin or req_origin not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed: invalid or missing origin.",
        )

    csrf_cookie = request.cookies.get(CSRF_COOKIE_NAME)
    csrf_header = request.headers.get(CSRF_HEADER_NAME)
    if not csrf_cookie or not csrf_header:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed: missing CSRF token.",
        )
    if not secrets.compare_digest(csrf_cookie, csrf_header):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="CSRF validation failed: token mismatch.",
        )


def apply_no_store(response: Response) -> None:
    """Disable caching for sensitive authentication and verification responses."""
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate"
    response.headers["Pragma"] = "no-cache"


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Resolve and validate the currently authenticated User from Bearer access JWT."""
    from app.modules.auth_profiles.models import User

    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication credentials were not provided.",
        )

    payload = decode_access_token(credentials.credentials)
    try:
        user_id = uuid.UUID(str(payload["sub"]))
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication subject.",
        ) from exc

    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active or user.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive or no longer available.",
        )
    return user


async def get_optional_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return authenticated User when a Bearer token is supplied, or None if anonymous."""
    if credentials is None:
        return None
    return await get_current_user(credentials=credentials, db=db)


def require_roles(*allowed_roles: str) -> Callable[..., Any]:
    """Dependency enforcing RBAC role membership (default-deny)."""
    role_set = frozenset(allowed_roles)

    async def _role_guard(current_user: Any = Depends(get_current_user)) -> Any:
        if current_user.role not in role_set:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Insufficient permissions for this action.",
            )
        return current_user

    return _role_guard


VERIFIED_STUDENT_STATUSES: frozenset[str] = frozenset({"email_verified", "id_verified"})


async def require_verified_student(current_user: Any = Depends(get_current_user)) -> Any:
    """Dependency requiring an active, unexpired email- or ID-verified student account."""
    if current_user.verification_status not in VERIFIED_STUDENT_STATUSES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Verified student status is required for this action.",
        )
    exp = current_user.verification_expires_at
    if exp is not None:
        exp_utc = exp if exp.tzinfo else exp.replace(tzinfo=UTC)
        if exp_utc <= datetime.now(UTC):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Student verification has expired. Please re-verify your institutional status.",
            )
    return current_user
