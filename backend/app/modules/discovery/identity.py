"""Deterministic product identity normalization, SHA-256 fingerprinting, and conflict detection.

Zero probabilistic/LLM merging:
- Auto-match (`exact_match`) ONLY on verified hard identifiers + zero hard conflicts +
  zero missing/one-sided hard differentiators.
- Sibling-variant conflicts do not block an unambiguous exact match against another sibling.
- Hard conflicts (`incompatible_variant`), incomplete differentiators, and name-only matches
  (`probable_match`, `insufficient_evidence`) are always quarantined.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
_WS_RE = re.compile(r"\s+")
_FLUFF_WORDS_RE = re.compile(
    r"\b(?:original|genuine|best\s*seller|new\s*launch|combo\s*offer|"
    r"free\s*shipping|with\s*warranty|official\s*warranty|latest\s*model)\b",
    re.IGNORECASE,
)
_TB_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*tb$", re.IGNORECASE)
_GB_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*gb$", re.IGNORECASE)
_MB_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*mb$", re.IGNORECASE)
_MM_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*mm$", re.IGNORECASE)
_INCH_RE = re.compile(r'^(\d+(?:\.\d+)?)\s*(?:inch|inches|in|")$', re.IGNORECASE)
_SLUG_RE = re.compile(r"[^a-z0-9]+")

# Hard differentiator keys whose mismatch OR one-sided omission forbids auto-merging.
HARD_DIFFERENTIATOR_KEYS: frozenset[str] = frozenset(
    {
        "ram_gb",
        "storage_gb",
        "gpu",
        "cpu",
        "display_inches",
        "os",
        "edition",
        "print_region",
        "binding",
        "flash_mb",
        "psram_mb",
        "voltage",
        "revision",
        "package",
        "pin_count",
        "jaw_mm",
        "programmable",
        "model_suffix",
        "bom_count",
        "safety_rating",
        "true_rms",
        "wattage_w",
        "diameter_mm",
        "weight_kg",
    }
)


def sanitize_text(value: str, *, max_len: int = 500) -> str:
    """Strip HTML tags and Unicode control/format chars, collapsing whitespace."""
    cleaned = value
    # Iteratively strip tags to prevent nested-tag smuggling (e.g. `<<b></b>b>`).
    for _ in range(8):
        updated = _HTML_TAG_RE.sub(" ", cleaned)
        if updated == cleaned:
            break
        cleaned = updated
    cleaned = "".join(ch for ch in cleaned if unicodedata.category(ch) not in {"Cc", "Cf"})
    cleaned = _WS_RE.sub(" ", cleaned).strip()
    return cleaned[:max_len]


def slugify(value: str, *, max_len: int = 160) -> str:
    """Generate a deterministic URL-safe lowercase slug."""
    cleaned = _SLUG_RE.sub("-", sanitize_text(value, max_len=300).lower()).strip("-")
    return cleaned[:max_len]


def normalize_brand(brand_name: str | None) -> str | None:
    """Normalize brand name for deterministic identity comparison."""
    if not brand_name:
        return None
    cleaned = sanitize_text(brand_name, max_len=160).lower()
    return cleaned or None


def normalize_region(region_code: str | None) -> str:
    """Normalize region code (default IN)."""
    if not region_code:
        return "IN"
    cleaned = re.sub(r"[^A-Za-z0-9]", "", region_code.strip()).upper()
    return cleaned[:16] or "IN"


def normalize_mpn(mpn: str | None) -> str | None:
    """Normalize Manufacturer Part Number while preserving meaningful hyphens/suffixes."""
    if not mpn:
        return None
    cleaned = sanitize_text(mpn, max_len=120).upper()
    cleaned = re.sub(r"\s+", "", cleaned)
    cleaned = cleaned.strip("-_/")
    return cleaned if len(cleaned) >= 2 else None


def normalize_model_number(model: str | None) -> str | None:
    """Normalize OEM model number preserving variant suffixes."""
    if not model:
        return None
    cleaned = sanitize_text(model, max_len=120).upper()
    cleaned = re.sub(r"\s+", "-", cleaned).strip("-")
    return cleaned if len(cleaned) >= 2 else None


def _isbn13_check_digit(first12: str) -> str:
    total = sum(int(ch) * (1 if idx % 2 == 0 else 3) for idx, ch in enumerate(first12))
    return str((10 - (total % 10)) % 10)


def validate_and_normalize_isbn13(raw: str | None) -> str | None:
    """Validate ISBN-10/ISBN-13 and return canonical 13-digit ISBN-13, or None if invalid."""
    if not raw:
        return None
    cleaned = re.sub(r"[\s\-]", "", raw.strip().upper())
    if len(cleaned) == 10 and re.fullmatch(r"\d{9}[\dX]", cleaned):
        weighted = sum((10 - idx) * (10 if ch == "X" else int(ch)) for idx, ch in enumerate(cleaned))
        if weighted % 11 != 0:
            return None
        prefix12 = f"978{cleaned[:9]}"
        return f"{prefix12}{_isbn13_check_digit(prefix12)}"
    if len(cleaned) == 13 and cleaned.isdigit() and cleaned.startswith(("978", "979")):
        expected = _isbn13_check_digit(cleaned[:12])
        if cleaned[12] != expected:
            return None
        return cleaned
    return None


def validate_and_normalize_gtin(raw: str | None) -> str | None:
    """Validate GS1 check digit for EAN-8 / UPC-12 / EAN-13 / GTIN-14."""
    if not raw:
        return None
    digits = re.sub(r"[\s\-]", "", raw.strip())
    if not digits.isdigit() or len(digits) not in {8, 12, 13, 14}:
        return None
    body = digits[:-1]
    check = int(digits[-1])
    total = 0
    for idx, ch in enumerate(reversed(body)):
        total += int(ch) * (3 if idx % 2 == 0 else 1)
    expected = (10 - (total % 10)) % 10
    if check != expected:
        return None
    return digits


def _normalize_scalar(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    text = sanitize_text(str(value), max_len=120).lower()
    m_tb = _TB_RE.match(text)
    if m_tb:
        gb = float(m_tb.group(1)) * 1024.0
        return f"{int(gb) if gb.is_integer() else gb:g}gb"
    m_gb = _GB_RE.match(text)
    if m_gb:
        val = float(m_gb.group(1))
        return f"{int(val) if val.is_integer() else val:g}gb"
    m_mb = _MB_RE.match(text)
    if m_mb:
        val = float(m_mb.group(1))
        return f"{int(val) if val.is_integer() else val:g}mb"
    m_mm = _MM_RE.match(text)
    if m_mm:
        val = float(m_mm.group(1))
        return f"{int(val) if val.is_integer() else val:g}mm"
    m_in = _INCH_RE.match(text)
    if m_in:
        val = round(float(m_in.group(1)), 1)
        return f"{val:g}in"
    return text


def normalize_differentiators(diffs: dict[str, Any] | None) -> dict[str, str]:
    """Normalize category differentiators with deterministic keys and unit conversions."""
    if not diffs:
        return {}
    normalized: dict[str, str] = {}
    for raw_key, raw_val in diffs.items():
        if raw_val is None:
            continue
        key = _SLUG_RE.sub("_", str(raw_key).strip().lower()).strip("_")
        if not key:
            continue
        norm_val = _normalize_scalar(raw_val)
        if norm_val:
            normalized[key] = norm_val
    return dict(sorted(normalized.items()))


def compute_sku_fingerprint(
    *,
    category_family: str,
    brand_name: str | None,
    primary_id: str | None,
    differentiators: dict[str, Any] | None = None,
    region_code: str = "IN",
) -> str:
    """Compute deterministic SHA-256 `sku_fingerprint` for a canonical variant.

    Raises ValueError when `primary_id` is missing or blank so insufficient identity
    evidence can never collide on a shared placeholder fingerprint.
    """
    raw_id = sanitize_text(primary_id or "", max_len=160)
    if not raw_id:
        raise ValueError("primary_id is required for deterministic sku_fingerprint generation.")
    norm_cat = slugify(category_family, max_len=80) or "general"
    norm_brand = normalize_brand(brand_name) or "unbranded"
    norm_id = raw_id.upper().replace(" ", "-")
    norm_diffs = normalize_differentiators(differentiators)
    diff_part = ";".join(f"{k}={v}" for k, v in norm_diffs.items())
    norm_region = normalize_region(region_code)
    canonical = f"{norm_cat}|{norm_brand}|{norm_id}|{diff_part}|{norm_region}"
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def compute_payload_hash(payload: dict[str, Any]) -> str:
    """Compute deterministic SHA-256 hash over normalized candidate JSON."""
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def clean_title_for_similarity(title: str) -> str:
    """Strip HTML and retail marketing fluff prior to lexical similarity comparison."""
    cleaned = sanitize_text(title, max_len=300)
    cleaned = _FLUFF_WORDS_RE.sub(" ", cleaned)
    cleaned = re.sub(r"[^a-zA-Z0-9\s\-\.]", " ", cleaned)
    return _WS_RE.sub(" ", cleaned).strip().lower()


def char_trigram_similarity(a: str, b: str) -> float:
    """Pure-Python character trigram Jaccard similarity (aligned with pg_trgm semantics)."""
    sa = clean_title_for_similarity(a)
    sb = clean_title_for_similarity(b)
    if not sa or not sb:
        return 0.0
    if sa == sb:
        return 1.0
    pad_a = f"  {sa} "
    pad_b = f"  {sb} "
    tri_a = {pad_a[i : i + 3] for i in range(len(pad_a) - 2)}
    tri_b = {pad_b[i : i + 3] for i in range(len(pad_b) - 2)}
    if not tri_a or not tri_b:
        return 0.0
    return len(tri_a & tri_b) / len(tri_a | tri_b)


def detect_differentiator_conflicts(
    incoming: dict[str, str],
    existing: dict[str, str],
) -> list[dict[str, str]]:
    """Return hard variant differentiator value mismatches on keys present on both sides."""
    conflicts: list[dict[str, str]] = []
    shared_keys = sorted(set(incoming.keys()) & set(existing.keys()))
    for key in shared_keys:
        if key not in HARD_DIFFERENTIATOR_KEYS:
            continue
        if incoming[key] != existing[key]:
            conflicts.append(
                {
                    "field": key,
                    "incoming": incoming[key],
                    "existing": existing[key],
                }
            )
    return conflicts


def detect_incomplete_differentiators(
    incoming: dict[str, str],
    existing: dict[str, str],
) -> list[dict[str, str | None]]:
    """Return hard differentiator keys present on ONLY one side (unknown != compatible)."""
    gaps: list[dict[str, str | None]] = []
    only_incoming = set(incoming.keys()) - set(existing.keys())
    only_existing = set(existing.keys()) - set(incoming.keys())
    for key in sorted((only_incoming | only_existing) & HARD_DIFFERENTIATOR_KEYS):
        gaps.append(
            {
                "field": key,
                "incoming": incoming.get(key),
                "existing": existing.get(key),
            }
        )
    return gaps


@dataclass(frozen=True)
class CandidateIdentity:
    """Normalized identity payload extracted from an external candidate record."""

    raw_title: str
    brand_name: str | None
    category_slug: str | None
    mpn: str | None
    isbn13: str | None
    gtin: str | None
    model_number: str | None
    region_code: str
    differentiators: dict[str, str]
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class ExistingVariantSnapshot:
    """Lightweight read-only snapshot of an existing canonical variant."""

    variant_id: str
    product_title: str
    category_slug: str
    brand_name: str | None
    sku_fingerprint: str
    mpn_or_isbn: str | None
    gtin: str | None
    model_number: str | None
    region_code: str
    differentiators: dict[str, str]
    product_id: str | None = None


@dataclass(frozen=True)
class MatchDecision:
    """Result of deterministic 5-tier product identity evaluation."""

    classification: str  # exact_match | probable_match | incompatible_variant | insufficient_evidence
    mapping_status: str  # exact_match | probable_match | quarantined | insufficient_evidence
    canonical_variant_id: str | None
    candidate_variant_id: str | None
    confidence: Decimal
    signals: dict[str, Any]
    conflicts: list[dict[str, str]]


def build_candidate_identity(
    *,
    raw_title: str,
    brand_name: str | None = None,
    category_slug: str | None = None,
    raw_mpn: str | None = None,
    raw_isbn: str | None = None,
    raw_gtin: str | None = None,
    raw_model_number: str | None = None,
    region_code: str = "IN",
    differentiators: dict[str, Any] | None = None,
) -> CandidateIdentity:
    """Sanitize and deterministically normalize all identity fields, recording validation warnings."""
    warnings: list[str] = []
    isbn13: str | None = None
    if raw_isbn:
        isbn13 = validate_and_normalize_isbn13(raw_isbn)
        if isbn13 is None:
            warnings.append("invalid_isbn_check_digit")

    gtin: str | None = None
    if raw_gtin:
        gtin = validate_and_normalize_gtin(raw_gtin)
        if gtin is None:
            warnings.append("invalid_gtin_check_digit")

    return CandidateIdentity(
        raw_title=sanitize_text(raw_title, max_len=500),
        brand_name=sanitize_text(brand_name, max_len=160) if brand_name else None,
        category_slug=slugify(category_slug, max_len=120) if category_slug else None,
        mpn=normalize_mpn(raw_mpn),
        isbn13=isbn13,
        gtin=gtin,
        model_number=normalize_model_number(raw_model_number),
        region_code=normalize_region(region_code),
        differentiators=normalize_differentiators(differentiators),
        warnings=warnings,
    )


def _is_sibling_variant(winner: ExistingVariantSnapshot, other: ExistingVariantSnapshot) -> bool:
    """Return True when `other` belongs to the same parent product as `winner`."""
    if winner.product_id and other.product_id:
        return winner.product_id == other.product_id
    w_brand = normalize_brand(winner.brand_name)
    o_brand = normalize_brand(other.brand_name)
    if w_brand and o_brand and w_brand == o_brand:
        if (
            winner.model_number
            and other.model_number
            and normalize_model_number(winner.model_number) == normalize_model_number(other.model_number)
        ):
            return True
        if clean_title_for_similarity(winner.product_title) == clean_title_for_similarity(other.product_title):
            return True
    return False


def evaluate_candidate_match(
    candidate: CandidateIdentity,
    existing_variants: list[ExistingVariantSnapshot],
    *,
    probable_threshold: float = 0.72,
) -> MatchDecision:
    """Deterministically classify a candidate against existing canonical variants.

    - Never merges solely by name similarity.
    - Never merges on hard identifier, region, category, or differentiator conflicts.
    - Never merges when hard differentiators are missing/one-sided (unknown != compatible).
    - Sibling-variant conflicts do not block a unique exact match against another sibling.
    """
    cand_brand = normalize_brand(candidate.brand_name)
    primary_id = candidate.isbn13 or candidate.mpn or candidate.model_number or candidate.gtin
    computed_fp = (
        compute_sku_fingerprint(
            category_family=candidate.category_slug or "general",
            brand_name=candidate.brand_name,
            primary_id=primary_id,
            differentiators=candidate.differentiators,
            region_code=candidate.region_code,
        )
        if primary_id
        else None
    )

    exact_compatible: list[tuple[ExistingVariantSnapshot, list[str]]] = []
    hard_incomplete: list[tuple[ExistingVariantSnapshot, list[dict[str, str | None]], list[str]]] = []
    hard_conflicts: list[tuple[ExistingVariantSnapshot, list[dict[str, str]], list[str]]] = []

    for snap in existing_variants:
        matched_signals: list[str] = []
        id_conflicts: list[dict[str, str]] = []
        snap_brand = normalize_brand(snap.brand_name)
        brand_ok = bool(cand_brand and snap_brand and cand_brand == snap_brand)
        norm_snap_diffs = normalize_differentiators(snap.differentiators)

        if computed_fp and computed_fp == snap.sku_fingerprint:
            matched_signals.append("sku_fingerprint")

        if candidate.isbn13 and snap.mpn_or_isbn:
            snap_isbn = validate_and_normalize_isbn13(snap.mpn_or_isbn)
            if snap_isbn:
                if candidate.isbn13 == snap_isbn:
                    matched_signals.append("isbn13")
                elif brand_ok and char_trigram_similarity(candidate.raw_title, snap.product_title) >= 0.65:
                    id_conflicts.append({"field": "isbn13", "incoming": candidate.isbn13, "existing": snap_isbn})

        if candidate.gtin and snap.gtin:
            if candidate.gtin == snap.gtin:
                matched_signals.append("gtin")
            elif (candidate.mpn and snap.mpn_or_isbn and candidate.mpn == normalize_mpn(snap.mpn_or_isbn)) or (
                candidate.model_number
                and snap.model_number
                and candidate.model_number == normalize_model_number(snap.model_number)
            ):
                id_conflicts.append({"field": "gtin", "incoming": candidate.gtin, "existing": snap.gtin})

        if candidate.mpn and snap.mpn_or_isbn and brand_ok and candidate.mpn == normalize_mpn(snap.mpn_or_isbn):
            matched_signals.append("brand_mpn")

        if (
            candidate.model_number
            and snap.model_number
            and brand_ok
            and candidate.model_number == normalize_model_number(snap.model_number)
        ):
            matched_signals.append("brand_model_number")

        if not matched_signals and not id_conflicts:
            continue

        # Cross-category conflict guard (F-05)
        cat_conflicts: list[dict[str, str]] = []
        if candidate.category_slug and snap.category_slug and candidate.category_slug != snap.category_slug:
            cat_conflicts.append(
                {
                    "field": "category_slug",
                    "incoming": candidate.category_slug,
                    "existing": snap.category_slug,
                }
            )

        # Region conflict guard applied uniformly to ALL hard matches incl. GTIN (F-05)
        region_conflicts: list[dict[str, str]] = []
        if matched_signals and normalize_region(candidate.region_code) != normalize_region(snap.region_code):
            region_conflicts.append(
                {
                    "field": "region_code",
                    "incoming": normalize_region(candidate.region_code),
                    "existing": normalize_region(snap.region_code),
                }
            )

        diff_conflicts = detect_differentiator_conflicts(candidate.differentiators, norm_snap_diffs)
        all_conflicts = id_conflicts + cat_conflicts + region_conflicts + diff_conflicts

        if all_conflicts:
            hard_conflicts.append((snap, all_conflicts, matched_signals))
            continue

        # Missing or one-sided hard differentiators MUST quarantine (F-01)
        incomplete_diffs = detect_incomplete_differentiators(candidate.differentiators, norm_snap_diffs)
        if incomplete_diffs:
            hard_incomplete.append((snap, incomplete_diffs, matched_signals))
        else:
            exact_compatible.append((snap, matched_signals))

    # Ambiguous multi-variant exact match -> quarantine rather than picking arbitrarily.
    if len(exact_compatible) > 1:
        return MatchDecision(
            classification="incompatible_variant",
            mapping_status="quarantined",
            canonical_variant_id=None,
            candidate_variant_id=exact_compatible[0][0].variant_id,
            confidence=Decimal("0.600"),
            signals={
                "reason": "ambiguous_multiple_hard_matches",
                "matched_variant_ids": [m[0].variant_id for m in exact_compatible],
                "warnings": candidate.warnings,
            },
            conflicts=[],
        )

    # Single unambiguous exact compatible match.
    # Sibling-variant conflicts (e.g., 16GB candidate vs 8GB sibling) do NOT block this match!
    if len(exact_compatible) == 1:
        winner, signals = exact_compatible[0]
        non_sibling_conflicts = [(s, c, sig) for s, c, sig in hard_conflicts if not _is_sibling_variant(winner, s)]
        if not non_sibling_conflicts:
            ignored_siblings = [s.variant_id for s, _, _ in hard_conflicts if _is_sibling_variant(winner, s)]
            return MatchDecision(
                classification="exact_match",
                mapping_status="exact_match",
                canonical_variant_id=winner.variant_id,
                candidate_variant_id=winner.variant_id,
                confidence=Decimal("1.000"),
                signals={
                    "matched_signals": signals,
                    "computed_sku_fingerprint": computed_fp,
                    "ignored_sibling_conflict_ids": ignored_siblings,
                    "warnings": candidate.warnings,
                },
                conflicts=[],
            )
        # Conflict against a distinct non-sibling product must still quarantine.
        c_snap, c_list, c_sigs = non_sibling_conflicts[0]
        return MatchDecision(
            classification="incompatible_variant",
            mapping_status="quarantined",
            canonical_variant_id=None,
            candidate_variant_id=c_snap.variant_id,
            confidence=Decimal("0.200"),
            signals={
                "reason": "non_sibling_hard_conflict",
                "matched_signals": c_sigs,
                "exact_candidate_id": winner.variant_id,
                "conflicts": c_list,
                "warnings": candidate.warnings,
            },
            conflicts=c_list,
        )

    # Hard-ID matched but missing/one-sided hard differentiators -> quarantine (never auto-merge).
    if hard_incomplete:
        snap, gaps, matched_signals = hard_incomplete[0]
        return MatchDecision(
            classification="insufficient_evidence",
            mapping_status="quarantined",
            canonical_variant_id=None,
            candidate_variant_id=snap.variant_id,
            confidence=Decimal("0.550"),
            signals={
                "reason": "incomplete_variant_differentiators",
                "matched_signals": matched_signals,
                "missing_or_onesided_differentiators": gaps,
                "warnings": candidate.warnings,
            },
            conflicts=[],
        )

    # Any hard conflict -> quarantine & preserve conflicting evidence; NEVER merge.
    if hard_conflicts:
        snap, conflicts, matched_signals = hard_conflicts[0]
        return MatchDecision(
            classification="incompatible_variant",
            mapping_status="quarantined",
            canonical_variant_id=None,
            candidate_variant_id=snap.variant_id,
            confidence=Decimal("0.200"),
            signals={
                "reason": "hard_identifier_or_variant_conflict",
                "matched_signals": matched_signals,
                "conflicts": conflicts,
                "warnings": candidate.warnings,
            },
            conflicts=conflicts,
        )

    # Tier 2: Lexical / brand similarity (NEVER auto-merged; always quarantined).
    best_snap: ExistingVariantSnapshot | None = None
    best_sim = 0.0
    for snap in existing_variants:
        snap_brand = normalize_brand(snap.brand_name)
        if not (cand_brand and snap_brand and cand_brand == snap_brand):
            continue
        norm_snap_diffs = normalize_differentiators(snap.differentiators)
        diff_conflicts = detect_differentiator_conflicts(candidate.differentiators, norm_snap_diffs)
        sim = char_trigram_similarity(candidate.raw_title, snap.product_title)
        if diff_conflicts and sim >= probable_threshold:
            return MatchDecision(
                classification="incompatible_variant",
                mapping_status="quarantined",
                canonical_variant_id=None,
                candidate_variant_id=snap.variant_id,
                confidence=Decimal("0.250"),
                signals={
                    "reason": "similar_title_with_variant_conflict",
                    "title_similarity": round(sim, 3),
                    "conflicts": diff_conflicts,
                    "warnings": candidate.warnings,
                },
                conflicts=diff_conflicts,
            )
        if sim > best_sim:
            best_sim = sim
            best_snap = snap

    if best_snap is not None and best_sim >= probable_threshold:
        return MatchDecision(
            classification="probable_match",
            mapping_status="probable_match",
            canonical_variant_id=None,
            candidate_variant_id=best_snap.variant_id,
            confidence=Decimal(f"{min(0.899, round(best_sim, 3)):.3f}"),
            signals={
                "reason": "brand_and_title_similarity_without_hard_id",
                "title_similarity": round(best_sim, 3),
                "warnings": candidate.warnings,
            },
            conflicts=[],
        )

    return MatchDecision(
        classification="insufficient_evidence",
        mapping_status="insufficient_evidence",
        canonical_variant_id=None,
        candidate_variant_id=best_snap.variant_id if best_snap and best_sim >= 0.4 else None,
        confidence=Decimal(f"{round(best_sim, 3):.3f}"),
        signals={
            "reason": "insufficient_identity_evidence",
            "title_similarity": round(best_sim, 3),
            "warnings": candidate.warnings,
        },
        conflicts=[],
    )
