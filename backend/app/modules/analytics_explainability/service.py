"""S13 Audit trail service sanitizing all sensitive metadata before persistence."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import sanitize_mapping
from app.modules.analytics_explainability import repository
from app.modules.analytics_explainability.models import AuditLog


async def record_audit_event(
    db: AsyncSession,
    *,
    actor_user_id: uuid.UUID | None,
    action: str,
    resource_type: str,
    resource_id: str,
    ip_hash: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an immutable audit log entry with sensitive fields stripped/redacted."""
    clean_meta = sanitize_mapping(metadata or {})
    return await repository.insert_audit_log(
        db,
        actor_user_id=actor_user_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        ip_hash=ip_hash,
        metadata_json=clean_meta,
    )


async def fetch_audit_logs(
    db: AsyncSession,
    *,
    action: str | None = None,
    resource_type: str | None = None,
    actor_user_id: uuid.UUID | None = None,
    created_from: datetime | None = None,
    created_to: datetime | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[AuditLog], int]:
    return await repository.list_audit_logs(
        db,
        action=action,
        resource_type=resource_type,
        actor_user_id=actor_user_id,
        created_from=created_from,
        created_to=created_to,
        page=page,
        page_size=page_size,
    )
