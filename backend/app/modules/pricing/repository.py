"""S4 persistence repository boundary for provider configs and sync runs (#52, #53)."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.pricing.models import ProviderConfig, ProviderSyncRun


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
