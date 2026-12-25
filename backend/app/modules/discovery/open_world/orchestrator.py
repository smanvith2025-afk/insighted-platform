"""Real-time Open-World Discovery Orchestrator with failure isolation, caching & observability."""

from __future__ import annotations

import asyncio
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_uuid7
from app.core.redis import get_redis
from app.modules.discovery.models import Brand, Product, ProductVariant
from app.modules.discovery.open_world.identity_and_evidence import resolve_and_verify_candidate
from app.modules.discovery.open_world.integrator import format_canonical_card, integrate_candidate
from app.modules.discovery.open_world.models import DiscoveryCandidate, DiscoveryJob, DiscoverySource
from app.modules.discovery.open_world.query_understanding import DiscoveryIntent, understand_query
from app.modules.discovery.open_world.search_providers import (
    OpenWorldSourceAdapter,
    RestrictedSourceStubAdapter,
    SourceDiscoveryBatch,
    build_default_open_world_adapters,
)
from app.modules.discovery.open_world.source_registry import seed_discovery_sources
from app.modules.pricing.models import Offer
from app.modules.specifications.models import ProductSpecification

logger = structlog.get_logger(__name__)

_QUERY_CACHE_TTL = 1800  # 30 minutes
_NEGATIVE_CACHE_TTL = 300  # 5 minutes
_METRIC_PREFIX = "metrics:owd:"


async def _incr_metric(name: str, amount: int = 1) -> None:
    try:
        r = get_redis()
        await r.incrby(f"{_METRIC_PREFIX}{name}", amount)
    except Exception:
        pass


async def get_observability_metrics() -> dict[str, Any]:
    """Read operational Open-World Discovery counters from Redis safely."""
    keys = (
        "requests",
        "local_hits",
        "owd_triggers",
        "urls_discovered",
        "candidates_extracted",
        "candidates_verified",
        "candidates_quarantined",
        "products_created",
        "existing_matched",
        "duplicates",
        "source_failures",
        "browser_failures",
        "price_enriched",
        "cache_hits",
    )
    out: dict[str, int] = {k: 0 for k in keys}
    try:
        r = get_redis()
        vals = await r.mget([f"{_METRIC_PREFIX}{k}" for k in keys])
        for k, v in zip(keys, vals, strict=True):
            out[k] = int(v) if v is not None else 0
    except Exception:
        pass
    total_reqs = max(1, out["requests"])
    return {
        **out,
        "cache_hit_rate": round(out["cache_hits"] / total_reqs, 4),
    }


@dataclass(frozen=True)
class CoverageAssessment:
    needs_external_discovery: bool
    local_match_count: int
    exact_identity_found: bool
    gap_reasons: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "needs_external_discovery": self.needs_external_discovery,
            "local_match_count": self.local_match_count,
            "exact_identity_found": self.exact_identity_found,
            "gap_reasons": list(self.gap_reasons),
        }


async def find_local_matches(
    db: AsyncSession,
    intent: DiscoveryIntent,
    *,
    limit: int = 20,
) -> tuple[list[dict[str, Any]], bool]:
    """Search existing canonical catalogue (products + variants + specs + best offer)."""
    exact_found = False
    variants: list[ProductVariant] = []

    if intent.sku or intent.model_number:
        target = (intent.sku or intent.model_number or "").upper()
        exact_rows = (
            await db.execute(
                select(ProductVariant)
                .join(Product, Product.id == ProductVariant.product_id)
                .where(
                    Product.is_active.is_(True),
                    Product.deleted_at.is_(None),
                    (func.upper(ProductVariant.mpn_or_isbn) == target)
                    | (func.upper(ProductVariant.model_number) == target),
                )
                .limit(limit)
            )
        ).scalars().all()
        if exact_rows:
            exact_found = True
            variants.extend(exact_rows)

    if len(variants) < limit:
        existing_ids = {v.id for v in variants}
        stmt = (
            select(ProductVariant)
            .join(Product, Product.id == ProductVariant.product_id)
            .outerjoin(Brand, Brand.id == Product.brand_id)
            .where(Product.is_active.is_(True), Product.deleted_at.is_(None))
        )
        if intent.brand:
            stmt = stmt.where(func.lower(Brand.name) == intent.brand.lower())
        tokens = [
            tok
            for tok in intent.normalized_query.split()
            if len(tok) >= 3 and tok not in {"laptop", "india", "under", "above", "with", "for"}
        ]
        for tok in tokens[:3]:
            stmt = stmt.where(func.lower(Product.title).contains(tok))
        rows = (await db.execute(stmt.limit(limit))).scalars().all()
        for r in rows:
            if r.id not in existing_ids:
                variants.append(r)
                existing_ids.add(r.id)

    cards = await _hydrate_variant_cards(db, variants[:limit])
    return cards, exact_found


async def _hydrate_variant_cards(
    db: AsyncSession,
    variants: list[ProductVariant],
) -> list[dict[str, Any]]:
    if not variants:
        return []
    var_ids = [v.id for v in variants]
    prod_ids = list({v.product_id for v in variants})
    prods = {
        p.id: p for p in (await db.execute(select(Product).where(Product.id.in_(prod_ids)))).scalars().all()
    }
    brand_ids = list({p.brand_id for p in prods.values() if p.brand_id is not None})
    brands = (
        {b.id: b for b in (await db.execute(select(Brand).where(Brand.id.in_(brand_ids)))).scalars().all()}
        if brand_ids
        else {}
    )
    specs_by_var: dict[uuid.UUID, list[ProductSpecification]] = {vid: [] for vid in var_ids}
    for sp in (
        await db.execute(select(ProductSpecification).where(ProductSpecification.variant_id.in_(var_ids)))
    ).scalars().all():
        specs_by_var[sp.variant_id].append(sp)
    best_offer_by_var: dict[uuid.UUID, Offer] = {}
    for off in (
        await db.execute(
            select(Offer)
            .where(
                Offer.variant_id.in_(var_ids),
                Offer.is_active.is_(True),
                Offer.anomaly_flagged.is_(False),
                Offer.item_condition == "new",
            )
            .order_by(Offer.current_price.asc())
        )
    ).scalars().all():
        best_offer_by_var.setdefault(off.variant_id, off)

    cards: list[dict[str, Any]] = []
    for var in variants:
        prod = prods.get(var.product_id)
        if prod is None:
            continue
        brand = brands.get(prod.brand_id) if prod.brand_id else None
        cards.append(
            format_canonical_card(
                prod,
                var,
                brand,
                specs_by_var.get(var.id, []),
                best_offer_by_var.get(var.id),
            )
        )
    return cards


def assess_catalogue_coverage(
    intent: DiscoveryIntent,
    local_cards: list[dict[str, Any]],
    *,
    exact_identity_found: bool,
) -> CoverageAssessment:
    """Decide whether local catalogue satisfies the query or external discovery must run."""
    reasons: list[str] = []
    if (intent.sku or intent.model_number) and not exact_identity_found:
        reasons.append("exact_model_missing")
    if not local_cards:
        reasons.append("no_local_matches")
    elif len(local_cards) < 3 and not exact_identity_found:
        reasons.append("insufficient_variant_coverage")
    if local_cards and all(len(c.get("specifications") or []) < 2 for c in local_cards):
        reasons.append("incomplete_specifications")
    if intent.budget_min_inr is not None and intent.budget_min_inr >= Decimal("200000"):
        has_high_tier = any(
            c.get("price_inr") is not None and Decimal(c["price_inr"]) >= Decimal("200000")
            for c in local_cards
        )
        if not has_high_tier and not exact_identity_found:
            reasons.append("premium_tier_coverage_gap")
    return CoverageAssessment(
        needs_external_discovery=bool(reasons),
        local_match_count=len(local_cards),
        exact_identity_found=exact_identity_found,
        gap_reasons=tuple(reasons),
    )


def select_sources_for_intent(
    sources: list[DiscoverySource],
    intent: DiscoveryIntent,
    adapters: dict[str, OpenWorldSourceAdapter],
) -> tuple[list[tuple[DiscoverySource, OpenWorldSourceAdapter]], list[dict[str, Any]]]:
    """Choose relevant permitted sources; explicitly record restricted/approval-required gaps."""
    runnable: list[tuple[DiscoverySource, OpenWorldSourceAdapter]] = []
    skipped: list[dict[str, Any]] = []

    brand_lower = (intent.brand or "").lower()
    for src in sources:
        if src.activation_status in {"restricted", "approval_required", "disabled"}:
            # Record brand-relevant or marketplace gaps transparently
            if (
                src.source_category in {"marketplace", "retailer", "search_index"}
                or (brand_lower and brand_lower in src.source_key.lower())
            ):
                skipped.append(
                    {
                        "source_key": src.source_key,
                        "status": src.activation_status,
                        "failure_classification": (
                            "access_prohibited"
                            if src.activation_status == "restricted"
                            else src.activation_status
                        ),
                        "reason": src.notes or f"Source is {src.activation_status}.",
                    }
                )
            continue

        adapter = adapters.get(src.source_key)
        if adapter is None:
            adapter = RestrictedSourceStubAdapter(
                src.source_key,
                status="source_unavailable",
                reason="No adapter registered for enabled source.",
            )
        runnable.append((src, adapter))

    return runnable, skipped


async def run_discovery_search(
    db: AsyncSession,
    *,
    raw_query: str,
    category: str | None = None,
    budget_min_inr: Decimal | None = None,
    budget_max_inr: Decimal | None = None,
    currency: str = "INR",
    market: str = "IN",
    filters: dict[str, Any] | None = None,
    trigger_external: bool = True,
    requested_by_user_id: uuid.UUID | None = None,
    adapters_override: dict[str, OpenWorldSourceAdapter] | None = None,
    per_source_timeout_seconds: float = 10.0,
    bypass_cache: bool = False,
) -> dict[str, Any]:
    """Execute end-to-end real-time Open-World Product Discovery workflow."""
    await _incr_metric("requests")
    await seed_discovery_sources(db)

    intent = understand_query(
        raw_query,
        category=category,
        budget_min_inr=budget_min_inr,
        budget_max_inr=budget_max_inr,
        currency=currency,
        market=market,
        filters=filters,
    )
    local_cards, exact_found = await find_local_matches(db, intent, limit=20)
    if local_cards:
        await _incr_metric("local_hits")

    coverage = assess_catalogue_coverage(intent, local_cards, exact_identity_found=exact_found)
    now = datetime.now(UTC)

    # Check normalized query cache (never claims cached results are live prices)
    cache_key = f"cache:owd:query:{intent.query_hash}"
    cache_hit = False
    cached_payload: dict[str, Any] | None = None
    if not bypass_cache and coverage.needs_external_discovery and trigger_external:
        try:
            raw_cached = await get_redis().get(cache_key)
            if raw_cached:
                cached_payload = json.loads(raw_cached)
                cache_hit = True
                await _incr_metric("cache_hits")
        except Exception:
            pass

    job = DiscoveryJob(
        id=new_uuid7(),
        requested_by_user_id=requested_by_user_id,
        raw_query=intent.raw_query,
        normalized_query=intent.normalized_query,
        query_hash=intent.query_hash,
        parsed_intent_json=intent.to_dict(),
        category_slug=intent.category_slug,
        market=intent.market,
        status=(
            "running"
            if (coverage.needs_external_discovery and trigger_external and not cache_hit)
            else "completed"
        ),
        coverage_assessment_json=coverage.to_dict(),
        local_match_count=len(local_cards),
        cache_hit=cache_hit,
        started_at=now,
        created_at=now,
        updated_at=now,
    )
    db.add(job)
    await db.flush()

    if cache_hit and cached_payload is not None:
        job.status = "completed"
        job.finished_at = now
        job.sources_attempted_json = cached_payload.get("sources_attempted", [])
        job.candidates_discovered = int(cached_payload.get("candidates_discovered", 0))
        job.candidates_verified = int(cached_payload.get("candidates_verified", 0))
        await db.flush()
        # Re-hydrate canonical cards cleanly from DB so price_state stays honest
        fresh_cards, _ = await find_local_matches(db, intent, limit=20)
        return {
            "job_id": str(job.id),
            "status": job.status,
            "cache_hit": True,
            "query_intent": intent.to_dict(),
            "coverage_assessment": coverage.to_dict(),
            "local_matches": fresh_cards,
            "initial_verified_discoveries": [],
            "source_status_summary": job.sources_attempted_json,
        }

    if not coverage.needs_external_discovery or not trigger_external:
        job.status = "completed"
        job.finished_at = now
        await db.flush()
        return {
            "job_id": str(job.id),
            "status": job.status,
            "cache_hit": False,
            "query_intent": intent.to_dict(),
            "coverage_assessment": coverage.to_dict(),
            "local_matches": local_cards,
            "initial_verified_discoveries": [],
            "source_status_summary": [],
        }

    # Execute parallel source discovery with strict failure isolation
    await _incr_metric("owd_triggers")
    all_sources = (await db.execute(select(DiscoverySource))).scalars().all()
    adapters = adapters_override if adapters_override is not None else build_default_open_world_adapters()
    runnable, skipped_statuses = select_sources_for_intent(list(all_sources), intent, adapters)

    async def _run_one(
        src: DiscoverySource,
        adapter: OpenWorldSourceAdapter,
    ) -> tuple[DiscoverySource, SourceDiscoveryBatch]:
        try:
            batch = await asyncio.wait_for(
                adapter.discover(src, intent),
                timeout=per_source_timeout_seconds,
            )
            return src, batch
        except TimeoutError:
            return src, SourceDiscoveryBatch(
                source_key=src.source_key,
                status="source_unavailable",
                failure_classification="timeout",
                reason=f"Source exceeded {per_source_timeout_seconds}s timeout.",
            )
        except Exception as exc:
            return src, SourceDiscoveryBatch(
                source_key=src.source_key,
                status="extraction_failed",
                failure_classification="extraction_failed",
                reason=type(exc).__name__,
            )

    raw_results = await asyncio.gather(*(_run_one(s, a) for s, a in runnable), return_exceptions=False)

    sources_summary: list[dict[str, Any]] = list(skipped_statuses)
    verified_variant_ids: list[uuid.UUID] = []
    seen_var_ids: set[uuid.UUID] = set()
    total_cost = Decimal("0.000000")
    any_failed = False
    any_succeeded = False

    for src, batch in raw_results:
        total_cost += batch.estimated_cost_usd
        sources_summary.append(
            {
                "source_key": src.source_key,
                "status": batch.status,
                "failure_classification": batch.failure_classification,
                "reason": batch.reason,
                "urls_discovered": len(batch.discovered_urls),
                "candidates_extracted": len(batch.candidates),
                "latency_ms": batch.latency_ms,
                "estimated_cost_usd": str(batch.estimated_cost_usd),
                "browser_used": batch.browser_used,
            }
        )
        if batch.discovered_urls:
            await _incr_metric("urls_discovered", len(batch.discovered_urls))
        if batch.browser_failed:
            await _incr_metric("browser_failures")

        if batch.status == "succeeded":
            any_succeeded = True
            src.last_success_at = now
            src.health_status = "healthy"
        elif batch.status in {"source_unavailable", "extraction_failed", "access_prohibited"}:
            any_failed = True
            await _incr_metric("source_failures")
            src.last_failure_at = now
            src.last_failure_reason = batch.reason
            if batch.status == "source_unavailable":
                src.health_status = "degraded"

        job.candidates_discovered += len(batch.candidates)
        if batch.candidates:
            await _incr_metric("candidates_extracted", len(batch.candidates))

        for cand_payload in batch.candidates:
            resolution = resolve_and_verify_candidate(cand_payload)
            outcome = await integrate_candidate(
                db,
                job_id=job.id,
                source=src,
                payload=cand_payload,
                resolution=resolution,
                discovery_query=intent.raw_query,
            )
            if outcome.lifecycle_state == "integrated":
                job.candidates_verified += 1
                await _incr_metric("candidates_verified")
                if outcome.created_new_product:
                    job.canonical_products_created += 1
                    await _incr_metric("products_created")
                if outcome.canonical_variant_id is not None:
                    job.canonical_variants_matched += 1
                    await _incr_metric("existing_matched")
                    if outcome.canonical_variant_id not in seen_var_ids:
                        verified_variant_ids.append(outcome.canonical_variant_id)
                        seen_var_ids.add(outcome.canonical_variant_id)
            elif outcome.lifecycle_state == "duplicate":
                await _incr_metric("duplicates")
                if outcome.canonical_variant_id is not None and outcome.canonical_variant_id not in seen_var_ids:
                    verified_variant_ids.append(outcome.canonical_variant_id)
                    seen_var_ids.add(outcome.canonical_variant_id)
            elif outcome.lifecycle_state == "quarantined":
                job.candidates_quarantined += 1
                await _incr_metric("candidates_quarantined")
            elif outcome.lifecycle_state == "rejected":
                job.candidates_rejected += 1

            if outcome.offer_enriched:
                job.offers_enriched += 1
                await _incr_metric("price_enriched")

    job.sources_attempted_json = sources_summary
    job.estimated_cost_usd = total_cost
    job.finished_at = datetime.now(UTC)
    if any_succeeded and any_failed:
        job.status = "partial"
    elif any_succeeded or job.candidates_discovered > 0:
        job.status = "completed"
    elif any_failed:
        job.status = "partial" if local_cards else "failed"
    else:
        job.status = "completed"
    await db.flush()

    new_variants = (
        (await db.execute(select(ProductVariant).where(ProductVariant.id.in_(verified_variant_ids))))
        .scalars()
        .all()
        if verified_variant_ids
        else []
    )
    new_cards = await _hydrate_variant_cards(db, list(new_variants))

    # Populate bounded query cache (negative cache shorter when 0 discovered)
    try:
        ttl = _QUERY_CACHE_TTL if new_cards else _NEGATIVE_CACHE_TTL
        await get_redis().set(
            cache_key,
            json.dumps(
                {
                    "sources_attempted": sources_summary,
                    "candidates_discovered": job.candidates_discovered,
                    "candidates_verified": job.candidates_verified,
                }
            ),
            ex=ttl,
        )
    except Exception:
        pass

    logger.info(
        "open_world_discovery_completed",
        job_id=str(job.id),
        status=job.status,
        local_matches=len(local_cards),
        candidates_discovered=job.candidates_discovered,
        candidates_verified=job.candidates_verified,
        candidates_quarantined=job.candidates_quarantined,
        products_created=job.canonical_products_created,
        offers_enriched=job.offers_enriched,
    )

    return {
        "job_id": str(job.id),
        "status": job.status,
        "cache_hit": False,
        "query_intent": intent.to_dict(),
        "coverage_assessment": coverage.to_dict(),
        "local_matches": local_cards,
        "initial_verified_discoveries": new_cards,
        "source_status_summary": sources_summary,
    }


async def get_job_results(
    db: AsyncSession,
    job: DiscoveryJob,
    *,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[dict[str, Any]], int]:
    """Return unified verified canonical products for a job (zero quarantined/rejected)."""
    cands = (
        await db.execute(
            select(DiscoveryCandidate).where(
                DiscoveryCandidate.job_id == job.id,
                DiscoveryCandidate.lifecycle_state.in_(("integrated", "duplicate")),
                DiscoveryCandidate.canonical_variant_id.is_not(None),
            )
        )
    ).scalars().all()
    var_ids: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    for c in cands:
        if c.canonical_variant_id and c.canonical_variant_id not in seen:
            var_ids.append(c.canonical_variant_id)
            seen.add(c.canonical_variant_id)

    variants = (
        list(
            (await db.execute(select(ProductVariant).where(ProductVariant.id.in_(var_ids))))
            .scalars()
            .all()
        )
        if var_ids
        else []
    )
    cards = await _hydrate_variant_cards(db, variants)
    total = len(cards)
    start = (page - 1) * page_size
    return cards[start : start + page_size], total
