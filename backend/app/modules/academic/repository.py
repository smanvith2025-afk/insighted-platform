"""S2 Academic Intelligence persistence repository (safe parameterized queries & pg_trgm)."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.academic.models import (
    AcademicResource,
    AcademicYear,
    Branch,
    College,
    CollegeBranch,
    Course,
    DegreeProgramme,
    Semester,
    StudentChecklistItem,
    Subject,
)


def _escape_like(term: str) -> str:
    """Escape SQL LIKE/ILIKE metacharacters so user input is matched literally."""
    return term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


# --- Basic Lookups ---


async def get_college_by_id(db: AsyncSession, college_id: uuid.UUID) -> College | None:
    res = await db.execute(select(College).where(College.id == college_id))
    return res.scalar_one_or_none()


async def get_branch_by_id(db: AsyncSession, branch_id: uuid.UUID) -> Branch | None:
    res = await db.execute(select(Branch).where(Branch.id == branch_id))
    return res.scalar_one_or_none()


async def get_branch_by_code(db: AsyncSession, code: str) -> Branch | None:
    res = await db.execute(select(Branch).where(func.upper(Branch.code) == code.strip().upper()))
    return res.scalar_one_or_none()


async def get_degree_by_id(db: AsyncSession, degree_id: uuid.UUID) -> DegreeProgramme | None:
    res = await db.execute(select(DegreeProgramme).where(DegreeProgramme.id == degree_id))
    return res.scalar_one_or_none()


async def get_degree_by_code(db: AsyncSession, code: str) -> DegreeProgramme | None:
    res = await db.execute(
        select(DegreeProgramme).where(func.upper(DegreeProgramme.code) == code.strip().upper())
    )
    return res.scalar_one_or_none()


async def get_academic_year_by_id(db: AsyncSession, year_id: uuid.UUID) -> AcademicYear | None:
    res = await db.execute(select(AcademicYear).where(AcademicYear.id == year_id))
    return res.scalar_one_or_none()


async def get_academic_year_by_label(db: AsyncSession, label: str) -> AcademicYear | None:
    res = await db.execute(select(AcademicYear).where(AcademicYear.label == label.strip()))
    return res.scalar_one_or_none()


async def get_subject_by_id(db: AsyncSession, subject_id: uuid.UUID) -> Subject | None:
    res = await db.execute(select(Subject).where(Subject.id == subject_id))
    return res.scalar_one_or_none()


async def get_subject_by_code_and_title(
    db: AsyncSession, code: str, title: str
) -> Subject | None:
    res = await db.execute(
        select(Subject).where(
            func.upper(Subject.code) == code.strip().upper(),
            func.lower(Subject.title) == title.strip().lower(),
        )
    )
    return res.scalar_one_or_none()


async def get_course_by_id(db: AsyncSession, course_id: uuid.UUID) -> Course | None:
    res = await db.execute(select(Course).where(Course.id == course_id))
    return res.scalar_one_or_none()


async def get_resource_by_id(db: AsyncSession, resource_id: uuid.UUID) -> AcademicResource | None:
    res = await db.execute(select(AcademicResource).where(AcademicResource.id == resource_id))
    return res.scalar_one_or_none()


async def college_branch_exists(
    db: AsyncSession, college_id: uuid.UUID, branch_id: uuid.UUID
) -> bool:
    res = await db.execute(
        select(CollegeBranch).where(
            CollegeBranch.college_id == college_id,
            CollegeBranch.branch_id == branch_id,
        )
    )
    return res.scalar_one_or_none() is not None


# --- Public Catalogue Listings ---


async def list_colleges(
    db: AsyncSession,
    *,
    q: str | None = None,
    city: str | None = None,
    state: str | None = None,
    college_type: str | None = None,
    include_demo: bool = True,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[tuple[College, int]], int]:
    filters: list[Any] = []
    if q and q.strip():
        pattern = f"%{_escape_like(q.strip())}%"
        filters.append(
            or_(
                College.name.ilike(pattern, escape="\\"),
                College.city.ilike(pattern, escape="\\"),
                College.university_system.ilike(pattern, escape="\\"),
            )
        )
    if city and city.strip():
        filters.append(College.city.ilike(f"%{_escape_like(city.strip())}%", escape="\\"))
    if state and state.strip():
        filters.append(College.state.ilike(f"%{_escape_like(state.strip())}%", escape="\\"))
    if college_type:
        filters.append(College.college_type == college_type)
    if not include_demo:
        filters.append(College.is_demo_seed.is_(False))

    count_stmt = select(func.count(College.id))
    branch_count_sq = (
        select(CollegeBranch.college_id, func.count(CollegeBranch.branch_id).label("cnt"))
        .group_by(CollegeBranch.college_id)
        .subquery()
    )
    stmt = select(College, func.coalesce(branch_count_sq.c.cnt, 0)).outerjoin(
        branch_count_sq, College.id == branch_count_sq.c.college_id
    )
    if filters:
        count_stmt = count_stmt.where(and_(*filters))
        stmt = stmt.where(and_(*filters))

    total = int((await db.execute(count_stmt)).scalar_one())
    rows = await db.execute(
        stmt.order_by(College.name.asc()).offset((page - 1) * page_size).limit(page_size)
    )
    return [(row[0], int(row[1])) for row in rows.all()], total


async def get_college_branches(db: AsyncSession, college_id: uuid.UUID) -> list[Branch]:
    res = await db.execute(
        select(Branch)
        .join(CollegeBranch, CollegeBranch.branch_id == Branch.id)
        .where(CollegeBranch.college_id == college_id)
        .order_by(Branch.code.asc())
    )
    return list(res.scalars().all())


async def get_college_degrees(db: AsyncSession, college_id: uuid.UUID) -> list[DegreeProgramme]:
    res = await db.execute(
        select(DegreeProgramme)
        .join(Course, Course.degree_programme_id == DegreeProgramme.id)
        .where(Course.college_id == college_id)
        .distinct()
        .order_by(DegreeProgramme.code.asc())
    )
    return list(res.scalars().all())


async def get_college_curriculum_versions(db: AsyncSession, college_id: uuid.UUID) -> list[str]:
    res = await db.execute(
        select(Course.curriculum_version)
        .where(Course.college_id == college_id)
        .distinct()
        .order_by(Course.curriculum_version.asc())
    )
    return [str(r[0]) for r in res.all()]


async def list_branches(
    db: AsyncSession,
    *,
    college_id: uuid.UUID | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 50,
) -> tuple[list[Branch], int]:
    stmt = select(Branch)
    count_stmt = select(func.count(Branch.id))
    filters: list[Any] = []

    if college_id is not None:
        stmt = stmt.join(CollegeBranch, CollegeBranch.branch_id == Branch.id)
        count_stmt = count_stmt.join(CollegeBranch, CollegeBranch.branch_id == Branch.id)
        filters.append(CollegeBranch.college_id == college_id)
    if q and q.strip():
        pattern = f"%{_escape_like(q.strip())}%"
        filters.append(
            or_(
                Branch.code.ilike(pattern, escape="\\"),
                Branch.name.ilike(pattern, escape="\\"),
                Branch.department_name.ilike(pattern, escape="\\"),
            )
        )

    if filters:
        stmt = stmt.where(and_(*filters))
        count_stmt = count_stmt.where(and_(*filters))

    total = int((await db.execute(count_stmt)).scalar_one())
    rows = await db.execute(
        stmt.order_by(Branch.code.asc()).offset((page - 1) * page_size).limit(page_size)
    )
    return list(rows.scalars().all()), total


async def list_degrees(
    db: AsyncSession, *, is_active: bool | None = None
) -> list[DegreeProgramme]:
    stmt = select(DegreeProgramme)
    if is_active is not None:
        stmt = stmt.where(DegreeProgramme.is_active.is_(is_active))
    rows = await db.execute(stmt.order_by(DegreeProgramme.code.asc()))
    return list(rows.scalars().all())


async def list_academic_years(
    db: AsyncSession, *, is_current: bool | None = None
) -> list[AcademicYear]:
    stmt = select(AcademicYear)
    if is_current is not None:
        stmt = stmt.where(AcademicYear.is_current.is_(is_current))
    rows = await db.execute(stmt.order_by(AcademicYear.start_year.desc()))
    return list(rows.scalars().all())


async def list_semesters(db: AsyncSession) -> list[Semester]:
    rows = await db.execute(select(Semester).order_by(Semester.number.asc()))
    return list(rows.scalars().all())


async def list_subjects(
    db: AsyncSession,
    *,
    q: str | None = None,
    category: str | None = None,
    college_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
    semester_number: int | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Subject], int]:
    filters: list[Any] = []
    stmt = select(Subject)
    count_stmt = select(func.count(func.distinct(Subject.id)))

    needs_course_join = any(v is not None for v in (college_id, branch_id, semester_number))
    if needs_course_join:
        stmt = stmt.join(Course, Course.subject_id == Subject.id).distinct()
        count_stmt = count_stmt.join(Course, Course.subject_id == Subject.id)
        if college_id is not None:
            filters.append(Course.college_id == college_id)
        if branch_id is not None:
            filters.append(Course.branch_id == branch_id)
        if semester_number is not None:
            filters.append(Course.semester_number == semester_number)

    if category:
        filters.append(Subject.category == category)
    if q and q.strip():
        cleaned = q.strip()
        pattern = f"%{_escape_like(cleaned)}%"
        # Combines safe escaped ILIKE + PostgreSQL pg_trgm similarity()
        filters.append(
            or_(
                Subject.title.ilike(pattern, escape="\\"),
                Subject.code.ilike(pattern, escape="\\"),
                func.similarity(Subject.title, cleaned) >= 0.2,
            )
        )

    if filters:
        stmt = stmt.where(and_(*filters))
        count_stmt = count_stmt.where(and_(*filters))

    total = int((await db.execute(count_stmt)).scalar_one())
    rows = await db.execute(
        stmt.order_by(Subject.code.asc(), Subject.title.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(rows.scalars().all()), total


async def list_courses(
    db: AsyncSession,
    *,
    college_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
    degree_programme_id: uuid.UUID | None = None,
    academic_year_id: uuid.UUID | None = None,
    semester_number: int | None = None,
    curriculum_version: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Any], int]:
    filters: list[Any] = []
    if college_id is not None:
        filters.append(Course.college_id == college_id)
    if branch_id is not None:
        filters.append(Course.branch_id == branch_id)
    if degree_programme_id is not None:
        filters.append(Course.degree_programme_id == degree_programme_id)
    if academic_year_id is not None:
        filters.append(Course.academic_year_id == academic_year_id)
    if semester_number is not None:
        filters.append(Course.semester_number == semester_number)
    if curriculum_version:
        filters.append(Course.curriculum_version == curriculum_version)

    res_count_sq = (
        select(
            AcademicResource.course_id,
            func.count(AcademicResource.id).label("res_cnt"),
        )
        .group_by(AcademicResource.course_id)
        .subquery()
    )
    count_stmt = select(func.count(Course.id))
    stmt = (
        select(
            Course,
            College.name.label("college_name"),
            Branch.code.label("branch_code"),
            Branch.name.label("branch_name"),
            Subject.code.label("subject_code"),
            Subject.title.label("subject_title"),
            Subject.category.label("subject_category"),
            DegreeProgramme.code.label("degree_code"),
            AcademicYear.label.label("year_label"),
            func.coalesce(res_count_sq.c.res_cnt, 0).label("resource_count"),
        )
        .join(College, Course.college_id == College.id)
        .join(Branch, Course.branch_id == Branch.id)
        .join(Subject, Course.subject_id == Subject.id)
        .outerjoin(DegreeProgramme, Course.degree_programme_id == DegreeProgramme.id)
        .outerjoin(AcademicYear, Course.academic_year_id == AcademicYear.id)
        .outerjoin(res_count_sq, Course.id == res_count_sq.c.course_id)
    )
    if filters:
        count_stmt = count_stmt.where(and_(*filters))
        stmt = stmt.where(and_(*filters))

    total = int((await db.execute(count_stmt)).scalar_one())
    rows = await db.execute(
        stmt.order_by(Course.semester_number.asc(), Subject.code.asc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(rows.all()), total


async def list_resources(
    db: AsyncSession,
    *,
    q: str | None = None,
    course_id: uuid.UUID | None = None,
    resource_category: str | None = None,
    requirement_level: str | None = None,
    college_id: uuid.UUID | None = None,
    branch_id: uuid.UUID | None = None,
    semester_number: int | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Any], int]:
    filters: list[Any] = []
    if course_id is not None:
        filters.append(AcademicResource.course_id == course_id)
    if resource_category:
        filters.append(AcademicResource.resource_category == resource_category)
    if requirement_level:
        filters.append(AcademicResource.requirement_level == requirement_level)
    if college_id is not None:
        filters.append(Course.college_id == college_id)
    if branch_id is not None:
        filters.append(Course.branch_id == branch_id)
    if semester_number is not None:
        filters.append(Course.semester_number == semester_number)
    if q and q.strip():
        cleaned = q.strip()
        pattern = f"%{_escape_like(cleaned)}%"
        filters.append(
            or_(
                AcademicResource.title.ilike(pattern, escape="\\"),
                AcademicResource.description.ilike(pattern, escape="\\"),
                AcademicResource.academic_rationale.ilike(pattern, escape="\\"),
                Subject.title.ilike(pattern, escape="\\"),
                func.similarity(AcademicResource.title, cleaned) >= 0.2,
            )
        )

    stmt = (
        select(
            AcademicResource,
            Subject.code.label("subject_code"),
            Subject.title.label("subject_title"),
            Course.college_id.label("college_id"),
            College.name.label("college_name"),
            Course.branch_id.label("branch_id"),
            Branch.code.label("branch_code"),
            Course.semester_number.label("semester_number"),
        )
        .join(Course, AcademicResource.course_id == Course.id)
        .join(Subject, Course.subject_id == Subject.id)
        .join(College, Course.college_id == College.id)
        .join(Branch, Course.branch_id == Branch.id)
    )
    count_stmt = (
        select(func.count(AcademicResource.id))
        .join(Course, AcademicResource.course_id == Course.id)
        .join(Subject, Course.subject_id == Subject.id)
    )
    if filters:
        stmt = stmt.where(and_(*filters))
        count_stmt = count_stmt.where(and_(*filters))

    total = int((await db.execute(count_stmt)).scalar_one())
    rows = await db.execute(
        stmt.order_by(
            Course.semester_number.asc(),
            AcademicResource.requirement_level.asc(),
            AcademicResource.title.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(rows.all()), total


# --- Checklist Repository (Strictly Scoped to user_id) ---


async def list_checklist_rows_for_user(db: AsyncSession, user_id: uuid.UUID) -> list[Any]:
    rows = await db.execute(
        select(
            StudentChecklistItem,
            AcademicResource,
            Course.id.label("course_id"),
            Course.semester_number.label("semester_number"),
            Subject.code.label("subject_code"),
            Subject.title.label("subject_title"),
        )
        .join(AcademicResource, StudentChecklistItem.academic_resource_id == AcademicResource.id)
        .join(Course, AcademicResource.course_id == Course.id)
        .join(Subject, Course.subject_id == Subject.id)
        .where(StudentChecklistItem.user_id == user_id)
        .order_by(
            Course.semester_number.asc(),
            Subject.code.asc(),
            AcademicResource.requirement_level.asc(),
            AcademicResource.title.asc(),
        )
    )
    return list(rows.all())


async def get_checklist_item_for_user(
    db: AsyncSession, item_id: uuid.UUID, user_id: uuid.UUID
) -> StudentChecklistItem | None:
    res = await db.execute(
        select(StudentChecklistItem).where(
            StudentChecklistItem.id == item_id,
            StudentChecklistItem.user_id == user_id,
        )
    )
    return res.scalar_one_or_none()


async def get_existing_checklist_resource_ids(
    db: AsyncSession, user_id: uuid.UUID
) -> set[uuid.UUID]:
    res = await db.execute(
        select(StudentChecklistItem.academic_resource_id).where(
            StudentChecklistItem.user_id == user_id
        )
    )
    return {row[0] for row in res.all()}


async def delete_college_branch_link(
    db: AsyncSession, college_id: uuid.UUID, branch_id: uuid.UUID
) -> bool:
    res = await db.execute(
        delete(CollegeBranch).where(
            CollegeBranch.college_id == college_id,
            CollegeBranch.branch_id == branch_id,
        )
    )
    return bool(getattr(res, "rowcount", 0))
