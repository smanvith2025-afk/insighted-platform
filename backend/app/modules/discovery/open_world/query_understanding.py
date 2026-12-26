"""Query understanding for Open-World Product Discovery (extends Phase 4A query_parser).

Extracts brand, family, model/SKU, unrestricted INR budgets (incl. "2 lakhs", "2L", "2.5 lakh",
"₹1,45,000", "250000"), multi-label use cases, feature preferences, laptop hardware specs,
exclusions, and targeted search phrases. Zero LLM calls required.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from app.modules.discovery.identity import normalize_model_number, sanitize_text
from app.modules.discovery.query_parser import parse_search_query

_BRAND_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ASUS", ("asus", "rog", "zephyrus", "tuf gaming", "vivobook", "zenbook", "proart")),
    ("Lenovo", ("lenovo", "thinkpad", "ideapad", "legion", "loq", "yoga")),
    ("HP", ("hp", "hewlett", "pavilion", "envy", "spectre", "omen", "victus", "elitebook", "zbook", "probook")),
    ("Dell", ("dell", "xps", "inspiron", "latitude", "alienware", "precision", "vostro")),
    ("Acer", ("acer", "predator", "nitro", "swift", "aspire", "travelmate")),
    ("MSI", ("msi", "katana", "stealth", "raider", "titan", "cyborg", "modern", "prestige", "creator")),
    ("Apple", ("apple", "macbook", "macbook air", "macbook pro")),
    ("Samsung", ("samsung", "galaxy book")),
    ("LG", ("lg gram", "lg")),
    ("Microsoft", ("microsoft surface", "surface laptop", "surface pro", "surface studio")),
    ("Gigabyte", ("gigabyte", "aorus", "aero")),
)

_FAMILY_PATTERNS: tuple[str, ...] = (
    "rog zephyrus g16", "rog zephyrus g14", "rog strix scar", "rog strix g16", "rog strix g18",
    "tuf gaming a15", "tuf gaming f15", "zenbook s 14", "zenbook 14 oled", "vivobook s 15",
    "vivobook 16x", "proart p16", "thinkpad x1 carbon", "thinkpad p16", "thinkpad p14s",
    "thinkpad t14", "thinkpad e14", "legion pro 7i", "legion pro 5i", "legion slim 5", "loq 15",
    "ideapad slim 5", "yoga pro 9i", "omen transcend 14", "omen 16", "victus 15", "victus 16",
    "spectre x360", "zbook fury", "pavilion plus", "xps 16", "xps 14", "xps 13", "alienware m16",
    "alienware x16", "precision 5690", "inspiron 14 plus", "predator helios 16",
    "predator helios neo 16", "nitro v 15", "swift go 14", "swift x 14", "aspire 5", "titan 18 hx",
    "raider ge78", "stealth 16", "katana 15", "cyborg 15", "macbook pro 16", "macbook pro 14",
    "macbook air 15", "macbook air 13", "galaxy book4 ultra", "galaxy book4 pro", "lg gram 16",
    "lg gram 17", "surface laptop studio 2", "surface laptop 7", "aorus 16x", "aero 16",
)

# Unrestricted INR amount parser supporting "2 lakhs", "2L", "2.5 lakh", "₹1,45,000", "250000"
_INR_TOKEN = (
    r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)(?![.\d])\s*"
    r"(lakh|lakhs|lac|lacs|l|k)?\b(?!\s*(?:kg|g|gb|tb|hz|wh|whr|inch|in|w|nits|mm|cm)\b)"
)
_RANGE_RE = re.compile(rf"\bbetween\s*{_INR_TOKEN}\s*(?:and|to|-)\s*{_INR_TOKEN}", re.IGNORECASE)
_UNDER_RE = re.compile(
    rf"\b(?:under|below|less\s+than|max|upto|up\s+to|within|budget(?:\s+of)?)\s*{_INR_TOKEN}",
    re.IGNORECASE,
)
_OVER_RE = re.compile(rf"\b(?:above|over|min|at\s+least|starting)\s*{_INR_TOKEN}", re.IGNORECASE)

_SKU_RE = re.compile(
    r"\b([A-Z]{2,5}\d{2,4}[A-Z0-9]*-[A-Z0-9]{3,10}|\d{2}[A-Z]{2}\d{4}[A-Z]{2}|"
    r"[A-Z0-9]{4,8}-[A-Z0-9]{3,8}|NH\.[A-Z0-9]{5}\.\d{3}|UN\.[A-Z0-9]{5}\.\d{3}|"
    r"M[A-Z0-9]{2,3}\d{2}HN/A|9S7-[A-Z0-9]+-\d+|\d[A-Z0-9]{4,7}(?:EA|PA|IN|TU|TX))\b",
    re.IGNORECASE,
)
_RAM_RE = re.compile(r"\b(\d{1,3})\s*gb\s*(?:(lpddr5x?|ddr5|ddr4)\s*)?(?:ram|memory)?\b", re.IGNORECASE)
_STORAGE_TB_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*tb\s*(?:nvme|ssd|pcie)?\b", re.IGNORECASE)
_STORAGE_GB_RE = re.compile(r"\b(256|512|1000|1024|2000|2048|4096)\s*gb\s*(?:nvme|ssd|pcie)?\b", re.IGNORECASE)
_GPU_RE = re.compile(
    r"\b(rtx\s*\d{4}(?:\s*ti|\s*super)?|gtx\s*\d{4}(?:\s*ti)?|rx\s*\d{4}[smx]?|"
    r"intel\s*arc|radeon\s*\d{3}m|apple\s*m\d(?:\s*pro|\s*max)?)\b",
    re.IGNORECASE,
)
_VRAM_RE = re.compile(r"\b(\d{1,2})\s*gb\s*vram\b", re.IGNORECASE)
_CPU_RE = re.compile(
    r"\b(intel\s*core\s*(?:ultra\s*[579]|i[3579])[-\s]*\d{3,5}[a-z]{0,2}|"
    r"core\s*(?:ultra\s*[579]|i[3579])[-\s]*\d{3,5}[a-z]{0,2}|"
    r"ryzen\s*(?:ai\s*)?[3579]\s*(?:pro\s*)?(?:hx\s*)?\d{3,4}[a-z]{0,2}|"
    r"apple\s*m[1-4](?:\s*(?:pro|max|ultra))?|snapdragon\s*x\s*(?:elite|plus))\b",
    re.IGNORECASE,
)
_DISPLAY_RE = re.compile(
    r'\b(13\.3|13\.4|13\.6|14|14\.2|14\.5|15\.3|15\.6|16|16\.2|17\.3|18)\s*(?:inch|in|")\b',
    re.I,
)
_REFRESH_RE = re.compile(r"\b(60|90|120|144|165|240|300|360)\s*hz\b", re.IGNORECASE)
_RES_RE = re.compile(r"\b(4k|uhd|qhd\+?|wqhd|wqxga|fhd\+?|wuxga|2\.8k|3k|3\.2k|1080p|1440p)\b", re.IGNORECASE)
_PANEL_RE = re.compile(r"\b(oled|amoled|mini[-\s]?led|ips|va|tn|liquid retina xdr)\b", re.IGNORECASE)
_BATTERY_RE = re.compile(r"\b(\d{2,3}(?:\.\d+)?)\s*whr?\b", re.IGNORECASE)
_WEIGHT_RE = re.compile(r"\b(\d\.\d{1,2})\s*kg\b", re.IGNORECASE)
_MAX_WEIGHT_RE = re.compile(
    r"\b(?:under|below|less\s+than|max(?:imum)?|up\s+to|<=?)\s*(\d(?:\.\d{1,2})?)\s*kg\b",
    re.IGNORECASE,
)
_OS_RE = re.compile(r"\b(windows\s*11(?:\s*pro|\s*home)?|windows\s*10|macos|ubuntu|linux|dos|free\s*dos)\b", re.I)
_EXCLUDE_BRAND_RE = re.compile(
    r"\b(?:no|without|exclude|except)\s+(asus|lenovo|hp|dell|acer|msi|apple|samsung|lg|gigabyte)\b",
    re.I,
)

_USE_CASE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("ml_ai", ("ml", "machine learning", "ai/ml", "ai", "deep learning", "cuda", "pytorch")),
    (
        "cad_3d",
        ("cad", "solidworks", "autocad", "blender", "3d render", "ansys", "matlab", "simulation", "simulations"),
    ),
    ("gaming", ("gaming", "gamer", "esports", "fps", "rtx")),
    ("creator", ("creator", "video editing", "premiere", "davinci", "color grading", "colour grading")),
    ("workstation", ("workstation", "engineering", "engineering workloads", "zbook", "precision", "thinkpad p")),
    ("ultrabook", ("ultrabook", "thin and light", "portable", "lightweight", "light weight", "light-weight")),
    (
        "coding",
        ("coding", "programming", "software", "cs", "cse", "btech", "computer science", "developer", "dev",
         "engineering student"),
    ),
    (
        "student",
        ("student", "students", "college", "university", "campus", "study", "classes", "coursework"),
    ),
)

_FEATURE_PREF_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "good_display",
        ("good display", "great display", "excellent display", "display quality", "vivid display",
         "accurate display", "best display", "sharp display", "beautiful display", "oled", "amoled",
         "mini-led", "color accurate", "colour accurate", "high contrast", "2.8k", "3k", "4k", "qhd", "retina"),
    ),
    (
        "lightweight",
        ("light weight", "lightweight", "light-weight", "thin and light", "portable", "ultrabook", "compact"),
    ),
    (
        "long_battery",
        ("long battery", "battery life", "all day battery", "all-day battery", "good battery",
         "high battery", "best battery", "excellent battery", "great battery", "strong battery",
         "longest battery"),
    ),
    (
        "high_cpu",
        ("high processor", "best processor", "strong processor", "fast processor", "powerful processor",
         "processor performance", "high cpu", "highest cpu", "best cpu", "strong cpu", "fast cpu",
         "powerful cpu", "cpu performance"),
    ),
    (
        "powerful_performance",
        ("powerful", "performance", "heavy", "multitasking", "simulation", "simulations",
         "engineering workloads", "workloads"),
    ),
    ("gaming_graphics", ("gaming", "gamer", "rtx", "dedicated gpu", "esports", "fps")),
    (
        "programming",
        ("programming", "coding", "developer", "software dev", "computer science", "cs", "cse", "btech",
         "all-round", "all round"),
    ),
    ("ai_ml", ("ai/ml", "machine learning", "deep learning", "cuda", "pytorch", "ai")),
    ("video_editing", ("video editing", "creator", "premiere", "davinci", "blender", "color grading")),
    ("upgradeable_ram", ("upgradeable", "upgradable", "expandable ram")),
    ("quiet_cool", ("quiet", "cool", "silent", "thermals", "low fan")),
)


_SECONDARY_CLAUSE_RE = re.compile(
    r"(?:^|[,.;])\s*([a-z0-9/\s&]+?)\s+(?:is|are)\s+"
    r"(?:secondary|less\s+important|minor|optional|not\s+a\s+priority)\b",
    re.IGNORECASE,
)
_SECONDARY_DIM_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("performance", ("processor", "cpu", "performance")),
    ("gpu_compute", ("gpu", "graphics", "gaming")),
    ("display", ("display", "screen", "panel")),
    ("battery", ("battery", "battery life")),
    ("portability", ("weight", "portability", "lightweight")),
    ("programming_fit", ("programming", "coding")),
)


def _extract_secondary_dimensions(text: str) -> tuple[str, ...]:
    """Extract dimensions the user explicitly marked as secondary or less important."""
    found: list[str] = []
    for m in _SECONDARY_CLAUSE_RE.finditer(text):
        phrase = f" {m.group(1).lower()} "
        for dim_key, keywords in _SECONDARY_DIM_KEYWORDS:
            if dim_key not in found and any(_matches_term(phrase, kw) for kw in keywords):
                found.append(dim_key)
    return tuple(found)


def _matches_term(text: str, term: str) -> bool:
    """Match an alias or keyword on word boundaries so 'rog' never hits 'programming'."""
    cleaned = term.strip()
    if not cleaned:
        return False
    return bool(re.search(rf"(?<!\w){re.escape(cleaned)}(?!\w)", text))

VALID_FEATURE_KEYS: frozenset[str] = frozenset(k for k, _ in _FEATURE_PREF_KEYWORDS)


@dataclass(frozen=True)
class DiscoveryIntent:
    raw_query: str
    normalized_query: str
    query_hash: str
    search_phrases: tuple[str, ...]
    category_slug: str | None
    brand: str | None
    product_family: str | None
    model_number: str | None
    sku: str | None
    budget_min_inr: Decimal | None
    budget_max_inr: Decimal | None
    currency: str
    market: str
    required_specs: dict[str, Any] = field(default_factory=dict)
    intended_use: str | None = None
    exclusions: dict[str, Any] = field(default_factory=dict)
    use_cases: tuple[str, ...] = ()
    feature_preferences: tuple[str, ...] = ()
    secondary_dimensions: tuple[str, ...] = ()
    query_budget_max_inr: Decimal | None = None
    budget_source: str = "none"

    def to_dict(self) -> dict[str, Any]:
        hard_constraints: dict[str, Any] = {}
        if self.budget_max_inr is not None:
            hard_constraints["budget_max_inr"] = str(self.budget_max_inr)
        if self.budget_min_inr is not None:
            hard_constraints["budget_min_inr"] = str(self.budget_min_inr)
        if self.brand:
            hard_constraints["brand"] = self.brand
        if self.required_specs.get("gpu"):
            hard_constraints["gpu"] = self.required_specs["gpu"]
        if self.required_specs.get("ram_gb"):
            hard_constraints["ram_gb"] = self.required_specs["ram_gb"]
        if self.required_specs.get("max_weight_kg"):
            hard_constraints["max_weight_kg"] = self.required_specs["max_weight_kg"]
        if self.exclusions:
            hard_constraints["exclusions"] = dict(self.exclusions)
        secondary_keys = {"upgradeable_ram", "quiet_cool"}
        important_prefs = [
            k
            for k in dict.fromkeys([*self.feature_preferences, *self.use_cases])
            if k not in secondary_keys
        ]
        secondary_prefs = [k for k in self.feature_preferences if k in secondary_keys]
        if self.required_specs.get("ports"):
            secondary_prefs.append("ports")
        if self.required_specs.get("keyboard"):
            secondary_prefs.append("keyboard")
        soft_prefs = list(dict.fromkeys([*self.feature_preferences, *self.use_cases]))
        return {
            "raw_query": self.raw_query,
            "normalized_query": self.normalized_query,
            "query_hash": self.query_hash,
            "search_phrases": list(self.search_phrases),
            "category_slug": self.category_slug,
            "brand": self.brand,
            "product_family": self.product_family,
            "model_number": self.model_number,
            "sku": self.sku,
            "budget_min_inr": str(self.budget_min_inr) if self.budget_min_inr is not None else None,
            "budget_max_inr": str(self.budget_max_inr) if self.budget_max_inr is not None else None,
            "query_budget_max_inr": (
                str(self.query_budget_max_inr) if self.query_budget_max_inr is not None else None
            ),
            "budget_source": self.budget_source,
            "currency": self.currency,
            "market": self.market,
            "required_specs": dict(self.required_specs),
            "hard_constraints": hard_constraints,
            "important_preferences": important_prefs,
            "secondary_preferences": secondary_prefs,
            "soft_preferences": soft_prefs,
            "intended_use": self.intended_use,
            "use_cases": list(self.use_cases),
            "feature_preferences": list(self.feature_preferences),
            "secondary_dimensions": list(self.secondary_dimensions),
            "exclusions": dict(self.exclusions),
        }


def _parse_inr_amount(num_str: str, suffix: str | None) -> Decimal | None:
    cleaned = num_str.replace(",", "").strip()
    try:
        val = Decimal(cleaned)
    except InvalidOperation:
        return None
    if not val.is_finite() or val < 0:
        return None
    suf = (suffix or "").lower()
    if suf in {"lakh", "lakhs", "lac", "lacs", "l"}:
        val = val * Decimal("100000")
    elif suf == "k":
        val = val * Decimal("1000")
    return val.quantize(Decimal("0.01"))


def compute_discovery_query_hash(
    normalized_query: str,
    *,
    category_slug: str | None,
    market: str,
    budget_min_inr: Decimal | None,
    budget_max_inr: Decimal | None,
    features: tuple[str, ...] = (),
) -> str:
    payload = "|".join(
        [
            market.upper(),
            (category_slug or "").lower(),
            normalized_query.lower(),
            str(budget_min_inr) if budget_min_inr is not None else "",
            str(budget_max_inr) if budget_max_inr is not None else "",
            ",".join(sorted(features)),
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def understand_query(
    raw_query: str,
    *,
    category: str | None = None,
    budget_min_inr: Decimal | None = None,
    budget_max_inr: Decimal | None = None,
    currency: str = "INR",
    market: str = "IN",
    filters: dict[str, Any] | None = None,
    features: list[str] | None = None,
) -> DiscoveryIntent:
    """Parse natural-language product query into structured open-world DiscoveryIntent."""
    sanitized = sanitize_text(raw_query, max_len=300)
    base = parse_search_query(sanitized)
    lowered = f" {sanitized.lower()} "

    # Always inspect query text for embedded budget hints so UI can explain conflicts transparently.
    q_min_b: Decimal | None = None
    q_max_b: Decimal | None = None
    m_range = _RANGE_RE.search(sanitized)
    if m_range:
        lo = _parse_inr_amount(m_range.group(1), m_range.group(2))
        hi = _parse_inr_amount(m_range.group(3), m_range.group(4))
        if lo is not None and hi is not None and lo <= hi:
            q_min_b, q_max_b = lo, hi
    else:
        m_under = _UNDER_RE.search(sanitized)
        if m_under:
            q_max_b = _parse_inr_amount(m_under.group(1), m_under.group(2))
        m_over = _OVER_RE.search(sanitized)
        if m_over:
            q_min_b = _parse_inr_amount(m_over.group(1), m_over.group(2))
    if q_min_b is None:
        q_min_b = base.min_price_hint_inr
    if q_max_b is None:
        q_max_b = base.max_price_hint_inr

    # Explicit user budget input overrides query budget; blank input respects query budget or no limit.
    if budget_max_inr is not None:
        max_b = budget_max_inr
        budget_source = "explicit_input"
    elif q_max_b is not None:
        max_b = q_max_b
        budget_source = "query_extracted"
    else:
        max_b = None
        budget_source = "none"

    min_b = budget_min_inr if budget_min_inr is not None else q_min_b

    brand: str | None = None
    for canonical, aliases in _BRAND_PATTERNS:
        if any(_matches_term(lowered, alias) for alias in aliases):
            brand = canonical
            break

    family: str | None = None
    for fam in _FAMILY_PATTERNS:
        if _matches_term(lowered, fam):
            family = fam
            break

    sku_match = _SKU_RE.search(sanitized)
    sku = normalize_model_number(sku_match.group(1)) if sku_match else None
    model_number = sku

    specs: dict[str, Any] = {}
    if m_cpu := _CPU_RE.search(sanitized):
        specs["cpu"] = re.sub(r"\s+", " ", m_cpu.group(1)).strip()
    if m_gpu := _GPU_RE.search(sanitized):
        specs["gpu"] = re.sub(r"\s+", " ", m_gpu.group(1)).strip().upper()
        specs["gpu_comparator"] = "gte"
    if m_vram := _VRAM_RE.search(sanitized):
        specs["vram_gb"] = int(m_vram.group(1))
    for m_ram in _RAM_RE.finditer(sanitized):
        val = int(m_ram.group(1))
        if val in {4, 8, 12, 16, 24, 32, 36, 48, 64, 96, 128}:
            specs["ram_gb"] = val
            specs["ram_comparator"] = "gte"
            if m_ram.group(2):
                specs["ram_type"] = m_ram.group(2).upper()
            break
    if m_tb := _STORAGE_TB_RE.search(sanitized):
        specs["storage_gb"] = int(Decimal(m_tb.group(1)) * Decimal("1024"))
    elif m_sgb := _STORAGE_GB_RE.search(sanitized):
        specs["storage_gb"] = int(m_sgb.group(1))
    if m_disp := _DISPLAY_RE.search(sanitized):
        specs["display_inches"] = float(m_disp.group(1))
    if m_ref := _REFRESH_RE.search(sanitized):
        specs["refresh_hz"] = int(m_ref.group(1))
    if m_res := _RES_RE.search(sanitized):
        specs["resolution"] = m_res.group(1).upper()
    if m_panel := _PANEL_RE.search(sanitized):
        specs["panel_type"] = m_panel.group(1).upper()
    if m_bat := _BATTERY_RE.search(sanitized):
        specs["battery_wh"] = float(m_bat.group(1))
    if m_max_wt := _MAX_WEIGHT_RE.search(sanitized):
        specs["max_weight_kg"] = float(m_max_wt.group(1))
        specs["weight_kg"] = float(m_max_wt.group(1))
    elif m_wt := _WEIGHT_RE.search(sanitized):
        specs["weight_kg"] = float(m_wt.group(1))
    if m_os := _OS_RE.search(sanitized):
        specs["os"] = re.sub(r"\s+", " ", m_os.group(1)).strip()
    if "upgradeable" in lowered or "upgradable" in lowered:
        specs["upgradeable"] = True

    if filters:
        for k, v in filters.items():
            if v is not None and k not in specs:
                specs[str(k)] = v

    # Multi-label use cases (extracts ALL matching intents, not just the first!)
    use_cases_list: list[str] = []
    for use_key, keywords in _USE_CASE_KEYWORDS:
        if any(_matches_term(lowered, kw) for kw in keywords):
            use_cases_list.append(use_key)

    # Extract explicitly deprioritized / secondary dimensions BEFORE feature boosts
    # so "processor is secondary" or "display and battery are secondary" never boost those dimensions.
    secondary_dims = _extract_secondary_dimensions(sanitized)
    _sec_to_feat = {
        "performance": {"high_cpu", "powerful_performance"},
        "display": {"good_display"},
        "battery": {"long_battery"},
        "gpu_compute": {"gaming_graphics"},
        "portability": {"lightweight"},
        "programming_fit": {"programming"},
    }
    suppressed_feats: set[str] = set()
    for sd in secondary_dims:
        suppressed_feats.update(_sec_to_feat.get(sd, set()))

    # Multi-label feature preferences (query + explicit UI feature chips)
    feat_list: list[str] = []
    for f_key in features or []:
        nf = f_key.strip().lower()
        if nf in VALID_FEATURE_KEYS and nf not in feat_list:
            feat_list.append(nf)
    for f_key, keywords in _FEATURE_PREF_KEYWORDS:
        if f_key in suppressed_feats:
            continue
        if f_key not in feat_list and any(_matches_term(lowered, kw) for kw in keywords):
            feat_list.append(f_key)

    # Contextual natural-language extraction for compound phrases like
    # "good display and battery" or "good battery and screen" where the adjective
    # precedes the first noun and applies to the paired requirement.
    if (
        "long_battery" not in feat_list
        and "long_battery" not in suppressed_feats
        and _matches_term(lowered, "battery")
    ):
        feat_list.append("long_battery")
    if (
        "good_display" not in feat_list
        and "good_display" not in suppressed_feats
        and (
            _matches_term(lowered, "good display")
            or _matches_term(lowered, "good screen")
            or (
                (_matches_term(lowered, "display") or _matches_term(lowered, "screen"))
                and any(
                    _matches_term(lowered, adj)
                    for adj in ("good", "great", "best", "excellent", "bright", "sharp", "vivid")
                )
            )
        )
    ):
        feat_list.append("good_display")

    # Category defaults cleanly via explicit filter, parser hint, brand/family, or laptop feature chips
    cat_slug = category or base.category_hint
    if cat_slug is None and (
        family
        or brand in {"Apple", "MSI"}
        or "laptop" in lowered
        or "notebook" in lowered
        or "gpu" in specs
        or any(
            f in feat_list
            for f in (
                "gaming_graphics", "lightweight", "good_display", "long_battery",
                "high_cpu", "ai_ml", "programming",
            )
        )
    ):
        cat_slug = "laptops-workstations"

    intended_use = use_cases_list[0] if use_cases_list else None

    exclusions: dict[str, Any] = {}
    excluded_brands = [m.group(1).title() for m in _EXCLUDE_BRAND_RE.finditer(sanitized)]
    if excluded_brands:
        exclusions["exclude_brands"] = sorted(set(excluded_brands))
    if "no integrated gpu" in lowered or "dedicated gpu" in lowered:
        exclusions["require_dedicated_gpu"] = True

    norm_query = re.sub(r"\s+", " ", sanitized.lower()).strip()
    phrases: list[str] = [p for p in (sanitized,) if p]
    if brand and family and f"{brand.lower()} {family}" not in norm_query:
        phrases.append(f"{brand} {family} {market}")
    if sku:
        phrases.append(f"{brand + ' ' if brand else ''}{sku}")
    if brand and "laptop" in (cat_slug or "") and "india" not in norm_query:
        phrases.append(f"{sanitized} India specs")
    dedup_phrases = tuple(dict.fromkeys(p.strip() for p in phrases if p.strip()))

    q_hash = compute_discovery_query_hash(
        norm_query,
        category_slug=cat_slug,
        market=market.upper(),
        budget_min_inr=min_b,
        budget_max_inr=max_b,
        features=tuple(feat_list),
    )

    return DiscoveryIntent(
        raw_query=sanitized,
        normalized_query=norm_query,
        query_hash=q_hash,
        search_phrases=dedup_phrases,
        category_slug=cat_slug,
        brand=brand,
        product_family=family,
        model_number=model_number,
        sku=sku,
        budget_min_inr=min_b,
        budget_max_inr=max_b,
        currency=currency.upper(),
        market=market.upper(),
        required_specs=specs,
        intended_use=intended_use,
        exclusions=exclusions,
        use_cases=tuple(use_cases_list),
        feature_preferences=tuple(feat_list),
        secondary_dimensions=secondary_dims,
        query_budget_max_inr=q_max_b,
        budget_source=budget_source,
    )
