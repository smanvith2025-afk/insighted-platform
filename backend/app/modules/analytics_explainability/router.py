"""S13 Analytics & Explainability API router (keeps /admin/status + adds /admin/audit-logs)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import require_roles
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.analytics_explainability.schemas import AuditLogItem
from app.modules.analytics_explainability.service import fetch_audit_logs

DESCRIPTOR = ModuleDescriptor(
    code="S13",
    name="Analytics & Explainability",
    package="analytics_explainability",
    target_phase=5,
    status="partial_s1_audit",
    summary="Audit logs (active in Phase 3), ML calibration metrics, connector health, and lifespan estimates.",
)

router = build_module_router(DESCRIPTOR, prefix="/admin")


@router.get("/audit-logs", summary="Query immutable audit logs (platform_admin only)")
async def list_audit_logs_endpoint(
    request: Request,
    action: str | None = Query(default=None, max_length=120),
    resource_type: str | None = Query(default=None, max_length=80),
    actor_user_id: uuid.UUID | None = Query(default=None),
    created_from: datetime | None = Query(default=None),
    created_to: datetime | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    _admin: Any = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    rows, total = await fetch_audit_logs(
        db,
        action=action,
        resource_type=resource_type,
        actor_user_id=actor_user_id,
        created_from=created_from,
        created_to=created_to,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return {
        "data": [AuditLogItem.model_validate(row).model_dump(mode="json") for row in rows],
        "meta": {
            "request_id": getattr(request.state, "request_id", None),
            "currency": "INR",
            "generated_at": datetime.now(UTC).isoformat(),
            "page": page,
            "page_size": page_size,
            "total": total,
            "total_pages": total_pages,
        },
    }
