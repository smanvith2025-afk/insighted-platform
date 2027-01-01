"""Business logic for S3 Product Discovery, Spec Comparison, Identity & Quarantine (4A)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_ip, sha256_hex
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery import repository as repo
from app.modules.discovery.identity import (
    ExistingVariantSnapshot,
    build_candidate_identity,
    compute_payload_hash,
    compute_sku_fingerprint,
    detect_incomplete_differentiators,
    evaluate_candidate_match,
    normalize_differentiators,
    sanitize_text,
)
from app.modules.discovery.models import ProductVariant, SellerProductMapping
from app.modules.discovery.query_parser import parse_search_query
from app.modules.discovery.schemas import (
    BrandDTO,
    CategoryDTO,
    CompareSpecRowDTO,
    CompareSpecsResponseDTO,
    CompareSpecValueDTO,
    DataQualitySummaryDTO,
    OfferConflictLogDTO,
    ParsedFilterEchoDTO,
    ProductDetailDTO,
    ProductSearchCardDTO,
    ProductSearchResponseDTO,
    ResolveCandidateRequest,
    ResolveCandidateResponseDTO,
    ResolveConflictRequest,
    ResolveQuarantineRequest,
    SellerProductMappingDTO,
    SpecificationDTO,
    VariantDTO,
)
from app.modules.pricing.models import OfferConflictLog

_TRACKING_PARAMS = frozenset({"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "ref", "tag"})


def _canonical_url_hash(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url.strip())
    filtered_q = [
        (k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k.lower() not in _TRACKING_PARAMS
    ]
    canonical = urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(sorted(filtered_q)), "")
    )
    return sha256_hex(canonical)


def _mapping_to_dto(
    mapping: SellerProductMapping,
    provider_key: str,
    seller_name: str,
) -> SellerProductMappingDTO:
    return SellerProductMappingDTO(
        id=mapping.id,
        provider_config_id=mapping.provider_config_id,
        provider_key=provider_key,
        seller_id=mapping.seller_id,
        seller_name=seller_name,
        external_item_id=mapping.external_item_id,
        external_url=mapping.external_url,
        canonical_variant_id=mapping.canonical_variant_id,
        candidate_variant_id=mapping.candidate_variant_id,
        match_status=mapping.match_status,
        match_confidence=mapping.match_confidence,
        match_signals=dict(mapping.match_signals or {}),
        raw_title=mapping.raw_title,
        raw_identifiers=dict(mapping.raw_identifiers or {}),
        raw_payload_hash=mapping.raw_payload_hash,
        review_notes=mapping.review_notes,
        reviewed_by_id=mapping.reviewed_by_id,
        reviewed_at=mapping.reviewed_at,
        last_seen_at=mapping.last_seen_at,
        created_at=mapping.created_at,
        updated_at=mapping.updated_at,
    )


def _format_spec_value(
    value_numeric: Decimal | None,
    unit: str | None,
    value_text: str | None,
    value_bool: bool | None,
) -> str:
    if value_bool is not None:
        return "Yes" if value_bool else "No"
    if value_numeric is not None:
        num_str = f"{value_numeric.normalize():f}"
        return f"{num_str} {unit}".strip() if unit else num_str
    if value_text:
        return value_text
    return "Not verified"


async def browse_categories(
    db: AsyncSession,
    *,
    parent_id: uuid.UUID | None = None,
    include_demo: bool = True,
) -> list[CategoryDTO]:
    rows = await repo.list_categories(db, parent_id=parent_id, include_demo=include_demo)
    return [
        CategoryDTO(
            id=cat.id,
            parent_id=cat.parent_id,
            slug=cat.slug,
            name=cat.name,
            spec_schema_json=dict(cat.spec_schema_json or {}),
            product_count=count,
        )
        for cat, count in rows
    ]


async def browse_brands(
    db: AsyncSession,
    *,
    q: str | None = None,
    category_slug: str | None = None,
    page: int = 1,
    page_size: int = 30,
) -> tuple[list[BrandDTO], int]:
    brands, total = await repo.list_brands(db, q=q, category_slug=category_slug, page=page, page_size=page_size)
    return [BrandDTO.model_validate(b) for b in brands], total


async def search_catalog(
    db: AsyncSession,
    *,
    q: str | None = None,
    category_slug: str | None = None,
    brand_slug: str | None = None,
    include_demo: bool = True,
    sort: str = "relevance",
    page: int = 1,
    page_size: int = 20,
) -> tuple[ProductSearchResponseDTO, int]:
    parsed = parse_search_query(q)
    # Only hard-filter when caller explicitly supplied category_slug.
    # Natural-language category hints act strictly as non-destructive ranking boosts (F-07).
    category_boost = parsed.category_hint if not category_slug else None

    rows, total = await repo.search_products(
        db,
        query_text=parsed.search_text if q else "",
        category_slug=category_slug,
        category_boost_slug=category_boost,
        brand_slug=brand_slug,
        include_demo=include_demo,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    facets = await repo.get_search_facets(db, include_demo=include_demo)

    items = [
        ProductSearchCardDTO(
            id=prod.id,
            slug=prod.slug,
            title=prod.title,
            description=prod.description,
            category_slug=cat.slug,
            category_name=cat.name,
            brand_name=brand.name if brand else None,
            variant_count=v_count,
            default_variant_id=default_vid,
            is_demo_seed=prod.is_demo_seed,
            relevance_score=round(score, 4) if score is not None else None,
        )
        for prod, cat, brand, v_count, default_vid, score in rows
    ]

    notices: list[str] = ["Checkpoint 4A catalog foundation: live seller offers and prices are not yet enabled."]
    if any(item.is_demo_seed for item in items):
        notices.append(
            "Items flagged is_demo_seed=true are labelled starter catalog entries "
            "with zero fabricated prices or offers."
        )
    if parsed.min_price_hint_inr is not None or parsed.max_price_hint_inr is not None:
        notices.append(
            "Price range hints parsed from query are echoed for transparency; "
            "price filtering activates in Checkpoint 4C."
        )

    resp = ProductSearchResponseDTO(
        items=items,
        parsed_filters=ParsedFilterEchoDTO(
            raw_query=parsed.raw_query,
            search_text=parsed.search_text,
            category_hint=parsed.category_hint,
            min_price_hint_inr=parsed.min_price_hint_inr,
            max_price_hint_inr=parsed.max_price_hint_inr,
            exam_allowed_hint=parsed.exam_allowed_hint,
            notes=parsed.notes,
        ),
        facets=facets,
        data_notices=notices,
    )
    return resp, total


async def get_product_detail(
    db: AsyncSession,
    identifier: str,
) -> ProductDetailDTO:
    from app.modules.discovery.open_world.notebookcheck_price import (
        classify_offer_provenance,
        find_verified_price_consensus,
        is_international_reference_offer,
        is_plausible_laptop_price_inr,
        select_best_offer_with_provenance,
    )
    from app.modules.discovery.open_world.source_trust import classify_source_trust
    from app.modules.pricing.models import Offer, Seller

    found = await repo.get_product_by_id_or_slug(db, identifier)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")
    prod, cat, brand = found
    variants = await repo.get_variants_for_product(db, prod.id)
    var_ids = [v.id for v in variants]
    specs_map = await repo.get_specs_for_variants(db, var_ids)

    offers_by_var: dict[uuid.UUID, list[tuple[Offer, str, str | None, str | None]]] = {
        vid: [] for vid in var_ids
    }
    if var_ids:
        offer_rows = (
            await db.execute(
                select(Offer, Seller.name, Seller.seller_type, Seller.domain)
                .join(Seller, Seller.id == Offer.seller_id)
                .where(
                    Offer.variant_id.in_(var_ids),
                    Offer.is_active.is_(True),
                    Offer.anomaly_flagged.is_(False),
                )
            )
        ).all()
        for off, sname, stype, sdom in offer_rows:
            offers_by_var.setdefault(off.variant_id, []).append((off, sname, stype, sdom))

    variant_dtos: list[VariantDTO] = []
    available_diffs: dict[str, set[str]] = {}
    for var in variants:
        for k, v in (var.differentiators or {}).items():
            available_diffs.setdefault(str(k), set()).add(str(v))
        raw_specs = specs_map.get(var.id, [])
        spec_dtos = [
            SpecificationDTO(
                attr_key=s.attr_key,
                value_numeric=s.value_numeric,
                unit=s.unit,
                value_text=s.value_text,
                value_bool=s.value_bool,
                is_verified=s.is_verified,
                source_type=src_type,
            )
            for s, src_type in raw_specs
        ]

        var_offers = offers_by_var.get(var.id, [])
        product_ctx = (
            f"{prod.title} {var.variant_label} "
            + " ".join(
                (sp.value_text or f"{sp.value_numeric} {sp.unit or ''}".strip())
                for sp, _ in raw_specs
            )
            if cat.slug == "laptops-workstations"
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
        all_price_sources = [
            {
                "price_inr": str(off.current_price),
                "price_state": off.price_state,
                **classify_offer_provenance(off, sname, stype, sdom),
            }
            for off, sname, stype, sdom in valid_alt_offers
        ][:5]

        variant_dtos.append(
            VariantDTO(
                id=var.id,
                product_id=var.product_id,
                sku_fingerprint=var.sku_fingerprint,
                variant_label=var.variant_label,
                differentiators=dict(var.differentiators or {}),
                mpn_or_isbn=var.mpn_or_isbn,
                gtin=var.gtin,
                model_number=var.model_number,
                region_code=var.region_code,
                generation_year=var.generation_year,
                identity_status=var.identity_status,
                primary_image_url=var.primary_image_url,
                is_demo_seed=var.is_demo_seed,
                specifications=spec_dtos,
                price_inr=best_offer.current_price if best_offer is not None else None,
                price_provenance=best_prov,
                secondary_price_reference=secondary_ref,
                all_price_sources=all_price_sources,
            )
        )

    notices: list[str] = []
    if prod.is_demo_seed:
        notices.append(
            "Demo starter catalog record (is_demo_seed=true): no seller offers, prices, or ratings fabricated."
        )

    return ProductDetailDTO(
        id=prod.id,
        slug=prod.slug,
        title=prod.title,
        family_slug=prod.family_slug,
        family_name=prod.family_name,
        description=prod.description,
        is_active=prod.is_active,
        is_demo_seed=prod.is_demo_seed,
        created_at=prod.created_at,
        category=CategoryDTO(
            id=cat.id,
            parent_id=cat.parent_id,
            slug=cat.slug,
            name=cat.name,
            spec_schema_json=dict(cat.spec_schema_json or {}),
            product_count=0,
        ),
        brand=BrandDTO.model_validate(brand) if brand else None,
        variants=variant_dtos,
        available_differentiators={k: sorted(vals) for k, vals in sorted(available_diffs.items())},
        data_notices=notices,
    )


async def list_product_variants(
    db: AsyncSession,
    product_id: uuid.UUID,
    *,
    include_specs: bool = True,
) -> list[VariantDTO]:
    detail = await get_product_detail(db, str(product_id))
    if include_specs:
        return detail.variants
    return [v.model_copy(update={"specifications": []}) for v in detail.variants]


async def compare_variant_specs(
    db: AsyncSession,
    variant_ids: list[uuid.UUID],
    *,
    diff_only: bool = False,
) -> CompareSpecsResponseDTO:
    if len(variant_ids) < 2 or len(variant_ids) > 4:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide between 2 and 4 distinct variant IDs to compare.",
        )
    if len(set(variant_ids)) != len(variant_ids):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Duplicate variant IDs are not allowed.",
        )

    rows = await repo.get_variants_with_context(db, variant_ids)
    by_id = {v.id: (v, p, c, b) for v, p, c, b in rows}
    missing = [str(vid) for vid in variant_ids if vid not in by_id]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Variant(s) not found: {', '.join(missing)}",
        )

    specs_map = await repo.get_specs_for_variants(db, variant_ids)
    all_keys: set[str] = set()
    spec_lookup: dict[uuid.UUID, dict[str, tuple[Any, str | None]]] = {}
    for vid in variant_ids:
        entries: dict[str, tuple[Any, str | None]] = {}
        for spec, src_type in specs_map.get(vid, []):
            entries[spec.attr_key] = (spec, src_type)
            all_keys.add(spec.attr_key)
        spec_lookup[vid] = entries

    # Always include normalized differentiators as comparable rows even before specs are populated.
    for vid in variant_ids:
        for k in by_id[vid][0].differentiators or {}:
            all_keys.add(str(k))

    headers: list[dict[str, Any]] = []
    for vid in variant_ids:
        v_obj, p_obj, c_obj, b_obj = by_id[vid]
        headers.append(
            {
                "variant_id": str(vid),
                "product_title": p_obj.title,
                "variant_label": v_obj.variant_label,
                "brand_name": b_obj.name if b_obj is not None else None,
                "category_slug": c_obj.slug,
                "model_number": v_obj.model_number,
                "is_demo_seed": v_obj.is_demo_seed,
            }
        )

    attribute_rows: list[CompareSpecRowDTO] = []
    unverified_warnings: list[str] = []
    for key in sorted(all_keys):
        values: list[CompareSpecValueDTO] = []
        unit: str | None = None
        for vid in variant_ids:
            spec_pair = spec_lookup[vid].get(key)
            if spec_pair is not None:
                spec_obj, src_type = spec_pair
                unit = unit or spec_obj.unit
                display = _format_spec_value(
                    spec_obj.value_numeric, spec_obj.unit, spec_obj.value_text, spec_obj.value_bool
                )
                values.append(
                    CompareSpecValueDTO(
                        variant_id=vid,
                        display_value=display,
                        is_verified=bool(spec_obj.is_verified),
                        source_type=src_type,
                    )
                )
            else:
                diff_val = (by_id[vid][0].differentiators or {}).get(key)
                values.append(
                    CompareSpecValueDTO(
                        variant_id=vid,
                        display_value=str(diff_val) if diff_val is not None else "Not verified",
                        is_verified=False,
                        source_type=None,
                    )
                )

        all_equal = len({v.display_value for v in values}) == 1
        if diff_only and all_equal:
            continue
        if any(not v.is_verified for v in values):
            unverified_warnings.append(f"Attribute '{key}' includes unverified or missing values.")
        attribute_rows.append(
            CompareSpecRowDTO(
                attr_key=key,
                label=key.replace("_", " ").title(),
                unit=unit,
                values=values,
                all_equal=all_equal,
            )
        )

    return CompareSpecsResponseDTO(
        variants=headers,
        attribute_rows=attribute_rows,
        unverified_warnings=unverified_warnings,
    )


async def admin_resolve_candidate_identity(
    db: AsyncSession,
    *,
    admin_user: User,
    payload: ResolveCandidateRequest,
    client_ip: str | None,
) -> ResolveCandidateResponseDTO:
    """Deterministically resolve an external candidate record into exact match or quarantine."""
    provider = await repo.get_provider_config_by_key(db, payload.provider_key)
    if provider is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Provider config '{payload.provider_key}' not found.",
        )

    candidate = build_candidate_identity(
        raw_title=payload.raw_title,
        brand_name=payload.brand_name,
        category_slug=payload.category_slug,
        raw_mpn=payload.mpn,
        raw_isbn=payload.isbn,
        raw_gtin=payload.gtin,
        raw_model_number=payload.model_number,
        region_code=payload.region_code,
        differentiators=payload.differentiators,
    )

    seller = await repo.get_or_create_seller(
        db,
        name=sanitize_text(payload.seller_name, max_len=180),
        seller_type=payload.seller_type,
        domain=sanitize_text(payload.seller_domain, max_len=180) if payload.seller_domain else None,
    )

    raw_identifiers: dict[str, Any] = {
        "mpn": candidate.mpn,
        "isbn13": candidate.isbn13,
        "gtin": candidate.gtin,
        "model_number": candidate.model_number,
        "region_code": candidate.region_code,
        "differentiators": candidate.differentiators,
        "brand_name": candidate.brand_name,
        "category_slug": candidate.category_slug,
    }
    payload_hash = compute_payload_hash(
        {
            "title": candidate.raw_title,
            "brand": candidate.brand_name,
            "category_slug": candidate.category_slug,
            "identifiers": raw_identifiers,
        }
    )
    now = datetime.now(UTC)

    async def _handle_replay(existing: SellerProductMapping) -> ResolveCandidateResponseDTO:
        # Idempotent replay: preserve original raw_payload_hash & admin decisions (F-06).
        existing.last_seen_at = now
        conflict_logged = False
        conflict_log_id: uuid.UUID | None = None
        payload_changed = existing.raw_payload_hash != payload_hash
        if payload_changed:
            target_vid = existing.canonical_variant_id or existing.candidate_variant_id
            conflicts_found: list[dict[str, str]] = []
            if target_vid is not None:
                target_ctx = await repo.get_variant_with_product_context(db, target_vid)
                if target_ctx is not None:
                    t_var, t_prod, t_cat, t_brand = target_ctx
                    t_snap = ExistingVariantSnapshot(
                        variant_id=str(t_var.id),
                        product_id=str(t_prod.id),
                        product_title=t_prod.title,
                        category_slug=t_cat.slug,
                        brand_name=t_brand.name if t_brand else None,
                        sku_fingerprint=t_var.sku_fingerprint,
                        mpn_or_isbn=t_var.mpn_or_isbn,
                        gtin=t_var.gtin,
                        model_number=t_var.model_number,
                        region_code=t_var.region_code,
                        differentiators=dict(t_var.differentiators or {}),
                    )
                    re_eval = evaluate_candidate_match(candidate, [t_snap])
                    conflicts_found = re_eval.conflicts
                    if conflicts_found:
                        # Avoid duplicate pending rows for the exact same incoming payload hash.
                        prior_conflicts = (
                            (
                                await db.execute(
                                    select(OfferConflictLog).where(
                                        OfferConflictLog.variant_id == target_vid,
                                        OfferConflictLog.conflict_type == "identity_conflict",
                                        OfferConflictLog.resolved_status == "pending_review",
                                    )
                                )
                            )
                            .scalars()
                            .all()
                        )
                        matching_existing = next(
                            (
                                c
                                for c in prior_conflicts
                                if (c.value_b or {}).get("incoming_hash") == payload_hash
                                and (c.value_b or {}).get("mapping_id") == str(existing.id)
                            ),
                            None,
                        )
                        if matching_existing is not None:
                            conflict_log_id = matching_existing.id
                        else:
                            conflict = OfferConflictLog(
                                variant_id=target_vid,
                                conflict_type="identity_conflict",
                                value_a={
                                    "external_item_id": existing.external_item_id,
                                    "original_payload_hash": existing.raw_payload_hash,
                                    "original_identifiers": dict(existing.raw_identifiers or {}),
                                },
                                value_b={
                                    "mapping_id": str(existing.id),
                                    "incoming_hash": payload_hash,
                                    "incoming_identifiers": raw_identifiers,
                                    "conflicts": conflicts_found,
                                },
                                resolution_rule="preserve_existing_binding_quarantine_diff",
                                resolved_status="pending_review",
                            )
                            db.add(conflict)
                            await db.flush()
                            conflict_logged = True
                            conflict_log_id = conflict.id
            db.add(
                AuditLog(
                    actor_user_id=admin_user.id,
                    action="identity.replay_payload_changed",
                    resource_type="seller_product_mapping",
                    resource_id=str(existing.id),
                    ip_hash=hash_ip(client_ip),
                    metadata_json={
                        "provider_key": provider.provider_key,
                        "previous_hash": existing.raw_payload_hash,
                        "incoming_hash": payload_hash,
                        "match_status": existing.match_status,
                        "conflict_logged": conflict_logged,
                        "conflict_log_id": str(conflict_log_id) if conflict_log_id else None,
                    },
                )
            )

        await db.commit()
        await db.refresh(existing)
        return ResolveCandidateResponseDTO(
            mapping=_mapping_to_dto(existing, provider.provider_key, seller.name),
            classification="idempotent_replay",
            idempotent_replay=True,
            conflict_logged=conflict_logged,
            conflict_log_id=conflict_log_id,
        )

    existing = await repo.get_mapping_by_external_key(
        db,
        provider_config_id=provider.id,
        seller_id=seller.id,
        external_item_id=payload.external_item_id.strip(),
    )
    if existing is not None:
        return await _handle_replay(existing)

    hard_ids = [i for i in [candidate.isbn13, candidate.mpn, candidate.gtin, candidate.model_number] if i]
    primary_id = candidate.isbn13 or candidate.mpn or candidate.model_number or candidate.gtin
    computed_fp = (
        compute_sku_fingerprint(
            category_family=candidate.category_slug or "general",
            brand_name=candidate.brand_name,
            primary_id=primary_id,
            differentiators=candidate.differentiators,
            region_code=candidate.region_code,
        )
        if primary_id
        else None
    )
    snapshots = await repo.load_existing_variant_snapshots(
        db,
        category_slug=candidate.category_slug,
        brand_name=candidate.brand_name,
        hard_ids=hard_ids,
        sku_fingerprint=computed_fp,
    )
    decision = evaluate_candidate_match(candidate, snapshots)

    mapping = SellerProductMapping(
        provider_config_id=provider.id,
        seller_id=seller.id,
        external_item_id=payload.external_item_id.strip(),
        external_url=payload.external_url,
        external_url_hash=_canonical_url_hash(payload.external_url),
        canonical_variant_id=uuid.UUID(decision.canonical_variant_id) if decision.canonical_variant_id else None,
        candidate_variant_id=uuid.UUID(decision.candidate_variant_id) if decision.candidate_variant_id else None,
        match_status=decision.mapping_status,
        match_confidence=decision.confidence,
        match_signals=decision.signals,
        raw_title=candidate.raw_title,
        raw_identifiers=raw_identifiers,
        raw_payload_hash=payload_hash,
        last_seen_at=now,
        created_at=now,
        updated_at=now,
    )
    try:
        async with db.begin_nested():
            db.add(mapping)
            await db.flush()
    except IntegrityError:
        concurrent_existing = await repo.get_mapping_by_external_key(
            db,
            provider_config_id=provider.id,
            seller_id=seller.id,
            external_item_id=payload.external_item_id.strip(),
        )
        if concurrent_existing is not None:
            return await _handle_replay(concurrent_existing)
        raise

    conflict_logged = False
    conflict_log_id = None
    if decision.conflicts and decision.candidate_variant_id:
        conflict = OfferConflictLog(
            variant_id=uuid.UUID(decision.candidate_variant_id),
            conflict_type="identity_conflict",
            value_a={
                "source": "canonical_variant",
                "variant_id": decision.candidate_variant_id,
            },
            value_b={
                "source": "incoming_candidate",
                "mapping_id": str(mapping.id),
                "provider_key": provider.provider_key,
                "external_item_id": mapping.external_item_id,
                "conflicts": decision.conflicts,
            },
            resolution_rule="hard_reject_auto_merge_quarantine",
            resolved_status="pending_review",
        )
        db.add(conflict)
        await db.flush()
        conflict_logged = True
        conflict_log_id = conflict.id

    db.add(
        AuditLog(
            actor_user_id=admin_user.id,
            action="identity.resolve_candidate",
            resource_type="seller_product_mapping",
            resource_id=str(mapping.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "provider_key": provider.provider_key,
                "classification": decision.classification,
                "match_status": decision.mapping_status,
                "conflict_logged": conflict_logged,
            },
        )
    )
    await db.commit()
    await db.refresh(mapping)
    return ResolveCandidateResponseDTO(
        mapping=_mapping_to_dto(mapping, provider.provider_key, seller.name),
        classification=decision.classification,
        idempotent_replay=False,
        conflict_logged=conflict_logged,
        conflict_log_id=conflict_log_id,
    )


async def admin_list_quarantine(
    db: AsyncSession,
    *,
    match_status: str | None = None,
    provider_key: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[SellerProductMappingDTO], int]:
    rows, total = await repo.list_quarantine_mappings(
        db,
        match_status=match_status,
        provider_key=provider_key,
        page=page,
        page_size=page_size,
    )
    return [_mapping_to_dto(m, pkey, sname) for m, pkey, sname in rows], total


async def admin_get_quarantine_mapping(
    db: AsyncSession,
    mapping_id: uuid.UUID,
) -> SellerProductMappingDTO:
    row = await repo.get_mapping_with_labels(db, mapping_id)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found.")
    return _mapping_to_dto(*row)


async def admin_resolve_quarantine(
    db: AsyncSession,
    *,
    admin_user: User,
    mapping_id: uuid.UUID,
    payload: ResolveQuarantineRequest,
    client_ip: str | None,
) -> SellerProductMappingDTO:
    # Acquire row-level FOR UPDATE lock to prevent concurrent double-resolution (F-03).
    row = await repo.get_mapping_with_labels(db, mapping_id, for_update=True)
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Mapping not found.")
    mapping, provider_key, seller_name = row

    if mapping.match_status in {"exact_match", "rejected"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Mapping is already resolved with status '{mapping.match_status}'.",
        )

    now = datetime.now(UTC)
    prior_status = mapping.match_status
    override_reasons: list[str] = []
    used_override = False
    conflicts_resolved = 0

    if payload.action == "approve_merge":
        target_id = payload.target_variant_id or mapping.candidate_variant_id
        if target_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="target_variant_id is required to approve a merge.",
            )
        target_ctx = await repo.get_variant_with_product_context(db, target_id)
        if target_ctx is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Target canonical variant not found.",
            )
        target_var, target_prod, target_cat, target_brand = target_ctx
        if not target_prod.is_active or target_prod.deleted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot merge into an inactive or soft-deleted product.",
            )

        # Re-evaluate compatibility against the target variant before merging (F-02).
        raw_ids = dict(mapping.raw_identifiers or {})
        cand = build_candidate_identity(
            raw_title=mapping.raw_title,
            brand_name=raw_ids.get("brand_name"),
            category_slug=raw_ids.get("category_slug"),
            raw_mpn=raw_ids.get("mpn"),
            raw_isbn=raw_ids.get("isbn13"),
            raw_gtin=raw_ids.get("gtin"),
            raw_model_number=raw_ids.get("model_number"),
            region_code=str(raw_ids.get("region_code") or "IN"),
            differentiators=dict(raw_ids.get("differentiators") or {}),
        )
        t_snap = ExistingVariantSnapshot(
            variant_id=str(target_var.id),
            product_id=str(target_prod.id),
            product_title=target_prod.title,
            category_slug=target_cat.slug,
            brand_name=target_brand.name if target_brand else None,
            sku_fingerprint=target_var.sku_fingerprint,
            mpn_or_isbn=target_var.mpn_or_isbn,
            gtin=target_var.gtin,
            model_number=target_var.model_number,
            region_code=target_var.region_code,
            differentiators=dict(target_var.differentiators or {}),
        )
        re_eval = evaluate_candidate_match(cand, [t_snap])
        incomplete_diffs = detect_incomplete_differentiators(
            cand.differentiators, normalize_differentiators(t_snap.differentiators)
        )
        if re_eval.conflicts:
            override_reasons.append("hard_identifier_or_variant_conflict")
        if incomplete_diffs:
            override_reasons.append("incomplete_variant_differentiators")
        if prior_status == "quarantined" and not override_reasons:
            override_reasons.append("quarantined_mapping_requires_explicit_override")

        if override_reasons:
            if not payload.force_override:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        f"Merge blocked due to compatibility/quarantine checks ({', '.join(override_reasons)}). "
                        "Provide force_override=true and a rationale (min 10 chars) to explicitly override."
                    ),
                )
            notes_clean = sanitize_text(payload.review_notes or "", max_len=1000)
            if len(notes_clean) < 10:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="force_override requires review_notes rationale of at least 10 characters.",
                )
            used_override = True

        # Update any pending OfferConflictLog rows linked to this mapping.
        pending_logs = (
            (
                await db.execute(
                    select(OfferConflictLog).where(
                        OfferConflictLog.conflict_type == "identity_conflict",
                        OfferConflictLog.resolved_status == "pending_review",
                    )
                )
            )
            .scalars()
            .all()
        )
        for clog in pending_logs:
            if (clog.value_b or {}).get("mapping_id") == str(mapping.id):
                clog.resolved_status = "confirmed"
                clog.resolved_by_id = admin_user.id
                clog.resolved_at = now
                conflicts_resolved += 1

        mapping.canonical_variant_id = target_var.id
        mapping.match_status = "exact_match"

    elif payload.action == "create_new_variant":
        if payload.new_product_id is None or not payload.new_variant_label:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="new_product_id and new_variant_label are required to create a new variant.",
            )
        prod_ctx = await repo.get_product_with_context(db, payload.new_product_id)
        if prod_ctx is None or not prod_ctx[0].is_active or prod_ctx[0].deleted_at is not None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Active target product not found.",
            )
        prod, cat, brand = prod_ctx
        raw_ids = dict(mapping.raw_identifiers or {})
        primary_id = (
            raw_ids.get("isbn13")
            or raw_ids.get("mpn")
            or raw_ids.get("model_number")
            or raw_ids.get("gtin")
            or mapping.external_item_id
        )
        norm_diffs = normalize_differentiators(dict(raw_ids.get("differentiators") or {}))
        region = str(raw_ids.get("region_code") or "IN")
        # Canonical fingerprint MUST match normal ingestion & seed (category.slug, brand.name) (F-03).
        fp = compute_sku_fingerprint(
            category_family=cat.slug,
            brand_name=brand.name if brand else None,
            primary_id=str(primary_id),
            differentiators=norm_diffs,
            region_code=region,
        )
        existing_fp = (
            await db.execute(select(ProductVariant).where(ProductVariant.sku_fingerprint == fp))
        ).scalar_one_or_none()
        if existing_fp is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A variant with the same deterministic sku_fingerprint already exists.",
            )
        new_var = ProductVariant(
            product_id=prod.id,
            sku_fingerprint=fp,
            variant_label=sanitize_text(payload.new_variant_label, max_len=255),
            differentiators=norm_diffs,
            mpn_or_isbn=raw_ids.get("isbn13") or raw_ids.get("mpn"),
            gtin=raw_ids.get("gtin"),
            model_number=raw_ids.get("model_number"),
            region_code=region,
            is_demo_seed=False,
        )
        try:
            async with db.begin_nested():
                db.add(new_var)
                await db.flush()
        except IntegrityError as exc:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A variant with the same deterministic sku_fingerprint already exists.",
            ) from exc
        mapping.canonical_variant_id = new_var.id
        mapping.match_status = "exact_match"

    else:  # reject
        mapping.canonical_variant_id = None
        mapping.match_status = "rejected"
        pending_logs = (
            (
                await db.execute(
                    select(OfferConflictLog).where(
                        OfferConflictLog.conflict_type == "identity_conflict",
                        OfferConflictLog.resolved_status == "pending_review",
                    )
                )
            )
            .scalars()
            .all()
        )
        for clog in pending_logs:
            if (clog.value_b or {}).get("mapping_id") == str(mapping.id):
                clog.resolved_status = "dismissed"
                clog.resolved_by_id = admin_user.id
                clog.resolved_at = now
                conflicts_resolved += 1

    mapping.review_notes = sanitize_text(payload.review_notes, max_len=1000) if payload.review_notes else None
    mapping.reviewed_by_id = admin_user.id
    mapping.reviewed_at = now
    mapping.updated_at = now

    db.add(
        AuditLog(
            actor_user_id=admin_user.id,
            action=f"quarantine.{payload.action}",
            resource_type="seller_product_mapping",
            resource_id=str(mapping.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "prior_status": prior_status,
                "new_status": mapping.match_status,
                "canonical_variant_id": str(mapping.canonical_variant_id)
                if mapping.canonical_variant_id
                else None,
                "force_override": used_override,
                "override_reasons": override_reasons,
                "conflicts_resolved": conflicts_resolved,
            },
        )
    )
    await db.commit()
    await db.refresh(mapping)
    return _mapping_to_dto(mapping, provider_key, seller_name)


async def admin_list_conflicts(
    db: AsyncSession,
    *,
    conflict_type: str | None = None,
    resolved_status: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[OfferConflictLogDTO], int]:
    rows, total = await repo.list_conflict_logs(
        db,
        conflict_type=conflict_type,
        resolved_status=resolved_status,
        page=page,
        page_size=page_size,
    )
    return [
        OfferConflictLogDTO(
            id=c.id,
            variant_id=c.variant_id,
            offer_id=c.offer_id,
            conflict_type=c.conflict_type,
            source_a_provenance_id=c.source_a_provenance_id,
            source_b_provenance_id=c.source_b_provenance_id,
            value_a=dict(c.value_a or {}),
            value_b=dict(c.value_b or {}),
            delta_pct=c.delta_pct,
            resolution_rule=c.resolution_rule,
            resolved_status=c.resolved_status,
            resolved_by_id=c.resolved_by_id,
            resolved_at=c.resolved_at,
            detected_at=c.detected_at,
        )
        for c in rows
    ], total


async def admin_resolve_conflict(
    db: AsyncSession,
    *,
    admin_user: User,
    conflict_id: uuid.UUID,
    payload: ResolveConflictRequest,
    client_ip: str | None = None,
) -> OfferConflictLogDTO:
    """Resolve a pending conflict or price-jump anomaly with FOR UPDATE locking and audit logging.

    Preserves immutable `value_a`/`value_b` source evidence. Returns HTTP 409 if already resolved.
    - Account-scoped fail-closed rate limiting (C-08).
    - Rejects `clear_offer_anomaly=True` when `resolved_status='confirmed'` (C-06).
    - Keeps `offer.anomaly_flagged=True` if other pending `price_jump_anomaly` conflicts exist (C-06).
    - Invalidates variant pricing caches when `anomaly_flagged` is cleared (C-06).
    """
    from sqlalchemy import func

    from app.core.rate_limit import enforce_rate_limit
    from app.modules.pricing.models import Offer, OfferConflictLog
    from app.modules.pricing.service import invalidate_variant_pricing_caches

    await enforce_rate_limit(
        scope="admin_conflict_resolve_user",
        identifier=str(admin_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )

    if payload.clear_offer_anomaly and payload.resolved_status == "confirmed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Cannot clear anomaly_flagged while confirming an anomaly conflict.",
        )

    conflict = await repo.get_conflict_log_by_id(db, conflict_id, for_update=True)
    if conflict is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conflict log entry not found.",
        )
    if conflict.resolved_status != "pending_review":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Conflict is already resolved with status '{conflict.resolved_status}'.",
        )

    now = datetime.now(UTC)
    clean_note = sanitize_text(payload.resolution_note, max_len=500) if payload.resolution_note else None
    conflict.resolved_status = payload.resolved_status
    conflict.resolved_by_id = admin_user.id
    conflict.resolved_at = now

    cleared_anomaly = False
    remaining_pending_anomalies: int | None = None
    if payload.clear_offer_anomaly and payload.resolved_status == "dismissed" and conflict.offer_id is not None:
        offer = (
            await db.execute(select(Offer).where(Offer.id == conflict.offer_id).with_for_update())
        ).scalar_one_or_none()
        if offer is not None and offer.anomaly_flagged:
            remaining_pending_anomalies = int(
                (
                    await db.execute(
                        select(func.count(OfferConflictLog.id)).where(
                            OfferConflictLog.offer_id == conflict.offer_id,
                            OfferConflictLog.conflict_type == "price_jump_anomaly",
                            OfferConflictLog.resolved_status == "pending_review",
                            OfferConflictLog.id != conflict.id,
                        )
                    )
                ).scalar_one()
            )
            if remaining_pending_anomalies == 0:
                offer.anomaly_flagged = False
                cleared_anomaly = True

    db.add(
        AuditLog(
            actor_user_id=admin_user.id,
            action="data_quality.conflict_resolved",
            resource_type="offer_conflict_log",
            resource_id=str(conflict.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "conflict_type": conflict.conflict_type,
                "resolved_status": payload.resolved_status,
                "offer_id": str(conflict.offer_id) if conflict.offer_id else None,
                "clear_offer_anomaly_requested": payload.clear_offer_anomaly,
                "cleared_offer_anomaly": cleared_anomaly,
                "remaining_pending_anomalies": remaining_pending_anomalies,
                "resolution_note": clean_note,
            },
        )
    )
    await db.commit()
    await db.refresh(conflict)
    if cleared_anomaly:
        await invalidate_variant_pricing_caches({conflict.variant_id})
    return OfferConflictLogDTO(
        id=conflict.id,
        variant_id=conflict.variant_id,
        offer_id=conflict.offer_id,
        conflict_type=conflict.conflict_type,
        source_a_provenance_id=conflict.source_a_provenance_id,
        source_b_provenance_id=conflict.source_b_provenance_id,
        value_a=dict(conflict.value_a or {}),
        value_b=dict(conflict.value_b or {}),
        delta_pct=conflict.delta_pct,
        resolution_rule=conflict.resolution_rule,
        resolved_status=conflict.resolved_status,
        resolved_by_id=conflict.resolved_by_id,
        resolved_at=conflict.resolved_at,
        detected_at=conflict.detected_at,
    )


async def admin_get_data_quality_summary(db: AsyncSession) -> DataQualitySummaryDTO:
    """Return directly measured PostgreSQL data-quality, identity, pricing, and review metrics."""
    from app.modules.discovery.models import Product
    from app.modules.pricing.models import Offer
    from app.modules.reviews.models import (
        Review,
        ReviewAuthenticityAssessment,
        StudentExperience,
    )
    from app.modules.specifications.models import ProductSpecification

    products_total = int((await db.execute(select(func.count(Product.id)))).scalar_one())
    products_demo = int(
        (await db.execute(select(func.count(Product.id)).where(Product.is_demo_seed.is_(True)))).scalar_one()
    )
    variants_total = int((await db.execute(select(func.count(ProductVariant.id)))).scalar_one())
    variants_demo = int(
        (
            await db.execute(
                select(func.count(ProductVariant.id)).where(ProductVariant.is_demo_seed.is_(True))
            )
        ).scalar_one()
    )
    variants_with_model = int(
        (
            await db.execute(
                select(func.count(ProductVariant.id)).where(ProductVariant.model_number.is_not(None))
            )
        ).scalar_one()
    )
    variants_with_mpn = int(
        (
            await db.execute(
                select(func.count(ProductVariant.id)).where(ProductVariant.mpn_or_isbn.is_not(None))
            )
        ).scalar_one()
    )
    variants_with_gtin = int(
        (
            await db.execute(
                select(func.count(ProductVariant.id)).where(ProductVariant.gtin.is_not(None))
            )
        ).scalar_one()
    )

    specs_total = int((await db.execute(select(func.count(ProductSpecification.id)))).scalar_one())
    specs_verified = int(
        (
            await db.execute(
                select(func.count(ProductSpecification.id)).where(
                    ProductSpecification.is_verified.is_(True)
                )
            )
        ).scalar_one()
    )
    specs_conflicted = int(
        (
            await db.execute(
                select(func.count(ProductSpecification.id)).where(
                    ProductSpecification.has_spec_conflict.is_(True)
                )
            )
        ).scalar_one()
    )

    map_rows = (
        await db.execute(
            select(SellerProductMapping.match_status, func.count(SellerProductMapping.id)).group_by(
                SellerProductMapping.match_status
            )
        )
    ).all()
    mappings_by_status = {str(k): int(v) for k, v in map_rows}

    conflict_rows = (
        await db.execute(
            select(OfferConflictLog.resolved_status, func.count(OfferConflictLog.id)).group_by(
                OfferConflictLog.resolved_status
            )
        )
    ).all()
    conflicts_by_status = {str(k): int(v) for k, v in conflict_rows}

    pending_type_rows = (
        await db.execute(
            select(OfferConflictLog.conflict_type, func.count(OfferConflictLog.id))
            .where(OfferConflictLog.resolved_status == "pending")
            .group_by(OfferConflictLog.conflict_type)
        )
    ).all()
    conflicts_pending_by_type = {str(k): int(v) for k, v in pending_type_rows}

    active_offers_total = int(
        (await db.execute(select(func.count(Offer.id)).where(Offer.is_active.is_(True)))).scalar_one()
    )
    active_offers_anomaly = int(
        (
            await db.execute(
                select(func.count(Offer.id)).where(
                    Offer.is_active.is_(True), Offer.anomaly_flagged.is_(True)
                )
            )
        ).scalar_one()
    )
    offer_state_rows = (
        await db.execute(
            select(Offer.price_state, func.count(Offer.id))
            .where(Offer.is_active.is_(True))
            .group_by(Offer.price_state)
        )
    ).all()
    active_offers_by_price_state = {str(k): int(v) for k, v in offer_state_rows}

    reviews_total = int((await db.execute(select(func.count(Review.id)))).scalar_one())
    auth_rows = (
        await db.execute(
            select(
                ReviewAuthenticityAssessment.label,
                func.count(ReviewAuthenticityAssessment.id),
            ).group_by(ReviewAuthenticityAssessment.label)
        )
    ).all()
    review_assessments_by_label = {str(k): int(v) for k, v in auth_rows}

    experiences_total = int((await db.execute(select(func.count(StudentExperience.id)))).scalar_one())

    return DataQualitySummaryDTO(
        measured_at=datetime.now(UTC),
        measurement_basis=(
            "Direct PostgreSQL aggregate counts measured at request time; no estimated market "
            "coverage percentages or synthetic quality scores are generated."
        ),
        products_total=products_total,
        products_demo_seed=products_demo,
        products_open_world=products_total - products_demo,
        variants_total=variants_total,
        variants_demo_seed=variants_demo,
        variants_open_world=variants_total - variants_demo,
        variants_with_model_number=variants_with_model,
        variants_with_mpn_or_isbn=variants_with_mpn,
        variants_with_gtin=variants_with_gtin,
        specifications_total=specs_total,
        specifications_verified=specs_verified,
        specifications_conflicted=specs_conflicted,
        mappings_by_status=mappings_by_status,
        conflicts_by_status=conflicts_by_status,
        conflicts_pending_by_type=conflicts_pending_by_type,
        active_offers_total=active_offers_total,
        active_offers_anomaly_flagged=active_offers_anomaly,
        active_offers_by_price_state=active_offers_by_price_state,
        reviews_total=reviews_total,
        review_assessments_by_label=review_assessments_by_label,
        student_experiences_total=experiences_total,
    )
