"""S10 persistence repository boundary for semester budgets and planner reads (Phase 4C-D)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any

from sqlalchemy import and_, delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_uuid7
from app.modules.academic.models import (
    AcademicResource,
    Course,
    Semester,
    StudentChecklistItem,
    Subject,
)
from app.modules.auth_profiles.models import StudentProfile
from app.modules.budget.models import Budget
from app.modules.discovery.models import Product, ProductVariant
from app.modules.pricing.models import Offer, ProviderConfig, Seller
from app.modules.specifications.models import SourceProvenance

OfferJoinRow = tuple[Offer, ProductVariant, Seller, SourceProvenance, ProviderConfig | None]


async def semester_exists(db: AsyncSession, semester_number: int) -> bool:
    row = (
        await db.execute(select(Semester.number).where(Semester.number == semester_number))
    ).scalar_one_or_none()
    return row is not None


async def get_budget_for_user_semester(
    db: AsyncSession,
    user_id: uuid.UUID,
    semester_number: int,
) -> Budget | None:
    stmt = select(Budget).where(
        Budget.user_id == user_id,
        Budget.semester_number == semester_number,
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def list_budgets_for_user(db: AsyncSession, user_id: uuid.UUID) -> list[Budget]:
    stmt = select(Budget).where(Budget.user_id == user_id).order_by(Budget.semester_number.asc())
    return list((await db.execute(stmt)).scalars().all())


async def upsert_budget_for_user_semester(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    semester_number: int,
    total_cap_inr: Decimal,
    category_allocations_json: dict[str, str],
) -> Budget:
    """Atomically insert or update a student's semester budget (race-safe)."""
    stmt = (
        pg_insert(Budget)
        .values(
            id=new_uuid7(),
            user_id=user_id,
            semester_number=semester_number,
            total_cap_inr=total_cap_inr,
            currency="INR",
            category_allocations=category_allocations_json,
        )
        .on_conflict_do_update(
            index_elements=["user_id", "semester_number"],
            set_={
                "total_cap_inr": total_cap_inr,
                "category_allocations": category_allocations_json,
            },
        )
        .returning(Budget.id)
    )
    budget_id = (await db.execute(stmt)).scalar_one()
    return (await db.execute(select(Budget).where(Budget.id == budget_id))).scalar_one()


async def delete_budget_for_user_semester(
    db: AsyncSession,
    user_id: uuid.UUID,
    semester_number: int,
) -> Budget | None:
    stmt = (
        delete(Budget)
        .where(Budget.user_id == user_id, Budget.semester_number == semester_number)
        .returning(Budget)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def get_student_profile_for_user(
    db: AsyncSession,
    user_id: uuid.UUID,
) -> StudentProfile | None:
    return (
        await db.execute(select(StudentProfile).where(StudentProfile.user_id == user_id))
    ).scalar_one_or_none()


async def list_semester_checklist_items_for_user(
    db: AsyncSession,
    *,
    user_id: uuid.UUID,
    semester_number: int,
    mandatory_only: bool = False,
) -> list[Any]:
    """Fetch one student's checklist items for a single semester joined with resource/product info."""
    filters: list[Any] = [
        StudentChecklistItem.user_id == user_id,
        Course.semester_number == semester_number,
    ]
    if mandatory_only:
        filters.append(AcademicResource.requirement_level == "mandatory")

    stmt = (
        select(
            StudentChecklistItem,
            AcademicResource,
            Course.id.label("course_id"),
            Subject.code.label("subject_code"),
            Subject.title.label("subject_title"),
            Product.is_active.label("product_is_active"),
            Product.deleted_at.label("product_deleted_at"),
        )
        .join(AcademicResource, StudentChecklistItem.academic_resource_id == AcademicResource.id)
        .join(Course, AcademicResource.course_id == Course.id)
        .join(Subject, Course.subject_id == Subject.id)
        .outerjoin(Product, AcademicResource.product_id == Product.id)
        .where(and_(*filters))
        .order_by(
            Subject.code.asc(),
            AcademicResource.requirement_level.asc(),
            AcademicResource.title.asc(),
            StudentChecklistItem.id.asc(),
        )
    )
    return list((await db.execute(stmt)).all())


async def list_active_new_offers_for_products(
    db: AsyncSession,
    product_ids: set[uuid.UUID],
) -> dict[uuid.UUID, list[OfferJoinRow]]:
    """Fetch eligible active `new` non-anomalous offers across canonical variants of given products."""
    grouped: dict[uuid.UUID, list[OfferJoinRow]] = defaultdict(list)
    if not product_ids:
        return grouped

    stmt = (
        select(Offer, ProductVariant, Seller, SourceProvenance, ProviderConfig)
        .join(ProductVariant, Offer.variant_id == ProductVariant.id)
        .join(Product, ProductVariant.product_id == Product.id)
        .join(Seller, Offer.seller_id == Seller.id)
        .join(SourceProvenance, Offer.provenance_id == SourceProvenance.id)
        .outerjoin(ProviderConfig, Offer.provider_config_id == ProviderConfig.id)
        .where(
            ProductVariant.product_id.in_(product_ids),
            Product.is_active.is_(True),
            Product.deleted_at.is_(None),
            Offer.item_condition == "new",
            Offer.is_active.is_(True),
            Offer.anomaly_flagged.is_(False),
            Offer.availability.in_(("in_stock", "limited_stock")),
        )
    )
    for offer, variant, seller, prov, pcfg in (await db.execute(stmt)).all():
        grouped[variant.product_id].append((offer, variant, seller, prov, pcfg))
    return grouped
