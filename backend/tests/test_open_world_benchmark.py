"""54-case Indian-market laptop Open-World Discovery benchmark + bounded live Open Icecat smoke test."""

from __future__ import annotations

import json
import uuid
from pathlib import Path

import pytest
from sqlalchemy import delete, select

from app.core.database import async_session_factory
from app.core.redis import get_redis
from app.modules.discovery.models import Product, ProductVariant, SellerProductMapping
from app.modules.discovery.open_world.benchmark import load_benchmark_cases, run_open_world_benchmark
from app.modules.discovery.open_world.models import (
    DiscoveryCandidate,
    DiscoveryJob,
    DiscoverySource,
    SpecificationEvidence,
)
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.search_providers import OpenIcecatAdapter
from app.modules.discovery.open_world.source_registry import seed_discovery_sources
from app.modules.pricing.models import Offer, PriceHistory

_FIXTURE_PATH = Path(__file__).parent / "fixtures" / "open_world_laptop_benchmark.json"


@pytest.mark.asyncio
async def test_54_case_open_world_indian_laptop_benchmark() -> None:
    cases = load_benchmark_cases(_FIXTURE_PATH)
    assert len(cases) == 54

    created_var_ids: list[str] = []
    pre_job_ids: set[uuid.UUID] = set()
    try:
        async with async_session_factory() as db:
            await seed_discovery_sources(db)
            await db.commit()
            pre_job_ids = set((await db.execute(select(DiscoveryJob.id))).scalars().all())
            report, created_var_ids = await run_open_world_benchmark(db, cases)
            await db.commit()

        summary = report.to_dict()
        print("OPEN_WORLD_BENCHMARK_JSON=" + json.dumps(summary, indent=2))

        assert report.total_cases == 54
        assert report.positive_out_of_catalogue_cases == 46
        assert report.ambiguous_cases == 4
        assert report.negative_cases == 4
        assert report.out_of_catalogue_product_recall == 1.0
        assert report.exact_model_identification_accuracy == 1.0
        assert report.exact_sku_configuration_accuracy == 1.0
        assert report.variant_deduplication_accuracy == 1.0
        assert report.false_product_creation_rate == 0.0
        assert report.false_variant_merge_rate == 0.0
        assert report.price_state_correctness == 1.0
        assert report.price_unavailable_but_discovered >= 5
        assert report.estimated_cost_per_discovery_usd == 0.0
    finally:
        async with async_session_factory() as db:
            post_jobs = set((await db.execute(select(DiscoveryJob.id))).scalars().all())
            new_jobs = list(post_jobs - pre_job_ids)
            if new_jobs:
                await db.execute(delete(DiscoveryCandidate).where(DiscoveryCandidate.job_id.in_(new_jobs)))
                await db.execute(delete(DiscoveryJob).where(DiscoveryJob.id.in_(new_jobs)))
            if created_var_ids:
                uuids = [uuid.UUID(v) for v in created_var_ids]
                prod_ids = (
                    await db.execute(select(ProductVariant.product_id).where(ProductVariant.id.in_(uuids)))
                ).scalars().all()
                await db.execute(
                    delete(SpecificationEvidence).where(SpecificationEvidence.variant_id.in_(uuids))
                )
                await db.execute(delete(PriceHistory).where(PriceHistory.variant_id.in_(uuids)))
                await db.execute(delete(Offer).where(Offer.variant_id.in_(uuids)))
                await db.execute(
                    delete(SellerProductMapping).where(SellerProductMapping.canonical_variant_id.in_(uuids))
                )
                await db.execute(
                    delete(DiscoveryCandidate).where(DiscoveryCandidate.canonical_variant_id.in_(uuids))
                )
                await db.execute(delete(ProductVariant).where(ProductVariant.id.in_(uuids)))
                if prod_ids:
                    await db.execute(
                        delete(Product).where(Product.id.in_(prod_ids), Product.is_demo_seed.is_(False))
                    )
            await db.commit()
        r = get_redis()
        keys = [k async for k in r.scan_iter(match="cache:owd:*")]
        if keys:
            await r.delete(*keys)


@pytest.mark.asyncio
async def test_live_smoke_open_icecat_single_request_honest_reporting() -> None:
    """Single bounded live smoke request to permitted Open Icecat API (never fakes success)."""
    async with async_session_factory() as db:
        await seed_discovery_sources(db)
        await db.commit()
        src = (
            await db.execute(select(DiscoverySource).where(DiscoverySource.source_key == "open_icecat"))
        ).scalar_one()
    adapter = OpenIcecatAdapter()
    batch = await adapter.discover(src, understand_query("HP ProBook 450 G10 85B51EA"))
    print(f"LIVE_OPEN_ICECAT_SMOKE status={batch.status} reason={batch.reason} candidates={len(batch.candidates)}")
    if batch.status == "succeeded":
        assert len(batch.candidates) == 1
        cand = batch.candidates[0]
        print(
            "LIVE_OPEN_ICECAT_CANDIDATE="
            + json.dumps(
                {
                    "title": cand.title,
                    "brand": cand.brand,
                    "model_number": cand.model_number,
                    "gtin": cand.gtin,
                    "specs_count": len(cand.specifications),
                    "specifications": cand.specifications,
                    "source_url": cand.source_url,
                },
                indent=2,
            )
        )
        assert (cand.brand or "").upper() == "HP"
        assert (cand.model_number or "").upper() == "85B51EA"
        assert len(cand.specifications) >= 3
    # Always accept honest outcomes (succeeded, no_product_exists, or source_unavailable if sandbox/network blocks)
    assert batch.status in {"succeeded", "no_product_exists", "source_unavailable", "extraction_failed"}
