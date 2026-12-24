"""Tests verifying exact 51-table schema (Checkpoint B), extensions, constraints, Redis, and Celery ping."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

import app.models  # noqa: F401
from app.core.celery_app import ping as celery_ping
from app.core.database import Base, async_session_factory
from app.core.ids import new_uuid7
from app.core.redis import check_redis_connection


def test_orm_metadata_has_exact_51_tables() -> None:
    assert len(Base.metadata.tables) == 51


async def test_postgres_has_exact_51_tables_and_extensions() -> None:
    async with async_session_factory() as session:
        table_rows = await session.execute(
            text(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = 'public' AND table_name != 'alembic_version'"
            )
        )
        db_tables = {row[0] for row in table_rows.all()}
        orm_tables = set(Base.metadata.tables.keys())
        assert len(db_tables) == 51
        assert db_tables == orm_tables

        ext_rows = await session.execute(
            text("SELECT extname FROM pg_extension WHERE extname IN ('pg_trgm', 'btree_gist')")
        )
        extensions = {row[0] for row in ext_rows.all()}
        assert extensions == {"pg_trgm", "btree_gist"}


async def test_offers_price_state_check_constraint_enforced() -> None:
    async with async_session_factory() as session:
        cat_id, prod_id, var_id, seller_id, prov_id, offer_id = (new_uuid7() for _ in range(6))
        try:
            await session.execute(
                text("INSERT INTO product_categories (id, slug, name) VALUES (:id, :s, :n)"),
                {"id": cat_id, "s": f"cat-{cat_id.hex[:8]}", "n": "Test Cat"},
            )
            await session.execute(
                text(
                    "INSERT INTO products (id, category_id, slug, title) "
                    "VALUES (:id, :c, :s, :t)"
                ),
                {"id": prod_id, "c": cat_id, "s": f"p-{prod_id.hex[:8]}", "t": "Test Prod"},
            )
            await session.execute(
                text(
                    "INSERT INTO product_variants (id, product_id, sku_fingerprint, variant_label) "
                    "VALUES (:id, :p, :fp, :vl)"
                ),
                {"id": var_id, "p": prod_id, "fp": f"fp-{var_id.hex}", "vl": "Base"},
            )
            await session.execute(
                text("INSERT INTO sellers (id, name, seller_type) VALUES (:id, :n, 'distributor')"),
                {"id": seller_id, "n": "Test Seller"},
            )
            await session.execute(
                text(
                    "INSERT INTO source_provenance (id, source_type, provider_name) "
                    "VALUES (:id, 'official_api', 'test')"
                ),
                {"id": prov_id},
            )
            with pytest.raises(IntegrityError):
                await session.execute(
                    text(
                        "INSERT INTO offers (id, variant_id, seller_id, provenance_id, "
                        "offer_url_hash, seller_url, current_price, price_state, freshness_tier, "
                        "last_verified_at) VALUES (:id, :v, :s, :pr, :h, :u, :amt, "
                        "'invented_state', 'live_lt_15m', :ts)"
                    ),
                    {
                        "id": offer_id,
                        "v": var_id,
                        "s": seller_id,
                        "pr": prov_id,
                        "h": "abc123",
                        "u": "https://example.invalid/item",
                        "amt": Decimal("100.00"),
                        "ts": datetime.now(UTC),
                    },
                )
        finally:
            await session.rollback()


async def test_equipment_bookings_overlap_exclusion_enforced() -> None:
    async with async_session_factory() as session:
        user_id, college_id, asset_id, b1_id, b2_id = (new_uuid7() for _ in range(5))
        t0 = datetime.now(UTC).replace(microsecond=0) + timedelta(days=1)
        t1 = t0 + timedelta(hours=2)
        t_overlap_start = t0 + timedelta(hours=1)
        t_overlap_end = t0 + timedelta(hours=3)
        try:
            await session.execute(
                text(
                    "INSERT INTO users (id, email, password_hash) VALUES (:id, :e, 'hash')"
                ),
                {"id": user_id, "e": f"u-{user_id.hex[:8]}@example.ac.in"},
            )
            await session.execute(
                text("INSERT INTO colleges (id, name, city) VALUES (:id, :n, 'Bengaluru')"),
                {"id": college_id, "n": f"College {college_id.hex[:6]}"},
            )
            await session.execute(
                text(
                    "INSERT INTO lab_assets (id, college_id, name, asset_type) "
                    "VALUES (:id, :c, 'DSO Scope', 'oscilloscope')"
                ),
                {"id": asset_id, "c": college_id},
            )
            await session.execute(
                text(
                    "INSERT INTO equipment_bookings (id, user_id, college_id, lab_asset_id, "
                    "slot_range, status) VALUES (:id, :u, :c, :a, tstzrange(:s, :e, '[)'), 'pending')"
                ),
                {"id": b1_id, "u": user_id, "c": college_id, "a": asset_id, "s": t0, "e": t1},
            )
            with pytest.raises(IntegrityError):
                await session.execute(
                    text(
                        "INSERT INTO equipment_bookings (id, user_id, college_id, lab_asset_id, "
                        "slot_range, status) VALUES (:id, :u, :c, :a, "
                        "tstzrange(:s, :e, '[)'), 'approved')"
                    ),
                    {
                        "id": b2_id,
                        "u": user_id,
                        "c": college_id,
                        "a": asset_id,
                        "s": t_overlap_start,
                        "e": t_overlap_end,
                    },
                )
        finally:
            await session.rollback()


async def test_redis_ping_and_celery_worker_roundtrip() -> None:
    ok, err = await check_redis_connection()
    assert ok is True, f"Redis ping failed: {err}"

    result = celery_ping.delay()
    payload = result.get(timeout=10)
    assert payload["status"] == "pong"
    assert "timestamp" in payload
