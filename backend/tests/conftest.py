"""Shared pytest fixtures for async FastAPI & PostgreSQL tests."""

from __future__ import annotations

from collections.abc import AsyncGenerator

import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app.core.database import engine
from app.core.redis import close_redis
from app.main import app


@pytest_asyncio.fixture(autouse=True)
async def _dispose_db_pool() -> AsyncGenerator[None, None]:
    """Ensure asyncpg and Redis connections never cross pytest-asyncio per-test event loops."""
    yield
    await close_redis()
    await engine.dispose()


@pytest_asyncio.fixture
async def client() -> AsyncGenerator[AsyncClient, None]:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac
