"""Idempotent CLI seed for clearly labeled sample Indian engineering college archetypes.

Run explicitly:
    python -m app.modules.academic.seed

IMPORTANT DATA INTEGRITY NOTICE:
All seeded college archetypes, courses, and resources set `is_demo_seed=True` and
`is_verified=False`. They represent illustrative Indian engineering curriculum
structures — NOT official verified university syllabi — and never overwrite real
non-demo administrative records.
"""

from __future__ import annotations

import asyncio
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import models as _models  # noqa: F401 - register all 51 table mappers for FKs
from app.core.database import async_session_factory, engine
from app.core.ids import new_uuid7
from app.modules.academic.models import (
    AcademicResource,
    AcademicYear,
    Branch,
    College,
    CollegeBranch,
    Course,
    DegreeProgramme,
    Semester,
    Subject,
)

DEFAULT_DEGREES: list[dict[str, Any]] = [
    {
        "code": "BE",
        "name": "Bachelor of Engineering",
        "duration_years": 4,
        "total_semesters": 8,
        "description": "4-year undergraduate engineering programme (8 semesters).",
    },
    {
        "code": "BTECH",
        "name": "Bachelor of Technology",
        "duration_years": 4,
        "total_semesters": 8,
        "description": "4-year undergraduate technology & engineering programme (8 semesters).",
    },
    {
        "code": "MTECH",
        "name": "Master of Technology",
        "duration_years": 2,
        "total_semesters": 4,
        "description": "2-year postgraduate engineering specialization (4 semesters).",
    },
    {
        "code": "BS",
        "name": "Bachelor of Science (Engineering)",
        "duration_years": 4,
        "total_semesters": 8,
        "description": "4-year interdisciplinary engineering science degree.",
    },
]

DEFAULT_YEARS: list[dict[str, Any]] = [
    {"label": "2025-26", "start_year": 2025, "end_year": 2026, "is_current": False},
    {"label": "2026-27", "start_year": 2026, "end_year": 2027, "is_current": True},
]

DEFAULT_BRANCHES: list[dict[str, str]] = [
    {
        "code": "CSE",
        "name": "Computer Science & Engineering",
        "department_name": "Dept. of Computer Science & Engineering",
        "description": "Algorithms, systems, software engineering, and computer architecture.",
    },
    {
        "code": "ISE",
        "name": "Information Science & Engineering",
        "department_name": "Dept. of Information Science & Engineering",
        "description": "Information systems, databases, networks, and full-stack engineering.",
    },
    {
        "code": "ECE",
        "name": "Electronics & Communication Engineering",
        "department_name": "Dept. of Electronics & Communication",
        "description": "Embedded systems, VLSI, signal processing, and communication networks.",
    },
    {
        "code": "EEE",
        "name": "Electrical & Electronics Engineering",
        "department_name": "Dept. of Electrical & Electronics",
        "description": "Power systems, electrical machines, control, and power electronics.",
    },
    {
        "code": "ME",
        "name": "Mechanical Engineering",
        "department_name": "Dept. of Mechanical Engineering",
        "description": "CAD/CAM, thermodynamics, manufacturing, and robotics.",
    },
    {
        "code": "CE",
        "name": "Civil Engineering",
        "department_name": "Dept. of Civil Engineering",
        "description": "Structural analysis, surveying, geotechnics, and construction tech.",
    },
    {
        "code": "CHE",
        "name": "Chemical Engineering",
        "department_name": "Dept. of Chemical Engineering",
        "description": "Process engineering, mass/heat transfer, and reaction kinetics.",
    },
    {
        "code": "AIML",
        "name": "Artificial Intelligence & Machine Learning",
        "department_name": "Dept. of AI & Machine Learning",
        "description": "Statistical ML, deep learning, NLP, and data engineering.",
    },
]

DEMO_COLLEGES: list[dict[str, Any]] = [
    {
        "name": "Autonomous Institute Sample — Bengaluru",
        "email_domain": "sample-auto-blr.edu.in",
        "university_system": "Sample Autonomous Model (Unverified)",
        "curriculum_version": "demo-2026-v1",
        "city": "Bengaluru",
        "state": "Karnataka",
        "college_type": "autonomous",
        "degree_code": "BE",
        "branches": ["CSE", "ISE", "ECE", "ME", "AIML"],
    },
    {
        "name": "State Technical University Sample — Chennai",
        "email_domain": "sample-state-chn.edu.in",
        "university_system": "Sample State Affiliated Model (Unverified)",
        "curriculum_version": "demo-2026-r1",
        "city": "Chennai",
        "state": "Tamil Nadu",
        "college_type": "state_university",
        "degree_code": "BE",
        "branches": ["CSE", "ECE", "EEE", "ME", "CE", "CHE"],
    },
    {
        "name": "National Institute Sample — Warangal",
        "email_domain": "sample-nit-wgl.edu.in",
        "university_system": "Sample National Institute Model (Unverified)",
        "curriculum_version": "demo-2026-nep",
        "city": "Warangal",
        "state": "Telangana",
        "college_type": "national_institute",
        "degree_code": "BTECH",
        "branches": ["CSE", "ECE", "EEE", "ME", "CE", "CHE", "AIML"],
    },
]

# Illustrative unverified sample courses mapped across college archetypes
DEMO_CURRICULUM_BY_BRANCH: dict[str, list[dict[str, Any]]] = {
    "CSE": [
        {
            "semester": 1,
            "code": "DEMO-CS101",
            "title": "Programming Fundamentals & Problem Solving",
            "category": "theory",
            "credits": "4.0",
            "resources": [
                (
                    "Introductory C & Python Problem Solving Reference (Sample)",
                    "textbook",
                    "recommended",
                    "Supports foundational loops, recursion, and algorithmic exercises in Sem 1.",
                ),
                (
                    "Development Laptop (16 GB RAM, SSD Recommended)",
                    "computing",
                    "mandatory",
                    "Needed for compiler toolchains, IDEs, Git, and container basics.",
                ),
            ],
        },
        {
            "semester": 3,
            "code": "DEMO-CS301",
            "title": "Data Structures & Algorithms Lab",
            "category": "lab",
            "credits": "3.0",
            "resources": [
                (
                    "Algorithms & Complexity Workbook (Sample)",
                    "textbook",
                    "recommended",
                    "Covers trees, graphs, dynamic programming, and asymptotic proofs.",
                ),
                (
                    "Lab Observation & Record Notebook",
                    "lab_manual",
                    "mandatory",
                    "Required for weekly DSA lab evaluation submissions.",
                ),
                (
                    "Scientific Calculator (Non-Programmable)",
                    "calculator",
                    "optional",
                    "Useful for discrete math and complexity estimation quizzes.",
                ),
            ],
        },
        {
            "semester": 4,
            "code": "DEMO-CS401",
            "title": "Operating Systems & Computer Networks",
            "category": "theory",
            "credits": "4.0",
            "resources": [
                (
                    "Linux Virtualization / WSL2 Environment",
                    "software",
                    "mandatory",
                    "Required for process scheduling, socket programming, and shell labs.",
                ),
                (
                    "Networking Packet Analyzer Guide (Sample)",
                    "lab_manual",
                    "optional",
                    "Illustrative walkthrough for TCP/UDP packet inspection exercises.",
                ),
            ],
        },
    ],
    "ECE": [
        {
            "semester": 3,
            "code": "DEMO-EC301",
            "title": "Digital Electronics & Microcontroller Lab",
            "category": "lab",
            "credits": "3.0",
            "resources": [
                (
                    "ESP32 / Arduino Starter Prototyping Kit (Sample)",
                    "electronics_kit",
                    "mandatory",
                    "Core board, USB data cable, breadboard, and jumper wires for lab demos.",
                ),
                (
                    "Digital Multimeter (CAT II Entry Grade)",
                    "tool",
                    "mandatory",
                    "Required to verify DC rails, continuity, and resistor networks safely.",
                ),
                (
                    "ESD-Safe Tweezers & Wire Stripper Set",
                    "tool",
                    "recommended",
                    "Speeds up breadboard wiring and protects CMOS pins.",
                ),
            ],
        },
        {
            "semester": 4,
            "code": "DEMO-EC401",
            "title": "Analog Circuits & Signals",
            "category": "theory",
            "credits": "4.0",
            "resources": [
                (
                    "Scientific Calculator (Complex-Number Capable)",
                    "calculator",
                    "mandatory",
                    "Needed for AC phasor, impedance, and bode-plot exam calculations.",
                ),
                (
                    "Circuit Simulation Tool Guide (Sample)",
                    "software",
                    "recommended",
                    "Supports SPICE transient/frequency sweeps before hardware assembly.",
                ),
            ],
        },
    ],
    "EEE": [
        {
            "semester": 3,
            "code": "DEMO-EE301",
            "title": "Electrical Circuits & Measurements Lab",
            "category": "lab",
            "credits": "3.0",
            "resources": [
                (
                    "Insulated Electrical Lab Coat & Safety Shoes",
                    "safety_gear",
                    "mandatory",
                    "Basic PPE expected for power & machines laboratory sessions.",
                ),
                (
                    "True-RMS Multimeter (CAT III Recommended)",
                    "tool",
                    "recommended",
                    "Measures AC RMS waveforms accurately during lab troubleshooting.",
                ),
            ],
        },
    ],
    "ME": [
        {
            "semester": 2,
            "code": "DEMO-ME201",
            "title": "Engineering Graphics & Workshop Practice",
            "category": "lab",
            "credits": "3.0",
            "resources": [
                (
                    "Cotton Workshop Apron & Safety Goggles",
                    "safety_gear",
                    "mandatory",
                    "Mandatory PPE for carpentry, fitting, and lathe machining labs.",
                ),
                (
                    "Engineering Drawing Mini-Drafter & Instruments",
                    "tool",
                    "mandatory",
                    "Required for orthographic and isometric sheet assignments.",
                ),
                (
                    "Vernier Caliper (Stainless Steel, 0.02 mm)",
                    "tool",
                    "recommended",
                    "Helps verify tolerances on workshop fitting jobs.",
                ),
            ],
        },
    ],
    "AIML": [
        {
            "semester": 5,
            "code": "DEMO-AI501",
            "title": "Machine Learning & Deep Learning Studio",
            "category": "project",
            "credits": "4.0",
            "resources": [
                (
                    "CUDA-Capable Laptop or Cloud GPU Notebook Access",
                    "computing",
                    "recommended",
                    "Accelerates model training labs; free cloud notebooks remain a budget option.",
                ),
                (
                    "Python ML Stack Reference (Sample)",
                    "textbook",
                    "recommended",
                    "Covers supervised learning, evaluation metrics, and overfitting controls.",
                ),
            ],
        },
    ],
    "ISE": [
        {
            "semester": 3,
            "code": "DEMO-IS301",
            "title": "Database Management Systems Lab",
            "category": "lab",
            "credits": "3.0",
            "resources": [
                (
                    "Relational Schema & SQL Lab Manual (Sample)",
                    "lab_manual",
                    "mandatory",
                    "Guides normalization, indexing, and transaction isolation exercises.",
                ),
                (
                    "Development Laptop (PostgreSQL Local Ready)",
                    "computing",
                    "mandatory",
                    "Supports local PostgreSQL/Docker database lab tasks.",
                ),
            ],
        },
    ],
    "CE": [
        {
            "semester": 3,
            "code": "DEMO-CE301",
            "title": "Surveying & Construction Materials Lab",
            "category": "lab",
            "credits": "3.0",
            "resources": [
                (
                    "Safety Helmet & High-Visibility Vest",
                    "safety_gear",
                    "mandatory",
                    "Required for outdoor field surveying practicals.",
                ),
                (
                    "Non-Programmable Scientific Calculator",
                    "calculator",
                    "mandatory",
                    "Essential for traverse, leveling, and structural load calculations.",
                ),
            ],
        },
    ],
    "CHE": [
        {
            "semester": 3,
            "code": "DEMO-CH301",
            "title": "Chemical Process & Safety Lab",
            "category": "lab",
            "credits": "3.0",
            "resources": [
                (
                    "Chemical Splash Goggles & Cotton Lab Coat",
                    "safety_gear",
                    "mandatory",
                    "Mandatory PPE for titration and unit-operations practicals.",
                ),
                (
                    "Lab Observation Notebook (Chemical Resistant Cover)",
                    "lab_manual",
                    "recommended",
                    "Records process observations and material-balance calculations.",
                ),
            ],
        },
    ],
}


async def run_seed(session: AsyncSession) -> dict[str, int]:
    stats = {
        "semesters_added": 0,
        "degrees_added": 0,
        "years_added": 0,
        "branches_added": 0,
        "colleges_added": 0,
        "subjects_added": 0,
        "courses_added": 0,
        "resources_added": 0,
    }

    # 1. Semesters 1..10
    for n in range(1, 11):
        exists = (
            await session.execute(select(Semester).where(Semester.number == n))
        ).scalar_one_or_none()
        if exists is None:
            session.add(Semester(number=n, label=f"Semester {n}"))
            stats["semesters_added"] += 1

    # 2. Degrees
    degree_map: dict[str, DegreeProgramme] = {}
    for d in DEFAULT_DEGREES:
        existing = (
            await session.execute(select(DegreeProgramme).where(DegreeProgramme.code == d["code"]))
        ).scalar_one_or_none()
        if existing is None:
            existing = DegreeProgramme(id=new_uuid7(), **d)
            session.add(existing)
            await session.flush()
            stats["degrees_added"] += 1
        degree_map[d["code"]] = existing

    # 3. Academic Years
    current_year_obj: AcademicYear | None = None
    for y in DEFAULT_YEARS:
        existing_year = (
            await session.execute(select(AcademicYear).where(AcademicYear.label == y["label"]))
        ).scalar_one_or_none()
        if existing_year is None:
            existing_year = AcademicYear(id=new_uuid7(), **y)
            session.add(existing_year)
            await session.flush()
            stats["years_added"] += 1
        if y["is_current"]:
            current_year_obj = existing_year

    # 4. Branches
    branch_map: dict[str, Branch] = {}
    for b in DEFAULT_BRANCHES:
        existing_branch = (
            await session.execute(select(Branch).where(Branch.code == b["code"]))
        ).scalar_one_or_none()
        if existing_branch is None:
            existing_branch = Branch(id=new_uuid7(), **b)
            session.add(existing_branch)
            await session.flush()
            stats["branches_added"] += 1
        branch_map[b["code"]] = existing_branch

    # 5. Three clearly labeled sample college archetypes (is_demo_seed=True, is_verified=False)
    for col_spec in DEMO_COLLEGES:
        existing_col = (
            await session.execute(
                select(College).where(
                    College.name == col_spec["name"],
                    College.city == col_spec["city"],
                )
            )
        ).scalar_one_or_none()
        if existing_col is None:
            existing_col = College(
                id=new_uuid7(),
                name=col_spec["name"],
                email_domain=col_spec["email_domain"],
                university_system=col_spec["university_system"],
                curriculum_version=col_spec["curriculum_version"],
                city=col_spec["city"],
                state=col_spec["state"],
                college_type=col_spec["college_type"],
                is_verified=False,
                is_demo_seed=True,
            )
            session.add(existing_col)
            await session.flush()
            stats["colleges_added"] += 1
        elif not existing_col.is_demo_seed:
            # Never overwrite real admin-curated college data
            continue

        deg_obj = degree_map[col_spec["degree_code"]]
        for br_code in col_spec["branches"]:
            branch_obj = branch_map[br_code]
            link_exists = (
                await session.execute(
                    select(CollegeBranch).where(
                        CollegeBranch.college_id == existing_col.id,
                        CollegeBranch.branch_id == branch_obj.id,
                    )
                )
            ).scalar_one_or_none()
            if link_exists is None:
                session.add(CollegeBranch(college_id=existing_col.id, branch_id=branch_obj.id))

            for c_spec in DEMO_CURRICULUM_BY_BRANCH.get(br_code, []):
                subj = (
                    await session.execute(
                        select(Subject).where(
                            func.upper(Subject.code) == c_spec["code"],
                            func.lower(Subject.title) == c_spec["title"].lower(),
                        )
                    )
                ).scalar_one_or_none()
                if subj is None:
                    subj = Subject(
                        id=new_uuid7(),
                        code=c_spec["code"],
                        title=c_spec["title"],
                        category=c_spec["category"],
                        credits=Decimal(c_spec["credits"]),
                        description="Illustrative sample subject (unverified demo curriculum).",
                        is_demo_seed=True,
                    )
                    session.add(subj)
                    await session.flush()
                    stats["subjects_added"] += 1

                course = (
                    await session.execute(
                        select(Course).where(
                            Course.college_id == existing_col.id,
                            Course.branch_id == branch_obj.id,
                            Course.semester_number == c_spec["semester"],
                            Course.subject_id == subj.id,
                            Course.curriculum_version == col_spec["curriculum_version"],
                        )
                    )
                ).scalar_one_or_none()
                if course is None:
                    course = Course(
                        id=new_uuid7(),
                        college_id=existing_col.id,
                        branch_id=branch_obj.id,
                        semester_number=c_spec["semester"],
                        subject_id=subj.id,
                        degree_programme_id=deg_obj.id,
                        academic_year_id=current_year_obj.id if current_year_obj else None,
                        credits=Decimal(c_spec["credits"]),
                        curriculum_version=col_spec["curriculum_version"],
                        is_demo_seed=True,
                    )
                    session.add(course)
                    await session.flush()
                    stats["courses_added"] += 1

                for title, category, req_level, rationale in c_spec["resources"]:
                    res_exists = (
                        await session.execute(
                            select(AcademicResource).where(
                                AcademicResource.course_id == course.id,
                                AcademicResource.title == title,
                            )
                        )
                    ).scalar_one_or_none()
                    if res_exists is None:
                        session.add(
                            AcademicResource(
                                id=new_uuid7(),
                                course_id=course.id,
                                title=title,
                                description="Illustrative sample resource entry (not a product listing).",
                                resource_category=category,
                                requirement_level=req_level,
                                academic_rationale=rationale,
                                metadata_json={"demo_archetype": True},
                                is_demo_seed=True,
                            )
                        )
                        stats["resources_added"] += 1

    await session.commit()
    return stats


async def _main() -> None:
    try:
        async with async_session_factory() as session:
            result = await run_seed(session)
            print("Seed complete (is_demo_seed=True, is_verified=False):", result)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(_main())
