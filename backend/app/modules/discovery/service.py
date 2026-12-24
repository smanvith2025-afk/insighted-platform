"""Business logic for S3 Product Discovery, Spec Comparison, Identity & Quarantine (4A)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_ip, sha256_hex
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.discovery import repository as repo
from app.modules.discovery.identity import (
    build_candidate_identity,
    compute_payload_hash,
    compute_sku_fingerprint,
    evaluate_candidate_match,
    sanitize_text,
)
from app.modules.discovery.models import Product, ProductVariant, SellerProductMapping
from app.modules.discovery.query_parser import parse_search_query
from app.modules.discovery.schemas import (
    BrandDTO,
    CategoryDTO,
    CompareSpecRowDTO,
    CompareSpecsResponseDTO,
    CompareSpecValueDTO,
    OfferConflictLogDTO,
    ParsedFilterEchoDTO,
    ProductDetailDTO,
    ProductSearchCardDTO,
    ProductSearchResponseDTO,
    ResolveCandidateRequest,
    ResolveCandidateResponseDTO,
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
    # Apply explicit category_slug first; fall back to deterministic query hint only when omitted.
    effective_category = category_slug or parsed.category_hint

    rows, total = await repo.search_products(
        db,
        query_text=parsed.search_text if q else "",
        category_slug=effective_category,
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
    found = await repo.get_product_by_id_or_slug(db, identifier)
    if found is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product not found.")
    prod, cat, brand = found
    variants = await repo.get_variants_for_product(db, prod.id)
    specs_map = await repo.get_specs_for_variants(db, [v.id for v in variants])

    variant_dtos: list[VariantDTO] = []
    available_diffs: dict[str, set[str]] = {}
    for var in variants:
        for k, v in (var.differentiators or {}).items():
            available_diffs.setdefault(str(k), set()).add(str(v))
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
            for s, src_type in specs_map.get(var.id, [])
        ]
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
                is_demo_seed=var.is_demo_seed,
                specifications=spec_dtos,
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
    existing = await repo.get_mapping_by_external_key(
        db,
        provider_config_id=provider.id,
        seller_id=seller.id,
        external_item_id=payload.external_item_id.strip(),
    )

    if existing is not None:
        # Idempotent replay: never overwrite admin decisions or duplicate mappings.
        existing.last_seen_at = now
        conflict_logged = False
        conflict_log_id: uuid.UUID | None = None
        if existing.raw_payload_hash != payload_hash:
            # Payload changed — evaluate conflict without silently overwriting existing binding!
            if existing.canonical_variant_id is not None:
                existing_snaps = await repo.load_existing_variant_snapshots(
                    db,
                    hard_ids=[
                        i for i in [candidate.isbn13, candidate.mpn, candidate.gtin, candidate.model_number] if i
                    ],
                    brand_name=candidate.brand_name,
                    category_slug=candidate.category_slug,
                )
                target_snaps = [s for s in existing_snaps if s.variant_id == str(existing.canonical_variant_id)]
                if target_snaps:
                    re_eval = evaluate_candidate_match(candidate, target_snaps)
                    if re_eval.conflicts:
                        conflict = OfferConflictLog(
                            variant_id=existing.canonical_variant_id,
                            conflict_type="identity_conflict",
                            value_a={
                                "external_item_id": existing.external_item_id,
                                "previous_hash": existing.raw_payload_hash,
                            },
                            value_b={"conflicts": re_eval.conflicts, "incoming_hash": payload_hash},
                            resolution_rule="preserve_existing_binding_quarantine_diff",
                            resolved_status="pending_review",
                        )
                        db.add(conflict)
                        await db.flush()
                        conflict_logged = True
                        conflict_log_id = conflict.id
            existing.raw_payload_hash = payload_hash

        await db.commit()
        await db.refresh(existing)
        return ResolveCandidateResponseDTO(
            mapping=_mapping_to_dto(existing, provider.provider_key, seller.name),
            classification="idempotent_replay",
            idempotent_replay=True,
            conflict_logged=conflict_logged,
            conflict_log_id=conflict_log_id,
        )

    hard_ids = [i for i in [candidate.isbn13, candidate.mpn, candidate.gtin, candidate.model_number] if i]
    snapshots = await repo.load_existing_variant_snapshots(
        db,
        category_slug=candidate.category_slug,
        brand_name=candidate.brand_name,
        hard_ids=hard_ids,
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
    db.add(mapping)
    await db.flush()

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
    row = await repo.get_mapping_with_labels(db, mapping_id)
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

    if payload.action == "approve_merge":
        target_id = payload.target_variant_id or mapping.candidate_variant_id
        if target_id is None:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="target_variant_id is required to approve a merge.",
            )
        target = (
            await db.execute(select(ProductVariant).where(ProductVariant.id == target_id))
        ).scalar_one_or_none()
        if target is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Target canonical variant not found.",
            )
        mapping.canonical_variant_id = target.id
        mapping.match_status = "exact_match"

    elif payload.action == "create_new_variant":
        if payload.new_product_id is None or not payload.new_variant_label:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="new_product_id and new_variant_label are required to create a new variant.",
            )
        prod = (
            await db.execute(
                select(Product).where(Product.id == payload.new_product_id, Product.deleted_at.is_(None))
            )
        ).scalar_one_or_none()
        if prod is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Target product not found.",
            )
        raw_ids = dict(mapping.raw_identifiers or {})
        primary_id = (
            raw_ids.get("isbn13")
            or raw_ids.get("mpn")
            or raw_ids.get("model_number")
            or raw_ids.get("gtin")
            or mapping.external_item_id
        )
        fp = compute_sku_fingerprint(
            category_family=str(prod.category_id),
            brand_name=None,
            primary_id=str(primary_id),
            differentiators=dict(raw_ids.get("differentiators") or {}),
            region_code=str(raw_ids.get("region_code") or "IN"),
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
            differentiators=dict(raw_ids.get("differentiators") or {}),
            mpn_or_isbn=raw_ids.get("isbn13") or raw_ids.get("mpn"),
            gtin=raw_ids.get("gtin"),
            model_number=raw_ids.get("model_number"),
            region_code=str(raw_ids.get("region_code") or "IN"),
            is_demo_seed=False,
        )
        db.add(new_var)
        await db.flush()
        mapping.canonical_variant_id = new_var.id
        mapping.match_status = "exact_match"

    else:  # reject
        mapping.canonical_variant_id = None
        mapping.match_status = "rejected"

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
