"""S11 Module B — Non-custodial Equipment Rentals service with GiST overlap prevention."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import desc, func, or_, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.academic.models import College
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import ProductCategory
from app.modules.marketplace.models import MarketplaceListing, Rental, RentalBooking
from app.modules.marketplace.safety import (
    NON_CUSTODIAL_RENTAL_NOTICE,
    check_prohibited_listing_text,
    display_seller_identity,
    resolve_variant_retail_context,
    sanitize_coarse_location,
    write_audit_log,
)
from app.modules.marketplace.schemas import (
    RentalBookingCreateRequest,
    RentalBookingDTO,
    RentalBookingTransitionRequest,
    RentalCreateRequest,
    RentalDTO,
    RentalUpdateRequest,
)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _compute_rental_quote(rental: Rental, start_at: datetime, end_at: datetime, basis: str) -> Decimal:
    duration_hours = (end_at - start_at).total_seconds() / 3600.0
    if duration_hours <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="End time must be after start time.",
        )
    if basis == "hourly":
        rate = rental.hourly_rate_inr
        units = max(1, math.ceil(duration_hours))
    elif basis == "daily":
        rate = rental.daily_rate_inr
        units = max(1, math.ceil(duration_hours / 24.0))
    elif basis == "weekly":
        rate = rental.weekly_rate_inr
        units = max(1, math.ceil(duration_hours / (24.0 * 7.0)))
    else:
        rate = rental.semester_rate_inr
        units = 1
    if rate is None:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Rate basis '{basis}' is not offered for this rental listing.",
        )
    return (rate * Decimal(units)).quantize(Decimal("0.01"))


async def _to_rental_dto(
    db: AsyncSession,
    rental: Rental,
    listing: MarketplaceListing,
    *,
    viewer_id: uuid.UUID | None,
) -> RentalDTO:
    owner = await db.get(User, listing.seller_user_id)
    college = await db.get(College, listing.college_id)
    cat = await db.get(ProductCategory, listing.category_id)
    retail_ctx = await resolve_variant_retail_context(db, listing.variant_id)
    owner_name, owner_ver = display_seller_identity(owner)

    rng = rental.available_range
    avail_from: date = rng.lower if getattr(rng, "lower", None) is not None else date.today()
    avail_until: date = rng.upper if getattr(rng, "upper", None) is not None else date.today()
    if getattr(rng, "upper_inc", True) is False and getattr(rng, "upper", None) is not None:
        avail_until = avail_until - timedelta(days=1)

    return RentalDTO(
        id=rental.id,
        listing_id=listing.id,
        title=listing.title,
        description=listing.description,
        condition_grade=str(listing.condition_grade).strip(),
        brand_name=listing.brand_name or retail_ctx["brand_name"],
        model_number=listing.model_number or retail_ctx["model_number"],
        coarse_location=listing.coarse_location,
        college_id=listing.college_id,
        college_name=college.name if college else None,
        category_id=listing.category_id,
        category_name=cat.name if cat else None,
        variant_id=listing.variant_id,
        product_slug=retail_ctx["product_slug"],
        retail_price_inr=retail_ctx["retail_price_inr"],
        retail_price_state=retail_ctx["retail_price_state"],
        hourly_rate_inr=rental.hourly_rate_inr,
        daily_rate_inr=rental.daily_rate_inr,
        weekly_rate_inr=rental.weekly_rate_inr,
        semester_rate_inr=rental.semester_rate_inr,
        deposit_inr=rental.deposit_inr,
        available_from=avail_from,
        available_until=avail_until,
        terms_text=rental.terms_text,
        cancellation_hours_notice=int(rental.cancellation_hours_notice),
        is_available=bool(rental.is_available),
        owner_user_id=listing.seller_user_id,
        owner_display_name=owner_name,
        owner_verification_status=owner_ver,
        is_owner=viewer_id == listing.seller_user_id if viewer_id else False,
        custodial_notice=NON_CUSTODIAL_RENTAL_NOTICE,
    )


async def _to_booking_dto(
    db: AsyncSession,
    b: RentalBooking,
    *,
    viewer_id: uuid.UUID,
) -> RentalBookingDTO:
    listing = await db.get(MarketplaceListing, b.listing_id)
    renter = await db.get(User, b.renter_user_id)
    owner = await db.get(User, b.owner_user_id)
    r_name, _ = display_seller_identity(renter)
    o_name, _ = display_seller_identity(owner)
    return RentalBookingDTO(
        id=b.id,
        rental_id=b.rental_id,
        listing_id=b.listing_id,
        listing_title=listing.title if listing else "Rental Item",
        renter_display_name=r_name,
        owner_display_name=o_name,
        is_renter=b.renter_user_id == viewer_id,
        is_owner=b.owner_user_id == viewer_id,
        start_at=b.slot_range.lower,
        end_at=b.slot_range.upper,
        rate_basis=b.rate_basis,
        quoted_total_inr=b.quoted_total_inr,
        deposit_inr=b.deposit_inr,
        status=b.status,
        pickup_condition_note=b.pickup_condition_note,
        return_condition_note=b.return_condition_note,
        dispute_reason=b.dispute_reason,
        cancelled_reason=b.cancelled_reason,
        created_at=b.created_at,
        custodial_notice=NON_CUSTODIAL_RENTAL_NOTICE,
    )


async def create_rental_listing(
    db: AsyncSession,
    *,
    owner: User,
    payload: RentalCreateRequest,
) -> RentalDTO:
    if payload.available_until < payload.available_from:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="available_until must be on or after available_from.",
        )
    if all(
        r is None
        for r in (
            payload.hourly_rate_inr,
            payload.daily_rate_inr,
            payload.weekly_rate_inr,
            payload.semester_rate_inr,
        )
    ):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="At least one rental rate (hourly, daily, weekly, or semester) is required.",
        )
    flags = check_prohibited_listing_text(f"{payload.title} {payload.description or ''}")
    if flags:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Rental listing blocked: {', '.join(flags)}.",
        )
    if await db.get(ProductCategory, payload.category_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Category not found.")
    if await db.get(College, payload.college_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="College not found.")
    retail_ctx = await resolve_variant_retail_context(db, payload.variant_id)

    base_price = (
        payload.daily_rate_inr
        or payload.hourly_rate_inr
        or payload.weekly_rate_inr
        or payload.semester_rate_inr
        or Decimal("0.00")
    )
    listing = MarketplaceListing(
        seller_user_id=owner.id,
        college_id=payload.college_id,
        variant_id=payload.variant_id,
        category_id=payload.category_id,
        listing_type="rental",
        condition_grade=payload.condition_grade,
        price_inr=base_price.quantize(Decimal("0.01")),
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        brand_name=payload.brand_name or retail_ctx["brand_name"],
        model_number=payload.model_number or retail_ctx["model_number"],
        coarse_location=sanitize_coarse_location(payload.coarse_location),
        status="available",
        moderation_status="approved",
    )
    db.add(listing)
    await db.flush()

    rental = Rental(
        listing_id=listing.id,
        hourly_rate_inr=payload.hourly_rate_inr,
        daily_rate_inr=payload.daily_rate_inr,
        weekly_rate_inr=payload.weekly_rate_inr,
        semester_rate_inr=payload.semester_rate_inr,
        deposit_inr=payload.deposit_inr.quantize(Decimal("0.01")),
        available_range=Range(payload.available_from, payload.available_until + timedelta(days=1), bounds="[)"),
        terms_text=payload.terms_text.strip() if payload.terms_text else None,
        cancellation_hours_notice=payload.cancellation_hours_notice,
        is_available=True,
    )
    db.add(rental)
    await db.flush()
    await write_audit_log(
        db,
        actor_user_id=owner.id,
        action="rental.listing.created",
        resource_type="rental",
        resource_id=str(rental.id),
        metadata={"listing_id": str(listing.id)},
    )
    await db.commit()
    await db.refresh(rental)
    await db.refresh(listing)
    return await _to_rental_dto(db, rental, listing, viewer_id=owner.id)


async def list_rentals(
    db: AsyncSession,
    *,
    viewer_id: uuid.UUID | None = None,
    q: str | None = None,
    category_id: uuid.UUID | None = None,
    coarse_location: str | None = None,
    college_id: uuid.UUID | None = None,
    max_daily_rate: Decimal | None = None,
    variant_id: uuid.UUID | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[RentalDTO], int]:
    stmt = (
        select(Rental, MarketplaceListing)
        .join(MarketplaceListing, Rental.listing_id == MarketplaceListing.id)
        .where(
            Rental.is_available.is_(True),
            MarketplaceListing.moderation_status.in_(("approved", "flagged")),
            MarketplaceListing.status.in_(("available", "active")),
        )
    )
    if q:
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                MarketplaceListing.title.ilike(pat),
                MarketplaceListing.description.ilike(pat),
                MarketplaceListing.brand_name.ilike(pat),
            )
        )
    if category_id is not None:
        stmt = stmt.where(MarketplaceListing.category_id == category_id)
    if coarse_location:
        stmt = stmt.where(MarketplaceListing.coarse_location.ilike(f"%{coarse_location.strip()}%"))
    if college_id is not None:
        stmt = stmt.where(MarketplaceListing.college_id == college_id)
    if max_daily_rate is not None:
        stmt = stmt.where(Rental.daily_rate_inr <= max_daily_rate)
    if variant_id is not None:
        stmt = stmt.where(MarketplaceListing.variant_id == variant_id)

    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (
        await db.execute(
            stmt.order_by(desc(MarketplaceListing.created_at))
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    dtos = [await _to_rental_dto(db, r, lst, viewer_id=viewer_id) for r, lst in rows]
    return dtos, total


async def get_rental_detail(
    db: AsyncSession,
    *,
    rental_id: uuid.UUID,
    viewer_id: uuid.UUID | None = None,
) -> RentalDTO:
    row = (
        await db.execute(
            select(Rental, MarketplaceListing)
            .join(MarketplaceListing, Rental.listing_id == MarketplaceListing.id)
            .where(or_(Rental.id == rental_id, Rental.listing_id == rental_id))
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rental not found.")
    return await _to_rental_dto(db, row[0], row[1], viewer_id=viewer_id)


async def update_rental(
    db: AsyncSession,
    *,
    rental_id: uuid.UUID,
    owner: User,
    payload: RentalUpdateRequest,
) -> RentalDTO:
    row = (
        await db.execute(
            select(Rental, MarketplaceListing)
            .join(MarketplaceListing, Rental.listing_id == MarketplaceListing.id)
            .where(Rental.id == rental_id)
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rental not found.")
    rental, listing = row
    if listing.seller_user_id != owner.id and owner.role != "platform_admin":
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not rental owner.")
    if payload.is_available is not None:
        rental.is_available = payload.is_available
    if payload.daily_rate_inr is not None:
        rental.daily_rate_inr = payload.daily_rate_inr
    if payload.weekly_rate_inr is not None:
        rental.weekly_rate_inr = payload.weekly_rate_inr
    if payload.terms_text is not None:
        rental.terms_text = payload.terms_text.strip()
    await db.commit()
    await db.refresh(rental)
    await db.refresh(listing)
    return await _to_rental_dto(db, rental, listing, viewer_id=owner.id)


async def create_rental_booking(
    db: AsyncSession,
    *,
    rental_id: uuid.UUID,
    renter: User,
    payload: RentalBookingCreateRequest,
) -> RentalBookingDTO:
    row = (
        await db.execute(
            select(Rental, MarketplaceListing)
            .join(MarketplaceListing, Rental.listing_id == MarketplaceListing.id)
            .where(or_(Rental.id == rental_id, Rental.listing_id == rental_id))
            .with_for_update()
        )
    ).first()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rental not found.")
    rental, listing = row
    if not rental.is_available or listing.status not in {"available", "active"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This equipment is currently unavailable for booking.",
        )
    if listing.seller_user_id == renter.id:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="You cannot book your own rental listing.",
        )

    start_utc = _as_utc(payload.start_at)
    end_utc = _as_utc(payload.end_at)
    if end_utc <= start_utc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Booking end time must be after start time.",
        )
    rng = rental.available_range
    if getattr(rng, "lower", None) is not None and start_utc.date() < rng.lower:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Requested start date is before the owner's availability window.",
        )
    if getattr(rng, "upper", None) is not None and end_utc.date() > rng.upper:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Requested end date exceeds the owner's availability window.",
        )

    quoted = _compute_rental_quote(rental, start_utc, end_utc, payload.rate_basis)
    booking = RentalBooking(
        rental_id=rental.id,
        listing_id=listing.id,
        renter_user_id=renter.id,
        owner_user_id=listing.seller_user_id,
        slot_range=Range(start_utc, end_utc, bounds="[)"),
        rate_basis=payload.rate_basis,
        quoted_total_inr=quoted,
        deposit_inr=rental.deposit_inr,
        status="requested",
    )
    db.add(booking)
    try:
        await db.flush()
        await write_audit_log(
            db,
            actor_user_id=renter.id,
            action="rental.booking.requested",
            resource_type="rental_booking",
            resource_id=str(booking.id),
            metadata={"rental_id": str(rental.id), "quoted_total_inr": str(quoted)},
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Requested dates overlap an existing booking for this equipment.",
        ) from exc
    await db.refresh(booking)
    return await _to_booking_dto(db, booking, viewer_id=renter.id)


async def transition_rental_booking(
    db: AsyncSession,
    *,
    booking_id: uuid.UUID,
    actor: User,
    payload: RentalBookingTransitionRequest,
) -> RentalBookingDTO:
    booking = (
        await db.execute(
            select(RentalBooking).where(RentalBooking.id == booking_id).with_for_update()
        )
    ).scalar_one_or_none()
    if booking is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Rental booking not found.")

    is_owner = actor.id == booking.owner_user_id
    is_renter = actor.id == booking.renter_user_id
    if not (is_owner or is_renter or actor.role == "platform_admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not authorized for this booking.")

    cur = booking.status
    nxt = payload.target_status
    allowed_map: dict[tuple[str, str], str] = {
        ("requested", "approved"): "owner",
        ("requested", "rejected"): "owner",
        ("requested", "cancelled"): "renter",
        ("approved", "active"): "either",
        ("approved", "cancelled"): "either",
        ("active", "return_requested"): "renter",
        ("active", "disputed"): "either",
        ("return_requested", "returned"): "owner",
        ("return_requested", "disputed"): "either",
    }
    rule = allowed_map.get((cur, nxt))
    if rule is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Invalid rental booking transition from '{cur}' to '{nxt}'.",
        )
    if rule == "owner" and not (is_owner or actor.role == "platform_admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only owner can perform this step.")
    if rule == "renter" and not (is_renter or actor.role == "platform_admin"):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only renter can perform this step.")

    # Cancellation notice rule for approved bookings cancelled by renter
    if cur == "approved" and nxt == "cancelled" and is_renter and not is_owner:
        rental = await db.get(Rental, booking.rental_id)
        notice_h = int(rental.cancellation_hours_notice) if rental else 24
        start_utc = _as_utc(booking.slot_range.lower)
        if datetime.now(UTC) > start_utc - timedelta(hours=notice_h):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Cancellation requires at least {notice_h} hours notice before pickup.",
            )

    booking.status = nxt
    note = payload.note.strip() if payload.note else None
    if nxt == "active" and note:
        booking.pickup_condition_note = note
    elif nxt == "returned" and note:
        booking.return_condition_note = note
    elif nxt == "disputed":
        booking.dispute_reason = note or "Condition or return dispute reported."
    elif nxt == "cancelled":
        booking.cancelled_reason = note

    await write_audit_log(
        db,
        actor_user_id=actor.id,
        action=f"rental.booking.{nxt}",
        resource_type="rental_booking",
        resource_id=str(booking.id),
        metadata={"from": cur, "to": nxt},
    )
    await db.commit()
    await db.refresh(booking)
    return await _to_booking_dto(db, booking, viewer_id=actor.id)


async def list_my_rental_bookings(db: AsyncSession, *, user: User) -> list[RentalBookingDTO]:
    rows = (
        await db.execute(
            select(RentalBooking)
            .where(RentalBooking.renter_user_id == user.id)
            .order_by(desc(RentalBooking.created_at))
        )
    ).scalars().all()
    return [await _to_booking_dto(db, b, viewer_id=user.id) for b in rows]


async def list_owner_rental_management(
    db: AsyncSession,
    *,
    owner: User,
) -> dict[str, Any]:
    rent_rows = (
        await db.execute(
            select(Rental, MarketplaceListing)
            .join(MarketplaceListing, Rental.listing_id == MarketplaceListing.id)
            .where(MarketplaceListing.seller_user_id == owner.id)
            .order_by(desc(MarketplaceListing.created_at))
        )
    ).all()
    bookings = (
        await db.execute(
            select(RentalBooking)
            .where(RentalBooking.owner_user_id == owner.id)
            .order_by(desc(RentalBooking.created_at))
        )
    ).scalars().all()
    return {
        "listings": [await _to_rental_dto(db, r, lst, viewer_id=owner.id) for r, lst in rent_rows],
        "incoming_bookings": [await _to_booking_dto(db, b, viewer_id=owner.id) for b in bookings],
    }
