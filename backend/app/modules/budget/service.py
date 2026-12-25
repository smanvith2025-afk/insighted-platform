"""S10 domain service: EMI estimates, semester budget CRUD, and shopping planner (Phase 4C-D)."""

from __future__ import annotations

import uuid
from decimal import Decimal, InvalidOperation, Overflow

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.rate_limit import enforce_rate_limit
from app.core.security import hash_ip
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.budget import emi as emi_service
from app.modules.budget import planner as planner_service
from app.modules.budget import repository as repo
from app.modules.budget.models import Budget
from app.modules.budget.schemas import (
    EmiCalculationResponseDTO,
    EmiMonthRowDTO,
    SemesterBudgetDTO,
    SemesterBudgetUpsertRequest,
    ShoppingPlanResponseDTO,
)
from app.modules.discovery.identity import sanitize_text
from app.modules.pricing.fx import MAX_INR_AMOUNT, ensure_finite_decimal, quantize_inr

_MAX_ALLOCATION_KEYS = 30
_MAX_ALLOCATION_KEY_LEN = 64


def calculate_emi_estimate(
    *,
    item_price_inr: Decimal,
    down_payment_inr: Decimal,
    annual_rate_pct: Decimal,
    tenure_months: int,
    processing_fee_inr: Decimal,
    fee_gst_pct: Decimal,
) -> EmiCalculationResponseDTO:
    """Compute a stateless Decimal EMI estimate; maps validation errors to HTTP 422."""
    try:
        res = emi_service.calculate_emi(
            item_price_inr=item_price_inr,
            down_payment_inr=down_payment_inr,
            annual_rate_pct=annual_rate_pct,
            tenure_months=tenure_months,
            processing_fee_inr=processing_fee_inr,
            fee_gst_pct=fee_gst_pct,
        )
    except emi_service.EmiValidationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    return EmiCalculationResponseDTO(
        emi_mode=res.emi_mode,
        item_price_inr=res.item_price_inr,
        down_payment_inr=res.down_payment_inr,
        financed_principal_inr=res.financed_principal_inr,
        annual_rate_pct=res.annual_rate_pct,
        tenure_months=res.tenure_months,
        monthly_emi_inr=res.monthly_emi_inr,
        total_interest_inr=res.total_interest_inr,
        processing_fee_inr=res.processing_fee_inr,
        fee_gst_pct=res.fee_gst_pct,
        fee_gst_inr=res.fee_gst_inr,
        total_fees_with_gst_inr=res.total_fees_with_gst_inr,
        total_payable_inr=res.total_payable_inr,
        effective_cost_vs_cash_inr=res.effective_cost_vs_cash_inr,
        effective_annualized_cost_pct=res.effective_annualized_cost_pct,
        schedule_preview=[
            EmiMonthRowDTO(
                month=row.month,
                opening_balance_inr=row.opening_balance_inr,
                payment_inr=row.payment_inr,
                principal_inr=row.principal_inr,
                interest_inr=row.interest_inr,
                closing_balance_inr=row.closing_balance_inr,
            )
            for row in res.schedule_preview
        ],
        disclaimer=res.disclaimer,
    )


def _budget_to_dto(row: Budget) -> SemesterBudgetDTO:
    allocations: dict[str, Decimal] = {}
    raw_alloc = row.category_allocations or {}
    for key, val in raw_alloc.items():
        allocations[str(key)] = quantize_inr(Decimal(str(val)))
    return SemesterBudgetDTO(
        id=row.id,
        semester_number=int(row.semester_number),
        total_cap_inr=quantize_inr(row.total_cap_inr),
        currency=str(row.currency).strip(),
        category_allocations=allocations,
    )


async def list_semester_budgets(
    db: AsyncSession,
    *,
    current_user: User,
) -> list[SemesterBudgetDTO]:
    await enforce_rate_limit(
        scope="budget_read",
        identifier=str(current_user.id),
        limit=60,
        window_seconds=60,
    )
    rows = await repo.list_budgets_for_user(db, current_user.id)
    return [_budget_to_dto(r) for r in rows]


async def get_semester_budget(
    db: AsyncSession,
    *,
    current_user: User,
    semester_number: int,
) -> SemesterBudgetDTO:
    await enforce_rate_limit(
        scope="budget_read",
        identifier=str(current_user.id),
        limit=60,
        window_seconds=60,
    )
    row = await repo.get_budget_for_user_semester(db, current_user.id, semester_number)
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Semester {semester_number} budget not found.",
        )
    return _budget_to_dto(row)


async def upsert_semester_budget(
    db: AsyncSession,
    *,
    current_user: User,
    semester_number: int,
    payload: SemesterBudgetUpsertRequest,
    client_ip: str | None = None,
) -> SemesterBudgetDTO:
    await enforce_rate_limit(
        scope="budget_write",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    if not await repo.semester_exists(db, semester_number):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Semester {semester_number} not found.",
        )

    try:
        total_cap_q = quantize_inr(
            ensure_finite_decimal(
                payload.total_cap_inr, "total_cap_inr", allow_zero=True, max_value=MAX_INR_AMOUNT
            )
        )
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid total_cap_inr: {exc}",
        ) from exc

    if len(payload.category_allocations) > _MAX_ALLOCATION_KEYS:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"category_allocations cannot exceed {_MAX_ALLOCATION_KEYS} categories.",
        )

    normalized_alloc: dict[str, str] = {}
    alloc_sum = Decimal("0.00")
    for raw_key, raw_val in payload.category_allocations.items():
        clean_key = sanitize_text(raw_key, max_len=_MAX_ALLOCATION_KEY_LEN).lower()
        if not clean_key:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="category_allocations keys must contain valid text.",
            )
        if clean_key in normalized_alloc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Duplicate category allocation key '{clean_key}'.",
            )
        try:
            val_q = quantize_inr(
                ensure_finite_decimal(
                    raw_val,
                    f"category_allocations[{clean_key}]",
                    allow_zero=True,
                    max_value=MAX_INR_AMOUNT,
                )
            )
        except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
            ) from exc
        try:
            alloc_sum = alloc_sum + val_q
        except (InvalidOperation, Overflow) as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid sum of category_allocations: {exc}",
            ) from exc
        normalized_alloc[clean_key] = str(val_q)

    if alloc_sum > total_cap_q:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=(
                f"Sum of category_allocations ({alloc_sum}) exceeds total_cap_inr ({total_cap_q})."
            ),
        )

    row = await repo.upsert_budget_for_user_semester(
        db,
        user_id=current_user.id,
        semester_number=semester_number,
        total_cap_inr=total_cap_q,
        category_allocations_json=normalized_alloc,
    )
    db.add(
        AuditLog(
            actor_user_id=current_user.id,
            action="budget.semester_upserted",
            resource_type="budget",
            resource_id=str(row.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "semester_number": semester_number,
                "total_cap_inr": str(total_cap_q),
                "allocation_count": len(normalized_alloc),
            },
        )
    )
    await db.commit()
    await db.refresh(row)
    return _budget_to_dto(row)


async def delete_semester_budget(
    db: AsyncSession,
    *,
    current_user: User,
    semester_number: int,
    client_ip: str | None = None,
) -> None:
    await enforce_rate_limit(
        scope="budget_write",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    deleted = await repo.delete_budget_for_user_semester(db, current_user.id, semester_number)
    if deleted is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Semester {semester_number} budget not found.",
        )
    db.add(
        AuditLog(
            actor_user_id=current_user.id,
            action="budget.semester_deleted",
            resource_type="budget",
            resource_id=str(deleted.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={"semester_number": semester_number},
        )
    )
    await db.commit()


async def get_shopping_plan(
    db: AsyncSession,
    *,
    current_user: User,
    semester_number: int | None = None,
    budget_cap_inr: Decimal | None = None,
    mandatory_only: bool = False,
    include_stale: bool = False,
) -> ShoppingPlanResponseDTO:
    await enforce_rate_limit(
        scope="budget_read",
        identifier=str(current_user.id),
        limit=60,
        window_seconds=60,
    )

    cap_override: Decimal | None = None
    if budget_cap_inr is not None:
        try:
            cap_override = quantize_inr(
                ensure_finite_decimal(
                    budget_cap_inr, "budget_cap_inr", allow_zero=True, max_value=MAX_INR_AMOUNT
                )
            )
        except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid budget_cap_inr: {exc}",
            ) from exc

    eff_semester = semester_number
    if eff_semester is None:
        profile = await repo.get_student_profile_for_user(db, current_user.id)
        if profile is None or profile.current_semester is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Active semester not set. Complete onboarding or pass semester_number.",
            )
        eff_semester = int(profile.current_semester)

    if not await repo.semester_exists(db, eff_semester):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Semester {eff_semester} not found.",
        )

    eff_cap: Decimal | None = cap_override
    if eff_cap is None:
        saved = await repo.get_budget_for_user_semester(db, current_user.id, eff_semester)
        if saved is not None:
            eff_cap = quantize_inr(saved.total_cap_inr)

    checklist_rows = await repo.list_semester_checklist_items_for_user(
        db,
        user_id=current_user.id,
        semester_number=eff_semester,
        mandatory_only=mandatory_only,
    )

    product_ids: set[uuid.UUID] = {
        row[1].product_id
        for row in checklist_rows
        if row[0].status not in planner_service.OWNED_EXCLUDED_STATUSES
        and row[1].product_id is not None
        and row.product_is_active is True
        and row.product_deleted_at is None
    }
    offers_by_product = await repo.list_active_new_offers_for_products(db, product_ids)

    return planner_service.build_semester_shopping_plan(
        semester_number=eff_semester,
        budget_cap_inr=eff_cap,
        checklist_rows=checklist_rows,
        offers_by_product=offers_by_product,
        include_stale=include_stale,
    )
