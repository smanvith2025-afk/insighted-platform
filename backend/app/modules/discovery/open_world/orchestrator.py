"""Real-time Open-World Discovery Orchestrator with failure isolation, caching & observability."""

from __future__ import annotations

import asyncio
import json
import re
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
from app.modules.reviews.models import ProfessionalReview, Review, ReviewTopicSentiment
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


_DESCRIPTOR_STOP = frozenset(
    {
        "show", "me", "find", "give", "best", "good", "great", "nice", "need", "want", "looking",
        "for", "with", "and", "or", "the", "that", "which", "oriented", "friendly", "under", "below",
        "above", "over", "budget", "laptop", "laptops", "notebook", "notebooks", "lakh", "lakhs",
        "lac", "lacs", "rupees", "inr", "india", "indian", "light", "weight", "lightweight",
        "display", "screen", "programming", "coding", "gaming", "student", "students", "oled",
        "battery", "life", "long", "quiet", "cool", "powerful", "performance", "video", "editing",
        "simulations", "simulation", "upgradeable", "upgradable", "portable", "thin", "slim",
    }
)

_GAMING_FAMILIES = (
    "rog", "zephyrus", "strix", "tuf", "legion", "loq", "victus",
    "omen", "g15", "alienware", "predator", "nitro", "katana", "cyborg", "stealth",
)
_LIGHTWEIGHT_FAMILIES = (
    "air", "slim", "g14", "zenbook", "xps 13", "xps 14", "gram", "swift",
    "pavilion", "inspiron 14", "probook", "latitude", "thinkpad e14",
    "thinkpad p14s", "thinkpad x1", "macbook pro 14", "13-inch", "14-inch", '14"',
)
_DISPLAY_FAMILIES = (
    "oled", "macbook", "zephyrus", "zenbook", "proart", "xps",
    "spectre", "yoga pro", "galaxy book", "p14s",
)
_PROGRAMMING_FAMILIES = (
    "thinkpad", "macbook", "probook", "latitude", "inspiron", "zephyrus",
    "ideapad", "vivobook", "loq", "p14s", "pavilion",
)
_WORKSTATION_FAMILIES = (
    "workstation", "p14s", "p16", "precision", "zbook", "zephyrus",
    "macbook pro", "loq", "g15", "legion", "proart",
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


def _has_term(text: str, terms: tuple[str, ...]) -> bool:
    return any(re.search(rf"(?<!\w){re.escape(t)}(?!\w)", text) for t in terms)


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
    """Return (annotated_card, relevance_score, perf_score, portability_score)."""
    title = str(card.get("title") or "")
    brand = str(card.get("brand") or "")
    var_label = str(card.get("variant_label") or "")
    model = str(card.get("model_number") or "")
    hay = f"{title} {brand} {var_label} {model}".lower()
    spec_text = " ".join(
        f"{s.get('attr_key', '')} {s.get('value_text') or s.get('value_numeric') or ''}"
        for s in (card.get("specifications") or [])
    ).lower()
    combined = f"{hay} {spec_text}"

    score = 1.0
    perf = 1.0
    port = 1.0
    reasons: list[str] = []
    tradeoffs: list[str] = []

    if is_exact_sku:
        score += 10.0
        reasons.append("Exact model/SKU match")
    if intent.brand and brand.lower() == intent.brand.lower():
        score += 2.0
        reasons.append(f"Matches brand preference ({brand})")
    if intent.product_family and intent.product_family in hay:
        score += 3.5
        reasons.append(f"Matches {intent.product_family.title()} product line")

    is_gaming_line = _has_term(hay, _GAMING_FAMILIES)
    is_light_line = _has_term(hay, _LIGHTWEIGHT_FAMILIES)
    is_display_line = _has_term(hay, _DISPLAY_FAMILIES)
    is_prog_line = _has_term(hay, _PROGRAMMING_FAMILIES)
    is_ws_line = _has_term(hay, _WORKSTATION_FAMILIES)
    has_16gb = "16gb" in combined or "32gb" in combined or "64gb" in combined
    has_8gb = "8gb" in combined and not has_16gb
    is_mac = "macbook" in hay or "apple" in brand.lower()

    if is_gaming_line or is_ws_line:
        perf += 3.0
    if has_16gb:
        perf += 1.0
    if is_light_line:
        port += 3.0
    elif is_gaming_line and "g14" not in hay:
        port -= 1.0

    feats = set(intent.feature_preferences)
    uses = set(intent.use_cases)

    if "gaming_graphics" in feats or "gaming" in uses:
        if is_gaming_line or "rtx" in combined or "gpu" in combined:
            score += 3.0
            reasons.append("Performance/gaming-oriented laptop line")
        elif is_mac:
            score -= 0.4
            tradeoffs.append("macOS has limited native support for many PC games")
        else:
            tradeoffs.append("Not marketed as a dedicated gaming laptop — check GPU specs")

    if "programming" in feats or "coding" in uses:
        if is_prog_line:
            score += 2.0
            reasons.append("Well-suited family for coding & dev multitasking")
        if has_16gb:
            score += 1.2
            reasons.append("16GB+ memory configuration listed")
        elif has_8gb:
            score -= 0.5
            tradeoffs.append("8GB RAM configuration can feel tight for Docker/IDEs")

    if "lightweight" in feats or "ultrabook" in uses:
        if is_light_line:
            score += 2.5
            reasons.append("Compact/portable form factor (13–14\" or slim line)")
        elif is_gaming_line:
            tradeoffs.append("Gaming-class chassis is typically heavier than ultrabooks")

    if "good_display" in feats or "creator" in uses or "video_editing" in feats:
        if is_display_line:
            score += 2.0
            reasons.append("Series known for higher-tier display options — verify panel spec")
        if "oled" in combined:
            score += 2.0
            reasons.append("OLED panel listed for deep contrast")

    if "ai_ml" in feats or "ml_ai" in uses or "cad_3d" in uses:
        if is_gaming_line or is_ws_line:
            score += 2.2
            reasons.append("Higher-tier compute/workstation class for heavy workloads")
        if is_mac and "cad_3d" in uses:
            tradeoffs.append("Windows-only CAD tools (e.g., SOLIDWORKS) require Windows hardware")

    if "powerful_performance" in feats and (is_ws_line or is_gaming_line or has_16gb):
        score += 1.5

    if "long_battery" in feats and is_light_line:
        score += 1.5
        reasons.append("Ultrabook/portable line typically prioritizes battery efficiency")

    # Query-specific GPU / spec token check (honest disclosure if unverified!)
    req_gpu = str(intent.required_specs.get("gpu") or "").lower()
    if req_gpu:
        if req_gpu in combined:
            score += 4.0
            reasons.append(f"Listed with {req_gpu.upper()}")
        elif is_gaming_line or is_ws_line:
            tradeoffs.append(f"{req_gpu.upper()} not yet verified for this catalogue configuration")

    price_str = card.get("price_inr")
    if price_str is not None:
        if intent.budget_max_inr is not None and Decimal(price_str) <= intent.budget_max_inr:
            score += 1.5
            reasons.append(f"Within {_fmt_inr(intent.budget_max_inr)} budget")
    else:
        tradeoffs.append("Live retail price currently unavailable — verify current seller pricing")

    if not card.get("specifications"):
        tradeoffs.append("Detailed hardware specs not yet verified in evidence")

    if not reasons:
        reasons.append("Matches your selected product category")

    # Separate Evidence Confidence (never confuse high match potential with strong evidence!)
    specs_list = card.get("specifications") or []
    verified_specs = sum(1 for s in specs_list if s.get("is_verified"))
    rev_sum = card.get("review_summary") or {}
    pro_cnt = int(rev_sum.get("pro_review_count") or 0)
    owner_cnt = int(rev_sum.get("owner_review_count") or 0)
    has_price = price_str is not None

    ev_points = (
        (2 if verified_specs >= 5 else 1 if verified_specs >= 2 else 0)
        + (1 if has_price else 0)
        + (1 if pro_cnt > 0 else 0)
        + (1 if owner_cnt > 0 else 0)
    )
    evidence_confidence = "high" if ev_points >= 4 else ("medium" if ev_points >= 2 else "low")
    if pro_cnt > 0:
        pro_label = rev_sum.get("pro_score_label")
        score += 1.5
        reasons.append(f"Independent review: {pro_label}" if pro_label else f"{pro_cnt} professional review(s)")
    if owner_cnt > 0:
        score += 0.6

    # Hard constraints check (explicit GPU/RAM/brand/budget)
    satisfied_prefs: list[str] = []
    failed_reqs: list[str] = []
    if req_gpu:
        if req_gpu in combined:
            satisfied_prefs.append(req_gpu.upper())
        else:
            failed_reqs.append(f"{req_gpu.upper()} not verified")
    req_ram = intent.required_specs.get("ram_gb")
    if req_ram:
        if f"{req_ram}gb" in combined.replace(" ", ""):
            satisfied_prefs.append(f"{req_ram}GB RAM")
        else:
            failed_reqs.append(f"{req_ram}GB RAM not verified")
    if "gaming_graphics" in feats and (is_gaming_line or "rtx" in combined):
        satisfied_prefs.append("Gaming GPU")
    if "programming" in feats and (is_prog_line or has_16gb):
        satisfied_prefs.append("Programming")
    if "lightweight" in feats and is_light_line:
        satisfied_prefs.append("Lightweight")
    if "good_display" in feats and (is_display_line or "oled" in combined):
        satisfied_prefs.append("Display quality")
    if "long_battery" in feats and ("battery_wh" in combined or is_light_line):
        satisfied_prefs.append("Battery")
    if price_str is not None and intent.budget_max_inr is not None:
        if Decimal(price_str) <= intent.budget_max_inr:
            satisfied_prefs.append(f"Within {_fmt_inr(intent.budget_max_inr)}")
        else:
            failed_reqs.append(f"Over {_fmt_inr(intent.budget_max_inr)}")

    dedup_reasons = list(dict.fromkeys(reasons))[:4]
    dedup_tradeoffs = list(dict.fromkeys(tradeoffs))[:3]
    enriched = {
        **card,
        "match_score": round(min(100.0, max(5.0, score * 6.5)), 1),
        "evidence_confidence": evidence_confidence,
        "evidence_summary": {
            "verified_spec_count": verified_specs,
            "total_spec_count": len(specs_list),
            "has_live_or_cached_price": has_price,
            "pro_review_count": pro_cnt,
            "owner_review_count": owner_cnt,
        },
        "satisfied_preferences": list(dict.fromkeys(satisfied_prefs)),
        "failed_requirements": list(dict.fromkeys(failed_reqs)),
        "match_reasons": dedup_reasons,
        "tradeoffs": dedup_tradeoffs,
        "_perf_score": perf,
        "_port_score": port,
    }
    return enriched, score, perf, port


def _sort_unified_cards(cards: list[dict[str, Any]], sort_by: str) -> list[dict[str, Any]]:
    def _clean(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for c in items:
            cp = dict(c)
            cp.pop("_perf_score", None)
            cp.pop("_port_score", None)
            out.append(cp)
        return out

    if sort_by == "price_asc":
        ordered = sorted(
            cards,
            key=lambda c: (
                0 if c.get("price_inr") is not None else 1,
                Decimal(c["price_inr"]) if c.get("price_inr") is not None else Decimal("999999999"),
                -float(c.get("match_score") or 0),
            ),
        )
    elif sort_by == "performance":
        ordered = sorted(
            cards,
            key=lambda c: (
                -float(c.get("_perf_score") or 0),
                -float(c.get("match_score") or 0),
                str(c.get("title")),
            ),
        )
    elif sort_by == "portability":
        ordered = sorted(
            cards,
            key=lambda c: (
                -float(c.get("_port_score") or 0),
                -float(c.get("match_score") or 0),
                str(c.get("title")),
            ),
        )
    else:
        ordered = sorted(
            cards,
            key=lambda c: (-float(c.get("match_score") or 0), str(c.get("title") or "")),
        )
    return _clean(ordered)


async def find_local_matches(
    db: AsyncSession,
    intent: DiscoveryIntent,
    *,
    limit: int = 24,
    sort_by: str = "relevance",
) -> tuple[list[dict[str, Any]], bool]:
    """Search canonical catalogue semantically without brittle AND-token poisoning."""
    exact_found = False
    exact_ids: set[uuid.UUID] = set()
    variants: list[ProductVariant] = []
    seen_ids: set[uuid.UUID] = set()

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

    rows = (await db.execute(stmt.limit(60))).scalars().all()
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
                .limit(40)
            )
        ).scalars().all()
        for r in fb_rows:
            if r.id not in seen_ids:
                variants.append(r)
                seen_ids.add(r.id)

    raw_cards = await _hydrate_variant_cards(db, variants)

    # Budget filter: exclude ONLY offers with a KNOWN price above budget_max_inr (keep unpriced items visible!)
    filtered: list[dict[str, Any]] = []
    for c in raw_cards:
        price_str = c.get("price_inr")
        if price_str is not None:
            p_dec = Decimal(price_str)
            if intent.budget_max_inr is not None and p_dec > intent.budget_max_inr:
                continue
            if intent.budget_min_inr is not None and p_dec < intent.budget_min_inr:
                continue
        scored, _, _, _ = _score_and_annotate_card(
            c,
            intent,
            is_exact_sku=uuid.UUID(c["variant_id"]) in exact_ids,
        )
        filtered.append(scored)

    ordered = _sort_unified_cards(filtered, sort_by)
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

    cards: list[dict[str, Any]] = []
    for var in variants:
        prod = prods.get(var.product_id)
        if prod is None:
            continue
        brand = brands.get(prod.brand_id) if prod.brand_id else None
        card = format_canonical_card(
            prod,
            var,
            brand,
            specs_by_var.get(var.id, []),
            best_offer_by_var.get(var.id),
        )
        pro_list = pro_by_var.get(var.id) or pro_by_prod.get(prod.id) or []
        scored_pr = next((p for p in pro_list if p.score_value is not None), None)
        pro_score_label = (
            f"{scored_pr.publication} {scored_pr.score_value:g}/{scored_pr.score_scale:g}"
            if scored_pr and scored_pr.score_value is not None and scored_pr.score_scale is not None
            else None
        )
        card["review_summary"] = {
            "pro_review_count": len(pro_list),
            "pro_score_label": pro_score_label,
            "owner_review_count": owner_cnt_by_var.get(var.id, 0),
            "topics": topics_by_var.get(var.id, [])[:5],
        }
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
    features: list[str] | None = None,
    sort: str = "relevance",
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
        features=features,
    )
    budget_res = _build_budget_resolution(intent)
    # Independent internal catalogue retrieval (failures NEVER suppress external discovery!)
    catalogue_status = "succeeded"
    catalogue_error: str | None = None
    local_cards: list[dict[str, Any]] = []
    exact_found = False
    try:
        local_cards, exact_found = await find_local_matches(db, intent, limit=24, sort_by=sort)
        if local_cards:
            await _incr_metric("local_hits")
    except Exception as exc:
        catalogue_status = "failed"
        catalogue_error = type(exc).__name__
        logger.warning("catalogue_retrieval_failed", error=catalogue_error)

    def _merge_unified(local_list: list[dict[str, Any]], ext_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
        seen: set[str] = set()
        combined: list[dict[str, Any]] = []
        for c in ext_list:
            vid = str(c.get("variant_id") or "")
            if vid and vid not in seen:
                seen.add(vid)
                scored, _, _, _ = _score_and_annotate_card(c, intent, is_exact_sku=False)
                combined.append(scored)
        for c in local_list:
            vid = str(c.get("variant_id") or "")
            if vid and vid not in seen:
                seen.add(vid)
                if "match_reasons" not in c:
                    scored, _, _, _ = _score_and_annotate_card(c, intent, is_exact_sku=False)
                    combined.append(scored)
                else:
                    combined.append(c)
        return _sort_unified_cards(combined, sort)

    def _summary(unified: list[dict[str, Any]]) -> str:
        parts = [f"{len(unified)} matching option(s)"]
        if intent.category_slug:
            parts.append(f"in {intent.category_slug.replace('-', ' ')}")
        if intent.feature_preferences:
            parts.append("ranked for " + ", ".join(f.replace("_", " ") for f in intent.feature_preferences[:4]))
        return " ".join(parts) + "."

    coverage = assess_catalogue_coverage(intent, local_cards, exact_identity_found=exact_found)
    now = datetime.now(UTC)

    # Always-on cache key (v3) — external discovery runs regardless of local match count
    cache_key = f"cache:owd:query:v3:{intent.query_hash}"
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
        fresh_cards, _ = await find_local_matches(db, intent, limit=24, sort_by=sort)
        unified = _merge_unified(fresh_cards, [])
        return {
            "job_id": str(job.id),
            "status": job.status,
            "catalogue_status": catalogue_status,
            "catalogue_error": catalogue_error,
            "cache_hit": True,
            "query_intent": intent.to_dict(),
            "coverage_assessment": coverage.to_dict(),
            "budget_resolution": budget_res,
            "applied_features": list(intent.feature_preferences),
            "search_summary": _summary(unified),
            "unified_results": unified,
            "local_matches": fresh_cards,
            "initial_verified_discoveries": [],
            "source_status_summary": job.sources_attempted_json,
        }

    # Always-on rule: ONLY skip external discovery when caller explicitly sets trigger_external=False!
    if not trigger_external:
        job.status = "completed" if catalogue_status == "succeeded" else "failed"
        job.finished_at = now
        await db.flush()
        unified = _merge_unified(local_cards, [])
        return {
            "job_id": str(job.id),
            "status": job.status,
            "catalogue_status": catalogue_status,
            "catalogue_error": catalogue_error,
            "cache_hit": False,
            "query_intent": intent.to_dict(),
            "coverage_assessment": coverage.to_dict(),
            "budget_resolution": budget_res,
            "applied_features": list(intent.feature_preferences),
            "search_summary": _summary(unified),
            "unified_results": unified,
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

    unified = _merge_unified(local_cards, new_cards)
    return {
        "job_id": str(job.id),
        "status": job.status,
        "catalogue_status": catalogue_status,
        "catalogue_error": catalogue_error,
        "cache_hit": False,
        "query_intent": intent.to_dict(),
        "coverage_assessment": coverage.to_dict(),
        "budget_resolution": budget_res,
        "applied_features": list(intent.feature_preferences),
        "search_summary": _summary(unified),
        "unified_results": unified,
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
