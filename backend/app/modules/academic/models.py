"""S2 Academic Curriculum & Mapping ORM models (#3-#10, #50 degree_programmes, #51 academic_years)."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.ids import new_uuid7


class DegreeProgramme(Base):
    """#50 Engineering degree programmes (B.E., B.Tech, M.Tech, B.S., etc.)."""

    __tablename__ = "degree_programmes"
    __table_args__ = (
        CheckConstraint("duration_years BETWEEN 1 AND 6", name="valid_duration"),
        CheckConstraint("total_semesters BETWEEN 1 AND 12", name="valid_semesters"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    duration_years: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    total_semesters: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")


class AcademicYear(Base):
    """#51 Academic year definitions (e.g., 2025-26, 2026-27)."""

    __tablename__ = "academic_years"
    __table_args__ = (CheckConstraint("end_year = start_year + 1", name="valid_span"),)

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    label: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    start_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    end_year: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    is_current: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class College(Base):
    __tablename__ = "colleges"
    __table_args__ = (
        UniqueConstraint("name", "city", name="uq_colleges_name_city"),
        CheckConstraint(
            "college_type IS NULL OR college_type IN "
            "('autonomous','state_university','national_institute','private_university','deemed','other')",
            name="valid_type",
        ),
        Index("ix_colleges_email_domain", "email_domain"),
        Index("ix_colleges_city", "city"),
        Index("ix_colleges_state_type", "state", "college_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    email_domain: Mapped[str | None] = mapped_column(String(160))
    university_system: Mapped[str | None] = mapped_column(String(120))
    curriculum_version: Mapped[str] = mapped_column(String(64), nullable=False, server_default="v1")
    city: Mapped[str] = mapped_column(String(120), nullable=False)
    state: Mapped[str | None] = mapped_column(String(100))
    college_type: Mapped[str | None] = mapped_column(String(48))
    is_verified: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    is_demo_seed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Branch(Base):
    __tablename__ = "branches"

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    code: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    department_name: Mapped[str | None] = mapped_column(String(180))
    description: Mapped[str | None] = mapped_column(Text)


class CollegeBranch(Base):
    __tablename__ = "college_branches"

    college_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("colleges.id", ondelete="CASCADE"),
        primary_key=True,
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("branches.id", ondelete="CASCADE"),
        primary_key=True,
    )


class Semester(Base):
    __tablename__ = "semesters"
    __table_args__ = (CheckConstraint("number BETWEEN 1 AND 10", name="valid_number"),)

    number: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    label: Mapped[str] = mapped_column(String(64), nullable=False)


class Subject(Base):
    __tablename__ = "subjects"
    __table_args__ = (
        CheckConstraint("category IN ('theory','lab','project','elective')", name="valid_category"),
        CheckConstraint("credits IS NULL OR credits BETWEEN 0 AND 12", name="valid_credits"),
        Index(
            "ix_subjects_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    code: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(255), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    credits: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))
    description: Mapped[str | None] = mapped_column(Text)
    is_demo_seed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class Course(Base):
    __tablename__ = "courses"
    __table_args__ = (
        UniqueConstraint(
            "college_id",
            "branch_id",
            "semester_number",
            "subject_id",
            "curriculum_version",
            name="uq_courses_mapping",
        ),
        CheckConstraint("credits IS NULL OR credits BETWEEN 0 AND 12", name="valid_credits"),
        Index("ix_courses_lookup", "college_id", "branch_id", "semester_number"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    college_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("colleges.id", ondelete="CASCADE"), nullable=False
    )
    branch_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("branches.id", ondelete="CASCADE"), nullable=False
    )
    semester_number: Mapped[int] = mapped_column(
        SmallInteger, ForeignKey("semesters.number", ondelete="RESTRICT"), nullable=False
    )
    subject_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("subjects.id", ondelete="CASCADE"), nullable=False
    )
    degree_programme_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("degree_programmes.id", ondelete="SET NULL")
    )
    academic_year_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("academic_years.id", ondelete="SET NULL")
    )
    credits: Mapped[Decimal | None] = mapped_column(Numeric(3, 1))
    curriculum_version: Mapped[str] = mapped_column(String(64), nullable=False, server_default="v1")
    is_demo_seed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class AcademicResource(Base):
    __tablename__ = "academic_resources"
    __table_args__ = (
        CheckConstraint(
            "requirement_level IN ('mandatory','recommended','optional')",
            name="valid_requirement_level",
        ),
        CheckConstraint(
            "resource_category IN ('textbook','computing','electronics_kit','tool',"
            "'safety_gear','software','lab_manual','calculator','general')",
            name="valid_category",
        ),
        Index("ix_academic_resources_course_level", "course_id", "requirement_level"),
        Index("ix_academic_resources_cat_level", "resource_category", "requirement_level"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    course_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("courses.id", ondelete="CASCADE"), nullable=False
    )
    product_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("products.id", ondelete="SET NULL")
    )
    category_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("product_categories.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(255), nullable=False, server_default="")
    description: Mapped[str | None] = mapped_column(Text)
    resource_category: Mapped[str] = mapped_column(
        String(48), nullable=False, server_default="general"
    )
    requirement_level: Mapped[str] = mapped_column(String(24), nullable=False)
    academic_rationale: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default="{}"
    )
    is_demo_seed: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class StudentChecklistItem(Base):
    __tablename__ = "student_checklist_items"
    __table_args__ = (
        UniqueConstraint("user_id", "academic_resource_id", name="uq_student_checklist_item"),
        CheckConstraint(
            "status IN ('needed','owned','planned','rented','purchased','skipped')",
            name="valid_status",
        ),
        Index("ix_student_checklist_user_status", "user_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=new_uuid7)
    user_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    academic_resource_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        ForeignKey("academic_resources.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(String(24), nullable=False, server_default="needed")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now()
    )
