"""Phase 6 tests for S7 deterministic engineering hardware/software compatibility solver."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from app.modules.compatibility.profiles import SOFTWARE_PROFILES
from app.modules.compatibility.solver import (
    evaluate_electrical_pair,
    evaluate_hardware_against_software,
)


def test_solidworks_os_arch_and_ram_hard_constraints() -> None:
    prof = SOFTWARE_PROFILES["solidworks-2024"]

    # Compatible Windows x86_64 workstation
    ok = evaluate_hardware_against_software(
        {
            "os": "Windows 11 Pro 64-bit",
            "cpu": "Intel Core i7-13700H",
            "ram_gb": "32 GB",
            "storage_gb": "1 TB",
            "gpu": "NVIDIA RTX 2000 Ada",
        },
        prof,
    )
    assert ok.verdict == "compatible"
    assert ok.score == 100

    # macOS Apple Silicon MUST be incompatible
    mac = evaluate_hardware_against_software(
        {
            "os": "macOS Sonoma",
            "cpu": "Apple M3 Pro",
            "ram_gb": "36 GB",
            "storage_gb": "1 TB",
            "gpu": "Apple M3 Pro 18-core GPU",
        },
        prof,
    )
    assert mac.verdict == "incompatible"
    assert any(c.rule_id == "os_support" and c.status == "fail" for c in mac.checks)
    assert any(c.rule_id == "arch_support" and c.status == "fail" for c in mac.checks)

    # Low RAM (8GB < 16GB) MUST be incompatible
    low_ram = evaluate_hardware_against_software(
        {
            "os": "Windows 11",
            "cpu": "Intel Core i5-1340P",
            "ram_gb": "8 GB",
            "storage_gb": "512 GB",
            "gpu": "RTX 4050",
        },
        prof,
    )
    assert low_ram.verdict == "incompatible"


def test_pytorch_cuda_never_assumes_marketing_name_equals_cuda() -> None:
    prof = SOFTWARE_PROFILES["pytorch-cuda-12"]

    # Generic "NVIDIA GeForce Graphics" without verified SKU MUST be insufficient_evidence
    vague = evaluate_hardware_against_software(
        {
            "os": "Ubuntu 24.04",
            "cpu": "Intel Core Ultra 7 155H",
            "ram_gb": "32 GB",
            "storage_gb": "1 TB",
            "gpu": "NVIDIA GeForce Graphics",
        },
        prof,
    )
    assert vague.verdict == "insufficient_evidence"
    assert "cuda_compute_capability" in vague.missing_specs

    # Known AMD Radeon GPU MUST be incompatible with CUDA 12
    amd = evaluate_hardware_against_software(
        {
            "os": "Linux",
            "cpu": "AMD Ryzen 7 7840HS",
            "ram_gb": "32 GB",
            "storage_gb": "1 TB",
            "gpu": "AMD Radeon 780M",
        },
        prof,
    )
    assert amd.verdict == "incompatible"

    # Verified RTX 4060 Laptop GPU meets CUDA CC 8.9 >= 7.0 & 8GB >= 6GB VRAM
    rtx = evaluate_hardware_against_software(
        {
            "os": "Windows 11",
            "cpu": "Intel Core i7-14700HX",
            "ram_gb": "32 GB",
            "storage_gb": "1 TB",
            "gpu": "NVIDIA GeForce RTX 4060",
        },
        prof,
    )
    assert rtx.verdict == "compatible"


def test_missing_specs_return_insufficient_evidence() -> None:
    res = evaluate_hardware_against_software({}, SOFTWARE_PROFILES["matlab-r2024b"])
    assert res.verdict == "insufficient_evidence"
    assert res.score is None
    assert "os" in res.missing_specs
    assert "ram_gb" in res.missing_specs


def test_electrical_logic_level_and_current_mismatch_injects_accessories() -> None:
    mismatch = evaluate_electrical_pair(
        source_name="Arduino Uno R3",
        source_logic_v=5.0,
        target_name="ESP32-WROOM-32",
        target_logic_v=3.3,
        source_max_ma=50,
        target_draw_ma=240,
    )
    assert mismatch["verdict"] == "compatible_with_limitations"
    assert len(mismatch["required_accessories"]) == 2
    assert any("logic-level shifter" in a.lower() for a in mismatch["required_accessories"])
    assert any("power supply" in a.lower() for a in mismatch["required_accessories"])

    missing = evaluate_electrical_pair(
        source_name="Unknown MCU",
        source_logic_v=None,
        target_name="Sensor X",
        target_logic_v=3.3,
    )
    assert missing["verdict"] == "insufficient_evidence"


@pytest.mark.asyncio
async def test_compatibility_api_endpoints(client: AsyncClient) -> None:
    sw = await client.get("/api/v1/compatibility/software")
    assert sw.status_code == 200
    assert len(sw.json()["data"]) >= 10

    ev = await client.post(
        "/api/v1/compatibility/evaluate-variant",
        json={
            "software_slugs": ["matlab-r2024b", "solidworks-2024"],
            "override_specs": {
                "os": "Windows 11",
                "cpu": "Intel Core Ultra 7 155H",
                "ram_gb": "16 GB",
                "storage_gb": "512 GB",
                "gpu": "Intel Arc Graphics",
            },
        },
    )
    assert ev.status_code == 200
    data = ev.json()["data"]
    assert data["overall_verdict"] == "compatible_with_limitations"

    hw = await client.post(
        "/api/v1/compatibility/evaluate-hardware-pair",
        json={
            "source_name": "Arduino Mega",
            "source_logic_v": 5.0,
            "target_name": "BMP280",
            "target_logic_v": 3.3,
        },
    )
    assert hw.status_code == 200
    assert hw.json()["data"]["verdict"] == "compatible_with_limitations"
