"""S11 Student Ecosystem API routers: /marketplace, /rentals, /labs, /groups."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, File, Query, Request, Response, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import enforce_rate_limit
from app.core.security import (
    get_current_user,
    get_optional_current_user,
    require_roles,
)
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.auth_profiles.models import User
from app.modules.marketplace import groups_service, labs_service, rentals_service, service
from app.modules.marketplace.safety import read_marketplace_image, store_marketplace_image
from app.modules.marketplace.schemas import (
    GroupBuyCreateRequest,
    GroupJoinRequest,
    GroupTransitionRequest,
    InquiryCreateRequest,
    LabBookingCreateRequest,
    LabBookingDecisionRequest,
    LabEquipmentCreateRequest,
    LabEquipmentUpdateRequest,
    LabMaintenanceBlockRequest,
    ListingCreateRequest,
    ListingUpdateRequest,
    ModerationDecisionRequest,
    RentalBookingCreateRequest,
    RentalBookingTransitionRequest,
    RentalCreateRequest,
    RentalUpdateRequest,
    ReportCreateRequest,
)

DESCRIPTOR = ModuleDescriptor(
    code="S11",
    name="Student Marketplace & Ecosystem",
    package="marketplace",
    target_phase=8,
    status="implemented",
    summary="Non-custodial student marketplace, rentals, lab equipment booking, and group purchases.",
)


def _envelope(data: Any, **meta: Any) -> dict[str, Any]:
    return {
        "data": data,
        "meta": {
            "currency": "INR",
            "generated_at": datetime.now(UTC).isoformat(),
            **meta,
        },
    }


# ---------------------------------------------------------------------------
# Module A — /api/v1/marketplace
# ---------------------------------------------------------------------------
router = build_module_router(DESCRIPTOR, prefix="/marketplace")


@router.get("/listings", summary="Search student marketplace listings")
async def search_listings(
    q: str | None = Query(default=None, max_length=160),
    category_id: uuid.UUID | None = None,
    brand: str | None = Query(default=None, max_length=100),
    model_number: str | None = Query(default=None, max_length=100),
    condition_grade: str | None = Query(default=None, pattern="^[ABCDabcd]$"),
    min_price: Decimal | None = Query(default=None, ge=0),
    max_price: Decimal | None = Query(default=None, ge=0),
    coarse_location: str | None = Query(default=None, max_length=120),
    college_id: uuid.UUID | None = None,
    variant_id: uuid.UUID | None = None,
    listing_type: str | None = Query(default=None, max_length=32),
    sort: str = Query(default="newest", pattern="^(newest|price_asc|price_desc)$"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    viewer: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.list_listings(
        db,
        viewer_id=viewer.id if viewer else None,
        q=q,
        category_id=category_id,
        brand=brand,
        model_number=model_number,
        condition_grade=condition_grade,
        min_price=min_price,
        max_price=max_price,
        coarse_location=coarse_location,
        college_id=college_id,
        variant_id=variant_id,
        listing_type=listing_type,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return _envelope(
        [i.model_dump(mode="json") for i in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.post("/listings", status_code=status.HTTP_201_CREATED, summary="Create a student listing")
async def create_listing_endpoint(
    payload: ListingCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await enforce_rate_limit(scope="mkt_create", identifier=str(user.id), limit=20, window_seconds=3600)
    dto = await service.create_listing(db, user=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@router.get("/listings/mine", summary="List authenticated student's own listings")
async def my_listings(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.list_my_listings(db, user=user)
    return _envelope([i.model_dump(mode="json") for i in items], total=len(items))


@router.get("/listings/saved", summary="List authenticated student's saved listings")
async def saved_listings(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.list_saved_listings(db, user=user)
    return _envelope([i.model_dump(mode="json") for i in items], total=len(items))


@router.get("/listings/{listing_id}", summary="Get marketplace listing details")
async def get_listing(
    listing_id: uuid.UUID,
    viewer: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await service.get_listing_detail(db, listing_id=listing_id, viewer=viewer)
    return _envelope(dto.model_dump(mode="json"))


@router.patch("/listings/{listing_id}", summary="Update own marketplace listing")
async def patch_listing(
    listing_id: uuid.UUID,
    payload: ListingUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await service.update_listing(db, listing_id=listing_id, user=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@router.post("/listings/{listing_id}/images", summary="Upload validated listing image (max 5 MiB)")
async def upload_listing_image(
    listing_id: uuid.UUID,
    file: UploadFile = File(...),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await enforce_rate_limit(scope="mkt_upload", identifier=str(user.id), limit=20, window_seconds=3600)
    data = await file.read()
    key = store_marketplace_image(data, file.content_type)
    dto = await service.attach_listing_image_key(db, listing_id=listing_id, user=user, image_key=key)
    return _envelope(dto.model_dump(mode="json"))


@router.get("/media/{image_key}", summary="Fetch a validated marketplace image")
async def fetch_listing_image(image_key: str) -> Response:
    raw, media_type = read_marketplace_image(image_key)
    return Response(
        content=raw,
        media_type=media_type,
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "public, max-age=86400"},
    )


@router.post("/listings/{listing_id}/save", summary="Save a marketplace listing")
async def save_listing(
    listing_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await service.toggle_saved_listing(db, listing_id=listing_id, user=user, save=True)
    return _envelope({"listing_id": str(listing_id), "is_saved": True})


@router.delete("/listings/{listing_id}/save", summary="Unsave a marketplace listing")
async def unsave_listing(
    listing_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await service.toggle_saved_listing(db, listing_id=listing_id, user=user, save=False)
    return _envelope({"listing_id": str(listing_id), "is_saved": False})


@router.post(
    "/listings/{listing_id}/inquiries",
    status_code=status.HTTP_201_CREATED,
    summary="Send a privacy-safe inquiry on a listing",
)
async def send_inquiry(
    listing_id: uuid.UUID,
    payload: InquiryCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await enforce_rate_limit(scope="mkt_inquiry", identifier=str(user.id), limit=30, window_seconds=3600)
    dto = await service.create_inquiry(db, listing_id=listing_id, sender=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@router.get("/inquiries", summary="List own sent and received inquiries")
async def get_inquiries(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.list_my_inquiries(db, user=user)
    return _envelope([i.model_dump(mode="json") for i in items], total=len(items))


@router.post(
    "/listings/{listing_id}/report",
    status_code=status.HTTP_201_CREATED,
    summary="Report a suspicious or prohibited listing",
)
async def report_listing(
    listing_id: uuid.UUID,
    payload: ReportCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await enforce_rate_limit(scope="mkt_report", identifier=str(user.id), limit=20, window_seconds=3600)
    dto = await service.create_report(db, listing_id=listing_id, reporter=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@router.get("/moderation/reports", summary="Admin: list marketplace moderation reports")
async def get_moderation_reports(
    _admin: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.list_moderation_reports(db)
    return _envelope([i.model_dump(mode="json") for i in items], total=len(items))


@router.post("/moderation/listings/{listing_id}/decide", summary="Admin: moderate listing")
async def moderate_listing_endpoint(
    listing_id: uuid.UUID,
    payload: ModerationDecisionRequest,
    admin: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await service.moderate_listing(db, listing_id=listing_id, admin_user=admin, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


# ---------------------------------------------------------------------------
# Module B — /api/v1/rentals
# ---------------------------------------------------------------------------
rentals_router = APIRouter(prefix="/rentals", tags=["S11 Rentals"])


@rentals_router.get("", summary="Search available peer equipment rentals")
async def search_rentals(
    q: str | None = Query(default=None, max_length=160),
    category_id: uuid.UUID | None = None,
    coarse_location: str | None = Query(default=None, max_length=120),
    college_id: uuid.UUID | None = None,
    max_daily_rate: Decimal | None = Query(default=None, ge=0),
    variant_id: uuid.UUID | None = None,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    viewer: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await rentals_service.list_rentals(
        db,
        viewer_id=viewer.id if viewer else None,
        q=q,
        category_id=category_id,
        coarse_location=coarse_location,
        college_id=college_id,
        max_daily_rate=max_daily_rate,
        variant_id=variant_id,
        page=page,
        page_size=page_size,
    )
    return _envelope([i.model_dump(mode="json") for i in items], total=total, page=page, page_size=page_size)


@rentals_router.post("", status_code=status.HTTP_201_CREATED, summary="Create rental listing")
async def create_rental_endpoint(
    payload: RentalCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await enforce_rate_limit(scope="rental_create", identifier=str(user.id), limit=20, window_seconds=3600)
    dto = await rentals_service.create_rental_listing(db, owner=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@rentals_router.get("/bookings/mine", summary="List authenticated student's rental bookings")
async def my_rental_bookings(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await rentals_service.list_my_rental_bookings(db, user=user)
    return _envelope([i.model_dump(mode="json") for i in items], total=len(items))


@rentals_router.get("/manage", summary="Owner view of rental listings & incoming requests")
async def manage_rentals(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    data = await rentals_service.list_owner_rental_management(db, owner=user)
    return _envelope(
        {
            "listings": [x.model_dump(mode="json") for x in data["listings"]],
            "incoming_bookings": [x.model_dump(mode="json") for x in data["incoming_bookings"]],
        }
    )


@rentals_router.post("/bookings/{booking_id}/transition", summary="Transition rental booking status")
async def transition_rental_booking_endpoint(
    booking_id: uuid.UUID,
    payload: RentalBookingTransitionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await rentals_service.transition_rental_booking(
        db, booking_id=booking_id, actor=user, payload=payload
    )
    return _envelope(dto.model_dump(mode="json"))


@rentals_router.get("/{rental_id}", summary="Get rental listing details")
async def get_rental(
    rental_id: uuid.UUID,
    viewer: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await rentals_service.get_rental_detail(
        db, rental_id=rental_id, viewer_id=viewer.id if viewer else None
    )
    return _envelope(dto.model_dump(mode="json"))


@rentals_router.patch("/{rental_id}", summary="Update own rental listing availability or rates")
async def patch_rental(
    rental_id: uuid.UUID,
    payload: RentalUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await rentals_service.update_rental(db, rental_id=rental_id, owner=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@rentals_router.post(
    "/{rental_id}/bookings",
    status_code=status.HTTP_201_CREATED,
    summary="Request rental booking (overlap-safe)",
)
async def request_rental_booking(
    rental_id: uuid.UUID,
    payload: RentalBookingCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await enforce_rate_limit(scope="rental_book", identifier=str(user.id), limit=20, window_seconds=3600)
    dto = await rentals_service.create_rental_booking(db, rental_id=rental_id, renter=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


# ---------------------------------------------------------------------------
# Module C — /api/v1/labs
# ---------------------------------------------------------------------------
labs_router = APIRouter(prefix="/labs", tags=["S11 Laboratory Equipment"])


@labs_router.get("/equipment", summary="Search laboratory equipment directory")
async def list_equipment_endpoint(
    q: str | None = Query(default=None, max_length=160),
    category: str | None = Query(default=None, max_length=80),
    college_id: uuid.UUID | None = None,
    include_inactive: bool = False,
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await labs_service.list_lab_equipment(
        db,
        q=q,
        category=category,
        college_id=college_id,
        include_inactive=include_inactive,
        page=page,
        page_size=page_size,
    )
    return _envelope([i.model_dump(mode="json") for i in items], total=total, page=page, page_size=page_size)


@labs_router.post("/equipment", status_code=status.HTTP_201_CREATED, summary="Staff: create lab equipment")
async def create_equipment_endpoint(
    payload: LabEquipmentCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await labs_service.create_lab_equipment(db, staff=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@labs_router.get("/equipment/{equipment_id}", summary="Get lab equipment details")
async def get_equipment_endpoint(
    equipment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await labs_service.get_lab_equipment_detail(db, equipment_id=equipment_id)
    return _envelope(dto.model_dump(mode="json"))


@labs_router.patch("/equipment/{equipment_id}", summary="Staff: update lab equipment")
async def patch_equipment_endpoint(
    equipment_id: uuid.UUID,
    payload: LabEquipmentUpdateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await labs_service.update_lab_equipment(db, equipment_id=equipment_id, staff=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@labs_router.get("/equipment/{equipment_id}/slots", summary="List occupied/maintenance slots for equipment")
async def get_equipment_slots_endpoint(
    equipment_id: uuid.UUID,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    slots = await labs_service.get_equipment_slots(db, equipment_id=equipment_id)
    return _envelope(slots, total=len(slots))


@labs_router.post(
    "/equipment/{equipment_id}/bookings",
    status_code=status.HTTP_201_CREATED,
    summary="Book lab equipment (safety gate + overlap prevention)",
)
async def create_lab_booking_endpoint(
    equipment_id: uuid.UUID,
    payload: LabBookingCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await enforce_rate_limit(scope="lab_book", identifier=str(user.id), limit=20, window_seconds=3600)
    dto = await labs_service.create_lab_booking(
        db, equipment_id=equipment_id, student=user, payload=payload
    )
    return _envelope(dto.model_dump(mode="json"))


@labs_router.post(
    "/equipment/{equipment_id}/maintenance-blocks",
    status_code=status.HTTP_201_CREATED,
    summary="Staff: block maintenance window",
)
async def create_maintenance_block_endpoint(
    equipment_id: uuid.UUID,
    payload: LabMaintenanceBlockRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await labs_service.create_maintenance_block(
        db, equipment_id=equipment_id, staff=user, payload=payload
    )
    return _envelope(dto.model_dump(mode="json"))


@labs_router.get("/bookings/mine", summary="Student's own lab booking history")
async def my_lab_bookings_endpoint(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await labs_service.list_my_lab_bookings(db, user=user)
    return _envelope([i.model_dump(mode="json") for i in items], total=len(items))


@labs_router.get("/manage/bookings", summary="Staff: view all lab equipment bookings")
async def staff_lab_bookings_endpoint(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await labs_service.list_staff_lab_bookings(db, staff=user)
    return _envelope([i.model_dump(mode="json") for i in items], total=len(items))


@labs_router.post("/bookings/{booking_id}/decide", summary="Staff: approve/reject/complete lab booking")
async def decide_lab_booking_endpoint(
    booking_id: uuid.UUID,
    payload: LabBookingDecisionRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await labs_service.decide_lab_booking(db, booking_id=booking_id, staff=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@labs_router.post("/bookings/{booking_id}/cancel", summary="Cancel own lab booking")
async def cancel_lab_booking_endpoint(
    booking_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await labs_service.cancel_lab_booking(db, booking_id=booking_id, user=user)
    return _envelope(dto.model_dump(mode="json"))


# ---------------------------------------------------------------------------
# Module D — /api/v1/groups
# ---------------------------------------------------------------------------
groups_router = APIRouter(prefix="/groups", tags=["S11 Group Purchases"])


@groups_router.get("", summary="Discover student purchasing groups")
async def list_groups_endpoint(
    q: str | None = Query(default=None, max_length=160),
    status_filter: str | None = Query(default=None, alias="status", max_length=32),
    college_id: uuid.UUID | None = None,
    variant_id: uuid.UUID | None = None,
    invite_code: str | None = Query(default=None, max_length=32),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    viewer: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await groups_service.list_group_buys(
        db,
        viewer_id=viewer.id if viewer else None,
        q=q,
        status_filter=status_filter,
        college_id=college_id,
        variant_id=variant_id,
        invite_code=invite_code,
        page=page,
        page_size=page_size,
    )
    return _envelope([i.model_dump(mode="json") for i in items], total=total, page=page, page_size=page_size)


@groups_router.post("", status_code=status.HTTP_201_CREATED, summary="Create a student purchasing group")
async def create_group_endpoint(
    payload: GroupBuyCreateRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await enforce_rate_limit(scope="group_create", identifier=str(user.id), limit=20, window_seconds=3600)
    dto = await groups_service.create_group_buy(db, creator=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@groups_router.get("/mine", summary="List groups created or joined by authenticated student")
async def my_groups_endpoint(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await groups_service.list_my_groups(db, user=user)
    return _envelope([i.model_dump(mode="json") for i in items], total=len(items))


@groups_router.get("/{group_id}", summary="Get group purchase details")
async def get_group_endpoint(
    group_id: uuid.UUID,
    viewer: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await groups_service.get_group_buy_detail(
        db, group_id=group_id, viewer_id=viewer.id if viewer else None
    )
    return _envelope(dto.model_dump(mode="json"))


@groups_router.post("/{group_id}/join", summary="Join/pledge to a purchasing group")
async def join_group_endpoint(
    group_id: uuid.UUID,
    payload: GroupJoinRequest,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await enforce_rate_limit(scope="group_join", identifier=str(user.id), limit=30, window_seconds=3600)
    dto = await groups_service.join_group_buy(db, group_id=group_id, user=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))


@groups_router.post("/{group_id}/withdraw", summary="Withdraw pledge from a purchasing group")
async def withdraw_group_endpoint(
    group_id: uuid.UUID,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    dto = await groups_service.withdraw_from_group_buy(db, group_id=group_id, user=user)
    return _envelope(dto.model_dump(mode="json"))


@groups_router.post("/{group_id}/transition", summary="Creator/admin: update group status or record quote")
async def transition_group_endpoint(
    group_id: uuid.UUID,
    payload: GroupTransitionRequest,
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    _ = request
    dto = await groups_service.transition_group_buy(db, group_id=group_id, actor=user, payload=payload)
    return _envelope(dto.model_dump(mode="json"))
