"""Concurrency-safe canonical catalogue integration for verified open-world discoveries.

Guarantees:
- Quarantined / rejected candidates NEVER enter canonical `products`, `product_variants`,
  `product_specifications`, or recommendations.
- PostgreSQL `pg_advisory_xact_lock` on SHA-256 of canonical `sku_fingerprint` prevents
  concurrent duplicate canonical records.
- Stronger verified manufacturer/catalog evidence is NEVER overwritten by weaker sources.
- Material specification conflicts preserve both rows and flag `has_spec_conflict=True`.
- Verified products survive cleanly WITHOUT any seller offer or live price (`unavailable`).
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_uuid7
from app.modules.discovery.identity import sanitize_text, slugify
from app.modules.discovery.models import (
    Brand,
    Product,
    ProductCategory,
    ProductMedia,
    ProductVariant,
    SellerProductMapping,
)
from app.modules.discovery.open_world.identity_and_evidence import CandidateResolution
from app.modules.discovery.open_world.models import (
    DiscoveryCandidate,
    DiscoverySource,
    SpecificationEvidence,
)
from app.modules.discovery.open_world.search_providers import DiscoveredCandidatePayload
from app.modules.discovery.open_world.source_trust import classify_source_trust
from app.modules.pricing.models import Offer, ProviderConfig, Seller
from app.modules.pricing.normalizer import NormalizedOfferInput, normalize_and_upsert_offer
from app.modules.reviews.models import BenchmarkMeasurement, ProfessionalReview
from app.modules.specifications.models import ProductSpecification, SourceProvenance


def _offer_matches_variant_config(variant: ProductVariant, payload: DiscoveredCandidatePayload) -> bool:
    """Reject offer attachment if GPU/RAM in the offer clearly conflicts with the target variant."""
    v_diff = variant.differentiators or {}
    v_gpu = str(v_diff.get("gpu") or "").lower().replace(" ", "")
    v_ram = str(v_diff.get("ram_gb") or "").strip()
    p_gpu = str(payload.specifications.get("gpu") or "").lower().replace(" ", "")
    p_ram_raw = str(payload.specifications.get("ram_gb") or "")
    if v_gpu and p_gpu:
        import re as _re

        vg_num = _re.search(r"(rtx\d{4}(?:ti|super)?)", v_gpu)
        pg_num = _re.search(r"(rtx\d{4}(?:ti|super)?)", p_gpu)
        if vg_num and pg_num and vg_num.group(1) != pg_num.group(1):
            return False
    if v_ram and p_ram_raw:
        import re as _re

        pr_num = _re.search(r"(\d+)", p_ram_raw)
        if pr_num and pr_num.group(1) != v_ram:
            return False
    return True


async def _persist_pro_review_and_benchmarks(
    db: AsyncSession,
    *,
    prod: Product,
    variant: ProductVariant,
    prov: SourceProvenance,
    payload: DiscoveredCandidatePayload,
    now: datetime,
) -> None:
    """Idempotently persist professional review & benchmark evidence for this exact variant."""
    pro_rev_id: uuid.UUID | None = None
    pr = payload.professional_review
    if pr and pr.get("review_url") and pr.get("headline"):
        r_url = str(pr["review_url"]).strip()
        r_hash = _url_hash(r_url)
        existing_pr = (
            await db.execute(
                select(ProfessionalReview).where(
                    ProfessionalReview.product_id == prod.id,
                    ProfessionalReview.review_url_hash == r_hash,
                )
            )
        ).scalar_one_or_none()
        if existing_pr is None:
            pub_dt: datetime | None = None
            raw_pub = pr.get("published_at")
            if isinstance(raw_pub, str) and raw_pub:
                try:
                    pub_dt = datetime.fromisoformat(raw_pub.replace("Z", "+00:00"))
                except ValueError:
                    pub_dt = None
            sv: Decimal | None = None
            sc: Decimal | None = None
            if pr.get("score_value") is not None:
                try:
                    sv = Decimal(str(pr["score_value"]))
                    sc = Decimal(str(pr.get("score_scale") or "100"))
                except Exception:
                    sv, sc = None, None
            new_pr = ProfessionalReview(
                id=new_uuid7(),
                product_id=prod.id,
                variant_id=variant.id,
                config_match_level="exact_configuration",
                publication=sanitize_text(str(pr.get("publication") or "Independent Review"), max_len=120),
                author=sanitize_text(str(pr["author"]), max_len=160) if pr.get("author") else None,
                headline=sanitize_text(str(pr["headline"]), max_len=400),
                summary=sanitize_text(str(pr.get("summary") or ""), max_len=1200) or None,
                review_url=r_url,
                review_url_hash=r_hash,
                score_value=sv,
                score_scale=sc,
                pros_json=list(pr.get("pros") or [])[:8],
                cons_json=list(pr.get("cons") or [])[:8],
                published_at=pub_dt,
                provenance_id=prov.id,
                created_at=now,
            )
            db.add(new_pr)
            await db.flush()
            pro_rev_id = new_pr.id
        else:
            pro_rev_id = existing_pr.id
            if existing_pr.variant_id is None:
                existing_pr.variant_id = variant.id

    for bm in payload.benchmarks or []:
        metric = sanitize_text(str(bm.get("metric_name") or ""), max_len=160)
        src_name = sanitize_text(str(bm.get("source_name") or "Independent Lab"), max_len=120)
        cat = str(bm.get("category") or "cpu")
        valid_bm_cats = {"cpu", "gpu", "gaming", "battery", "display", "thermals", "noise", "portability"}
        if not metric or cat not in valid_bm_cats:
            continue
        exists_bm = (
            await db.execute(
                select(BenchmarkMeasurement).where(
                    BenchmarkMeasurement.variant_id == variant.id,
                    BenchmarkMeasurement.metric_name == metric,
                    BenchmarkMeasurement.source_name == src_name,
                )
            )
        ).scalar_one_or_none()
        if exists_bm is not None:
            continue
        val_num: Decimal | None = None
        if bm.get("value_numeric") is not None:
            try:
                val_num = Decimal(str(bm["value_numeric"]))
            except Exception:
                val_num = None
        db.add(
            BenchmarkMeasurement(
                id=new_uuid7(),
                variant_id=variant.id,
                professional_review_id=pro_rev_id,
                category=cat,
                metric_name=metric,
                value_numeric=val_num,
                value_text=sanitize_text(str(bm["value_text"]), max_len=240) if bm.get("value_text") else None,
                unit=sanitize_text(str(bm["unit"]), max_len=32) if bm.get("unit") else None,
                test_methodology=sanitize_text(str(bm.get("test_methodology") or ""), max_len=500) or None,
                is_independently_measured=bool(bm.get("is_independently_measured", True)),
                source_name=src_name,
                source_url=str(bm.get("source_url") or payload.source_url),
                measured_at=now,
                provenance_id=prov.id,
                created_at=now,
            )
        )
    await db.flush()


def _advisory_lock_key(fingerprint: str) -> int:
    digest = hashlib.sha256(fingerprint.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], byteorder="big", signed=True)


def _url_hash(url: str) -> str:
    return hashlib.sha256(url.strip().encode("utf-8")).hexdigest()


def _spec_values_match(
    existing_num: Decimal | None,
    existing_text: str | None,
    incoming_num: Decimal | None,
    incoming_text: str | None,
) -> bool:
    if existing_num is not None and incoming_num is not None:
        return existing_num == incoming_num
    e_norm = (existing_text or "").strip().lower()
    i_norm = (incoming_text or "").strip().lower()
    return bool(e_norm and i_norm and e_norm == i_norm)


@dataclass(frozen=True)
class IntegrationOutcome:
    candidate_id: uuid.UUID
    lifecycle_state: str  # integrated | duplicate | quarantined | rejected
    canonical_product_id: uuid.UUID | None
    canonical_variant_id: uuid.UUID | None
    created_new_product: bool
    created_new_variant: bool
    offer_enriched: bool
    spec_conflicts: int = 0


async def _ensure_category(db: AsyncSession, slug: str) -> ProductCategory:
    cat = (await db.execute(select(ProductCategory).where(ProductCategory.slug == slug))).scalar_one_or_none()
    if cat is not None:
        return cat
    cat = ProductCategory(
        id=new_uuid7(),
        slug=slug,
        name=slug.replace("-", " ").title(),
        spec_schema_json={},
    )
    db.add(cat)
    await db.flush()
    return cat


async def _ensure_brand(db: AsyncSession, brand_name: str | None) -> Brand | None:
    if not brand_name:
        return None
    clean = sanitize_text(brand_name, max_len=160)
    b_slug = slugify(clean, max_len=160)
    brand = (
        await db.execute(
            select(Brand).where((func.lower(Brand.name) == clean.lower()) | (Brand.slug == b_slug))
        )
    ).scalar_one_or_none()
    if brand is not None:
        return brand
    brand = Brand(id=new_uuid7(), name=clean, slug=b_slug)
    db.add(brand)
    await db.flush()
    return brand


async def integrate_candidate(
    db: AsyncSession,
    *,
    job_id: uuid.UUID | None,
    source: DiscoverySource,
    payload: DiscoveredCandidatePayload,
    resolution: CandidateResolution,
    discovery_query: str,
) -> IntegrationOutcome:
    """Persist candidate, enforce quarantine, or transactionally integrate verified discovery."""
    now = datetime.now(UTC)
    src_url_hash = _url_hash(payload.source_url)
    p_hash = payload.payload_hash

    # Serialize concurrent candidate creation on (source_id, source_url_hash, payload_hash)
    await db.execute(
        text("SELECT pg_advisory_xact_lock(:k)"),
        {"k": _advisory_lock_key(f"cand:{source.id}:{src_url_hash}:{p_hash}")},
    )

    # Idempotent candidate lookup
    existing_cand = (
        await db.execute(
            select(DiscoveryCandidate).where(
                DiscoveryCandidate.source_id == source.id,
                DiscoveryCandidate.source_url_hash == src_url_hash,
                DiscoveryCandidate.payload_hash == p_hash,
            )
        )
    ).scalar_one_or_none()

    if existing_cand is not None and existing_cand.lifecycle_state in {"integrated", "duplicate"}:
        return IntegrationOutcome(
            candidate_id=existing_cand.id,
            lifecycle_state="duplicate",
            canonical_product_id=existing_cand.canonical_product_id,
            canonical_variant_id=existing_cand.canonical_variant_id,
            created_new_product=False,
            created_new_variant=False,
            offer_enriched=False,
        )

    # Record SourceProvenance (always preserved for both verified and quarantined candidates)
    prov = SourceProvenance(
        id=new_uuid7(),
        source_type=payload.source_type,
        provider_name=source.source_key,
        external_ref=payload.sku or payload.model_number or payload.gtin,
        source_url=payload.source_url,
        fetched_at=payload.retrieved_at,
        normalization_version="owd-v1",
        confidence=payload.extraction_confidence,
        http_status=200,
    )
    db.add(prov)
    await db.flush()

    if existing_cand is None:
        cand = DiscoveryCandidate(
            id=new_uuid7(),
            job_id=job_id,
            source_id=source.id,
            source_url=payload.source_url,
            source_url_hash=src_url_hash,
            discovery_query=sanitize_text(discovery_query, max_len=300),
            discovered_at=now,
            lifecycle_state=resolution.lifecycle_state,
            extracted_brand=payload.brand,
            product_title=sanitize_text(payload.title, max_len=500),
            model_number=resolution.normalized_model,
            sku=resolution.normalized_sku,
            gtin=resolution.normalized_gtin,
            configuration_json=dict(resolution.differentiators),
            specifications_json=dict(payload.specifications),
            raw_evidence_json=dict(payload.raw_evidence),
            payload_hash=p_hash,
            extraction_confidence=payload.extraction_confidence,
            verification_status=resolution.verification_status,
            rejection_reason=resolution.rejection_reason,
            failure_classification=resolution.failure_classification,
            provenance_id=prov.id,
            created_at=now,
            updated_at=now,
        )
        db.add(cand)
        await db.flush()
    else:
        cand = existing_cand
        cand.lifecycle_state = resolution.lifecycle_state
        cand.verification_status = resolution.verification_status
        cand.rejection_reason = resolution.rejection_reason
        cand.failure_classification = resolution.failure_classification
        cand.provenance_id = prov.id
        cand.updated_at = now
        await db.flush()

    # Non-verified candidates NEVER enter canonical catalogue or recommendations
    if resolution.lifecycle_state != "verified" or not resolution.sku_fingerprint:
        return IntegrationOutcome(
            candidate_id=cand.id,
            lifecycle_state=resolution.lifecycle_state,
            canonical_product_id=None,
            canonical_variant_id=None,
            created_new_product=False,
            created_new_variant=False,
            offer_enriched=False,
        )

    fp = resolution.sku_fingerprint
    await db.execute(text("SELECT pg_advisory_xact_lock(:k)"), {"k": _advisory_lock_key(fp)})

    # Check if canonical variant already exists (by fingerprint, SKU, model_number, or GTIN)
    variant = (
        await db.execute(select(ProductVariant).where(ProductVariant.sku_fingerprint == fp))
    ).scalar_one_or_none()
    if variant is None and (resolution.normalized_sku or resolution.normalized_model):
        id_val = resolution.normalized_sku or resolution.normalized_model
        variant = (
            await db.execute(
                select(ProductVariant).where(
                    (ProductVariant.mpn_or_isbn == id_val) | (ProductVariant.model_number == id_val)
                )
            )
        ).scalars().first()
    if variant is None and resolution.normalized_gtin:
        variant = (
            await db.execute(select(ProductVariant).where(ProductVariant.gtin == resolution.normalized_gtin))
        ).scalars().first()

    created_new_product = False
    created_new_variant = False

    if variant is None:
        cat = await _ensure_category(db, payload.category_slug or "laptops-workstations")
        brand = await _ensure_brand(db, payload.brand)
        fam_slug = payload.family_slug
        fam_name = payload.family_name
        prod: Product | None = None
        if fam_slug:
            prod = (
                await db.execute(
                    select(Product)
                    .where(
                        Product.category_id == cat.id,
                        (Product.family_slug == fam_slug) | (Product.slug == fam_slug),
                    )
                    .order_by(Product.created_at.asc())
                )
            ).scalars().first()
            if prod is not None and not prod.family_slug:
                prod.family_slug = fam_slug
                prod.family_name = fam_name or prod.title
        if prod is None:
            base_slug = slugify(
                fam_slug or f"{payload.brand or ''} {payload.model_number or payload.sku or payload.title}",
                max_len=160,
            )
            prod_slug = base_slug if fam_slug else f"{base_slug}-{fp[:8]}"
            prod = (await db.execute(select(Product).where(Product.slug == prod_slug))).scalar_one_or_none()
        if prod is None:
            prod = Product(
                id=new_uuid7(),
                category_id=cat.id,
                brand_id=brand.id if brand else None,
                slug=prod_slug,
                title=sanitize_text(fam_name or payload.title, max_len=300),
                family_slug=fam_slug or prod_slug,
                family_name=sanitize_text(fam_name or payload.title, max_len=200),
                description=sanitize_text(str(payload.raw_evidence.get("description") or ""), max_len=1000)
                or None,
                is_active=True,
                is_demo_seed=False,
            )
            db.add(prod)
            await db.flush()
            created_new_product = True

        gen_prefix = f"({payload.generation_year}) " if payload.generation_year else ""
        ram_part = f"{resolution.differentiators['ram_gb']}GB" if "ram_gb" in resolution.differentiators else ""
        stor_part = (
            f"{resolution.differentiators['storage_gb']}GB" if "storage_gb" in resolution.differentiators else ""
        )
        gpu_part = (
            str(resolution.differentiators.get("gpu") or "")
            .replace("NVIDIA GeForce ", "")
            .replace(" Laptop GPU", "")
        )
        variant_label_parts = [
            f"{gen_prefix}{resolution.normalized_sku or resolution.normalized_model or 'Config'}".strip(),
            gpu_part[:28],
            ram_part,
            stor_part,
        ]
        variant_label = " · ".join(p for p in variant_label_parts if p)[:255] or "Standard"
        id_status = (
            "uncertain"
            if resolution.identity_priority_level >= 6 or payload.identity_status == "uncertain"
            else "verified"
        )
        variant = ProductVariant(
            id=new_uuid7(),
            product_id=prod.id,
            sku_fingerprint=fp,
            variant_label=variant_label,
            differentiators=dict(resolution.differentiators),
            mpn_or_isbn=resolution.normalized_sku or resolution.normalized_model,
            gtin=resolution.normalized_gtin,
            model_number=resolution.normalized_model or resolution.normalized_sku,
            region_code=payload.region_code or "IN",
            generation_year=payload.generation_year,
            identity_status=id_status,
            primary_image_url=payload.image_url if (payload.image_url or "").startswith("https://") else None,
            is_demo_seed=False,
        )
        db.add(variant)
        await db.flush()
        created_new_variant = True
    else:
        prod = await db.get(Product, variant.product_id)
        if payload.generation_year and not variant.generation_year:
            variant.generation_year = payload.generation_year
        if (payload.image_url or "").startswith("https://") and not variant.primary_image_url:
            variant.primary_image_url = payload.image_url

    # Store image media record cleanly when provided
    if prod is not None and (payload.image_url or "").startswith("https://"):
        existing_media = (
            await db.execute(
                select(ProductMedia).where(
                    ProductMedia.variant_id == variant.id,
                    ProductMedia.media_type == "image",
                )
            )
        ).scalars().first()
        if existing_media is None:
            db.add(
                ProductMedia(
                    id=new_uuid7(),
                    product_id=prod.id,
                    variant_id=variant.id,
                    media_type="image",
                    url=str(payload.image_url),
                    license_note=f"Source: {source.display_name}",
                )
            )

    # Integrate specification evidence with hierarchy & conflict preservation
    spec_conflicts = 0
    for item in resolution.evidence_items:
        attr_key = str(item["attr_key"])
        existing_evs = (
            await db.execute(
                select(SpecificationEvidence).where(
                    SpecificationEvidence.variant_id == variant.id,
                    SpecificationEvidence.attr_key == attr_key,
                )
            )
        ).scalars().all()

        # Skip copy-pasted identical evidence from inflating confirmation counts
        dup_hash_match = any(ev.content_dedup_hash == item["content_dedup_hash"] for ev in existing_evs)
        ev_status = str(item["verification_status"])
        conflict_note: str | None = None

        existing_spec = (
            await db.execute(
                select(ProductSpecification).where(
                    ProductSpecification.variant_id == variant.id,
                    ProductSpecification.attr_key == attr_key,
                )
            )
        ).scalar_one_or_none()

        incoming_rank = int(item["source_hierarchy_rank"])
        best_existing_rank = min((ev.source_hierarchy_rank for ev in existing_evs), default=99)

        if existing_evs and not dup_hash_match:
            has_mismatch = any(
                not _spec_values_match(
                    ev.normalized_value_numeric,
                    ev.normalized_value_text,
                    item["normalized_value_numeric"],
                    item["normalized_value_text"],
                )
                for ev in existing_evs
            )
            if has_mismatch:
                if incoming_rank > best_existing_rank:
                    # Weaker source NEVER overrides stronger verified source
                    ev_status = "superseded"
                    conflict_note = f"Conflict ignored against higher-hierarchy rank {best_existing_rank}."
                elif incoming_rank == best_existing_rank:
                    ev_status = "conflicted"
                    conflict_note = "Material conflict between equal-hierarchy sources; preserved both."
                    spec_conflicts += 1
                    for ev in existing_evs:
                        if ev.source_hierarchy_rank == incoming_rank:
                            ev.verification_status = "conflicted"
                    if existing_spec is not None:
                        existing_spec.has_spec_conflict = True
                else:
                    # Stronger source wins; mark weaker prior evidence superseded
                    for ev in existing_evs:
                        ev.verification_status = "superseded"

        if not dup_hash_match:
            db.add(
                SpecificationEvidence(
                    id=new_uuid7(),
                    variant_id=variant.id,
                    candidate_id=cand.id,
                    attr_key=attr_key,
                    normalized_value_text=item["normalized_value_text"],
                    normalized_value_numeric=item["normalized_value_numeric"],
                    unit=item["unit"],
                    original_source_value=item["original_source_value"],
                    source_id=source.id,
                    provenance_id=prov.id,
                    source_url=payload.source_url,
                    retrieved_at=payload.retrieved_at,
                    evidence_type=item["evidence_type"],
                    source_hierarchy_rank=incoming_rank,
                    content_dedup_hash=item["content_dedup_hash"],
                    verification_status=ev_status,
                    confidence_grade=item["confidence_grade"],
                    conflict_notes=conflict_note,
                    created_at=now,
                )
            )

        if existing_spec is None:
            db.add(
                ProductSpecification(
                    id=new_uuid7(),
                    variant_id=variant.id,
                    provenance_id=prov.id,
                    attr_key=attr_key,
                    value_numeric=item["normalized_value_numeric"],
                    unit=item["unit"],
                    value_text=item["normalized_value_text"],
                    value_bool=None,
                    is_verified=(ev_status == "verified"),
                    has_spec_conflict=(ev_status == "conflicted"),
                )
            )
        elif incoming_rank < best_existing_rank and ev_status != "conflicted":
            existing_spec.value_numeric = item["normalized_value_numeric"]
            existing_spec.unit = item["unit"]
            existing_spec.value_text = item["normalized_value_text"]
            existing_spec.provenance_id = prov.id
            existing_spec.is_verified = ev_status == "verified"

    # Persist professional review & measured benchmark evidence
    if prod is not None and (payload.professional_review or payload.benchmarks):
        await _persist_pro_review_and_benchmarks(
            db,
            prod=prod,
            variant=variant,
            prov=prov,
            payload=payload,
            now=now,
        )

    # Separate offer enrichment — configuration-safe, failure never invalidates discovered product
    offer_enriched = False
    if (
        payload.offer is not None
        and payload.offer.selling_price is not None
        and payload.offer.currency
        and (
            source.source_key == "notebookcheck_catalog"
            or (
                not payload.offer.is_family_level_price
                and _offer_matches_variant_config(variant, payload)
            )
        )
    ):
        offer_enriched = await _try_enrich_offer(
            db,
            source=source,
            variant=variant,
            prov=prov,
            payload=payload,
            now=now,
        )

    cand.canonical_product_id = prod.id if prod is not None else variant.product_id
    cand.canonical_variant_id = variant.id
    cand.lifecycle_state = "integrated" if (created_new_product or created_new_variant) else "duplicate"
    cand.updated_at = now
    await db.flush()

    return IntegrationOutcome(
        candidate_id=cand.id,
        lifecycle_state=cand.lifecycle_state,
        canonical_product_id=cand.canonical_product_id,
        canonical_variant_id=cand.canonical_variant_id,
        created_new_product=created_new_product,
        created_new_variant=created_new_variant,
        offer_enriched=offer_enriched,
        spec_conflicts=spec_conflicts,
    )


async def _try_enrich_offer(
    db: AsyncSession,
    *,
    source: DiscoverySource,
    variant: ProductVariant,
    prov: SourceProvenance,
    payload: DiscoveredCandidatePayload,
    now: datetime,
) -> bool:
    """Attach verified exact-SKU offer via existing Phase 4C normalizer (never invents prices)."""
    offer_data = payload.offer
    if offer_data is None or offer_data.selling_price is None or not offer_data.currency:
        return False

    # Route Notebookcheck international reference prices through Frankfurter FX conversion
    if source.source_key == "notebookcheck_catalog":
        from app.modules.discovery.open_world.notebookcheck_price import (
            ParsedNotebookcheckPrice,
            upsert_notebookcheck_reference_offer,
        )
        from app.modules.pricing.frankfurter import convert_international_price

        fx_res = await convert_international_price(
            db,
            offer_data.selling_price,
            offer_data.currency,
            now=now,
        )
        if fx_res is None:
            return False
        is_exact_cfg = bool(
            not offer_data.is_family_level_price and _offer_matches_variant_config(variant, payload)
        )
        parsed = ParsedNotebookcheckPrice(
            amount=offer_data.selling_price,
            currency=offer_data.currency.strip().upper(),
            market_code=str((payload.raw_evidence or {}).get("price_market_code") or "GLOBAL"),
            is_family_level=not is_exact_cfg,
            raw_text=str(offer_data.raw_price_text or f"{offer_data.selling_price} {offer_data.currency}"),
        )
        pub_dt: datetime | None = None
        raw_pub = (payload.raw_evidence or {}).get("review_published_at")
        if isinstance(raw_pub, str) and raw_pub.strip():
            try:
                pub_dt = datetime.fromisoformat(raw_pub.strip().replace("Z", "+00:00"))
            except ValueError:
                pub_dt = None
        try:
            _, action = await upsert_notebookcheck_reference_offer(
                db,
                variant=variant,
                source_url=offer_data.seller_url,
                parsed=parsed,
                fx_result=fx_res,
                prov=prov,
                is_family_level=not is_exact_cfg,
                review_published_at=pub_dt,
                now=now,
            )
            return action in {"created", "updated"}
        except Exception:
            return False

    # Reuse an existing disabled/structural ProviderConfig if present (NEVER enables disabled providers!)
    pc = (await db.execute(select(ProviderConfig).limit(1))).scalar_one_or_none()
    if pc is None:
        return False

    seller_name = sanitize_text(payload.seller_name or source.display_name, max_len=200)
    seller_domain = (payload.seller_domain or source.domain or "").strip().lower() or None
    seller = (
        await db.execute(
            select(Seller).where(
                func.lower(Seller.name) == seller_name.lower(),
                func.coalesce(func.lower(Seller.domain), "") == (seller_domain or ""),
            )
        )
    ).scalar_one_or_none()
    if seller is None:
        offer_trust = classify_source_trust(
            url=offer_data.seller_url,
            seller_name=seller_name,
            seller_domain=seller_domain,
        )
        seller = Seller(
            id=new_uuid7(),
            name=seller_name,
            seller_type=(
                "manufacturer"
                if (source.source_category == "manufacturer" or offer_trust["is_official_brand"])
                else "retailer"
            ),
            domain=seller_domain,
        )
        db.add(seller)
        await db.flush()

    ext_id = f"owd:{source.source_key}:{variant.sku_fingerprint[:32]}"
    mapping = (
        await db.execute(
            select(SellerProductMapping).where(
                SellerProductMapping.provider_config_id == pc.id,
                SellerProductMapping.seller_id == seller.id,
                SellerProductMapping.external_item_id == ext_id,
            )
        )
    ).scalar_one_or_none()
    if mapping is None:
        mapping = SellerProductMapping(
            id=new_uuid7(),
            provider_config_id=pc.id,
            seller_id=seller.id,
            external_item_id=ext_id,
            external_url=offer_data.seller_url,
            external_url_hash=_url_hash(offer_data.seller_url),
            canonical_variant_id=variant.id,
            match_status="exact_match",
            match_confidence=Decimal("0.950"),
            match_signals={"origin": "open_world_discovery", "source_key": source.source_key},
            raw_title=sanitize_text(payload.title, max_len=500),
            raw_identifiers={"sku": payload.sku, "model_number": payload.model_number, "gtin": payload.gtin},
            raw_payload_hash=payload.payload_hash,
            last_seen_at=now,
        )
        db.add(mapping)
        await db.flush()

    # Map open-world source types cleanly onto Phase 4C normalizer's source_type
    norm_source_type = (
        "official_api"
        if payload.source_type in {"official_api", "open_spec_catalog", "manufacturer_public", "structured_web"}
        else "affiliate_feed"
    )
    try:
        res = await normalize_and_upsert_offer(
            db,
            NormalizedOfferInput(
                seller_id=seller.id,
                provenance_id=prov.id,
                source_type=norm_source_type,
                seller_url=offer_data.seller_url,
                current_price=offer_data.selling_price,
                currency=offer_data.currency,
                shipping_charge=None,  # Never fabricate shipping charges
                tax_status="unknown",
                availability=offer_data.availability,  # type: ignore[arg-type]
                mapping_id=mapping.id,
                observed_at=now,
            ),
            now=now,
        )
        # Enforce honest cached state for non-real-time web/feed discovery
        if isinstance(res.offer, Offer) and source.freshness_ttl_minutes > 15:
            res.offer.price_state = "cached"
            res.offer.freshness_tier = "recent_24h"
        await db.flush()
        return True
    except Exception:
        return False


def format_canonical_card(
    prod: Product,
    variant: ProductVariant,
    brand: Brand | None,
    specs: list[ProductSpecification],
    best_offer: Offer | None,
    *,
    price_provenance: dict[str, Any] | None = None,
    secondary_price_reference: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Serialize a verified canonical product/variant with honest price provenance."""
    from app.modules.discovery.open_world.notebookcheck_price import classify_offer_provenance

    prov_info = price_provenance if price_provenance is not None else classify_offer_provenance(best_offer)
    return {
        "product_id": str(prod.id),
        "variant_id": str(variant.id),
        "slug": prod.slug,
        "title": prod.title,
        "family_slug": prod.family_slug or prod.slug,
        "family_name": prod.family_name or prod.title,
        "brand": brand.name if brand else None,
        "variant_label": variant.variant_label,
        "model_number": variant.model_number,
        "generation_year": variant.generation_year,
        "identity_status": variant.identity_status,
        "image_url": variant.primary_image_url,
        "sku_fingerprint": variant.sku_fingerprint,
        "gtin": variant.gtin,
        "region_code": variant.region_code,
        "is_demo_seed": variant.is_demo_seed,
        "origin": "demo_seed" if variant.is_demo_seed else "open_world_discovered",
        "differentiators": dict(variant.differentiators or {}),
        "specifications": [
            {
                "attr_key": s.attr_key,
                "value_numeric": str(s.value_numeric) if s.value_numeric is not None else None,
                "unit": s.unit,
                "value_text": s.value_text,
                "is_verified": s.is_verified,
                "has_spec_conflict": s.has_spec_conflict,
            }
            for s in specs
        ],
        "price_state": best_offer.price_state if best_offer else "unavailable",
        "freshness_tier": best_offer.freshness_tier if best_offer else "unavailable",
        "price_inr": str(best_offer.current_price) if best_offer else None,
        "price_source_kind": prov_info["price_source_kind"],
        "price_provenance": prov_info,
        "secondary_price_reference": secondary_price_reference,
        "shipping_unknown": (best_offer.shipping_charge is None) if best_offer else True,
        "price_notice": prov_info["note"],
    }
