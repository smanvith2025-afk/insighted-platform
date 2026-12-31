"""Laptop-aware deterministic identity resolution, evidence verification & conflict detection.

Extends Phase 4A `discovery/identity.py` without duplicating fingerprinting or matching logic.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.modules.discovery.identity import (
    build_candidate_identity,
    compute_sku_fingerprint,
    normalize_brand,
    normalize_model_number,
    sanitize_text,
    validate_and_normalize_gtin,
)
from app.modules.discovery.open_world.search_providers import DiscoveredCandidatePayload
from app.modules.discovery.open_world.source_trust import is_candidate_from_trusted_source

# Source hierarchy ranks (1 = strongest authoritative evidence, 6 = weakest).
EVIDENCE_HIERARCHY_RANK: dict[str, int] = {
    "manufacturer_official": 1,
    "open_spec_catalog": 2,
    "authorized_retailer": 3,
    "structured_json_ld": 3,
    "schema_org": 4,
    "opengraph": 5,
    "visible_dom": 5,
    "community_observation": 5,
    "llm_assisted": 6,
}

_RAM_VAL_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(gb|tb)", re.IGNORECASE)
_REFRESH_VAL_RE = re.compile(r"(\d{2,3})\s*hz", re.IGNORECASE)
_INCH_VAL_RE = re.compile(
    r'(?<!\d)(?<!\.)(\d{1,2}(?:\.\d{1,2})?)(?:\s*(?:inch|in|"|″))?(?!\d)', re.IGNORECASE
)
_BAT_VAL_RE = re.compile(r"(?<!\d)(\d{2,3}(?:\.\d+)?)\s*whr?\b", re.IGNORECASE)
_WEIGHT_VAL_RE = re.compile(r"(?<!\d)(\d+(?:\.\d{1,3})?)\s*(kg|g)\b", re.IGNORECASE)


def normalize_ram_spec(raw: str | None) -> str | None:
    if not raw:
        return None
    m = _RAM_VAL_RE.search(raw)
    if not m:
        return sanitize_text(raw, max_len=64) or None
    num = Decimal(m.group(1))
    if m.group(2).lower() == "tb":
        num *= Decimal("1024")
    return f"{int(num)}" if num == int(num) else str(num)


def normalize_storage_spec(raw: str | None) -> str | None:
    if not raw:
        return None
    m = _RAM_VAL_RE.search(raw)
    if not m:
        return sanitize_text(raw, max_len=64) or None
    num = Decimal(m.group(1))
    if m.group(2).lower() == "tb":
        num *= Decimal("1024")
    return f"{int(num)}" if num == int(num) else str(num)


def normalize_cpu_spec(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = sanitize_text(raw, max_len=120)
    cleaned = re.sub(r"\(R\)|\(TM\)|®|™", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip() or None


def normalize_gpu_spec(raw: str | None) -> str | None:
    if not raw:
        return None
    cleaned = sanitize_text(raw, max_len=120)
    cleaned = re.sub(r"\(R\)|\(TM\)|®|™", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip() or None


def normalize_display_inches(raw: str | None) -> str | None:
    if not raw:
        return None
    m = _INCH_VAL_RE.search(raw)
    if not m:
        return None
    num = Decimal(m.group(1))
    if not (Decimal("5.0") <= num <= Decimal("24.0")):
        return None
    return str(num.normalize())


def extract_laptop_differentiators(
    specs: dict[str, str],
    *,
    generation_year: int | None = None,
) -> dict[str, str]:
    """Build normalized hard differentiators preserving exact configuration distinctions."""
    diffs: dict[str, str] = {}
    if generation_year:
        diffs["generation_year"] = str(generation_year)
    if ram := normalize_ram_spec(specs.get("ram_gb")):
        diffs["ram_gb"] = ram
    if stor := normalize_storage_spec(specs.get("storage_gb")):
        diffs["storage_gb"] = stor
    if cpu := normalize_cpu_spec(specs.get("cpu")):
        diffs["cpu"] = cpu
    if gpu := normalize_gpu_spec(specs.get("gpu")):
        diffs["gpu"] = gpu
    if disp := normalize_display_inches(specs.get("display_inches")):
        diffs["display_inches"] = disp
    if panel := sanitize_text(specs.get("panel_type") or "", max_len=32):
        diffs["panel_type"] = panel.upper()
    if hz := sanitize_text(specs.get("refresh_hz") or "", max_len=24):
        diffs["refresh_hz"] = hz
    if os_val := sanitize_text(specs.get("os") or "", max_len=64):
        diffs["os"] = os_val
    return diffs


def parse_numeric_spec(attr_key: str, raw: str) -> tuple[Decimal | None, str | None]:
    """Extract numeric value + canonical unit for numeric laptop specifications."""
    if attr_key in {"ram_gb", "storage_gb"}:
        m = _RAM_VAL_RE.search(raw)
        if m:
            num = Decimal(m.group(1))
            if m.group(2).lower() == "tb":
                num *= Decimal("1024")
            return num.quantize(Decimal("0.01")), "GB"
    elif attr_key == "refresh_hz":
        m = _REFRESH_VAL_RE.search(raw)
        if m:
            return Decimal(m.group(1)), "Hz"
    elif attr_key == "display_inches":
        m = _INCH_VAL_RE.search(raw)
        if m:
            num = Decimal(m.group(1))
            if Decimal("5.0") <= num <= Decimal("24.0"):
                return num.quantize(Decimal("0.01")), "in"
    elif attr_key == "battery_wh":
        m = _BAT_VAL_RE.search(raw)
        if m:
            return Decimal(m.group(1)).quantize(Decimal("0.01")), "Wh"
    elif attr_key == "weight_kg":
        m = _WEIGHT_VAL_RE.search(raw)
        if m:
            num = Decimal(m.group(1))
            if m.group(2).lower() == "g":
                num = num / Decimal("1000")
            if Decimal("0.200") <= num <= Decimal("10.000"):
                return num.quantize(Decimal("0.001")), "kg"
    return None, None


@dataclass(frozen=True)
class CandidateResolution:
    lifecycle_state: str  # verified | quarantined | rejected
    verification_status: str  # verified | insufficient_evidence | rejected | conflicted
    failure_classification: str | None
    rejection_reason: str | None
    sku_fingerprint: str | None
    normalized_brand: str | None
    normalized_model: str | None
    normalized_sku: str | None
    normalized_gtin: str | None
    differentiators: dict[str, str]
    identity_priority_level: int  # 1..7 (0 = unresolved)
    evidence_items: list[dict[str, Any]] = field(default_factory=list)


def compute_evidence_dedup_hash(attr_key: str, original_source_value: str) -> str:
    """Hash attribute + normalized original value so copy-pasted text isn't double-counted."""
    norm = re.sub(r"\s+", " ", sanitize_text(original_source_value, max_len=500).lower()).strip()
    return hashlib.sha256(f"{attr_key.lower()}:{norm}".encode()).hexdigest()


def resolve_and_verify_candidate(candidate: DiscoveredCandidatePayload) -> CandidateResolution:
    """Apply 7-level identity priority + evidence checks before canonical integration."""
    title = sanitize_text(candidate.title, max_len=400)
    if not title or len(title) < 4:
        return CandidateResolution(
            lifecycle_state="rejected",
            verification_status="rejected",
            failure_classification="evidence_insufficient",
            rejection_reason="Candidate title missing or too short.",
            sku_fingerprint=None,
            normalized_brand=None,
            normalized_model=None,
            normalized_sku=None,
            normalized_gtin=None,
            differentiators={},
            identity_priority_level=0,
        )

    is_trusted, _trust_info = is_candidate_from_trusted_source(
        candidate.source_key,
        candidate.source_url,
        candidate.evidence_type,
    )
    if not is_trusted:
        return CandidateResolution(
            lifecycle_state="quarantined",
            verification_status="insufficient_evidence",
            failure_classification="untrusted_source",
            rejection_reason=(
                "Source is not an official brand or well-trusted specification/retail source."
            ),
            sku_fingerprint=None,
            normalized_brand=normalize_brand(candidate.brand),
            normalized_model=normalize_model_number(candidate.model_number),
            normalized_sku=normalize_model_number(candidate.sku),
            normalized_gtin=validate_and_normalize_gtin(candidate.gtin),
            differentiators=extract_laptop_differentiators(
                candidate.specifications,
                generation_year=candidate.generation_year,
            ),
            identity_priority_level=0,
        )

    diffs = extract_laptop_differentiators(
        candidate.specifications,
        generation_year=candidate.generation_year,
    )
    norm_brand = normalize_brand(candidate.brand)
    norm_sku = normalize_model_number(candidate.sku)
    norm_model = normalize_model_number(candidate.model_number)
    norm_gtin = validate_and_normalize_gtin(candidate.gtin)

    # Reuse Phase 4A identity builder
    _ = build_candidate_identity(
        raw_title=title,
        brand_name=candidate.brand,
        category_slug=candidate.category_slug,
        raw_mpn=norm_sku,
        raw_gtin=norm_gtin,
        raw_model_number=norm_model,
        region_code=candidate.region_code,
        differentiators=diffs,
    )

    # Exact 7-level identity priority
    priority = 0
    primary_id: str | None = None
    if norm_sku:
        priority = 1
        primary_id = norm_sku
    elif norm_model:
        priority = 2
        primary_id = norm_model
    elif norm_gtin:
        priority = 4
        primary_id = norm_gtin
    elif norm_brand and {"ram_gb", "storage_gb", "cpu"}.issubset(diffs.keys()):
        priority = 5
        primary_id = f"{norm_brand}:{title[:80]}"
    elif (
        norm_brand
        and candidate.family_slug
        and candidate.evidence_type in {"manufacturer_official", "open_spec_catalog", "authorized_retailer"}
        and len(candidate.specifications) >= 3
    ):
        # Preserve partial-ID configs from authoritative sources with explicit uncertain identity
        priority = 6
        primary_id = f"{candidate.family_slug}:{candidate.generation_year or 'gen'}:{title[:60]}"

    # Ambiguous family-only / incomplete config MUST be quarantined, NEVER auto-merged
    if primary_id is None:
        return CandidateResolution(
            lifecycle_state="quarantined",
            verification_status="insufficient_evidence",
            failure_classification="identity_ambiguous",
            rejection_reason=(
                "Missing exact SKU/MPN/GTIN and incomplete configuration differentiators "
                "(requires CPU+RAM+storage when no hard identifier exists)."
            ),
            sku_fingerprint=None,
            normalized_brand=norm_brand,
            normalized_model=norm_model,
            normalized_sku=norm_sku,
            normalized_gtin=norm_gtin,
            differentiators=diffs,
            identity_priority_level=7,
        )

    # Require at least 2 verified spec attributes OR hard identifier + >=1 spec/verified catalog source
    rank = EVIDENCE_HIERARCHY_RANK.get(candidate.evidence_type, 5)
    grade = "high" if rank <= 2 else ("medium" if rank <= 4 else "low")
    evidence_items: list[dict[str, Any]] = []
    for k, raw_v in sorted(candidate.specifications.items()):
        clean_raw = sanitize_text(str(raw_v), max_len=300)
        if not clean_raw:
            continue
        num_val, unit = parse_numeric_spec(k, clean_raw)
        norm_text = diffs.get(k) or clean_raw
        evidence_items.append(
            {
                "attr_key": k,
                "original_source_value": clean_raw,
                "normalized_value_text": norm_text if num_val is None else None,
                "normalized_value_numeric": num_val,
                "unit": unit,
                "evidence_type": candidate.evidence_type,
                "source_hierarchy_rank": rank,
                "content_dedup_hash": compute_evidence_dedup_hash(k, clean_raw),
                "verification_status": "verified" if rank <= 3 else "unverified",
                "confidence_grade": grade,
            }
        )

    if len(evidence_items) < 2 and rank > 2:
        return CandidateResolution(
            lifecycle_state="quarantined",
            verification_status="insufficient_evidence",
            failure_classification="evidence_insufficient",
            rejection_reason="Insufficient verifiable specification evidence to promote candidate.",
            sku_fingerprint=None,
            normalized_brand=norm_brand,
            normalized_model=norm_model,
            normalized_sku=norm_sku,
            normalized_gtin=norm_gtin,
            differentiators=diffs,
            identity_priority_level=priority,
            evidence_items=evidence_items,
        )

    # Enforce LLM cannot self-verify a product without deterministic evidence
    if candidate.evidence_type == "llm_assisted":
        return CandidateResolution(
            lifecycle_state="quarantined",
            verification_status="insufficient_evidence",
            failure_classification="evidence_insufficient",
            rejection_reason="LLM-assisted extraction alone cannot verify a canonical product.",
            sku_fingerprint=None,
            normalized_brand=norm_brand,
            normalized_model=norm_model,
            normalized_sku=norm_sku,
            normalized_gtin=norm_gtin,
            differentiators=diffs,
            identity_priority_level=priority,
            evidence_items=evidence_items,
        )

    fp = compute_sku_fingerprint(
        category_family=candidate.category_slug or "laptops-workstations",
        brand_name=norm_brand,
        primary_id=primary_id,
        differentiators=diffs,
        region_code=candidate.region_code,
    )

    return CandidateResolution(
        lifecycle_state="verified",
        verification_status="verified",
        failure_classification=None,
        rejection_reason=None,
        sku_fingerprint=fp,
        normalized_brand=norm_brand,
        normalized_model=norm_model,
        normalized_sku=norm_sku,
        normalized_gtin=norm_gtin,
        differentiators=diffs,
        identity_priority_level=priority,
        evidence_items=evidence_items,
    )
