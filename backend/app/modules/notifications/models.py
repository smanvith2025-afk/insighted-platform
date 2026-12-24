"""S12 Notifications & Reminders ORM models (#42 price_alerts, #43 notifications, #44 maintenance_schedules)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.ids import new_uuid7


class PriceAlert(Base):
    __tablename__ = "price_alerts"
    __table_args__ = (
        CheckConstraint("baseline_price_inr IS NULL OR baseline_price_inr > 0", name="pos_baseline"),
        CheckConstraint("item_condition IN ('new','refurbished','used')", name="valid_item_condition"),
        CheckConstraint("trigger_count >= 0", name="non_neg_trigger_count"),
        CheckConstraint(
            "last_triggered_price_inr IS NULL OR last_triggered_price_inr >= 0",
            name="non_neg_last_price",
        ),
        CheckConstraint(
            "target_price_inr IS NOT NULL OR drop_pct_threshold IS NOT NULL",
            name="has_threshold",
        ),
        CheckConstraint("cooldown_hours BETWEEN 6 AND 168", name="valid_cooldown"),
        CheckConstraint(
            "drop_pct_threshold IS NULL OR (drop_pct_threshold >= 1 AND drop_pct_threshold <= 90)",
            name="valid_drop_pct",
        ),
        Index("ix_price_alerts_variant_active", "variant_id", "is_active"),
        Index("ix_price_alerts_user_active", "user_id", "is_active"),
        Index(
            "ix_price_alerts_eval_due",
            "is_active",
            "last_triggered_at",
            postgresql_where=text("is_active = true"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    target_price_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    drop_pct_threshold: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    baseline_price_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    item_condition: Mapped[str] = mapped_column(String(24), nullable=False, server_default="new")
    cooldown_hours: Mapped[int] = mapped_column(Integer, nullable=False, server_default="24")
    channel_in_app: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    channel_email: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    trigger_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    last_triggered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_triggered_price_inr: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    last_triggered_offer_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("offers.id", ondelete="SET NULL")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Notification(Base):
    __tablename__ = "notifications"
    __table_args__ = (
        Index("ix_notifications_user_read_created", "user_id", "read_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    notif_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(220), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, server_default="{}")
    channel: Mapped[str] = mapped_column(String(32), nullable=False, server_default="in_app")
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class MaintenanceSchedule(Base):
    __tablename__ = "maintenance_schedules"
    __table_args__ = (Index("ix_maintenance_muted_due", "is_muted", "next_due_at"),)

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    variant_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("product_variants.id", ondelete="CASCADE"),
        nullable=False,
    )
    task_title: Mapped[str] = mapped_column(String(200), nullable=False)
    interval_days: Mapped[int] = mapped_column(Integer, nullable=False)
    next_due_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_muted: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    last_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
