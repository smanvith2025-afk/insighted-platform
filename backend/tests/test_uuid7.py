"""Tests for RFC 9562 UUIDv7 contract (ADR-013)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app.core.database import async_session_factory
from app.core.ids import new_uuid7, uuid7_to_datetime


def test_uuid7_version_and_variant() -> None:
    value = new_uuid7()
    assert isinstance(value, uuid.UUID)
    assert type(value) is uuid.UUID
    assert value.version == 7
    assert value.variant == uuid.RFC_4122


def test_uuid7_strict_monotonicity_10k() -> None:
    ids = [new_uuid7() for _ in range(10_000)]
    assert len(set(ids)) == 10_000
    for idx in range(len(ids) - 1):
        assert ids[idx] < ids[idx + 1], f"Non-monotonic UUIDv7 pair at index {idx}"


def test_uuid7_timestamp_extraction() -> None:
    before = datetime.now(UTC)
    value = new_uuid7()
    after = datetime.now(UTC)
    extracted = uuid7_to_datetime(value)
    assert extracted.tzinfo == UTC
    # Allow 10ms tolerance for ms truncation
    assert (before.timestamp() - 0.01) <= extracted.timestamp() <= (after.timestamp() + 0.01)


def test_uuid7_timestamp_rejects_uuid4() -> None:
    with pytest.raises(ValueError, match="Expected UUIDv7"):
        uuid7_to_datetime(uuid.uuid4())


async def test_uuid7_postgres_roundtrip() -> None:
    original = new_uuid7()
    async with async_session_factory() as session:
        result = await session.execute(text("SELECT CAST(:val AS uuid)"), {"val": str(original)})
        returned = result.scalar_one()
    assert returned == original
    assert returned.version == 7
