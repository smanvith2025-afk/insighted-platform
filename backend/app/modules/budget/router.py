"""S10 API routes: EMI Calculator, Semester Budgets & Shopping Planner (Phase 4C-D)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import APIRouter, Depends, Path, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.rate_limit import rate_limit_ip
from app.core.security import (
    extract_client_ip,
    get_current_user,
    get_optional_current_user,
)
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.auth_profiles.models import User
from app.modules.budget import service, watchlist
from app.modules.budget.schemas import (
    SemesterBudgetUpsertRequest,
    WatchlistCreateRequest,
    WatchlistSortLiteral,
    WatchlistUpdateRequest,
)

DESCRIPTOR = ModuleDescriptor(
    code="S10",
    name="Budget Planning & Kit Builder",
    package="budget",
    target_phase=4,
    status="checkpoint_4c_e",
    summary=(
        "Deterministic Decimal EMI calculator, owner-scoped semester budgets CRUD, "
        "4-bucket budget-aware semester shopping planner, and student watchlists."
    ),
)

router = build_module_router(DESCRIPTOR, prefix="/budget")


def _envelope(data: Any, request: Request, extra_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "request_id": getattr(request.state, "request_id", None),
        "currency": "INR",
        "generated_at": datetime.now(UTC).isoformat(),
    }
    if extra_meta:
        meta.update(extra_meta)
    return {"data": data, "meta": meta}


@router.get(
    "/emi-calculate",
    summary="Stateless Decimal EMI calculator with final-installment reconciliation and disclaimer",
    dependencies=[Depends(rate_limit_ip("emi_calculate", 60, 60))],
)
async def calculate_emi(
    request: Request,
    item_price_inr: Decimal = Query(...),
    down_payment_inr: Decimal = Query(default=Decimal("0.00")),
    annual_rate_pct: Decimal = Query(default=Decimal("0.00")),
    tenure_months: int = Query(..., ge=1, le=60),
    processing_fee_inr: Decimal = Query(default=Decimal("0.00")),
    fee_gst_pct: Decimal = Query(default=Decimal("18.00")),
    _optional_user: User | None = Depends(get_optional_current_user),
) -> dict[str, Any]:
    estimate = service.calculate_emi_estimate(
        item_price_inr=item_price_inr,
        down_payment_inr=down_payment_inr,
        annual_rate_pct=annual_rate_pct,
        tenure_months=tenure_months,
        processing_fee_inr=processing_fee_inr,
        fee_gst_pct=fee_gst_pct,
    )
    return _envelope(estimate.model_dump(mode="json"), request)


@router.get(
    "/semesters",
    summary="List all semester budgets owned by the authenticated student",
)
async def list_semester_budgets(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.list_semester_budgets(db, current_user=current_user)
    return _envelope([i.model_dump(mode="json") for i in items], request)


@router.get(
    "/semester/{semester_number}",
    summary="Get the authenticated student's budget for one semester (1..10)",
)
async def get_semester_budget(
    request: Request,
    semester_number: int = Path(..., ge=1, le=10),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    budget = await service.get_semester_budget(
        db,
        current_user=current_user,
        semester_number=semester_number,
    )
    return _envelope(budget.model_dump(mode="json"), request)


@router.put(
    "/semester/{semester_number}",
    summary="Create or update the authenticated student's budget for one semester (1..10)",
    dependencies=[Depends(rate_limit_ip("budget_write_ip", 60, 60, fail_closed_on_outage=True))],
)
async def upsert_semester_budget(
    payload: SemesterBudgetUpsertRequest,
    request: Request,
    semester_number: int = Path(..., ge=1, le=10),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    budget = await service.upsert_semester_budget(
        db,
        current_user=current_user,
        semester_number=semester_number,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(budget.model_dump(mode="json"), request)


@router.delete(
    "/semester/{semester_number}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete the authenticated student's budget for one semester (1..10)",
    dependencies=[Depends(rate_limit_ip("budget_write_ip", 60, 60, fail_closed_on_outage=True))],
)
async def delete_semester_budget(
    request: Request,
    semester_number: int = Path(..., ge=1, le=10),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    await service.delete_semester_budget(
        db,
        current_user=current_user,
        semester_number=semester_number,
        client_ip=extract_client_ip(request),
    )


@router.get(
    "/shopping-plan",
    summary="Build a 4-bucket budget-aware shopping plan from the student's semester checklist",
)
async def get_shopping_plan(
    request: Request,
    semester_number: int | None = Query(default=None, ge=1, le=10),
    budget_cap_inr: Decimal | None = Query(default=None),
    mandatory_only: bool = Query(default=False),
    include_stale: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    plan = await service.get_shopping_plan(
        db,
        current_user=current_user,
        semester_number=semester_number,
        budget_cap_inr=budget_cap_inr,
        mandatory_only=mandatory_only,
        include_stale=include_stale,
    )
    return _envelope(plan.model_dump(mode="json"), request)


watchlist_router = APIRouter(
    prefix="/watchlist",
    tags=["S10: watchlist"],
)


def _page_meta(page: int, page_size: int, total: int) -> dict[str, int]:
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": max(1, math.ceil(total / page_size)) if total > 0 else 1,
    }


@watchlist_router.get(
    "",
    summary="List the authenticated student's watched variants enriched with active new offers",
)
async def list_watchlist(
    request: Request,
    under_target_only: bool = Query(default=False),
    sort: WatchlistSortLiteral = Query(default="created_at_desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await watchlist.list_watchlist(
        db,
        current_user=current_user,
        under_target_only=under_target_only,
        sort=sort,
        page=page,
        page_size=page_size,
    )
    return _envelope(
        [i.model_dump(mode="json") for i in items],
        request,
        _page_meta(page, page_size, total),
    )


@watchlist_router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Add an exact active product variant to the student's watchlist (cap 100)",
    dependencies=[Depends(rate_limit_ip("watchlist_write_ip", 60, 60, fail_closed_on_outage=True))],
)
async def add_watchlist_item(
    payload: WatchlistCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    item = await watchlist.add_watchlist_item(
        db,
        current_user=current_user,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(item.model_dump(mode="json"), request)


@watchlist_router.patch(
    "/{variant_id}",
    summary="Update target budget or notes on a watched variant (owner-only, 404 on foreign ID)",
    dependencies=[Depends(rate_limit_ip("watchlist_write_ip", 60, 60, fail_closed_on_outage=True))],
)
async def update_watchlist_item(
    payload: WatchlistUpdateRequest,
    request: Request,
    variant_id: uuid.UUID = Path(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    item = await watchlist.update_watchlist_item(
        db,
        current_user=current_user,
        variant_id=variant_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(item.model_dump(mode="json"), request)


@watchlist_router.delete(
    "/{variant_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Remove a watched variant from the student's watchlist (owner-only, 404 on foreign ID)",
    dependencies=[Depends(rate_limit_ip("watchlist_write_ip", 60, 60, fail_closed_on_outage=True))],
)
async def remove_watchlist_item(
    request: Request,
    variant_id: uuid.UUID = Path(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> None:
    await watchlist.remove_watchlist_item(
        db,
        current_user=current_user,
        variant_id=variant_id,
        client_ip=extract_client_ip(request),
    )
