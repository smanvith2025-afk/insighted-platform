"""Phase 3 S2 Academic Catalogue additive schema (49 -> 51 tables).

Revision ID: 20261224_0003
Revises: 20261224_0002
Create Date: 2026-12-24 16:55:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261224_0003"
down_revision: str | None = "20261224_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_UUID = postgresql.UUID(as_uuid=True)
_JSONB = postgresql.JSONB(astext_type=sa.Text())


def upgrade() -> None:
    # New Table #50: degree_programmes
    op.create_table(
        "degree_programmes",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("code", sa.String(32), nullable=False, unique=True),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("duration_years", sa.SmallInteger(), nullable=False),
        sa.Column("total_semesters", sa.SmallInteger(), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.CheckConstraint(
            "duration_years BETWEEN 1 AND 6",
            name="ck_degree_programmes_valid_duration",
        ),
        sa.CheckConstraint(
            "total_semesters BETWEEN 1 AND 12",
            name="ck_degree_programmes_valid_semesters",
        ),
    )

    # New Table #51: academic_years
    op.create_table(
        "academic_years",
        sa.Column("id", _UUID, primary_key=True),
        sa.Column("label", sa.String(32), nullable=False, unique=True),
        sa.Column("start_year", sa.SmallInteger(), nullable=False),
        sa.Column("end_year", sa.SmallInteger(), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.CheckConstraint(
            "end_year = start_year + 1",
            name="ck_academic_years_valid_span",
        ),
    )

    # Additive columns on student_profiles (#2)
    op.add_column("student_profiles", sa.Column("degree_programme_id", _UUID, nullable=True))
    op.add_column("student_profiles", sa.Column("academic_year_id", _UUID, nullable=True))
    op.create_foreign_key(
        "fk_student_profiles_degree_programme_id_degree_programmes",
        "student_profiles",
        "degree_programmes",
        ["degree_programme_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_student_profiles_academic_year_id_academic_years",
        "student_profiles",
        "academic_years",
        ["academic_year_id"],
        ["id"],
        ondelete="SET NULL",
    )

    # Additive columns on colleges (#3)
    op.add_column("colleges", sa.Column("state", sa.String(100), nullable=True))
    op.add_column("colleges", sa.Column("college_type", sa.String(48), nullable=True))
    op.add_column(
        "colleges",
        sa.Column("is_demo_seed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_check_constraint(
        "ck_colleges_valid_type",
        "colleges",
        "college_type IS NULL OR college_type IN "
        "('autonomous','state_university','national_institute','private_university','deemed','other')",
    )
    op.create_index("ix_colleges_state_type", "colleges", ["state", "college_type"])

    # Additive columns on branches (#4)
    op.add_column("branches", sa.Column("department_name", sa.String(180), nullable=True))
    op.add_column("branches", sa.Column("description", sa.Text(), nullable=True))

    # Additive columns on subjects (#7)
    op.add_column("subjects", sa.Column("credits", sa.Numeric(3, 1), nullable=True))
    op.add_column("subjects", sa.Column("description", sa.Text(), nullable=True))
    op.add_column(
        "subjects",
        sa.Column("is_demo_seed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_check_constraint(
        "ck_subjects_valid_credits",
        "subjects",
        "credits IS NULL OR credits BETWEEN 0 AND 12",
    )

    # Additive columns on courses (#8)
    op.add_column("courses", sa.Column("degree_programme_id", _UUID, nullable=True))
    op.add_column("courses", sa.Column("academic_year_id", _UUID, nullable=True))
    op.add_column("courses", sa.Column("credits", sa.Numeric(3, 1), nullable=True))
    op.add_column(
        "courses",
        sa.Column("is_demo_seed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_foreign_key(
        "fk_courses_degree_programme_id_degree_programmes",
        "courses",
        "degree_programmes",
        ["degree_programme_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_foreign_key(
        "fk_courses_academic_year_id_academic_years",
        "courses",
        "academic_years",
        ["academic_year_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_check_constraint(
        "ck_courses_valid_credits",
        "courses",
        "credits IS NULL OR credits BETWEEN 0 AND 12",
    )

    # Additive columns on academic_resources (#9)
    op.add_column(
        "academic_resources",
        sa.Column("title", sa.String(255), nullable=False, server_default=sa.text("''")),
    )
    op.add_column("academic_resources", sa.Column("description", sa.Text(), nullable=True))
    op.add_column(
        "academic_resources",
        sa.Column(
            "resource_category",
            sa.String(48),
            nullable=False,
            server_default=sa.text("'general'"),
        ),
    )
    op.add_column(
        "academic_resources",
        sa.Column("metadata_json", _JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
    )
    op.add_column(
        "academic_resources",
        sa.Column("is_demo_seed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.create_check_constraint(
        "ck_academic_resources_valid_category",
        "academic_resources",
        "resource_category IN ('textbook','computing','electronics_kit','tool',"
        "'safety_gear','software','lab_manual','calculator','general')",
    )
    op.create_index(
        "ix_academic_resources_cat_level",
        "academic_resources",
        ["resource_category", "requirement_level"],
    )


def downgrade() -> None:
    op.drop_index("ix_academic_resources_cat_level", table_name="academic_resources")
    op.drop_constraint(
        "ck_academic_resources_valid_category", "academic_resources", type_="check"
    )
    op.drop_column("academic_resources", "is_demo_seed")
    op.drop_column("academic_resources", "metadata_json")
    op.drop_column("academic_resources", "resource_category")
    op.drop_column("academic_resources", "description")
    op.drop_column("academic_resources", "title")

    op.drop_constraint("ck_courses_valid_credits", "courses", type_="check")
    op.drop_constraint("fk_courses_academic_year_id_academic_years", "courses", type_="foreignkey")
    op.drop_constraint(
        "fk_courses_degree_programme_id_degree_programmes", "courses", type_="foreignkey"
    )
    op.drop_column("courses", "is_demo_seed")
    op.drop_column("courses", "credits")
    op.drop_column("courses", "academic_year_id")
    op.drop_column("courses", "degree_programme_id")

    op.drop_constraint("ck_subjects_valid_credits", "subjects", type_="check")
    op.drop_column("subjects", "is_demo_seed")
    op.drop_column("subjects", "description")
    op.drop_column("subjects", "credits")

    op.drop_column("branches", "description")
    op.drop_column("branches", "department_name")

    op.drop_index("ix_colleges_state_type", table_name="colleges")
    op.drop_constraint("ck_colleges_valid_type", "colleges", type_="check")
    op.drop_column("colleges", "is_demo_seed")
    op.drop_column("colleges", "college_type")
    op.drop_column("colleges", "state")

    op.drop_constraint(
        "fk_student_profiles_academic_year_id_academic_years",
        "student_profiles",
        type_="foreignkey",
    )
    op.drop_constraint(
        "fk_student_profiles_degree_programme_id_degree_programmes",
        "student_profiles",
        type_="foreignkey",
    )
    op.drop_column("student_profiles", "academic_year_id")
    op.drop_column("student_profiles", "degree_programme_id")

    op.drop_table("academic_years")
    op.drop_table("degree_programmes")
