"""S12 API routes: Price Alerts and Notification Inbox (Phase 4C-E)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Path, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.core.security import extract_client_ip, get_current_user
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.auth_profiles.models import User
from app.modules.notifications import service
from app.modules.notifications.schemas import (
    PriceAlertCreateRequest,
    PriceAlertUpdateRequest,
)

DESCRIPTOR = ModuleDescriptor(
    code="S12",
    name="Notifications & Reminders",
    package="notifications",
    target_phase=4,
    status="checkpoint_4c_e",
    summary=(
        "Owner-scoped price alerts, notification inbox, 30-minute SKIP LOCKED "
        "alert evaluator, and opt-in email notifications."
    ),
)

router = build_module_router(DESCRIPTOR, prefix="/notifications")


def _envelope(data: Any, request: Request, extra_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "request_id": getattr(request.state, "request_id", None),
        "currency": "INR",
        "generated_at": datetime.now(UTC).isoformat(),
    }
    if extra_meta:
        meta.update(extra_meta)
    return {"data": data, "meta": meta}


def _page_meta(page: int, page_size: int, total: int) -> dict[str, int]:
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": max(1, math.ceil(total / page_size)) if total > 0 else 1,
    }


@router.get(
    "",
    summary="List the authenticated student's notification inbox and unread count",
)
async def list_notifications(
    request: Request,
    unread_only: bool = Query(default=False),
    notif_type: str | None = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    inbox, total = await service.list_notifications(
        db,
        current_user=current_user,
        unread_only=unread_only,
        notif_type=notif_type,
        page=page,
        page_size=page_size,
    )
    return _envelope(inbox.model_dump(mode="json"), request, _page_meta(page, page_size, total))


@router.post(
    "/{notification_id}/read",
    summary="Mark a single student-owned notification as read (IDOR -> 404)",
    dependencies=[Depends(rate_limit_ip("notification_write_ip", 60, 60, fail_closed_on_outage=True))],
)
async def mark_notification_read(
    request: Request,
    notification_id: uuid.UUID = Path(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    notif = await service.mark_notification_read(
        db,
        current_user=current_user,
        notification_id=notification_id,
    )
    return _envelope(notif.model_dump(mode="json"), request)


@router.post(
    "/read-all",
    summary="Mark all unread notifications owned by the authenticated student as read",
    dependencies=[Depends(rate_limit_ip("notification_write_ip", 60, 60, fail_closed_on_outage=True))],
)
async def mark_all_notifications_read(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await service.mark_all_notifications_read(db, current_user=current_user)
    return _envelope(result.model_dump(mode="json"), request)


price_alerts_router = APIRouter(
    prefix="/price-alerts",
    tags=["S12: price_alerts"],
)


@price_alerts_router.get(
    "",
    summary="List price alerts owned by the authenticated student (paginated and filterable)",
)
async def list_price_alerts(
    request: Request,
    is_active: bool | None = Query(default=None),
    variant_id: uuid.UUID | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.list_price_alerts(
        db,
        current_user=current_user,
        is_active=is_active,
        variant_id=variant_id,
        page=page,
        page_size=page_size,
    )
    return _envelope(
        [i.model_dump(mode="json") for i in items],
        request,
        _page_meta(page, page_size, total),
    )


@price_alerts_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Create a new price alert for an exact active product variant (cap 25 active)",
    dependencies=[Depends(rate_limit_ip("price_alert_write_ip", 60, 60, fail_closed_on_outage=True))],
)
async def create_price_alert(
    payload: PriceAlertCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    alert = await service.create_price_alert(
        db,
        current_user=current_user,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(alert.model_dump(mode="json"), request)


@price_alerts_router.patch(
    "/{alert_id}",
    summary="Update a student-owned price alert (IDOR -> 404)",
    dependencies=[Depends(rate_limit_ip("price_alert_write_ip", 60, 60, fail_closed_on_outage=True))],
)
async def update_price_alert(
    payload: PriceAlertUpdateRequest,
    request: Request,
    alert_id: uuid.UUID = Path(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    alert = await service.update_price_alert(
        db,
        current_user=current_user,
        alert_id=alert_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(alert.model_dump(mode="json"), request)


@price_alerts_router.delete(
    "/{alert_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete a student-owned price alert (IDOR -> 404)",
    dependencies=[Depends(rate_limit_ip("price_alert_write_ip", 60, 60, fail_closed_on_outage=True))],
)
async def delete_price_alert(
    request: Request,
    alert_id: uuid.UUID = Path(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    await service.delete_price_alert(
        db,
        current_user=current_user,
        alert_id=alert_id,
        client_ip=extract_client_ip(request),
    )
