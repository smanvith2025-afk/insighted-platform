"""S1 Auth & Profiles async SQLAlchemy repository."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import and_, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.academic.models import Branch, College
from app.modules.auth_profiles.models import (
    AuthRefreshToken,
    EmailVerificationChallenge,
    IdVerificationRequest,
    PasswordResetToken,
    StudentProfile,
    User,
)


async def get_user_by_id(db: AsyncSession, user_id: uuid.UUID) -> User | None:
    res = await db.execute(select(User).where(User.id == user_id))
    return res.scalar_one_or_none()


async def get_user_by_email_ci(db: AsyncSession, email: str) -> User | None:
    normalized = email.strip().lower()
    res = await db.execute(select(User).where(func.lower(User.email) == normalized))
    return res.scalar_one_or_none()


async def get_student_profile_by_user_id(
    db: AsyncSession, user_id: uuid.UUID
) -> StudentProfile | None:
    res = await db.execute(select(StudentProfile).where(StudentProfile.user_id == user_id))
    return res.scalar_one_or_none()


async def get_college_by_id(db: AsyncSession, college_id: uuid.UUID) -> College | None:
    """Read-only lookup used for college validation & email domain matching."""
    res = await db.execute(select(College).where(College.id == college_id))
    return res.scalar_one_or_none()


async def get_branch_by_id(db: AsyncSession, branch_id: uuid.UUID) -> Branch | None:
    """Read-only lookup used for FK validation in profile PATCH."""
    res = await db.execute(select(Branch).where(Branch.id == branch_id))
    return res.scalar_one_or_none()


async def get_refresh_token_by_hash(
    db: AsyncSession, token_hash: str
) -> AuthRefreshToken | None:
    res = await db.execute(
        select(AuthRefreshToken).where(AuthRefreshToken.token_hash == token_hash)
    )
    return res.scalar_one_or_none()


async def list_active_sessions_for_user(
    db: AsyncSession, user_id: uuid.UUID, now: datetime
) -> list[AuthRefreshToken]:
    res = await db.execute(
        select(AuthRefreshToken)
        .where(
            AuthRefreshToken.user_id == user_id,
            AuthRefreshToken.revoked_at.is_(None),
            AuthRefreshToken.expires_at > now,
        )
        .order_by(AuthRefreshToken.created_at.desc())
    )
    return list(res.scalars().all())


async def revoke_token_family(db: AsyncSession, family_id: uuid.UUID, now: datetime) -> int:
    res: CursorResult[Any] = await db.execute(
        update(AuthRefreshToken)
        .where(AuthRefreshToken.family_id == family_id, AuthRefreshToken.revoked_at.is_(None))
        .values(revoked_at=now)
    )  # type: ignore[assignment]
    return int(res.rowcount or 0)


async def revoke_all_user_sessions(
    db: AsyncSession,
    user_id: uuid.UUID,
    now: datetime,
    *,
    exclude_token_id: uuid.UUID | None = None,
) -> int:
    stmt = update(AuthRefreshToken).where(
        AuthRefreshToken.user_id == user_id,
        AuthRefreshToken.revoked_at.is_(None),
    )
    if exclude_token_id is not None:
        stmt = stmt.where(AuthRefreshToken.id != exclude_token_id)
    res: CursorResult[Any] = await db.execute(stmt.values(revoked_at=now))  # type: ignore[assignment]
    return int(res.rowcount or 0)


async def get_password_reset_token_by_hash(
    db: AsyncSession, token_hash: str
) -> PasswordResetToken | None:
    res = await db.execute(
        select(PasswordResetToken).where(PasswordResetToken.token_hash == token_hash)
    )
    return res.scalar_one_or_none()


async def invalidate_open_reset_tokens(
    db: AsyncSession, user_id: uuid.UUID, now: datetime
) -> None:
    await db.execute(
        update(PasswordResetToken)
        .where(PasswordResetToken.user_id == user_id, PasswordResetToken.used_at.is_(None))
        .values(used_at=now)
    )


async def invalidate_open_email_challenges(
    db: AsyncSession, user_id: uuid.UUID, now: datetime
) -> None:
    await db.execute(
        update(EmailVerificationChallenge)
        .where(
            EmailVerificationChallenge.user_id == user_id,
            EmailVerificationChallenge.consumed_at.is_(None),
        )
        .values(consumed_at=now)
    )


async def get_latest_open_email_challenge(
    db: AsyncSession, user_id: uuid.UUID
) -> EmailVerificationChallenge | None:
    res = await db.execute(
        select(EmailVerificationChallenge)
        .where(
            EmailVerificationChallenge.user_id == user_id,
            EmailVerificationChallenge.consumed_at.is_(None),
        )
        .order_by(EmailVerificationChallenge.created_at.desc())
        .limit(1)
    )
    return res.scalar_one_or_none()


async def get_latest_id_verification_for_user(
    db: AsyncSession, user_id: uuid.UUID
) -> IdVerificationRequest | None:
    res = await db.execute(
        select(IdVerificationRequest)
        .where(IdVerificationRequest.user_id == user_id)
        .order_by(IdVerificationRequest.created_at.desc())
        .limit(1)
    )
    return res.scalar_one_or_none()


async def get_id_verification_by_id(
    db: AsyncSession, request_id: uuid.UUID
) -> IdVerificationRequest | None:
    res = await db.execute(
        select(IdVerificationRequest).where(IdVerificationRequest.id == request_id)
    )
    return res.scalar_one_or_none()


async def list_id_verifications_for_admin(
    db: AsyncSession,
    *,
    status_filter: str | None = "pending",
    scoped_college_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[tuple[IdVerificationRequest, User]], int]:
    filters = []
    if status_filter and status_filter != "all":
        filters.append(IdVerificationRequest.status == status_filter)
    if scoped_college_id is not None:
        filters.append(IdVerificationRequest.college_id == scoped_college_id)

    base_stmt = select(IdVerificationRequest, User).join(
        User, IdVerificationRequest.user_id == User.id
    )
    count_stmt = select(func.count(IdVerificationRequest.id))
    if filters:
        base_stmt = base_stmt.where(and_(*filters))
        count_stmt = count_stmt.where(and_(*filters))

    total = int((await db.execute(count_stmt)).scalar_one())
    rows = await db.execute(
        base_stmt.order_by(IdVerificationRequest.created_at.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return [(row[0], row[1]) for row in rows.all()], total


async def list_expired_retained_id_verifications(
    db: AsyncSession, now: datetime
) -> list[IdVerificationRequest]:
    res = await db.execute(
        select(IdVerificationRequest).where(
            IdVerificationRequest.ephemeral_object_key.is_not(None),
            IdVerificationRequest.expires_at.is_not(None),
            IdVerificationRequest.expires_at <= now,
        )
    )
    return list(res.scalars().all())


async def list_retained_id_verifications_for_user(
    db: AsyncSession, user_id: uuid.UUID
) -> list[IdVerificationRequest]:
    res = await db.execute(
        select(IdVerificationRequest).where(
            IdVerificationRequest.user_id == user_id,
            IdVerificationRequest.ephemeral_object_key.is_not(None),
        )
    )
    return list(res.scalars().all())
