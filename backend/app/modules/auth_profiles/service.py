"""S1 Auth & Profiles core service (Argon2id, rotating refresh tokens, DPDP erasure, verification)."""

from __future__ import annotations

import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

from fastapi import HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.email import EmailMessage, get_email_provider
from app.core.ids import new_uuid7
from app.core.security import (
    create_access_token,
    dummy_verify_password,
    generate_opaque_token,
    generate_otp_6,
    hash_ip,
    hash_password,
    salted_hash,
    sha256_hex,
    validate_password_policy,
    verify_password,
)
from app.modules.analytics_explainability.service import record_audit_event
from app.modules.auth_profiles import events, repository
from app.modules.auth_profiles.models import (
    AuthRefreshToken,
    EmailVerificationChallenge,
    IdVerificationRequest,
    PasswordResetToken,
    StudentProfile,
    User,
)
from app.modules.auth_profiles.schemas import (
    AdminVerificationQueueItem,
    ProfileBundleResponse,
    ProfileUpdateRequest,
    RegisterRequest,
    SessionItemResponse,
    StudentProfileResponse,
    UserSummaryResponse,
    VerificationRequestSummary,
    VerificationStatusResponse,
)
from app.modules.auth_profiles.storage import get_document_store, validate_uploaded_id_bytes

GENERIC_RESET_MESSAGE = (
    "If an account matches that email address, password reset instructions have been sent."
)
GENERIC_LOGIN_ERROR = "Invalid email or password."


@dataclass(frozen=True, slots=True)
class IssuedAuthTokens:
    access_token: str
    expires_in: int
    refresh_token: str
    csrf_token: str
    user: UserSummaryResponse


def _build_user_summary(user: User, profile: StudentProfile | None) -> UserSummaryResponse:
    return UserSummaryResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role,
        verification_status=user.verification_status,
        institutional_email=user.institutional_email,
        verification_expires_at=user.verification_expires_at,
        dpdp_consent_at=user.dpdp_consent_at,
        onboarding_completed=bool(profile and profile.onboarding_completed_at is not None),
        created_at=user.created_at,
    )


def _build_profile_response(profile: StudentProfile) -> StudentProfileResponse:
    return StudentProfileResponse(
        college_id=profile.college_id,
        branch_id=profile.branch_id,
        degree_programme_id=profile.degree_programme_id,
        academic_year_id=profile.academic_year_id,
        current_semester=profile.current_semester,
        graduation_year=profile.graduation_year,
        semester_budget_inr=profile.semester_budget_inr,
        bio=profile.bio,
        interests=dict(profile.interests or {}),
        ranking_preferences=dict(profile.ranking_preferences or {}),
        existing_equipment=list(profile.existing_equipment or []),
        onboarding_completed_at=profile.onboarding_completed_at,
        updated_at=profile.updated_at,
    )


def _build_verification_summary(req: IdVerificationRequest) -> VerificationRequestSummary:
    return VerificationRequestSummary(
        id=req.id,
        college_id=req.college_id,
        status=req.status,
        created_at=req.created_at,
        decided_at=req.decided_at,
        expires_at=req.expires_at,
        document_retained=req.ephemeral_object_key is not None,
    )


def _normalize_user_agent(ua: str | None) -> str | None:
    if not ua:
        return None
    return ua.strip()[:255] or None


def _ensure_policy(password: str, email: str | None = None) -> None:
    try:
        validate_password_policy(password, email)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc


async def _ensure_profile(db: AsyncSession, user_id: uuid.UUID) -> StudentProfile:
    profile = await repository.get_student_profile_by_user_id(db, user_id)
    if profile is None:
        profile = StudentProfile(user_id=user_id)
        db.add(profile)
        await db.flush()
    return profile


async def register_user(
    db: AsyncSession,
    payload: RegisterRequest,
    *,
    client_ip: str | None,
) -> UserSummaryResponse:
    if not payload.dpdp_consent:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit DPDP privacy consent is required to create an account.",
        )

    email_norm = str(payload.email).strip().lower()
    _ensure_policy(payload.password, email_norm)

    existing = await repository.get_user_by_email_ci(db, email_norm)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    now = datetime.now(UTC)
    user = User(
        id=new_uuid7(),
        email=email_norm,
        password_hash=hash_password(payload.password),
        full_name=payload.full_name,
        role="student",
        verification_status="unverified",
        is_active=True,
        dpdp_consent_at=now,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        ) from exc

    profile = StudentProfile(id=new_uuid7(), user_id=user.id)
    db.add(profile)
    await db.flush()

    await record_audit_event(
        db,
        actor_user_id=user.id,
        action=events.AUTH_REGISTERED,
        resource_type="user",
        resource_id=str(user.id),
        ip_hash=hash_ip(client_ip),
        metadata={"role": "student"},
    )
    await db.commit()
    await db.refresh(user)
    await db.refresh(profile)
    return _build_user_summary(user, profile)


async def login_user(
    db: AsyncSession,
    *,
    email: str,
    password: str,
    client_ip: str | None,
    user_agent: str | None,
) -> IssuedAuthTokens:
    email_norm = email.strip().lower()
    now = datetime.now(UTC)
    ip_hashed = hash_ip(client_ip)
    user = await repository.get_user_by_email_ci(db, email_norm)

    if user is None or not user.is_active or user.deleted_at is not None:
        dummy_verify_password(password)
        await record_audit_event(
            db,
            actor_user_id=None,
            action=events.AUTH_LOGIN_FAILED,
            resource_type="auth",
            resource_id="unknown",
            ip_hash=ip_hashed,
            metadata={"reason": "invalid_credentials"},
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=GENERIC_LOGIN_ERROR)

    if user.locked_until is not None and user.locked_until > now:
        remaining_sec = max(1, int((user.locked_until - now).total_seconds()))
        raise HTTPException(
            status_code=status.HTTP_423_LOCKED,
            detail=f"Account is temporarily locked. Try again in {remaining_sec} seconds.",
            headers={"Retry-After": str(remaining_sec)},
        )

    valid, needs_rehash = verify_password(password, user.password_hash)
    if not valid:
        user.failed_login_attempts = int(user.failed_login_attempts or 0) + 1
        action = events.AUTH_LOGIN_FAILED
        if user.failed_login_attempts >= settings.login_lockout_threshold:
            user.locked_until = now + timedelta(minutes=settings.login_lockout_minutes)
            action = events.AUTH_ACCOUNT_LOCKED
        await record_audit_event(
            db,
            actor_user_id=user.id,
            action=action,
            resource_type="user",
            resource_id=str(user.id),
            ip_hash=ip_hashed,
            metadata={"failed_attempts": user.failed_login_attempts},
        )
        await db.commit()
        if user.locked_until is not None and user.locked_until > now:
            retry_sec = settings.login_lockout_minutes * 60
            raise HTTPException(
                status_code=status.HTTP_423_LOCKED,
                detail="Account locked temporarily due to repeated failed sign-in attempts.",
                headers={"Retry-After": str(retry_sec)},
            )
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=GENERIC_LOGIN_ERROR)

    # Reset lockout counter and opportunistically upgrade Argon2id hash parameters
    user.failed_login_attempts = 0
    user.locked_until = None
    if needs_rehash:
        user.password_hash = hash_password(password)

    profile = await repository.get_student_profile_by_user_id(db, user.id)
    refresh_raw = generate_opaque_token(32)
    csrf_raw = generate_opaque_token(24)
    token_row = AuthRefreshToken(
        id=new_uuid7(),
        user_id=user.id,
        family_id=new_uuid7(),
        token_hash=sha256_hex(refresh_raw),
        user_agent=_normalize_user_agent(user_agent),
        ip_hash=ip_hashed,
        expires_at=now + timedelta(days=settings.refresh_token_expire_days),
    )
    db.add(token_row)

    access_token, expires_in = create_access_token(
        user_id=user.id, role=user.role, email=user.email
    )
    await record_audit_event(
        db,
        actor_user_id=user.id,
        action=events.AUTH_LOGIN_SUCCEEDED,
        resource_type="user",
        resource_id=str(user.id),
        ip_hash=ip_hashed,
        metadata={"session_id": str(token_row.id)},
    )
    await db.commit()

    return IssuedAuthTokens(
        access_token=access_token,
        expires_in=expires_in,
        refresh_token=refresh_raw,
        csrf_token=csrf_raw,
        user=_build_user_summary(user, profile),
    )


async def refresh_session(
    db: AsyncSession,
    *,
    refresh_cookie: str | None,
    client_ip: str | None,
    user_agent: str | None,
) -> IssuedAuthTokens:
    if not refresh_cookie:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh session cookie is missing.",
        )

    now = datetime.now(UTC)
    ip_hashed = hash_ip(client_ip)
    token_hash = sha256_hex(refresh_cookie)
    existing = await repository.get_refresh_token_by_hash(db, token_hash)

    if existing is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh session.",
        )

    # CRITICAL: Token-family reuse detection
    if existing.revoked_at is not None:
        revoked_count = await repository.revoke_token_family(db, existing.family_id, now)
        await record_audit_event(
            db,
            actor_user_id=existing.user_id,
            action=events.AUTH_REFRESH_REPLAY_DETECTED,
            resource_type="auth_session_family",
            resource_id=str(existing.family_id),
            ip_hash=ip_hashed,
            metadata={"revoked_tokens_in_family": revoked_count},
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh session was revoked. Please sign in again.",
        )

    if existing.expires_at <= now:
        existing.revoked_at = now
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh session has expired. Please sign in again.",
        )

    user = await repository.get_user_by_id(db, existing.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        await repository.revoke_token_family(db, existing.family_id, now)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account is inactive or unavailable.",
        )

    # Rotate opaque refresh token strictly within the same family
    new_raw = generate_opaque_token(32)
    new_csrf = generate_opaque_token(24)
    new_row = AuthRefreshToken(
        id=new_uuid7(),
        user_id=user.id,
        family_id=existing.family_id,
        token_hash=sha256_hex(new_raw),
        user_agent=_normalize_user_agent(user_agent) or existing.user_agent,
        ip_hash=ip_hashed,
        expires_at=now + timedelta(days=settings.refresh_token_expire_days),
    )
    db.add(new_row)
    await db.flush()

    existing.revoked_at = now
    existing.replaced_by_token_id = new_row.id

    profile = await repository.get_student_profile_by_user_id(db, user.id)
    access_token, expires_in = create_access_token(
        user_id=user.id, role=user.role, email=user.email
    )
    await db.commit()

    return IssuedAuthTokens(
        access_token=access_token,
        expires_in=expires_in,
        refresh_token=new_raw,
        csrf_token=new_csrf,
        user=_build_user_summary(user, profile),
    )


async def logout_session(
    db: AsyncSession,
    *,
    refresh_cookie: str | None,
    client_ip: str | None,
) -> None:
    if not refresh_cookie:
        return
    existing = await repository.get_refresh_token_by_hash(db, sha256_hex(refresh_cookie))
    if existing is None or existing.revoked_at is not None:
        return
    now = datetime.now(UTC)
    existing.revoked_at = now
    await record_audit_event(
        db,
        actor_user_id=existing.user_id,
        action=events.AUTH_LOGOUT,
        resource_type="auth_session",
        resource_id=str(existing.id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


async def logout_all_sessions(
    db: AsyncSession,
    *,
    current_user: User,
    client_ip: str | None,
) -> None:
    now = datetime.now(UTC)
    count = await repository.revoke_all_user_sessions(db, current_user.id, now)
    await record_audit_event(
        db,
        actor_user_id=current_user.id,
        action=events.AUTH_LOGOUT_ALL,
        resource_type="user",
        resource_id=str(current_user.id),
        ip_hash=hash_ip(client_ip),
        metadata={"revoked_sessions": count},
    )
    await db.commit()


async def list_sessions(
    db: AsyncSession,
    *,
    current_user: User,
    current_refresh_cookie: str | None,
) -> list[SessionItemResponse]:
    now = datetime.now(UTC)
    current_hash = sha256_hex(current_refresh_cookie) if current_refresh_cookie else None
    rows = await repository.list_active_sessions_for_user(db, current_user.id, now)
    return [
        SessionItemResponse(
            id=row.id,
            user_agent=row.user_agent,
            created_at=row.created_at,
            expires_at=row.expires_at,
            is_current=bool(current_hash and secrets.compare_digest(row.token_hash, current_hash)),
        )
        for row in rows
    ]


async def revoke_user_session(
    db: AsyncSession,
    *,
    current_user: User,
    session_id: uuid.UUID,
    client_ip: str | None,
) -> None:
    now = datetime.now(UTC)
    rows = await repository.list_active_sessions_for_user(db, current_user.id, now)
    target = next((r for r in rows if r.id == session_id), None)
    if target is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )
    target.revoked_at = now
    await record_audit_event(
        db,
        actor_user_id=current_user.id,
        action=events.AUTH_SESSION_REVOKED,
        resource_type="auth_session",
        resource_id=str(target.id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


async def request_password_reset(
    db: AsyncSession,
    *,
    email: str,
    client_ip: str | None,
) -> str:
    email_norm = email.strip().lower()
    now = datetime.now(UTC)
    ip_hashed = hash_ip(client_ip)
    user = await repository.get_user_by_email_ci(db, email_norm)

    if user is not None and user.is_active and user.deleted_at is None:
        await repository.invalidate_open_reset_tokens(db, user.id, now)
        raw_token = generate_opaque_token(32)
        reset_row = PasswordResetToken(
            id=new_uuid7(),
            user_id=user.id,
            token_hash=sha256_hex(raw_token),
            expires_at=now + timedelta(minutes=settings.password_reset_expire_minutes),
            ip_hash=ip_hashed,
        )
        db.add(reset_row)
        await record_audit_event(
            db,
            actor_user_id=user.id,
            action=events.AUTH_PASSWORD_RESET_REQUESTED,
            resource_type="user",
            resource_id=str(user.id),
            ip_hash=ip_hashed,
        )
        await db.commit()

        reset_url = f"{settings.cors_origin_list[0].rstrip('/')}/reset-password?token={raw_token}"
        provider = get_email_provider()
        await provider.send(
            EmailMessage(
                to=user.email,
                subject="InsightEd — Password Reset Request",
                category="password_reset",
                body_text=(
                    "You requested a password reset for your InsightEd account.\n\n"
                    f"Use this single-use link within {settings.password_reset_expire_minutes} minutes:\n"
                    f"{reset_url}\n\n"
                    "If you did not request this, you can safely ignore this email."
                ),
            )
        )
    return GENERIC_RESET_MESSAGE


async def confirm_password_reset(
    db: AsyncSession,
    *,
    token: str,
    new_password: str,
    client_ip: str | None,
) -> None:
    now = datetime.now(UTC)
    ip_hashed = hash_ip(client_ip)
    reset_row = await repository.get_password_reset_token_by_hash(db, sha256_hex(token))

    if (
        reset_row is None
        or reset_row.used_at is not None
        or reset_row.expires_at <= now
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset link is invalid or has expired.",
        )

    user = await repository.get_user_by_id(db, reset_row.user_id)
    if user is None or not user.is_active or user.deleted_at is not None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Reset link is invalid or has expired.",
        )

    _ensure_policy(new_password, user.email)
    user.password_hash = hash_password(new_password)
    user.failed_login_attempts = 0
    user.locked_until = None
    reset_row.used_at = now
    await repository.invalidate_open_reset_tokens(db, user.id, now)
    revoked = await repository.revoke_all_user_sessions(db, user.id, now)
    await record_audit_event(
        db,
        actor_user_id=user.id,
        action=events.AUTH_PASSWORD_RESET_COMPLETED,
        resource_type="user",
        resource_id=str(user.id),
        ip_hash=ip_hashed,
        metadata={"revoked_sessions": revoked},
    )
    await db.commit()


async def change_password(
    db: AsyncSession,
    *,
    current_user: User,
    current_password: str,
    new_password: str,
    current_refresh_cookie: str | None,
    client_ip: str | None,
) -> None:
    valid, _ = verify_password(current_password, current_user.password_hash)
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect.",
        )
    if secrets.compare_digest(current_password, new_password):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="New password must be different from your current password.",
        )
    _ensure_policy(new_password, current_user.email)
    now = datetime.now(UTC)
    current_user.password_hash = hash_password(new_password)

    exclude_id: uuid.UUID | None = None
    if current_refresh_cookie:
        cur = await repository.get_refresh_token_by_hash(db, sha256_hex(current_refresh_cookie))
        if cur is not None and cur.user_id == current_user.id:
            exclude_id = cur.id

    revoked = await repository.revoke_all_user_sessions(
        db, current_user.id, now, exclude_token_id=exclude_id
    )
    await record_audit_event(
        db,
        actor_user_id=current_user.id,
        action=events.AUTH_PASSWORD_CHANGED,
        resource_type="user",
        resource_id=str(current_user.id),
        ip_hash=hash_ip(client_ip),
        metadata={"revoked_other_sessions": revoked},
    )
    await db.commit()


async def get_profile_bundle(db: AsyncSession, user: User) -> ProfileBundleResponse:
    profile = await _ensure_profile(db, user.id)
    await db.commit()
    return ProfileBundleResponse(
        user=_build_user_summary(user, profile),
        profile=_build_profile_response(profile),
    )


async def update_profile(
    db: AsyncSession,
    *,
    user: User,
    payload: ProfileUpdateRequest,
    client_ip: str | None,
) -> ProfileBundleResponse:
    profile = await _ensure_profile(db, user.id)
    fields_set = payload.model_fields_set
    updated_fields: list[str] = []

    if "full_name" in fields_set:
        user.full_name = payload.full_name
        updated_fields.append("full_name")

    from app.modules.academic import service as academic_service

    if "college_id" in fields_set:
        if payload.college_id is not None:
            await academic_service.verify_college_exists(db, payload.college_id)
        profile.college_id = payload.college_id
        updated_fields.append("college_id")

    if "branch_id" in fields_set:
        if payload.branch_id is not None:
            await academic_service.verify_branch_exists(db, payload.branch_id)
        profile.branch_id = payload.branch_id
        updated_fields.append("branch_id")

    if "degree_programme_id" in fields_set:
        if payload.degree_programme_id is not None:
            await academic_service.verify_degree_programme_exists(db, payload.degree_programme_id)
        profile.degree_programme_id = payload.degree_programme_id
        updated_fields.append("degree_programme_id")

    if "academic_year_id" in fields_set:
        if payload.academic_year_id is not None:
            await academic_service.verify_academic_year_exists(db, payload.academic_year_id)
        profile.academic_year_id = payload.academic_year_id
        updated_fields.append("academic_year_id")

    for field_name in (
        "current_semester",
        "graduation_year",
        "semester_budget_inr",
        "bio",
        "interests",
        "ranking_preferences",
        "existing_equipment",
    ):
        if field_name in fields_set:
            val = getattr(payload, field_name)
            if val is None and field_name in (
                "interests",
                "ranking_preferences",
                "existing_equipment",
            ):
                continue
            if val is None and field_name == "semester_budget_inr":
                continue
            setattr(profile, field_name, val)
            updated_fields.append(field_name)

    if payload.complete_onboarding and profile.onboarding_completed_at is None:
        profile.onboarding_completed_at = datetime.now(UTC)
        updated_fields.append("onboarding_completed_at")

    await record_audit_event(
        db,
        actor_user_id=user.id,
        action=events.PROFILE_UPDATED,
        resource_type="student_profile",
        resource_id=str(profile.id),
        ip_hash=hash_ip(client_ip),
        metadata={"updated_fields": updated_fields},
    )
    await db.commit()
    await db.refresh(user)
    await db.refresh(profile)
    return ProfileBundleResponse(
        user=_build_user_summary(user, profile),
        profile=_build_profile_response(profile),
    )


async def erase_profile_dpdp(
    db: AsyncSession,
    *,
    user: User,
    confirm_delete: bool,
    password: str,
    client_ip: str | None,
) -> None:
    if not confirm_delete:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Explicit deletion confirmation is required.",
        )
    valid, _ = verify_password(password, user.password_hash)
    if not valid:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password confirmation failed.",
        )

    now = datetime.now(UTC)
    store = get_document_store()
    retained = await repository.list_retained_id_verifications_for_user(db, user.id)
    purged_files = 0
    for req in retained:
        if req.ephemeral_object_key and store.delete_if_exists(req.ephemeral_object_key):
            purged_files += 1
        req.ephemeral_object_key = None
        if req.status == "pending":
            req.status = "expired"
            req.decided_at = now

    # Irreversibly anonymize PII per DPDP Act 2023 Right to Erasure
    user.email = f"deleted+{user.id.hex}@erased.invalid"
    user.full_name = None
    user.institutional_email = None
    user.password_hash = f"ERASED${generate_opaque_token(24)}"
    user.is_active = False
    user.deleted_at = now
    user.verification_status = "expired"
    user.verification_expires_at = None
    user.failed_login_attempts = 0
    user.locked_until = None

    profile = await repository.get_student_profile_by_user_id(db, user.id)
    if profile is not None:
        profile.college_id = None
        profile.branch_id = None
        profile.degree_programme_id = None
        profile.academic_year_id = None
        profile.current_semester = None
        profile.graduation_year = None
        profile.semester_budget_inr = Decimal("0.00")
        profile.bio = None
        profile.interests = {}
        profile.ranking_preferences = {}
        profile.existing_equipment = []
        profile.onboarding_completed_at = None

    # Phase 4C-D / 4C-E DPDP erasure hook: purge all 5 user-owned personal pricing/planning tables
    # explicitly because `users` is anonymized in-place (PostgreSQL ON DELETE CASCADE will not fire).
    from sqlalchemy import delete as sa_delete

    from app.modules.budget.models import Budget, ShoppingList, StudentWatchlist
    from app.modules.notifications.models import Notification, PriceAlert

    wl_del = await db.execute(sa_delete(StudentWatchlist).where(StudentWatchlist.user_id == user.id))
    alert_del = await db.execute(sa_delete(PriceAlert).where(PriceAlert.user_id == user.id))
    notif_del = await db.execute(sa_delete(Notification).where(Notification.user_id == user.id))
    budget_del = await db.execute(sa_delete(Budget).where(Budget.user_id == user.id))
    slist_del = await db.execute(sa_delete(ShoppingList).where(ShoppingList.user_id == user.id))

    purged_watchlists = int(getattr(wl_del, "rowcount", 0) or 0)
    purged_price_alerts = int(getattr(alert_del, "rowcount", 0) or 0)
    purged_notifications = int(getattr(notif_del, "rowcount", 0) or 0)
    purged_budgets = int(getattr(budget_del, "rowcount", 0) or 0)
    purged_shopping_lists = int(getattr(slist_del, "rowcount", 0) or 0)

    await repository.revoke_all_user_sessions(db, user.id, now)
    await repository.invalidate_open_reset_tokens(db, user.id, now)
    await repository.invalidate_open_email_challenges(db, user.id, now)

    personal_purge_counts = {
        "purged_watchlists": purged_watchlists,
        "purged_price_alerts": purged_price_alerts,
        "purged_notifications": purged_notifications,
        "purged_budgets": purged_budgets,
        "purged_shopping_lists": purged_shopping_lists,
    }
    await record_audit_event(
        db,
        actor_user_id=None,
        action="dpdp.pricing_personal_purged",
        resource_type="user",
        resource_id=str(user.id),
        ip_hash=hash_ip(client_ip),
        metadata=personal_purge_counts,
    )
    await record_audit_event(
        db,
        actor_user_id=None,
        action=events.PROFILE_ERASED_DPDP,
        resource_type="user",
        resource_id=str(user.id),
        ip_hash=hash_ip(client_ip),
        metadata={
            "purged_ephemeral_documents": purged_files,
            **personal_purge_counts,
        },
    )
    await db.commit()


# --- Tier 1: Institutional Email OTP Verification ---


async def request_email_verification(
    db: AsyncSession,
    *,
    user: User,
    college_id: uuid.UUID,
    institutional_email: str,
    client_ip: str | None,
) -> None:
    college = await repository.get_college_by_id(db, college_id)
    if college is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected college was not found.",
        )
    if not college.email_domain:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Institutional email domain is not configured for this college. "
                "Use College ID upload verification instead."
            ),
        )

    email_norm = institutional_email.strip().lower()
    expected_domain = college.email_domain.strip().lower().lstrip("@")
    email_domain = email_norm.rsplit("@", 1)[-1]
    if email_domain != expected_domain and not email_domain.endswith(f".{expected_domain}"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Institutional email must belong to domain '{expected_domain}'.",
        )

    now = datetime.now(UTC)
    await repository.invalidate_open_email_challenges(db, user.id, now)
    otp = generate_otp_6()
    challenge = EmailVerificationChallenge(
        id=new_uuid7(),
        user_id=user.id,
        college_id=college.id,
        institutional_email=email_norm,
        otp_hash=sha256_hex(otp),
        attempts=0,
        max_attempts=5,
        expires_at=now + timedelta(minutes=settings.email_otp_expire_minutes),
    )
    db.add(challenge)
    await record_audit_event(
        db,
        actor_user_id=user.id,
        action=events.VERIFICATION_EMAIL_REQUESTED,
        resource_type="email_verification",
        resource_id=str(challenge.id),
        ip_hash=hash_ip(client_ip),
        metadata={"college_id": str(college.id), "email_domain": expected_domain},
    )
    await db.commit()

    provider = get_email_provider()
    await provider.send(
        EmailMessage(
            to=email_norm,
            subject="InsightEd — Student Email Verification Code",
            category="email_verification_otp",
            body_text=(
                f"Your InsightEd student verification code is: {otp}\n\n"
                f"This single-use code expires in {settings.email_otp_expire_minutes} minutes.\n"
                "Do not share this code with anyone."
            ),
        )
    )


async def confirm_email_verification(
    db: AsyncSession,
    *,
    user: User,
    otp: str,
    client_ip: str | None,
) -> VerificationStatusResponse:
    now = datetime.now(UTC)
    challenge = await repository.get_latest_open_email_challenge(db, user.id)
    if challenge is None or challenge.expires_at <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active verification challenge found or code expired.",
        )

    if challenge.attempts >= challenge.max_attempts:
        challenge.consumed_at = now
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Maximum OTP attempts exceeded. Please request a new code.",
        )

    submitted_hash = sha256_hex(otp.strip())
    if not secrets.compare_digest(challenge.otp_hash, submitted_hash):
        challenge.attempts += 1
        if challenge.attempts >= challenge.max_attempts:
            challenge.consumed_at = now
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Incorrect verification code.",
        )

    challenge.consumed_at = now
    user.verification_status = "email_verified"
    user.institutional_email = challenge.institutional_email
    user.verification_expires_at = now + timedelta(days=180)
    if user.role == "student":
        user.role = "verified_student"

    profile = await _ensure_profile(db, user.id)
    if profile.college_id is None:
        profile.college_id = challenge.college_id

    await record_audit_event(
        db,
        actor_user_id=user.id,
        action=events.VERIFICATION_EMAIL_CONFIRMED,
        resource_type="user",
        resource_id=str(user.id),
        ip_hash=hash_ip(client_ip),
        metadata={"college_id": str(challenge.college_id)},
    )
    await db.commit()
    return await get_verification_status(db, user)


# --- Tier 2: Ephemeral Encrypted College ID Upload & Admin Moderation ---


async def submit_id_verification(
    db: AsyncSession,
    *,
    user: User,
    college_id: uuid.UUID,
    id_number: str,
    file_bytes: bytes,
    declared_content_type: str | None,
    client_ip: str | None,
) -> VerificationRequestSummary:
    college = await repository.get_college_by_id(db, college_id)
    if college is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected college was not found.",
        )

    cleaned_id = id_number.strip()
    if len(cleaned_id) < 4 or len(cleaned_id) > 64:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Student ID reference number must be between 4 and 64 characters.",
        )

    media_type = validate_uploaded_id_bytes(file_bytes, declared_content_type)
    store = get_document_store()
    object_key = store.put_encrypted(file_bytes, media_type)

    now = datetime.now(UTC)
    req = IdVerificationRequest(
        id=new_uuid7(),
        user_id=user.id,
        college_id=college.id,
        ephemeral_object_key=object_key,
        id_hash=salted_hash(f"{college.id}:{cleaned_id}"),
        status="pending",
        expires_at=now + timedelta(days=7),  # Maximum fallback retention window
    )
    db.add(req)
    await record_audit_event(
        db,
        actor_user_id=user.id,
        action=events.VERIFICATION_ID_UPLOADED,
        resource_type="id_verification_request",
        resource_id=str(req.id),
        ip_hash=hash_ip(client_ip),
        metadata={
            "college_id": str(college.id),
            "media_type": media_type,
            "byte_size": len(file_bytes),
        },
    )
    await db.commit()
    await db.refresh(req)
    return _build_verification_summary(req)


async def get_verification_status(db: AsyncSession, user: User) -> VerificationStatusResponse:
    latest = await repository.get_latest_id_verification_for_user(db, user.id)
    return VerificationStatusResponse(
        verification_status=user.verification_status,
        institutional_email=user.institutional_email,
        verification_expires_at=user.verification_expires_at,
        latest_id_request=_build_verification_summary(latest) if latest else None,
    )


async def _resolve_admin_college_scope(db: AsyncSession, admin_user: User) -> uuid.UUID | None:
    if admin_user.role == "platform_admin":
        return None
    profile = await repository.get_student_profile_by_user_id(db, admin_user.id)
    if profile is None or profile.college_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="College admin account is not assigned to a college scope.",
        )
    return profile.college_id


def _assert_admin_can_access_request(
    scoped_college_id: uuid.UUID | None, req: IdVerificationRequest
) -> None:
    if scoped_college_id is not None and req.college_id != scoped_college_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You may only review verification requests for your assigned college.",
        )


async def list_admin_verifications(
    db: AsyncSession,
    *,
    admin_user: User,
    status_filter: str | None = "pending",
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[AdminVerificationQueueItem], int]:
    scoped_college_id = await _resolve_admin_college_scope(db, admin_user)
    rows, total = await repository.list_id_verifications_for_admin(
        db,
        status_filter=status_filter,
        scoped_college_id=scoped_college_id,
        page=page,
        page_size=page_size,
    )
    items = [
        AdminVerificationQueueItem(
            id=req.id,
            user_id=user.id,
            user_email=user.email,
            user_full_name=user.full_name,
            college_id=req.college_id,
            status=req.status,
            created_at=req.created_at,
            decided_at=req.decided_at,
            expires_at=req.expires_at,
            document_retained=req.ephemeral_object_key is not None,
        )
        for req, user in rows
    ]
    return items, total


async def read_admin_verification_document(
    db: AsyncSession,
    *,
    admin_user: User,
    request_id: uuid.UUID,
    client_ip: str | None,
) -> tuple[bytes, str]:
    scoped_college_id = await _resolve_admin_college_scope(db, admin_user)
    req = await repository.get_id_verification_by_id(db, request_id)
    if req is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Verification request not found.",
        )
    _assert_admin_can_access_request(scoped_college_id, req)

    if not req.ephemeral_object_key:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Verification document has already been purged per DPDP policy.",
        )

    store = get_document_store()
    try:
        data, media_type = store.get_decrypted(req.ephemeral_object_key)
    except FileNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Verification document has already been purged per DPDP policy.",
        ) from exc

    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.VERIFICATION_DOCUMENT_VIEWED,
        resource_type="id_verification_request",
        resource_id=str(req.id),
        ip_hash=hash_ip(client_ip),
        metadata={"college_id": str(req.college_id)},
    )
    await db.commit()
    return data, media_type


async def decide_id_verification(
    db: AsyncSession,
    *,
    admin_user: User,
    request_id: uuid.UUID,
    decision: str,
    reason: str | None,
    client_ip: str | None,
) -> VerificationRequestSummary:
    scoped_college_id = await _resolve_admin_college_scope(db, admin_user)
    req = await repository.get_id_verification_by_id(db, request_id)
    if req is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Verification request not found.",
        )
    _assert_admin_can_access_request(scoped_college_id, req)

    if req.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Verification request has already been decided ({req.status}).",
        )

    now = datetime.now(UTC)
    ip_hashed = hash_ip(client_ip)

    # Mandatory DPDP control: DELETE encrypted ID file immediately after decision
    purged = False
    if req.ephemeral_object_key:
        store = get_document_store()
        purged = store.delete_if_exists(req.ephemeral_object_key)
        req.ephemeral_object_key = None

    req.status = decision
    req.reviewed_by_id = admin_user.id
    req.decided_at = now

    student = await repository.get_user_by_id(db, req.user_id)
    if decision == "approved" and student is not None and student.deleted_at is None:
        student.verification_status = "id_verified"
        student.verification_expires_at = now + timedelta(days=365)
        if student.role == "student":
            student.role = "verified_student"
        profile = await _ensure_profile(db, student.id)
        if profile.college_id is None:
            profile.college_id = req.college_id

    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.VERIFICATION_DECIDED,
        resource_type="id_verification_request",
        resource_id=str(req.id),
        ip_hash=ip_hashed,
        metadata={
            "decision": decision,
            "reason": reason.strip()[:200] if reason else None,
            "document_purged_immediately": purged,
        },
    )
    if purged:
        await record_audit_event(
            db,
            actor_user_id=admin_user.id,
            action=events.VERIFICATION_ID_PURGED,
            resource_type="id_verification_request",
            resource_id=str(req.id),
            ip_hash=ip_hashed,
            metadata={"trigger": "immediate_post_decision"},
        )
    await db.commit()
    await db.refresh(req)
    return _build_verification_summary(req)


async def purge_expired_id_documents(db: AsyncSession) -> int:
    """7-day maximum retention safety-net sweep executed daily by Celery Beat."""
    now = datetime.now(UTC)
    rows = await repository.list_expired_retained_id_verifications(db, now)
    if not rows:
        return 0

    store = get_document_store()
    purged_count = 0
    for req in rows:
        if req.ephemeral_object_key:
            store.delete_if_exists(req.ephemeral_object_key)
            req.ephemeral_object_key = None
            purged_count += 1
        if req.status == "pending":
            req.status = "expired"
            req.decided_at = now
        await record_audit_event(
            db,
            actor_user_id=None,
            action=events.VERIFICATION_ID_PURGED,
            resource_type="id_verification_request",
            resource_id=str(req.id),
            metadata={"trigger": "daily_7d_fallback_sweep"},
        )
    await db.commit()
    return purged_count
