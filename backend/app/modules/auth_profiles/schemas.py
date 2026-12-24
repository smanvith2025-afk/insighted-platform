"""S1 Auth & Profiles strict Pydantic v2 DTOs (extra='forbid' on all requests)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator


class StrictRequest(BaseModel):
    """Base request DTO rejecting unexpected/privileged mass-assignment fields with 422."""

    model_config = ConfigDict(extra="forbid")


class RegisterRequest(StrictRequest):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=2, max_length=160)
    dpdp_consent: bool

    @field_validator("full_name")
    @classmethod
    def strip_full_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must contain at least 2 non-whitespace characters.")
        return cleaned


class LoginRequest(StrictRequest):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class PasswordResetRequest(StrictRequest):
    email: EmailStr


class PasswordResetConfirmRequest(StrictRequest):
    token: str = Field(min_length=16, max_length=256)
    new_password: str = Field(min_length=10, max_length=128)


class ChangePasswordRequest(StrictRequest):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=10, max_length=128)


class ProfileUpdateRequest(StrictRequest):
    """Allowlisted profile update fields only — never accepts role/verification/email."""

    full_name: str | None = Field(default=None, min_length=2, max_length=160)
    college_id: uuid.UUID | None = None
    branch_id: uuid.UUID | None = None
    degree_programme_id: uuid.UUID | None = None
    academic_year_id: uuid.UUID | None = None
    current_semester: int | None = Field(default=None, ge=1, le=10)
    graduation_year: int | None = Field(default=None, ge=2020, le=2040)
    semester_budget_inr: Decimal | None = Field(default=None, ge=Decimal("0"))
    bio: str | None = Field(default=None, max_length=500)
    interests: dict[str, Any] | None = None
    ranking_preferences: dict[str, Any] | None = None
    existing_equipment: list[str] | None = None
    complete_onboarding: bool | None = None

    @field_validator("full_name")
    @classmethod
    def normalize_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must contain at least 2 non-whitespace characters.")
        return cleaned


class ProfileDeleteRequest(StrictRequest):
    confirm_delete: bool
    password: str = Field(min_length=1, max_length=128)


class EmailVerificationRequestBody(StrictRequest):
    college_id: uuid.UUID
    institutional_email: EmailStr


class EmailVerificationConfirmBody(StrictRequest):
    otp: str = Field(pattern=r"^\d{6}$")


class VerificationDecisionRequest(StrictRequest):
    decision: Literal["approved", "rejected"]
    reason: str | None = Field(default=None, max_length=500)


# --- Safe Response DTOs (never expose hashes, tokens, OTPs, or ephemeral keys) ---


class UserSummaryResponse(BaseModel):
    id: uuid.UUID
    email: str
    full_name: str | None
    role: str
    verification_status: str
    institutional_email: str | None
    verification_expires_at: datetime | None
    dpdp_consent_at: datetime | None
    onboarding_completed: bool
    created_at: datetime


class StudentProfileResponse(BaseModel):
    college_id: uuid.UUID | None
    branch_id: uuid.UUID | None
    degree_programme_id: uuid.UUID | None
    academic_year_id: uuid.UUID | None
    current_semester: int | None
    graduation_year: int | None
    semester_budget_inr: Decimal
    bio: str | None
    interests: dict[str, Any]
    ranking_preferences: dict[str, Any]
    existing_equipment: list[Any]
    onboarding_completed_at: datetime | None
    updated_at: datetime


class ProfileBundleResponse(BaseModel):
    user: UserSummaryResponse
    profile: StudentProfileResponse


class SessionItemResponse(BaseModel):
    id: uuid.UUID
    user_agent: str | None
    created_at: datetime
    expires_at: datetime
    is_current: bool


class VerificationRequestSummary(BaseModel):
    id: uuid.UUID
    college_id: uuid.UUID
    status: str
    created_at: datetime
    decided_at: datetime | None
    expires_at: datetime | None
    document_retained: bool


class VerificationStatusResponse(BaseModel):
    verification_status: str
    institutional_email: str | None
    verification_expires_at: datetime | None
    latest_id_request: VerificationRequestSummary | None


class AdminVerificationQueueItem(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    user_email: str
    user_full_name: str | None
    college_id: uuid.UUID
    status: str
    created_at: datetime
    decided_at: datetime | None
    expires_at: datetime | None
    document_retained: bool
