"""S2 Academic Intelligence, Checklist & Admin Academic API routes (/api/v1)."""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.security import (
    extract_client_ip,
    get_current_user,
    get_optional_current_user,
    require_roles,
)
from app.modules._base import ModuleDescriptor, build_module_router
from app.modules.academic import service
from app.modules.academic.schemas import (
    AcademicResourceCreateRequest,
    AcademicResourceUpdateRequest,
    AcademicYearCreateRequest,
    AcademicYearUpdateRequest,
    BranchCreateRequest,
    BranchUpdateRequest,
    ChecklistItemUpdateRequest,
    CollegeBranchLinkRequest,
    CollegeCreateRequest,
    CollegeUpdateRequest,
    CourseCreateRequest,
    CourseUpdateRequest,
    CurriculumImportRequest,
    DegreeProgrammeCreateRequest,
    DegreeProgrammeUpdateRequest,
    SubjectCreateRequest,
    SubjectUpdateRequest,
)
from app.modules.auth_profiles.models import User

DESCRIPTOR = ModuleDescriptor(
    code="S2",
    name="Academic Curriculum & Mapping",
    package="academic",
    target_phase=3,
    status="implemented",
    summary=(
        "Colleges, branches, degrees, academic years, semesters 1-10, subjects, "
        "courses, categorized resources, checklists, and transactional curriculum import."
    ),
)


def _envelope(data: Any, request: Request, extra_meta: dict[str, Any] | None = None) -> dict[str, Any]:
    meta: dict[str, Any] = {
        "request_id": getattr(request.state, "request_id", None),
        "currency": "INR",
        "generated_at": datetime.now(UTC).isoformat(),
    }
    if extra_meta:
        meta.update(extra_meta)
    return {"data": data, "meta": meta}


def _page_meta(page: int, page_size: int, total: int) -> dict[str, int]:
    return {
        "page": page,
        "page_size": page_size,
        "total": total,
        "total_pages": max(1, math.ceil(total / page_size)) if total > 0 else 1,
    }


# Keeps GET /api/v1/academic/status registered
router = build_module_router(DESCRIPTOR, prefix="/academic")


@router.get("/colleges", summary="Browse and filter colleges catalogue (public, no PII)")
async def list_colleges(
    request: Request,
    q: str | None = Query(default=None, max_length=120),
    city: str | None = Query(default=None, max_length=120),
    state: str | None = Query(default=None, max_length=100),
    college_type: str | None = Query(default=None, max_length=48),
    include_demo: bool = Query(default=True),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.browse_colleges(
        db,
        q=q,
        city=city,
        state=state,
        college_type=college_type,
        include_demo=include_demo,
        page=page,
        page_size=page_size,
    )
    return _envelope(
        [i.model_dump(mode="json") for i in items],
        request,
        _page_meta(page, page_size, total),
    )


@router.get("/colleges/{college_id}", summary="Get college detail with branches & degrees")
async def get_college(
    college_id: uuid.UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    detail = await service.get_college_detail(db, college_id)
    return _envelope(detail.model_dump(mode="json"), request)


@router.get("/branches", summary="Browse engineering branches & departments")
async def list_branches(
    request: Request,
    college_id: uuid.UUID | None = Query(default=None),
    q: str | None = Query(default=None, max_length=120),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=50, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.browse_branches(
        db, college_id=college_id, q=q, page=page, page_size=page_size
    )
    return _envelope(
        [i.model_dump(mode="json") for i in items],
        request,
        _page_meta(page, page_size, total),
    )


@router.get("/degrees", summary="List degree programmes")
async def list_degrees(
    request: Request,
    is_active: bool | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.browse_degrees(db, is_active=is_active)
    return _envelope([i.model_dump(mode="json") for i in items], request)


@router.get("/years", summary="List academic years")
async def list_years(
    request: Request,
    is_current: bool | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.browse_academic_years(db, is_current=is_current)
    return _envelope([i.model_dump(mode="json") for i in items], request)


@router.get("/semesters", summary="List semester structures (1-10)")
async def list_semesters(
    request: Request,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.browse_semesters(db)
    return _envelope([i.model_dump(mode="json") for i in items], request)


@router.get("/subjects", summary="Search and filter subject catalogue (pg_trgm)")
async def list_subjects(
    request: Request,
    q: str | None = Query(default=None, max_length=120),
    category: str | None = Query(default=None, max_length=32),
    college_id: uuid.UUID | None = Query(default=None),
    branch_id: uuid.UUID | None = Query(default=None),
    semester_number: int | None = Query(default=None, ge=1, le=10),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.browse_subjects(
        db,
        q=q,
        category=category,
        college_id=college_id,
        branch_id=branch_id,
        semester_number=semester_number,
        page=page,
        page_size=page_size,
    )
    return _envelope(
        [i.model_dump(mode="json") for i in items],
        request,
        _page_meta(page, page_size, total),
    )


@router.get("/courses", summary="List subject-to-semester curriculum course mappings")
async def list_courses(
    request: Request,
    college_id: uuid.UUID | None = Query(default=None),
    branch_id: uuid.UUID | None = Query(default=None),
    degree_programme_id: uuid.UUID | None = Query(default=None),
    academic_year_id: uuid.UUID | None = Query(default=None),
    semester_number: int | None = Query(default=None, ge=1, le=10),
    curriculum_version: str | None = Query(default=None, max_length=64),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.browse_courses(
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
    return _envelope(
        [i.model_dump(mode="json") for i in items],
        request,
        _page_meta(page, page_size, total),
    )


@router.get("/courses/{course_id}/resources", summary="List resources mapped to a course")
async def get_course_resources(
    course_id: uuid.UUID,
    request: Request,
    requirement_level: str | None = Query(default=None, max_length=24),
    resource_category: str | None = Query(default=None, max_length=48),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items = await service.get_course_resources(
        db,
        course_id=course_id,
        requirement_level=requirement_level,
        resource_category=resource_category,
    )
    return _envelope([i.model_dump(mode="json") for i in items], request)


@router.get("/resources", summary="Browse and filter categorized academic resources")
async def list_resources(
    request: Request,
    q: str | None = Query(default=None, max_length=120),
    resource_category: str | None = Query(default=None, max_length=48),
    requirement_level: str | None = Query(default=None, max_length=24),
    college_id: uuid.UUID | None = Query(default=None),
    branch_id: uuid.UUID | None = Query(default=None),
    semester_number: int | None = Query(default=None, ge=1, le=10),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    items, total = await service.browse_resources(
        db,
        q=q,
        course_id=None,
        resource_category=resource_category,
        requirement_level=requirement_level,
        college_id=college_id,
        branch_id=branch_id,
        semester_number=semester_number,
        page=page,
        page_size=page_size,
    )
    return _envelope(
        [i.model_dump(mode="json") for i in items],
        request,
        _page_meta(page, page_size, total),
    )


@router.get("/requirements", summary="Semester-wise grouped requirements (optional auth defaults)")
async def get_requirements(
    request: Request,
    college_id: uuid.UUID | None = Query(default=None),
    branch_id: uuid.UUID | None = Query(default=None),
    semester_number: int | None = Query(default=None, ge=1, le=10),
    current_user: User | None = Depends(get_optional_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    grouped = await service.get_semester_requirements(
        db,
        college_id=college_id,
        branch_id=branch_id,
        semester_number=semester_number,
        current_user=current_user,
    )
    return _envelope(grouped.model_dump(mode="json"), request)


@router.post(
    "/curricula/import",
    summary="Transactional JSON curriculum import with dry-run validation",
)
async def import_curriculum(
    payload: CurriculumImportRequest,
    request: Request,
    dry_run: bool = Query(default=False),
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> Any:
    result = await service.import_curriculum(
        db,
        admin_user=admin_user,
        payload=payload,
        dry_run=dry_run,
        client_ip=extract_client_ip(request),
    )
    if result.errors:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            media_type="application/problem+json",
            content={
                "type": "https://insighted.local/errors/validation-error",
                "title": "Curriculum Import Validation Failed",
                "status": 422,
                "detail": (
                    f"Curriculum import rolled back with {len(result.errors)} validation error(s)."
                ),
                "instance": str(request.url.path),
                "errors": result.errors,
                "request_id": getattr(request.state, "request_id", None),
            },
        )
    return _envelope(result.model_dump(mode="json"), request)


# --- Personalized Checklist Router (/api/v1/checklist) ---

checklist_router = APIRouter(prefix="/checklist", tags=["S2: checklist"])


@checklist_router.get("", summary="Fetch authenticated student's academic checklist")
async def get_checklist(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    data = await service.get_user_checklist(db, current_user)
    return _envelope(data.model_dump(mode="json"), request)


@checklist_router.post("/sync", summary="Idempotently sync checklist items from student profile")
async def sync_checklist(
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    result = await service.sync_user_checklist(
        db, user=current_user, client_ip=extract_client_ip(request)
    )
    return _envelope(result.model_dump(mode="json"), request)


@checklist_router.patch("/items/{item_id}", summary="Update status of own checklist item")
async def patch_checklist_item(
    item_id: uuid.UUID,
    payload: ChecklistItemUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    updated = await service.update_user_checklist_item(
        db,
        user=current_user,
        item_id=item_id,
        new_status=payload.status,
        client_ip=extract_client_ip(request),
    )
    return _envelope(updated.model_dump(mode="json"), request)


# --- Admin Academic Management Router (/api/v1/admin/academic) ---

admin_academic_router = APIRouter(prefix="/admin/academic", tags=["S2: admin_academic"])


@admin_academic_router.post("/colleges", status_code=status.HTTP_201_CREATED)
async def create_college(
    payload: CollegeCreateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_create_college(
        db, admin_user=admin_user, payload=payload, client_ip=extract_client_ip(request)
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.patch("/colleges/{college_id}")
async def update_college(
    college_id: uuid.UUID,
    payload: CollegeUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_update_college(
        db,
        admin_user=admin_user,
        college_id=college_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.delete("/colleges/{college_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_college(
    college_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.admin_delete_college(
        db, admin_user=admin_user, college_id=college_id, client_ip=extract_client_ip(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin_academic_router.post(
    "/colleges/{college_id}/branches", status_code=status.HTTP_201_CREATED
)
async def link_college_branch(
    college_id: uuid.UUID,
    payload: CollegeBranchLinkRequest,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    await service.admin_link_college_branch(
        db,
        admin_user=admin_user,
        college_id=college_id,
        branch_id=payload.branch_id,
        client_ip=extract_client_ip(request),
    )
    return _envelope({"college_id": str(college_id), "branch_id": str(payload.branch_id)}, request)


@admin_academic_router.delete(
    "/colleges/{college_id}/branches/{branch_id}", status_code=status.HTTP_204_NO_CONTENT
)
async def unlink_college_branch(
    college_id: uuid.UUID,
    branch_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.admin_unlink_college_branch(
        db,
        admin_user=admin_user,
        college_id=college_id,
        branch_id=branch_id,
        client_ip=extract_client_ip(request),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin_academic_router.post("/branches", status_code=status.HTTP_201_CREATED)
async def create_branch(
    payload: BranchCreateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_create_branch(
        db, admin_user=admin_user, payload=payload, client_ip=extract_client_ip(request)
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.patch("/branches/{branch_id}")
async def update_branch(
    branch_id: uuid.UUID,
    payload: BranchUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_update_branch(
        db,
        admin_user=admin_user,
        branch_id=branch_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.delete("/branches/{branch_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_branch(
    branch_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.admin_delete_branch(
        db, admin_user=admin_user, branch_id=branch_id, client_ip=extract_client_ip(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin_academic_router.post("/degrees", status_code=status.HTTP_201_CREATED)
async def create_degree(
    payload: DegreeProgrammeCreateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_create_degree(
        db, admin_user=admin_user, payload=payload, client_ip=extract_client_ip(request)
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.patch("/degrees/{degree_id}")
async def update_degree(
    degree_id: uuid.UUID,
    payload: DegreeProgrammeUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_update_degree(
        db,
        admin_user=admin_user,
        degree_id=degree_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.delete("/degrees/{degree_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_degree(
    degree_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.admin_delete_degree(
        db, admin_user=admin_user, degree_id=degree_id, client_ip=extract_client_ip(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin_academic_router.post("/years", status_code=status.HTTP_201_CREATED)
async def create_year(
    payload: AcademicYearCreateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_create_year(
        db, admin_user=admin_user, payload=payload, client_ip=extract_client_ip(request)
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.patch("/years/{year_id}")
async def update_year(
    year_id: uuid.UUID,
    payload: AcademicYearUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_update_year(
        db,
        admin_user=admin_user,
        year_id=year_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.delete("/years/{year_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_year(
    year_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.admin_delete_year(
        db, admin_user=admin_user, year_id=year_id, client_ip=extract_client_ip(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin_academic_router.post("/subjects", status_code=status.HTTP_201_CREATED)
async def create_subject(
    payload: SubjectCreateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_create_subject(
        db, admin_user=admin_user, payload=payload, client_ip=extract_client_ip(request)
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.patch("/subjects/{subject_id}")
async def update_subject(
    subject_id: uuid.UUID,
    payload: SubjectUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_update_subject(
        db,
        admin_user=admin_user,
        subject_id=subject_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.delete("/subjects/{subject_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_subject(
    subject_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.admin_delete_subject(
        db, admin_user=admin_user, subject_id=subject_id, client_ip=extract_client_ip(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin_academic_router.post("/courses", status_code=status.HTTP_201_CREATED)
async def create_course(
    payload: CourseCreateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_create_course(
        db, admin_user=admin_user, payload=payload, client_ip=extract_client_ip(request)
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.patch("/courses/{course_id}")
async def update_course(
    course_id: uuid.UUID,
    payload: CourseUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_update_course(
        db,
        admin_user=admin_user,
        course_id=course_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(out, request)


@admin_academic_router.delete("/courses/{course_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_course(
    course_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.admin_delete_course(
        db, admin_user=admin_user, course_id=course_id, client_ip=extract_client_ip(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin_academic_router.post("/resources", status_code=status.HTTP_201_CREATED)
async def create_resource(
    payload: AcademicResourceCreateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_create_resource(
        db, admin_user=admin_user, payload=payload, client_ip=extract_client_ip(request)
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.patch("/resources/{resource_id}")
async def update_resource(
    resource_id: uuid.UUID,
    payload: AcademicResourceUpdateRequest,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    out = await service.admin_update_resource(
        db,
        admin_user=admin_user,
        resource_id=resource_id,
        payload=payload,
        client_ip=extract_client_ip(request),
    )
    return _envelope(out.model_dump(mode="json"), request)


@admin_academic_router.delete("/resources/{resource_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_resource(
    resource_id: uuid.UUID,
    request: Request,
    admin_user: User = Depends(require_roles("college_admin", "platform_admin")),
    db: AsyncSession = Depends(get_db),
) -> Response:
    await service.admin_delete_resource(
        db, admin_user=admin_user, resource_id=resource_id, client_ip=extract_client_ip(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
