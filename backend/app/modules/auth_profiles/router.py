"""S1 Auth, Profile, Verification & Admin Moderation API routes (/api/v1)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, File, Form, Query, Request, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import enforce_rate_limit, rate_limit_ip
from app.core.security import (
    REFRESH_COOKIE_NAME,
    apply_no_store,
    clear_auth_cookies,
    extract_client_ip,
    get_current_user,
    require_roles,
    set_auth_cookies,
    verify_dual_csrf,
)
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.auth_profiles import service
from app.modules.auth_profiles.models import User
from app.modules.auth_profiles.schemas import (
    ChangePasswordRequest,
    EmailVerificationConfirmBody,
    EmailVerificationRequestBody,
    LoginRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    ProfileDeleteRequest,
    ProfileUpdateRequest,
    RegisterRequest,
    VerificationDecisionRequest,
)
from app.modules.auth_profiles.storage import MAX_ID_UPLOAD_BYTES

DESCRIPTOR = ModuleDescriptor(
    code="S1",
    name="Auth & Student Profiles",
    package="auth_profiles",
    target_phase=3,
    status="implemented",
    summary=(
        "Identity, Argon2id auth, rotating refresh cookies, "
        "DPDP erasure, email OTP & ephemeral ID verification."
    ),
)


def _envelope(data: Any, request: Request, extra_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "request_id": getattr(request.state, "request_id", None),
        "currency": "INR",
        "generated_at": datetime.now(UTC).isoformat(),
    }
    if extra_meta:
        meta.update(extra_meta)
    return {"data": data, "meta": meta}


# Keeps /api/v1/auth/status registered cleanly
router = build_module_router(DESCRIPTOR, prefix="/auth")


@router.post(
    "/register",
    status_code=status.HTTP_201_CREATED,
    summary="Register a new student account",
    dependencies=[Depends(rate_limit_ip("auth_register", limit=5, window_seconds=900))],
)
async def register(
    payload: RegisterRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    user_summary = await service.register_user(
        db,
        payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope({"user": user_summary.model_dump(mode="json")}, request)


@router.post(
    "/login",
    summary="Authenticate and issue short-lived access JWT + rotating refresh/CSRF cookies",
)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    ip = extract_client_ip(request) or "unknown"
    await enforce_rate_limit(
        scope="auth_login",
        identifier=f"{ip}:{str(payload.email).strip().lower()}",
        limit=10,
        window_seconds=900,
        response=response,
    )
    issued = await service.login_user(
        db,
        email=str(payload.email),
        password=payload.password,
        client_ip=ip,
        user_agent=request.headers.get("User-Agent"),
    )
    set_auth_cookies(response, issued.refresh_token, issued.csrf_token)
    return _envelope(
        {
            "access_token": issued.access_token,
            "csrf_token": issued.csrf_token,
            "token_type": "bearer",
            "expires_in": issued.expires_in,
            "user": issued.user.model_dump(mode="json"),
        },
        request,
    )


@router.get(
    "/csrf",
    summary="Return the current double-submit CSRF token for browser SPA reload sync",
)
async def get_csrf_token(request: Request, response: Response) -> dict[str, Any]:
    apply_no_store(response)
    from app.core.security import CSRF_COOKIE_NAME

    csrf_token = request.cookies.get(CSRF_COOKIE_NAME)
    return _envelope({"csrf_token": csrf_token}, request)


@router.post(
    "/refresh",
    summary="Rotate refresh token cookie (protected by dual CSRF + token-family reuse detection)",
    dependencies=[Depends(rate_limit_ip("auth_refresh", limit=20, window_seconds=300))],
)
async def refresh(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    verify_dual_csrf(request)
    try:
        issued = await service.refresh_session(
            db,
            refresh_cookie=request.cookies.get(REFRESH_COOKIE_NAME),
            client_ip=extract_client_ip(request),
            user_agent=request.headers.get("User-Agent"),
        )
    except Exception:
        clear_auth_cookies(response)
        raise

    set_auth_cookies(response, issued.refresh_token, issued.csrf_token)
    return _envelope(
        {
            "access_token": issued.access_token,
            "csrf_token": issued.csrf_token,
            "token_type": "bearer",
            "expires_in": issued.expires_in,
            "user": issued.user.model_dump(mode="json"),
        },
        request,
    )


@router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke current refresh session and clear auth cookies",
    dependencies=[Depends(rate_limit_ip("auth_logout", limit=20, window_seconds=300))],
)
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> Response:
    verify_dual_csrf(request)
    await service.logout_session(
        db,
        refresh_cookie=request.cookies.get(REFRESH_COOKIE_NAME),
        client_ip=extract_client_ip(request),
    )
    out = Response(status_code=status.HTTP_204_NO_CONTENT)
    apply_no_store(out)
    clear_auth_cookies(out)
    return out


@router.post(
    "/logout-all",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke all active refresh sessions for the authenticated user",
)
async def logout_all(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await enforce_rate_limit(
        scope="auth_logout_all",
        identifier=str(current_user.id),
        limit=10,
        window_seconds=300,
    )
    await service.logout_all_sessions(
        db,
        current_user=current_user,
        client_ip=extract_client_ip(request),
    )
    out = Response(status_code=status.HTTP_204_NO_CONTENT)
    apply_no_store(out)
    clear_auth_cookies(out)
    return out


@router.get("/me", summary="Return authenticated user identity summary")
async def get_me(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    bundle = await service.get_profile_bundle(db, current_user)
    return _envelope(bundle.user.model_dump(mode="json"), request)


@router.get("/sessions", summary="List active non-revoked refresh sessions")
async def list_sessions(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    sessions = await service.list_sessions(
        db,
        current_user=current_user,
        current_refresh_cookie=request.cookies.get(REFRESH_COOKIE_NAME),
    )
    return _envelope([s.model_dump(mode="json") for s in sessions], request)


@router.delete(
    "/sessions/{session_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Revoke a specific refresh session owned by the current user",
)
async def revoke_session(
    session_id: uuid.UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.revoke_user_session(
        db,
        current_user=current_user,
        session_id=session_id,
        client_ip=extract_client_ip(request),
    )
    out = Response(status_code=status.HTTP_204_NO_CONTENT)
    apply_no_store(out)
    return out


@router.post(
    "/password-reset/request",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request password reset instructions (anti-enumeration generic response)",
)
async def password_reset_request(
    payload: PasswordResetRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    ip = extract_client_ip(request) or "unknown"
    await enforce_rate_limit(
        scope="auth_pwd_reset_req",
        identifier=f"{ip}:{str(payload.email).strip().lower()}",
        limit=5,
        window_seconds=900,
        response=response,
    )
    message = await service.request_password_reset(
        db,
        email=str(payload.email),
        client_ip=ip,
    )
    return _envelope({"message": message}, request)


@router.post(
    "/password-reset/confirm",
    summary="Confirm single-use password reset token and revoke all active sessions",
    dependencies=[Depends(rate_limit_ip("auth_pwd_reset_confirm", limit=10, window_seconds=900))],
)
async def password_reset_confirm(
    payload: PasswordResetConfirmRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    await service.confirm_password_reset(
        db,
        token=payload.token,
        new_password=payload.new_password,
        client_ip=extract_client_ip(request),
    )
    clear_auth_cookies(response)
    return _envelope({"message": "Password has been reset successfully."}, request)


@router.post(
    "/change-password",
    summary="Change password and revoke all other active sessions",
)
async def change_password_endpoint(
    payload: ChangePasswordRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    await enforce_rate_limit(
        scope="auth_change_pwd",
        identifier=str(current_user.id),
        limit=5,
        window_seconds=900,
        response=response,
    )
    await service.change_password(
        db,
        current_user=current_user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        current_refresh_cookie=request.cookies.get(REFRESH_COOKIE_NAME),
        client_ip=extract_client_ip(request),
    )
    return _envelope({"message": "Password updated successfully."}, request)


# --- Profile & DPDP Erasure Router (/api/v1/profile) ---

profile_router = APIRouter(prefix="/profile", tags=["S1: profile"])


@profile_router.get("", summary="Fetch authenticated user and student profile bundle")
async def get_profile(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    bundle = await service.get_profile_bundle(db, current_user)
    return _envelope(bundle.model_dump(mode="json"), request)


@profile_router.patch("", summary="Update allowlisted profile fields (strict mass-assignment guard)")
async def patch_profile(
    payload: ProfileUpdateRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    bundle = await service.update_profile(
        db,
        user=current_user,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(bundle.model_dump(mode="json"), request)


@profile_router.delete("", summary="DPDP Right to Erasure: anonymize account and purge ID files")
async def delete_profile(
    payload: ProfileDeleteRequest,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    await service.erase_profile_dpdp(
        db,
        user=current_user,
        confirm_delete=payload.confirm_delete,
        password=payload.password,
        client_ip=extract_client_ip(request),
    )
    clear_auth_cookies(response)
    return _envelope(
        {"message": "Your account PII has been erased and active sessions were revoked."},
        request,
    )


# --- Student Verification Router (/api/v1/verification) ---

verification_router = APIRouter(prefix="/verification", tags=["S1: verification"])


@verification_router.post(
    "/email/request",
    status_code=status.HTTP_202_ACCEPTED,
    summary="Request 6-digit OTP sent to matching institutional email domain",
)
async def request_email_otp(
    payload: EmailVerificationRequestBody,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    await enforce_rate_limit(
        scope="verif_email_req",
        identifier=str(current_user.id),
        limit=3,
        window_seconds=3600,
        response=response,
    )
    await service.request_email_verification(
        db,
        user=current_user,
        college_id=payload.college_id,
        institutional_email=str(payload.institutional_email),
        client_ip=extract_client_ip(request),
    )
    return _envelope(
        {"message": "If the institutional email matches, a verification code has been sent."},
        request,
    )


@verification_router.post(
    "/email/confirm",
    summary="Confirm 6-digit institutional email OTP",
)
async def confirm_email_otp(
    payload: EmailVerificationConfirmBody,
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    await enforce_rate_limit(
        scope="verif_email_confirm",
        identifier=str(current_user.id),
        limit=10,
        window_seconds=900,
        response=response,
    )
    verif_status = await service.confirm_email_verification(
        db,
        user=current_user,
        otp=payload.otp,
        client_ip=extract_client_ip(request),
    )
    return _envelope(verif_status.model_dump(mode="json"), request)


@verification_router.post(
    "/id-upload",
    status_code=status.HTTP_201_CREATED,
    summary="Upload College ID document for AES-256-GCM encrypted ephemeral review",
)
async def upload_id_document(
    request: Request,
    response: Response,
    college_id: uuid.UUID = Form(...),
    id_number: str = Form(...),
    document: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    await enforce_rate_limit(
        scope="verif_id_upload",
        identifier=str(current_user.id),
        limit=3,
        window_seconds=86400,
        response=response,
    )
    # Read at most MAX + 1 bytes to prevent unbounded memory consumption
    raw = await document.read(MAX_ID_UPLOAD_BYTES + 1)
    summary = await service.submit_id_verification(
        db,
        user=current_user,
        college_id=college_id,
        id_number=id_number,
        file_bytes=raw,
        declared_content_type=document.content_type,
        client_ip=extract_client_ip(request),
    )
    return _envelope(summary.model_dump(mode="json"), request)


@verification_router.get("/status", summary="Get current student verification status")
async def get_verification_status(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    verif_status = await service.get_verification_status(db, current_user)
    return _envelope(verif_status.model_dump(mode="json"), request)


# --- Admin Verification Moderation Router (/api/v1/admin/verifications) ---

admin_verification_router = APIRouter(
    prefix="/admin/verifications",
    tags=["S1: admin_verifications"],
)


@admin_verification_router.get(
    "",
    summary="List ID verification queue (college_admin scoped to own college)",
)
async def list_verifications_queue(
    request: Request,
    response: Response,
    status_filter: str = Query(default="pending", alias="status"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    items, total = await service.list_admin_verifications(
        db,
        admin_user=admin_user,
        status_filter=status_filter,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return _envelope(
        [item.model_dump(mode="json") for item in items],
        request,
        extra_meta={
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
        },
    )


@admin_verification_router.get(
    "/{request_id}/document",
    summary="Decrypt and stream ephemeral ID document in memory (no-store, audited)",
)
async def stream_verification_document(
    request_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    data, media_type = await service.read_admin_verification_document(
        db,
        admin_user=admin_user,
        request_id=request_id,
        client_ip=extract_client_ip(request),
    )
    out = Response(content=data, media_type=media_type)
    apply_no_store(out)
    out.headers["X-Content-Type-Options"] = "nosniff"
    out.headers["Content-Disposition"] = "inline"
    return out


@admin_verification_router.post(
    "/{request_id}/decision",
    summary="Approve/reject verification request and immediately purge encrypted ID document",
)
async def decide_verification(
    request_id: uuid.UUID,
    payload: VerificationDecisionRequest,
    request: Request,
    response: Response,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    apply_no_store(response)
    summary = await service.decide_id_verification(
        db,
        admin_user=admin_user,
        request_id=request_id,
        decision=payload.decision,
        reason=payload.reason,
        client_ip=extract_client_ip(request),
    )
    return _envelope(summary.model_dump(mode="json"), request)
