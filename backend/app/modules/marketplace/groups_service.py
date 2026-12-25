"""S11 Module D — Non-custodial Student Group Purchases service."""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.academic.models import College
from app.modules.auth_profiles.models import User
from app.modules.marketplace.models import GroupBuy, GroupBuyPledge
from app.modules.marketplace.safety import (
    NON_CUSTODIAL_GROUP_NOTICE,
    resolve_variant_retail_context,
    write_audit_log,
)
from app.modules.marketplace.schemas import (
    GroupBuyCreateRequest,
    GroupBuyDTO,
    GroupJoinRequest,
    GroupTransitionRequest,
)


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


async def _to_group_dto(
    db: AsyncSession,
    gb: GroupBuy,
    *,
    viewer_id: uuid.UUID | None,
) -> GroupBuyDTO:
    college = await db.get(College, gb.college_id)
    retail_ctx = await resolve_variant_retail_context(db, gb.variant_id)

    pledges = (
        await db.execute(
            select(GroupBuyPledge).where(
                GroupBuyPledge.group_buy_id == gb.id,
                GroupBuyPledge.status == "active",
            )
        )
    ).scalars().all()
    participant_count = len(pledges)
    total_qty = sum(int(p.quantity) for p in pledges)
    progress_pct = round(min(100.0, (total_qty / max(1, gb.moq)) * 100.0), 1)
    my_pledge = next((p for p in pledges if viewer_id is not None and p.user_id == viewer_id), None)

    return GroupBuyDTO(
        id=gb.id,
        title=gb.title,
        description=gb.description,
        college_id=gb.college_id,
        college_name=college.name if college else None,
        variant_id=gb.variant_id,
        product_slug=retail_ctx["product_slug"],
        product_title=retail_ctx["product_title"],
        model_number=retail_ctx["model_number"],
        retail_price_inr=retail_ctx["retail_price_inr"],
        retail_price_state=retail_ctx["retail_price_state"],
        bom_items=list(gb.bom_items_json or []),
        moq=int(gb.moq),
        max_participants=int(gb.max_participants),
        participant_count=participant_count,
        total_pledged_quantity=total_qty,
        progress_pct=progress_pct,
        estimated_unit_price_inr=gb.estimated_unit_price_inr,
        confirmed_quote_price_inr=gb.confirmed_quote_price_inr,
        price_confirmed=bool(gb.price_confirmed),
        quote_seller_name=gb.quote_seller_name,
        quote_provenance_note=gb.quote_provenance_note,
        max_contribution_inr=gb.max_contribution_inr,
        invite_code=gb.invite_code,
        deadline_at=gb.deadline_at,
        status=gb.status,
        is_creator=viewer_id == gb.creator_user_id if viewer_id is not None else False,
        is_member=my_pledge is not None,
        my_pledge_quantity=int(my_pledge.quantity) if my_pledge is not None else None,
        custodial_notice=NON_CUSTODIAL_GROUP_NOTICE,
    )


async def create_group_buy(
    db: AsyncSession,
    *,
    creator: User,
    payload: GroupBuyCreateRequest,
) -> GroupBuyDTO:
    if payload.variant_id is None and not payload.bom_items:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Provide either a target product variant_id or at least one BOM item.",
        )
    if payload.max_participants < payload.moq:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="max_participants must be greater than or equal to target MOQ.",
        )
    deadline_utc = _as_utc(payload.deadline_at)
    if deadline_utc <= datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Participation deadline must be in the future.",
        )
    if await db.get(College, payload.college_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="College not found.")

    retail_ctx = await resolve_variant_retail_context(db, payload.variant_id)
    if payload.variant_id is not None and retail_ctx["product_title"] is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Target variant not found.")

    est_price = payload.estimated_unit_price_inr
    if est_price is None and retail_ctx["retail_price_inr"] is not None:
        est_price = retail_ctx["retail_price_inr"]
    tier_price = (est_price if est_price is not None else Decimal("0.00")).quantize(Decimal("0.01"))

    bom_serialized: list[dict[str, Any]] = [
        {
            "variant_id": str(it.variant_id) if it.variant_id is not None else None,
            "title": it.title.strip(),
            "model_number": it.model_number,
            "quantity": it.quantity,
            "unit_price_inr": str(it.unit_price_inr) if it.unit_price_inr is not None else None,
            "slot_role": it.slot_role,
            "auto_added_accessory": it.auto_added_accessory,
        }
        for it in payload.bom_items
    ]

    invite_code = f"GRP-{secrets.token_hex(4).upper()}"
    gb = GroupBuy(
        variant_id=payload.variant_id,
        college_id=payload.college_id,
        creator_user_id=creator.id,
        title=payload.title.strip(),
        description=payload.description.strip() if payload.description else None,
        bom_items_json=bom_serialized,
        moq=payload.moq,
        max_participants=payload.max_participants,
        tier_price_inr=tier_price,
        estimated_unit_price_inr=est_price.quantize(Decimal("0.01")) if est_price is not None else None,
        max_contribution_inr=(
            payload.max_contribution_inr.quantize(Decimal("0.01"))
            if payload.max_contribution_inr is not None
            else None
        ),
        invite_code=invite_code,
        price_confirmed=False,  # NEVER claim confirmed quote until an actual seller quote is logged
        deadline_at=deadline_utc,
        status="recruiting",
    )
    db.add(gb)
    await db.flush()

    if payload.auto_join_creator:
        db.add(
            GroupBuyPledge(
                group_buy_id=gb.id,
                user_id=creator.id,
                quantity=payload.creator_quantity,
                max_budget_inr=payload.max_contribution_inr,
                status="active",
            )
        )
        if payload.creator_quantity >= payload.moq:
            gb.status = "target_reached"

    await write_audit_log(
        db,
        actor_user_id=creator.id,
        action="group_buy.created",
        resource_type="group_buy",
        resource_id=str(gb.id),
        metadata={"moq": gb.moq, "bom_count": len(bom_serialized)},
    )
    await db.commit()
    await db.refresh(gb)
    return await _to_group_dto(db, gb, viewer_id=creator.id)


async def list_group_buys(
    db: AsyncSession,
    *,
    viewer_id: uuid.UUID | None = None,
    q: str | None = None,
    status_filter: str | None = None,
    college_id: uuid.UUID | None = None,
    variant_id: uuid.UUID | None = None,
    invite_code: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[GroupBuyDTO], int]:
    stmt = select(GroupBuy)
    if q:
        pat = f"%{q.strip()}%"
        stmt = stmt.where(or_(GroupBuy.title.ilike(pat), GroupBuy.description.ilike(pat)))
    if status_filter:
        stmt = stmt.where(GroupBuy.status == status_filter)
    if college_id is not None:
        stmt = stmt.where(GroupBuy.college_id == college_id)
    if variant_id is not None:
        stmt = stmt.where(GroupBuy.variant_id == variant_id)
    if invite_code:
        stmt = stmt.where(GroupBuy.invite_code == invite_code.strip().upper())

    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    rows = (
        await db.execute(
            stmt.order_by(desc(GroupBuy.updated_at)).offset((page - 1) * page_size).limit(page_size)
        )
    ).scalars().all()
    return [await _to_group_dto(db, gb, viewer_id=viewer_id) for gb in rows], total


async def get_group_buy_detail(
    db: AsyncSession,
    *,
    group_id: uuid.UUID,
    viewer_id: uuid.UUID | None = None,
) -> GroupBuyDTO:
    gb = await db.get(GroupBuy, group_id)
    if gb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group purchase not found.")
    return await _to_group_dto(db, gb, viewer_id=viewer_id)


async def join_group_buy(
    db: AsyncSession,
    *,
    group_id: uuid.UUID,
    user: User,
    payload: GroupJoinRequest,
) -> GroupBuyDTO:
    gb = (
        await db.execute(select(GroupBuy).where(GroupBuy.id == group_id).with_for_update())
    ).scalar_one_or_none()
    if gb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group purchase not found.")
    if gb.status not in {"recruiting", "open", "target_reached"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Group purchase is not accepting participants (status: {gb.status}).",
        )
    if _as_utc(gb.deadline_at) <= datetime.now(UTC):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Participation deadline for this group purchase has passed.",
        )

    existing_pledges = (
        await db.execute(select(GroupBuyPledge).where(GroupBuyPledge.group_buy_id == group_id))
    ).scalars().all()
    active_pledges = [p for p in existing_pledges if p.status == "active"]
    user_pledge = next((p for p in existing_pledges if p.user_id == user.id), None)

    if user_pledge is not None and user_pledge.status == "active":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="You have already joined this group purchase.",
        )
    if len(active_pledges) >= int(gb.max_participants):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Group purchase has reached its maximum participant limit.",
        )

    if user_pledge is not None:
        user_pledge.status = "active"
        user_pledge.quantity = payload.quantity
        user_pledge.max_budget_inr = payload.max_budget_inr
    else:
        db.add(
            GroupBuyPledge(
                group_buy_id=gb.id,
                user_id=user.id,
                quantity=payload.quantity,
                max_budget_inr=payload.max_budget_inr,
                status="active",
            )
        )

    new_total_qty = sum(int(p.quantity) for p in active_pledges) + payload.quantity
    if gb.status in {"recruiting", "open"} and new_total_qty >= int(gb.moq):
        gb.status = "target_reached"

    await write_audit_log(
        db,
        actor_user_id=user.id,
        action="group_buy.joined",
        resource_type="group_buy",
        resource_id=str(gb.id),
        metadata={"quantity": payload.quantity, "total_qty": new_total_qty},
    )
    await db.commit()
    await db.refresh(gb)
    return await _to_group_dto(db, gb, viewer_id=user.id)


async def withdraw_from_group_buy(
    db: AsyncSession,
    *,
    group_id: uuid.UUID,
    user: User,
) -> GroupBuyDTO:
    gb = (
        await db.execute(select(GroupBuy).where(GroupBuy.id == group_id).with_for_update())
    ).scalar_one_or_none()
    if gb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group purchase not found.")
    if gb.status in {"completed", "cancelled"}:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Cannot withdraw from a completed or cancelled group.",
        )
    pledge = (
        await db.execute(
            select(GroupBuyPledge).where(
                GroupBuyPledge.group_buy_id == group_id,
                GroupBuyPledge.user_id == user.id,
                GroupBuyPledge.status == "active",
            )
        )
    ).scalar_one_or_none()
    if pledge is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active pledge found.")
    pledge.status = "withdrawn"
    await write_audit_log(
        db,
        actor_user_id=user.id,
        action="group_buy.withdrawn",
        resource_type="group_buy",
        resource_id=str(gb.id),
    )
    await db.commit()
    await db.refresh(gb)
    return await _to_group_dto(db, gb, viewer_id=user.id)


async def transition_group_buy(
    db: AsyncSession,
    *,
    group_id: uuid.UUID,
    actor: User,
    payload: GroupTransitionRequest,
) -> GroupBuyDTO:
    gb = (
        await db.execute(select(GroupBuy).where(GroupBuy.id == group_id).with_for_update())
    ).scalar_one_or_none()
    if gb is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Group purchase not found.")
    if actor.id != gb.creator_user_id and actor.role not in {"college_admin", "platform_admin"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the group creator or an admin can update group status.",
        )

    nxt = payload.target_status
    if nxt == "quote_received":
        if (
            payload.confirmed_quote_price_inr is None
            or not (payload.quote_seller_name or "").strip()
            or not (payload.quote_provenance_note or "").strip()
        ):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    "Recording a confirmed quote requires confirmed_quote_price_inr, "
                    "quote_seller_name, and quote_provenance_note."
                ),
            )
        gb.confirmed_quote_price_inr = payload.confirmed_quote_price_inr.quantize(Decimal("0.01"))
        gb.tier_price_inr = gb.confirmed_quote_price_inr
        gb.quote_seller_name = payload.quote_seller_name.strip() if payload.quote_seller_name else None
        gb.quote_provenance_note = (
            payload.quote_provenance_note.strip() if payload.quote_provenance_note else None
        )
        gb.price_confirmed = True

    gb.status = nxt
    await write_audit_log(
        db,
        actor_user_id=actor.id,
        action=f"group_buy.{nxt}",
        resource_type="group_buy",
        resource_id=str(gb.id),
        metadata={"price_confirmed": gb.price_confirmed},
    )
    await db.commit()
    await db.refresh(gb)
    return await _to_group_dto(db, gb, viewer_id=actor.id)


async def list_my_groups(db: AsyncSession, *, user: User) -> list[GroupBuyDTO]:
    member_ids = (
        await db.execute(
            select(GroupBuyPledge.group_buy_id).where(
                GroupBuyPledge.user_id == user.id,
                GroupBuyPledge.status == "active",
            )
        )
    ).scalars().all()
    rows = (
        await db.execute(
            select(GroupBuy)
            .where(or_(GroupBuy.creator_user_id == user.id, GroupBuy.id.in_(member_ids)))
            .order_by(desc(GroupBuy.updated_at))
        )
    ).scalars().all()
    return [await _to_group_dto(db, gb, viewer_id=user.id) for gb in rows]
