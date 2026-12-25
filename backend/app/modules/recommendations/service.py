"""Unified S8 Recommendation Service — consumes both seeded & open-world-discovered variants.

Price-independent eligibility:
- Verified canonical products with `price_state="unavailable"` remain eligible and ranked
  honestly alongside priced products.
- Quarantined or rejected discovery candidates NEVER appear here.
"""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.discovery.models import Brand, Product, ProductVariant
from app.modules.discovery.open_world.integrator import format_canonical_card
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import score_and_annotate_card, sort_and_group_cards
from app.modules.pricing.models import Offer
from app.modules.specifications.models import ProductSpecification


async def recommend_products(
    db: AsyncSession,
    *,
    q: str | None = None,
    category_slug: str | None = None,
    brand: str | None = None,
    max_budget_inr: Decimal | None = None,
    include_unpriced: bool = True,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Return unified, brand-neutral, provenance-backed product recommendations."""
    stmt = (
        select(ProductVariant, Product, Brand)
        .join(Product, Product.id == ProductVariant.product_id)
        .outerjoin(Brand, Brand.id == Product.brand_id)
        .where(Product.is_active.is_(True), Product.deleted_at.is_(None))
    )
    if brand:
        stmt = stmt.where(func.lower(Brand.name) == brand.strip().lower())
    if category_slug:
        from app.modules.discovery.models import ProductCategory

        stmt = stmt.join(ProductCategory, ProductCategory.id == Product.category_id).where(
            ProductCategory.slug == category_slug
        )
    if q:
        for tok in [t for t in q.lower().split() if len(t) >= 3][:4]:
            stmt = stmt.where(
                func.lower(Product.title).contains(tok)
                | func.lower(func.coalesce(ProductVariant.model_number, "")).contains(tok)
                | func.lower(func.coalesce(Brand.name, "")).contains(tok)
            )

    rows = (await db.execute(stmt.limit(max(limit * 5, 100)))).all()
    if not rows:
        return []

    var_ids: list[uuid.UUID] = [v.id for v, _p, _b in rows]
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

    intent = understand_query(
        q or "",
        category=category_slug,
        budget_max_inr=max_budget_inr,
    )
    annotated: list[dict[str, Any]] = []
    for var, prod, b_obj in rows:
        best_offer = best_offer_by_var.get(var.id)
        if max_budget_inr is not None and best_offer is not None and best_offer.current_price > max_budget_inr:
            continue
        if best_offer is None and not include_unpriced:
            continue

        specs = specs_by_var.get(var.id, [])
        card = format_canonical_card(prod, var, b_obj, specs, best_offer)
        scored_card, match_score, _, _ = score_and_annotate_card(card, intent, is_exact_sku=False)
        scored_card["recommendation_score"] = str(
            (Decimal(str(match_score)) / Decimal("100")).quantize(Decimal("0.01"))
        )
        scored_card["price_eligible_without_offer"] = best_offer is None
        annotated.append(scored_card)

    should_group = not (intent.product_family or intent.sku or intent.model_number)
    brand_cap = 2 if (should_group and not intent.brand) else None
    return sort_and_group_cards(
        annotated,
        "relevance",
        group_by_family=should_group,
        max_per_brand_top=brand_cap,
    )[:limit]
