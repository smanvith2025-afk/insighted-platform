"""S1 Celery background tasks (daily 7-day fallback purge of ephemeral College ID uploads)."""

from __future__ import annotations

import asyncio

from app.core.celery_app import celery_app
from app.core.database import async_session_factory, engine
from app.modules.auth_profiles.service import purge_expired_id_documents


async def _run_purge() -> int:
    try:
        async with async_session_factory() as session:
            return await purge_expired_id_documents(session)
    finally:
        await engine.dispose()


@celery_app.task(name="app.modules.auth_profiles.tasks.purge_expired_verification_docs")
def purge_expired_verification_docs() -> dict[str, int]:
    """Delete any College ID uploads that have reached the 7-day maximum fallback TTL."""
    purged = asyncio.run(_run_purge())
    return {"purged_documents": purged}
