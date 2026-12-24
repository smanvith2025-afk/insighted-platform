"""Idempotent provider item ingestion with provenance and Phase 4A identity/quarantine integration.

Phase 4B Invariants:
- Reuses Phase 4A deterministic identity resolution (`build_candidate_identity`,
  `evaluate_candidate_match`, `compute_sku_fingerprint`).
- NEVER auto-merges probable, ambiguous, conflicting, or insufficient-evidence items.
- Preserves original `raw_payload_hash` and admin decisions on idempotent replay.
- Bibliographic metadata sources (e.g. Open Library) record `SourceProvenance` ONLY —
  never creating commercial `sellers` or `seller_product_mappings` rows (B-08).
- Unchanged replays do NOT create orphaned `SourceProvenance` rows (B-09).
- `dry_run=True` accurately detects existing mappings/provenance with ZERO DB writes (B-09).
- ZERO fabricated `offers`, `price_history`, sellers, shipping, or specs rows created in 4B.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import hash_ip
from app.modules.analytics_explainability.models import AuditLog
from app.modules.discovery import repository as discovery_repo
from app.modules.discovery.identity import (
    ExistingVariantSnapshot,
    build_candidate_identity,
    compute_sku_fingerprint,
    evaluate_candidate_match,
    sanitize_text,
)
from app.modules.discovery.models import SellerProductMapping
from app.modules.pricing.models import OfferConflictLog, ProviderConfig, Seller
from app.modules.pricing.providers.base import RawProviderItem
from app.modules.specifications.models import SourceProvenance

_TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "ref",
        "ref_",
        "tag",
        "affid",
        "gclid",
        "fbclid",
    }
)


def _canonical_url_hash(url: str | None) -> str | None:
    if not url:
        return None
    parts = urlsplit(url.strip())
    kept_q = [
        (k, v)
        for k, v in sorted(parse_qsl(parts.query, keep_blank_values=False))
        if k.lower() not in _TRACKING_PARAMS
    ]
    canon = urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(kept_q), ""))
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class IngestedItemResult:
    classification: str
    match_status: str
    mapping_id: uuid.UUID | None
    provenance_id: uuid.UUID | None
    canonical_variant_id: uuid.UUID | None
    candidate_variant_id: uuid.UUID | None
    idempotent_replay: bool
    conflict_logged: bool
    conflict_log_id: uuid.UUID | None


def _build_signals_with_provenance(
    base_signals: dict[str, Any],
    *,
    item: RawProviderItem,
    provenance_id: uuid.UUID | None,
) -> dict[str, Any]:
    signals = dict(base_signals)
    signals["provenance"] = {
        "source_provenance_id": str(provenance_id) if provenance_id else None,
        "provider_key": item.provider_key,
        "retrieved_at": item.retrieved_at.isoformat(),
        "http_status": item.http_status,
        "provider_request_id": item.provider_request_id,
    }
    signals["raw_payload_excerpt"] = item.raw_payload_excerpt
    if item.offer is not None:
        signals["offer_metadata"] = {
            "selling_price": str(item.offer.selling_price) if item.offer.selling_price is not None else None,
            "currency": item.offer.currency,
            "mrp": str(item.offer.mrp) if item.offer.mrp is not None else None,
            "availability": item.offer.availability,
            "stock_quantity": item.offer.stock_quantity,
            "shipping_charge": str(item.offer.shipping_charge) if item.offer.shipping_charge is not None else None,
            "item_condition": item.offer.item_condition,
            "observed_at": item.offer.observed_at.isoformat(),
        }
    return signals


async def _find_seller_readonly(
    db: AsyncSession,
    *,
    name: str,
    seller_type: str,
) -> Seller | None:
    return (
        await db.execute(
            select(Seller).where(
                func.lower(Seller.name) == name.strip().lower(),
                Seller.seller_type == seller_type,
            )
        )
    ).scalar_one_or_none()


async def _find_provenance_readonly(
    db: AsyncSession,
    *,
    provider_name: str,
    external_ref: str,
) -> SourceProvenance | None:
    return (
        await db.execute(
            select(SourceProvenance)
            .where(
                SourceProvenance.provider_name == provider_name,
                SourceProvenance.external_ref == external_ref,
            )
            .order_by(SourceProvenance.fetched_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _ingest_bibliographic_item(
    db: AsyncSession,
    *,
    provider: ProviderConfig,
    item: RawProviderItem,
    candidate: Any,
    hard_ids: list[str],
    computed_fp: str | None,
    dry_run: bool,
) -> IngestedItemResult:
    """Ingest bibliographic metadata (Open Library) WITHOUT creating commercial `sellers` rows (B-08)."""
    ext_ref = item.external_item_id.strip()
    existing_prov = await _find_provenance_readonly(db, provider_name=provider.provider_key, external_ref=ext_ref)
    if existing_prov is not None:
        return IngestedItemResult(
            classification="idempotent_replay",
            match_status="exact_match" if (existing_prov.confidence or 0) >= 1 else "insufficient_evidence",
            mapping_id=None,
            provenance_id=existing_prov.id,
            canonical_variant_id=None,
            candidate_variant_id=None,
            idempotent_replay=True,
            conflict_logged=False,
            conflict_log_id=None,
        )

    snapshots = await discovery_repo.load_existing_variant_snapshots(
        db,
        category_slug=candidate.category_slug,
        brand_name=candidate.brand_name,
        hard_ids=hard_ids,
        sku_fingerprint=computed_fp,
    )
    decision = evaluate_candidate_match(candidate, snapshots)
    if dry_run:
        return IngestedItemResult(
            classification=decision.classification,
            match_status=decision.mapping_status,
            mapping_id=None,
            provenance_id=None,
            canonical_variant_id=uuid.UUID(decision.canonical_variant_id)
            if decision.canonical_variant_id
            else None,
            candidate_variant_id=uuid.UUID(decision.candidate_variant_id)
            if decision.candidate_variant_id
            else None,
            idempotent_replay=False,
            conflict_logged=bool(decision.conflicts),
            conflict_log_id=None,
        )

    prov = SourceProvenance(
        source_type=provider.source_type,
        provider_name=provider.provider_key,
        external_ref=ext_ref,
        source_url=item.external_url,
        fetched_at=item.retrieved_at,
        normalization_version="v1",
        confidence=decision.confidence,
        http_status=item.http_status,
        provider_request_id=item.provider_request_id,
    )
    db.add(prov)
    await db.flush()
    return IngestedItemResult(
        classification=decision.classification,
        match_status=decision.mapping_status,
        mapping_id=None,
        provenance_id=prov.id,
        canonical_variant_id=uuid.UUID(decision.canonical_variant_id) if decision.canonical_variant_id else None,
        candidate_variant_id=uuid.UUID(decision.candidate_variant_id) if decision.candidate_variant_id else None,
        idempotent_replay=False,
        conflict_logged=bool(decision.conflicts),
        conflict_log_id=None,
    )


async def ingest_provider_item(
    db: AsyncSession,
    *,
    provider: ProviderConfig,
    item: RawProviderItem,
    actor_user_id: uuid.UUID | None = None,
    client_ip: str | None = None,
    dry_run: bool = False,
) -> IngestedItemResult:
    """Ingest a single normalized `RawProviderItem` through provenance & Phase 4A identity rules."""
    candidate = build_candidate_identity(
        raw_title=item.raw_title,
        brand_name=item.brand_name,
        category_slug=item.category_slug,
        raw_mpn=item.mpn,
        raw_isbn=item.isbn,
        raw_gtin=item.gtin,
        raw_model_number=item.model_number,
        region_code=item.region_code,
        differentiators=item.differentiators,
    )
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

    # Bibliographic metadata sources never enter the commercial `sellers` table (B-08).
    if item.source_kind == "bibliographic_metadata" or provider.source_type == "open_library":
        return await _ingest_bibliographic_item(
            db,
            provider=provider,
            item=item,
            candidate=candidate,
            hard_ids=hard_ids,
            computed_fp=computed_fp,
            dry_run=dry_run,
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
    payload_hash = item.raw_payload_hash
    now = datetime.now(UTC)
    clean_seller_name = sanitize_text(item.seller_name, max_len=180)
    ext_item_id = item.external_item_id.strip()

    # Dry-run: strictly read-only, accurately detects existing mappings as replays (B-09).
    if dry_run:
        existing_seller = await _find_seller_readonly(db, name=clean_seller_name, seller_type=item.seller_type)
        if existing_seller is not None:
            existing_map = await discovery_repo.get_mapping_by_external_key(
                db,
                provider_config_id=provider.id,
                seller_id=existing_seller.id,
                external_item_id=ext_item_id,
            )
            if existing_map is not None:
                return IngestedItemResult(
                    classification="idempotent_replay",
                    match_status=existing_map.match_status,
                    mapping_id=existing_map.id,
                    provenance_id=None,
                    canonical_variant_id=existing_map.canonical_variant_id,
                    candidate_variant_id=existing_map.candidate_variant_id,
                    idempotent_replay=True,
                    conflict_logged=(existing_map.raw_payload_hash != payload_hash),
                    conflict_log_id=None,
                )

        snapshots = await discovery_repo.load_existing_variant_snapshots(
            db,
            category_slug=candidate.category_slug,
            brand_name=candidate.brand_name,
            hard_ids=hard_ids,
            sku_fingerprint=computed_fp,
        )
        decision = evaluate_candidate_match(candidate, snapshots)
        return IngestedItemResult(
            classification=decision.classification,
            match_status=decision.mapping_status,
            mapping_id=None,
            provenance_id=None,
            canonical_variant_id=uuid.UUID(decision.canonical_variant_id)
            if decision.canonical_variant_id
            else None,
            candidate_variant_id=uuid.UUID(decision.candidate_variant_id)
            if decision.candidate_variant_id
            else None,
            idempotent_replay=False,
            conflict_logged=bool(decision.conflicts),
            conflict_log_id=None,
        )

    seller = await discovery_repo.get_or_create_seller(
        db,
        name=clean_seller_name,
        seller_type=item.seller_type,
        domain=sanitize_text(item.seller_domain, max_len=180) if item.seller_domain else None,
    )

    async def _handle_replay(existing: SellerProductMapping) -> IngestedItemResult:
        existing.last_seen_at = now
        conflict_logged = False
        conflict_log_id: uuid.UUID | None = None
        prov_id_out: uuid.UUID | None = None

        # Unchanged replay: do NOT insert an orphaned SourceProvenance row (B-09).
        if existing.raw_payload_hash == payload_hash:
            stored_prov = (existing.match_signals or {}).get("provenance", {}).get("source_provenance_id")
            if isinstance(stored_prov, str):
                try:
                    prov_id_out = uuid.UUID(stored_prov)
                except ValueError:
                    prov_id_out = None
            await db.flush()
            return IngestedItemResult(
                classification="idempotent_replay",
                match_status=existing.match_status,
                mapping_id=existing.id,
                provenance_id=prov_id_out,
                canonical_variant_id=existing.canonical_variant_id,
                candidate_variant_id=existing.candidate_variant_id,
                idempotent_replay=True,
                conflict_logged=False,
                conflict_log_id=None,
            )

        # Payload hash drifted: create provenance row linked to AuditLog / OfferConflictLog.
        drift_prov = SourceProvenance(
            source_type=provider.source_type,
            provider_name=provider.provider_key,
            external_ref=ext_item_id,
            source_url=item.external_url,
            fetched_at=item.retrieved_at,
            normalization_version="v1",
            confidence=existing.match_confidence,
            http_status=item.http_status,
            provider_request_id=item.provider_request_id,
        )
        db.add(drift_prov)
        await db.flush()
        prov_id_out = drift_prov.id

        target_vid = existing.canonical_variant_id or existing.candidate_variant_id
        conflicts_found: list[dict[str, str]] = []
        if target_vid is not None:
            target_ctx = await discovery_repo.get_variant_with_product_context(db, target_vid)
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
                    match_prev = next(
                        (
                            c
                            for c in prior_conflicts
                            if (c.value_b or {}).get("incoming_hash") == payload_hash
                            and (c.value_b or {}).get("mapping_id") == str(existing.id)
                        ),
                        None,
                    )
                    if match_prev is not None:
                        conflict_log_id = match_prev.id
                    else:
                        conflict = OfferConflictLog(
                            variant_id=target_vid,
                            conflict_type="identity_conflict",
                            source_b_provenance_id=drift_prov.id,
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
                actor_user_id=actor_user_id,
                action="identity.replay_payload_changed",
                resource_type="seller_product_mapping",
                resource_id=str(existing.id),
                ip_hash=hash_ip(client_ip),
                metadata_json={
                    "provider_key": provider.provider_key,
                    "previous_hash": existing.raw_payload_hash,
                    "incoming_hash": payload_hash,
                    "source_provenance_id": str(drift_prov.id),
                    "match_status": existing.match_status,
                    "conflict_logged": conflict_logged,
                    "conflict_log_id": str(conflict_log_id) if conflict_log_id else None,
                },
            )
        )
        await db.flush()
        return IngestedItemResult(
            classification="idempotent_replay",
            match_status=existing.match_status,
            mapping_id=existing.id,
            provenance_id=prov_id_out,
            canonical_variant_id=existing.canonical_variant_id,
            candidate_variant_id=existing.candidate_variant_id,
            idempotent_replay=True,
            conflict_logged=conflict_logged,
            conflict_log_id=conflict_log_id,
        )

    existing = await discovery_repo.get_mapping_by_external_key(
        db,
        provider_config_id=provider.id,
        seller_id=seller.id,
        external_item_id=ext_item_id,
    )
    if existing is not None:
        return await _handle_replay(existing)

    snapshots = await discovery_repo.load_existing_variant_snapshots(
        db,
        category_slug=candidate.category_slug,
        brand_name=candidate.brand_name,
        hard_ids=hard_ids,
        sku_fingerprint=computed_fp,
    )
    decision = evaluate_candidate_match(candidate, snapshots)

    prov = SourceProvenance(
        source_type=provider.source_type,
        provider_name=provider.provider_key,
        external_ref=ext_item_id,
        source_url=item.external_url,
        fetched_at=item.retrieved_at,
        normalization_version="v1",
        confidence=decision.confidence,
        http_status=item.http_status,
        provider_request_id=item.provider_request_id,
    )
    db.add(prov)
    await db.flush()

    mapping = SellerProductMapping(
        provider_config_id=provider.id,
        seller_id=seller.id,
        external_item_id=ext_item_id,
        external_url=item.external_url,
        external_url_hash=_canonical_url_hash(item.external_url),
        canonical_variant_id=uuid.UUID(decision.canonical_variant_id) if decision.canonical_variant_id else None,
        candidate_variant_id=uuid.UUID(decision.candidate_variant_id) if decision.candidate_variant_id else None,
        match_status=decision.mapping_status,
        match_confidence=decision.confidence,
        match_signals=_build_signals_with_provenance(decision.signals, item=item, provenance_id=prov.id),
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
        concurrent = await discovery_repo.get_mapping_by_external_key(
            db,
            provider_config_id=provider.id,
            seller_id=seller.id,
            external_item_id=ext_item_id,
        )
        if concurrent is not None:
            # Remove unused speculative provenance row if concurrent winner already exists.
            await db.delete(prov)
            await db.flush()
            return await _handle_replay(concurrent)
        raise

    conflict_logged = False
    conflict_log_id: uuid.UUID | None = None
    if decision.conflicts and decision.candidate_variant_id:
        conflict = OfferConflictLog(
            variant_id=uuid.UUID(decision.candidate_variant_id),
            conflict_type="identity_conflict",
            source_b_provenance_id=prov.id,
            value_a={
                "source": "canonical_variant",
                "variant_id": decision.candidate_variant_id,
            },
            value_b={
                "source": "incoming_provider_item",
                "provider_key": provider.provider_key,
                "mapping_id": str(mapping.id),
                "incoming_hash": payload_hash,
                "conflicts": decision.conflicts,
                "raw_identifiers": raw_identifiers,
            },
            resolution_rule="hard_reject_auto_merge_quarantine",
            resolved_status="pending_review",
        )
        db.add(conflict)
        await db.flush()
        conflict_logged = True
        conflict_log_id = conflict.id

    return IngestedItemResult(
        classification=decision.classification,
        match_status=mapping.match_status,
        mapping_id=mapping.id,
        provenance_id=prov.id,
        canonical_variant_id=mapping.canonical_variant_id,
        candidate_variant_id=mapping.candidate_variant_id,
        idempotent_replay=False,
        conflict_logged=conflict_logged,
        conflict_log_id=conflict_log_id,
    )
