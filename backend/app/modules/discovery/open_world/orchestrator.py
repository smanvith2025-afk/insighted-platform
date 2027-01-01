"""Real-time Open-World Discovery Orchestrator with failure isolation, caching & observability."""

from __future__ import annotations

import asyncio
import contextlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import structlog
from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_uuid7
from app.core.redis import get_redis
from app.modules.discovery.models import Brand, Product, ProductCategory, ProductVariant
from app.modules.discovery.open_world.budget_proximity import (
    assess_budget_proximity,
    derive_price_unavailable_reason,
)
from app.modules.discovery.open_world.identity_and_evidence import resolve_and_verify_candidate
from app.modules.discovery.open_world.integrator import format_canonical_card, integrate_candidate
from app.modules.discovery.open_world.models import DiscoveryCandidate, DiscoveryJob, DiscoverySource
from app.modules.discovery.open_world.notebookcheck_price import (
    classify_offer_provenance,
    find_verified_price_consensus,
    is_international_reference_offer,
    is_plausible_laptop_price_inr,
    select_best_offer_with_provenance,
)
from app.modules.discovery.open_world.query_understanding import DiscoveryIntent, understand_query
from app.modules.discovery.open_world.ranking import (
    build_benchmarks_summary,
    compute_intent_weights,
    score_and_annotate_card as _brand_neutral_score,
    select_best_recommendation as _select_best_recommendation,
    sort_and_group_cards as _sort_and_group_cards,
)
from app.modules.discovery.open_world.search_providers import (
    OpenWorldSourceAdapter,
    RestrictedSourceStubAdapter,
    SourceDiscoveryBatch,
    build_default_open_world_adapters,
)
from app.modules.discovery.open_world.source_registry import seed_discovery_sources
from app.modules.discovery.open_world.source_trust import classify_source_trust
from app.modules.pricing.models import Offer, Seller
from app.modules.reviews.models import (
    BenchmarkMeasurement,
    ProfessionalReview,
    Review,
    ReviewTopicSentiment,
)
from app.modules.specifications.models import ProductSpecification, SourceProvenance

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


_DESCRIPTOR_STOP = frozenset(
    {
        "show", "me", "find", "give", "best", "good", "great", "nice", "need", "want", "looking",
        "for", "with", "and", "or", "the", "that", "which", "oriented", "friendly", "under", "below",
        "above", "over", "budget", "laptop", "laptops", "notebook", "notebooks", "lakh", "lakhs",
        "lac", "lacs", "rupees", "inr", "india", "indian", "light", "weight", "lightweight",
        "display", "screen", "programming", "coding", "gaming", "student", "students", "oled",
        "battery", "life", "long", "quiet", "cool", "powerful", "performance", "video", "editing",
        "simulations", "simulation", "upgradeable", "upgradable", "portable", "thin", "slim",
        "all", "round", "all-round", "cse", "excellent", "quality", "workloads", "workload",
        "development", "dev", "better", "higher", "engineering",
    }
)


def _fmt_inr(val: Decimal) -> str:
    """Format an INR amount using Indian digit grouping (e.g., 200000 -> ₹2,00,000)."""
    n = int(val)
    sign = "-" if n < 0 else ""
    s = str(abs(n))
    if len(s) <= 3:
        return f"{sign}₹{s}"
    last3 = s[-3:]
    rest = s[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return f"{sign}₹{','.join(groups)},{last3}"


def _build_budget_resolution(intent: DiscoveryIntent) -> dict[str, Any]:
    applied_max = intent.budget_max_inr
    q_max = intent.query_budget_max_inr
    has_conflict = bool(
        intent.budget_source == "explicit_input"
        and q_max is not None
        and applied_max is not None
        and q_max != applied_max
    )
    if has_conflict and applied_max is not None and q_max is not None:
        explanation = (
            f"Using your budget input ({_fmt_inr(applied_max)}) instead of the "
            f"{_fmt_inr(q_max)} mentioned in your search text."
        )
    elif intent.budget_source == "explicit_input" and applied_max is not None:
        explanation = f"Filtering known prices up to {_fmt_inr(applied_max)}. Unpriced items stay visible."
    elif intent.budget_source == "query_extracted" and applied_max is not None:
        explanation = (
            f"Detected budget cap of {_fmt_inr(applied_max)} from your search. "
            "Unpriced items stay visible so you do not miss good matches."
        )
    else:
        explanation = "No budget limit applied — showing matches across all price points."
    return {
        "applied_max_inr": str(applied_max) if applied_max is not None else None,
        "applied_min_inr": str(intent.budget_min_inr) if intent.budget_min_inr is not None else None,
        "query_extracted_max_inr": str(q_max) if q_max is not None else None,
        "source": intent.budget_source,
        "conflict": has_conflict,
        "explanation": explanation,
    }


def _score_and_annotate_card(
    card: dict[str, Any],
    intent: DiscoveryIntent,
    *,
    is_exact_sku: bool,
) -> tuple[dict[str, Any], float, float, float]:
    """Delegate scoring to brand-neutral MCDA engine with separate evidence confidence."""
    return _brand_neutral_score(card, intent, is_exact_sku=is_exact_sku)


def _sort_unified_cards(
    cards: list[dict[str, Any]],
    sort_by: str,
    *,
    group_by_family: bool = True,
    max_per_brand_top: int | None = 2,
) -> list[dict[str, Any]]:
    return _sort_and_group_cards(
        cards,
        sort_by,
        group_by_family=group_by_family,
        max_per_brand_top=max_per_brand_top,
    )


async def retrieve_local_candidates(
    db: AsyncSession,
    intent: DiscoveryIntent,
    *,
    limit: int = 250,
) -> tuple[list[dict[str, Any]], set[uuid.UUID], bool]:
    """Retrieve unranked canonical local candidates WITHOUT pre-scoring or pre-sorting."""
    exact_found = False
    exact_ids: set[uuid.UUID] = set()
    variants: list[ProductVariant] = []
    seen_ids: set[uuid.UUID] = set()

    if intent.sku or intent.model_number:
        target = (intent.sku or intent.model_number or "").upper()
        exact_stmt = (
            select(ProductVariant)
            .join(Product, Product.id == ProductVariant.product_id)
            .join(ProductCategory, ProductCategory.id == Product.category_id)
            .where(
                Product.is_active.is_(True),
                Product.deleted_at.is_(None),
                (func.upper(ProductVariant.mpn_or_isbn) == target)
                | (func.upper(ProductVariant.model_number) == target),
            )
            .limit(limit)
        )
        if intent.category_slug:
            exact_stmt = exact_stmt.where(ProductCategory.slug == intent.category_slug)
        exact_rows = (await db.execute(exact_stmt)).scalars().all()
        if exact_rows:
            exact_found = True
            for r in exact_rows:
                exact_ids.add(r.id)
                if r.id not in seen_ids:
                    variants.append(r)
                    seen_ids.add(r.id)

    # Semantic retrieval: category OR brand OR non-filler tokens (no brittle AND across adjectives)
    stmt = (
        select(ProductVariant)
        .join(Product, Product.id == ProductVariant.product_id)
        .join(ProductCategory, ProductCategory.id == Product.category_id)
        .outerjoin(Brand, Brand.id == Product.brand_id)
        .where(Product.is_active.is_(True), Product.deleted_at.is_(None))
    )
    or_terms: list[Any] = []
    if intent.category_slug:
        stmt = stmt.where(ProductCategory.slug == intent.category_slug)
    if intent.brand:
        stmt = stmt.where(func.lower(Brand.name) == intent.brand.lower())

    meaningful_tokens = [
        tok
        for tok in intent.normalized_query.split()
        if len(tok) >= 3 and tok.strip(".,!?") not in _DESCRIPTOR_STOP
    ]
    if not intent.category_slug and meaningful_tokens:
        for tok in meaningful_tokens[:6]:
            cleaned_tok = tok.strip(".,!?")
            pat = f"%{cleaned_tok}%"
            or_terms.extend(
                [
                    Product.title.ilike(pat),
                    Product.description.ilike(pat),
                    Brand.name.ilike(pat),
                    ProductVariant.variant_label.ilike(pat),
                    ProductVariant.model_number.ilike(pat),
                ]
            )
        stmt = stmt.where(or_(*or_terms))

    rows = (await db.execute(stmt.limit(limit))).scalars().all()
    for r in rows:
        if r.id not in seen_ids:
            variants.append(r)
            seen_ids.add(r.id)

    # Fallback: if a category + brand filter returned 0, relax brand so student still sees category options
    if not variants and intent.category_slug and intent.brand:
        fb_rows = (
            await db.execute(
                select(ProductVariant)
                .join(Product, Product.id == ProductVariant.product_id)
                .join(ProductCategory, ProductCategory.id == Product.category_id)
                .where(
                    Product.is_active.is_(True),
                    Product.deleted_at.is_(None),
                    ProductCategory.slug == intent.category_slug,
                )
                .limit(120)
            )
        ).scalars().all()
        for r in fb_rows:
            if r.id not in seen_ids:
                variants.append(r)
                seen_ids.add(r.id)

    raw_cards = await _hydrate_variant_cards(db, variants)
    return raw_cards, exact_ids, exact_found


async def find_local_matches(
    db: AsyncSession,
    intent: DiscoveryIntent,
    *,
    limit: int = 24,
    sort_by: str = "relevance",
) -> tuple[list[dict[str, Any]], bool]:
    """Search canonical catalogue semantically and rank strictly for `intent`."""
    raw_cards, exact_ids, exact_found = await retrieve_local_candidates(db, intent, limit=250)

    # Smart budget handling: keep within-budget, unpriced, AND strong matches slightly over budget (<=22%)
    # plus exceptional matches (>88 fit) substantially over budget with transparent labels.
    filtered: list[dict[str, Any]] = []
    for c in raw_cards:
        scored, m_score, _, _ = _score_and_annotate_card(
            c,
            intent,
            is_exact_sku=uuid.UUID(c["variant_id"]) in exact_ids,
        )
        price_str = scored.get("price_inr")
        b_stat = (scored.get("budget_status") or {}).get("status")
        if price_str is not None:
            p_dec = Decimal(price_str)
            if intent.budget_min_inr is not None and p_dec < intent.budget_min_inr:
                continue
            if intent.budget_max_inr is not None:
                if b_stat == "slightly_over_budget" and m_score < 72.0:
                    continue
                if b_stat == "substantially_over_budget" and m_score < 88.0:
                    continue
        filtered.append(scored)

    should_group = not (intent.product_family or intent.sku or intent.model_number)
    brand_cap = 2 if (should_group and not intent.brand) else None
    ordered = _sort_unified_cards(filtered, sort_by, group_by_family=should_group, max_per_brand_top=brand_cap)
    return ordered[:limit], exact_found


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
    spec_prov_ids: set[uuid.UUID] = set()
    for sp in (
        await db.execute(select(ProductSpecification).where(ProductSpecification.variant_id.in_(var_ids)))
    ).scalars().all():
        specs_by_var[sp.variant_id].append(sp)
        if sp.provenance_id is not None:
            spec_prov_ids.add(sp.provenance_id)
    prov_by_id: dict[uuid.UUID, SourceProvenance] = (
        {
            p.id: p
            for p in (
                await db.execute(select(SourceProvenance).where(SourceProvenance.id.in_(spec_prov_ids)))
            ).scalars().all()
        }
        if spec_prov_ids
        else {}
    )
    offers_by_var: dict[uuid.UUID, list[tuple[Offer, str, str | None, str | None]]] = {
        vid: [] for vid in var_ids
    }
    for off, sname, stype, sdom in (
        await db.execute(
            select(Offer, Seller.name, Seller.seller_type, Seller.domain)
            .join(Seller, Seller.id == Offer.seller_id)
            .where(
                Offer.variant_id.in_(var_ids),
                Offer.is_active.is_(True),
                Offer.anomaly_flagged.is_(False),
                Offer.item_condition == "new",
            )
            .order_by(Offer.current_price.asc())
        )
    ).all():
        offers_by_var[off.variant_id].append((off, sname, stype, sdom))

    # Hydrate real review intelligence summary (professional + owner + topic counts)
    pro_by_var: dict[uuid.UUID, list[ProfessionalReview]] = {vid: [] for vid in var_ids}
    pro_by_prod: dict[uuid.UUID, list[ProfessionalReview]] = {pid: [] for pid in prod_ids}
    for pr in (
        await db.execute(
            select(ProfessionalReview).where(
                (ProfessionalReview.variant_id.in_(var_ids))
                | (ProfessionalReview.product_id.in_(prod_ids))
            )
        )
    ).scalars().all():
        if pr.variant_id in pro_by_var:
            pro_by_var[pr.variant_id].append(pr)
        if pr.product_id in pro_by_prod:
            pro_by_prod[pr.product_id].append(pr)

    owner_cnt_by_var: dict[uuid.UUID, int] = {vid: 0 for vid in var_ids}
    seen_clusters_by_var: dict[uuid.UUID, set[str]] = {vid: set() for vid in var_ids}
    for rv_vid, rv_chash, rv_dhash in (
        await db.execute(
            select(Review.variant_id, Review.content_hash, Review.dedup_cluster_hash).where(
                Review.variant_id.in_(var_ids)
            )
        )
    ).all():
        ck = rv_dhash or rv_chash
        if ck not in seen_clusters_by_var[rv_vid]:
            seen_clusters_by_var[rv_vid].add(ck)
            owner_cnt_by_var[rv_vid] += 1

    topics_by_var: dict[uuid.UUID, list[str]] = {vid: [] for vid in var_ids}
    for tv_vid, tv_topic in (
        await db.execute(
            select(ReviewTopicSentiment.variant_id, ReviewTopicSentiment.topic).where(
                ReviewTopicSentiment.variant_id.in_(var_ids)
            )
        )
    ).all():
        topics_by_var[tv_vid].append(tv_topic)

    bm_rows_by_var: dict[uuid.UUID, list[BenchmarkMeasurement]] = {}
    for bm in (
        await db.execute(
            select(BenchmarkMeasurement).where(BenchmarkMeasurement.variant_id.in_(var_ids))
        )
    ).scalars().all():
        bm_rows_by_var.setdefault(bm.variant_id, []).append(bm)
    bm_by_var: dict[uuid.UUID, dict[str, Any]] = {
        vid: build_benchmarks_summary(rows) for vid, rows in bm_rows_by_var.items()
    }

    # Family-level verified image fallback (read-only hydration; never mutates DB primary_image_url)
    family_img_by_prod: dict[uuid.UUID, str] = {}
    for var_row in variants:
        if var_row.primary_image_url and var_row.product_id not in family_img_by_prod:
            family_img_by_prod[var_row.product_id] = var_row.primary_image_url
    missing_img_prods = [pid for pid in prod_ids if pid not in family_img_by_prod]
    if missing_img_prods:
        for f_pid, f_url in (
            await db.execute(
                select(ProductVariant.product_id, ProductVariant.primary_image_url).where(
                    ProductVariant.product_id.in_(missing_img_prods),
                    ProductVariant.primary_image_url.is_not(None),
                    ProductVariant.primary_image_url != "",
                )
            )
        ).all():
            if f_pid not in family_img_by_prod and f_url:
                family_img_by_prod[f_pid] = f_url

    # Map comparable priced siblings in the same product family for unpriced proximity assessment
    priced_by_prod: dict[uuid.UUID, list[Decimal]] = {}
    for var_id, off_list in offers_by_var.items():
        var_obj = next((v for v in variants if v.id == var_id), None)
        if var_obj is None:
            continue
        for off, sname, stype, sdom in off_list:
            if (
                off.is_active
                and off.price_state != "unavailable"
                and off.current_price > Decimal("0")
                and not is_international_reference_offer(off, sname)
                and classify_source_trust(
                    url=off.seller_url,
                    seller_name=sname,
                    seller_type=stype,
                    seller_domain=sdom,
                    price_state=off.price_state,
                )["source_trust_tier"]
                != "untrusted"
            ):
                priced_by_prod.setdefault(var_obj.product_id, []).append(off.current_price)

    prod_cat_ids = list({p.category_id for p in prods.values() if p.category_id is not None})
    cats_by_id = (
        {
            c.id: c.slug
            for c in (
                await db.execute(select(ProductCategory).where(ProductCategory.id.in_(prod_cat_ids)))
            ).scalars().all()
        }
        if prod_cat_ids
        else {}
    )
    cards: list[dict[str, Any]] = []
    for var in variants:
        prod = prods.get(var.product_id)
        if prod is None or not prod.is_active or prod.deleted_at is not None:
            continue
        brand = brands.get(prod.brand_id) if prod.brand_id else None
        cat_slug = cats_by_id.get(prod.category_id, "")
        var_offers = offers_by_var.get(var.id, [])
        product_ctx = (
            f"{prod.title} {var.variant_label} "
            + " ".join(
                (sp.value_text or f"{sp.value_numeric} {sp.unit or ''}".strip())
                for sp in specs_by_var.get(var.id, [])
            )
            if cat_slug == "laptops-workstations"
            else ""
        )
        best_offer, best_prov, secondary_ref = select_best_offer_with_provenance(
            var_offers,
            exclude_international_references=True,
            exclude_untrusted_sellers=True,
            require_multi_source=False,
            min_sources=2,
            max_spread_ratio=Decimal("1.35"),
            product_context=product_ctx,
        )
        card = format_canonical_card(
            prod,
            var,
            brand,
            specs_by_var.get(var.id, []),
            best_offer,
            price_provenance=best_prov,
            secondary_price_reference=secondary_ref,
        )
        # Attach distinct spec & price source attributions with trust tiers
        spec_sources_seen: dict[str, dict[str, Any]] = {}
        for sp in specs_by_var.get(var.id, []):
            pr_obj = prov_by_id.get(sp.provenance_id) if sp.provenance_id else None
            if pr_obj is None:
                continue
            src_key = pr_obj.provider_name or pr_obj.source_type
            if src_key not in spec_sources_seen:
                t_info = classify_source_trust(source_key=pr_obj.provider_name, url=pr_obj.source_url)
                spec_sources_seen[src_key] = {
                    "source_key": pr_obj.provider_name,
                    "source_url": pr_obj.source_url,
                    "source_trust_tier": t_info["source_trust_tier"],
                    "source_tier_label": t_info["source_tier_label"],
                    "is_official_brand": t_info["is_official_brand"],
                    "is_trusted_source": t_info["is_trusted_source"],
                }
        card["source_attribution"] = list(spec_sources_seen.values())
        valid_alt_offers = [
            (off, sname, stype, sdom)
            for off, sname, stype, sdom in var_offers
            if not is_international_reference_offer(off, sname)
            and classify_source_trust(
                url=off.seller_url,
                seller_name=sname,
                seller_type=stype,
                seller_domain=sdom,
                price_state=off.price_state,
            )["source_trust_tier"]
            != "untrusted"
            and (
                off.price_state == "community_verified"
                or not product_ctx
                or is_plausible_laptop_price_inr(off.current_price, title=product_ctx)
            )
        ]
        if best_prov.get("is_multi_source_verified"):
            cons_alt, _, _ = find_verified_price_consensus(
                [o for o in valid_alt_offers if o[0].price_state != "community_verified"],
                max_spread_ratio=Decimal("1.35"),
                min_sources=2,
            )
            valid_alt_offers = cons_alt
        card["all_price_sources"] = [
            {
                "price_inr": str(off.current_price),
                "price_state": off.price_state,
                **classify_offer_provenance(off, sname, stype, sdom),
            }
            for off, sname, stype, sdom in valid_alt_offers
        ][:5]
        if best_offer is None:
            has_unverified_offer = any(
                off.price_state == "unavailable" or off.availability == "out_of_stock"
                for off, _, _, _ in var_offers
            )
            has_specs_or_revs = bool(
                specs_by_var.get(var.id)
                or pro_by_var.get(var.id)
                or pro_by_prod.get(prod.id)
                or owner_cnt_by_var.get(var.id, 0) > 0
            )
            card["price_unavailable_reason"] = derive_price_unavailable_reason(
                has_specs_or_reviews=has_specs_or_revs,
                has_unverified_or_oos_offer=has_unverified_offer,
            )
            card["_comparable_family_prices"] = [
                str(p) for p in priced_by_prod.get(prod.id, [])
            ]
        else:
            card["price_unavailable_reason"] = None
        fam_img = family_img_by_prod.get(prod.id)
        card["family_image_url"] = fam_img if (not var.primary_image_url and fam_img) else None
        card["image_source"] = (
            "verified"
            if var.primary_image_url
            else ("family_fallback" if fam_img else "none")
        )
        exact_pro = list(pro_by_var.get(var.id) or [])
        exact_pro_ids = {p.id for p in exact_pro}
        family_pro = [p for p in (pro_by_prod.get(prod.id) or []) if p.id not in exact_pro_ids]
        pro_list = exact_pro + family_pro
        scored_exact = next((p for p in exact_pro if p.score_value is not None and p.score_scale), None)
        scored_pr = scored_exact or next(
            (p for p in family_pro if p.score_value is not None and p.score_scale), None
        )
        pro_score_label = (
            f"{scored_pr.publication} {scored_pr.score_value:g}/{scored_pr.score_scale:g}"
            + (" (family)" if scored_exact is None and scored_pr is not None else "")
            if scored_pr and scored_pr.score_value is not None and scored_pr.score_scale is not None
            else None
        )
        pro_score_ratio = (
            float(scored_pr.score_value) / float(scored_pr.score_scale)
            if (
                scored_pr
                and scored_pr.score_value is not None
                and scored_pr.score_scale
                and float(scored_pr.score_scale) > 0
            )
            else None
        )
        card["review_summary"] = {
            "pro_review_count": len(pro_list),
            "pro_review_exact_count": len(exact_pro),
            "pro_review_family_count": len(family_pro),
            "pro_score_label": pro_score_label,
            "pro_score_ratio": round(pro_score_ratio, 4) if pro_score_ratio is not None else None,
            "owner_review_count": owner_cnt_by_var.get(var.id, 0),
            "topics": topics_by_var.get(var.id, [])[:5],
        }
        card["benchmarks_summary"] = bm_by_var.get(var.id, {})
        cards.append(card)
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
    _always_report_keys = {
        "lenovo_india",
        "dell_india",
        "hp_india",
        "acer_india",
        "amazon_india",
        "flipkart_india",
        "croma_india",
        "reliance_digital_in",
        "vijay_sales_in",
    }
    for src in sources:
        if src.activation_status == "disabled":
            # Disabled/removed sources (e.g., vishal_peripherals_in, notebookcheck_catalog) stay silent
            continue
        if src.activation_status in {"restricted", "approval_required"}:
            # Record brand-relevant, major official brand, and marketplace gaps transparently
            if (
                src.source_category in {"marketplace", "retailer", "search_index"}
                or src.source_key in _always_report_keys
                or (brand_lower and brand_lower in src.source_key.lower())
            ):
                src_trust = classify_source_trust(source_key=src.source_key, url=f"https://{src.domain}")
                skipped.append(
                    {
                        "source_key": src.source_key,
                        "display_name": src.display_name,
                        "trust_tier": src_trust["source_trust_tier"],
                        "trust_tier_label": src_trust["source_tier_label"],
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

        if not src.supports_product_info and not src.supports_offers:
            # Review/community-only sources run in the Review Research Pipeline, not product discovery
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
    features: list[str] | None = None,
    sort: str = "relevance",
    trigger_external: bool = True,
    requested_by_user_id: uuid.UUID | None = None,
    adapters_override: dict[str, OpenWorldSourceAdapter] | None = None,
    per_source_timeout_seconds: float = 10.0,
    bypass_cache: bool = True,
) -> dict[str, Any]:
    """Execute end-to-end live Open-World Product Discovery with zero pre-ranking."""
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
        features=features,
    )
    dynamic_weights = compute_intent_weights(intent)
    budget_res = _build_budget_resolution(intent)
    # Retrieve unranked local candidates — NO pre-scoring, pre-sorting, or brand capping before live merge!
    catalogue_status = "succeeded"
    catalogue_error: str | None = None
    raw_local_cards: list[dict[str, Any]] = []
    exact_ids: set[uuid.UUID] = set()
    exact_found = False
    try:
        raw_local_cards, exact_ids, exact_found = await retrieve_local_candidates(db, intent, limit=250)
        if raw_local_cards:
            await _incr_metric("local_hits")
    except Exception as exc:
        catalogue_status = "failed"
        catalogue_error = type(exc).__name__
        logger.warning("catalogue_retrieval_failed", error=catalogue_error)

    def _merge_unified(local_list: list[dict[str, Any]], ext_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
        seen: set[str] = set()
        combined: list[dict[str, Any]] = []
        for source_list in (ext_list, local_list):
            for c in source_list:
                vid = str(c.get("variant_id") or "")
                if not vid or vid in seen:
                    continue
                seen.add(vid)
                is_exact = False
                with contextlib.suppress(ValueError):
                    is_exact = uuid.UUID(vid) in exact_ids
                scored, m_score, _, _ = _score_and_annotate_card(c, intent, is_exact_sku=is_exact)
                price_str = scored.get("price_inr")
                b_stat = (scored.get("budget_status") or {}).get("status")
                if price_str is not None:
                    p_dec = Decimal(price_str)
                    if intent.budget_min_inr is not None and p_dec < intent.budget_min_inr:
                        continue
                    if intent.budget_max_inr is not None:
                        if b_stat == "slightly_over_budget" and m_score < 72.0:
                            continue
                        if b_stat == "substantially_over_budget" and m_score < 88.0:
                            continue
                combined.append(scored)
        should_group = not (intent.product_family or intent.sku or intent.model_number)
        brand_cap = 2 if (should_group and not intent.brand) else None
        ordered = _sort_unified_cards(combined, sort, group_by_family=should_group, max_per_brand_top=brand_cap)
        for item in ordered:
            comp_raw = item.pop("_comparable_family_prices", None) or []
            if item.get("price_inr") is None:
                comp_decs = [Decimal(x) for x in comp_raw if x]
                if not item.get("price_unavailable_reason"):
                    has_sr = bool(item.get("specifications")) or bool(
                        (item.get("review_summary") or {}).get("pro_review_count", 0)
                    )
                    item["price_unavailable_reason"] = derive_price_unavailable_reason(
                        has_specs_or_reviews=has_sr,
                        has_unverified_or_oos_offer=False,
                    )
                item["budget_proximity"] = assess_budget_proximity(
                    item,
                    budget_max_inr=intent.budget_max_inr,
                    comparable_family_prices=comp_decs,
                )
            else:
                item["price_unavailable_reason"] = None
                item["budget_proximity"] = None
        return ordered

    def _split_pricing_sections(
        unified: list[dict[str, Any]],
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        priced = [c for c in unified if c.get("price_inr") is not None]
        unpriced = [c for c in unified if c.get("price_inr") is None]
        return priced, unpriced

    def _summary(unified: list[dict[str, Any]]) -> str:
        parts = [f"{len(unified)} matching option(s)"]
        if intent.category_slug:
            parts.append(f"in {intent.category_slug.replace('-', ' ')}")
        if intent.feature_preferences:
            parts.append("ranked for " + ", ".join(f.replace("_", " ") for f in intent.feature_preferences[:4]))
        return " ".join(parts) + "."

    coverage = assess_catalogue_coverage(intent, raw_local_cards, exact_identity_found=exact_found)
    now = datetime.now(UTC)

    # Cache is bypassed by default so live search runs on every request unless caller opts out (live_search=False).
    cache_key = f"cache:owd:query:v14:{intent.query_hash}"
    cache_hit = False
    cached_payload: dict[str, Any] | None = None
    if not bypass_cache and trigger_external:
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
        status=("running" if (trigger_external and not cache_hit) else "completed"),
        coverage_assessment_json=coverage.to_dict(),
        local_match_count=len(raw_local_cards),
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
        fresh_raw, exact_ids, _ = await retrieve_local_candidates(db, intent, limit=250)
        unified = _merge_unified(fresh_raw, [])
        priced_res, unpriced_res = _split_pricing_sections(unified)
        best_rec = _select_best_recommendation(unified, intent)
        return {
            "job_id": str(job.id),
            "status": job.status,
            "catalogue_status": catalogue_status,
            "catalogue_error": catalogue_error,
            "cache_hit": True,
            "live_search_executed": False,
            "dynamic_weights": dynamic_weights,
            "query_intent": intent.to_dict(),
            "coverage_assessment": coverage.to_dict(),
            "budget_resolution": budget_res,
            "applied_features": list(intent.feature_preferences),
            "search_summary": _summary(unified),
            "best_recommendation": best_rec,
            "unified_results": unified,
            "priced_results": priced_res,
            "unpriced_results": unpriced_res,
            "local_matches": unified,
            "initial_verified_discoveries": [],
            "source_status_summary": job.sources_attempted_json,
        }

    # Always-on rule: ONLY skip external discovery when caller explicitly sets trigger_external=False!
    if not trigger_external:
        job.status = "completed" if catalogue_status == "succeeded" else "failed"
        job.finished_at = now
        await db.flush()
        unified = _merge_unified(raw_local_cards, [])
        priced_res, unpriced_res = _split_pricing_sections(unified)
        best_rec = _select_best_recommendation(unified, intent)
        r_counts: dict[str, int] = {}
        for uc in unified:
            rk = str(uc.get("evidence_readiness") or "insufficiently_verified")
            r_counts[rk] = r_counts.get(rk, 0) + 1
        return {
            "job_id": str(job.id),
            "status": job.status,
            "catalogue_status": catalogue_status,
            "catalogue_error": catalogue_error,
            "cache_hit": False,
            "live_search_executed": False,
            "dynamic_weights": dynamic_weights,
            "query_intent": intent.to_dict(),
            "coverage_assessment": coverage.to_dict(),
            "budget_resolution": budget_res,
            "applied_features": list(intent.feature_preferences),
            "search_summary": _summary(unified),
            "evidence_readiness_counts": r_counts,
            "best_recommendation": best_rec,
            "unified_results": unified,
            "priced_results": priced_res,
            "unpriced_results": unpriced_res,
            "local_matches": unified,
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
        src_trust = classify_source_trust(source_key=src.source_key, url=f"https://{src.domain}")
        sources_summary.append(
            {
                "source_key": src.source_key,
                "display_name": src.display_name,
                "trust_tier": src_trust["source_trust_tier"],
                "trust_tier_label": src_trust["source_tier_label"],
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
        job.status = "partial" if raw_local_cards else "failed"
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

    # Best-effort background enrichment for newly discovered sparse variants (never blocks search!)
    for nc in new_cards:
        if len(nc.get("specifications") or []) < 5:
            try:
                from app.modules.discovery.open_world.tasks import enrich_variant_research_task

                enrich_variant_research_task.delay(str(nc["variant_id"]))
            except Exception:
                pass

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
        local_matches=len(raw_local_cards),
        candidates_discovered=job.candidates_discovered,
        candidates_verified=job.candidates_verified,
        candidates_quarantined=job.candidates_quarantined,
        products_created=job.canonical_products_created,
        offers_enriched=job.offers_enriched,
    )

    # First and ONLY ranking pass: combine raw unranked local + newly discovered live cards
    unified = _merge_unified(raw_local_cards, new_cards)

    # Pre-ranking enrichment for top candidates missing query-critical specs (best-effort, bounded)
    critical_targets: list[uuid.UUID] = []
    for uc in unified[:8]:
        crit_miss = (uc.get("evidence_summary") or {}).get("critical_missing_for_query") or []
        if crit_miss and uc.get("variant_id"):
            with contextlib.suppress(ValueError):
                critical_targets.append(uuid.UUID(str(uc["variant_id"])))
        if len(critical_targets) >= 3:
            break
    if critical_targets:
        from app.modules.specifications.enrichment import enrich_variant_specifications

        enriched_any = False
        for c_vid in critical_targets:
            try:
                e_res = await asyncio.wait_for(
                    enrich_variant_specifications(db, c_vid),
                    timeout=4.0,
                )
                if int(e_res.get("added_specs") or 0) > 0:
                    enriched_any = True
            except Exception:
                pass
        if enriched_any:
            await db.flush()
            refreshed_vars = (
                await db.execute(select(ProductVariant).where(ProductVariant.id.in_(critical_targets)))
            ).scalars().all()
            refreshed_cards = await _hydrate_variant_cards(db, list(refreshed_vars))
            refreshed_by_id = {str(rc["variant_id"]): rc for rc in refreshed_cards}
            local_updated = [refreshed_by_id.get(str(lc.get("variant_id")), lc) for lc in raw_local_cards]
            new_updated = [refreshed_by_id.get(str(nc.get("variant_id")), nc) for nc in new_cards]
            unified = _merge_unified(local_updated, new_updated)

    readiness_counts: dict[str, int] = {}
    for uc in unified:
        rk = str(uc.get("evidence_readiness") or "insufficiently_verified")
        readiness_counts[rk] = readiness_counts.get(rk, 0) + 1

    priced_res, unpriced_res = _split_pricing_sections(unified)
    best_rec = _select_best_recommendation(unified, intent)
    return {
        "job_id": str(job.id),
        "status": job.status,
        "catalogue_status": catalogue_status,
        "catalogue_error": catalogue_error,
        "cache_hit": False,
        "live_search_executed": True,
        "dynamic_weights": dynamic_weights,
        "query_intent": intent.to_dict(),
        "coverage_assessment": coverage.to_dict(),
        "budget_resolution": budget_res,
        "applied_features": list(intent.feature_preferences),
        "search_summary": _summary(unified),
        "evidence_readiness_counts": readiness_counts,
        "best_recommendation": best_rec,
        "unified_results": unified,
        "priced_results": priced_res,
        "unpriced_results": unpriced_res,
        "local_matches": unified,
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
