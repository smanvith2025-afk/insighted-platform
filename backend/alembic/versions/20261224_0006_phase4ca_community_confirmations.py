"""Phase 4C-A remediation schema: offer_confirmations & normalized seller uniqueness (57 -> 58 tables).

Revision ID: 20261224_0006
Revises: 20261224_0005
Create Date: 2026-12-25 12:46:00

Why this additive migration is required:
- Audit finding C-01: enforces one community confirmation per (offer_id, user_id)
  at the database layer via `offer_confirmations` + `uq_offer_confirmations_offer_user`.
- Audit finding C-04: prevents duplicate sellers under concurrent community reports
  via functional unique index `uq_sellers_norm_name_domain`.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261224_0006"
down_revision: str | None = "20261224_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)


def upgrade() -> None:
    # ------------------------------------------------------------------
    # 1. New Table #58: offer_confirmations (C-01 DB-enforced dedup)
    # ------------------------------------------------------------------
    op.create_table(
        "offer_confirmations",
        sa.Column("id", _UUID, primary_key=True, nullable=False),
        sa.Column(
            "offer_id",
            _UUID,
            sa.ForeignKey("offers.id", name="fk_offer_confirmations_offer_id_offers", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            _UUID,
            sa.ForeignKey("users.id", name="fk_offer_confirmations_user_id_users", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "provenance_id",
            _UUID,
            sa.ForeignKey(
                "source_provenance.id",
                name="fk_offer_confirmations_provenance_id_source_provenance",
                ondelete="RESTRICT",
            ),
            nullable=False,
        ),
        sa.Column("reported_price_inr", sa.Numeric(12, 2), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint("offer_id", "user_id", name="uq_offer_confirmations_offer_user"),
        sa.CheckConstraint("reported_price_inr > 0", name="ck_offer_confirmations_pos_price"),
    )
    op.create_index("ix_offer_confirmations_user", "offer_confirmations", ["user_id"])

    # ------------------------------------------------------------------
    # 2. Functional unique index on sellers (C-04 concurrent safety)
    # ------------------------------------------------------------------
    op.execute(
        "CREATE UNIQUE INDEX uq_sellers_norm_name_domain "
        "ON sellers (lower(name), coalesce(lower(domain), ''))"
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_sellers_norm_name_domain")
    op.drop_index("ix_offer_confirmations_user", table_name="offer_confirmations")
    op.drop_table("offer_confirmations")
