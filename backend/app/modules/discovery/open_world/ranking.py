"""Brand-neutral MCDA ranking engine with strict separation of suitability and evidence.

Governing principle:
    Product suitability determines ranking.
    Evidence determines confidence in that ranking.
    They must never be confused.

Core guarantees:
1. ZERO brand or model-family favouritism (no hardcoded family bonus lists).
2. ZERO evidence-density / review-volume / spec-count / price-presence inflation
   in `match_score`.
3. Missing attributes mean UNKNOWN — never average (50.0), good, or bad:
   - Known-only MCDA renormalization (unknown dimensions are excluded from
     the suitability denominator, never diluted toward 50.0).
   - Unknown weight never receives lightweight credit from screen size alone.
   - Unknown CPU never receives higher performance credit than a verified CPU.
   - Unknown brightness never receives positive/average brightness credit.
   - Obvious malformed regex specs (e.g., 0 nits, 100 nits, >4.5 kg) are
     ignored as unknown instead of corrupting scores.
4. Strict hard-constraint enforcement: verified failures (over budget, wrong
   brand, excluded brand, verified GPU/RAM/max_weight_kg below requirement)
   always sink to `does_not_meet_requirements` and cannot be overridden.
5. Explicit `evidence_readiness` qualification tier:
   - `recommended`
   - `promising_needs_verification`
   - `insufficiently_verified`
   - `does_not_meet_requirements`
6. Family-level reviews remain strictly separate from exact-configuration reviews.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from app.modules.discovery.open_world.query_understanding import DiscoveryIntent

_FALLBACK_UNKNOWN_SCORE = 50.0

# Brand-agnostic hardware hierarchy (pure GPU compute tier, 1..10)
_GPU_TIER_PATTERNS: tuple[tuple[str, float, str], ...] = (
    (r"\brtx\s*5090\b", 10.0, "RTX 5090"),
    (r"\brtx\s*4090\b", 9.8, "RTX 4090"),
    (r"\bapple\s*m4\s*max\b|\bm4\s*max\b", 9.5, "Apple M4 Max"),
    (r"\brtx\s*5080\b", 9.2, "RTX 5080"),
    (r"\bm3\s*max\b", 9.1, "Apple M3 Max"),
    (r"\brtx\s*4080\b", 9.0, "RTX 4080"),
    (r"\brtx\s*5070\s*ti\b", 8.8, "RTX 5070 Ti"),
    (r"\brtx\s*5070\b", 8.2, "RTX 5070"),
    (r"\brtx\s*4070\b", 8.0, "RTX 4070"),
    (r"\brx\s*7900m\b", 8.0, "RX 7900M"),
    (r"\brtx\s*a3000\b|\brtx\s*3000\s*ada\b", 7.8, "RTX 3000 Ada"),
    (r"\bm4\s*pro\b|\bm3\s*pro\b", 7.6, "Apple M Pro"),
    (r"\brtx\s*5060\b", 7.4, "RTX 5060"),
    (r"\brtx\s*4060\b", 7.0, "RTX 4060"),
    (r"\brx\s*7700s\b|\brx\s*7600m\s*xt\b", 6.9, "RX 7700S"),
    (r"\brtx\s*3070(?:\s*ti)?\b", 6.8, "RTX 3070"),
    (r"\brtx\s*a2000\b|\brtx\s*2000\s*ada\b|\brtx\s*1000\s*ada\b|\brtx\s*500\s*ada\b", 6.4, "RTX Workstation"),
    (r"\brtx\s*4050\b", 6.0, "RTX 4050"),
    (r"\brtx\s*3060\b", 6.0, "RTX 3060"),
    (r"\brx\s*7600s\b|\brx\s*6700s\b", 5.9, "RX 7600S"),
    (r"\brtx\s*3050(?:\s*ti)?\b", 5.0, "RTX 3050"),
    (r"\brtx\s*2050\b|\bgtx\s*1650\b", 4.5, "Entry dGPU"),
    (r"\barc\s*a5\d{2}m\b|\barc\s*a7\d{2}m\b", 5.5, "Intel Arc dGPU"),
    (
        r"\bradeon\s*8[689]0m\b|\bradeon\s*780m\b"
        r"|\bintel\s*arc\b|\barc\s*graphics\b|\barc\s*140v\b|\barc\s*130v\b|\bxe3\b",
        3.6,
        "Modern Integrated GPU",
    ),
    (r"\bapple\s*m[1-4]\b|\bm[1-4]\b", 3.8, "Apple Integrated GPU"),
    (
        r"\biris\s*xe\b|\bradeon\s*680m\b|\bradeon\s*660m\b"
        r"|\bintel\s*uhd\b|\bintel\s*graphics\b|\bamd\s*radeon\b|\badreno\b",
        2.4,
        "Standard Integrated GPU",
    ),
)

# Brand-agnostic CPU hierarchy (1..10) with generation-era awareness
_CPU_TIER_PATTERNS: tuple[tuple[str, float, str], ...] = (
    (
        r"\b(?:core\s*ultra\s*x?9\s*(?:2|3)\d{2}|i9[-\s]*1[34]\d{2,3}hx|ryzen\s*9\s*[789]\d{3}hx"
        r"|ryzen\s*ai\s*9\s*hx|m4\s*max|m3\s*max)\b",
        9.6,
        "Flagship CPU",
    ),
    (r"\b(?:core\s*ultra\s*x?9|i9[-\s]*\d+|ryzen\s*9|ryzen\s*ai\s*9|m4\s*pro|m3\s*pro)\b", 9.0, "High-end CPU"),
    (r"\b(?:i7[-\s]*1[234]\d{2,3}hx|ryzen\s*7\s*\d{4}hx)\b", 8.8, "High-power H/HX CPU"),
    (
        r"\b(?:core\s*ultra\s*x?7\s*(?:2|3)\d{2}|ryzen\s*ai\s*7\s*3\d{2}|snapdragon\s*x\s*elite)\b",
        8.6,
        "Modern Performance CPU",
    ),
    (
        r"\b(?:core\s*ultra\s*x?7|i7[-\s]*1[34]\d{2,3}h[x]?|ryzen\s*7\s*[78]\d{3}hs?|ryzen\s*ai\s*7)\b",
        8.2,
        "Performance CPU",
    ),
    (r"\b(?:i7[-\s]*12\d{2,3}h|ryzen\s*7\s*6\d{3}hs?)\b", 7.6, "Previous-gen Performance CPU"),
    (
        r"\b(?:core\s*ultra\s*x?5\s*(?:2|3)\d{2}|ryzen\s*ai\s*5\s*3\d{2}|m[34]\b)\b",
        7.5,
        "Modern Mid-high CPU",
    ),
    (
        r"\b(?:core\s*ultra\s*x?5|i5[-\s]*1[34]\d{2,3}h|ryzen\s*5\s*[78]\d{3}hs?|ryzen\s*ai\s*5"
        r"|i7[-\s]*1[34]\d{2,3}[up]|ryzen\s*7\s*[78]\d{3}[up])\b",
        7.0,
        "Mid-high CPU",
    ),
    (
        r"\b(?:i7[-\s]*1[12]\d{2,3}[up]|ryzen\s*7\s*[56]\d{3}[up]|m2\b|snapdragon\s*x\s*plus)\b",
        6.2,
        "Prior-gen Mid CPU",
    ),
    (
        r"\b(?:i5[-\s]*1[234]\d{2,3}[up]|ryzen\s*5\s*[5678]\d{3}[up]|i5[-\s]*12\d{2,3}h|core\s*5|m1\b)\b",
        5.8,
        "Mainstream CPU",
    ),
    (
        r"\b(?:i7[-\s]*1[01]\d{2,3}[a-z]*|i5[-\s]*1[01]\d{2,3}[a-z]*|ryzen\s*[57]\s*[45]\d{3}[a-z]*)\b",
        5.2,
        "Older-gen Mainstream CPU",
    ),
    (r"\b(?:i3[-\s]*\d+|ryzen\s*3|core\s*3|celeron|pentium)\b", 4.0, "Entry CPU"),
)

_FLAGSHIP_GPU_THRESHOLD = 8.7  # RTX 5070 Ti / 4080 / 5080 / 4090 / 5090

_RES_HIGH_RE = re.compile(
    r"\b(?:4k|uhd|3\.2k|3k|2\.8k|3200\s*[x×]\s*2000|3024\s*[x×]\s*1964|2880\s*[x×]\s*1800|3840\s*[x×]\s*2400)\b",
    re.IGNORECASE,
)
_RES_QHD_RE = re.compile(
    r"\b(?:qhd\+?|wqhd|wqxga|2560\s*[x×]\s*1600|2560\s*[x×]\s*1440|2\.5k)\b",
    re.IGNORECASE,
)
_RES_FHD_RE = re.compile(
    r"\b(?:fhd\+?|wuxga|1920\s*[x×]\s*1200|1920\s*[x×]\s*1080|1080p)\b",
    re.IGNORECASE,
)


def _fmt_inr(val: Decimal) -> str:
    n = int(val)
    sign = "-" if n < 0 else ""
    s = str(abs(n))
    if len(s) <= 3:
        return f"{sign}₹{s}"
    last3 = s[-3:]
    rest = s[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return f"{sign}₹{','.join(groups)},{last3}"


def parse_gpu_tier(text: str | None) -> tuple[float | None, str | None]:
    """Return (gpu_tier_1_to_10, label) or (None, None) if GPU is unknown."""
    if not text:
        return None, None
    low = text.lower()
    for pat, tier, label in _GPU_TIER_PATTERNS:
        if re.search(pat, low):
            return tier, label
    return None, None


def parse_cpu_tier(text: str | None) -> tuple[float | None, str | None]:
    """Return (cpu_tier_1_to_10, label) or (None, None) if CPU is unknown."""
    if not text:
        return None, None
    low = text.lower()
    for pat, tier, label in _CPU_TIER_PATTERNS:
        if re.search(pat, low):
            return tier, label
    return None, None


def _spec_map_from_card(card: dict[str, Any]) -> tuple[dict[str, str], dict[str, bool]]:
    vals: dict[str, str] = {}
    verified: dict[str, bool] = {}
    for sp in card.get("specifications") or []:
        k = str(sp.get("attr_key") or "").lower().strip()
        if not k:
            continue
        v = sp.get("value_text") or (
            f"{sp.get('value_numeric') or ''} {sp.get('unit') or ''}".strip()
        )
        if v:
            vals[k] = str(v)
            verified[k] = bool(sp.get("is_verified"))
    return vals, verified


def _extract_num(text: str | None, pattern: str) -> float | None:
    if not text:
        return None
    m = re.search(pattern, text, re.IGNORECASE)
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _extract_hardware_profile(card: dict[str, Any]) -> dict[str, Any]:
    """Extract normalized technical attributes with strict sanity checks & provenance."""
    spec_vals, spec_ver = _spec_map_from_card(card)
    title = str(card.get("title") or "")
    var_label = str(card.get("variant_label") or "")
    fallback_text = f"{title} {var_label}"

    verified_attrs: list[str] = []
    missing_attrs: list[str] = []

    def _pick(key: str) -> tuple[str | None, bool]:
        if key in spec_vals:
            return spec_vals[key], spec_ver.get(key, False)
        return None, False

    # CPU
    cpu_raw, cpu_is_ver = _pick("cpu")
    cpu_src = "verified_spec" if (cpu_raw and cpu_is_ver) else ("spec" if cpu_raw else "unknown")
    if not cpu_raw:
        m = re.search(
            r"\b((?:Intel\s+)?Core\s*(?:Ultra\s*[579]|i[3579])[-\s]*\d{3,5}[A-Za-z]{0,2}|"
            r"(?:AMD\s+)?Ryzen\s*(?:AI\s*)?[3579](?:\s*Pro)?(?:\s*HX)?\s*\d{3,4}[A-Za-z]{0,2}|"
            r"Apple\s*M[1-4](?:\s*(?:Pro|Max|Ultra))?|Snapdragon\s*X\s*(?:Elite|Plus))\b",
            fallback_text,
            re.IGNORECASE,
        )
        if m:
            cpu_raw = m.group(1)
            cpu_src = "title_parsed"
    cpu_tier, cpu_label = parse_cpu_tier(cpu_raw)
    if cpu_tier is not None:
        if cpu_src == "verified_spec":
            verified_attrs.append("cpu")
    else:
        missing_attrs.append("cpu")

    # GPU
    gpu_raw, gpu_is_ver = _pick("gpu")
    gpu_src = "verified_spec" if (gpu_raw and gpu_is_ver) else ("spec" if gpu_raw else "unknown")
    if not gpu_raw:
        m = re.search(
            r"\b(RTX\s*\d{4}(?:\s*Ti|\s*Super)?|GTX\s*\d{4}(?:\s*Ti)?|RX\s*\d{4}[SMX]?|"
            r"Intel\s*Arc\s*[A-Z]?\d{3}[A-Z]?|Radeon\s*[678]\d0M|Apple\s*M[1-4](?:\s*(?:Pro|Max))?|"
            r"Iris\s*Xe)\b",
            fallback_text,
            re.IGNORECASE,
        )
        if m:
            gpu_raw = m.group(1)
            gpu_src = "title_parsed"
    gpu_tier, gpu_label = parse_gpu_tier(gpu_raw)
    if gpu_tier is not None:
        if gpu_src == "verified_spec":
            verified_attrs.append("gpu")
    else:
        missing_attrs.append("gpu")

    # RAM (GB)
    ram_raw, ram_is_ver = _pick("ram_gb")
    ram_gb: int | None = None
    ram_src = "unknown"
    if ram_raw:
        num = _extract_num(ram_raw, r"(\d{1,3})")
        if num and 4 <= num <= 256:
            ram_gb = int(num)
            ram_src = "verified_spec" if ram_is_ver else "spec"
    if ram_gb is None:
        for m_ram in re.finditer(r"\b(\d{1,3})\s*GB\b", fallback_text, re.IGNORECASE):
            val = int(m_ram.group(1))
            if val in {4, 8, 12, 16, 24, 32, 36, 48, 64, 96, 128}:
                ram_gb = val
                ram_src = "title_parsed"
                break
    if ram_gb is not None:
        if ram_src == "verified_spec":
            verified_attrs.append("ram_gb")
    else:
        missing_attrs.append("ram_gb")

    # Upgradeable RAM
    upg_raw, _ = _pick("upgradeable_ram")
    upgradeable_ram: bool | None = None
    if upg_raw:
        if re.search(r"\byes|so-?dimm|slot", upg_raw, re.I):
            upgradeable_ram = True
        elif re.search(r"\bno|soldered|onboard", upg_raw, re.I):
            upgradeable_ram = False

    # Storage (GB)
    storage_raw, storage_is_ver = _pick("storage_gb")
    storage_gb: int | None = None
    if storage_raw:
        if re.search(r"tb", storage_raw, re.IGNORECASE):
            n = _extract_num(storage_raw, r"(\d+(?:\.\d+)?)")
            if n:
                storage_gb = int(n * 1024)
        else:
            n = _extract_num(storage_raw, r"(\d{3,4})")
            if n:
                storage_gb = int(n)
    if storage_gb is None:
        mtb = re.search(r"\b(\d(?:\.\d)?)\s*TB\b", fallback_text, re.IGNORECASE)
        if mtb:
            storage_gb = int(float(mtb.group(1)) * 1024)
    if storage_gb is not None and storage_is_ver:
        verified_attrs.append("storage_gb")

    # Display attributes (with sanity checks rejecting corrupted regex values like 0 nits / 100 nits)
    panel_raw, panel_ver = _pick("panel_type")
    if not panel_raw:
        mp = re.search(r"\b(OLED|AMOLED|MINI[-\s]?LED|IPS|VA|TN|XDR)\b", fallback_text, re.IGNORECASE)
        panel_raw = mp.group(1).upper() if mp else None
    res_raw, res_ver = _pick("resolution")
    if not res_raw:
        mr = (
            _RES_HIGH_RE.search(fallback_text)
            or _RES_QHD_RE.search(fallback_text)
            or _RES_FHD_RE.search(fallback_text)
        )
        res_raw = mr.group(0).upper() if mr else None
    hz = _extract_num(_pick("refresh_hz")[0] or fallback_text, r"(\d{2,3})\s*hz")
    raw_nits = _extract_num(_pick("brightness_nits")[0], r"(\d{3,4})")
    bm_sum = card.get("benchmarks_summary") or {}
    if raw_nits is None and bm_sum.get("display_peak_brightness_nits") is not None:
        raw_nits = float(bm_sum["display_peak_brightness_nits"])
    nits = raw_nits if (raw_nits is not None and 150 <= raw_nits <= 2000) else None
    color_gamut_raw, _ = _pick("color_gamut")
    delta_e = _extract_num(_pick("color_accuracy_delta_e")[0], r"(\d+(?:\.\d{1,2})?)")

    display_inches = _extract_num(_pick("display_inches")[0], r"(\d{2}(?:\.\d)?)")
    if display_inches is None:
        display_inches = _extract_num(
            fallback_text,
            r'\b(13(?:\.\d)?|14(?:\.\d)?|15(?:\.\d)?|16(?:\.\d)?|17(?:\.\d)?|18)\s*(?:inch|in|")\b',
        )
    if panel_raw or res_raw or nits is not None or color_gamut_raw:
        if panel_ver or res_ver or (nits is not None and spec_ver.get("brightness_nits")):
            verified_attrs.append("display")
    else:
        missing_attrs.append("display")
    if nits is None and (panel_raw or res_raw):
        missing_attrs.append("brightness_nits")

    # Weight (kg) — reject obvious regex outliers (<0.65 kg or >4.5 kg on laptops)
    weight_raw, weight_ver = _pick("weight_kg")
    raw_wt = _extract_num(weight_raw, r"(\d(?:\.\d{1,2})?)")
    weight_kg = raw_wt if (raw_wt is not None and 0.65 <= raw_wt <= 3.9) else None
    if weight_kg is not None and weight_ver:
        verified_attrs.append("weight_kg")
    elif weight_kg is None:
        missing_attrs.append("weight_kg")

    # Battery (Wh) & measured Wi-Fi runtime (distinguish measured runtime vs capacity-only)
    battery_raw, battery_ver = _pick("battery_wh")
    raw_bat = _extract_num(battery_raw, r"(\d{2,3}(?:\.\d)?)")
    battery_wh = raw_bat if (raw_bat is not None and 25 <= raw_bat <= 110) else None
    wifi_runtime_h = _extract_num(_pick("battery_runtime_wifi_h")[0], r"(\d{1,2}(?:\.\d)?)")
    if wifi_runtime_h is None and bm_sum.get("battery_runtime_wifi_h") is not None:
        wifi_runtime_h = float(bm_sum["battery_runtime_wifi_h"])
    battery_methodology = bm_sum.get("battery_test_methodology")
    if wifi_runtime_h is not None:
        battery_evidence_type = "measured_independent"
    elif battery_wh is not None:
        battery_evidence_type = "capacity_supporting_only"
    else:
        battery_evidence_type = "unknown"
    if battery_wh is not None and battery_ver:
        verified_attrs.append("battery_wh")
    elif battery_wh is None and wifi_runtime_h is None:
        missing_attrs.append("battery_wh")

    # Build quality & acoustics
    chassis_raw, _ = _pick("chassis_material")
    fan_noise_db = _extract_num(_pick("cooling_fan_noise_db")[0], r"(\d{2}(?:\.\d)?)")

    # GPU TGP (W)
    tgp_w = _extract_num(_pick("gpu_tgp_w")[0], r"(\d{2,3})")
    vram_gb = _extract_num(_pick("vram_gb")[0], r"(\d{1,2})")

    return {
        "cpu_raw": cpu_raw,
        "cpu_tier": cpu_tier,
        "cpu_label": cpu_label,
        "gpu_raw": gpu_raw,
        "gpu_tier": gpu_tier,
        "gpu_label": gpu_label,
        "ram_gb": ram_gb,
        "ram_src": ram_src,
        "upgradeable_ram": upgradeable_ram,
        "storage_gb": storage_gb,
        "panel_raw": panel_raw,
        "res_raw": res_raw,
        "refresh_hz": hz,
        "brightness_nits": nits,
        "color_gamut": color_gamut_raw,
        "color_accuracy_delta_e": delta_e,
        "display_inches": display_inches,
        "weight_kg": weight_kg,
        "battery_wh": battery_wh,
        "battery_runtime_wifi_h": wifi_runtime_h,
        "battery_evidence_type": battery_evidence_type,
        "battery_test_methodology": battery_methodology,
        "display_measured": nits is not None or delta_e is not None or bool(color_gamut_raw),
        "chassis_material": chassis_raw,
        "fan_noise_db": fan_noise_db,
        "ports_raw": _pick("ports")[0],
        "webcam_raw": _pick("webcam")[0],
        "wireless_raw": _pick("wireless")[0],
        "gpu_tgp_w": tgp_w,
        "vram_gb": vram_gb,
        "verified_attributes": verified_attrs,
        "missing_attributes": missing_attrs,
    }


def _dimension_scores(
    hw: dict[str, Any],
    intent: DiscoveryIntent,
) -> dict[str, float | None]:
    """Compute brand-neutral 0..100 suitability dimensions.

    STRICT UNKNOWN RULE:
    - Unknown CPU -> `performance` is None (never credited from RAM alone!).
    - Unknown `weight_kg` -> `portability` is None (never credited as lightweight from screen size!).
    - Unknown display attributes stay strictly excluded (no implicit average brightness!).
    """
    # 1. CPU & compute performance (requires known CPU tier — never RAM-only inflation!)
    cpu_tier: float | None = hw["cpu_tier"]
    ram_gb: int | None = hw["ram_gb"]
    perf: float | None = None
    if cpu_tier is not None:
        base_cpu = min(100.0, max(20.0, cpu_tier * 10.0))
        if ram_gb is not None:
            ram_s = 100.0 if ram_gb >= 32 else 82.0 if ram_gb >= 24 else 72.0 if ram_gb >= 16 else 44.0
            perf = base_cpu * 0.68 + ram_s * 0.32
        else:
            perf = base_cpu

    # 2. GPU compute (gaming, CUDA/AI, 3D/CAD simulations)
    gpu_tier: float | None = hw["gpu_tier"]
    gpu_score: float | None = None
    if gpu_tier is not None:
        gpu_score = min(100.0, max(15.0, gpu_tier * 10.0))
        if hw["gpu_tgp_w"] is not None:
            if hw["gpu_tgp_w"] >= 115:
                gpu_score = min(100.0, gpu_score + 6.0)
            elif hw["gpu_tgp_w"] < 65 and gpu_tier >= 5.0:
                gpu_score = max(20.0, gpu_score - 6.0)

    # 3. Display quality (honest scoring across panel, resolution, brightness, gamut, DeltaE, Hz)
    #    Do not assume OLED automatically means best display; brightness, resolution & accuracy matter.
    panel = (hw["panel_raw"] or "").upper()
    res = (hw["res_raw"] or "").upper()
    nits = hw["brightness_nits"]
    hz = hw["refresh_hz"]
    gamut = (hw["color_gamut"] or "").lower()
    delta_e = hw["color_accuracy_delta_e"]
    display_score: float | None = None
    if panel or res or nits is not None or hz is not None or gamut:
        d_parts: list[tuple[float, float]] = []
        if panel:
            if any(x in panel for x in ("MINI", "XDR")):
                d_parts.append((90.0, 0.28))
            elif any(x in panel for x in ("OLED", "AMOLED")):
                d_parts.append((87.0, 0.28))
            elif "IPS" in panel:
                d_parts.append((72.0, 0.28))
            else:
                d_parts.append((44.0, 0.28))
        if res:
            if _RES_HIGH_RE.search(res):
                d_parts.append((94.0, 0.24))
            elif _RES_QHD_RE.search(res):
                d_parts.append((83.0, 0.24))
            else:
                d_parts.append((60.0, 0.24))
        if nits is not None:
            n_s = (
                95.0 if nits >= 500 else 84.0 if nits >= 400 else 72.0 if nits >= 300
                else 58.0 if nits >= 250 else 40.0
            )
            d_parts.append((n_s, 0.24))
        if gamut:
            if "dci-p3" in gamut or "adobergb" in gamut:
                g_s = 94.0
            elif "100%" in gamut and "srgb" in gamut:
                g_s = 78.0
            elif "srgb" in gamut:
                g_s = 62.0
            else:
                g_s = 48.0
            d_parts.append((g_s, 0.12))
        if hz is not None:
            h_s = 90.0 if hz >= 165 else 84.0 if hz >= 120 else 74.0 if hz >= 90 else 58.0
            d_parts.append((h_s, 0.12))
        display_score = sum(v * w for v, w in d_parts) / sum(w for _, w in d_parts)
        if delta_e is not None:
            if delta_e <= 1.5:
                display_score = min(100.0, display_score + 4.0)
            elif delta_e >= 4.0:
                display_score = max(25.0, display_score - 5.0)

    # 4. Portability — REQUIRES actual measured weight_kg! Never guess lightweight from screen inches.
    wt = hw["weight_kg"]
    inches = hw["display_inches"]
    portability: float | None = None
    if wt is not None:
        if wt <= 1.25:
            w_s = 96.0
        elif wt <= 1.45:
            w_s = 88.0
        elif wt <= 1.65:
            w_s = 76.0
        elif wt <= 1.85:
            w_s = 60.0
        elif wt <= 2.10:
            w_s = 44.0
        elif wt <= 2.40:
            w_s = 30.0
        else:
            w_s = 18.0
        if inches is not None:
            if inches <= 13.6:
                i_s = 92.0
            elif inches <= 14.5:
                i_s = 82.0
            elif inches <= 15.6:
                i_s = 60.0
            elif inches <= 16.5:
                i_s = 50.0
            else:
                i_s = 28.0
            portability = w_s * 0.78 + i_s * 0.22
        else:
            portability = w_s

    # 5. Battery (prefer measured Wi-Fi runtime; capacity Wh is supporting info, not a substitute!)
    bat_wh = hw["battery_wh"]
    wifi_h = hw["battery_runtime_wifi_h"]
    battery: float | None = None
    if wifi_h is not None:
        battery = (
            96.0 if wifi_h >= 16.0 else 90.0 if wifi_h >= 12.0 else 80.0 if wifi_h >= 9.5
            else 68.0 if wifi_h >= 7.5 else 52.0 if wifi_h >= 5.5 else 34.0
        )
    elif bat_wh is not None:
        if bat_wh >= 90:
            battery = 76.0
        elif bat_wh >= 80:
            battery = 72.0
        elif bat_wh >= 70:
            battery = 66.0
        elif bat_wh >= 60:
            battery = 58.0
        elif bat_wh >= 50:
            battery = 48.0
        else:
            battery = 36.0
        cpu_low = (hw["cpu_raw"] or "").lower()
        is_hx_cpu = bool(re.search(r"\bhx\b", cpu_low))
        has_high_dgpu = gpu_tier is not None and (gpu_tier >= 6.0 or (hw["gpu_tgp_w"] or 0) >= 80)
        is_efficient_soc = (
            not has_high_dgpu
            and not is_hx_cpu
            and bool(
                re.search(
                    r"\b(?:apple\s*m[1-5]|snapdragon\s*x|2\d{2}v|ryzen\s*ai\s*[579]|i[57][-\s]*1\d{3}u)\b",
                    cpu_low,
                )
            )
        )
        if has_high_dgpu or is_hx_cpu:
            battery = max(28.0, battery - 16.0)
        elif is_efficient_soc:
            battery = min(78.0, battery + 6.0)

    # 6. Programming / CSE suitability (requires CPU OR RAM; storage alone is insufficient)
    prog: float | None = None
    if cpu_tier is not None or ram_gb is not None:
        pr_parts: list[tuple[float, float]] = []
        if cpu_tier is not None:
            pr_parts.append((min(100.0, 28.0 + cpu_tier * 7.4), 0.48))
        if ram_gb is not None:
            ram_p = 98.0 if ram_gb >= 32 else 88.0 if ram_gb >= 24 else 80.0 if ram_gb >= 16 else 42.0
            pr_parts.append((ram_p, 0.36))
        if hw["storage_gb"] is not None:
            st_s = 90.0 if hw["storage_gb"] >= 1000 else 72.0 if hw["storage_gb"] >= 512 else 44.0
            pr_parts.append((st_s, 0.16))
        # If CPU is unknown, cap RAM-only programming score at 68.0 so unknown CPU never beats real CPUs
        raw_prog = sum(v * w for v, w in pr_parts) / sum(w for _, w in pr_parts)
        prog = min(68.0, raw_prog) if cpu_tier is None else raw_prog
        if hw["upgradeable_ram"] is True and "upgradeable_ram" in intent.feature_preferences:
            prog = min(100.0, prog + 4.0)

    # 7. Build quality (only when chassis material is actually verified)
    build_q: float | None = None
    chassis = (hw["chassis_material"] or "").lower()
    if chassis:
        if any(m in chassis for m in ("magnesium", "carbon", "cnc", "unibody")):
            build_q = 90.0
        elif "aluminum" in chassis or "aluminium" in chassis or "metal" in chassis:
            build_q = 82.0
        elif "plastic" in chassis:
            build_q = 52.0

    # NOTE: budget_fit is intentionally EXCLUDED from suitability MCDA!
    # Price vs budget is a strict hard constraint, NOT an evidence-availability bonus.
    return {
        "performance": round(perf, 1) if perf is not None else None,
        "gpu_compute": round(gpu_score, 1) if gpu_score is not None else None,
        "display": round(display_score, 1) if display_score is not None else None,
        "portability": round(portability, 1) if portability is not None else None,
        "battery": round(battery, 1) if battery is not None else None,
        "programming_fit": round(prog, 1) if prog is not None else None,
        "build_quality": round(build_q, 1) if build_q is not None else None,
    }


def compute_intent_weights(intent: DiscoveryIntent) -> dict[str, float]:
    """Derive normalized MCDA weights dynamically from user requirements.

    When the user names explicit priorities (features or specific use cases),
    baseline noise shrinks to light tie-breakers so requested features dominate
    ranking decisively. Broad queries without explicit priorities fall back to
    balanced all-round baselines. Zero pre-ranking or hardcoded brand bias.
    """
    uses = set(intent.use_cases)
    feats = set(intent.feature_preferences)
    has_explicit_priority = bool(feats or (uses - {"student"}))
    if has_explicit_priority:
        w: dict[str, float] = {
            "performance": 0.08,
            "gpu_compute": 0.04 if any(k in uses for k in ("gaming", "ml_ai", "cad_3d")) else 0.0,
            "display": 0.06,
            "portability": 0.06,
            "battery": 0.06,
            "programming_fit": 0.03,
            "build_quality": 0.02,
        }
    else:
        w = {
            "performance": 0.18,
            "gpu_compute": 0.0,
            "display": 0.18,
            "portability": 0.18,
            "battery": 0.16,
            "programming_fit": 0.08,
            "build_quality": 0.06,
        }

    if "student" in uses and not any(k in uses for k in ("gaming", "cad_3d", "ml_ai")):
        if "lightweight" not in feats:
            w["portability"] += 0.08
        if "long_battery" not in feats:
            w["battery"] += 0.06
        w["build_quality"] += 0.04
        w["performance"] += 0.03
    if "lightweight" in feats or "ultrabook" in uses:
        w["portability"] += 0.40
        w["battery"] += 0.06
    if "good_display" in feats:
        w["display"] += 0.42
    if "long_battery" in feats:
        w["battery"] += 0.42
    if "high_cpu" in feats:
        w["performance"] += 0.46
    if "gaming" in uses or "gaming_graphics" in feats:
        w["gpu_compute"] += 0.44
        w["performance"] += 0.14
    if "ml_ai" in uses or "ai_ml" in feats:
        w["gpu_compute"] += 0.44
        w["programming_fit"] += 0.28
        w["performance"] += 0.12
    if "cad_3d" in uses or "workstation" in uses or (
        "powerful_performance" in feats and "high_cpu" not in feats
    ):
        w["performance"] += 0.32
        if "high_cpu" not in feats and any(
            k in uses for k in ("cad_3d", "workstation", "gaming", "ml_ai")
        ):
            w["gpu_compute"] += 0.30
    if "creator" in uses or "video_editing" in feats:
        w["display"] += 0.22
        w["performance"] += 0.18
        w["gpu_compute"] += 0.12
    if "coding" in uses or "programming" in feats:
        w["programming_fit"] += 0.38
        w["battery"] += 0.06
    if "upgradeable_ram" in feats:
        w["programming_fit"] += 0.06
    if "quiet_cool" in feats:
        w["build_quality"] += 0.08

    # Explicitly down-weight dimensions the user marked as secondary / less important.
    for sec_dim in intent.secondary_dimensions:
        if sec_dim in w:
            w[sec_dim] = w[sec_dim] * 0.20

    total = sum(w.values()) or 1.0
    return {k: round(v / total, 4) for k, v in w.items()}


def _query_critical_missing_attrs(hw: dict[str, Any], intent: DiscoveryIntent) -> list[str]:
    """Identify missing specs that materially affect confidence for THIS specific query."""
    missing: list[str] = []
    feats = set(intent.feature_preferences)
    uses = set(intent.use_cases)
    if ("lightweight" in feats or "ultrabook" in uses) and hw["weight_kg"] is None:
        missing.append("weight_kg")
    if "good_display" in feats and not (hw["panel_raw"] or hw["res_raw"]):
        missing.append("display")
    if ("coding" in uses or "programming" in feats or "high_cpu" in feats) and hw["cpu_tier"] is None:
        missing.append("cpu")
    if ("coding" in uses or "programming" in feats) and hw["ram_gb"] is None:
        missing.append("ram_gb")
    if ("gaming" in uses or "ml_ai" in uses or "cad_3d" in uses) and hw["gpu_tier"] is None:
        missing.append("gpu")
    if "long_battery" in feats and hw["battery_wh"] is None and hw["battery_runtime_wifi_h"] is None:
        missing.append("battery_wh")
    return list(dict.fromkeys(missing))


def _compute_evidence_confidence(
    card: dict[str, Any],
    hw: dict[str, Any],
    critical_missing: list[str],
) -> tuple[str, int, str]:
    """Compute evidence quality COMPLETELY SEPARATELY from match_score."""
    ev_in = card.get("evidence_summary") or {}
    rev_in = card.get("review_summary") or {}
    specs = card.get("specifications") or []
    verified_spec_count = sum(1 for s in specs if s.get("is_verified"))
    has_price = card.get("price_inr") is not None
    pro_exact = int(rev_in.get("pro_review_exact_count") or ev_in.get("pro_review_exact_count") or 0)
    pro_family = int(rev_in.get("pro_review_family_count") or ev_in.get("pro_review_family_count") or 0)
    owner_cnt = int(rev_in.get("owner_review_count") or ev_in.get("owner_review_count") or 0)

    ev_score = 0
    ev_score += min(45, verified_spec_count * 9)
    if has_price:
        ev_score += 20
    if pro_exact > 0:
        ev_score += 20
    elif pro_family > 0:
        ev_score += 10
    if owner_cnt > 0:
        ev_score += 15
    ev_score = min(100, ev_score)

    # Cap confidence honestly when query-critical attributes are missing!
    if verified_spec_count >= 4 and not critical_missing and (has_price or pro_exact > 0 or owner_cnt > 0):
        level = "high"
    elif (verified_spec_count >= 2 or has_price or pro_exact > 0 or pro_family > 0 or owner_cnt > 0):
        level = "medium"
    else:
        level = "low"

    if pro_exact > 0:
        review_scope = "exact_config"
    elif pro_family > 0:
        review_scope = "family_only"
    else:
        review_scope = "none"
    return level, ev_score, review_scope


def _classify_evidence_readiness(
    *,
    hc_status: str,
    match_score: float,
    ev_level: str,
    critical_missing: list[str],
    verified_spec_count: int,
    has_price: bool,
    budget_requested: bool,
    known_weight_coverage: float,
) -> str:
    """Classify candidate into an honest qualification tier (never a ranking bonus)."""
    if hc_status == "failed":
        return "does_not_meet_requirements"
    if ev_level == "low" or verified_spec_count < 2:
        return "insufficiently_verified"
    if (
        hc_status == "satisfied"
        and match_score >= 68.0
        and ev_level in {"high", "medium"}
        and not critical_missing
        and known_weight_coverage >= 0.65
        and (not budget_requested or has_price)
    ):
        return "recommended"
    if match_score >= 62.0:
        return "promising_needs_verification"
    return "insufficiently_verified"


_SLIGHT_OVER_BUDGET_MAX_PCT = 22.0
_STRONG_FIT_FOR_SLIGHT_OVER = 72.0
_EXCEPTIONAL_FIT_FOR_SUBSTANTIAL_OVER = 88.0


def evaluate_budget_status(
    price_inr: Decimal | str | None,
    budget_max_inr: Decimal | None,
    *,
    is_reference_price: bool = False,
) -> dict[str, Any]:
    """Compute honest, transparent budget evaluation for Indian & converted international prices."""
    if budget_max_inr is None:
        return {
            "status": "no_budget_limit" if price_inr is not None else "price_unavailable",
            "budget_max_inr": None,
            "price_inr": str(price_inr) if price_inr is not None else None,
            "delta_inr": None,
            "over_budget_amount_inr": None,
            "over_budget_pct": None,
            "is_reference_price": is_reference_price,
            "label": "No budget limit" if price_inr is not None else "Price unavailable",
        }

    if price_inr is None:
        return {
            "status": "price_unavailable",
            "budget_max_inr": str(budget_max_inr),
            "price_inr": None,
            "delta_inr": None,
            "over_budget_amount_inr": None,
            "over_budget_pct": None,
            "is_reference_price": False,
            "label": "Price unavailable",
        }

    p_dec = price_inr if isinstance(price_inr, Decimal) else Decimal(str(price_inr))
    diff = p_dec - budget_max_inr
    ref_tag = " (intl. ref.)" if is_reference_price else ""

    if diff < Decimal("0"):
        return {
            "status": "within_budget",
            "budget_max_inr": str(budget_max_inr),
            "price_inr": str(p_dec),
            "delta_inr": str(diff),
            "over_budget_amount_inr": "0.00",
            "over_budget_pct": 0.0,
            "is_reference_price": is_reference_price,
            "label": f"Within budget{ref_tag}",
        }
    if diff == Decimal("0"):
        return {
            "status": "at_budget",
            "budget_max_inr": str(budget_max_inr),
            "price_inr": str(p_dec),
            "delta_inr": "0.00",
            "over_budget_amount_inr": "0.00",
            "over_budget_pct": 0.0,
            "is_reference_price": is_reference_price,
            "label": f"At budget{ref_tag}",
        }

    pct_over = round(float(diff / budget_max_inr * Decimal("100")), 1) if budget_max_inr > 0 else 0.0
    if pct_over <= _SLIGHT_OVER_BUDGET_MAX_PCT:
        return {
            "status": "slightly_over_budget",
            "budget_max_inr": str(budget_max_inr),
            "price_inr": str(p_dec),
            "delta_inr": str(diff),
            "over_budget_amount_inr": str(diff),
            "over_budget_pct": pct_over,
            "is_reference_price": is_reference_price,
            "label": f"{_fmt_inr(diff)} above budget (+{pct_over:g}%){ref_tag}",
        }
    return {
        "status": "substantially_over_budget",
        "budget_max_inr": str(budget_max_inr),
        "price_inr": str(p_dec),
        "delta_inr": str(diff),
        "over_budget_amount_inr": str(diff),
        "over_budget_pct": pct_over,
        "is_reference_price": is_reference_price,
        "label": f"{_fmt_inr(diff)} above budget (+{pct_over:g}%){ref_tag}",
    }


def score_and_annotate_card(
    card: dict[str, Any],
    intent: DiscoveryIntent,
    *,
    is_exact_sku: bool = False,
) -> tuple[dict[str, Any], float, float, float]:
    """Score a product card using brand-neutral MCDA + strict separation of evidence.

    Returns (annotated_card, match_score_0_100, performance_0_100, portability_0_100).
    """
    brand = str(card.get("brand") or "").strip()
    title = str(card.get("title") or "")
    hw = _extract_hardware_profile(card)
    dims = _dimension_scores(hw, intent)
    weights = compute_intent_weights(intent)
    critical_missing = _query_critical_missing_attrs(hw, intent)

    satisfied_reqs: list[str] = []
    failed_reqs: list[str] = []
    unverified_reqs: list[str] = []
    reasons: list[str] = []
    tradeoffs: list[str] = []
    likely_over_budget = False

    if is_exact_sku:
        reasons.append("Exact SKU / model-number match")
        satisfied_reqs.append("Exact SKU match")

    # ------------------------------------------------------------------
    # 1. Strict hard constraints (NEVER overridden by soft scores)
    # ------------------------------------------------------------------
    excl_brands = [b.lower() for b in (intent.exclusions.get("exclude_brands") or [])]
    if excl_brands and brand.lower() in excl_brands:
        failed_reqs.append(f"Excluded brand ({brand})")

    if intent.brand and brand and brand.lower() != intent.brand.lower():
        failed_reqs.append(f"Brand ({brand}) does not match requested {intent.brand}")

    price_str = card.get("price_inr")
    price_prov = card.get("price_provenance") or {}
    is_intl_ref = bool(price_prov.get("is_international_reference"))
    budget_status = evaluate_budget_status(
        price_str,
        intent.budget_max_inr,
        is_reference_price=is_intl_ref,
    )
    b_stat = budget_status["status"]
    if intent.budget_max_inr is not None:
        if price_str is not None:
            p_dec = Decimal(str(price_str))
            ref_suffix = " (converted intl. reference)" if is_intl_ref else ""
            if b_stat in {"within_budget", "at_budget"}:
                cmp_sym = "=" if b_stat == "at_budget" else "≤"
                satisfied_reqs.append(
                    f"Within budget ({_fmt_inr(p_dec)} {cmp_sym} {_fmt_inr(intent.budget_max_inr)}){ref_suffix}"
                )
                reasons.append(
                    f"{'At budget' if b_stat == 'at_budget' else 'Priced within budget'} at "
                    f"{_fmt_inr(p_dec)}{ref_suffix}"
                )
            elif b_stat == "slightly_over_budget":
                over_amt = Decimal(str(budget_status["over_budget_amount_inr"]))
                pct_over = float(budget_status["over_budget_pct"])
                failed_reqs.append(
                    f"Price {_fmt_inr(p_dec)} is {_fmt_inr(over_amt)} (+{pct_over:g}%) above "
                    f"{_fmt_inr(intent.budget_max_inr)}{ref_suffix}"
                )
                tradeoffs.append(
                    f"{_fmt_inr(over_amt)} (+{pct_over:g}%) above budget{ref_suffix} — "
                    "consider only if fit justifies extra cost"
                )
            else:
                over_amt = Decimal(str(budget_status["over_budget_amount_inr"]))
                pct_over = float(budget_status["over_budget_pct"])
                failed_reqs.append(
                    f"Price {_fmt_inr(p_dec)} exceeds budget by {_fmt_inr(over_amt)} (+{pct_over:g}%){ref_suffix}"
                )
                tradeoffs.append(
                    f"Substantially above budget (+{_fmt_inr(over_amt)}, +{pct_over:g}%){ref_suffix}"
                )
        else:
            gpu_tier = hw["gpu_tier"]
            b_fmt = _fmt_inr(intent.budget_max_inr)
            if (
                (intent.budget_max_inr <= Decimal("160000") and gpu_tier is not None and gpu_tier >= 9.0)
                or (
                    intent.budget_max_inr <= Decimal("100000")
                    and gpu_tier is not None
                    and gpu_tier >= _FLAGSHIP_GPU_THRESHOLD
                )
            ):
                likely_over_budget = True
                unverified_reqs.append(
                    f"Price unavailable — flagship GPU ({hw['gpu_label']}) likely exceeds {b_fmt}"
                )
                tradeoffs.append(
                    f"Unpriced flagship GPU tier ({hw['gpu_label']}) likely exceeds {b_fmt} budget"
                )
            elif (
                intent.budget_max_inr <= Decimal("90000")
                and gpu_tier is not None
                and gpu_tier >= 8.0
            ):
                likely_over_budget = True
                unverified_reqs.append(
                    f"Price unavailable — high-tier GPU ({hw['gpu_label']}) may exceed {b_fmt}"
                )
                tradeoffs.append(
                    f"Price unverified; {hw['gpu_label']} configurations often exceed {b_fmt}"
                )
            else:
                unverified_reqs.append(f"Price unavailable — cannot verify ≤ {b_fmt}")
                tradeoffs.append("Live INR price unavailable — verify current price before buying")

    # Explicit GPU requirement (supports "RTX 4060 or better" via tier comparison)
    req_gpu = intent.required_specs.get("gpu")
    unverified_spec_constraint = False
    if req_gpu:
        req_tier, req_gpu_label = parse_gpu_tier(str(req_gpu))
        cand_tier = hw["gpu_tier"]
        if req_tier is not None and cand_tier is not None:
            if cand_tier >= req_tier:
                satisfied_reqs.append(f"GPU meets {req_gpu} ({hw['gpu_raw'] or hw['gpu_label']})")
                reasons.append(f"GPU meets requirement ({hw['gpu_raw'] or hw['gpu_label']} ≥ {req_gpu})")
            else:
                failed_reqs.append(
                    f"Verified GPU ({hw['gpu_raw'] or hw['gpu_label']}) is below {req_gpu_label or req_gpu}"
                )
        elif cand_tier is None:
            unverified_spec_constraint = True
            unverified_reqs.append(f"{req_gpu} GPU unverified")
            tradeoffs.append(f"GPU spec missing — cannot verify {req_gpu} requirement")

    # Explicit RAM requirement (>= comparator)
    req_ram = intent.required_specs.get("ram_gb")
    if req_ram is not None:
        req_ram_int = int(req_ram)
        cand_ram = hw["ram_gb"]
        if cand_ram is not None:
            if cand_ram >= req_ram_int:
                satisfied_reqs.append(f"RAM meets {req_ram_int}GB ({cand_ram}GB)")
                reasons.append(f"{cand_ram}GB RAM meets {req_ram_int}GB+ requirement")
            else:
                failed_reqs.append(f"Verified RAM ({cand_ram}GB) is below {req_ram_int}GB requirement")
        else:
            unverified_spec_constraint = True
            unverified_reqs.append(f"{req_ram_int}GB RAM unverified")
            tradeoffs.append(f"RAM spec missing — cannot verify {req_ram_int}GB requirement")

    # Explicit maximum weight requirement (<= comparator)
    req_max_wt = intent.required_specs.get("max_weight_kg")
    if req_max_wt is not None:
        max_wt_f = float(req_max_wt)
        cand_wt = hw["weight_kg"]
        if cand_wt is not None:
            if cand_wt <= max_wt_f:
                satisfied_reqs.append(f"Weight meets ≤ {max_wt_f:.2f} kg ({cand_wt:.2f} kg)")
                reasons.append(f"Verified weight {cand_wt:.2f} kg ≤ {max_wt_f:.2f} kg limit")
            else:
                failed_reqs.append(f"Verified weight ({cand_wt:.2f} kg) exceeds {max_wt_f:.2f} kg limit")
        else:
            unverified_spec_constraint = True
            unverified_reqs.append(f"Weight ≤ {max_wt_f:.2f} kg unverified")
            tradeoffs.append(f"Weight spec missing — cannot verify ≤ {max_wt_f:.2f} kg limit")

    # ------------------------------------------------------------------
    # 2. Pure Suitability MCDA score (known-only renormalization!)
    #    Missing dimensions = UNKNOWN (excluded from denominator, NOT 50.0).
    #    ZERO review-count, spec-count, or price-presence inflation!
    # ------------------------------------------------------------------
    # Compute suitability strictly across known weighted dimensions
    weighted_sum = 0.0
    total_w = 0.0
    all_w = 0.0
    for dim_key, wt in weights.items():
        if wt <= 0:
            continue
        all_w += wt
        raw_val = dims.get(dim_key)
        if raw_val is None:
            continue  # TRUE UNKNOWN: do not dilute toward 50.0!
        weighted_sum += raw_val * wt
        total_w += wt

    known_weight_coverage = (total_w / all_w) if all_w > 0 else 0.0
    missing_weighted_coverage = max(0.0, 1.0 - known_weight_coverage)
    match_score = (weighted_sum / total_w) if total_w > 0 else _FALLBACK_UNKNOWN_SCORE

    # Exact SKU/family lookup relevance bonus (NOT brand bias!)
    lookup_bonus = 0.0
    if is_exact_sku:
        lookup_bonus = 12.0
    elif intent.product_family and intent.product_family.lower() in title.lower():
        lookup_bonus = 8.0

    match_score = round(max(0.0, min(100.0, match_score + lookup_bonus)), 1)

    # Confidence-aware conservative ranking score (prevents missing-data inflation):
    # - Known criteria contribute their exact verified `weighted_sum`.
    # - Missing weighted criteria contribute at the neutral uncertainty prior (50.0), NOT 90+ and NOT 0.
    # - Therefore, deleting a verified good spec (>50) strictly lowers `ranking_score`, and a
    #   product missing a heavily weighted requested spec (e.g. battery) cannot beat a competitor
    #   whose verified specs match or exceed it.
    missing_weight = max(0.0, all_w - total_w)
    conservative_raw = (
        (weighted_sum + missing_weight * _FALLBACK_UNKNOWN_SCORE) / all_w
        if all_w > 0
        else _FALLBACK_UNKNOWN_SCORE
    )
    ranking_score = round(max(0.0, min(100.0, conservative_raw + lookup_bonus)), 1)

    # ------------------------------------------------------------------
    # 3. Transparent human-readable reasons & tradeoffs (no fake claims)
    # ------------------------------------------------------------------
    if dims["display"] is not None and dims["display"] >= 82.0:
        d_bits = [x for x in (hw["panel_raw"], hw["res_raw"]) if x]
        reasons.append(f"Strong display specs ({' '.join(d_bits) or 'high-tier panel'})")
    wants_light = "lightweight" in intent.feature_preferences or "ultrabook" in intent.use_cases
    wants_dgpu = any(k in intent.use_cases for k in ("gaming", "ml_ai", "cad_3d"))
    if dims["portability"] is not None and dims["portability"] >= 76.0 and hw["weight_kg"] is not None:
        reasons.append(f"Verified lightweight build ({hw['weight_kg']:.2f} kg)")
    elif dims["portability"] is not None and dims["portability"] <= 44.0 and wants_light:
        tradeoffs.append(
            f"Heavier chassis ({hw['weight_kg']:.2f} kg)" if hw["weight_kg"] else "Heavier chassis form factor"
        )
    if hw["weight_kg"] is None and wants_light:
        tradeoffs.append("Weight unknown — verify portability before buying")
    if dims["battery"] is not None and dims["battery"] >= 74.0:
        if hw["battery_runtime_wifi_h"] is not None:
            reasons.append(f"Measured Wi-Fi battery runtime ({hw['battery_runtime_wifi_h']:.1f} h)")
        elif hw["battery_wh"] is not None:
            reasons.append(
                f"Large {hw['battery_wh']:.0f} Wh battery capacity (independent runtime unmeasured)"
            )
    if (
        "long_battery" in intent.feature_preferences
        and hw["battery_runtime_wifi_h"] is None
        and hw["battery_wh"] is not None
    ):
        tradeoffs.append(
            f"Battery runtime not independently measured — {hw['battery_wh']:.0f} Wh is capacity only"
        )
    if dims["gpu_compute"] is not None and dims["gpu_compute"] >= 70.0 and wants_dgpu:
        reasons.append(f"Capable dedicated GPU ({hw['gpu_raw'] or hw['gpu_label']})")
    if hw["cpu_raw"] and dims["performance"] is not None and dims["performance"] >= 75.0:
        reasons.append(f"Strong processor ({hw['cpu_raw']})")
    if not reasons:
        reasons.append("Relevant category match based on available verified attributes")

    if critical_missing:
        tradeoffs.append(
            "Key specs missing for this query: " + ", ".join(k.replace("_", " ") for k in critical_missing[:3])
        )
    elif hw["missing_attributes"]:
        tradeoffs.append(
            "Missing verified specs: " + ", ".join(k.replace("_", " ") for k in hw["missing_attributes"][:3])
        )

    # Hard constraint status & ranking tier (strict ordering guarantee)
    if failed_reqs:
        hc_status = "failed"
    elif unverified_reqs:
        hc_status = "unverified"
    else:
        hc_status = "satisfied"

    ev_level, ev_score, review_scope = _compute_evidence_confidence(card, hw, critical_missing)
    specs = card.get("specifications") or []
    verified_spec_count = sum(1 for s in specs if s.get("is_verified"))
    rev_in = card.get("review_summary") or {}

    evidence_readiness = _classify_evidence_readiness(
        hc_status=hc_status,
        match_score=match_score,
        ev_level=ev_level,
        critical_missing=critical_missing,
        verified_spec_count=verified_spec_count,
        has_price=price_str is not None,
        budget_requested=intent.budget_max_inr is not None,
        known_weight_coverage=known_weight_coverage,
    )

    # Ranking constraint tier (mathematically ordered, zero evidence-density bonus):
    # - Tier 0: compliant (within/at budget) OR unpriced non-flagship WITH >=60% known query weights.
    # - Tier 1: non-failed compliant/unpriced with <60% known weights.
    # - Tier 2: unverified explicit spec constraint OR likely-over-budget flagship GPU.
    # - Tier 3: strong fit slightly over budget (<=22%, fit>=72) OR exceptional fit (>88)
    #           substantially over budget — visible with explicit budget delta, never jumps ahead
    #           of budget-compliant options.
    # - Tier 4: verified hard-constraint failure (ALWAYS last).
    non_budget_failed = any(not r.startswith("Price ") for r in failed_reqs)
    strong_slight_over = (
        not non_budget_failed
        and b_stat == "slightly_over_budget"
        and match_score >= _STRONG_FIT_FOR_SLIGHT_OVER
    )
    exceptional_sub_over = (
        not non_budget_failed
        and b_stat == "substantially_over_budget"
        and match_score >= _EXCEPTIONAL_FIT_FOR_SUBSTANTIAL_OVER
    )
    # Workload-suitability mismatch guards (brand-neutral, pure hardware suitability):
    # - If user explicitly requested a GPU-intensive workload (gaming / ML / CAD), an integrated-only
    #   GPU (<45) should not rank in Tier 0 ahead of discrete-GPU laptops.
    # - If user explicitly requested lightweight, a verified heavy chassis (>2.3 kg) should sit
    #   in Tier 2 behind verified lighter options (without hiding it completely).
    workload_gpu_mismatch = wants_dgpu and (
        dims["gpu_compute"] is None or dims["gpu_compute"] < 45.0
    )
    if workload_gpu_mismatch:
        tradeoffs.append(
            "Dedicated GPU missing or integrated-only — limited suitability for requested GPU-intensive workload"
        )
    heavy_for_lightweight = (
        wants_light
        and hw["weight_kg"] is not None
        and hw["weight_kg"] > 2.3
    )
    heavy_for_student = (
        "student" in intent.use_cases
        and not wants_dgpu
        and hw["weight_kg"] is not None
        and hw["weight_kg"] > 2.2
    )
    if heavy_for_lightweight:
        tradeoffs.append(
            f"Heavy chassis ({hw['weight_kg']:.2f} kg) relative to lightweight preference"
        )
    elif heavy_for_student:
        tradeoffs.append(
            f"Heavy chassis ({hw['weight_kg']:.2f} kg) — less practical for daily student carry"
        )

    if hc_status == "failed" and not strong_slight_over and not exceptional_sub_over:
        rank_tier = 4
    elif strong_slight_over or exceptional_sub_over:
        rank_tier = 3
    elif (
        unverified_spec_constraint
        or likely_over_budget
        or workload_gpu_mismatch
        or heavy_for_lightweight
        or heavy_for_student
    ):
        rank_tier = 2
    elif all_w > 0 and known_weight_coverage < 0.60:
        rank_tier = 1
    else:
        rank_tier = 0

    if strong_slight_over:
        budget_status["justification"] = (
            f"Strong technical fit ({match_score:.1f}/100) slightly above budget "
            f"by {_fmt_inr(Decimal(str(budget_status['over_budget_amount_inr'])))} "
            f"(+{budget_status['over_budget_pct']:g}%)."
        )
    elif exceptional_sub_over:
        budget_status["justification"] = (
            f"Exceptional technical fit ({match_score:.1f}/100), though substantially above budget "
            f"(+{_fmt_inr(Decimal(str(budget_status['over_budget_amount_inr'])))})."
        )

    enriched = {
        **card,
        "match_score": match_score,
        "ranking_score": ranking_score,
        "evidence_confidence": ev_level,
        "evidence_score": ev_score,
        "evidence_readiness": evidence_readiness,
        "hard_constraints_status": hc_status,
        "budget_status": budget_status,
        "evidence_summary": {
            "verified_spec_count": verified_spec_count,
            "total_spec_count": len(specs),
            "has_live_or_cached_price": price_str is not None,
            "pro_review_count": int(rev_in.get("pro_review_count") or 0),
            "pro_review_exact_count": int(rev_in.get("pro_review_exact_count") or 0),
            "pro_review_family_count": int(rev_in.get("pro_review_family_count") or 0),
            "owner_review_count": int(rev_in.get("owner_review_count") or 0),
            "review_scope": review_scope,
            "critical_missing_for_query": critical_missing,
        },
        "ranking_breakdown": {
            "weights": weights,
            "dimensions": dims,
            "verified_attributes": hw["verified_attributes"],
            "missing_attributes": hw["missing_attributes"],
            "critical_missing_for_query": critical_missing,
            "review_scope": review_scope,
            "unknown_handling": "conservative_neutral_prior_for_ranking",
            "known_criterion_contribution": round(weighted_sum, 2),
            "known_weight_coverage": round(known_weight_coverage, 3),
            "missing_weighted_coverage": round(missing_weighted_coverage, 3),
            "suitability_score": match_score,
            "ranking_score": ranking_score,
            "battery_evidence_type": hw["battery_evidence_type"],
            "battery_test_methodology": hw["battery_test_methodology"],
            "display_measured": hw["display_measured"],
            "hardware_snapshot": {
                "cpu": hw["cpu_raw"],
                "gpu": hw["gpu_raw"],
                "ram_gb": hw["ram_gb"],
                "storage_gb": hw["storage_gb"],
                "panel_type": hw["panel_raw"],
                "resolution": hw["res_raw"],
                "refresh_hz": hw["refresh_hz"],
                "brightness_nits": hw["brightness_nits"],
                "color_gamut": hw["color_gamut"],
                "color_accuracy_delta_e": hw["color_accuracy_delta_e"],
                "display_inches": hw["display_inches"],
                "weight_kg": hw["weight_kg"],
                "battery_wh": hw["battery_wh"],
                "battery_runtime_wifi_h": hw["battery_runtime_wifi_h"],
            },
            "affordability_confidence": (
                "confirmed_official_brand_india"
                if card.get("price_source_kind") == "official_brand_indian"
                else (
                    "confirmed_indian_retail"
                    if card.get("price_source_kind") in {"verified_indian_live", "cached_indian_retailer"}
                    else (
                        "international_reference_only"
                        if card.get("price_source_kind") == "converted_international_reference"
                        else (
                            "community_reference_only"
                            if card.get("price_source_kind") == "community_verified"
                            else "unverified_price_unavailable"
                        )
                    )
                )
            ),
            "rank_tier": rank_tier,
            "note": (
                "Suitability score reflects verified specs only. Competitive ranking uses "
                "confidence-aware scoring (missing weighted criteria at 50.0 neutral prior) "
                "so missing data cannot inflate a product's position."
            ),
        },
        "satisfied_requirements": list(dict.fromkeys(satisfied_reqs)),
        "satisfied_preferences": list(dict.fromkeys(satisfied_reqs)),
        "failed_requirements": list(dict.fromkeys(failed_reqs)),
        "unverified_requirements": list(dict.fromkeys(unverified_reqs)),
        "match_reasons": list(dict.fromkeys(reasons))[:4],
        "tradeoffs": list(dict.fromkeys(tradeoffs))[:3],
        "_is_exact_sku": is_exact_sku,
        "_rank_tier": rank_tier,
        "_ranking_score": ranking_score,
        "_perf_score": dims["performance"] if dims["performance"] is not None else -1.0,
        "_port_score": dims["portability"] if dims["portability"] is not None else -1.0,
    }
    return (
        enriched,
        match_score,
        float(dims["performance"] if dims["performance"] is not None else _FALLBACK_UNKNOWN_SCORE),
        float(dims["portability"] if dims["portability"] is not None else _FALLBACK_UNKNOWN_SCORE),
    )


def build_benchmarks_summary(measurements: list[Any]) -> dict[str, Any]:
    """Build a canonical benchmark summary dict from BenchmarkMeasurement ORM rows.

    Shared by Discovery and Comparison so both engines evaluate identical measured
    battery runtime and display brightness evidence.
    """
    entry: dict[str, Any] = {}
    for bm in measurements:
        metric = getattr(bm, "metric_name", None)
        val = getattr(bm, "value_numeric", None)
        if val is None:
            continue
        if metric == "Wi-Fi Web Surfing Battery Runtime" and "battery_runtime_wifi_h" not in entry:
            entry["battery_runtime_wifi_h"] = float(val)
            entry["battery_test_methodology"] = getattr(bm, "test_methodology", None)
        elif metric == "Display Peak Brightness" and "display_peak_brightness_nits" not in entry:
            entry["display_peak_brightness_nits"] = float(val)
            entry["display_test_methodology"] = getattr(bm, "test_methodology", None)
    return entry


def candidate_ranking_sort_key(card: dict[str, Any]) -> tuple[int, int, float, float, str]:
    """Canonical merit ordering key shared by Discovery and Comparison verdicts.

    Orders strictly by exact-SKU flag, hard-constraint / suitability rank_tier,
    confidence-aware ranking_score, pure match_score, and stable title tie-break.
    """
    _fallback_tier = {"satisfied": 0, "unverified": 2, "failed": 4}
    rb = card.get("ranking_breakdown") or {}
    rt = card.get("_rank_tier")
    if not isinstance(rt, int):
        rb_rt = rb.get("rank_tier")
        rt = rb_rt if isinstance(rb_rt, int) else _fallback_tier.get(
            str(card.get("hard_constraints_status") or "satisfied"), 2
        )
    rs = card.get("_ranking_score")
    if not isinstance(rs, (int, float)):
        rb_rs = rb.get("ranking_score")
        rs = float(rb_rs) if isinstance(rb_rs, (int, float)) else float(
            card.get("ranking_score") or card.get("match_score") or 0.0
        )
    ms = float(card.get("match_score") or 0.0)
    return (
        0 if card.get("_is_exact_sku") else 1,
        rt,
        -float(rs),
        -ms,
        str(card.get("title") or ""),
    )


def _normalize_family_key(card: dict[str, Any]) -> str:
    """Normalize family slug so sub-SKU suffixes like (UX8406)/(UX8407); collapse cleanly."""
    raw = str(card.get("family_name") or card.get("family_slug") or card.get("title") or "")
    cleaned = re.sub(r"\([^)]*\)", "", raw).strip(" ;:,.-")
    cleaned = re.sub(r"\bux\d{4}[a-z0-9]*\b", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" ;:,.-").lower()
    if not cleaned:
        return str(card.get("product_id") or card.get("variant_id"))
    return cleaned


def sort_and_group_cards(
    cards: list[dict[str, Any]],
    sort_by: str,
    *,
    group_by_family: bool = True,
    max_per_brand_top: int | None = 2,
    top_window: int = 10,
    diversity_score_band: float = 15.0,
) -> list[dict[str, Any]]:
    """Sort strictly by exact-SKU & constraint tier first, then pure suitability score."""
    _fallback_tier = {"satisfied": 0, "unverified": 2, "failed": 4}

    def _get_tier(c: dict[str, Any]) -> int:
        rt = c.get("_rank_tier")
        if isinstance(rt, int):
            return rt
        rb_rt = (c.get("ranking_breakdown") or {}).get("rank_tier")
        if isinstance(rb_rt, int):
            return rb_rt
        return _fallback_tier.get(str(c.get("hard_constraints_status") or "satisfied"), 2)

    def _clean(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for c in items:
            cp = dict(c)
            cp.pop("_is_exact_sku", None)
            cp.pop("_rank_tier", None)
            cp.pop("_ranking_score", None)
            cp.pop("_perf_score", None)
            cp.pop("_port_score", None)
            out.append(cp)
        return out

    def _get_rank_score(c: dict[str, Any]) -> float:
        rs = c.get("_ranking_score")
        if isinstance(rs, (int, float)):
            return float(rs)
        rb_rs = (c.get("ranking_breakdown") or {}).get("ranking_score")
        if isinstance(rb_rs, (int, float)):
            return float(rb_rs)
        return float(c.get("match_score") or 0.0)

    if sort_by == "price_asc":
        ordered = sorted(
            cards,
            key=lambda c: (
                0 if c.get("_is_exact_sku") else 1,
                _get_tier(c),
                0 if c.get("price_inr") is not None else 1,
                Decimal(c["price_inr"]) if c.get("price_inr") is not None else Decimal("999999999"),
                -float(c.get("match_score") or 0),
                str(c.get("title") or ""),
            ),
        )
    elif sort_by == "performance":
        ordered = sorted(
            cards,
            key=lambda c: (
                0 if c.get("_is_exact_sku") else 1,
                _get_tier(c),
                -(float(c["_perf_score"]) if c.get("_perf_score") is not None else -1.0),
                -float(c.get("match_score") or 0),
                str(c.get("title") or ""),
            ),
        )
    elif sort_by == "portability":
        ordered = sorted(
            cards,
            key=lambda c: (
                0 if c.get("_is_exact_sku") else 1,
                _get_tier(c),
                -(float(c["_port_score"]) if c.get("_port_score") is not None else -1.0),
                -float(c.get("match_score") or 0),
                str(c.get("title") or ""),
            ),
        )
    else:
        ordered = sorted(
            cards,
            key=lambda c: (
                0 if c.get("_is_exact_sku") else 1,
                _get_tier(c),
                -_get_rank_score(c),
                -float(c.get("match_score") or 0),
                str(c.get("title") or ""),
            ),
        )

    if not group_by_family:
        return _clean(ordered)

    representatives: list[dict[str, Any]] = []
    fam_index: dict[str, int] = {}
    for c in ordered:
        fam_key = _normalize_family_key(c)
        if fam_key not in fam_index:
            rep = dict(c)
            rep["sibling_config_count"] = 0
            rep["sibling_variants_preview"] = []
            fam_index[fam_key] = len(representatives)
            representatives.append(rep)
        else:
            rep = representatives[fam_index[fam_key]]
            rep["sibling_config_count"] = int(rep["sibling_config_count"]) + 1
            preview: list[dict[str, Any]] = rep["sibling_variants_preview"]
            if len(preview) < 3:
                preview.append(
                    {
                        "variant_id": c.get("variant_id"),
                        "variant_label": c.get("variant_label"),
                        "price_inr": c.get("price_inr"),
                    }
                )

    if max_per_brand_top is None or max_per_brand_top <= 0 or sort_by != "relevance":
        return _clean(representatives)

    # Symmetric, brand-neutral diversity guard across top_window (tier + score-band gated).
    # Prevents 4-5 consecutive same-brand items when competitive alternatives exist in the same
    # constraint tier without enforcing a 1-per-brand quota or overriding genuinely superior fits.
    top_selected: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    brand_counts: dict[str, int] = {}

    for i, cand in enumerate(representatives):
        if len(top_selected) >= top_window:
            deferred.append(cand)
            continue
        b_key = str(cand.get("brand") or "unknown").strip().lower()
        cnt = brand_counts.get(b_key, 0)
        in_consecutive_run = (
            len(top_selected) >= 2
            and str(top_selected[-1].get("brand") or "unknown").strip().lower() == b_key
            and str(top_selected[-2].get("brand") or "unknown").strip().lower() == b_key
        )
        max_for_pos = max_per_brand_top if len(top_selected) < 5 else max_per_brand_top + 1
        if cnt < max_for_pos and not in_consecutive_run:
            top_selected.append(cand)
            brand_counts[b_key] = cnt + 1
            continue
        cand_tier = _get_tier(cand)
        cand_score = float(cand.get("match_score") or 0.0)
        eff_band = diversity_score_band if len(top_selected) < 5 else min(diversity_score_band, 8.0)
        has_competitive_alt = any(
            str(alt.get("brand") or "unknown").strip().lower() != b_key
            and _get_tier(alt) == cand_tier
            and (cand_score - float(alt.get("match_score") or 0.0)) <= eff_band
            for alt in representatives[i + 1 :]
        )
        if has_competitive_alt:
            deferred.append(cand)
        else:
            top_selected.append(cand)
            brand_counts[b_key] = cnt + 1

    return _clean(top_selected + deferred)


def _primary_evidence_quality(card: dict[str, Any], intent: DiscoveryIntent) -> float:
    """Measure how strongly a candidate's PRIMARY query requirements are backed by evidence (0..1)."""
    rb = card.get("ranking_breakdown") or {}
    snap = rb.get("hardware_snapshot") or {}
    feats = set(intent.feature_preferences)
    uses = set(intent.use_cases)
    checks: list[float] = []

    if "good_display" in feats or "creator" in uses:
        disp_ev = 0.0
        if snap.get("panel_type"):
            disp_ev += 0.30
        if snap.get("resolution"):
            disp_ev += 0.25
        if snap.get("brightness_nits") is not None:
            disp_ev += 0.30
        if snap.get("refresh_hz") is not None:
            disp_ev += 0.15
        checks.append(disp_ev)

    if "long_battery" in feats:
        bat_type = rb.get("battery_evidence_type")
        if bat_type == "measured_independent":
            checks.append(1.0)
        elif bat_type == "capacity_supporting_only":
            checks.append(0.55)
        else:
            checks.append(0.0)

    if "lightweight" in feats or "ultrabook" in uses or "student" in uses:
        checks.append(1.0 if snap.get("weight_kg") is not None else 0.0)

    if "high_cpu" in feats or "coding" in uses or "programming" in feats:
        checks.append(1.0 if snap.get("cpu") is not None else 0.0)

    if "gaming" in uses or "gaming_graphics" in feats or "ml_ai" in uses or "cad_3d" in uses:
        checks.append(1.0 if snap.get("gpu") is not None else 0.0)

    if not checks:
        return float(rb.get("known_weight_coverage") or 0.5)
    return sum(checks) / len(checks)


def select_best_recommendation(
    ranked_cards: list[dict[str, Any]],
    intent: DiscoveryIntent,
) -> dict[str, Any] | None:
    """Compare top contenders head-to-head on the user's priorities before recommending.

    Does NOT blindly crown the highest ranking_score: evaluates primary requirement evidence,
    context suitability (e.g. student portability/usability), runner-up advantages, compromises,
    and priority-switch alternatives.
    """
    if not ranked_cards:
        return None

    # Prefer priced, budget-compliant candidates (tier <= 1); fall back to priced, then overall.
    compliant_priced = [
        c
        for c in ranked_cards
        if c.get("price_inr") is not None
        and ((c.get("ranking_breakdown") or {}).get("rank_tier", 0) <= 1)
    ]
    pool = compliant_priced[:8] if compliant_priced else [
        c for c in ranked_cards if c.get("price_inr") is not None
    ][:8]
    if not pool:
        pool = ranked_cards[:8]

    def _selection_score(card: dict[str, Any]) -> tuple[float, float]:
        rb = card.get("ranking_breakdown") or {}
        dims = rb.get("dimensions") or {}
        weights = rb.get("weights") or {}
        r_score = float(card.get("ranking_score") or card.get("match_score") or 0.0)
        ev_q = _primary_evidence_quality(card, intent)

        # Weighted average on PRIMARY requested dimensions only
        primary_dims: list[str] = []
        feats = set(intent.feature_preferences)
        uses = set(intent.use_cases)
        if "good_display" in feats or "creator" in uses:
            primary_dims.append("display")
        if "long_battery" in feats:
            primary_dims.append("battery")
        if "lightweight" in feats or "ultrabook" in uses:
            primary_dims.append("portability")
        if "high_cpu" in feats:
            primary_dims.append("performance")
        if "coding" in uses or "programming" in feats:
            primary_dims.append("programming_fit")
        if "gaming" in uses or "gaming_graphics" in feats or "ml_ai" in uses or "cad_3d" in uses:
            primary_dims.append("gpu_compute")

        if primary_dims:
            p_vals = [float(dims[d]) for d in primary_dims if dims.get(d) is not None]
            p_avg = (sum(p_vals) / len(p_vals)) if p_vals else r_score
            # Combine conservative ranking score, primary-requirement fit, and bounded primary-evidence coverage.
            # When primary evidence is already solid (>= 0.70), do not let minor measurement-type differences
            # override a stronger overall ranking_score; penalize genuinely weak primary evidence (< 0.70).
            composite = r_score * 0.72 + p_avg * 0.24 + min(ev_q, 0.85) * 4.0
            if ev_q < 0.70:
                composite -= (0.70 - ev_q) * 20.0
        else:
            composite = r_score * 0.90 + min(ev_q, 0.85) * 10.0
            if ev_q < 0.65:
                composite -= (0.65 - ev_q) * 18.0

        # Small tie-breaker for exact-config professional/owner review backing
        rev_sum = card.get("review_summary") or {}
        if int(rev_sum.get("pro_review_exact_count") or 0) > 0:
            composite += 1.0
        if "student" in uses and dims.get("portability") is not None:
            # Practical student portability balance (neither ultra-heavy nor penalized if weights already account)
            wt = (rb.get("hardware_snapshot") or {}).get("weight_kg")
            if wt is not None and float(wt) <= 1.55:
                composite += 1.0
        return round(composite, 3), float(weights.get("display") or 0.0)

    contenders = sorted(pool, key=lambda c: _selection_score(c)[0], reverse=True)
    winner = contenders[0]
    runner_up = contenders[1] if len(contenders) > 1 else None

    # Ensure runner-up comparison highlights the closest alternative that isn't an older budget step-down
    if len(contenders) > 2:
        top_ru = contenders[1]
        if (
            (top_ru.get("ranking_breakdown") or {}).get("battery_evidence_type") != "measured_independent"
            and Decimal(str(top_ru.get("price_inr") or "0")) > Decimal(str(winner.get("price_inr") or "0")) + Decimal("40000")
        ):
            # Keep closest contender as runner_up, while priority_alternatives still surfaces measured battery
            pass

    w_rb = winner.get("ranking_breakdown") or {}
    w_dims = w_rb.get("dimensions") or {}
    w_snap = w_rb.get("hardware_snapshot") or {}
    w_rev = winner.get("review_summary") or {}
    w_ev = winner.get("evidence_summary") or {}

    # Build verified display & battery evidence blocks
    disp_parts: list[str] = []
    if w_snap.get("display_inches"):
        disp_parts.append(f"{float(w_snap['display_inches']):g}\"")
    if w_snap.get("resolution"):
        disp_parts.append(str(w_snap["resolution"]))
    if w_snap.get("panel_type"):
        disp_parts.append(str(w_snap["panel_type"]))
    if w_snap.get("refresh_hz"):
        disp_parts.append(f"{int(w_snap['refresh_hz'])} Hz")
    if w_snap.get("brightness_nits"):
        disp_parts.append(f"{int(w_snap['brightness_nits'])} nits measured/verified")
    if w_snap.get("color_gamut"):
        disp_parts.append(str(w_snap["color_gamut"]))
    if w_snap.get("color_accuracy_delta_e") is not None:
        disp_parts.append(f"Delta-E {w_snap['color_accuracy_delta_e']}")

    display_evidence = {
        "summary": " · ".join(disp_parts) if disp_parts else "Display specs not verified",
        "measured": bool(w_rb.get("display_measured")),
        "score": w_dims.get("display"),
        "missing": [
            m
            for m in ("brightness_nits", "color_gamut")
            if (m == "brightness_nits" and w_snap.get("brightness_nits") is None)
            or (m == "color_gamut" and not w_snap.get("color_gamut"))
        ],
    }

    bat_type = w_rb.get("battery_evidence_type") or "unknown"
    if bat_type == "measured_independent" and w_snap.get("battery_runtime_wifi_h") is not None:
        bat_summary = (
            f"{float(w_snap['battery_runtime_wifi_h']):.1f} h measured Wi-Fi runtime"
            + (f" ({float(w_snap['battery_wh']):.0f} Wh)" if w_snap.get("battery_wh") else "")
        )
        bat_note = w_rb.get("battery_test_methodology") or "Independent Wi-Fi web surfing test."
    elif bat_type == "capacity_supporting_only" and w_snap.get("battery_wh") is not None:
        bat_summary = f"{float(w_snap['battery_wh']):.0f} Wh capacity (independent runtime not measured)"
        bat_note = (
            "Battery capacity is supporting specification only, not a measured runtime test; "
            f"paired with {w_snap.get('cpu') or 'its CPU'} efficiency expectations."
        )
    else:
        bat_summary = "Battery runtime and capacity unverified"
        bat_note = "No independent battery test or Wh capacity on record."

    battery_evidence = {
        "summary": bat_summary,
        "evidence_type": bat_type,
        "methodology": bat_note,
        "score": w_dims.get("battery"),
    }

    # Why it wins + advantages + compromises
    why_wins: list[str] = []
    if w_dims.get("display") is not None and w_dims["display"] >= 80.0:
        why_wins.append(f"Standout display quality ({display_evidence['summary']}).")
    if bat_type == "measured_independent":
        why_wins.append(f"Proven battery endurance ({battery_evidence['summary']}).")
    elif w_snap.get("battery_wh") is not None and float(w_snap["battery_wh"]) >= 75:
        why_wins.append(
            f"Large {float(w_snap['battery_wh']):.0f} Wh battery paired with efficient {w_snap.get('cpu') or 'hardware'}."
        )
    if w_snap.get("weight_kg") is not None and float(w_snap["weight_kg"]) <= 1.55:
        why_wins.append(f"Student-friendly {float(w_snap['weight_kg']):.2f} kg portable chassis.")
    if w_snap.get("ram_gb") and int(w_snap["ram_gb"]) >= 16:
        why_wins.append(
            f"Strong everyday headroom ({w_snap.get('cpu') or 'modern CPU'}, {int(w_snap['ram_gb'])}GB RAM"
            + (f", {int(w_snap['storage_gb'])}GB SSD" if w_snap.get("storage_gb") else "")
            + ")."
        )
    if winner.get("price_inr") and intent.budget_max_inr is not None:
        p_val = Decimal(str(winner["price_inr"]))
        if p_val <= intent.budget_max_inr:
            why_wins.append(
                f"Fits well within your {_fmt_inr(intent.budget_max_inr)} budget at {_fmt_inr(p_val)}."
            )

    advantages = list(dict.fromkeys([*(winner.get("match_reasons") or []), *why_wins]))[:4]

    compromises: list[str] = list(winner.get("tradeoffs") or [])
    if bat_type == "capacity_supporting_only" and "long_battery" in intent.feature_preferences:
        msg = (
            f"Independent Wi-Fi battery runtime is not measured yet for this exact config "
            f"(only {float(w_snap['battery_wh']):.0f} Wh capacity is verified)."
        )
        if msg not in compromises:
            compromises.insert(0, msg)
    if (winner.get("price_provenance") or {}).get("is_international_reference"):
        compromises.append(
            "Displayed price is a converted international reference — confirm live Indian retail pricing before checkout."
        )
    if w_dims.get("gpu_compute") is not None and w_dims["gpu_compute"] < 45.0:
        compromises.append("Integrated graphics only — not intended for heavy 3D gaming or CUDA workloads.")
    compromises = list(dict.fromkeys(compromises))[:4]

    # Runner-up comparison
    runner_up_comp: dict[str, Any] | None = None
    if runner_up is not None:
        r_rb = runner_up.get("ranking_breakdown") or {}
        r_dims = r_rb.get("dimensions") or {}
        r_snap = r_rb.get("hardware_snapshot") or {}
        why_beats: list[str] = []
        runner_better: list[str] = []

        if w_dims.get("display") is not None and r_dims.get("display") is not None:
            if w_dims["display"] > r_dims["display"] + 2.0:
                why_beats.append(f"Higher display score ({w_dims['display']:.0f} vs {r_dims['display']:.0f}).")
            elif r_dims["display"] > w_dims["display"] + 2.0:
                runner_better.append(f"Stronger display score ({r_dims['display']:.0f} vs {w_dims['display']:.0f}).")
        if w_snap.get("brightness_nits") and r_snap.get("brightness_nits"):
            if w_snap["brightness_nits"] > r_snap["brightness_nits"] + 80:
                why_beats.append(
                    f"Brighter verified screen ({int(w_snap['brightness_nits'])} vs {int(r_snap['brightness_nits'])} nits)."
                )
            elif r_snap["brightness_nits"] > w_snap["brightness_nits"] + 80:
                runner_better.append(
                    f"Brighter verified screen ({int(r_snap['brightness_nits'])} vs {int(w_snap['brightness_nits'])} nits)."
                )
        if w_dims.get("battery") is not None and r_dims.get("battery") is not None:
            if w_dims["battery"] > r_dims["battery"] + 2.0:
                why_beats.append(f"Better battery rating ({w_dims['battery']:.0f} vs {r_dims['battery']:.0f}).")
            elif r_dims["battery"] > w_dims["battery"] + 2.0:
                runner_better.append(f"Better battery rating ({r_dims['battery']:.0f} vs {w_dims['battery']:.0f}).")
        if r_rb.get("battery_evidence_type") == "measured_independent" and bat_type != "measured_independent":
            runner_better.append(
                f"Has an independently measured {float(r_snap['battery_runtime_wifi_h']):.1f} h Wi-Fi battery test."
            )
        if winner.get("price_inr") and runner_up.get("price_inr"):
            wp, rp = Decimal(str(winner["price_inr"])), Decimal(str(runner_up["price_inr"]))
            if wp + Decimal("5000") < rp:
                why_beats.append(f"Costs {_fmt_inr(rp - wp)} less ({_fmt_inr(wp)} vs {_fmt_inr(rp)}).")
            elif rp + Decimal("5000") < wp:
                runner_better.append(f"Costs {_fmt_inr(wp - rp)} less ({_fmt_inr(rp)} vs {_fmt_inr(wp)}).")
        if w_dims.get("performance") is not None and r_dims.get("performance") is not None:
            if w_dims["performance"] > r_dims["performance"] + 3.0:
                why_beats.append(f"Faster CPU/RAM configuration ({w_dims['performance']:.0f} vs {r_dims['performance']:.0f}).")
            elif r_dims["performance"] > w_dims["performance"] + 3.0:
                runner_better.append(f"Faster CPU/RAM configuration ({r_dims['performance']:.0f} vs {w_dims['performance']:.0f}).")
        if w_snap.get("weight_kg") and r_snap.get("weight_kg"):
            if float(r_snap["weight_kg"]) + 0.1 < float(w_snap["weight_kg"]):
                runner_better.append(
                    f"Lighter to carry ({float(r_snap['weight_kg']):.2f} kg vs {float(w_snap['weight_kg']):.2f} kg)."
                )
        if not why_beats:
            why_beats.append(
                f"Stronger overall balance for your query priorities (Fit {winner.get('match_score')}/100, Rank {winner.get('ranking_score')}/100)."
            )
        if not runner_better:
            runner_better.append("Comparable alternative if you prefer its form factor or ecosystem.")

        runner_up_comp = {
            "variant_id": runner_up.get("variant_id"),
            "title": runner_up.get("family_name") or runner_up.get("title"),
            "variant_label": runner_up.get("variant_label"),
            "price_inr": runner_up.get("price_inr"),
            "why_winner_beats_runner_up": why_beats,
            "what_runner_up_does_better": runner_better,
        }

    # Priority-switch alternatives from contenders[1:]
    priority_alts: list[dict[str, Any]] = []
    if bat_type != "measured_independent":
        measured_bat_alt = next(
            (
                c
                for c in contenders[1:]
                if (c.get("ranking_breakdown") or {}).get("battery_evidence_type") == "measured_independent"
            ),
            None,
        )
        if measured_bat_alt is not None:
            m_snap = (measured_bat_alt.get("ranking_breakdown") or {}).get("hardware_snapshot") or {}
            priority_alts.append(
                {
                    "priority": "Verified measured battery endurance",
                    "variant_id": measured_bat_alt.get("variant_id"),
                    "title": measured_bat_alt.get("family_name") or measured_bat_alt.get("title"),
                    "price_inr": measured_bat_alt.get("price_inr"),
                    "reason": (
                        f"Independently tested at {float(m_snap['battery_runtime_wifi_h']):.1f} h Wi-Fi surfing"
                        + (f" ({float(m_snap['weight_kg']):.2f} kg)" if m_snap.get("weight_kg") else "")
                        + "."
                    ),
                }
            )
    if len(contenders) > 1:
        best_perf_alt = max(
            contenders[1:],
            key=lambda c: float(((c.get("ranking_breakdown") or {}).get("dimensions") or {}).get("performance") or 0.0),
        )
        bp_dims = (best_perf_alt.get("ranking_breakdown") or {}).get("dimensions") or {}
        if float(bp_dims.get("performance") or 0.0) > float(w_dims.get("performance") or 0.0) + 1.0 or float(
            bp_dims.get("gpu_compute") or 0.0
        ) > float(w_dims.get("gpu_compute") or 0.0) + 20.0:
            priority_alts.append(
                {
                    "priority": "Higher GPU / sustained creative workload performance",
                    "variant_id": best_perf_alt.get("variant_id"),
                    "title": best_perf_alt.get("family_name") or best_perf_alt.get("title"),
                    "price_inr": best_perf_alt.get("price_inr"),
                    "reason": "Stronger compute/GPU headroom if workloads expand beyond everyday student use.",
                }
            )

    return {
        "verdict_title": "Best overall choice",
        "variant_id": winner.get("variant_id"),
        "slug": winner.get("slug"),
        "title": winner.get("family_name") or winner.get("title"),
        "variant_label": winner.get("variant_label"),
        "brand": winner.get("brand"),
        "price_inr": winner.get("price_inr"),
        "price_source_kind": winner.get("price_source_kind"),
        "price_provenance": winner.get("price_provenance"),
        "budget_status": winner.get("budget_status"),
        "match_score": winner.get("match_score"),
        "ranking_score": winner.get("ranking_score"),
        "evidence_confidence": winner.get("evidence_confidence"),
        "evidence_readiness": winner.get("evidence_readiness"),
        "why_it_wins": why_wins,
        "display_evidence": display_evidence,
        "battery_evidence": battery_evidence,
        "advantages": advantages,
        "compromises": compromises,
        "evidence_summary": {
            "confidence": winner.get("evidence_confidence"),
            "verified_spec_count": w_ev.get("verified_spec_count", 0),
            "total_spec_count": w_ev.get("total_spec_count", 0),
            "review_scope": w_ev.get("review_scope", "none"),
            "pro_score_label": w_rev.get("pro_score_label"),
            "owner_review_count": w_rev.get("owner_review_count", 0),
            "missing_critical": w_ev.get("critical_missing_for_query", []),
        },
        "runner_up_comparison": runner_up_comp,
        "priority_alternatives": priority_alts[:2],
    }
