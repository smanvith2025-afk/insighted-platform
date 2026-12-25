"""Async SQLAlchemy repository for S3 Product Discovery, Search & Quarantine (Checkpoint 4A)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import Select, and_, case, desc, func, literal, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.discovery.identity import ExistingVariantSnapshot
from app.modules.discovery.models import (
    Brand,
    Product,
    ProductCategory,
    ProductVariant,
    SellerProductMapping,
)
from app.modules.pricing.models import OfferConflictLog, ProviderConfig, Seller
from app.modules.specifications.models import ProductSpecification, SourceProvenance


def _escape_like(value: str) -> str:
    """Escape SQL LIKE/ILIKE metacharacters (backslash, percent, underscore)."""
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def list_categories(
    db: AsyncSession,
    *,
    parent_id: uuid.UUID | None = None,
    include_demo: bool = True,
) -> list[tuple[ProductCategory, int]]:
    count_filter = [
        Product.category_id == ProductCategory.id,
        Product.is_active.is_(True),
        Product.deleted_at.is_(None),
    ]
    if not include_demo:
        count_filter.append(Product.is_demo_seed.is_(False))
    count_subq = select(func.count(Product.id)).where(*count_filter).correlate(ProductCategory).scalar_subquery()
    stmt = select(ProductCategory, count_subq.label("product_count"))
    if parent_id is not None:
        stmt = stmt.where(ProductCategory.parent_id == parent_id)
    stmt = stmt.order_by(ProductCategory.name.asc())
    rows = (await db.execute(stmt)).all()
    return [(row[0], int(row[1] or 0)) for row in rows]


async def list_brands(
    db: AsyncSession,
    *,
    q: str | None = None,
    category_slug: str | None = None,
    page: int = 1,
    page_size: int = 30,
) -> tuple[list[Brand], int]:
    stmt = select(Brand)
    if category_slug:
        subq = (
            select(Product.brand_id)
            .join(ProductCategory, Product.category_id == ProductCategory.id)
            .where(
                ProductCategory.slug == category_slug,
                Product.is_active.is_(True),
                Product.deleted_at.is_(None),
                Product.brand_id.is_not(None),
            )
            .distinct()
        )
        stmt = stmt.where(Brand.id.in_(subq))
    if q:
        q_stripped = q.strip()
        pattern = f"%{_escape_like(q_stripped)}%"
        stmt = stmt.where(
            or_(
                Brand.name.ilike(pattern, escape="\\"),
                func.similarity(Brand.name, q_stripped) >= 0.25,
            )
        )

    total_stmt = select(func.count()).select_from(stmt.subquery())
    total = int((await db.execute(total_stmt)).scalar_one())

    stmt = stmt.order_by(Brand.name.asc()).offset((page - 1) * page_size).limit(page_size)
    items = list((await db.execute(stmt)).scalars().all())
    return items, total


async def search_products(
    db: AsyncSession,
    *,
    query_text: str,
    category_slug: str | None = None,
    category_boost_slug: str | None = None,
    brand_slug: str | None = None,
    include_demo: bool = True,
    sort: str = "relevance",
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[tuple[Product, ProductCategory, Brand | None, int, uuid.UUID | None, float | None]], int]:
    cleaned_q = query_text.strip()

    filters: list[Any] = [Product.is_active.is_(True), Product.deleted_at.is_(None)]
    if not include_demo:
        filters.append(Product.is_demo_seed.is_(False))
    if category_slug:
        filters.append(ProductCategory.slug == category_slug)
    if brand_slug:
        filters.append(or_(Brand.slug == brand_slug, func.lower(Brand.name) == brand_slug.lower()))

    score_expr: Any
    cat_boost = (
        case((ProductCategory.slug == category_boost_slug, 0.25), else_=0.0)
        if category_boost_slug
        else literal(0.0)
    )
    if cleaned_q:
        ts_query = func.plainto_tsquery("english", cleaned_q)
        ts_rank = func.ts_rank_cd(Product.search_tsv, ts_query)
        trgm_sim = func.similarity(Product.title, cleaned_q)
        like_pat = f"%{_escape_like(cleaned_q)}%"
        strict_filters = [
            *filters,
            or_(
                Product.search_tsv.op("@@")(ts_query),
                trgm_sim >= 0.20,
                Product.title.ilike(like_pat, escape="\\"),
                Brand.name.ilike(like_pat, escape="\\"),
            ),
        ]
        # Prioritize exact tsvector matches, boosted by trigram similarity & non-destructive category hint.
        score_expr = (
            case((Product.search_tsv.op("@@")(ts_query), 1.0), else_=0.0) + ts_rank + trgm_sim + cat_boost
        ).label("relevance_score")
        strict_count = int(
            (
                await db.execute(
                    select(func.count(Product.id))
                    .join(ProductCategory, Product.category_id == ProductCategory.id)
                    .outerjoin(Brand, Product.brand_id == Brand.id)
                    .where(and_(*strict_filters))
                )
            ).scalar_one()
        )
        if strict_count > 0:
            filters = strict_filters
            total = strict_count
        else:
            # Semantic OR fallback so natural-language phrases never return zero when matching items exist.
            tokens = [t for t in cleaned_q.split() if len(t) >= 2]
            or_clauses: list[Any] = []
            for tok in tokens[:8]:
                tp = f"%{_escape_like(tok)}%"
                or_clauses.extend(
                    [
                        Product.title.ilike(tp, escape="\\"),
                        Product.description.ilike(tp, escape="\\"),
                        Brand.name.ilike(tp, escape="\\"),
                    ]
                )
            if category_boost_slug:
                or_clauses.append(ProductCategory.slug == category_boost_slug)
            if or_clauses:
                filters = [*filters, or_(*or_clauses)]
                token_hits: Any = literal(0.0)
                for tok in tokens[:8]:
                    tp = f"%{_escape_like(tok)}%"
                    token_hits = token_hits + case(
                        (or_(Product.title.ilike(tp, escape="\\"), Brand.name.ilike(tp, escape="\\")), 0.35),
                        else_=0.0,
                    )
                score_expr = (token_hits + trgm_sim + cat_boost).label("relevance_score")
                total = int(
                    (
                        await db.execute(
                            select(func.count(Product.id))
                            .join(ProductCategory, Product.category_id == ProductCategory.id)
                            .outerjoin(Brand, Product.brand_id == Brand.id)
                            .where(and_(*filters))
                        )
                    ).scalar_one()
                )
            else:
                # Preserve strict empty result for 1-char / SQL wildcard queries (F-07).
                filters = strict_filters
                total = 0
    else:
        score_expr = cat_boost.label("relevance_score")
        total = int(
            (
                await db.execute(
                    select(func.count(Product.id))
                    .join(ProductCategory, Product.category_id == ProductCategory.id)
                    .outerjoin(Brand, Product.brand_id == Brand.id)
                    .where(and_(*filters))
                )
            ).scalar_one()
        )

    variant_count_sq = (
        select(func.count(ProductVariant.id))
        .where(ProductVariant.product_id == Product.id)
        .correlate(Product)
        .scalar_subquery()
        .label("variant_count")
    )
    default_var_sq = (
        select(ProductVariant.id)
        .where(ProductVariant.product_id == Product.id)
        .order_by(ProductVariant.id.asc())
        .limit(1)
        .correlate(Product)
        .scalar_subquery()
        .label("default_variant_id")
    )

    base_stmt: Select[Any] = (
        select(
            Product,
            ProductCategory,
            Brand,
            variant_count_sq,
            default_var_sq,
            score_expr,
        )
        .join(ProductCategory, Product.category_id == ProductCategory.id)
        .outerjoin(Brand, Product.brand_id == Brand.id)
        .where(and_(*filters))
    )

    order_clauses: list[Any]
    if sort == "title_asc":
        order_clauses = [Product.title.asc(), Product.id.asc()]
    elif sort == "title_desc":
        order_clauses = [Product.title.desc(), Product.id.asc()]
    elif sort == "newest":
        order_clauses = [desc(Product.created_at), Product.id.desc()]
    else:  # relevance
        order_clauses = (
            [desc(score_expr), Product.title.asc(), Product.id.asc()]
            if (cleaned_q or category_boost_slug)
            else [Product.title.asc(), Product.id.asc()]
        )

    stmt = base_stmt.order_by(*order_clauses).offset((page - 1) * page_size).limit(page_size)
    rows = (await db.execute(stmt)).all()
    results = [
        (
            r[0],
            r[1],
            r[2],
            int(r[3] or 0),
            r[4],
            float(r[5]) if cleaned_q and r[5] is not None else None,
        )
        for r in rows
    ]
    return results, total


async def get_search_facets(
    db: AsyncSession,
    *,
    include_demo: bool = True,
) -> dict[str, list[dict[str, Any]]]:
    filters = [Product.is_active.is_(True), Product.deleted_at.is_(None)]
    if not include_demo:
        filters.append(Product.is_demo_seed.is_(False))

    cat_rows = (
        await db.execute(
            select(ProductCategory.slug, ProductCategory.name, func.count(Product.id))
            .join(Product, Product.category_id == ProductCategory.id)
            .where(*filters)
            .group_by(ProductCategory.slug, ProductCategory.name)
            .order_by(func.count(Product.id).desc(), ProductCategory.name.asc())
        )
    ).all()
    brand_rows = (
        await db.execute(
            select(Brand.slug, Brand.name, func.count(Product.id))
            .join(Product, Product.brand_id == Brand.id)
            .where(*filters)
            .group_by(Brand.slug, Brand.name)
            .order_by(func.count(Product.id).desc(), Brand.name.asc())
            .limit(20)
        )
    ).all()
    return {
        "categories": [{"slug": r[0], "name": r[1], "count": int(r[2])} for r in cat_rows],
        "brands": [{"slug": r[0] or r[1].lower(), "name": r[1], "count": int(r[2])} for r in brand_rows],
    }


async def get_product_by_id_or_slug(
    db: AsyncSession,
    identifier: str,
) -> tuple[Product, ProductCategory, Brand | None] | None:
    parsed_uuid: uuid.UUID | None = None
    try:
        parsed_uuid = uuid.UUID(identifier)
    except ValueError:
        parsed_uuid = None

    cond = Product.id == parsed_uuid if parsed_uuid is not None else Product.slug == identifier
    stmt = (
        select(Product, ProductCategory, Brand)
        .join(ProductCategory, Product.category_id == ProductCategory.id)
        .outerjoin(Brand, Product.brand_id == Brand.id)
        .where(cond, Product.is_active.is_(True), Product.deleted_at.is_(None))
    )
    row = (await db.execute(stmt)).one_or_none()
    if row is None:
        return None
    return row[0], row[1], row[2]


async def get_variants_for_product(
    db: AsyncSession,
    product_id: uuid.UUID,
) -> list[ProductVariant]:
    stmt = (
        select(ProductVariant)
        .where(ProductVariant.product_id == product_id)
        .order_by(ProductVariant.variant_label.asc(), ProductVariant.id.asc())
    )
    return list((await db.execute(stmt)).scalars().all())


async def get_specs_for_variants(
    db: AsyncSession,
    variant_ids: list[uuid.UUID],
) -> dict[uuid.UUID, list[tuple[ProductSpecification, str | None]]]:
    if not variant_ids:
        return {}
    stmt = (
        select(ProductSpecification, SourceProvenance.source_type)
        .outerjoin(SourceProvenance, ProductSpecification.provenance_id == SourceProvenance.id)
        .where(ProductSpecification.variant_id.in_(variant_ids))
        .order_by(ProductSpecification.attr_key.asc())
    )
    rows = (await db.execute(stmt)).all()
    grouped: dict[uuid.UUID, list[tuple[ProductSpecification, str | None]]] = {vid: [] for vid in variant_ids}
    for spec, source_type in rows:
        grouped.setdefault(spec.variant_id, []).append((spec, source_type))
    return grouped


async def get_variants_with_context(
    db: AsyncSession,
    variant_ids: list[uuid.UUID],
) -> list[tuple[ProductVariant, Product, ProductCategory, Brand | None]]:
    stmt = (
        select(ProductVariant, Product, ProductCategory, Brand)
        .join(Product, ProductVariant.product_id == Product.id)
        .join(ProductCategory, Product.category_id == ProductCategory.id)
        .outerjoin(Brand, Product.brand_id == Brand.id)
        .where(
            ProductVariant.id.in_(variant_ids),
            Product.is_active.is_(True),
            Product.deleted_at.is_(None),
        )
    )
    rows = (await db.execute(stmt)).all()
    return [(r[0], r[1], r[2], r[3]) for r in rows]


async def get_variant_with_product_context(
    db: AsyncSession,
    variant_id: uuid.UUID,
) -> tuple[ProductVariant, Product, ProductCategory, Brand | None] | None:
    stmt = (
        select(ProductVariant, Product, ProductCategory, Brand)
        .join(Product, ProductVariant.product_id == Product.id)
        .join(ProductCategory, Product.category_id == ProductCategory.id)
        .outerjoin(Brand, Product.brand_id == Brand.id)
        .where(ProductVariant.id == variant_id)
    )
    row = (await db.execute(stmt)).one_or_none()
    if row is None:
        return None
    return row[0], row[1], row[2], row[3]


async def get_product_with_context(
    db: AsyncSession,
    product_id: uuid.UUID,
) -> tuple[Product, ProductCategory, Brand | None] | None:
    stmt = (
        select(Product, ProductCategory, Brand)
        .join(ProductCategory, Product.category_id == ProductCategory.id)
        .outerjoin(Brand, Product.brand_id == Brand.id)
        .where(Product.id == product_id)
    )
    row = (await db.execute(stmt)).one_or_none()
    if row is None:
        return None
    return row[0], row[1], row[2]


def _row_to_snapshot(
    v: ProductVariant,
    p_title: str,
    cat_slug: str,
    b_name: str | None,
) -> ExistingVariantSnapshot:
    return ExistingVariantSnapshot(
        variant_id=str(v.id),
        product_id=str(v.product_id),
        product_title=p_title,
        category_slug=cat_slug,
        brand_name=b_name,
        sku_fingerprint=v.sku_fingerprint,
        mpn_or_isbn=v.mpn_or_isbn,
        gtin=v.gtin,
        model_number=v.model_number,
        region_code=v.region_code,
        differentiators=dict(v.differentiators or {}),
    )


async def load_existing_variant_snapshots(
    db: AsyncSession,
    *,
    category_slug: str | None = None,
    brand_name: str | None = None,
    hard_ids: list[str] | None = None,
    sku_fingerprint: str | None = None,
    lexical_limit: int = 250,
) -> list[ExistingVariantSnapshot]:
    """Load exact hard-ID matches (untruncated, incl. siblings) plus bounded lexical pool."""
    by_variant_id: dict[str, ExistingVariantSnapshot] = {}
    matched_product_ids: set[uuid.UUID] = set()

    base_select = (
        select(ProductVariant, Product.title, ProductCategory.slug, Brand.name)
        .join(Product, ProductVariant.product_id == Product.id)
        .join(ProductCategory, Product.category_id == ProductCategory.id)
        .outerjoin(Brand, Product.brand_id == Brand.id)
        .where(Product.deleted_at.is_(None))
    )

    # Pass 1: Exact hard-ID matches — NEVER truncated by lexical_limit (F-05)
    hard_clauses: list[Any] = []
    if hard_ids:
        hard_clauses.append(
            or_(
                ProductVariant.mpn_or_isbn.in_(hard_ids),
                ProductVariant.gtin.in_(hard_ids),
                ProductVariant.model_number.in_(hard_ids),
            )
        )
    if sku_fingerprint:
        hard_clauses.append(ProductVariant.sku_fingerprint == sku_fingerprint)

    if hard_clauses:
        hard_rows = (await db.execute(base_select.where(or_(*hard_clauses)))).all()
        for v, p_title, cat_slug, b_name in hard_rows:
            snap = _row_to_snapshot(v, p_title, cat_slug, b_name)
            by_variant_id[snap.variant_id] = snap
            matched_product_ids.add(v.product_id)

        # Fetch all sibling variants of hard-ID-matched products so multi-variant checks stay complete
        if matched_product_ids:
            sib_rows = (
                await db.execute(base_select.where(ProductVariant.product_id.in_(matched_product_ids)))
            ).all()
            for v, p_title, cat_slug, b_name in sib_rows:
                snap = _row_to_snapshot(v, p_title, cat_slug, b_name)
                by_variant_id.setdefault(snap.variant_id, snap)

    # Pass 2: Bounded brand/category lexical candidate pool for probable-match detection
    lex_clauses: list[Any] = []
    if brand_name:
        lex_clauses.append(func.lower(Brand.name) == brand_name.strip().lower())
    if category_slug:
        lex_clauses.append(ProductCategory.slug == category_slug)
    if lex_clauses:
        lex_rows = (await db.execute(base_select.where(or_(*lex_clauses)).limit(lexical_limit))).all()
        for v, p_title, cat_slug, b_name in lex_rows:
            snap = _row_to_snapshot(v, p_title, cat_slug, b_name)
            by_variant_id.setdefault(snap.variant_id, snap)

    return list(by_variant_id.values())


async def get_provider_config_by_key(
    db: AsyncSession,
    provider_key: str,
) -> ProviderConfig | None:
    return (
        await db.execute(select(ProviderConfig).where(ProviderConfig.provider_key == provider_key))
    ).scalar_one_or_none()


async def get_or_create_seller(
    db: AsyncSession,
    *,
    name: str,
    seller_type: str,
    domain: str | None,
) -> Seller:
    existing = (
        await db.execute(
            select(Seller).where(
                func.lower(Seller.name) == name.strip().lower(),
                Seller.seller_type == seller_type,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    seller = Seller(name=name.strip(), seller_type=seller_type, domain=domain)
    try:
        async with db.begin_nested():
            db.add(seller)
            await db.flush()
    except IntegrityError:
        existing_retry = (
            await db.execute(
                select(Seller).where(
                    func.lower(Seller.name) == name.strip().lower(),
                    Seller.seller_type == seller_type,
                )
            )
        ).scalar_one_or_none()
        if existing_retry is not None:
            return existing_retry
        raise
    return seller


async def get_mapping_by_external_key(
    db: AsyncSession,
    *,
    provider_config_id: uuid.UUID,
    seller_id: uuid.UUID,
    external_item_id: str,
) -> SellerProductMapping | None:
    stmt = select(SellerProductMapping).where(
        SellerProductMapping.provider_config_id == provider_config_id,
        SellerProductMapping.seller_id == seller_id,
        SellerProductMapping.external_item_id == external_item_id,
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def list_quarantine_mappings(
    db: AsyncSession,
    *,
    match_status: str | None = None,
    provider_key: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[tuple[SellerProductMapping, str, str]], int]:
    stmt = (
        select(SellerProductMapping, ProviderConfig.provider_key, Seller.name)
        .join(ProviderConfig, SellerProductMapping.provider_config_id == ProviderConfig.id)
        .join(Seller, SellerProductMapping.seller_id == Seller.id)
    )
    if match_status:
        stmt = stmt.where(SellerProductMapping.match_status == match_status)
    else:
        stmt = stmt.where(
            SellerProductMapping.match_status.in_(("probable_match", "quarantined", "insufficient_evidence"))
        )
    if provider_key:
        stmt = stmt.where(ProviderConfig.provider_key == provider_key)

    total_stmt = select(func.count()).select_from(stmt.subquery())
    total = int((await db.execute(total_stmt)).scalar_one())

    stmt = (
        stmt.order_by(desc(SellerProductMapping.last_seen_at), desc(SellerProductMapping.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = (await db.execute(stmt)).all()
    return [(r[0], str(r[1]), str(r[2])) for r in rows], total


async def get_mapping_with_labels(
    db: AsyncSession,
    mapping_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> tuple[SellerProductMapping, str, str] | None:
    stmt = (
        select(SellerProductMapping, ProviderConfig.provider_key, Seller.name)
        .join(ProviderConfig, SellerProductMapping.provider_config_id == ProviderConfig.id)
        .join(Seller, SellerProductMapping.seller_id == Seller.id)
        .where(SellerProductMapping.id == mapping_id)
    )
    if for_update:
        stmt = stmt.with_for_update(of=SellerProductMapping)
    row = (await db.execute(stmt)).one_or_none()
    if row is None:
        return None
    return row[0], str(row[1]), str(row[2])


async def list_conflict_logs(
    db: AsyncSession,
    *,
    conflict_type: str | None = None,
    resolved_status: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[OfferConflictLog], int]:
    stmt = select(OfferConflictLog)
    if conflict_type:
        stmt = stmt.where(OfferConflictLog.conflict_type == conflict_type)
    if resolved_status:
        stmt = stmt.where(OfferConflictLog.resolved_status == resolved_status)
    total_stmt = select(func.count()).select_from(stmt.subquery())
    total = int((await db.execute(total_stmt)).scalar_one())
    stmt = (
        stmt.order_by(desc(OfferConflictLog.detected_at), desc(OfferConflictLog.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    items = list((await db.execute(stmt)).scalars().all())
    return items, total


async def get_conflict_log_by_id(
    db: AsyncSession,
    conflict_id: uuid.UUID,
    *,
    for_update: bool = False,
) -> OfferConflictLog | None:
    stmt = select(OfferConflictLog).where(OfferConflictLog.id == conflict_id)
    if for_update:
        stmt = stmt.with_for_update()
    return (await db.execute(stmt)).scalar_one_or_none()
