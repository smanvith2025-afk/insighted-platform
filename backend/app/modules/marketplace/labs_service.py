"""S11 Module C — Laboratory Equipment Directory & Booking service with safety gates."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.dialects.postgresql import Range
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.academic.models import College
from app.modules.auth_profiles.models import User
from app.modules.discovery.models import Product, ProductVariant
from app.modules.marketplace.models import EquipmentBooking, LabAsset
from app.modules.marketplace.safety import display_seller_identity, write_audit_log
from app.modules.marketplace.schemas import (
    LabBookingCreateRequest,
    LabBookingDecisionRequest,
    LabBookingDTO,
    LabEquipmentCreateRequest,
    LabEquipmentDTO,
    LabEquipmentUpdateRequest,
    LabMaintenanceBlockRequest,
)

LAB_STAFF_ROLES: frozenset[str] = frozenset({"college_admin", "platform_admin", "senior_contributor"})


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def _to_equipment_dto(db: AsyncSession, asset: LabAsset) -> LabEquipmentDTO:
    college = await db.get(College, asset.college_id)
    product_slug: str | None = None
    if asset.variant_id is not None:
        v = await db.get(ProductVariant, asset.variant_id)
        if v is not None:
            p = await db.get(Product, v.product_id)
            product_slug = p.slug if p is not None else None
    return LabEquipmentDTO(
        id=asset.id,
        college_id=asset.college_id,
        college_name=college.name if college else None,
        variant_id=asset.variant_id,
        product_slug=product_slug,
        name=asset.name,
        category=asset.category,
        asset_type=asset.asset_type,
        manufacturer=asset.manufacturer,
        model_number=asset.model_number,
        specifications_json=dict(asset.specifications_json or {}),
        location=asset.location,
        operating_condition=asset.operating_condition,
        maintenance_status=asset.maintenance_status,
        usage_requirements=asset.usage_requirements,
        safety_prerequisites=list(asset.safety_prerequisites or []),
        booking_restrictions=asset.booking_restrictions,
        max_weekly_hours_per_student=int(asset.max_weekly_hours_per_student),
        requires_approval=bool(asset.requires_approval),
        is_active=bool(asset.is_active),
    )


async def _to_lab_booking_dto(db: AsyncSession, b: EquipmentBooking) -> LabBookingDTO:
    asset = await db.get(LabAsset, b.lab_asset_id)
    requester = await db.get(User, b.user_id)
    r_name, _ = display_seller_identity(requester)
    return LabBookingDTO(
        id=b.id,
        lab_asset_id=b.lab_asset_id,
        lab_asset_name=asset.name if asset else "Lab Equipment",
        college_id=b.college_id,
        requester_display_name="Maintenance Block" if b.is_maintenance_block else r_name,
        start_at=b.slot_range.lower,
        end_at=b.slot_range.upper,
        purpose=b.purpose,
        safety_acknowledged=bool(b.safety_acknowledged),
        safety_acknowledged_at=b.safety_acknowledged_at,
        staff_notes=b.staff_notes,
        is_maintenance_block=bool(b.is_maintenance_block),
        status=b.status,
        created_at=b.created_at,
    )


async def list_lab_equipment(
    db: AsyncSession,
    *,
    q: str | None = None,
    category: str | None = None,
    college_id: uuid.UUID | None = None,
    include_inactive: bool = False,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[LabEquipmentDTO], int]:
    stmt = select(LabAsset)
    if not include_inactive:
        stmt = stmt.where(LabAsset.is_active.is_(True))
    if q:
        pat = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                LabAsset.name.ilike(pat),
                LabAsset.manufacturer.ilike(pat),
                LabAsset.model_number.ilike(pat),
                LabAsset.location.ilike(pat),
                LabAsset.asset_type.ilike(pat),
            )
        )
    if category:
        stmt = stmt.where(LabAsset.category.ilike(f"%{category.strip()}%"))
    if college_id is not None:
        stmt = stmt.where(LabAsset.college_id == college_id)

    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (
        await db.execute(
            stmt.order_by(asc(LabAsset.name)).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()
    return [await _to_equipment_dto(db, a) for a in rows], total


async def get_lab_equipment_detail(db: AsyncSession, *, equipment_id: uuid.UUID) -> LabEquipmentDTO:
    asset = await db.get(LabAsset, equipment_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lab equipment not found.")
    return await _to_equipment_dto(db, asset)


async def get_equipment_slots(
    db: AsyncSession,
    *,
    equipment_id: uuid.UUID,
) -> list[dict[str, Any]]:
    asset = await db.get(LabAsset, equipment_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lab equipment not found.")
    now = datetime.now(UTC) - timedelta(hours=2)
    rows = (
        await db.execute(
            select(EquipmentBooking)
            .where(
                EquipmentBooking.lab_asset_id == equipment_id,
                EquipmentBooking.status.in_(("pending", "approved")),
            )
            .order_by(asc(EquipmentBooking.created_at))
        )
    ).scalars().all()
    slots: list[dict[str, Any]] = []
    for b in rows:
        end_utc = _as_utc(b.slot_range.upper)
        if end_utc >= now:
            slots.append(
                {
                    "booking_id": str(b.id),
                    "start_at": _as_utc(b.slot_range.lower).isoformat(),
                    "end_at": end_utc.isoformat(),
                    "status": "maintenance" if b.is_maintenance_block else b.status,
                }
            )
    return slots


async def create_lab_equipment(
    db: AsyncSession,
    *,
    staff: User,
    payload: LabEquipmentCreateRequest,
) -> LabEquipmentDTO:
    if staff.role not in LAB_STAFF_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Lab staff role required.")
    if await db.get(College, payload.college_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="College not found.")
    asset = LabAsset(
        college_id=payload.college_id,
        variant_id=payload.variant_id,
        name=payload.name.strip(),
        category=payload.category.strip(),
        asset_type=payload.asset_type.strip(),
        manufacturer=payload.manufacturer,
        model_number=payload.model_number,
        specifications_json=payload.specifications_json,
        location=payload.location,
        operating_condition=payload.operating_condition,
        maintenance_status=payload.maintenance_status,
        usage_requirements=payload.usage_requirements,
        safety_prerequisites=payload.safety_prerequisites,
        booking_restrictions=payload.booking_restrictions,
        max_weekly_hours_per_student=payload.max_weekly_hours_per_student,
        requires_approval=payload.requires_approval,
        is_active=payload.is_active,
    )
    db.add(asset)
    await db.flush()
    await write_audit_log(
        db,
        actor_user_id=staff.id,
        action="lab.equipment.created",
        resource_type="lab_asset",
        resource_id=str(asset.id),
        metadata={"name": asset.name},
    )
    await db.commit()
    await db.refresh(asset)
    return await _to_equipment_dto(db, asset)


async def update_lab_equipment(
    db: AsyncSession,
    *,
    equipment_id: uuid.UUID,
    staff: User,
    payload: LabEquipmentUpdateRequest,
) -> LabEquipmentDTO:
    if staff.role not in LAB_STAFF_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Lab staff role required.")
    asset = await db.get(LabAsset, equipment_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lab equipment not found.")
    for field in (
        "operating_condition",
        "maintenance_status",
        "location",
        "usage_requirements",
        "safety_prerequisites",
        "booking_restrictions",
        "max_weekly_hours_per_student",
        "requires_approval",
        "is_active",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(asset, field, val)
    await write_audit_log(
        db,
        actor_user_id=staff.id,
        action="lab.equipment.updated",
        resource_type="lab_asset",
        resource_id=str(asset.id),
        metadata={"operating_condition": asset.operating_condition, "is_active": asset.is_active},
    )
    await db.commit()
    await db.refresh(asset)
    return await _to_equipment_dto(db, asset)


async def create_lab_booking(
    db: AsyncSession,
    *,
    equipment_id: uuid.UUID,
    student: User,
    payload: LabBookingCreateRequest,
) -> LabBookingDTO:
    asset = (
        await db.execute(select(LabAsset).where(LabAsset.id == equipment_id).with_for_update())
    ).scalar_one_or_none()
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lab equipment not found.")
    if not asset.is_active or asset.operating_condition == "out_of_service":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Equipment is currently out of service or inactive.",
        )
    if asset.maintenance_status == "in_maintenance":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Equipment is currently undergoing maintenance.",
        )

    # Hard non-bypassable safety prerequisite check
    prereqs = list(asset.safety_prerequisites or [])
    if prereqs and not payload.safety_acknowledged:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                "Mandatory safety prerequisites must be acknowledged before booking: "
                + "; ".join(prereqs)
            ),
        )

    start_utc = _as_utc(payload.start_at)
    end_utc = _as_utc(payload.end_at)
    hours = (end_utc - start_utc).total_seconds() / 3600.0
    if hours <= 0:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Booking end time must be after start time.",
        )
    if hours > float(asset.max_weekly_hours_per_student):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Requested duration ({hours:.1f}h) exceeds per-student weekly limit "
                f"({asset.max_weekly_hours_per_student}h)."
            ),
        )

    week_start = start_utc - timedelta(days=start_utc.weekday())
    week_start = week_start.replace(hour=0, minute=0, second=0, microsecond=0)
    week_end = week_start + timedelta(days=7)
    existing_week = (
        await db.execute(
            select(EquipmentBooking).where(
                EquipmentBooking.user_id == student.id,
                EquipmentBooking.lab_asset_id == asset.id,
                EquipmentBooking.is_maintenance_block.is_(False),
                EquipmentBooking.status.in_(("pending", "approved", "completed")),
            )
        )
    ).scalars().all()
    used_hours = 0.0
    for eb in existing_week:
        b_start = _as_utc(eb.slot_range.lower)
        b_end = _as_utc(eb.slot_range.upper)
        if b_start < week_end and b_end > week_start:
            used_hours += (b_end - b_start).total_seconds() / 3600.0
    if used_hours + hours > float(asset.max_weekly_hours_per_student) + 1e-6:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Weekly booking limit exceeded ({used_hours:.1f}h used + {hours:.1f}h requested "
                f"> {asset.max_weekly_hours_per_student}h limit)."
            ),
        )

    booking = EquipmentBooking(
        user_id=student.id,
        college_id=asset.college_id,
        lab_asset_id=asset.id,
        slot_range=Range(start_utc, end_utc, bounds="[)"),
        purpose=payload.purpose.strip(),
        safety_acknowledged=bool(payload.safety_acknowledged),
        safety_acknowledged_at=datetime.now(UTC) if payload.safety_acknowledged else None,
        is_maintenance_block=False,
        status="pending" if asset.requires_approval else "approved",
    )
    db.add(booking)
    try:
        await db.flush()
        await write_audit_log(
            db,
            actor_user_id=student.id,
            action="lab.booking.created",
            resource_type="equipment_booking",
            resource_id=str(booking.id),
            metadata={"lab_asset_id": str(asset.id), "safety_ack": booking.safety_acknowledged},
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Requested slot overlaps an existing booking or maintenance block.",
        ) from exc
    await db.refresh(booking)
    return await _to_lab_booking_dto(db, booking)


async def create_maintenance_block(
    db: AsyncSession,
    *,
    equipment_id: uuid.UUID,
    staff: User,
    payload: LabMaintenanceBlockRequest,
) -> LabBookingDTO:
    if staff.role not in LAB_STAFF_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Lab staff role required.")
    asset = await db.get(LabAsset, equipment_id)
    if asset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Lab equipment not found.")
    start_utc = _as_utc(payload.start_at)
    end_utc = _as_utc(payload.end_at)
    if end_utc <= start_utc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Maintenance end time must be after start time.",
        )
    block = EquipmentBooking(
        user_id=staff.id,
        college_id=asset.college_id,
        lab_asset_id=asset.id,
        approved_by_user_id=staff.id,
        slot_range=Range(start_utc, end_utc, bounds="[)"),
        purpose=f"MAINTENANCE: {payload.reason.strip()}",
        safety_acknowledged=True,
        safety_acknowledged_at=datetime.now(UTC),
        is_maintenance_block=True,
        status="approved",
    )
    db.add(block)
    try:
        await db.flush()
        await write_audit_log(
            db,
            actor_user_id=staff.id,
            action="lab.maintenance_block.created",
            resource_type="equipment_booking",
            resource_id=str(block.id),
            metadata={"lab_asset_id": str(asset.id), "reason": payload.reason},
        )
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Maintenance block overlaps an existing booking.",
        ) from exc
    await db.refresh(block)
    return await _to_lab_booking_dto(db, block)


async def decide_lab_booking(
    db: AsyncSession,
    *,
    booking_id: uuid.UUID,
    staff: User,
    payload: LabBookingDecisionRequest,
) -> LabBookingDTO:
    if staff.role not in LAB_STAFF_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Lab staff role required.")
    booking = await db.get(EquipmentBooking, booking_id)
    if booking is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")
    mapping = {"approve": "approved", "reject": "rejected", "complete": "completed"}
    nxt = mapping[payload.decision]
    booking.status = nxt
    booking.approved_by_user_id = staff.id
    if payload.staff_notes is not None:
        booking.staff_notes = payload.staff_notes.strip()
    await write_audit_log(
        db,
        actor_user_id=staff.id,
        action=f"lab.booking.{nxt}",
        resource_type="equipment_booking",
        resource_id=str(booking.id),
        metadata={"note": payload.staff_notes or ""},
    )
    await db.commit()
    await db.refresh(booking)
    return await _to_lab_booking_dto(db, booking)


async def cancel_lab_booking(
    db: AsyncSession,
    *,
    booking_id: uuid.UUID,
    user: User,
) -> LabBookingDTO:
    booking = await db.get(EquipmentBooking, booking_id)
    if booking is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Booking not found.")
    if booking.user_id != user.id and user.role not in LAB_STAFF_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not booking owner.")
    if booking.status not in {"pending", "approved"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Cannot cancel booking in status '{booking.status}'.",
        )
    booking.status = "cancelled"
    await write_audit_log(
        db,
        actor_user_id=user.id,
        action="lab.booking.cancelled",
        resource_type="equipment_booking",
        resource_id=str(booking.id),
    )
    await db.commit()
    await db.refresh(booking)
    return await _to_lab_booking_dto(db, booking)


async def list_my_lab_bookings(db: AsyncSession, *, user: User) -> list[LabBookingDTO]:
    rows = (
        await db.execute(
            select(EquipmentBooking)
            .where(EquipmentBooking.user_id == user.id)
            .order_by(desc(EquipmentBooking.created_at))
        )
    ).scalars().all()
    return [await _to_lab_booking_dto(db, b) for b in rows]


async def list_staff_lab_bookings(db: AsyncSession, *, staff: User) -> list[LabBookingDTO]:
    if staff.role not in LAB_STAFF_ROLES:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Lab staff role required.")
    rows = (
        await db.execute(
            select(EquipmentBooking).order_by(desc(EquipmentBooking.created_at)).limit(150)
        )
    ).scalars().all()
    return [await _to_lab_booking_dto(db, b) for b in rows]
