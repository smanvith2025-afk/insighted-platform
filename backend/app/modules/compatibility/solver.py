"""Deterministic S7 engineering compatibility rule solver & unit normalizer."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from app.modules.compatibility.profiles import KNOWN_NVIDIA_CUDA_CC, SoftwareProfile

CompatibilityVerdict = Literal[
    "compatible",
    "compatible_with_limitations",
    "incompatible",
    "insufficient_evidence",
]


@dataclass(frozen=True)
class RuleCheckResult:
    rule_id: str
    severity: Literal["hard", "soft"]
    status: Literal["pass", "warn", "fail", "unknown"]
    measured_value: str | None
    required_value: str
    explanation: str


@dataclass(frozen=True)
class CompatibilityEvaluation:
    software_slug: str
    software_name: str
    software_version: str
    verdict: CompatibilityVerdict
    score: int | None
    checks: list[RuleCheckResult] = field(default_factory=list)
    missing_specs: list[str] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    provenance_note: str = ""


def parse_storage_gb(raw: str | None) -> float | None:
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*(tb|gb|mb)\b", raw.lower())
    if not m:
        return None
    num = float(m.group(1))
    unit = m.group(2)
    if unit == "tb":
        return num * 1024.0
    if unit == "mb":
        return num / 1024.0
    return num


def parse_ram_gb(raw: str | None) -> float | None:
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*gb\b", raw.lower())
    if m:
        return float(m.group(1))
    m_bare = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*", raw)
    return float(m_bare.group(1)) if m_bare else None


def normalize_os(raw: str | None) -> str | None:
    if not raw:
        return None
    low = raw.lower()
    if "windows" in low or "win11" in low or "win10" in low:
        return "windows"
    if "macos" in low or "mac os" in low or "apple" in low or "darwin" in low:
        return "macos"
    if "ubuntu" in low or "linux" in low or "fedora" in low or "debian" in low:
        return "linux"
    if "chromeos" in low or "chrome os" in low:
        return "chromeos"
    return None


def infer_arch(cpu_raw: str | None, os_raw: str | None) -> str | None:
    blob = f"{cpu_raw or ''} {os_raw or ''}".lower()
    if not blob.strip():
        return None
    if any(k in blob for k in ("apple m1", "apple m2", "apple m3", "apple m4", "snapdragon", "arm64", "aarch64")):
        return "arm64"
    if any(k in blob for k in ("intel", "core i", "core ultra", "xeon", "ryzen", "amd", "x86_64", "x64")):
        return "x86_64"
    return None


def resolve_cuda_info(
    gpu_raw: str | None,
    vram_raw: str | None = None,
) -> tuple[bool | None, float | None, float | None]:
    """Return `(is_cuda_capable, compute_capability, vram_gb)` without guessing unknown GPUs."""
    if not gpu_raw:
        return None, None, parse_ram_gb(vram_raw)
    low = gpu_raw.lower()
    vram_gb = parse_ram_gb(vram_raw)

    # Known non-NVIDIA GPUs are definitely NOT CUDA-capable
    non_nvidia = ("iris", "uhd", "radeon", "rx ", "apple", "m1", "m2", "m3", "m4", "adreno", "arc ")
    if any(k in low for k in non_nvidia) and not any(
        k in low for k in ("nvidia", "geforce", "rtx", "gtx")
    ):
        return False, None, vram_gb

    for key, (cc, default_vram) in KNOWN_NVIDIA_CUDA_CC.items():
        if key in low:
            return True, cc, vram_gb if vram_gb is not None else float(default_vram)

    # Generic "NVIDIA" or "GeForce" without an explicitly verified SKU returns unknown CC!
    if "nvidia" in low or "geforce" in low:
        return None, None, vram_gb
    return None, None, vram_gb


def evaluate_hardware_against_software(
    specs: dict[str, Any],
    profile: SoftwareProfile,
) -> CompatibilityEvaluation:
    """Deterministically evaluate normalized hardware specs against one software profile."""
    checks: list[RuleCheckResult] = []
    missing: list[str] = []
    limitations: list[str] = []

    raw_ram = str(specs.get("ram_gb") or specs.get("ram") or "")
    raw_storage = str(specs.get("storage_gb") or specs.get("storage") or "")
    raw_os = str(specs.get("os") or specs.get("operating_system") or "")
    raw_cpu = str(specs.get("cpu") or specs.get("processor") or "")
    raw_gpu = str(specs.get("gpu") or specs.get("graphics") or "")
    raw_vram = str(specs.get("vram_gb") or "")

    ram_gb = parse_ram_gb(raw_ram)
    storage_gb = parse_storage_gb(raw_storage)
    norm_os = normalize_os(raw_os)
    arch = infer_arch(raw_cpu, raw_os)
    is_discrete_gpu = (
        None
        if not raw_gpu
        else any(
            k in raw_gpu.lower()
            for k in ("rtx", "gtx", "quadro", "radeon rx", "radeon pro", "rx ", "nvidia", "discrete")
        )
    )

    # 1. OS compatibility (hard)
    if norm_os is None:
        missing.append("os")
        checks.append(
            RuleCheckResult(
                "os_support", "hard", "unknown", None, ", ".join(profile.os_supported),
                "Operating system specification is missing; cannot verify OS compatibility.",
            )
        )
    elif norm_os not in profile.os_supported:
        checks.append(
            RuleCheckResult(
                "os_support", "hard", "fail", norm_os, ", ".join(profile.os_supported),
                f"{profile.name} {profile.version} does not natively support {norm_os}.",
            )
        )
    else:
        checks.append(
            RuleCheckResult(
                "os_support", "hard", "pass", norm_os, ", ".join(profile.os_supported),
                f"Operating system ({norm_os}) is supported.",
            )
        )

    # 2. CPU Architecture (hard)
    if arch is None:
        missing.append("cpu_architecture")
        checks.append(
            RuleCheckResult(
                "arch_support", "hard", "unknown", None, ", ".join(profile.arch_supported),
                "CPU architecture could not be verified from available specifications.",
            )
        )
    elif arch not in profile.arch_supported:
        checks.append(
            RuleCheckResult(
                "arch_support",
                "hard",
                "fail",
                arch,
                ", ".join(profile.arch_supported),
                (
                    f"{profile.name} {profile.version} requires "
                    f"{'/'.join(profile.arch_supported)}; {arch} is unsupported."
                ),
            )
        )
    else:
        checks.append(
            RuleCheckResult(
                "arch_support", "hard", "pass", arch, ", ".join(profile.arch_supported),
                f"CPU architecture ({arch}) is supported.",
            )
        )

    # 3. RAM (hard min + soft recommended)
    if ram_gb is None:
        missing.append("ram_gb")
        checks.append(
            RuleCheckResult(
                "ram_min", "hard", "unknown", None, f">= {profile.min_ram_gb} GB",
                "Installed RAM is missing; cannot confirm memory eligibility.",
            )
        )
    elif ram_gb < profile.min_ram_gb:
        checks.append(
            RuleCheckResult(
                "ram_min", "hard", "fail", f"{ram_gb:g} GB", f">= {profile.min_ram_gb} GB",
                f"RAM ({ram_gb:g} GB) is below minimum requirement ({profile.min_ram_gb} GB).",
            )
        )
    elif ram_gb < profile.recommended_ram_gb:
        limitations.append(
            f"RAM meets minimum ({profile.min_ram_gb} GB) but is below "
            f"recommended ({profile.recommended_ram_gb} GB)."
        )
        checks.append(
            RuleCheckResult(
                "ram_min",
                "soft",
                "warn",
                f"{ram_gb:g} GB",
                f">= {profile.recommended_ram_gb} GB recommended",
                (
                    f"Meets minimum {profile.min_ram_gb} GB RAM; "
                    f"{profile.recommended_ram_gb} GB recommended for large projects."
                ),
            )
        )
    else:
        checks.append(
            RuleCheckResult(
                "ram_min", "hard", "pass", f"{ram_gb:g} GB", f">= {profile.recommended_ram_gb} GB recommended",
                f"RAM ({ram_gb:g} GB) meets recommended requirement.",
            )
        )

    # 4. Storage (hard min + soft recommended)
    if storage_gb is None:
        missing.append("storage_gb")
        checks.append(
            RuleCheckResult(
                "storage_min", "hard", "unknown", None, f">= {profile.min_storage_gb} GB",
                "Storage capacity is missing.",
            )
        )
    elif storage_gb < profile.min_storage_gb:
        checks.append(
            RuleCheckResult(
                "storage_min", "hard", "fail", f"{storage_gb:g} GB", f">= {profile.min_storage_gb} GB",
                f"Storage ({storage_gb:g} GB) is below minimum ({profile.min_storage_gb} GB).",
            )
        )
    elif storage_gb < profile.recommended_storage_gb:
        limitations.append(f"Storage is below recommended {profile.recommended_storage_gb} GB.")
        checks.append(
            RuleCheckResult(
                "storage_min",
                "soft",
                "warn",
                f"{storage_gb:g} GB",
                f">= {profile.recommended_storage_gb} GB rec.",
                f"Meets minimum {profile.min_storage_gb} GB storage; more headroom recommended.",
            )
        )
    else:
        checks.append(
            RuleCheckResult(
                "storage_min",
                "hard",
                "pass",
                f"{storage_gb:g} GB",
                f">= {profile.recommended_storage_gb} GB rec.",
                f"Storage ({storage_gb:g} GB) meets recommended requirement.",
            )
        )

    # 5. Discrete GPU & CUDA compute capability (never assume marketing name implies CUDA!)
    if profile.requires_cuda:
        cuda_ok, cuda_cc, vram_gb = resolve_cuda_info(raw_gpu, raw_vram)
        if cuda_ok is False:
            checks.append(
                RuleCheckResult(
                    "cuda_support", "hard", "fail", raw_gpu or None,
                    f"NVIDIA CUDA CC >= {profile.min_cuda_compute_capability}",
                    f"GPU '{raw_gpu}' does not support NVIDIA CUDA required by {profile.name}.",
                )
            )
        elif cuda_ok is None or cuda_cc is None:
            missing.append("cuda_compute_capability")
            checks.append(
                RuleCheckResult(
                    "cuda_support", "hard", "unknown", raw_gpu or None,
                    f"NVIDIA CUDA CC >= {profile.min_cuda_compute_capability}",
                    "GPU model alone does not confirm CUDA compute capability; verify exact GPU SKU.",
                )
            )
        elif profile.min_cuda_compute_capability and cuda_cc < profile.min_cuda_compute_capability:
            checks.append(
                RuleCheckResult(
                    "cuda_support", "hard", "fail", f"{raw_gpu} (CC {cuda_cc})",
                    f"CC >= {profile.min_cuda_compute_capability}",
                    f"CUDA compute capability {cuda_cc} is below required {profile.min_cuda_compute_capability}.",
                )
            )
        else:
            checks.append(
                RuleCheckResult(
                    "cuda_support", "hard", "pass", f"{raw_gpu} (CC {cuda_cc})",
                    f"CC >= {profile.min_cuda_compute_capability}",
                    f"Verified NVIDIA CUDA compute capability {cuda_cc}.",
                )
            )

        if profile.min_vram_gb is not None:
            if vram_gb is None:
                missing.append("vram_gb")
                checks.append(
                    RuleCheckResult(
                        "vram_min", "hard", "unknown", None, f">= {profile.min_vram_gb} GB VRAM",
                        "GPU VRAM is unspecified.",
                    )
                )
            elif vram_gb < profile.min_vram_gb:
                checks.append(
                    RuleCheckResult(
                        "vram_min", "hard", "fail", f"{vram_gb:g} GB", f">= {profile.min_vram_gb} GB VRAM",
                        f"VRAM ({vram_gb:g} GB) is below minimum ({profile.min_vram_gb} GB).",
                    )
                )
            else:
                checks.append(
                    RuleCheckResult(
                        "vram_min", "hard", "pass", f"{vram_gb:g} GB", f">= {profile.min_vram_gb} GB VRAM",
                        f"VRAM ({vram_gb:g} GB) meets requirement.",
                    )
                )
    elif profile.requires_discrete_gpu:
        if is_discrete_gpu is None:
            missing.append("gpu")
            checks.append(
                RuleCheckResult(
                    "discrete_gpu", "hard", "unknown", None, "Dedicated GPU",
                    "GPU specification is missing.",
                )
            )
        elif not is_discrete_gpu:
            limitations.append("Integrated graphics only; dedicated GPU recommended for 3D/CAD stability.")
            checks.append(
                RuleCheckResult(
                    "discrete_gpu", "soft", "warn", raw_gpu, "Dedicated GPU",
                    "Integrated graphics detected; performance and viewport certification are limited.",
                )
            )
        else:
            checks.append(
                RuleCheckResult(
                    "discrete_gpu", "hard", "pass", raw_gpu, "Dedicated GPU",
                    f"Dedicated GPU detected ({raw_gpu}).",
                )
            )

    # Determine exact 4-state verdict
    has_hard_fail = any(c.severity == "hard" and c.status == "fail" for c in checks)
    has_unknown = any(c.status == "unknown" for c in checks)
    has_warn = any(c.status == "warn" for c in checks)

    if has_hard_fail:
        verdict: CompatibilityVerdict = "incompatible"
    elif has_unknown:
        verdict = "insufficient_evidence"
    elif has_warn:
        verdict = "compatible_with_limitations"
    else:
        verdict = "compatible"

    known_checks = [c for c in checks if c.status != "unknown"]
    if not known_checks:
        score: int | None = None
    else:
        pts = sum(1.0 if c.status == "pass" else 0.65 if c.status == "warn" else 0.0 for c in known_checks)
        score = int(round((pts / len(known_checks)) * 100))

    limitations.extend(profile.extra_notes)
    return CompatibilityEvaluation(
        software_slug=profile.slug,
        software_name=profile.name,
        software_version=profile.version,
        verdict=verdict,
        score=score,
        checks=checks,
        missing_specs=sorted(set(missing)),
        limitations=limitations,
        provenance_note=profile.provenance_note,
    )


def evaluate_electrical_pair(
    *,
    source_name: str,
    source_logic_v: float | None,
    target_name: str,
    target_logic_v: float | None,
    source_max_ma: float | None = None,
    target_draw_ma: float | None = None,
) -> dict[str, Any]:
    """Deterministic electrical compatibility check with auto-accessory injection."""
    issues: list[str] = []
    required_accessories: list[str] = []

    if source_logic_v is None or target_logic_v is None:
        return {
            "verdict": "insufficient_evidence",
            "source_name": source_name,
            "target_name": target_name,
            "issues": ["Logic voltage missing on one or both components."],
            "required_accessories": [],
        }

    if abs(source_logic_v - target_logic_v) > 0.2:
        issues.append(
            f"Logic-level mismatch: {source_name} operates at {source_logic_v:g}V while "
            f"{target_name} operates at {target_logic_v:g}V."
        )
        required_accessories.append(
            f"Bidirectional logic-level shifter ({min(source_logic_v, target_logic_v):g}V <-> "
            f"{max(source_logic_v, target_logic_v):g}V)"
        )

    if source_max_ma is not None and target_draw_ma is not None and target_draw_ma > source_max_ma:
        issues.append(
            f"Current budget exceeded: {target_name} draws {target_draw_ma:g} mA, exceeding "
            f"{source_name}'s {source_max_ma:g} mA limit."
        )
        required_accessories.append("External regulated power supply with common ground")

    verdict: CompatibilityVerdict = "compatible_with_limitations" if required_accessories else "compatible"
    return {
        "verdict": verdict,
        "source_name": source_name,
        "target_name": target_name,
        "issues": issues,
        "required_accessories": required_accessories,
    }
