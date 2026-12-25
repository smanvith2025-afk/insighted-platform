"""S11 Module A — Non-custodial Student Marketplace service."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.academic.models import College
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import ProductCategory
from app.modules.marketplace.models import (
    MarketplaceInquiry,
    MarketplaceListing,
    MarketplaceReport,
    MarketplaceSavedListing,
)
from app.modules.marketplace.safety import (
    NON_CUSTODIAL_MARKETPLACE_NOTICE,
    check_prohibited_listing_text,
    check_suspicious_price_flags,
    compute_listing_dedup_hash,
    display_seller_identity,
    resolve_variant_retail_context,
    sanitize_coarse_location,
    write_audit_log,
)
from app.modules.marketplace.schemas import (
    InquiryCreateRequest,
    InquiryDTO,
    ListingCreateRequest,
    ListingUpdateRequest,
    MarketplaceListingDTO,
    ModerationDecisionRequest,
    ReportCreateRequest,
    ReportDTO,
)


async def _to_listing_dto(
    db: AsyncSession,
    listing: MarketplaceListing,
    *,
    viewer_id: uuid.UUID | None,
    saved_ids: set[uuid.UUID] | None = None,
) -> MarketplaceListingDTO:
    seller = await db.get(User, listing.seller_user_id)
    college = await db.get(College, listing.college_id)
    category = await db.get(ProductCategory, listing.category_id)
    retail_ctx = await resolve_variant_retail_context(db, listing.variant_id)
    seller_name, seller_ver = display_seller_identity(seller)

    is_saved = False
    if saved_ids is not None:
        is_saved = listing.id in saved_ids
    elif viewer_id is not None:
        found = (
            await db.execute(
                select(MarketplaceSavedListing.id).where(
                    MarketplaceSavedListing.user_id == viewer_id,
                    MarketplaceSavedListing.listing_id == listing.id,
                )
            )
        ).scalar_one_or_none()
        is_saved = found is not None

    img_urls = [f"/api/v1/marketplace/media/{k}" for k in (listing.image_keys or [])]
    return MarketplaceListingDTO(
        id=listing.id,
        title=listing.title,
        description=listing.description,
        listing_type=listing.listing_type,
        condition_grade=str(listing.condition_grade).strip(),
        condition_checklist=dict(listing.condition_checklist or {}),
        price_inr=listing.price_inr,
        price_source_label="student_listed",
        desired_trade_category=listing.desired_trade_category,
        brand_name=listing.brand_name or retail_ctx["brand_name"],
        model_number=listing.model_number or retail_ctx["model_number"],
        defects_notes=listing.defects_notes,
        purchase_date=listing.purchase_date,
        warranty_status=listing.warranty_status,
        warranty_evidence_note=listing.warranty_evidence_note,
        coarse_location=listing.coarse_location,
        image_urls=img_urls,
        status=listing.status,
        moderation_status=listing.moderation_status,
        suspicion_flags=list(listing.suspicion_flags or []),
        college_id=listing.college_id,
        college_name=college.name if college is not None else None,
        category_id=listing.category_id,
        category_name=category.name if category is not None else None,
        variant_id=listing.variant_id,
        product_slug=retail_ctx["product_slug"],
        product_title=retail_ctx["product_title"],
        retail_price_inr=retail_ctx["retail_price_inr"],
        retail_price_state=retail_ctx["retail_price_state"],
        seller_user_id=listing.seller_user_id,
        seller_display_name=seller_name,
        seller_verification_status=seller_ver,
        is_saved=is_saved,
        is_owner=viewer_id == listing.seller_user_id if viewer_id is not None else False,
        created_at=listing.created_at,
        updated_at=listing.updated_at,
        custodial_notice=NON_CUSTODIAL_MARKETPLACE_NOTICE,
    )


async def create_listing(
    db: AsyncSession,
    *,
    user: User,
    payload: ListingCreateRequest,
) -> MarketplaceListingDTO:
    cat = await db.get(ProductCategory, payload.category_id)
    if cat is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    col = await db.get(College, payload.college_id)
    if col is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="College not found.")

    combined_text = f"{payload.title} {payload.description or ''} {payload.defects_notes or ''}"
    prohibited_flags = check_prohibited_listing_text(combined_text)
    if prohibited_flags:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Listing blocked by prohibited-content policy: {', '.join(prohibited_flags)}.",
        )

    retail_ctx = await resolve_variant_retail_context(db, payload.variant_id)
    if payload.variant_id is not None and retail_ctx["product_title"] is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Linked variant not found.")

    dedup_hash = compute_listing_dedup_hash(
        seller_user_id=user.id,
        title=payload.title,
        model_number=payload.model_number or retail_ctx["model_number"],
        variant_id=payload.variant_id,
    )
    dup = (
        await db.execute(
            select(MarketplaceListing.id).where(
                MarketplaceListing.dedup_hash == dedup_hash,
                MarketplaceListing.status.in_(("available", "active", "reserved")),
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate active listing detected for the same item and model.",
        )

    suspicion_flags = check_suspicious_price_flags(
        student_price_inr=payload.price_inr,
        retail_price_inr=retail_ctx["retail_price_inr"],
        retail_price_state=retail_ctx["retail_price_state"],
    )
    mod_status = "flagged" if suspicion_flags else "approved"

    listing = MarketplaceListing(
        seller_user_id=user.id,
        college_id=payload.college_id,
        variant_id=payload.variant_id,
        category_id=payload.category_id,
        listing_type=payload.listing_type,
        condition_grade=payload.condition_grade,
        condition_checklist=payload.condition_checklist,
        price_inr=payload.price_inr.quantize(Decimal("0.01")),
        desired_trade_category=payload.desired_trade_category,
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        brand_name=(payload.brand_name or retail_ctx["brand_name"]),
        model_number=(payload.model_number or retail_ctx["model_number"]),
        defects_notes=payload.defects_notes.strip() if payload.defects_notes else None,
        purchase_date=payload.purchase_date,
        warranty_status=payload.warranty_status,
        warranty_evidence_note=payload.warranty_evidence_note,
        coarse_location=sanitize_coarse_location(payload.coarse_location),
        moderation_status=mod_status,
        suspicion_flags=suspicion_flags,
        dedup_hash=dedup_hash,
        status="available",
    )
    db.add(listing)
    await db.flush()
    await write_audit_log(
        db,
        actor_user_id=user.id,
        action="marketplace.listing.created",
        resource_type="marketplace_listing",
        resource_id=str(listing.id),
        metadata={"flags": suspicion_flags, "listing_type": payload.listing_type},
    )
    await db.commit()
    await db.refresh(listing)
    return await _to_listing_dto(db, listing, viewer_id=user.id)


async def list_listings(
    db: AsyncSession,
    *,
    viewer_id: uuid.UUID | None = None,
    q: str | None = None,
    category_id: uuid.UUID | None = None,
    brand: str | None = None,
    model_number: str | None = None,
    condition_grade: str | None = None,
    min_price: Decimal | None = None,
    max_price: Decimal | None = None,
    coarse_location: str | None = None,
    college_id: uuid.UUID | None = None,
    variant_id: uuid.UUID | None = None,
    listing_type: str | None = None,
    sort: str = "newest",
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[MarketplaceListingDTO], int]:
    stmt = select(MarketplaceListing).where(
        MarketplaceListing.listing_type != "rental",
        MarketplaceListing.status.in_(("available", "active", "reserved")),
        MarketplaceListing.moderation_status.in_(("approved", "flagged")),
    )
    if q:
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                MarketplaceListing.title.ilike(pat),
                MarketplaceListing.description.ilike(pat),
                MarketplaceListing.brand_name.ilike(pat),
                MarketplaceListing.model_number.ilike(pat),
            )
        )
    if category_id is not None:
        stmt = stmt.where(MarketplaceListing.category_id == category_id)
    if brand:
        stmt = stmt.where(MarketplaceListing.brand_name.ilike(f"%{brand.strip()}%"))
    if model_number:
        stmt = stmt.where(MarketplaceListing.model_number.ilike(f"%{model_number.strip()}%"))
    if condition_grade:
        stmt = stmt.where(MarketplaceListing.condition_grade == condition_grade.upper())
    if min_price is not None:
        stmt = stmt.where(MarketplaceListing.price_inr >= min_price)
    if max_price is not None:
        stmt = stmt.where(MarketplaceListing.price_inr <= max_price)
    if coarse_location:
        stmt = stmt.where(MarketplaceListing.coarse_location.ilike(f"%{coarse_location.strip()}%"))
    if college_id is not None:
        stmt = stmt.where(MarketplaceListing.college_id == college_id)
    if variant_id is not None:
        stmt = stmt.where(MarketplaceListing.variant_id == variant_id)
    if listing_type:
        stmt = stmt.where(MarketplaceListing.listing_type == listing_type)

    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())

    order_col: Any = desc(MarketplaceListing.created_at)
    if sort == "price_asc":
        order_col = asc(MarketplaceListing.price_inr)
    elif sort == "price_desc":
        order_col = desc(MarketplaceListing.price_inr)

    rows = (
        await db.execute(
            stmt.order_by(order_col).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()

    saved_ids: set[uuid.UUID] = set()
    if viewer_id is not None and rows:
        ids = [r.id for r in rows]
        saved_rows = (
            await db.execute(
                select(MarketplaceSavedListing.listing_id).where(
                    MarketplaceSavedListing.user_id == viewer_id,
                    MarketplaceSavedListing.listing_id.in_(ids),
                )
            )
        ).scalars().all()
        saved_ids = set(saved_rows)

    dtos = [await _to_listing_dto(db, r, viewer_id=viewer_id, saved_ids=saved_ids) for r in rows]
    return dtos, total


async def get_listing_detail(
    db: AsyncSession,
    *,
    listing_id: uuid.UUID,
    viewer: User | None,
) -> MarketplaceListingDTO:
    listing = await db.get(MarketplaceListing, listing_id)
    if listing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Listing not found.")
    is_admin = viewer is not None and viewer.role in {"college_admin", "platform_admin"}
    is_owner = viewer is not None and viewer.id == listing.seller_user_id
    if listing.moderation_status == "removed" and not (is_admin or is_owner):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Listing not found.")
    return await _to_listing_dto(db, listing, viewer_id=viewer.id if viewer else None)


async def update_listing(
    db: AsyncSession,
    *,
    listing_id: uuid.UUID,
    user: User,
    payload: ListingUpdateRequest,
) -> MarketplaceListingDTO:
    listing = await db.get(MarketplaceListing, listing_id)
    if listing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Listing not found.")
    if listing.seller_user_id != user.id and user.role != "platform_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not listing owner.")
    if listing.moderation_status == "removed" and user.role != "platform_admin":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Removed listing cannot be edited.")

    if payload.title is not None:
        flags = check_prohibited_listing_text(payload.title)
        if flags:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Update blocked: {', '.join(flags)}.",
            )
        listing.title = payload.title.strip()
    if payload.description is not None:
        flags = check_prohibited_listing_text(payload.description)
        if flags:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Update blocked: {', '.join(flags)}.",
            )
        listing.description = payload.description.strip()
    if payload.condition_grade is not None:
        listing.condition_grade = payload.condition_grade
    if payload.price_inr is not None:
        listing.price_inr = payload.price_inr.quantize(Decimal("0.01"))
    if payload.defects_notes is not None:
        listing.defects_notes = payload.defects_notes.strip()
    if payload.warranty_status is not None:
        listing.warranty_status = payload.warranty_status
    if payload.warranty_evidence_note is not None:
        listing.warranty_evidence_note = payload.warranty_evidence_note
    if payload.coarse_location is not None:
        listing.coarse_location = sanitize_coarse_location(payload.coarse_location)
    if payload.status is not None:
        listing.status = payload.status

    await write_audit_log(
        db,
        actor_user_id=user.id,
        action="marketplace.listing.updated",
        resource_type="marketplace_listing",
        resource_id=str(listing.id),
        metadata={"status": listing.status},
    )
    await db.commit()
    await db.refresh(listing)
    return await _to_listing_dto(db, listing, viewer_id=user.id)


async def attach_listing_image_key(
    db: AsyncSession,
    *,
    listing_id: uuid.UUID,
    user: User,
    image_key: str,
) -> MarketplaceListingDTO:
    listing = await db.get(MarketplaceListing, listing_id)
    if listing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Listing not found.")
    if listing.seller_user_id != user.id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not listing owner.")
    keys = list(listing.image_keys or [])
    if len(keys) >= 6:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Maximum of 6 images allowed per listing.",
        )
    keys.append(image_key)
    listing.image_keys = keys
    await write_audit_log(
        db,
        actor_user_id=user.id,
        action="marketplace.listing.image_added",
        resource_type="marketplace_listing",
        resource_id=str(listing.id),
        metadata={"count": len(keys)},
    )
    await db.commit()
    await db.refresh(listing)
    return await _to_listing_dto(db, listing, viewer_id=user.id)


async def list_my_listings(
    db: AsyncSession,
    *,
    user: User,
) -> list[MarketplaceListingDTO]:
    rows = (
        await db.execute(
            select(MarketplaceListing)
            .where(
                MarketplaceListing.seller_user_id == user.id,
                MarketplaceListing.listing_type != "rental",
            )
            .order_by(desc(MarketplaceListing.created_at))
        )
    ).scalars().all()
    return [await _to_listing_dto(db, r, viewer_id=user.id) for r in rows]


async def toggle_saved_listing(
    db: AsyncSession,
    *,
    listing_id: uuid.UUID,
    user: User,
    save: bool,
) -> bool:
    listing = await db.get(MarketplaceListing, listing_id)
    if listing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Listing not found.")
    existing = (
        await db.execute(
            select(MarketplaceSavedListing).where(
                MarketplaceSavedListing.user_id == user.id,
                MarketplaceSavedListing.listing_id == listing_id,
            )
        )
    ).scalar_one_or_none()
    if save and existing is None:
        db.add(MarketplaceSavedListing(user_id=user.id, listing_id=listing_id))
        try:
            await db.commit()
        except IntegrityError:
            await db.rollback()
    elif not save and existing is not None:
        await db.delete(existing)
        await db.commit()
    return save


async def list_saved_listings(
    db: AsyncSession,
    *,
    user: User,
) -> list[MarketplaceListingDTO]:
    rows = (
        await db.execute(
            select(MarketplaceListing)
            .join(MarketplaceSavedListing, MarketplaceSavedListing.listing_id == MarketplaceListing.id)
            .where(MarketplaceSavedListing.user_id == user.id)
            .order_by(desc(MarketplaceSavedListing.created_at))
        )
    ).scalars().all()
    saved_ids = {r.id for r in rows}
    return [await _to_listing_dto(db, r, viewer_id=user.id, saved_ids=saved_ids) for r in rows]


async def create_inquiry(
    db: AsyncSession,
    *,
    listing_id: uuid.UUID,
    sender: User,
    payload: InquiryCreateRequest,
) -> InquiryDTO:
    listing = await db.get(MarketplaceListing, listing_id)
    if listing is None or listing.moderation_status == "removed":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Listing not found.")
    if listing.seller_user_id == sender.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="You cannot send an inquiry to your own listing.",
        )
    inq = MarketplaceInquiry(
        listing_id=listing_id,
        sender_user_id=sender.id,
        recipient_user_id=listing.seller_user_id,
        message=payload.message.strip(),
        status="open",
    )
    db.add(inq)
    await db.flush()
    await write_audit_log(
        db,
        actor_user_id=sender.id,
        action="marketplace.inquiry.created",
        resource_type="marketplace_inquiry",
        resource_id=str(inq.id),
        metadata={"listing_id": str(listing_id)},
    )
    await db.commit()
    await db.refresh(inq)
    recip = await db.get(User, listing.seller_user_id)
    s_name, _ = display_seller_identity(sender)
    r_name, _ = display_seller_identity(recip)
    return InquiryDTO(
        id=inq.id,
        listing_id=inq.listing_id,
        listing_title=listing.title,
        sender_display_name=s_name,
        recipient_display_name=r_name,
        is_sender=True,
        message=inq.message,
        status=inq.status,
        created_at=inq.created_at,
    )


async def list_my_inquiries(db: AsyncSession, *, user: User) -> list[InquiryDTO]:
    rows = (
        await db.execute(
            select(MarketplaceInquiry)
            .where(
                or_(
                    MarketplaceInquiry.sender_user_id == user.id,
                    MarketplaceInquiry.recipient_user_id == user.id,
                )
            )
            .order_by(desc(MarketplaceInquiry.created_at))
            .limit(100)
        )
    ).scalars().all()
    dtos: list[InquiryDTO] = []
    for inq in rows:
        listing = await db.get(MarketplaceListing, inq.listing_id)
        sender = await db.get(User, inq.sender_user_id)
        recip = await db.get(User, inq.recipient_user_id)
        s_name, _ = display_seller_identity(sender)
        r_name, _ = display_seller_identity(recip)
        dtos.append(
            InquiryDTO(
                id=inq.id,
                listing_id=inq.listing_id,
                listing_title=listing.title if listing else "Listing",
                sender_display_name=s_name,
                recipient_display_name=r_name,
                is_sender=inq.sender_user_id == user.id,
                message=inq.message,
                status=inq.status,
                created_at=inq.created_at,
            )
        )
    return dtos


async def create_report(
    db: AsyncSession,
    *,
    listing_id: uuid.UUID,
    reporter: User,
    payload: ReportCreateRequest,
) -> ReportDTO:
    listing = await db.get(MarketplaceListing, listing_id)
    if listing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Listing not found.")
    rep = MarketplaceReport(
        listing_id=listing_id,
        reporter_user_id=reporter.id,
        reason_code=payload.reason_code,
        details=payload.details.strip() if payload.details else None,
        status="open",
    )
    if listing.moderation_status == "approved":
        listing.moderation_status = "flagged"
    db.add(rep)
    await db.flush()
    await write_audit_log(
        db,
        actor_user_id=reporter.id,
        action="marketplace.listing.reported",
        resource_type="marketplace_listing",
        resource_id=str(listing_id),
        metadata={"reason_code": payload.reason_code},
    )
    await db.commit()
    await db.refresh(rep)
    return ReportDTO(
        id=rep.id,
        listing_id=rep.listing_id,
        listing_title=listing.title,
        listing_moderation_status=listing.moderation_status,
        reason_code=rep.reason_code,
        details=rep.details,
        status=rep.status,
        resolution_note=rep.resolution_note,
        created_at=rep.created_at,
        resolved_at=rep.resolved_at,
    )


async def list_moderation_reports(db: AsyncSession) -> list[ReportDTO]:
    rows = (
        await db.execute(select(MarketplaceReport).order_by(desc(MarketplaceReport.created_at)).limit(100))
    ).scalars().all()
    dtos: list[ReportDTO] = []
    for rep in rows:
        listing = await db.get(MarketplaceListing, rep.listing_id)
        dtos.append(
            ReportDTO(
                id=rep.id,
                listing_id=rep.listing_id,
                listing_title=listing.title if listing else "Listing",
                listing_moderation_status=listing.moderation_status if listing else "removed",
                reason_code=rep.reason_code,
                details=rep.details,
                status=rep.status,
                resolution_note=rep.resolution_note,
                created_at=rep.created_at,
                resolved_at=rep.resolved_at,
            )
        )
    return dtos


async def moderate_listing(
    db: AsyncSession,
    *,
    listing_id: uuid.UUID,
    admin_user: User,
    payload: ModerationDecisionRequest,
) -> MarketplaceListingDTO:
    listing = await db.get(MarketplaceListing, listing_id)
    if listing is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Listing not found.")

    if payload.action == "approve":
        listing.moderation_status = "approved"
        rep_status = "dismissed"
    elif payload.action == "flag":
        listing.moderation_status = "flagged"
        rep_status = "reviewed_action_taken"
    else:
        listing.moderation_status = "removed"
        listing.status = "removed"
        rep_status = "reviewed_action_taken"

    open_reports = (
        await db.execute(
            select(MarketplaceReport).where(
                MarketplaceReport.listing_id == listing_id,
                MarketplaceReport.status == "open",
            )
        )
    ).scalars().all()
    now = datetime.now(UTC)
    for rep in open_reports:
        rep.status = rep_status
        rep.resolved_by_user_id = admin_user.id
        rep.resolution_note = payload.resolution_note
        rep.resolved_at = now

    await write_audit_log(
        db,
        actor_user_id=admin_user.id,
        action=f"marketplace.moderation.{payload.action}",
        resource_type="marketplace_listing",
        resource_id=str(listing_id),
        metadata={"note": payload.resolution_note or ""},
    )
    await db.commit()
    await db.refresh(listing)
    return await _to_listing_dto(db, listing, viewer_id=admin_user.id)
