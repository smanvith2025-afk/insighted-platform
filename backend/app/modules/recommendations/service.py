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
    """Return unified, provenance-backed product recommendations."""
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

    rows = (await db.execute(stmt.limit(limit * 3))).all()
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

    scored: list[tuple[Decimal, dict[str, Any]]] = []
    for var, prod, b_obj in rows:
        best_offer = best_offer_by_var.get(var.id)
        if max_budget_inr is not None and best_offer is not None and best_offer.current_price > max_budget_inr:
            continue
        if best_offer is None and not include_unpriced:
            continue

        specs = specs_by_var.get(var.id, [])
        verified_spec_count = sum(1 for s in specs if s.is_verified)
        score = Decimal("0.50")
        score += Decimal(min(verified_spec_count, 5)) * Decimal("0.06")
        if var.model_number:
            score += Decimal("0.10")
        if best_offer is not None:
            score += Decimal("0.10")
        card = format_canonical_card(prod, var, b_obj, specs, best_offer)
        card["recommendation_score"] = str(min(score, Decimal("1.00")).quantize(Decimal("0.01")))
        card["price_eligible_without_offer"] = best_offer is None
        scored.append((score, card))

    scored.sort(key=lambda item: (-item[0], item[1]["title"]))
    return [card for _s, card in scored[:limit]]
