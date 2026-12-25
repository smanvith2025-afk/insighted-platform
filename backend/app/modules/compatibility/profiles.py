"""Versioned engineering software & hardware requirement profiles for S7 Compatibility Solver.

Every threshold states its official vendor basis / provenance note so students can distinguish
documented vendor requirements from heuristic guidelines. Never claim CUDA or OS compatibility
from a GPU/CPU marketing name alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class SoftwareProfile:
    slug: str
    name: str
    version: str
    branch_tags: tuple[str, ...]
    os_supported: tuple[str, ...]
    arch_supported: tuple[str, ...]
    min_ram_gb: int
    recommended_ram_gb: int
    min_storage_gb: int
    recommended_storage_gb: int
    min_cpu_cores: int | None = None
    requires_discrete_gpu: bool = False
    requires_cuda: bool = False
    min_cuda_compute_capability: float | None = None
    min_vram_gb: int | None = None
    supports_apple_silicon_native: bool = True
    virtualization_required: bool = False
    provenance_note: str = ""
    extra_notes: tuple[str, ...] = field(default_factory=tuple)


SOFTWARE_PROFILES: dict[str, SoftwareProfile] = {
    "solidworks-2024": SoftwareProfile(
        slug="solidworks-2024",
        name="Dassault SOLIDWORKS",
        version="2024",
        branch_tags=("ME", "AE", "CE", "ROBOTICS"),
        os_supported=("windows",),
        arch_supported=("x86_64",),
        min_ram_gb=16,
        recommended_ram_gb=32,
        min_storage_gb=256,
        recommended_storage_gb=512,
        min_cpu_cores=4,
        requires_discrete_gpu=True,
        min_vram_gb=4,
        supports_apple_silicon_native=False,
        provenance_note=(
            "SOLIDWORKS 2024 official system requirements "
            "(Windows 10/11 64-bit x86_64, SSD, certified GPU)."
        ),
        extra_notes=("No native macOS or Linux support; ARM64 Windows is unsupported.",),
    ),
    "matlab-r2024b": SoftwareProfile(
        slug="matlab-r2024b",
        name="MathWorks MATLAB",
        version="R2024b",
        branch_tags=("CSE", "ECE", "EEE", "ME", "CE", "DATA"),
        os_supported=("windows", "linux", "macos"),
        arch_supported=("x86_64", "arm64"),
        min_ram_gb=8,
        recommended_ram_gb=16,
        min_storage_gb=256,
        recommended_storage_gb=512,
        min_cpu_cores=4,
        supports_apple_silicon_native=True,
        provenance_note=(
            "MathWorks R2024b platform requirements "
            "(Windows/macOS/Linux; 8 GB min, 16 GB recommended with Simulink)."
        ),
        extra_notes=("Parallel Computing Toolbox GPU acceleration requires CUDA-capable NVIDIA GPU.",),
    ),
    "ansys-student-2024": SoftwareProfile(
        slug="ansys-student-2024",
        name="ANSYS Student (Workbench / Fluent)",
        version="2024 R2",
        branch_tags=("ME", "AE", "CE"),
        os_supported=("windows",),
        arch_supported=("x86_64",),
        min_ram_gb=16,
        recommended_ram_gb=32,
        min_storage_gb=512,
        recommended_storage_gb=1024,
        min_cpu_cores=4,
        requires_discrete_gpu=True,
        min_vram_gb=4,
        supports_apple_silicon_native=False,
        provenance_note=(
            "ANSYS Student 2024 R2 documented baseline "
            "(Windows 64-bit x86_64; >=16 GB RAM for meshing)."
        ),
    ),
    "autocad-2025": SoftwareProfile(
        slug="autocad-2025",
        name="Autodesk AutoCAD",
        version="2025",
        branch_tags=("CE", "ME", "ARCH"),
        os_supported=("windows", "macos"),
        arch_supported=("x86_64", "arm64"),
        min_ram_gb=8,
        recommended_ram_gb=32,
        min_storage_gb=256,
        recommended_storage_gb=512,
        min_cpu_cores=4,
        min_vram_gb=2,
        supports_apple_silicon_native=True,
        provenance_note=(
            "Autodesk AutoCAD 2025 system requirements "
            "(Windows 64-bit / macOS; 8 GB min, 32 GB recommended for 3D)."
        ),
    ),
    "pytorch-cuda-12": SoftwareProfile(
        slug="pytorch-cuda-12",
        name="PyTorch (CUDA 12.x Local Training)",
        version="2.4 / CUDA 12.1+",
        branch_tags=("CSE", "AI", "DATA", "ECE"),
        os_supported=("linux", "windows"),
        arch_supported=("x86_64",),
        min_ram_gb=16,
        recommended_ram_gb=32,
        min_storage_gb=512,
        recommended_storage_gb=1024,
        requires_discrete_gpu=True,
        requires_cuda=True,
        min_cuda_compute_capability=7.0,
        min_vram_gb=6,
        supports_apple_silicon_native=False,
        provenance_note=(
            "PyTorch CUDA 12.x binaries require NVIDIA GPU with compute "
            "capability >= 7.0 (Volta/Turing/Ampere/Ada)."
        ),
        extra_notes=("Apple Silicon uses MPS backend instead of CUDA; AMD ROCm is Linux-only.",),
    ),
    "docker-kubernetes-dev": SoftwareProfile(
        slug="docker-kubernetes-dev",
        name="Docker Desktop + Local Kubernetes",
        version="2025",
        branch_tags=("CSE", "IT", "DATA"),
        os_supported=("windows", "linux", "macos"),
        arch_supported=("x86_64", "arm64"),
        min_ram_gb=16,
        recommended_ram_gb=32,
        min_storage_gb=256,
        recommended_storage_gb=512,
        min_cpu_cores=4,
        virtualization_required=True,
        supports_apple_silicon_native=True,
        provenance_note=(
            "Docker Desktop requires hardware virtualization (VT-x/AMD-V/Apple Virtualization) "
            "and >=16 GB for multi-container dev."
        ),
    ),
    "vivado-2024": SoftwareProfile(
        slug="vivado-2024",
        name="AMD Xilinx Vivado Design Suite",
        version="2024.1",
        branch_tags=("ECE", "EEE"),
        os_supported=("windows", "linux"),
        arch_supported=("x86_64",),
        min_ram_gb=16,
        recommended_ram_gb=32,
        min_storage_gb=512,
        recommended_storage_gb=1024,
        min_cpu_cores=4,
        supports_apple_silicon_native=False,
        provenance_note=(
            "AMD Vivado 2024.1 release notes (Windows/Linux x86_64 only; "
            "~100 GB disk footprint for device families)."
        ),
    ),
    "kicad-8": SoftwareProfile(
        slug="kicad-8",
        name="KiCad EDA",
        version="8.0",
        branch_tags=("ECE", "EEE", "ROBOTICS"),
        os_supported=("windows", "linux", "macos"),
        arch_supported=("x86_64", "arm64"),
        min_ram_gb=8,
        recommended_ram_gb=16,
        min_storage_gb=128,
        recommended_storage_gb=256,
        supports_apple_silicon_native=True,
        provenance_note="KiCad 8.0 documented requirements (OpenGL 2.1+ across Windows, Linux, macOS).",
    ),
    "arduino-ide-2": SoftwareProfile(
        slug="arduino-ide-2",
        name="Arduino IDE",
        version="2.3",
        branch_tags=("ECE", "EEE", "ME", "ROBOTICS", "CSE"),
        os_supported=("windows", "linux", "macos"),
        arch_supported=("x86_64", "arm64"),
        min_ram_gb=4,
        recommended_ram_gb=8,
        min_storage_gb=64,
        recommended_storage_gb=128,
        supports_apple_silicon_native=True,
        provenance_note=(
            "Arduino IDE 2.x lightweight requirements; "
            "requires USB-A or USB-C adapter for dev boards."
        ),
    ),
    "blender-4-2": SoftwareProfile(
        slug="blender-4-2",
        name="Blender 3D",
        version="4.2 LTS",
        branch_tags=("ME", "ARCH", "DESIGN", "CSE"),
        os_supported=("windows", "linux", "macos"),
        arch_supported=("x86_64", "arm64"),
        min_ram_gb=8,
        recommended_ram_gb=32,
        min_storage_gb=256,
        recommended_storage_gb=512,
        min_cpu_cores=4,
        min_vram_gb=4,
        supports_apple_silicon_native=True,
        provenance_note=(
            "Blender 4.2 LTS requirements (8 GB min, 32 GB recommended; "
            "dedicated GPU strongly improves Cycles)."
        ),
    ),
}

# Verified NVIDIA CUDA compute capabilities for explicit allowlist matching (never guess unknown GPUs).
KNOWN_NVIDIA_CUDA_CC: dict[str, tuple[float, int]] = {
    "rtx 4090": (8.9, 16),
    "rtx 4080": (8.9, 12),
    "rtx 4070": (8.9, 8),
    "rtx 4060": (8.9, 8),
    "rtx 4050": (8.9, 6),
    "rtx 3080": (8.6, 16),
    "rtx 3070": (8.6, 8),
    "rtx 3060": (8.6, 6),
    "rtx 3050": (8.6, 4),
    "rtx 2060": (7.5, 6),
    "rtx 2050": (8.6, 4),
    "gtx 1650": (7.5, 4),
    "rtx a2000": (8.6, 4),
    "rtx a3000": (8.6, 6),
    "rtx 2000 ada": (8.9, 8),
    "rtx 3000 ada": (8.9, 8),
}


def profile_to_dict(p: SoftwareProfile) -> dict[str, Any]:
    return {
        "slug": p.slug,
        "name": p.name,
        "version": p.version,
        "branch_tags": list(p.branch_tags),
        "os_supported": list(p.os_supported),
        "arch_supported": list(p.arch_supported),
        "min_ram_gb": p.min_ram_gb,
        "recommended_ram_gb": p.recommended_ram_gb,
        "min_storage_gb": p.min_storage_gb,
        "recommended_storage_gb": p.recommended_storage_gb,
        "min_cpu_cores": p.min_cpu_cores,
        "requires_discrete_gpu": p.requires_discrete_gpu,
        "requires_cuda": p.requires_cuda,
        "min_cuda_compute_capability": p.min_cuda_compute_capability,
        "min_vram_gb": p.min_vram_gb,
        "supports_apple_silicon_native": p.supports_apple_silicon_native,
        "virtualization_required": p.virtualization_required,
        "provenance_note": p.provenance_note,
        "extra_notes": list(p.extra_notes),
    }
