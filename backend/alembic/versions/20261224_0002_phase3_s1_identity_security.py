"""Phase 3 S1 Identity & Security additive schema (46 -> 49 tables).

Revision ID: 20261224_0002
Revises: 20261224_0001
Create Date: 2026-12-24 16:15:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261224_0002"
down_revision: str | None = "20261224_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    # Additive columns on existing table #1: users
    op.add_column("users", sa.Column("full_name", sa.String(160), nullable=True))
    op.add_column(
        "users",
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "users",
        sa.Column(
            "failed_login_attempts",
            sa.SmallInteger(),
            nullable=False,
            server_default=sa.text("0"),
        ),
    )
    op.add_column("users", sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True))
    op.add_column("users", sa.Column("institutional_email", sa.String(320), nullable=True))
    op.add_column(
        "users", sa.Column("verification_expires_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_check_constraint(
        "ck_users_non_negative_failed_logins",
        "users",
        "failed_login_attempts >= 0",
    )

    # Additive columns on existing table #2: student_profiles
    op.add_column("student_profiles", sa.Column("graduation_year", sa.SmallInteger(), nullable=True))
    op.add_column("student_profiles", sa.Column("bio", sa.String(500), nullable=True))
    op.add_column(
        "student_profiles",
        sa.Column("onboarding_completed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_student_profiles_valid_graduation_year",
        "student_profiles",
        "graduation_year IS NULL OR graduation_year BETWEEN 2020 AND 2040",
    )

    # New Table #47: auth_refresh_tokens
    op.create_table(
        "auth_refresh_tokens",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "user_id",
            _UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("family_id", _UUID, nullable=False),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("user_agent", sa.String(255), nullable=True),
        sa.Column("ip_hash", sa.String(128), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "replaced_by_token_id",
            _UUID,
            sa.ForeignKey("auth_refresh_tokens.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_auth_refresh_tokens_user_revoked",
        "auth_refresh_tokens",
        ["user_id", "revoked_at"],
    )
    op.create_index("ix_auth_refresh_tokens_family_id", "auth_refresh_tokens", ["family_id"])
    op.create_index("ix_auth_refresh_tokens_expires_at", "auth_refresh_tokens", ["expires_at"])

    # New Table #48: password_reset_tokens
    op.create_table(
        "password_reset_tokens",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "user_id",
            _UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("token_hash", sa.String(64), nullable=False, unique=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("ip_hash", sa.String(128), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index(
        "ix_password_reset_tokens_user_used",
        "password_reset_tokens",
        ["user_id", "used_at"],
    )
    op.create_index("ix_password_reset_tokens_expires_at", "password_reset_tokens", ["expires_at"])

    # New Table #49: email_verification_challenges
    op.create_table(
        "email_verification_challenges",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "user_id",
            _UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "college_id",
            _UUID,
            sa.ForeignKey("colleges.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("institutional_email", sa.String(320), nullable=False),
        sa.Column("otp_hash", sa.String(64), nullable=False),
        sa.Column("attempts", sa.SmallInteger(), nullable=False, server_default=sa.text("0")),
        sa.Column("max_attempts", sa.SmallInteger(), nullable=False, server_default=sa.text("5")),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "attempts BETWEEN 0 AND max_attempts",
            name="ck_email_verification_challenges_valid_attempts",
        ),
    )
    op.create_index(
        "ix_email_verif_challenges_user_consumed",
        "email_verification_challenges",
        ["user_id", "consumed_at"],
    )
    op.create_index(
        "ix_email_verif_challenges_expires_at",
        "email_verification_challenges",
        ["expires_at"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_email_verif_challenges_expires_at", table_name="email_verification_challenges"
    )
    op.drop_index(
        "ix_email_verif_challenges_user_consumed", table_name="email_verification_challenges"
    )
    op.drop_table("email_verification_challenges")

    op.drop_index("ix_password_reset_tokens_expires_at", table_name="password_reset_tokens")
    op.drop_index("ix_password_reset_tokens_user_used", table_name="password_reset_tokens")
    op.drop_table("password_reset_tokens")

    op.drop_index("ix_auth_refresh_tokens_expires_at", table_name="auth_refresh_tokens")
    op.drop_index("ix_auth_refresh_tokens_family_id", table_name="auth_refresh_tokens")
    op.drop_index("ix_auth_refresh_tokens_user_revoked", table_name="auth_refresh_tokens")
    op.drop_table("auth_refresh_tokens")

    op.drop_constraint(
        "ck_student_profiles_valid_graduation_year", "student_profiles", type_="check"
    )
    op.drop_column("student_profiles", "onboarding_completed_at")
    op.drop_column("student_profiles", "bio")
    op.drop_column("student_profiles", "graduation_year")

    op.drop_constraint("ck_users_non_negative_failed_logins", "users", type_="check")
    op.drop_column("users", "verification_expires_at")
    op.drop_column("users", "institutional_email")
    op.drop_column("users", "locked_until")
    op.drop_column("users", "failed_login_attempts")
    op.drop_column("users", "is_active")
    op.drop_column("users", "full_name")
