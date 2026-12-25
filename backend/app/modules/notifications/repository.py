"""S12 persistence repository boundary for price alerts and notification inbox (Phase 4C-E)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth_profiles.models import User
from app.modules.discovery.models import Product, ProductVariant
from app.modules.notifications.models import Notification, PriceAlert
from app.modules.notifications.price_alerts import AlertOfferJoinRow
from app.modules.pricing.models import Offer, ProviderConfig, Seller
from app.modules.specifications.models import SourceProvenance


async def list_alerts_for_user(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    is_active: bool | None = None,
    variant_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[tuple[PriceAlert, ProductVariant, Product]], int]:
    """Return bounded, filtered `(rows, total)` strictly scoped to `user_id`."""
    filters: list[Any] = [PriceAlert.user_id == user_id]
    if is_active is not None:
        filters.append(PriceAlert.is_active.is_(is_active))
    if variant_id is not None:
        filters.append(PriceAlert.variant_id == variant_id)

    total = int(
        (await db.execute(select(func.count(PriceAlert.id)).where(and_(*filters)))).scalar_one()
    )
    stmt = (
        select(PriceAlert, ProductVariant, Product)
        .join(ProductVariant, PriceAlert.variant_id == ProductVariant.id)
        .join(Product, ProductVariant.product_id == Product.id)
        .where(and_(*filters))
        .order_by(PriceAlert.created_at.desc(), PriceAlert.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await db.execute(stmt)).all()
    return [(r[0], r[1], r[2]) for r in rows], total


async def get_alert_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    alert_id: uuid.UUID,
) -> tuple[PriceAlert, ProductVariant, Product] | None:
    stmt = (
        select(PriceAlert, ProductVariant, Product)
        .join(ProductVariant, PriceAlert.variant_id == ProductVariant.id)
        .join(Product, ProductVariant.product_id == Product.id)
        .where(PriceAlert.user_id == user_id, PriceAlert.id == alert_id)
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        return None
    return (row[0], row[1], row[2])


async def count_total_alerts_for_user(db: AsyncSession, user_id: uuid.UUID) -> int:
    return int(
        (
            await db.execute(
                select(func.count(PriceAlert.id)).where(PriceAlert.user_id == user_id)
            )
        ).scalar_one()
    )


async def count_active_alerts_for_user(db: AsyncSession, user_id: uuid.UUID) -> int:
    return int(
        (
            await db.execute(
                select(func.count(PriceAlert.id)).where(
                    PriceAlert.user_id == user_id,
                    PriceAlert.is_active.is_(True),
                )
            )
        ).scalar_one()
    )


async def delete_alert_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
    alert_id: uuid.UUID,
) -> uuid.UUID | None:
    return (
        await db.execute(
            delete(PriceAlert)
            .where(PriceAlert.user_id == user_id, PriceAlert.id == alert_id)
            .returning(PriceAlert.id)
        )
    ).scalar_one_or_none()


async def load_candidate_offers_for_variants(
    db: AsyncSession,
    variant_ids: set[uuid.UUID],
) -> dict[uuid.UUID, list[AlertOfferJoinRow]]:
    """Fetch active non-anomalous in-stock offers for alert evaluation / baseline lookup."""
    grouped: dict[uuid.UUID, list[AlertOfferJoinRow]] = defaultdict(list)
    if not variant_ids:
        return grouped
    stmt = (
        select(Offer, Seller, SourceProvenance, ProviderConfig)
        .join(ProductVariant, Offer.variant_id == ProductVariant.id)
        .join(Product, ProductVariant.product_id == Product.id)
        .join(Seller, Offer.seller_id == Seller.id)
        .join(SourceProvenance, Offer.provenance_id == SourceProvenance.id)
        .outerjoin(ProviderConfig, Offer.provider_config_id == ProviderConfig.id)
        .where(
            Offer.variant_id.in_(variant_ids),
            Product.is_active.is_(True),
            Product.deleted_at.is_(None),
            Offer.is_active.is_(True),
            Offer.anomaly_flagged.is_(False),
            Offer.availability.in_(("in_stock", "limited_stock")),
        )
    )
    for offer, seller, prov, pcfg in (await db.execute(stmt)).all():
        grouped[offer.variant_id].append((offer, seller, prov, pcfg))
    return grouped


async def lock_due_active_alerts_batch(
    db: AsyncSession,
    *,
    ref_now: datetime,
    batch_size: int = 200,
    after_id: uuid.UUID | None = None,
) -> list[tuple[PriceAlert, User, ProductVariant, Product]]:
    """Lock a batch of active due alerts using `FOR UPDATE SKIP LOCKED` for multi-worker safety."""
    filters: list[Any] = [
        PriceAlert.is_active.is_(True),
        User.is_active.is_(True),
        User.deleted_at.is_(None),
        Product.is_active.is_(True),
        Product.deleted_at.is_(None),
        or_(
            PriceAlert.last_triggered_at.is_(None),
            (
                PriceAlert.last_triggered_at
                + func.make_interval(0, 0, 0, 0, PriceAlert.cooldown_hours, 0, 0)
                <= ref_now
            ),
        ),
    ]
    if after_id is not None:
        filters.append(PriceAlert.id > after_id)

    stmt = (
        select(PriceAlert, User, ProductVariant, Product)
        .join(User, PriceAlert.user_id == User.id)
        .join(ProductVariant, PriceAlert.variant_id == ProductVariant.id)
        .join(Product, ProductVariant.product_id == Product.id)
        .where(and_(*filters))
        .order_by(PriceAlert.id.asc())
        .limit(batch_size)
        .with_for_update(of=PriceAlert, skip_locked=True)
    )
    rows = (await db.execute(stmt)).all()
    return [(r[0], r[1], r[2], r[3]) for r in rows]


async def list_notifications_for_user(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    unread_only: bool = False,
    notif_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Notification], int, int]:
    """Return `(items, filtered_total, unread_count)` strictly scoped to `user_id`."""
    filters: list[Any] = [Notification.user_id == user_id]
    if unread_only:
        filters.append(Notification.read_at.is_(None))
    if notif_type is not None:
        filters.append(Notification.notif_type == notif_type)

    total = int(
        (await db.execute(select(func.count(Notification.id)).where(and_(*filters)))).scalar_one()
    )
    unread_count = int(
        (
            await db.execute(
                select(func.count(Notification.id)).where(
                    Notification.user_id == user_id,
                    Notification.read_at.is_(None),
                )
            )
        ).scalar_one()
    )
    items = list(
        (
            await db.execute(
                select(Notification)
                .where(and_(*filters))
                .order_by(Notification.created_at.desc(), Notification.id.desc())
                .offset((page - 1) * page_size)
                .limit(page_size)
            )
        )
        .scalars()
        .all()
    )
    return items, total, unread_count


async def mark_notification_read(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    notification_id: uuid.UUID,
) -> Notification | None:
    notif = (
        await db.execute(
            select(Notification).where(
                Notification.user_id == user_id,
                Notification.id == notification_id,
            )
        )
    ).scalar_one_or_none()
    if notif is None:
        return None
    if notif.read_at is None:
        notif.read_at = datetime.now(UTC)
    return notif


async def mark_all_notifications_read(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
) -> int:
    res = await db.execute(
        update(Notification)
        .where(Notification.user_id == user_id, Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    return int(getattr(res, "rowcount", 0) or 0)
