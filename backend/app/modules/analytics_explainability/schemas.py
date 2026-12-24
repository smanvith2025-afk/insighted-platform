"""S13 Analytics & Explainability Pydantic schemas (audit logs)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class AuditLogItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    actor_user_id: uuid.UUID | None
    action: str
    resource_type: str
    resource_id: str
    ip_hash: str | None
    metadata_json: dict[str, Any]
    created_at: datetime
