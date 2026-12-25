"""S4 persistence repository boundary for provider configs, sync runs, and offers (#18-#20, #52, #53)."""

from __future__ import annotations

import hashlib
import uuid
from datetime import datetime

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.discovery.models import Product, ProductVariant
from app.modules.pricing.models import Offer, PriceHistory, ProviderConfig, ProviderSyncRun, Seller
from app.modules.specifications.models import SourceProvenance


def advisory_lock_key(namespace: str, *parts: str) -> int:
    """Derive a deterministic signed 64-bit PostgreSQL advisory lock key."""
    payload = "|".join((namespace, *parts)).encode("utf-8")
    digest = hashlib.sha256(payload).digest()[:8]
    return int.from_bytes(digest, byteorder="big", signed=True)


async def acquire_advisory_xact_lock(db: AsyncSession, namespace: str, *parts: str) -> None:
    """Acquire a transaction-scoped PostgreSQL advisory lock (released on commit/rollback)."""
    key = advisory_lock_key(namespace, *parts)
    await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": key})


async def get_active_variant_with_product(
    db: AsyncSession,
    variant_id: uuid.UUID,
) -> ProductVariant | None:
    """Return variant only when its parent Product is active and not soft-deleted (C-03)."""
    stmt = (
        select(ProductVariant)
        .join(Product, ProductVariant.product_id == Product.id)
        .where(
            ProductVariant.id == variant_id,
            Product.is_active.is_(True),
            Product.deleted_at.is_(None),
        )
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def list_provider_configs(
    db: AsyncSession,
    *,
    provider_tier: str | None = None,
    is_enabled: bool | None = None,
) -> list[ProviderConfig]:
    stmt = select(ProviderConfig)
    if provider_tier is not None:
        stmt = stmt.where(ProviderConfig.provider_tier == provider_tier)
    if is_enabled is not None:
        stmt = stmt.where(ProviderConfig.is_enabled.is_(is_enabled))
    stmt = stmt.order_by(ProviderConfig.provider_tier.asc(), ProviderConfig.provider_key.asc())
    return list((await db.execute(stmt)).scalars().all())


async def get_provider_config_by_key(
    db: AsyncSession,
    provider_key: str,
    *,
    for_update: bool = False,
) -> ProviderConfig | None:
    stmt = select(ProviderConfig).where(ProviderConfig.provider_key == provider_key)
    if for_update:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def get_active_sync_run_for_provider(
    db: AsyncSession,
    provider_config_id: uuid.UUID,
) -> ProviderSyncRun | None:
    return (
        await db.execute(
            select(ProviderSyncRun)
            .where(
                ProviderSyncRun.provider_config_id == provider_config_id,
                ProviderSyncRun.status == "running",
            )
            .order_by(ProviderSyncRun.started_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def get_sync_run_by_id(db: AsyncSession, sync_run_id: uuid.UUID) -> ProviderSyncRun | None:
    return (
        await db.execute(select(ProviderSyncRun).where(ProviderSyncRun.id == sync_run_id))
    ).scalar_one_or_none()


async def list_sync_runs(
    db: AsyncSession,
    *,
    provider_key: str | None = None,
    status_filter: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[tuple[ProviderSyncRun, str]], int]:
    stmt = select(ProviderSyncRun, ProviderConfig.provider_key).join(
        ProviderConfig, ProviderSyncRun.provider_config_id == ProviderConfig.id
    )
    count_stmt = select(func.count(ProviderSyncRun.id)).join(
        ProviderConfig, ProviderSyncRun.provider_config_id == ProviderConfig.id
    )
    if provider_key:
        stmt = stmt.where(ProviderConfig.provider_key == provider_key)
        count_stmt = count_stmt.where(ProviderConfig.provider_key == provider_key)
    if status_filter:
        stmt = stmt.where(ProviderSyncRun.status == status_filter)
        count_stmt = count_stmt.where(ProviderSyncRun.status == status_filter)
    total = int((await db.execute(count_stmt)).scalar_one())
    stmt = stmt.order_by(ProviderSyncRun.started_at.desc()).offset((page - 1) * page_size).limit(page_size)
    rows = [(r[0], r[1]) for r in (await db.execute(stmt)).all()]
    return rows, total


async def list_offers_for_variant_joined(
    db: AsyncSession,
    variant_id: uuid.UUID,
    *,
    condition: str = "new",
    include_unavailable: bool = False,
) -> list[tuple[Offer, Seller, SourceProvenance, ProviderConfig | None]]:
    """Fetch offers for a single exact variant joined with seller, provenance, and provider config."""
    stmt = (
        select(Offer, Seller, SourceProvenance, ProviderConfig)
        .join(Seller, Offer.seller_id == Seller.id)
        .join(SourceProvenance, Offer.provenance_id == SourceProvenance.id)
        .outerjoin(ProviderConfig, Offer.provider_config_id == ProviderConfig.id)
        .where(Offer.variant_id == variant_id)
    )
    if condition != "all":
        stmt = stmt.where(Offer.item_condition == condition)
    if not include_unavailable:
        stmt = stmt.where(Offer.is_active.is_(True), Offer.availability != "discontinued")
    rows = (await db.execute(stmt)).all()
    return [(r[0], r[1], r[2], r[3]) for r in rows]


async def list_active_variant_ids_for_provider(
    db: AsyncSession,
    provider_config_id: uuid.UUID,
) -> set[uuid.UUID]:
    """Return distinct active Offer.variant_id values governed by a provider config (CB-04)."""
    stmt = (
        select(Offer.variant_id)
        .where(
            Offer.provider_config_id == provider_config_id,
            Offer.is_active.is_(True),
        )
        .distinct()
    )
    return set((await db.execute(stmt)).scalars().all())


async def get_or_create_seller_by_name_domain(
    db: AsyncSession,
    *,
    name: str,
    domain: str | None,
    seller_type: str = "retailer",
) -> Seller:
    """Concurrency-safe seller resolution using advisory lock + savepoint on unique index (C-04)."""
    clean_name = name.strip()[:180]
    clean_domain = domain.strip().lower()[:180] if domain else None
    norm_name = clean_name.lower()
    norm_domain = clean_domain or ""

    await acquire_advisory_xact_lock(db, "seller", norm_name, norm_domain)

    stmt = select(Seller).where(
        func.lower(Seller.name) == norm_name,
        func.coalesce(func.lower(Seller.domain), "") == norm_domain,
    )
    existing = (await db.execute(stmt.limit(1))).scalar_one_or_none()
    if existing is not None:
        return existing

    seller = Seller(
        name=clean_name,
        seller_type=seller_type,
        domain=clean_domain,
        reliability_score=None,
        reliability_evidence_basis=None,
    )
    try:
        async with db.begin_nested():
            db.add(seller)
            await db.flush()
        return seller
    except IntegrityError as exc:
        err_text = str(exc.orig or exc)
        if "uq_sellers_norm_name_domain" not in err_text:
            raise
        winner = (await db.execute(stmt.limit(1))).scalar_one_or_none()
        if winner is None:
            raise
        return winner


async def lock_expired_active_offers(
    db: AsyncSession,
    *,
    now: datetime,
    batch_size: int = 500,
) -> list[Offer]:
    """Lock a bounded batch of expired active offers using FOR UPDATE SKIP LOCKED."""
    stmt = (
        select(Offer)
        .where(
            Offer.is_active.is_(True),
            Offer.expires_at.is_not(None),
            Offer.expires_at <= now,
        )
        .order_by(Offer.expires_at.asc())
        .limit(batch_size)
        .with_for_update(skip_locked=True)
    )
    return list((await db.execute(stmt)).scalars().all())


async def get_price_history_by_id(
    db: AsyncSession,
    history_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> PriceHistory | None:
    """Fetch a single price_history row by primary key."""
    stmt = select(PriceHistory).where(PriceHistory.id == history_id)
    if for_update:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()


async def list_price_history_for_variant(
    db: AsyncSession,
    variant_id: uuid.UUID,
    *,
    condition: str = "new",
    seller_id: uuid.UUID | None = None,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
) -> list[tuple[PriceHistory, str]]:
    """Fetch price_history rows joined with source_provenance.source_type for one variant."""
    stmt = (
        select(PriceHistory, SourceProvenance.source_type)
        .join(SourceProvenance, PriceHistory.provenance_id == SourceProvenance.id)
        .where(
            PriceHistory.variant_id == variant_id,
            PriceHistory.item_condition == condition,
        )
    )
    if seller_id is not None:
        stmt = stmt.where(PriceHistory.seller_id == seller_id)
    if start_at is not None:
        stmt = stmt.where(PriceHistory.observed_at >= start_at)
    if end_at is not None:
        stmt = stmt.where(PriceHistory.observed_at <= end_at)
    stmt = stmt.order_by(PriceHistory.observed_at.asc(), PriceHistory.id.asc())
    rows = (await db.execute(stmt)).all()
    return [(r[0], str(r[1])) for r in rows]


async def list_superseding_history_edges(
    db: AsyncSession,
    variant_id: uuid.UUID,
    *,
    condition: str = "new",
) -> list[tuple[uuid.UUID, uuid.UUID, str]]:
    """Fetch ALL (supersedes_history_id, id, record_kind) lineage edges across window boundaries."""
    stmt = (
        select(
            PriceHistory.supersedes_history_id,
            PriceHistory.id,
            PriceHistory.record_kind,
        )
        .where(
            PriceHistory.variant_id == variant_id,
            PriceHistory.item_condition == condition,
            PriceHistory.supersedes_history_id.is_not(None),
        )
    )
    rows = (await db.execute(stmt)).all()
    return [(r[0], r[1], str(r[2])) for r in rows if r[0] is not None]
