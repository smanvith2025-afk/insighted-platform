"""S12 Pydantic v2 schemas for Price Alerts and Notification Inbox (Phase 4C-E)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ItemConditionLiteral = Literal["new", "refurbished", "used"]


class PriceAlertCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_id: uuid.UUID
    item_condition: ItemConditionLiteral = "new"
    target_price_inr: Decimal | None = None
    drop_pct_threshold: Decimal | None = None
    cooldown_hours: int = Field(default=24, ge=6, le=168)
    channel_in_app: bool = True
    channel_email: bool = False
    is_active: bool = True


class PriceAlertUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_price_inr: Decimal | None = None
    drop_pct_threshold: Decimal | None = None
    cooldown_hours: int | None = Field(default=None, ge=6, le=168)
    channel_in_app: bool | None = None
    channel_email: bool | None = None
    is_active: bool | None = None


class PriceAlertDTO(BaseModel):
    id: uuid.UUID
    variant_id: uuid.UUID
    product_id: uuid.UUID
    product_title: str
    variant_label: str
    item_condition: ItemConditionLiteral
    target_price_inr: Decimal | None = None
    drop_pct_threshold: Decimal | None = None
    baseline_price_inr: Decimal | None = None
    cooldown_hours: int
    channel_in_app: bool
    channel_email: bool
    trigger_count: int
    last_triggered_at: datetime | None = None
    last_triggered_price_inr: Decimal | None = None
    last_triggered_offer_id: uuid.UUID | None = None
    is_active: bool
    created_at: datetime
    updated_at: datetime


class NotificationDTO(BaseModel):
    id: uuid.UUID
    notif_type: str
    title: str
    body: str
    payload: dict[str, Any] = Field(default_factory=dict)
    channel: str
    read_at: datetime | None = None
    created_at: datetime


class NotificationInboxDTO(BaseModel):
    items: list[NotificationDTO]
    unread_count: int


class ReadAllNotificationsResponseDTO(BaseModel):
    marked_read: int
