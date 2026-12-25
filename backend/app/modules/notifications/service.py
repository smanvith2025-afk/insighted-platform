"""S12 domain service: Price Alerts CRUD, Notification Inbox, and 30m Alert Evaluator (Phase 4C-E)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation, Overflow
from typing import Any, Literal, cast

import structlog
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.core.email import EmailMessage, get_email_provider
from app.core.ids import new_uuid7
from app.core.rate_limit import enforce_rate_limit
from app.core.security import hash_ip
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import Product, ProductVariant
from app.modules.notifications import repository as repo
from app.modules.notifications.models import Notification, PriceAlert
from app.modules.notifications.price_alerts import (
    MAX_ACTIVE_ALERTS_PER_USER,
    MAX_TOTAL_ALERTS_PER_USER,
    evaluate_alert_against_offers,
    select_alert_eligible_offer,
    validate_drop_pct_threshold,
)
from app.modules.notifications.schemas import (
    ItemConditionLiteral,
    NotificationDTO,
    NotificationInboxDTO,
    PriceAlertCreateRequest,
    PriceAlertDTO,
    PriceAlertUpdateRequest,
    ReadAllNotificationsResponseDTO,
)
from app.modules.pricing import repository as pricing_repo
from app.modules.pricing.fx import MAX_INR_AMOUNT, ensure_finite_decimal, quantize_inr

logger = structlog.get_logger(__name__)


def _ensure_utc(dt: datetime | None) -> datetime:
    if dt is None:
        return datetime.now(UTC)
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _validate_target_price(raw: Decimal | None) -> Decimal | None:
    if raw is None:
        return None
    try:
        checked = ensure_finite_decimal(
            raw, "target_price_inr", allow_zero=False, max_value=MAX_INR_AMOUNT
        )
        return quantize_inr(checked, allow_zero=False)
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid target_price_inr: {exc}",
        ) from exc


def _validate_drop_pct(raw: Decimal | None) -> Decimal | None:
    if raw is None:
        return None
    try:
        return validate_drop_pct_threshold(raw)
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid drop_pct_threshold: {exc}",
        ) from exc


def _alert_to_dto(
    alert: PriceAlert,
    variant: ProductVariant,
    product: Product,
) -> PriceAlertDTO:
    cond = cast(ItemConditionLiteral, alert.item_condition)
    return PriceAlertDTO(
        id=alert.id,
        variant_id=variant.id,
        product_id=product.id,
        product_title=product.title,
        variant_label=variant.variant_label,
        item_condition=cond,
        target_price_inr=(
            quantize_inr(alert.target_price_inr, allow_zero=False)
            if alert.target_price_inr is not None
            else None
        ),
        drop_pct_threshold=alert.drop_pct_threshold,
        baseline_price_inr=(
            quantize_inr(alert.baseline_price_inr, allow_zero=False)
            if alert.baseline_price_inr is not None
            else None
        ),
        cooldown_hours=int(alert.cooldown_hours),
        channel_in_app=bool(alert.channel_in_app),
        channel_email=bool(alert.channel_email),
        trigger_count=int(alert.trigger_count),
        last_triggered_at=alert.last_triggered_at,
        last_triggered_price_inr=(
            quantize_inr(alert.last_triggered_price_inr)
            if alert.last_triggered_price_inr is not None
            else None
        ),
        last_triggered_offer_id=alert.last_triggered_offer_id,
        is_active=bool(alert.is_active),
        created_at=alert.created_at,
        updated_at=alert.updated_at,
    )


def _notif_to_dto(notif: Notification) -> NotificationDTO:
    return NotificationDTO(
        id=notif.id,
        notif_type=notif.notif_type,
        title=notif.title,
        body=notif.body,
        payload=dict(notif.payload or {}),
        channel=notif.channel,
        read_at=notif.read_at,
        created_at=notif.created_at,
    )


async def list_price_alerts(
    db: AsyncSession,
    *,
    current_user: User,
    is_active: bool | None = None,
    variant_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[PriceAlertDTO], int]:
    await enforce_rate_limit(
        scope="price_alert_read",
        identifier=str(current_user.id),
        limit=60,
        window_seconds=60,
    )
    rows, total = await repo.list_alerts_for_user(
        db,
        user_id=current_user.id,
        is_active=is_active,
        variant_id=variant_id,
        page=page,
        page_size=page_size,
    )
    return [_alert_to_dto(a, v, p) for a, v, p in rows], total


async def create_price_alert(
    db: AsyncSession,
    *,
    current_user: User,
    payload: PriceAlertCreateRequest,
    client_ip: str | None = None,
    now: datetime | None = None,
) -> PriceAlertDTO:
    await enforce_rate_limit(
        scope="price_alert_write",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    ref_now = _ensure_utc(now)

    target_q = _validate_target_price(payload.target_price_inr)
    drop_q = _validate_drop_pct(payload.drop_pct_threshold)

    if target_q is None and drop_q is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one of target_price_inr or drop_pct_threshold is required.",
        )
    if not payload.channel_in_app and not payload.channel_email:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one notification channel (channel_in_app or channel_email) must be enabled.",
        )

    variant = await pricing_repo.get_active_variant_with_product(db, payload.variant_id)
    if variant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active product variant not found.",
        )
    product = (await db.execute(select(Product).where(Product.id == variant.product_id))).scalar_one()

    baseline_q: Decimal | None = None
    if drop_q is not None:
        offers_map = await repo.load_candidate_offers_for_variants(db, {variant.id})
        baseline_offer = select_alert_eligible_offer(
            offers_map.get(variant.id, []),
            item_condition=payload.item_condition,
            ref_now=ref_now,
            confirmed_only=True,
        )
        if baseline_offer is None or baseline_offer.comparable_total_inr is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "No eligible confirmed delivered offer is available to establish a baseline "
                    "price for drop_pct_threshold."
                ),
            )
        baseline_q = baseline_offer.comparable_total_inr

    await pricing_repo.acquire_advisory_xact_lock(db, "price_alert_cap", str(current_user.id))
    total_count = await repo.count_total_alerts_for_user(db, current_user.id)
    if total_count >= MAX_TOTAL_ALERTS_PER_USER:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Total price alert limit reached ({MAX_TOTAL_ALERTS_PER_USER} maximum).",
        )
    if payload.is_active:
        active_count = await repo.count_active_alerts_for_user(db, current_user.id)
        if active_count >= MAX_ACTIVE_ALERTS_PER_USER:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Active price alert limit reached ({MAX_ACTIVE_ALERTS_PER_USER} maximum).",
            )

    alert = PriceAlert(
        id=new_uuid7(),
        user_id=current_user.id,
        variant_id=variant.id,
        item_condition=payload.item_condition,
        target_price_inr=target_q,
        drop_pct_threshold=drop_q,
        baseline_price_inr=baseline_q,
        cooldown_hours=payload.cooldown_hours,
        channel_in_app=payload.channel_in_app,
        channel_email=payload.channel_email,
        is_active=payload.is_active,
        trigger_count=0,
        created_at=ref_now,
        updated_at=ref_now,
    )
    db.add(alert)
    db.add(
        AuditLog(
            actor_user_id=current_user.id,
            action="price_alert.created",
            resource_type="price_alert",
            resource_id=str(alert.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "variant_id": str(variant.id),
                "item_condition": payload.item_condition,
                "has_target_price": target_q is not None,
                "has_drop_pct": drop_q is not None,
                "channel_email": payload.channel_email,
            },
        )
    )
    await db.commit()
    await db.refresh(alert)
    return _alert_to_dto(alert, variant, product)


async def update_price_alert(
    db: AsyncSession,
    *,
    current_user: User,
    alert_id: uuid.UUID,
    payload: PriceAlertUpdateRequest,
    client_ip: str | None = None,
    now: datetime | None = None,
) -> PriceAlertDTO:
    await enforce_rate_limit(
        scope="price_alert_write",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    fields: set[str] = payload.model_fields_set
    if not fields:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one field must be provided for update.",
        )

    row = await repo.get_alert_for_user(db, current_user.id, alert_id)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Price alert not found.",
        )
    alert, variant, product = row
    ref_now = _ensure_utc(now)

    new_target = alert.target_price_inr
    new_drop = alert.drop_pct_threshold
    new_baseline = alert.baseline_price_inr
    new_cooldown = int(alert.cooldown_hours)
    new_in_app = bool(alert.channel_in_app)
    new_email = bool(alert.channel_email)
    new_active = bool(alert.is_active)

    if "target_price_inr" in fields:
        new_target = _validate_target_price(payload.target_price_inr)
    if "drop_pct_threshold" in fields:
        new_drop = _validate_drop_pct(payload.drop_pct_threshold)
        if new_drop is None:
            new_baseline = None
    if "cooldown_hours" in fields and payload.cooldown_hours is not None:
        new_cooldown = payload.cooldown_hours
    if "channel_in_app" in fields and payload.channel_in_app is not None:
        new_in_app = payload.channel_in_app
    if "channel_email" in fields and payload.channel_email is not None:
        new_email = payload.channel_email
    if "is_active" in fields and payload.is_active is not None:
        new_active = payload.is_active

    if new_target is None and new_drop is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="At least one of target_price_inr or drop_pct_threshold must remain set.",
        )
    if not new_in_app and not new_email:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one notification channel (channel_in_app or channel_email) must be enabled.",
        )

    if new_drop is not None and new_baseline is None:
        offers_map = await repo.load_candidate_offers_for_variants(db, {variant.id})
        baseline_offer = select_alert_eligible_offer(
            offers_map.get(variant.id, []),
            item_condition=alert.item_condition,
            ref_now=ref_now,
            confirmed_only=True,
        )
        if baseline_offer is None or baseline_offer.comparable_total_inr is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "No eligible confirmed delivered offer is available to establish a baseline "
                    "price for drop_pct_threshold."
                ),
            )
        new_baseline = baseline_offer.comparable_total_inr

    if new_active and not alert.is_active:
        await pricing_repo.acquire_advisory_xact_lock(db, "price_alert_cap", str(current_user.id))
        total_count = await repo.count_total_alerts_for_user(db, current_user.id)
        if total_count > MAX_TOTAL_ALERTS_PER_USER:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Total price alert limit reached ({MAX_TOTAL_ALERTS_PER_USER} maximum).",
            )
        active_count = await repo.count_active_alerts_for_user(db, current_user.id)
        if active_count >= MAX_ACTIVE_ALERTS_PER_USER:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Active price alert limit reached ({MAX_ACTIVE_ALERTS_PER_USER} maximum).",
            )

    alert.target_price_inr = new_target
    alert.drop_pct_threshold = new_drop
    alert.baseline_price_inr = new_baseline
    alert.cooldown_hours = new_cooldown
    alert.channel_in_app = new_in_app
    alert.channel_email = new_email
    alert.is_active = new_active
    alert.updated_at = ref_now

    db.add(
        AuditLog(
            actor_user_id=current_user.id,
            action="price_alert.updated",
            resource_type="price_alert",
            resource_id=str(alert.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={"updated_fields": sorted(fields), "is_active": new_active},
        )
    )
    await db.commit()
    await db.refresh(alert)
    return _alert_to_dto(alert, variant, product)


async def delete_price_alert(
    db: AsyncSession,
    *,
    current_user: User,
    alert_id: uuid.UUID,
    client_ip: str | None = None,
) -> None:
    await enforce_rate_limit(
        scope="price_alert_write",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    deleted_id = await repo.delete_alert_for_user(db, current_user.id, alert_id)
    if deleted_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Price alert not found.",
        )
    db.add(
        AuditLog(
            actor_user_id=current_user.id,
            action="price_alert.deleted",
            resource_type="price_alert",
            resource_id=str(deleted_id),
            ip_hash=hash_ip(client_ip),
            metadata_json={},
        )
    )
    await db.commit()


async def list_notifications(
    db: AsyncSession,
    *,
    current_user: User,
    unread_only: bool = False,
    notif_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[NotificationInboxDTO, int]:
    await enforce_rate_limit(
        scope="notification_read",
        identifier=str(current_user.id),
        limit=60,
        window_seconds=60,
    )
    items, total, unread_count = await repo.list_notifications_for_user(
        db,
        user_id=current_user.id,
        unread_only=unread_only,
        notif_type=notif_type,
        page=page,
        page_size=page_size,
    )
    return NotificationInboxDTO(items=[_notif_to_dto(n) for n in items], unread_count=unread_count), total


async def mark_notification_read(
    db: AsyncSession,
    *,
    current_user: User,
    notification_id: uuid.UUID,
) -> NotificationDTO:
    await enforce_rate_limit(
        scope="notification_write",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    notif = await repo.mark_notification_read(
        db, user_id=current_user.id, notification_id=notification_id
    )
    if notif is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Notification not found.",
        )
    await db.commit()
    await db.refresh(notif)
    return _notif_to_dto(notif)


async def mark_all_notifications_read(
    db: AsyncSession,
    *,
    current_user: User,
) -> ReadAllNotificationsResponseDTO:
    await enforce_rate_limit(
        scope="notification_write",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    marked = await repo.mark_all_notifications_read(db, user_id=current_user.id)
    await db.commit()
    return ReadAllNotificationsResponseDTO(marked_read=marked)


async def _dispatch_alert_emails(
    pending_emails: list[EmailMessage],
    alert_ids: list[uuid.UUID],
) -> tuple[int, int]:
    sent = 0
    failed = 0
    if not pending_emails:
        return sent, failed
    provider = get_email_provider()
    for msg, alert_id in zip(pending_emails, alert_ids, strict=True):
        try:
            await provider.send(msg)
            sent += 1
        except Exception as exc:
            failed += 1
            logger.warning(
                "price_alert_email_delivery_failed",
                alert_id=str(alert_id),
                error_type=type(exc).__name__,
            )
    return sent, failed


async def evaluate_due_price_alerts_batch(
    db: AsyncSession,
    *,
    batch_size: int = 200,
    after_id: uuid.UUID | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Evaluate and commit one batch of due active alerts using `FOR UPDATE SKIP LOCKED`."""
    ref_now = _ensure_utc(now)
    locked_rows = await repo.lock_due_active_alerts_batch(
        db,
        ref_now=ref_now,
        batch_size=batch_size,
        after_id=after_id,
    )
    if not locked_rows:
        return {
            "scanned": 0,
            "triggered": 0,
            "notifications_created": 0,
            "emails_sent": 0,
            "emails_failed": 0,
            "last_id": None,
        }

    variant_ids = {variant.id for _a, _u, variant, _p in locked_rows}
    offers_by_variant = await repo.load_candidate_offers_for_variants(db, variant_ids)

    triggered = 0
    notifications_created = 0
    pending_emails: list[EmailMessage] = []
    email_alert_ids: list[uuid.UUID] = []

    for alert, user, variant, product in locked_rows:
        decision = evaluate_alert_against_offers(
            alert,
            offers_by_variant.get(variant.id, []),
            product_title=product.title,
            variant_label=variant.variant_label,
            ref_now=ref_now,
        )
        if decision is None:
            continue

        triggered += 1
        alert.last_triggered_at = ref_now
        alert.last_triggered_price_inr = decision.candidate.eval_price_inr
        alert.last_triggered_offer_id = decision.candidate.offer_id
        alert.trigger_count = int(alert.trigger_count) + 1
        alert.updated_at = ref_now

        if alert.channel_in_app:
            db.add(
                Notification(
                    id=new_uuid7(),
                    user_id=user.id,
                    notif_type="price_drop_alert",
                    title=decision.title,
                    body=decision.body,
                    payload=decision.payload,
                    channel="in_app",
                    read_at=None,
                    created_at=ref_now,
                )
            )
            notifications_created += 1

        if alert.channel_email and user.email and not user.email.endswith("@erased.invalid"):
            pending_emails.append(
                EmailMessage(
                    to=user.email,
                    subject=decision.title,
                    body_text=(
                        f"{decision.body}\n\n"
                        "You received this email because you opted in to email price alerts on InsightEd."
                    ),
                    category="price_drop_alert",
                )
            )
            email_alert_ids.append(alert.id)

    await db.commit()

    # Dispatch opt-in emails strictly AFTER committing DB rows so email failures never roll back inbox.
    emails_sent, emails_failed = await _dispatch_alert_emails(pending_emails, email_alert_ids)

    return {
        "scanned": len(locked_rows),
        "triggered": triggered,
        "notifications_created": notifications_created,
        "emails_sent": emails_sent,
        "emails_failed": emails_failed,
        "last_id": str(locked_rows[-1][0].id),
    }


async def evaluate_all_due_price_alerts(
    *,
    batch_size: int = 200,
    max_batches: int = 50,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Drain due active alerts in bounded `SKIP LOCKED` batches (zero external provider calls)."""
    ref_now = _ensure_utc(now)
    totals: dict[str, int] = {
        "batches": 0,
        "scanned": 0,
        "triggered": 0,
        "notifications_created": 0,
        "emails_sent": 0,
        "emails_failed": 0,
    }
    after_id: uuid.UUID | None = None
    for _ in range(max_batches):
        async with async_session_factory() as session:
            batch_res = await evaluate_due_price_alerts_batch(
                session,
                batch_size=batch_size,
                after_id=after_id,
                now=ref_now,
            )
        scanned = int(batch_res["scanned"])
        if scanned == 0:
            break
        totals["batches"] += 1
        totals["scanned"] += scanned
        totals["triggered"] += int(batch_res["triggered"])
        totals["notifications_created"] += int(batch_res["notifications_created"])
        totals["emails_sent"] += int(batch_res["emails_sent"])
        totals["emails_failed"] += int(batch_res["emails_failed"])
        last_id_str = batch_res["last_id"]
        if not last_id_str or scanned < batch_size:
            break
        after_id = uuid.UUID(str(last_id_str))
    status_val: Literal["completed", "batch_cap_reached"] = (
        "batch_cap_reached" if totals["batches"] >= max_batches else "completed"
    )
    return {"status": status_val, **totals}
