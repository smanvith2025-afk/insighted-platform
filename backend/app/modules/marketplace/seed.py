"""Idempotent starter lab equipment seed across the 3 sample colleges (Phase 8)."""

from __future__ import annotations

import asyncio
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import async_session_factory
from app.modules.academic.models import College
from app.modules.marketplace.models import LabAsset

_SAMPLE_LAB_ASSETS: list[dict[str, Any]] = [
    {
        "name": "Digital Storage Oscilloscope (Sample Lab Unit)",
        "category": "oscilloscope",
        "asset_type": "bench_instrument",
        "manufacturer": "Rigol",
        "model_number": "DS1054Z",
        "location": "ECE Block — Electronics Lab 204",
        "operating_condition": "operational",
        "maintenance_status": "clear",
        "usage_requirements": "Bring own probe tips if testing high-voltage rails; log usage after session.",
        "safety_prerequisites": [
            "Completed basic electrical safety briefing",
            "Verify ground reference before probing mains-powered circuits",
        ],
        "booking_restrictions": "Max 4 hours/week per student during lab exam weeks.",
        "max_weekly_hours_per_student": 4,
        "requires_approval": True,
        "specifications_json": {"bandwidth_mhz": 50, "channels": 4, "sample_rate": "1 GSa/s"},
    },
    {
        "name": "True-RMS Digital Multimeter Station (Sample)",
        "category": "multimeter",
        "asset_type": "bench_instrument",
        "manufacturer": "Fluke",
        "model_number": "17B+",
        "location": "EEE Block — Measurement Lab 108",
        "operating_condition": "operational",
        "maintenance_status": "clear",
        "usage_requirements": "Return test leads coiled to cabinet B2.",
        "safety_prerequisites": ["Check fuse continuity before current measurements"],
        "booking_restrictions": "Open to verified semester 2–8 students.",
        "max_weekly_hours_per_student": 6,
        "requires_approval": False,
        "specifications_json": {"cat_rating": "CAT III 600V", "true_rms": True},
    },
    {
        "name": "FDM 3D Printer Enclosure (Sample Lab Unit)",
        "category": "fabrication",
        "asset_type": "3d_printer",
        "manufacturer": "Prusa",
        "model_number": "MK4",
        "location": "ME Innovation MakerSpace — Bay 3",
        "operating_condition": "operational",
        "maintenance_status": "clear",
        "usage_requirements": "Submit sliced G-code for filament check prior to print start.",
        "safety_prerequisites": [
            "Hot-end burn hazard awareness acknowledged",
            "Do not open enclosure during ABS/PETG extrusion",
        ],
        "booking_restrictions": "Student supplies approved PLA/PETG filament.",
        "max_weekly_hours_per_student": 6,
        "requires_approval": True,
        "specifications_json": {"build_volume_mm": "250x210x220", "materials": ["PLA", "PETG"]},
    },
    {
        "name": "FPGA Prototyping Bench Kit (Sample)",
        "category": "embedded",
        "asset_type": "dev_kit",
        "manufacturer": "Digilent",
        "model_number": "Basys 3",
        "location": "CSE/ECE Digital Systems Lab 302",
        "operating_condition": "operational",
        "maintenance_status": "clear",
        "usage_requirements": "ESD wrist strap required at bench.",
        "safety_prerequisites": ["Wear ESD strap when handling exposed FPGA board"],
        "booking_restrictions": "Academic coursework & capstone teams only.",
        "max_weekly_hours_per_student": 8,
        "requires_approval": True,
        "specifications_json": {"fpga": "Artix-7", "toolchain": "Vivado"},
    },
]


async def seed_sample_lab_assets(db: AsyncSession) -> int:
    colleges = (await db.execute(select(College).order_by(College.name.asc()))).scalars().all()
    if not colleges:
        return 0
    created = 0
    for idx, spec in enumerate(_SAMPLE_LAB_ASSETS):
        college = colleges[idx % len(colleges)]
        name = str(spec["name"])
        exists = (
            await db.execute(
                select(LabAsset.id).where(LabAsset.college_id == college.id, LabAsset.name == name)
            )
        ).scalar_one_or_none()
        if exists is not None:
            continue
        db.add(
            LabAsset(
                college_id=college.id,
                name=name,
                category=str(spec["category"]),
                asset_type=str(spec["asset_type"]),
                manufacturer=str(spec["manufacturer"]),
                model_number=str(spec["model_number"]),
                location=str(spec["location"]),
                operating_condition=str(spec["operating_condition"]),
                maintenance_status=str(spec["maintenance_status"]),
                usage_requirements=str(spec["usage_requirements"]),
                safety_prerequisites=list(spec["safety_prerequisites"]),
                booking_restrictions=str(spec["booking_restrictions"]),
                max_weekly_hours_per_student=int(spec["max_weekly_hours_per_student"]),
                requires_approval=bool(spec["requires_approval"]),
                specifications_json=dict(spec["specifications_json"]),
                is_active=True,
            )
        )
        created += 1
    if created:
        await db.commit()
    return created


if __name__ == "__main__":
    async def _main() -> None:
        async with async_session_factory() as session:
            n = await seed_sample_lab_assets(session)
            print(f"seeded_lab_assets={n}")

    asyncio.run(_main())
