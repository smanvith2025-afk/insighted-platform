"""Integration, E2E, concurrency, failure-isolation & security tests for Open-World Discovery."""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal
from typing import Any

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.core.database import async_session_factory
from app.core.redis import get_redis
from app.main import app
from app.modules.discovery.models import Product, ProductVariant, SellerProductMapping
from app.modules.discovery.open_world.browser_worker import (
    BrowserExtractionError,
    BrowserExtractionPool,
    validate_browser_request_url,
)
from app.modules.discovery.open_world.extractors import ExtractedOffer
from app.modules.discovery.open_world.models import (
    DiscoveryCandidate,
    DiscoveryJob,
    DiscoverySource,
    SpecificationEvidence,
)
from app.modules.discovery.open_world.orchestrator import run_discovery_search
from app.modules.discovery.open_world.search_providers import (
    DiscoveredCandidatePayload,
    OpenIcecatAdapter,
    SourceDiscoveryBatch,
)
from app.modules.discovery.open_world.source_registry import SOURCE_PROFILES
from app.modules.pricing.models import Offer, PriceHistory, ProviderConfig, Seller


async def _public_resolver(_host: str, _port: int) -> list[str]:
    return ["93.184.216.34"]


async def _private_resolver(_host: str, _port: int) -> list[str]:
    return ["169.254.169.254"]


async def _cleanup_owd_variant_ids(variant_ids: list[str], job_ids: list[str] | None = None) -> None:
    uuids = [uuid.UUID(v) for v in variant_ids]
    j_uuids = [uuid.UUID(j) for j in (job_ids or [])]
    async with async_session_factory() as db:
        if j_uuids:
            await db.execute(delete(DiscoveryCandidate).where(DiscoveryCandidate.job_id.in_(j_uuids)))
            await db.execute(delete(DiscoveryJob).where(DiscoveryJob.id.in_(j_uuids)))
        if uuids:
            prod_ids = (
                await db.execute(select(ProductVariant.product_id).where(ProductVariant.id.in_(uuids)))
            ).scalars().all()
            await db.execute(delete(SpecificationEvidence).where(SpecificationEvidence.variant_id.in_(uuids)))
            await db.execute(delete(PriceHistory).where(PriceHistory.variant_id.in_(uuids)))
            await db.execute(delete(Offer).where(Offer.variant_id.in_(uuids)))
            await db.execute(
                delete(SellerProductMapping).where(SellerProductMapping.canonical_variant_id.in_(uuids))
            )
            await db.execute(delete(DiscoveryCandidate).where(DiscoveryCandidate.canonical_variant_id.in_(uuids)))
            await db.execute(delete(ProductVariant).where(ProductVariant.id.in_(uuids)))
            if prod_ids:
                await db.execute(delete(Product).where(Product.id.in_(prod_ids), Product.is_demo_seed.is_(False)))
        # Clean synthetic sellers created during OWD test
        await db.execute(delete(Seller).where(Seller.name.like("OWD Test%")))
        await db.commit()


class _StaticAdapter:
    def __init__(self, source_key: str, batch: SourceDiscoveryBatch) -> None:
        self.source_key = source_key
        self._batch = batch

    async def discover(self, source: Any, intent: Any) -> SourceDiscoveryBatch:
        _ = (source, intent)
        return self._batch


class _ExplodingAdapter:
    source_key = "wikidata_catalog"

    async def discover(self, source: Any, intent: Any) -> SourceDiscoveryBatch:
        _ = (source, intent)
        raise RuntimeError("Simulated upstream crash")


@pytest.mark.asyncio
async def test_e2e_open_world_discovery_price_independent_dedup_and_recommendations() -> None:
    tag = uuid.uuid4().hex[:6].upper()
    sku_priced = f"GU605MI-T{tag}"
    sku_unpriced = f"H7606WV-T{tag}"
    created_vars: list[str] = []
    created_jobs: list[str] = []
    try:
        async with async_session_factory() as db:
            # 0/11 legacy provider configs MUST stay disabled
            legacy_enabled = (
                await db.execute(select(ProviderConfig).where(ProviderConfig.is_enabled.is_(True)))
            ).scalars().all()
            assert len(legacy_enabled) == 0

            # 1. Discover an absent ₹2.5L laptop WITH a price + failing sibling source (failure isolation!)
            priced_cand = DiscoveredCandidatePayload(
                source_key="open_icecat",
                source_url=f"https://live.icecat.biz/api/?Brand=ASUS&ProductCode={sku_priced}",
                title=f"ASUS ROG Zephyrus G16 OLED {sku_priced}",
                brand="ASUS",
                model_number=sku_priced,
                sku=sku_priced,
                specifications={
                    "cpu": "Intel Core Ultra 9 185H",
                    "gpu": "RTX 4070",
                    "ram_gb": "32 GB",
                    "storage_gb": "1 TB",
                    "display_inches": "16",
                    "panel_type": "OLED",
                },
                evidence_type="open_spec_catalog",
                source_type="open_spec_catalog",
                offer=ExtractedOffer(
                    selling_price=Decimal("249990.00"),
                    currency="INR",
                    availability="in_stock",
                    seller_url=f"https://www.croma.com/offer/{sku_priced}",
                ),
                seller_name="OWD Test Retailer",
                seller_domain="www.croma.com",
            )
            priced_cand_2 = DiscoveredCandidatePayload(
                source_key="permitted_structured_web",
                source_url=f"https://www.amazon.in/dp/B0{sku_priced[-8:]}",
                title=f"ASUS ROG Zephyrus G16 OLED {sku_priced}",
                brand="ASUS",
                model_number=sku_priced,
                sku=sku_priced,
                specifications={
                    "cpu": "Intel Core Ultra 9 185H",
                    "gpu": "RTX 4070",
                    "ram_gb": "32 GB",
                    "storage_gb": "1 TB",
                    "display_inches": "16",
                    "panel_type": "OLED",
                },
                evidence_type="authorized_retailer",
                source_type="structured_web",
                offer=ExtractedOffer(
                    selling_price=Decimal("254990.00"),
                    currency="INR",
                    availability="in_stock",
                    seller_url=f"https://www.amazon.in/dp/B0{sku_priced[-8:]}",
                ),
                seller_name="OWD Test Amazon India",
                seller_domain="www.amazon.in",
            )
            res1 = await run_discovery_search(
                db,
                raw_query=f"ASUS ROG Zephyrus G16 {sku_priced} above 2 lakh",
                category="laptops-workstations",
                adapters_override={
                    "open_icecat": _StaticAdapter(
                        "open_icecat",
                        SourceDiscoveryBatch(
                            source_key="open_icecat",
                            status="succeeded",
                            candidates=[priced_cand],
                            discovered_urls=[priced_cand.source_url],
                        ),
                    ),
                    "permitted_structured_web": _StaticAdapter(
                        "permitted_structured_web",
                        SourceDiscoveryBatch(
                            source_key="permitted_structured_web",
                            status="succeeded",
                            candidates=[priced_cand_2],
                            discovered_urls=[priced_cand_2.source_url],
                        ),
                    ),
                    "wikidata_catalog": _ExplodingAdapter(),
                },
                bypass_cache=True,
            )
            await db.commit()
            created_jobs.append(res1["job_id"])
            assert res1["coverage_assessment"]["needs_external_discovery"] is True
            assert res1["status"] == "partial"  # wikidata failed, open_icecat succeeded!
            assert len(res1["initial_verified_discoveries"]) == 1
            card = res1["initial_verified_discoveries"][0]
            created_vars.append(card["variant_id"])
            assert card["model_number"] == sku_priced
            assert card["is_demo_seed"] is False
            assert card["price_inr"] == "249990.00"
            assert card["shipping_unknown"] is True  # never fabricated!
            assert card["price_state"] == "cached"  # non-realtime TTL > 15m!

            # 2. Repeat search proves deduplication + cache reuse
            res_dup = await run_discovery_search(
                db,
                raw_query=f"ASUS ROG Zephyrus G16 {sku_priced} above 2 lakh",
                category="laptops-workstations",
                adapters_override={
                    "open_icecat": _StaticAdapter(
                        "open_icecat",
                        SourceDiscoveryBatch(
                            source_key="open_icecat",
                            status="succeeded",
                            candidates=[priced_cand],
                            discovered_urls=[priced_cand.source_url],
                        ),
                    ),
                },
                bypass_cache=True,
            )
            await db.commit()
            created_jobs.append(res_dup["job_id"])
            assert res_dup["coverage_assessment"]["exact_identity_found"] is True
            assert res_dup["local_matches"][0]["variant_id"] == card["variant_id"]

            # 3. Discover an absent laptop with NO price — MUST survive cleanly!
            unpriced_cand = DiscoveredCandidatePayload(
                source_key="open_icecat",
                source_url=f"https://live.icecat.biz/api/?Brand=ASUS&ProductCode={sku_unpriced}",
                title=f"ASUS ProArt P16 OLED {sku_unpriced}",
                brand="ASUS",
                model_number=sku_unpriced,
                sku=sku_unpriced,
                specifications={
                    "cpu": "AMD Ryzen AI 9 HX 370",
                    "gpu": "RTX 4060",
                    "ram_gb": "32 GB",
                    "storage_gb": "1 TB",
                },
                evidence_type="open_spec_catalog",
                source_type="open_spec_catalog",
                offer=None,
            )
            res_u = await run_discovery_search(
                db,
                raw_query=f"ASUS ProArt P16 {sku_unpriced}",
                category="laptops-workstations",
                adapters_override={
                    "open_icecat": _StaticAdapter(
                        "open_icecat",
                        SourceDiscoveryBatch(
                            source_key="open_icecat",
                            status="succeeded",
                            candidates=[unpriced_cand],
                            discovered_urls=[unpriced_cand.source_url],
                        ),
                    ),
                },
                bypass_cache=True,
            )
            await db.commit()
            created_jobs.append(res_u["job_id"])
            assert len(res_u["initial_verified_discoveries"]) == 1
            ucard = res_u["initial_verified_discoveries"][0]
            created_vars.append(ucard["variant_id"])
            assert ucard["price_state"] == "unavailable"
            assert ucard["price_notice"] is not None

            # 4. Ambiguous candidate MUST be quarantined and excluded from recommendations
            amb_cand = DiscoveredCandidatePayload(
                source_key="permitted_structured_web",
                source_url=f"https://example.org/amb-{tag}",
                title=f"ASUS Mystery Laptop {tag}",
                brand="ASUS",
                specifications={"display_inches": "16"},
                evidence_type="visible_dom",
            )
            res_amb = await run_discovery_search(
                db,
                raw_query=f"ASUS Mystery Laptop {tag}",
                category="laptops-workstations",
                adapters_override={
                    "permitted_structured_web": _StaticAdapter(
                        "permitted_structured_web",
                        SourceDiscoveryBatch(
                            source_key="permitted_structured_web",
                            status="succeeded",
                            candidates=[amb_cand],
                        ),
                    ),
                },
                bypass_cache=True,
            )
            await db.commit()
            created_jobs.append(res_amb["job_id"])
            assert len(res_amb["initial_verified_discoveries"]) == 0

        # 5. API verification: unified recommendations + sources + job status + coverage
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            rec_r = await client.get(f"/api/v1/recommendations/products?q={sku_unpriced}")
            assert rec_r.status_code == 200
            rec_items = rec_r.json()["data"]
            assert len(rec_items) == 1
            assert rec_items[0]["model_number"] == sku_unpriced
            assert rec_items[0]["price_state"] == "unavailable"
            assert rec_items[0]["price_eligible_without_offer"] is True

            # Quarantined item must NOT appear in recommendations
            rec_amb = await client.get(f"/api/v1/recommendations/products?q=Mystery%20Laptop%20{tag}")
            assert rec_amb.status_code == 200
            assert len(rec_amb.json()["data"]) == 0

            src_r = await client.get("/api/v1/discovery/sources")
            assert src_r.status_code == 200
            assert src_r.json()["meta"]["total"] == len(SOURCE_PROFILES)
            by_key = {s["source_key"]: s for s in src_r.json()["data"]}
            assert by_key["amazon_india"]["activation_status"] == "approval_required"
            assert by_key["apple_india"]["activation_status"] == "enabled"
            assert by_key["microsoft_surface_in"]["activation_status"] == "restricted"
            assert by_key["notebookcheck_catalog"]["activation_status"] == "disabled"
            assert by_key["vishal_peripherals_in"]["activation_status"] == "disabled"
            assert by_key["tavily_search_api"]["activation_status"] == "enabled"
            assert by_key["serpapi_shopping_in"]["activation_status"] == "enabled"
            assert by_key["serper_shopping_in"]["activation_status"] == "enabled"
            assert by_key["exa_search_api"]["activation_status"] == "enabled"
            assert by_key["open_icecat"]["activation_status"] == "enabled"

            job_r = await client.get(f"/api/v1/discovery/jobs/{created_jobs[0]}")
            assert job_r.status_code == 200
            assert job_r.json()["data"]["canonical_products_created"] == 1
            assert len(job_r.json()["data"]["failures"]) >= 1

            jres_r = await client.get(f"/api/v1/discovery/jobs/{created_jobs[0]}/results")
            assert jres_r.status_code == 200
            assert jres_r.json()["meta"]["total"] == 1

            cov_r = await client.get("/api/v1/discovery/coverage")
            assert cov_r.status_code == 200
            assert cov_r.json()["data"]["active_offer_price_tiers_inr"]["above_200k"] >= 1
    finally:
        await _cleanup_owd_variant_ids(created_vars, created_jobs)
        r = get_redis()
        keys = [k async for k in r.scan_iter(match="cache:owd:*")]
        if keys:
            await r.delete(*keys)


@pytest.mark.asyncio
async def test_concurrent_discovery_prevents_duplicate_canonical_records() -> None:
    sku = f"83DE002X-{uuid.uuid4().hex[:6].upper()}"
    cand = DiscoveredCandidatePayload(
        source_key="open_icecat",
        source_url=f"https://live.icecat.biz/api/?Brand=Lenovo&ProductCode={sku}",
        title=f"Lenovo Legion Pro 7i {sku}",
        brand="Lenovo",
        model_number=sku,
        sku=sku,
        specifications={"cpu": "i9-14900HX", "gpu": "RTX 4080", "ram_gb": "32 GB", "storage_gb": "1 TB"},
        evidence_type="open_spec_catalog",
    )

    async def _worker() -> dict[str, Any]:
        async with async_session_factory() as db:
            res = await run_discovery_search(
                db,
                raw_query=f"Lenovo Legion {sku}",
                adapters_override={
                    "open_icecat": _StaticAdapter(
                        "open_icecat",
                        SourceDiscoveryBatch(
                            source_key="open_icecat",
                            status="succeeded",
                            candidates=[cand],
                        ),
                    ),
                },
                bypass_cache=True,
            )
            await db.commit()
            return res

    r1, r2 = await asyncio.gather(_worker(), _worker())
    created_jobs = [r1["job_id"], r2["job_id"]]
    try:
        async with async_session_factory() as db:
            variants = (
                await db.execute(select(ProductVariant).where(ProductVariant.model_number == sku))
            ).scalars().all()
            assert len(variants) == 1
            var_ids = [str(variants[0].id)]
    finally:
        await _cleanup_owd_variant_ids(var_ids, created_jobs)


@pytest.mark.asyncio
async def test_ssrf_guards_in_browser_worker_and_open_icecat_mock() -> None:
    # Private/cloud-metadata IP MUST be blocked in Playwright pre-navigation guard
    with pytest.raises(BrowserExtractionError) as exc_info:
        await validate_browser_request_url(
            "https://live.icecat.biz/test",
            allowed_hosts=("live.icecat.biz",),
            resolver=_private_resolver,
        )
    assert exc_info.value.classification == "ssrf_blocked"

    # Disallowed host MUST be blocked
    with pytest.raises(BrowserExtractionError):
        await validate_browser_request_url(
            "https://evil.invalid/exploit",
            allowed_hosts=("live.icecat.biz",),
            resolver=_public_resolver,
        )

    # Browser pool health check works cleanly without Antigravity
    pool = BrowserExtractionPool(max_concurrency=1, timeout_seconds=5.0)
    hc = await pool.health_check()
    assert "playwright_installed" in hc
    assert hc["max_concurrency"] == 1

    # Mocked OpenIcecatAdapter via SafeHttpClient
    def _ok_icecat(_req: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "data": {
                    "GeneralInfo": {
                        "IcecatId": 999,
                        "Title": "Dell XPS 16 9640",
                        "Brand": "Dell",
                        "BrandPartCode": "OXR9640TEST",
                    },
                    "FeaturesGroups": [
                        {
                            "Features": [
                                {
                                    "Feature": {"Name": {"Value": "Processor model"}},
                                    "PresentationValue": "Ultra 9 185H",
                                },
                                {
                                    "Feature": {"Name": {"Value": "Internal memory"}},
                                    "PresentationValue": "32 GB",
                                },
                            ]
                        }
                    ],
                }
            },
        )

    from app.modules.discovery.open_world.query_understanding import understand_query

    adapter = OpenIcecatAdapter(
        transport=httpx.MockTransport(_ok_icecat),
        resolver=_public_resolver,
    )
    async with async_session_factory() as db:
        src = (
            await db.execute(select(DiscoverySource).where(DiscoverySource.source_key == "open_icecat"))
        ).scalar_one_or_none()
        if src is None:
            from app.modules.discovery.open_world.source_registry import seed_discovery_sources

            await seed_discovery_sources(db)
            await db.commit()
            src = (
                await db.execute(select(DiscoverySource).where(DiscoverySource.source_key == "open_icecat"))
            ).scalar_one()
        batch = await adapter.discover(src, understand_query("Dell XPS 16 OXR9640-TEST"))
        assert batch.status == "succeeded"
        assert len(batch.candidates) == 1
        assert batch.candidates[0].model_number == "OXR9640TEST"
