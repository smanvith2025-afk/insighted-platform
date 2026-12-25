"""Phase 8 Student Ecosystem schema: Marketplace, Rentals, Labs, Group Purchases (62 -> 66 tables).

Revision ID: 20261225_0008
Revises: 20261225_0007
Create Date: 2026-12-25 23:32:00

Additive migration extending the 6 existing S11 tables and creating 4 new tables:
- Table #63: `marketplace_saved_listings`
- Table #64: `marketplace_inquiries`
- Table #65: `marketplace_reports`
- Table #66: `rental_bookings` (with GiST non-overlap exclusion constraint)
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261225_0008"
down_revision: str | None = "20261225_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())
_TSTZRANGE = postgresql.TSTZRANGE()


def upgrade() -> None:
    # Ensure btree_gist exists (already enabled in 0001; safe idempotent guard)
    op.execute("CREATE EXTENSION IF NOT EXISTS btree_gist")

    # 1. Extend marketplace_listings
    op.add_column("marketplace_listings", sa.Column("model_number", sa.String(length=120), nullable=True))
    op.add_column("marketplace_listings", sa.Column("brand_name", sa.String(length=120), nullable=True))
    op.add_column("marketplace_listings", sa.Column("defects_notes", sa.Text(), nullable=True))
    op.add_column("marketplace_listings", sa.Column("purchase_date", sa.Date(), nullable=True))
    op.add_column(
        "marketplace_listings",
        sa.Column("warranty_status", sa.String(length=24), nullable=False, server_default="unknown"),
    )
    op.add_column(
        "marketplace_listings", sa.Column("warranty_evidence_note", sa.String(length=300), nullable=True)
    )
    op.add_column("marketplace_listings", sa.Column("coarse_location", sa.String(length=160), nullable=True))
    op.add_column(
        "marketplace_listings",
        sa.Column("image_keys", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.add_column(
        "marketplace_listings",
        sa.Column("moderation_status", sa.String(length=24), nullable=False, server_default="approved"),
    )
    op.add_column(
        "marketplace_listings",
        sa.Column("suspicion_flags", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.add_column("marketplace_listings", sa.Column("dedup_hash", sa.String(length=64), nullable=True))
    op.add_column(
        "marketplace_listings",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_check_constraint(
        "ck_listings_valid_warranty_status",
        "marketplace_listings",
        "warranty_status IN ('active','expired','none','unknown')",
    )
    op.create_check_constraint(
        "ck_listings_valid_moderation_status",
        "marketplace_listings",
        "moderation_status IN ('pending_review','approved','flagged','removed')",
    )
    op.create_check_constraint(
        "ck_listings_valid_status",
        "marketplace_listings",
        "status IN ('available','active','reserved','sold','deactivated','removed')",
    )
    op.create_index("ix_listings_dedup_hash", "marketplace_listings", ["dedup_hash"])
    op.create_index("ix_listings_moderation_status", "marketplace_listings", ["moderation_status"])
    op.create_index("ix_listings_variant_id", "marketplace_listings", ["variant_id"])

    # 2. Extend rentals
    op.add_column("rentals", sa.Column("hourly_rate_inr", sa.Numeric(12, 2), nullable=True))
    op.add_column("rentals", sa.Column("terms_text", sa.Text(), nullable=True))
    op.add_column(
        "rentals",
        sa.Column("cancellation_hours_notice", sa.SmallInteger(), nullable=False, server_default="24"),
    )
    op.add_column(
        "rentals",
        sa.Column("is_available", sa.Boolean(), nullable=False, server_default=sa.text("true")),
    )
    op.add_column(
        "rentals",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    # 3. Extend lab_assets
    op.add_column(
        "lab_assets",
        sa.Column("category", sa.String(length=80), nullable=False, server_default="instrument"),
    )
    op.add_column("lab_assets", sa.Column("manufacturer", sa.String(length=120), nullable=True))
    op.add_column("lab_assets", sa.Column("model_number", sa.String(length=120), nullable=True))
    op.add_column(
        "lab_assets",
        sa.Column("specifications_json", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.add_column(
        "lab_assets",
        sa.Column(
            "operating_condition",
            sa.String(length=24),
            nullable=False,
            server_default="operational",
        ),
    )
    op.add_column(
        "lab_assets",
        sa.Column("maintenance_status", sa.String(length=24), nullable=False, server_default="clear"),
    )
    op.add_column("lab_assets", sa.Column("usage_requirements", sa.Text(), nullable=True))
    op.add_column(
        "lab_assets",
        sa.Column(
            "safety_prerequisites",
            _JSONB,
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column("lab_assets", sa.Column("booking_restrictions", sa.Text(), nullable=True))
    op.add_column("lab_assets", sa.Column("variant_id", _UUID, nullable=True))
    op.add_column(
        "lab_assets",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_foreign_key(
        "fk_lab_assets_variant_id_product_variants",
        "lab_assets",
        "product_variants",
        ["variant_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_lab_assets_valid_operating_condition",
        "lab_assets",
        "operating_condition IN ('operational','limited','maintenance','out_of_service')",
    )
    op.create_check_constraint(
        "ck_lab_assets_valid_maintenance_status",
        "lab_assets",
        "maintenance_status IN ('clear','scheduled','in_maintenance')",
    )

    # 4. Extend equipment_bookings
    op.add_column("equipment_bookings", sa.Column("purpose", sa.Text(), nullable=True))
    op.add_column(
        "equipment_bookings",
        sa.Column(
            "safety_acknowledged",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "equipment_bookings",
        sa.Column("safety_acknowledged_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column("equipment_bookings", sa.Column("staff_notes", sa.Text(), nullable=True))
    op.add_column(
        "equipment_bookings",
        sa.Column(
            "is_maintenance_block",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )
    op.add_column(
        "equipment_bookings",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )

    # 5. Extend group_buys (nullable variant_id for BOM-based multi-item groups)
    op.alter_column("group_buys", "variant_id", existing_type=_UUID, nullable=True)
    op.add_column("group_buys", sa.Column("creator_user_id", _UUID, nullable=True))
    op.add_column(
        "group_buys",
        sa.Column(
            "title",
            sa.String(length=220),
            nullable=False,
            server_default="Student Group Purchase",
        ),
    )
    op.add_column("group_buys", sa.Column("description", sa.Text(), nullable=True))
    op.add_column(
        "group_buys",
        sa.Column("bom_items_json", _JSONB, nullable=False, server_default=sa.text("'[]'::jsonb")),
    )
    op.add_column("group_buys", sa.Column("estimated_unit_price_inr", sa.Numeric(12, 2), nullable=True))
    op.add_column("group_buys", sa.Column("confirmed_quote_price_inr", sa.Numeric(12, 2), nullable=True))
    op.add_column("group_buys", sa.Column("quote_seller_name", sa.String(length=180), nullable=True))
    op.add_column("group_buys", sa.Column("quote_provenance_note", sa.Text(), nullable=True))
    op.add_column("group_buys", sa.Column("max_contribution_inr", sa.Numeric(12, 2), nullable=True))
    op.add_column("group_buys", sa.Column("invite_code", sa.String(length=32), nullable=True))
    op.add_column(
        "group_buys",
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_foreign_key(
        "fk_group_buys_creator_user_id_users",
        "group_buys",
        "users",
        ["creator_user_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_unique_constraint("uq_group_buys_invite_code", "group_buys", ["invite_code"])
    op.create_check_constraint(
        "ck_group_buys_valid_status",
        "group_buys",
        "status IN ('recruiting','open','target_reached','quote_requested',"
        "'quote_received','cancelled','completed')",
    )

    # 6. Extend group_buy_pledges
    op.add_column(
        "group_buy_pledges",
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("group_buy_pledges", sa.Column("max_budget_inr", sa.Numeric(12, 2), nullable=True))
    op.add_column(
        "group_buy_pledges",
        sa.Column("status", sa.String(length=24), nullable=False, server_default="active"),
    )
    op.create_check_constraint("ck_group_buy_pledges_positive_qty", "group_buy_pledges", "quantity >= 1")
    op.create_check_constraint(
        "ck_group_buy_pledges_valid_status",
        "group_buy_pledges",
        "status IN ('active','withdrawn')",
    )

    # 7. New Table #63: marketplace_saved_listings
    op.create_table(
        "marketplace_saved_listings",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "user_id",
            _UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "listing_id",
            _UUID,
            sa.ForeignKey("marketplace_listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.UniqueConstraint("user_id", "listing_id", name="uq_saved_listing_user_item"),
    )
    op.create_index("ix_saved_listings_user", "marketplace_saved_listings", ["user_id"])

    # 8. New Table #64: marketplace_inquiries
    op.create_table(
        "marketplace_inquiries",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "listing_id",
            _UUID,
            sa.ForeignKey("marketplace_listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "sender_user_id",
            _UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "recipient_user_id",
            _UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "status IN ('open','replied','closed')",
            name="ck_inquiries_valid_status",
        ),
    )
    op.create_index("ix_inquiries_listing", "marketplace_inquiries", ["listing_id", "created_at"])
    op.create_index("ix_inquiries_recipient", "marketplace_inquiries", ["recipient_user_id"])
    op.create_index("ix_inquiries_sender", "marketplace_inquiries", ["sender_user_id"])

    # 9. New Table #65: marketplace_reports
    op.create_table(
        "marketplace_reports",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "listing_id",
            _UUID,
            sa.ForeignKey("marketplace_listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "reporter_user_id",
            _UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("reason_code", sa.String(length=48), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="open"),
        sa.Column(
            "resolved_by_user_id",
            _UUID,
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "reason_code IN ('prohibited_item','fraud_or_scam','counterfeit','misrepresented_condition',"
            "'duplicate_spam','harassment','other')",
            name="ck_reports_valid_reason",
        ),
        sa.CheckConstraint(
            "status IN ('open','reviewed_action_taken','dismissed')",
            name="ck_reports_valid_status",
        ),
    )
    op.create_index("ix_reports_status_created", "marketplace_reports", ["status", "created_at"])
    op.create_index("ix_reports_listing", "marketplace_reports", ["listing_id"])

    # 10. New Table #66: rental_bookings (GiST exclusion constraint prevents overlapping active bookings)
    op.create_table(
        "rental_bookings",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column(
            "rental_id",
            _UUID,
            sa.ForeignKey("rentals.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "listing_id",
            _UUID,
            sa.ForeignKey("marketplace_listings.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "renter_user_id",
            _UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "owner_user_id",
            _UUID,
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("slot_range", _TSTZRANGE, nullable=False),
        sa.Column("rate_basis", sa.String(length=16), nullable=False),
        sa.Column("quoted_total_inr", sa.Numeric(12, 2), nullable=False),
        sa.Column("deposit_inr", sa.Numeric(12, 2), nullable=False, server_default="0.00"),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="requested"),
        sa.Column("pickup_condition_note", sa.Text(), nullable=True),
        sa.Column("return_condition_note", sa.Text(), nullable=True),
        sa.Column("dispute_reason", sa.Text(), nullable=True),
        sa.Column("cancelled_reason", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "rate_basis IN ('hourly','daily','weekly','semester')",
            name="ck_rental_bookings_valid_rate_basis",
        ),
        sa.CheckConstraint(
            "status IN ('requested','approved','rejected','active','return_requested',"
            "'returned','cancelled','disputed')",
            name="ck_rental_bookings_valid_status",
        ),
        sa.CheckConstraint(
            "quoted_total_inr >= 0 AND deposit_inr >= 0",
            name="ck_rental_bookings_non_negative_amounts",
        ),
    )
    op.execute(
        """
        ALTER TABLE rental_bookings
        ADD CONSTRAINT ex_rental_bookings_no_overlap
        EXCLUDE USING gist (rental_id WITH =, slot_range WITH &&)
        WHERE (status IN ('requested','approved','active','return_requested'))
        """
    )
    op.create_index("ix_rental_bookings_renter", "rental_bookings", ["renter_user_id", "status"])
    op.create_index("ix_rental_bookings_owner", "rental_bookings", ["owner_user_id", "status"])


def downgrade() -> None:
    op.drop_table("rental_bookings")
    op.drop_table("marketplace_reports")
    op.drop_table("marketplace_inquiries")
    op.drop_table("marketplace_saved_listings")

    op.drop_constraint("ck_group_buy_pledges_valid_status", "group_buy_pledges", type_="check")
    op.drop_constraint("ck_group_buy_pledges_positive_qty", "group_buy_pledges", type_="check")
    op.drop_column("group_buy_pledges", "status")
    op.drop_column("group_buy_pledges", "max_budget_inr")
    op.drop_column("group_buy_pledges", "quantity")

    op.drop_constraint("ck_group_buys_valid_status", "group_buys", type_="check")
    op.drop_constraint("uq_group_buys_invite_code", "group_buys", type_="unique")
    op.drop_constraint("fk_group_buys_creator_user_id_users", "group_buys", type_="foreignkey")
    for col in (
        "updated_at",
        "invite_code",
        "max_contribution_inr",
        "quote_provenance_note",
        "quote_seller_name",
        "confirmed_quote_price_inr",
        "estimated_unit_price_inr",
        "bom_items_json",
        "description",
        "title",
        "creator_user_id",
    ):
        op.drop_column("group_buys", col)
    # Restore non-nullability only if safe
    op.alter_column("group_buys", "variant_id", existing_type=_UUID, nullable=False)

    for col in (
        "updated_at",
        "is_maintenance_block",
        "staff_notes",
        "safety_acknowledged_at",
        "safety_acknowledged",
        "purpose",
    ):
        op.drop_column("equipment_bookings", col)

    op.drop_constraint("ck_lab_assets_valid_maintenance_status", "lab_assets", type_="check")
    op.drop_constraint("ck_lab_assets_valid_operating_condition", "lab_assets", type_="check")
    op.drop_constraint("fk_lab_assets_variant_id_product_variants", "lab_assets", type_="foreignkey")
    for col in (
        "updated_at",
        "variant_id",
        "booking_restrictions",
        "safety_prerequisites",
        "usage_requirements",
        "maintenance_status",
        "operating_condition",
        "specifications_json",
        "model_number",
        "manufacturer",
        "category",
    ):
        op.drop_column("lab_assets", col)

    for col in ("updated_at", "is_available", "cancellation_hours_notice", "terms_text", "hourly_rate_inr"):
        op.drop_column("rentals", col)

    op.drop_index("ix_listings_variant_id", table_name="marketplace_listings")
    op.drop_index("ix_listings_moderation_status", table_name="marketplace_listings")
    op.drop_index("ix_listings_dedup_hash", table_name="marketplace_listings")
    op.drop_constraint("ck_listings_valid_status", "marketplace_listings", type_="check")
    op.drop_constraint("ck_listings_valid_moderation_status", "marketplace_listings", type_="check")
    op.drop_constraint("ck_listings_valid_warranty_status", "marketplace_listings", type_="check")
    for col in (
        "updated_at",
        "dedup_hash",
        "suspicion_flags",
        "moderation_status",
        "image_keys",
        "coarse_location",
        "warranty_evidence_note",
        "warranty_status",
        "purchase_date",
        "defects_notes",
        "brand_name",
        "model_number",
    ):
        op.drop_column("marketplace_listings", col)
