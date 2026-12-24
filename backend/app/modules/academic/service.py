"""S2 Academic Intelligence domain service (public catalogue, checklists, admin CRUD, transactional import)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_uuid7
from app.core.security import hash_ip
from app.modules.academic import events, repository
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
from app.modules.academic.schemas import (
    AcademicResourceCreateRequest,
    AcademicResourceResponse,
    AcademicResourceUpdateRequest,
    AcademicYearCreateRequest,
    AcademicYearResponse,
    AcademicYearUpdateRequest,
    BranchCreateRequest,
    BranchResponse,
    BranchUpdateRequest,
    ChecklistCounts,
    ChecklistCourseGroup,
    ChecklistItemResponse,
    ChecklistResponse,
    ChecklistSyncResult,
    CollegeCreateRequest,
    CollegeDetailResponse,
    CollegeSummaryResponse,
    CollegeUpdateRequest,
    CourseCreateRequest,
    CourseResponse,
    CourseUpdateRequest,
    CurriculumImportRequest,
    CurriculumImportSummary,
    DegreeProgrammeCreateRequest,
    DegreeProgrammeResponse,
    DegreeProgrammeUpdateRequest,
    RequirementsGroupResponse,
    SemesterResponse,
    SubjectCreateRequest,
    SubjectResponse,
    SubjectUpdateRequest,
)
from app.modules.analytics_explainability.service import record_audit_event
from app.modules.auth_profiles.models import StudentProfile, User

_READY_STATUSES = frozenset({"owned", "purchased", "rented", "skipped"})


# --- Cross-module read-only validators (consumed by S1) ---


async def verify_college_exists(db: AsyncSession, college_id: uuid.UUID) -> College:
    college = await repository.get_college_by_id(db, college_id)
    if college is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected college was not found.",
        )
    return college


async def verify_branch_exists(db: AsyncSession, branch_id: uuid.UUID) -> Branch:
    branch = await repository.get_branch_by_id(db, branch_id)
    if branch is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected branch was not found.",
        )
    return branch


async def verify_degree_programme_exists(
    db: AsyncSession, degree_id: uuid.UUID
) -> DegreeProgramme:
    degree = await repository.get_degree_by_id(db, degree_id)
    if degree is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected degree programme was not found.",
        )
    return degree


async def verify_academic_year_exists(db: AsyncSession, year_id: uuid.UUID) -> AcademicYear:
    year = await repository.get_academic_year_by_id(db, year_id)
    if year is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Selected academic year was not found.",
        )
    return year


async def verify_college_branch_link(
    db: AsyncSession, college_id: uuid.UUID, branch_id: uuid.UUID
) -> bool:
    return await repository.college_branch_exists(db, college_id, branch_id)


# --- Admin College Scope Helpers ---


async def _get_user_profile(db: AsyncSession, user_id: uuid.UUID) -> StudentProfile | None:
    res = await db.execute(select(StudentProfile).where(StudentProfile.user_id == user_id))
    return res.scalar_one_or_none()


async def _resolve_admin_college_scope(db: AsyncSession, admin_user: User) -> uuid.UUID | None:
    if admin_user.role == "platform_admin":
        return None
    profile = await _get_user_profile(db, admin_user.id)
    if profile is None or profile.college_id is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="College admin account is not assigned to a college scope.",
        )
    return profile.college_id


def _assert_college_scope(scoped_college_id: uuid.UUID | None, target_college_id: uuid.UUID) -> None:
    if scoped_college_id is not None and target_college_id != scoped_college_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="College admins may only modify academic records for their assigned college.",
        )


# --- Response Mappers ---


def _to_college_summary(college: College, branch_count: int = 0) -> CollegeSummaryResponse:
    return CollegeSummaryResponse(
        id=college.id,
        name=college.name,
        email_domain=college.email_domain,
        university_system=college.university_system,
        curriculum_version=college.curriculum_version,
        city=college.city,
        state=college.state,
        college_type=college.college_type,
        is_verified=college.is_verified,
        is_demo_seed=college.is_demo_seed,
        branch_count=branch_count,
        created_at=college.created_at,
    )


def _to_branch_resp(branch: Branch) -> BranchResponse:
    return BranchResponse(
        id=branch.id,
        code=branch.code,
        name=branch.name,
        department_name=branch.department_name,
        description=branch.description,
    )


def _to_degree_resp(deg: DegreeProgramme) -> DegreeProgrammeResponse:
    return DegreeProgrammeResponse(
        id=deg.id,
        code=deg.code,
        name=deg.name,
        duration_years=deg.duration_years,
        total_semesters=deg.total_semesters,
        description=deg.description,
        is_active=deg.is_active,
    )


def _to_year_resp(yr: AcademicYear) -> AcademicYearResponse:
    return AcademicYearResponse(
        id=yr.id,
        label=yr.label,
        start_year=yr.start_year,
        end_year=yr.end_year,
        is_current=yr.is_current,
    )


def _to_subject_resp(subj: Subject) -> SubjectResponse:
    return SubjectResponse(
        id=subj.id,
        code=subj.code,
        title=subj.title,
        category=subj.category,
        credits=subj.credits,
        description=subj.description,
        is_demo_seed=subj.is_demo_seed,
    )


def _to_course_resp(row: Any) -> CourseResponse:
    course: Course = row[0]
    return CourseResponse(
        id=course.id,
        college_id=course.college_id,
        college_name=str(row.college_name),
        branch_id=course.branch_id,
        branch_code=str(row.branch_code),
        branch_name=str(row.branch_name),
        semester_number=course.semester_number,
        subject_id=course.subject_id,
        subject_code=str(row.subject_code),
        subject_title=str(row.subject_title),
        subject_category=str(row.subject_category),
        degree_programme_id=course.degree_programme_id,
        degree_programme_code=str(row.degree_code) if row.degree_code else None,
        academic_year_id=course.academic_year_id,
        academic_year_label=str(row.year_label) if row.year_label else None,
        credits=course.credits,
        curriculum_version=course.curriculum_version,
        is_demo_seed=course.is_demo_seed,
        resource_count=int(row.resource_count),
    )


def _to_resource_resp(row: Any) -> AcademicResourceResponse:
    res: AcademicResource = row[0]
    return AcademicResourceResponse(
        id=res.id,
        course_id=res.course_id,
        subject_code=str(row.subject_code),
        subject_title=str(row.subject_title),
        college_id=row.college_id,
        college_name=str(row.college_name),
        branch_id=row.branch_id,
        branch_code=str(row.branch_code),
        semester_number=int(row.semester_number),
        product_id=res.product_id,
        category_id=res.category_id,
        title=res.title,
        description=res.description,
        resource_category=res.resource_category,
        requirement_level=res.requirement_level,
        academic_rationale=res.academic_rationale,
        metadata_json=dict(res.metadata_json or {}),
        is_demo_seed=res.is_demo_seed,
    )


def _to_resource_bare(res: AcademicResource) -> AcademicResourceResponse:
    return AcademicResourceResponse(
        id=res.id,
        course_id=res.course_id,
        product_id=res.product_id,
        category_id=res.category_id,
        title=res.title,
        description=res.description,
        resource_category=res.resource_category,
        requirement_level=res.requirement_level,
        academic_rationale=res.academic_rationale,
        metadata_json=dict(res.metadata_json or {}),
        is_demo_seed=res.is_demo_seed,
    )


# --- Public Catalogue Services ---


async def browse_colleges(
    db: AsyncSession,
    *,
    q: str | None,
    city: str | None,
    state: str | None,
    college_type: str | None,
    include_demo: bool,
    page: int,
    page_size: int,
) -> tuple[list[CollegeSummaryResponse], int]:
    rows, total = await repository.list_colleges(
        db,
        q=q,
        city=city,
        state=state,
        college_type=college_type,
        include_demo=include_demo,
        page=page,
        page_size=page_size,
    )
    return [_to_college_summary(col, cnt) for col, cnt in rows], total


async def get_college_detail(db: AsyncSession, college_id: uuid.UUID) -> CollegeDetailResponse:
    college = await verify_college_exists(db, college_id)
    branches = await repository.get_college_branches(db, college_id)
    degrees = await repository.get_college_degrees(db, college_id)
    versions = await repository.get_college_curriculum_versions(db, college_id)
    return CollegeDetailResponse(
        **_to_college_summary(college, len(branches)).model_dump(),
        branches=[_to_branch_resp(b) for b in branches],
        degree_programmes=[_to_degree_resp(d) for d in degrees],
        curriculum_versions=versions,
    )


async def browse_branches(
    db: AsyncSession,
    *,
    college_id: uuid.UUID | None,
    q: str | None,
    page: int,
    page_size: int,
) -> tuple[list[BranchResponse], int]:
    rows, total = await repository.list_branches(
        db, college_id=college_id, q=q, page=page, page_size=page_size
    )
    return [_to_branch_resp(b) for b in rows], total


async def browse_degrees(
    db: AsyncSession, *, is_active: bool | None
) -> list[DegreeProgrammeResponse]:
    return [_to_degree_resp(d) for d in await repository.list_degrees(db, is_active=is_active)]


async def browse_academic_years(
    db: AsyncSession, *, is_current: bool | None
) -> list[AcademicYearResponse]:
    return [_to_year_resp(y) for y in await repository.list_academic_years(db, is_current=is_current)]


async def browse_semesters(db: AsyncSession) -> list[SemesterResponse]:
    rows: list[Semester] = await repository.list_semesters(db)
    return [SemesterResponse(number=s.number, label=s.label) for s in rows]


async def browse_subjects(
    db: AsyncSession,
    *,
    q: str | None,
    category: str | None,
    college_id: uuid.UUID | None,
    branch_id: uuid.UUID | None,
    semester_number: int | None,
    page: int,
    page_size: int,
) -> tuple[list[SubjectResponse], int]:
    rows, total = await repository.list_subjects(
        db,
        q=q,
        category=category,
        college_id=college_id,
        branch_id=branch_id,
        semester_number=semester_number,
        page=page,
        page_size=page_size,
    )
    return [_to_subject_resp(s) for s in rows], total


async def browse_courses(
    db: AsyncSession,
    *,
    college_id: uuid.UUID | None,
    branch_id: uuid.UUID | None,
    degree_programme_id: uuid.UUID | None,
    academic_year_id: uuid.UUID | None,
    semester_number: int | None,
    curriculum_version: str | None,
    page: int,
    page_size: int,
) -> tuple[list[CourseResponse], int]:
    rows, total = await repository.list_courses(
        db,
        college_id=college_id,
        branch_id=branch_id,
        degree_programme_id=degree_programme_id,
        academic_year_id=academic_year_id,
        semester_number=semester_number,
        curriculum_version=curriculum_version,
        page=page,
        page_size=page_size,
    )
    return [_to_course_resp(r) for r in rows], total


async def browse_resources(
    db: AsyncSession,
    *,
    q: str | None,
    course_id: uuid.UUID | None,
    resource_category: str | None,
    requirement_level: str | None,
    college_id: uuid.UUID | None,
    branch_id: uuid.UUID | None,
    semester_number: int | None,
    page: int,
    page_size: int,
) -> tuple[list[AcademicResourceResponse], int]:
    rows, total = await repository.list_resources(
        db,
        q=q,
        course_id=course_id,
        resource_category=resource_category,
        requirement_level=requirement_level,
        college_id=college_id,
        branch_id=branch_id,
        semester_number=semester_number,
        page=page,
        page_size=page_size,
    )
    return [_to_resource_resp(r) for r in rows], total


async def get_course_resources(
    db: AsyncSession,
    *,
    course_id: uuid.UUID,
    requirement_level: str | None,
    resource_category: str | None,
) -> list[AcademicResourceResponse]:
    course = await repository.get_course_by_id(db, course_id)
    if course is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Course not found.",
        )
    rows, _ = await repository.list_resources(
        db,
        course_id=course_id,
        requirement_level=requirement_level,
        resource_category=resource_category,
        page=1,
        page_size=100,
    )
    return [_to_resource_resp(r) for r in rows]


async def get_semester_requirements(
    db: AsyncSession,
    *,
    college_id: uuid.UUID | None,
    branch_id: uuid.UUID | None,
    semester_number: int | None,
    current_user: User | None,
) -> RequirementsGroupResponse:
    if current_user is not None and (
        college_id is None or branch_id is None or semester_number is None
    ):
        profile = await _get_user_profile(db, current_user.id)
        if profile is not None:
            college_id = college_id or profile.college_id
            branch_id = branch_id or profile.branch_id
            semester_number = semester_number or profile.current_semester

    if college_id is None and branch_id is None and semester_number is None:
        return RequirementsGroupResponse(
            college_id=None,
            branch_id=None,
            semester_number=None,
            has_demo_items=False,
            mandatory=[],
            recommended=[],
            optional=[],
            total_resources=0,
        )

    rows, _ = await repository.list_resources(
        db,
        college_id=college_id,
        branch_id=branch_id,
        semester_number=semester_number,
        page=1,
        page_size=200,
    )
    items = [_to_resource_resp(r) for r in rows]
    mandatory = [i for i in items if i.requirement_level == "mandatory"]
    recommended = [i for i in items if i.requirement_level == "recommended"]
    optional = [i for i in items if i.requirement_level == "optional"]
    return RequirementsGroupResponse(
        college_id=college_id,
        branch_id=branch_id,
        semester_number=semester_number,
        has_demo_items=any(i.is_demo_seed for i in items),
        mandatory=mandatory,
        recommended=recommended,
        optional=optional,
        total_resources=len(items),
    )


# --- Personalized Checklist Services ---


async def get_user_checklist(db: AsyncSession, user: User) -> ChecklistResponse:
    rows = await repository.list_checklist_rows_for_user(db, user.id)
    grouped: dict[uuid.UUID, ChecklistCourseGroup] = {}
    status_counts: dict[str, int] = defaultdict(int)
    mandatory_total = 0
    mandatory_ready = 0
    has_demo = False

    for row in rows:
        item: StudentChecklistItem = row[0]
        res: AcademicResource = row[1]
        c_id: uuid.UUID = row.course_id
        sem_no = int(row.semester_number)
        s_code = str(row.subject_code)
        s_title = str(row.subject_title)

        status_counts[item.status] += 1
        if res.requirement_level == "mandatory":
            mandatory_total += 1
            if item.status in _READY_STATUSES:
                mandatory_ready += 1
        if res.is_demo_seed:
            has_demo = True

        dto = ChecklistItemResponse(
            id=item.id,
            academic_resource_id=res.id,
            status=item.status,
            updated_at=item.updated_at,
            course_id=c_id,
            subject_code=s_code,
            subject_title=s_title,
            semester_number=sem_no,
            title=res.title,
            description=res.description,
            resource_category=res.resource_category,
            requirement_level=res.requirement_level,
            academic_rationale=res.academic_rationale,
            is_demo_seed=res.is_demo_seed,
        )
        if c_id not in grouped:
            grouped[c_id] = ChecklistCourseGroup(
                course_id=c_id,
                subject_code=s_code,
                subject_title=s_title,
                semester_number=sem_no,
                has_demo_items=res.is_demo_seed,
                items=[],
            )
        elif res.is_demo_seed:
            grouped[c_id].has_demo_items = True
        grouped[c_id].items.append(dto)

    total = len(rows)
    if mandatory_total > 0:
        readiness_pct = round((mandatory_ready / mandatory_total) * 100.0, 1)
    elif total > 0:
        ready_any = sum(status_counts[s] for s in _READY_STATUSES)
        readiness_pct = round((ready_any / total) * 100.0, 1)
    else:
        readiness_pct = 0.0

    counts = ChecklistCounts(
        total=total,
        needed=status_counts["needed"],
        owned=status_counts["owned"],
        planned=status_counts["planned"],
        rented=status_counts["rented"],
        purchased=status_counts["purchased"],
        skipped=status_counts["skipped"],
        mandatory_total=mandatory_total,
        mandatory_ready=mandatory_ready,
        readiness_pct=readiness_pct,
    )
    return ChecklistResponse(
        counts=counts,
        has_demo_items=has_demo,
        groups=list(grouped.values()),
    )


async def sync_user_checklist(
    db: AsyncSession, *, user: User, client_ip: str | None
) -> ChecklistSyncResult:
    profile = await _get_user_profile(db, user.id)
    if (
        profile is None
        or profile.college_id is None
        or profile.branch_id is None
        or profile.current_semester is None
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Complete your academic profile (college, branch, and current semester) "
                "before syncing your checklist."
            ),
        )

    stmt = (
        select(AcademicResource)
        .join(Course, AcademicResource.course_id == Course.id)
        .where(
            Course.college_id == profile.college_id,
            Course.branch_id == profile.branch_id,
            Course.semester_number == profile.current_semester,
        )
    )
    if profile.degree_programme_id is not None:
        stmt = stmt.where(
            (Course.degree_programme_id == profile.degree_programme_id)
            | (Course.degree_programme_id.is_(None))
        )
    resources = list((await db.execute(stmt)).scalars().all())
    existing_ids = await repository.get_existing_checklist_resource_ids(db, user.id)

    added = 0
    for res in resources:
        if res.id not in existing_ids:
            db.add(
                StudentChecklistItem(
                    id=new_uuid7(),
                    user_id=user.id,
                    academic_resource_id=res.id,
                    status="needed",
                )
            )
            added += 1

    await db.flush()
    all_rows = await repository.list_checklist_rows_for_user(db, user.id)
    has_demo = any(bool(r[1].is_demo_seed) for r in all_rows)

    await record_audit_event(
        db,
        actor_user_id=user.id,
        action=events.ACADEMIC_CHECKLIST_SYNCED,
        resource_type="student_checklist",
        resource_id=str(user.id),
        ip_hash=hash_ip(client_ip),
        metadata={"added": added, "total": len(all_rows)},
    )
    await db.commit()
    return ChecklistSyncResult(added=added, total=len(all_rows), has_demo_items=has_demo)


async def update_user_checklist_item(
    db: AsyncSession,
    *,
    user: User,
    item_id: uuid.UUID,
    new_status: str,
    client_ip: str | None,
) -> ChecklistItemResponse:
    # Strict ownership check: returns 404 for another user's item (prevents IDOR existence leak)
    item = await repository.get_checklist_item_for_user(db, item_id, user.id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Checklist item not found.",
        )

    item.status = new_status
    item.updated_at = datetime.now(UTC)
    await record_audit_event(
        db,
        actor_user_id=user.id,
        action=events.ACADEMIC_CHECKLIST_ITEM_UPDATED,
        resource_type="student_checklist_item",
        resource_id=str(item.id),
        ip_hash=hash_ip(client_ip),
        metadata={"status": new_status},
    )
    await db.commit()

    rows = await repository.list_checklist_rows_for_user(db, user.id)
    for row in rows:
        row_item: StudentChecklistItem = row[0]
        if row_item.id == item.id:
            res: AcademicResource = row[1]
            return ChecklistItemResponse(
                id=row_item.id,
                academic_resource_id=res.id,
                status=row_item.status,
                updated_at=row_item.updated_at,
                course_id=row.course_id,
                subject_code=str(row.subject_code),
                subject_title=str(row.subject_title),
                semester_number=int(row.semester_number),
                title=res.title,
                description=res.description,
                resource_category=res.resource_category,
                requirement_level=res.requirement_level,
                academic_rationale=res.academic_rationale,
                is_demo_seed=res.is_demo_seed,
            )
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Checklist item not found.")


# --- Admin CRUD Services ---


async def admin_create_college(
    db: AsyncSession,
    *,
    admin_user: User,
    payload: CollegeCreateRequest,
    client_ip: str | None,
) -> CollegeSummaryResponse:
    college = College(
        id=new_uuid7(),
        name=payload.name.strip(),
        email_domain=payload.email_domain.strip().lower() if payload.email_domain else None,
        university_system=payload.university_system.strip() if payload.university_system else None,
        curriculum_version=payload.curriculum_version.strip(),
        city=payload.city.strip(),
        state=payload.state.strip() if payload.state else None,
        college_type=payload.college_type,
        is_verified=payload.is_verified,
        is_demo_seed=payload.is_demo_seed,
    )
    db.add(college)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A college with this name and city already exists.",
        ) from exc
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_CREATED,
        resource_type="college",
        resource_id=str(college.id),
        ip_hash=hash_ip(client_ip),
        metadata={"name": college.name, "city": college.city},
    )
    await db.commit()
    await db.refresh(college)
    return _to_college_summary(college, 0)


async def admin_update_college(
    db: AsyncSession,
    *,
    admin_user: User,
    college_id: uuid.UUID,
    payload: CollegeUpdateRequest,
    client_ip: str | None,
) -> CollegeSummaryResponse:
    college = await verify_college_exists(db, college_id)
    for field_name in payload.model_fields_set:
        setattr(college, field_name, getattr(payload, field_name))
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="College update conflicts with an existing record.",
        ) from exc
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_UPDATED,
        resource_type="college",
        resource_id=str(college.id),
        ip_hash=hash_ip(client_ip),
        metadata={"fields": sorted(payload.model_fields_set)},
    )
    await db.commit()
    await db.refresh(college)
    branches = await repository.get_college_branches(db, college.id)
    return _to_college_summary(college, len(branches))


async def admin_delete_college(
    db: AsyncSession,
    *,
    admin_user: User,
    college_id: uuid.UUID,
    client_ip: str | None,
) -> None:
    college = await verify_college_exists(db, college_id)
    await db.delete(college)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="College cannot be deleted while referenced by verification or booking records.",
        ) from exc
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_DELETED,
        resource_type="college",
        resource_id=str(college_id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


async def admin_link_college_branch(
    db: AsyncSession,
    *,
    admin_user: User,
    college_id: uuid.UUID,
    branch_id: uuid.UUID,
    client_ip: str | None,
) -> None:
    scoped = await _resolve_admin_college_scope(db, admin_user)
    _assert_college_scope(scoped, college_id)
    await verify_college_exists(db, college_id)
    await verify_branch_exists(db, branch_id)
    if await repository.college_branch_exists(db, college_id, branch_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Branch is already mapped to this college.",
        )
    db.add(CollegeBranch(college_id=college_id, branch_id=branch_id))
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_CREATED,
        resource_type="college_branch",
        resource_id=f"{college_id}:{branch_id}",
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


async def admin_unlink_college_branch(
    db: AsyncSession,
    *,
    admin_user: User,
    college_id: uuid.UUID,
    branch_id: uuid.UUID,
    client_ip: str | None,
) -> None:
    scoped = await _resolve_admin_college_scope(db, admin_user)
    _assert_college_scope(scoped, college_id)
    removed = await repository.delete_college_branch_link(db, college_id, branch_id)
    if not removed:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="College-branch mapping not found.",
        )
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_DELETED,
        resource_type="college_branch",
        resource_id=f"{college_id}:{branch_id}",
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


async def admin_create_branch(
    db: AsyncSession,
    *,
    admin_user: User,
    payload: BranchCreateRequest,
    client_ip: str | None,
) -> BranchResponse:
    branch = Branch(
        id=new_uuid7(),
        code=payload.code.strip().upper(),
        name=payload.name.strip(),
        department_name=payload.department_name.strip() if payload.department_name else None,
        description=payload.description,
    )
    db.add(branch)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Branch code already exists.",
        ) from exc
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_CREATED,
        resource_type="branch",
        resource_id=str(branch.id),
        ip_hash=hash_ip(client_ip),
        metadata={"code": branch.code},
    )
    await db.commit()
    return _to_branch_resp(branch)


async def admin_update_branch(
    db: AsyncSession,
    *,
    admin_user: User,
    branch_id: uuid.UUID,
    payload: BranchUpdateRequest,
    client_ip: str | None,
) -> BranchResponse:
    branch = await verify_branch_exists(db, branch_id)
    for field_name in payload.model_fields_set:
        val = getattr(payload, field_name)
        if field_name == "code" and val is not None:
            val = val.strip().upper()
        setattr(branch, field_name, val)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Branch code already exists.",
        ) from exc
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_UPDATED,
        resource_type="branch",
        resource_id=str(branch.id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()
    return _to_branch_resp(branch)


async def admin_delete_branch(
    db: AsyncSession,
    *,
    admin_user: User,
    branch_id: uuid.UUID,
    client_ip: str | None,
) -> None:
    branch = await verify_branch_exists(db, branch_id)
    await db.delete(branch)
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_DELETED,
        resource_type="branch",
        resource_id=str(branch_id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


async def admin_create_degree(
    db: AsyncSession,
    *,
    admin_user: User,
    payload: DegreeProgrammeCreateRequest,
    client_ip: str | None,
) -> DegreeProgrammeResponse:
    deg = DegreeProgramme(
        id=new_uuid7(),
        code=payload.code.strip().upper(),
        name=payload.name.strip(),
        duration_years=payload.duration_years,
        total_semesters=payload.total_semesters,
        description=payload.description,
        is_active=payload.is_active,
    )
    db.add(deg)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Degree programme code already exists.",
        ) from exc
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_CREATED,
        resource_type="degree_programme",
        resource_id=str(deg.id),
        ip_hash=hash_ip(client_ip),
        metadata={"code": deg.code},
    )
    await db.commit()
    return _to_degree_resp(deg)


async def admin_update_degree(
    db: AsyncSession,
    *,
    admin_user: User,
    degree_id: uuid.UUID,
    payload: DegreeProgrammeUpdateRequest,
    client_ip: str | None,
) -> DegreeProgrammeResponse:
    deg = await verify_degree_programme_exists(db, degree_id)
    for field_name in payload.model_fields_set:
        val = getattr(payload, field_name)
        if field_name == "code" and val is not None:
            val = val.strip().upper()
        setattr(deg, field_name, val)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Degree programme code already exists.",
        ) from exc
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_UPDATED,
        resource_type="degree_programme",
        resource_id=str(deg.id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()
    return _to_degree_resp(deg)


async def admin_delete_degree(
    db: AsyncSession,
    *,
    admin_user: User,
    degree_id: uuid.UUID,
    client_ip: str | None,
) -> None:
    deg = await verify_degree_programme_exists(db, degree_id)
    await db.delete(deg)
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_DELETED,
        resource_type="degree_programme",
        resource_id=str(degree_id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


async def admin_create_year(
    db: AsyncSession,
    *,
    admin_user: User,
    payload: AcademicYearCreateRequest,
    client_ip: str | None,
) -> AcademicYearResponse:
    yr = AcademicYear(
        id=new_uuid7(),
        label=payload.label.strip(),
        start_year=payload.start_year,
        end_year=payload.end_year,
        is_current=payload.is_current,
    )
    db.add(yr)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Academic year label already exists.",
        ) from exc
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_CREATED,
        resource_type="academic_year",
        resource_id=str(yr.id),
        ip_hash=hash_ip(client_ip),
        metadata={"label": yr.label},
    )
    await db.commit()
    return _to_year_resp(yr)


async def admin_update_year(
    db: AsyncSession,
    *,
    admin_user: User,
    year_id: uuid.UUID,
    payload: AcademicYearUpdateRequest,
    client_ip: str | None,
) -> AcademicYearResponse:
    yr = await verify_academic_year_exists(db, year_id)
    for field_name in payload.model_fields_set:
        setattr(yr, field_name, getattr(payload, field_name))
    if yr.end_year != yr.start_year + 1:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="end_year must equal start_year + 1.",
        )
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Academic year label already exists.",
        ) from exc
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_UPDATED,
        resource_type="academic_year",
        resource_id=str(yr.id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()
    return _to_year_resp(yr)


async def admin_delete_year(
    db: AsyncSession,
    *,
    admin_user: User,
    year_id: uuid.UUID,
    client_ip: str | None,
) -> None:
    yr = await verify_academic_year_exists(db, year_id)
    await db.delete(yr)
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_DELETED,
        resource_type="academic_year",
        resource_id=str(year_id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


async def admin_create_subject(
    db: AsyncSession,
    *,
    admin_user: User,
    payload: SubjectCreateRequest,
    client_ip: str | None,
) -> SubjectResponse:
    subj = Subject(
        id=new_uuid7(),
        code=payload.code.strip().upper(),
        title=payload.title.strip(),
        category=payload.category,
        credits=payload.credits,
        description=payload.description,
        is_demo_seed=payload.is_demo_seed,
    )
    db.add(subj)
    await db.flush()
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_CREATED,
        resource_type="subject",
        resource_id=str(subj.id),
        ip_hash=hash_ip(client_ip),
        metadata={"code": subj.code},
    )
    await db.commit()
    return _to_subject_resp(subj)


async def admin_update_subject(
    db: AsyncSession,
    *,
    admin_user: User,
    subject_id: uuid.UUID,
    payload: SubjectUpdateRequest,
    client_ip: str | None,
) -> SubjectResponse:
    subj = await repository.get_subject_by_id(db, subject_id)
    if subj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found.")
    for field_name in payload.model_fields_set:
        val = getattr(payload, field_name)
        if field_name == "code" and val is not None:
            val = val.strip().upper()
        setattr(subj, field_name, val)
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_UPDATED,
        resource_type="subject",
        resource_id=str(subj.id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()
    return _to_subject_resp(subj)


async def admin_delete_subject(
    db: AsyncSession,
    *,
    admin_user: User,
    subject_id: uuid.UUID,
    client_ip: str | None,
) -> None:
    subj = await repository.get_subject_by_id(db, subject_id)
    if subj is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found.")
    await db.delete(subj)
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_DELETED,
        resource_type="subject",
        resource_id=str(subject_id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


async def admin_create_course(
    db: AsyncSession,
    *,
    admin_user: User,
    payload: CourseCreateRequest,
    client_ip: str | None,
) -> CourseResponse:
    scoped = await _resolve_admin_college_scope(db, admin_user)
    _assert_college_scope(scoped, payload.college_id)
    await verify_college_exists(db, payload.college_id)
    await verify_branch_exists(db, payload.branch_id)
    if await repository.get_subject_by_id(db, payload.subject_id) is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Subject not found.")
    if payload.degree_programme_id is not None:
        await verify_degree_programme_exists(db, payload.degree_programme_id)
    if payload.academic_year_id is not None:
        await verify_academic_year_exists(db, payload.academic_year_id)

    course = Course(
        id=new_uuid7(),
        college_id=payload.college_id,
        branch_id=payload.branch_id,
        semester_number=payload.semester_number,
        subject_id=payload.subject_id,
        degree_programme_id=payload.degree_programme_id,
        academic_year_id=payload.academic_year_id,
        credits=payload.credits,
        curriculum_version=payload.curriculum_version.strip(),
        is_demo_seed=payload.is_demo_seed,
    )
    db.add(course)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Duplicate course mapping for this college/branch/semester/subject/version.",
        ) from exc

    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_CREATED,
        resource_type="course",
        resource_id=str(course.id),
        ip_hash=hash_ip(client_ip),
        metadata={"college_id": str(course.college_id), "semester": course.semester_number},
    )
    await db.commit()
    rows, _ = await repository.list_courses(
        db,
        college_id=course.college_id,
        branch_id=course.branch_id,
        semester_number=course.semester_number,
        curriculum_version=course.curriculum_version,
        page=1,
        page_size=100,
    )
    for r in rows:
        if r[0].id == course.id:
            return _to_course_resp(r)
    raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Course lookup failed.")


async def admin_update_course(
    db: AsyncSession,
    *,
    admin_user: User,
    course_id: uuid.UUID,
    payload: CourseUpdateRequest,
    client_ip: str | None,
) -> dict[str, Any]:
    course = await repository.get_course_by_id(db, course_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found.")
    scoped = await _resolve_admin_college_scope(db, admin_user)
    _assert_college_scope(scoped, course.college_id)

    if payload.degree_programme_id is not None:
        await verify_degree_programme_exists(db, payload.degree_programme_id)
    if payload.academic_year_id is not None:
        await verify_academic_year_exists(db, payload.academic_year_id)
    for field_name in payload.model_fields_set:
        setattr(course, field_name, getattr(payload, field_name))
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Updated course conflicts with an existing mapping.",
        ) from exc
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_UPDATED,
        resource_type="course",
        resource_id=str(course.id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()
    return {
        "id": str(course.id),
        "college_id": str(course.college_id),
        "semester_number": course.semester_number,
        "curriculum_version": course.curriculum_version,
    }


async def admin_delete_course(
    db: AsyncSession,
    *,
    admin_user: User,
    course_id: uuid.UUID,
    client_ip: str | None,
) -> None:
    course = await repository.get_course_by_id(db, course_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found.")
    scoped = await _resolve_admin_college_scope(db, admin_user)
    _assert_college_scope(scoped, course.college_id)
    await db.delete(course)
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_DELETED,
        resource_type="course",
        resource_id=str(course_id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


async def admin_create_resource(
    db: AsyncSession,
    *,
    admin_user: User,
    payload: AcademicResourceCreateRequest,
    client_ip: str | None,
) -> AcademicResourceResponse:
    course = await repository.get_course_by_id(db, payload.course_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Course not found.")
    scoped = await _resolve_admin_college_scope(db, admin_user)
    _assert_college_scope(scoped, course.college_id)

    res = AcademicResource(
        id=new_uuid7(),
        course_id=course.id,
        title=payload.title.strip(),
        description=payload.description,
        resource_category=payload.resource_category,
        requirement_level=payload.requirement_level,
        academic_rationale=payload.academic_rationale.strip(),
        metadata_json=payload.metadata_json,
        is_demo_seed=payload.is_demo_seed,
    )
    db.add(res)
    await db.flush()
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_CREATED,
        resource_type="academic_resource",
        resource_id=str(res.id),
        ip_hash=hash_ip(client_ip),
        metadata={"course_id": str(course.id), "category": res.resource_category},
    )
    await db.commit()
    return _to_resource_bare(res)


async def admin_update_resource(
    db: AsyncSession,
    *,
    admin_user: User,
    resource_id: uuid.UUID,
    payload: AcademicResourceUpdateRequest,
    client_ip: str | None,
) -> AcademicResourceResponse:
    res = await repository.get_resource_by_id(db, resource_id)
    if res is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found.")
    course = await repository.get_course_by_id(db, res.course_id)
    if course is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent course not found.")
    scoped = await _resolve_admin_college_scope(db, admin_user)
    _assert_college_scope(scoped, course.college_id)

    for field_name in payload.model_fields_set:
        setattr(res, field_name, getattr(payload, field_name))
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_UPDATED,
        resource_type="academic_resource",
        resource_id=str(res.id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()
    return _to_resource_bare(res)


async def admin_delete_resource(
    db: AsyncSession,
    *,
    admin_user: User,
    resource_id: uuid.UUID,
    client_ip: str | None,
) -> None:
    res = await repository.get_resource_by_id(db, resource_id)
    if res is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Resource not found.")
    course = await repository.get_course_by_id(db, res.course_id)
    if course is not None:
        scoped = await _resolve_admin_college_scope(db, admin_user)
        _assert_college_scope(scoped, course.college_id)
    await db.delete(res)
    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_ADMIN_DELETED,
        resource_type="academic_resource",
        resource_id=str(resource_id),
        ip_hash=hash_ip(client_ip),
    )
    await db.commit()


# --- Transactional Curriculum Import ---


async def import_curriculum(
    db: AsyncSession,
    *,
    admin_user: User,
    payload: CurriculumImportRequest,
    dry_run: bool,
    client_ip: str | None,
) -> CurriculumImportSummary:
    scoped = await _resolve_admin_college_scope(db, admin_user)
    _assert_college_scope(scoped, payload.college_id)
    await verify_college_exists(db, payload.college_id)

    errors: list[dict[str, Any]] = []
    subjects_created = 0
    courses_created = 0
    resources_created = 0

    nested = await db.begin_nested()
    try:
        for idx, entry in enumerate(payload.entries):
            branch = await repository.get_branch_by_code(db, entry.branch_code)
            if branch is None:
                errors.append(
                    {
                        "entry_index": idx,
                        "field": "branch_code",
                        "message": f"Unknown branch code '{entry.branch_code}'.",
                    }
                )
                continue

            if not await repository.college_branch_exists(db, payload.college_id, branch.id):
                errors.append(
                    {
                        "entry_index": idx,
                        "field": "branch_code",
                        "message": (
                            f"Branch '{branch.code}' is not mapped to this college. "
                            "Map it before importing courses."
                        ),
                    }
                )
                continue

            degree_id: uuid.UUID | None = None
            if entry.degree_code:
                deg = await repository.get_degree_by_code(db, entry.degree_code)
                if deg is None:
                    errors.append(
                        {
                            "entry_index": idx,
                            "field": "degree_code",
                            "message": f"Unknown degree code '{entry.degree_code}'.",
                        }
                    )
                    continue
                degree_id = deg.id

            year_id: uuid.UUID | None = None
            if entry.academic_year_label:
                yr = await repository.get_academic_year_by_label(db, entry.academic_year_label)
                if yr is None:
                    errors.append(
                        {
                            "entry_index": idx,
                            "field": "academic_year_label",
                            "message": f"Unknown academic year '{entry.academic_year_label}'.",
                        }
                    )
                    continue
                year_id = yr.id

            subj = await repository.get_subject_by_code_and_title(
                db, entry.subject_code, entry.subject_title
            )
            if subj is None:
                subj = Subject(
                    id=new_uuid7(),
                    code=entry.subject_code.strip().upper(),
                    title=entry.subject_title.strip(),
                    category=entry.subject_category,
                    credits=entry.credits,
                    is_demo_seed=payload.is_demo_seed,
                )
                db.add(subj)
                await db.flush()
                subjects_created += 1

            course_exists = await db.execute(
                select(Course).where(
                    Course.college_id == payload.college_id,
                    Course.branch_id == branch.id,
                    Course.semester_number == entry.semester_number,
                    Course.subject_id == subj.id,
                    Course.curriculum_version == payload.curriculum_version.strip(),
                )
            )
            course = course_exists.scalar_one_or_none()
            if course is None:
                course = Course(
                    id=new_uuid7(),
                    college_id=payload.college_id,
                    branch_id=branch.id,
                    semester_number=entry.semester_number,
                    subject_id=subj.id,
                    degree_programme_id=degree_id,
                    academic_year_id=year_id,
                    credits=entry.credits,
                    curriculum_version=payload.curriculum_version.strip(),
                    is_demo_seed=payload.is_demo_seed,
                )
                db.add(course)
                await db.flush()
                courses_created += 1

            for res_in in entry.resources:
                res_obj = AcademicResource(
                    id=new_uuid7(),
                    course_id=course.id,
                    title=res_in.title.strip(),
                    description=res_in.description,
                    resource_category=res_in.resource_category,
                    requirement_level=res_in.requirement_level,
                    academic_rationale=res_in.academic_rationale.strip(),
                    metadata_json=res_in.metadata_json,
                    is_demo_seed=payload.is_demo_seed,
                )
                db.add(res_obj)
                resources_created += 1

        if errors:
            await nested.rollback()
            await db.rollback()
            return CurriculumImportSummary(
                dry_run=dry_run,
                college_id=payload.college_id,
                curriculum_version=payload.curriculum_version,
                subjects_created=0,
                courses_created=0,
                resources_created=0,
                errors=errors,
            )

        if dry_run:
            await nested.rollback()
            await db.rollback()
            return CurriculumImportSummary(
                dry_run=True,
                college_id=payload.college_id,
                curriculum_version=payload.curriculum_version,
                subjects_created=subjects_created,
                courses_created=courses_created,
                resources_created=resources_created,
                errors=[],
            )

        await nested.commit()
    except HTTPException:
        raise
    except IntegrityError as exc:
        if nested.is_active:
            await nested.rollback()
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Curriculum import failed database integrity checks; transaction rolled back.",
        ) from exc

    await record_audit_event(
        db,
        actor_user_id=admin_user.id,
        action=events.ACADEMIC_CURRICULUM_IMPORTED,
        resource_type="college",
        resource_id=str(payload.college_id),
        ip_hash=hash_ip(client_ip),
        metadata={
            "curriculum_version": payload.curriculum_version,
            "is_demo_seed": payload.is_demo_seed,
            "subjects_created": subjects_created,
            "courses_created": courses_created,
            "resources_created": resources_created,
        },
    )
    await db.commit()
    return CurriculumImportSummary(
        dry_run=False,
        college_id=payload.college_id,
        curriculum_version=payload.curriculum_version,
        subjects_created=subjects_created,
        courses_created=courses_created,
        resources_created=resources_created,
        errors=[],
    )
