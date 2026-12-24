"""S2 Academic Intelligence strict Pydantic v2 DTOs."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

CollegeType = Literal[
    "autonomous",
    "state_university",
    "national_institute",
    "private_university",
    "deemed",
    "other",
]
SubjectCategory = Literal["theory", "lab", "project", "elective"]
RequirementLevel = Literal["mandatory", "recommended", "optional"]
ResourceCategory = Literal[
    "textbook",
    "computing",
    "electronics_kit",
    "tool",
    "safety_gear",
    "software",
    "lab_manual",
    "calculator",
    "general",
]
ChecklistStatus = Literal["needed", "owned", "planned", "rented", "purchased", "skipped"]


class StrictAcademicRequest(BaseModel):
    """Reject unexpected fields on all mutating/import payloads (mass-assignment defense)."""

    model_config = ConfigDict(extra="forbid")


# --- Public Response DTOs (zero student PII) ---


class DegreeProgrammeResponse(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    duration_years: int
    total_semesters: int
    description: str | None
    is_active: bool


class AcademicYearResponse(BaseModel):
    id: uuid.UUID
    label: str
    start_year: int
    end_year: int
    is_current: bool


class SemesterResponse(BaseModel):
    number: int
    label: str


class BranchResponse(BaseModel):
    id: uuid.UUID
    code: str
    name: str
    department_name: str | None
    description: str | None


class CollegeSummaryResponse(BaseModel):
    id: uuid.UUID
    name: str
    email_domain: str | None
    university_system: str | None
    curriculum_version: str
    city: str
    state: str | None
    college_type: str | None
    is_verified: bool
    is_demo_seed: bool
    branch_count: int = 0
    created_at: datetime


class CollegeDetailResponse(CollegeSummaryResponse):
    branches: list[BranchResponse]
    degree_programmes: list[DegreeProgrammeResponse]
    curriculum_versions: list[str]


class SubjectResponse(BaseModel):
    id: uuid.UUID
    code: str
    title: str
    category: str
    credits: Decimal | None
    description: str | None
    is_demo_seed: bool


class AcademicResourceResponse(BaseModel):
    id: uuid.UUID
    course_id: uuid.UUID
    subject_code: str | None = None
    subject_title: str | None = None
    college_id: uuid.UUID | None = None
    college_name: str | None = None
    branch_id: uuid.UUID | None = None
    branch_code: str | None = None
    semester_number: int | None = None
    product_id: uuid.UUID | None
    category_id: uuid.UUID | None
    title: str
    description: str | None
    resource_category: str
    requirement_level: str
    academic_rationale: str
    metadata_json: dict[str, Any]
    is_demo_seed: bool


class CourseResponse(BaseModel):
    id: uuid.UUID
    college_id: uuid.UUID
    college_name: str
    branch_id: uuid.UUID
    branch_code: str
    branch_name: str
    semester_number: int
    subject_id: uuid.UUID
    subject_code: str
    subject_title: str
    subject_category: str
    degree_programme_id: uuid.UUID | None
    degree_programme_code: str | None
    academic_year_id: uuid.UUID | None
    academic_year_label: str | None
    credits: Decimal | None
    curriculum_version: str
    is_demo_seed: bool
    resource_count: int = 0


class RequirementsGroupResponse(BaseModel):
    college_id: uuid.UUID | None
    branch_id: uuid.UUID | None
    semester_number: int | None
    has_demo_items: bool
    mandatory: list[AcademicResourceResponse]
    recommended: list[AcademicResourceResponse]
    optional: list[AcademicResourceResponse]
    total_resources: int


# --- Personalized Checklist DTOs ---


class ChecklistItemResponse(BaseModel):
    id: uuid.UUID
    academic_resource_id: uuid.UUID
    status: str
    updated_at: datetime
    course_id: uuid.UUID
    subject_code: str
    subject_title: str
    semester_number: int
    title: str
    description: str | None
    resource_category: str
    requirement_level: str
    academic_rationale: str
    is_demo_seed: bool


class ChecklistCourseGroup(BaseModel):
    course_id: uuid.UUID
    subject_code: str
    subject_title: str
    semester_number: int
    has_demo_items: bool
    items: list[ChecklistItemResponse]


class ChecklistCounts(BaseModel):
    total: int
    needed: int
    owned: int
    planned: int
    rented: int
    purchased: int
    skipped: int
    mandatory_total: int
    mandatory_ready: int
    readiness_pct: float


class ChecklistResponse(BaseModel):
    counts: ChecklistCounts
    has_demo_items: bool
    groups: list[ChecklistCourseGroup]


class ChecklistItemUpdateRequest(StrictAcademicRequest):
    status: ChecklistStatus


class ChecklistSyncResult(BaseModel):
    added: int
    total: int
    has_demo_items: bool


# --- Admin CRUD Write DTOs ---


class CollegeCreateRequest(StrictAcademicRequest):
    name: str = Field(min_length=2, max_length=255)
    email_domain: str | None = Field(default=None, max_length=160)
    university_system: str | None = Field(default=None, max_length=120)
    curriculum_version: str = Field(default="v1", min_length=1, max_length=64)
    city: str = Field(min_length=2, max_length=120)
    state: str | None = Field(default=None, max_length=100)
    college_type: CollegeType | None = None
    is_verified: bool = False
    is_demo_seed: bool = False


class CollegeUpdateRequest(StrictAcademicRequest):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    email_domain: str | None = Field(default=None, max_length=160)
    university_system: str | None = Field(default=None, max_length=120)
    curriculum_version: str | None = Field(default=None, min_length=1, max_length=64)
    city: str | None = Field(default=None, min_length=2, max_length=120)
    state: str | None = Field(default=None, max_length=100)
    college_type: CollegeType | None = None
    is_verified: bool | None = None
    is_demo_seed: bool | None = None


class CollegeBranchLinkRequest(StrictAcademicRequest):
    branch_id: uuid.UUID


class BranchCreateRequest(StrictAcademicRequest):
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=160)
    department_name: str | None = Field(default=None, max_length=180)
    description: str | None = Field(default=None, max_length=1000)


class BranchUpdateRequest(StrictAcademicRequest):
    code: str | None = Field(default=None, min_length=2, max_length=32)
    name: str | None = Field(default=None, min_length=2, max_length=160)
    department_name: str | None = Field(default=None, max_length=180)
    description: str | None = Field(default=None, max_length=1000)


class DegreeProgrammeCreateRequest(StrictAcademicRequest):
    code: str = Field(min_length=2, max_length=32)
    name: str = Field(min_length=2, max_length=160)
    duration_years: int = Field(ge=1, le=6)
    total_semesters: int = Field(ge=1, le=12)
    description: str | None = Field(default=None, max_length=1000)
    is_active: bool = True


class DegreeProgrammeUpdateRequest(StrictAcademicRequest):
    code: str | None = Field(default=None, min_length=2, max_length=32)
    name: str | None = Field(default=None, min_length=2, max_length=160)
    duration_years: int | None = Field(default=None, ge=1, le=6)
    total_semesters: int | None = Field(default=None, ge=1, le=12)
    description: str | None = Field(default=None, max_length=1000)
    is_active: bool | None = None


class AcademicYearCreateRequest(StrictAcademicRequest):
    label: str = Field(min_length=4, max_length=32)
    start_year: int = Field(ge=2020, le=2050)
    end_year: int = Field(ge=2021, le=2051)
    is_current: bool = False

    @model_validator(mode="after")
    def check_span(self) -> AcademicYearCreateRequest:
        if self.end_year != self.start_year + 1:
            raise ValueError("end_year must equal start_year + 1.")
        return self


class AcademicYearUpdateRequest(StrictAcademicRequest):
    label: str | None = Field(default=None, min_length=4, max_length=32)
    start_year: int | None = Field(default=None, ge=2020, le=2050)
    end_year: int | None = Field(default=None, ge=2021, le=2051)
    is_current: bool | None = None


class SubjectCreateRequest(StrictAcademicRequest):
    code: str = Field(min_length=2, max_length=64)
    title: str = Field(min_length=2, max_length=255)
    category: SubjectCategory
    credits: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("12"))
    description: str | None = Field(default=None, max_length=2000)
    is_demo_seed: bool = False


class SubjectUpdateRequest(StrictAcademicRequest):
    code: str | None = Field(default=None, min_length=2, max_length=64)
    title: str | None = Field(default=None, min_length=2, max_length=255)
    category: SubjectCategory | None = None
    credits: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("12"))
    description: str | None = Field(default=None, max_length=2000)
    is_demo_seed: bool | None = None


class CourseCreateRequest(StrictAcademicRequest):
    college_id: uuid.UUID
    branch_id: uuid.UUID
    semester_number: int = Field(ge=1, le=10)
    subject_id: uuid.UUID
    degree_programme_id: uuid.UUID | None = None
    academic_year_id: uuid.UUID | None = None
    credits: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("12"))
    curriculum_version: str = Field(default="v1", min_length=1, max_length=64)
    is_demo_seed: bool = False


class CourseUpdateRequest(StrictAcademicRequest):
    semester_number: int | None = Field(default=None, ge=1, le=10)
    degree_programme_id: uuid.UUID | None = None
    academic_year_id: uuid.UUID | None = None
    credits: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("12"))
    curriculum_version: str | None = Field(default=None, min_length=1, max_length=64)
    is_demo_seed: bool | None = None


class AcademicResourceCreateRequest(StrictAcademicRequest):
    course_id: uuid.UUID
    title: str = Field(min_length=2, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    resource_category: ResourceCategory = "general"
    requirement_level: RequirementLevel
    academic_rationale: str = Field(min_length=5, max_length=2000)
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    is_demo_seed: bool = False


class AcademicResourceUpdateRequest(StrictAcademicRequest):
    title: str | None = Field(default=None, min_length=2, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    resource_category: ResourceCategory | None = None
    requirement_level: RequirementLevel | None = None
    academic_rationale: str | None = Field(default=None, min_length=5, max_length=2000)
    metadata_json: dict[str, Any] | None = None
    is_demo_seed: bool | None = None


# --- Transactional Curriculum Import DTOs ---


class CurriculumImportResource(StrictAcademicRequest):
    title: str = Field(min_length=2, max_length=255)
    description: str | None = Field(default=None, max_length=2000)
    resource_category: ResourceCategory = "general"
    requirement_level: RequirementLevel
    academic_rationale: str = Field(min_length=5, max_length=2000)
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class CurriculumImportCourseEntry(StrictAcademicRequest):
    branch_code: str = Field(min_length=2, max_length=32)
    semester_number: int = Field(ge=1, le=10)
    subject_code: str = Field(min_length=2, max_length=64)
    subject_title: str = Field(min_length=2, max_length=255)
    subject_category: SubjectCategory
    degree_code: str | None = Field(default=None, max_length=32)
    academic_year_label: str | None = Field(default=None, max_length=32)
    credits: Decimal | None = Field(default=None, ge=Decimal("0"), le=Decimal("12"))
    resources: list[CurriculumImportResource] = Field(default_factory=list)


class CurriculumImportRequest(StrictAcademicRequest):
    college_id: uuid.UUID
    curriculum_version: str = Field(min_length=1, max_length=64)
    is_demo_seed: bool = False
    entries: list[CurriculumImportCourseEntry] = Field(min_length=1, max_length=200)


class CurriculumImportSummary(BaseModel):
    dry_run: bool
    college_id: uuid.UUID
    curriculum_version: str
    subjects_created: int
    courses_created: int
    resources_created: int
    errors: list[dict[str, Any]]
