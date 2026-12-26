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

    # Battery (Wh) & measured Wi-Fi runtime
    battery_raw, battery_ver = _pick("battery_wh")
    raw_bat = _extract_num(battery_raw, r"(\d{2,3}(?:\.\d)?)")
    battery_wh = raw_bat if (raw_bat is not None and 25 <= raw_bat <= 110) else None
    wifi_runtime_h = _extract_num(_pick("battery_runtime_wifi_h")[0], r"(\d{1,2}(?:\.\d)?)")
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
        "chassis_material": chassis_raw,
        "fan_noise_db": fan_noise_db,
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
            if any(x in panel for x in ("OLED", "AMOLED", "MINI", "XDR")):
                d_parts.append((94.0, 0.38))
            elif "IPS" in panel:
                d_parts.append((64.0, 0.38))
            else:
                d_parts.append((40.0, 0.38))
        if res:
            if _RES_HIGH_RE.search(res):
                d_parts.append((95.0, 0.24))
            elif _RES_QHD_RE.search(res):
                d_parts.append((82.0, 0.24))
            else:
                d_parts.append((56.0, 0.24))
        if nits is not None:
            n_s = 95.0 if nits >= 500 else 84.0 if nits >= 400 else 70.0 if nits >= 300 else 46.0
            d_parts.append((n_s, 0.18))
        if gamut:
            if "dci-p3" in gamut or "adobergb" in gamut:
                g_s = 94.0
            elif "100%" in gamut and "srgb" in gamut:
                g_s = 76.0
            elif "srgb" in gamut:
                g_s = 60.0
            else:
                g_s = 48.0
            d_parts.append((g_s, 0.12))
        if hz is not None:
            h_s = 90.0 if hz >= 165 else 80.0 if hz >= 120 else 68.0 if hz >= 90 else 54.0
            d_parts.append((h_s, 0.08))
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

    # 5. Battery (prefer measured Wi-Fi runtime when available, else capacity Wh)
    bat_wh = hw["battery_wh"]
    wifi_h = hw["battery_runtime_wifi_h"]
    battery: float | None = None
    if wifi_h is not None:
        battery = (
            96.0 if wifi_h >= 12.0 else 86.0 if wifi_h >= 9.5 else 74.0 if wifi_h >= 7.5
            else 58.0 if wifi_h >= 5.5 else 40.0
        )
    elif bat_wh is not None:
        if bat_wh >= 90:
            battery = 92.0
        elif bat_wh >= 80:
            battery = 84.0
        elif bat_wh >= 70:
            battery = 74.0
        elif bat_wh >= 60:
            battery = 62.0
        elif bat_wh >= 50:
            battery = 48.0
        else:
            battery = 34.0
        if gpu_tier is not None and gpu_tier >= 7.0 and (hw["gpu_tgp_w"] or 0) >= 100:
            battery = max(30.0, battery - 10.0)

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
    """Derive normalized MCDA weights purely from user intent (no arbitrary preferences)."""
    uses = set(intent.use_cases)
    feats = set(intent.feature_preferences)
    w: dict[str, float] = {
        "performance": 0.14,
        "gpu_compute": 0.08 if any(k in uses for k in ("gaming", "ml_ai", "cad_3d")) else 0.0,
        "display": 0.14,
        "portability": 0.14,
        "battery": 0.12,
        "programming_fit": 0.18,
        "build_quality": 0.04,
    }

    if "lightweight" in feats or "ultrabook" in uses:
        w["portability"] += 0.36
        w["battery"] += 0.08
    if "good_display" in feats:
        w["display"] += 0.38
    if "long_battery" in feats:
        w["battery"] += 0.36
    if "high_cpu" in feats:
        w["performance"] += 0.44
    if "gaming" in uses or "gaming_graphics" in feats:
        w["gpu_compute"] += 0.40
        w["performance"] += 0.14
    if "ml_ai" in uses or "ai_ml" in feats:
        w["gpu_compute"] += 0.42
        w["programming_fit"] += 0.22
        w["performance"] += 0.12
    if "cad_3d" in uses or "workstation" in uses or (
        "powerful_performance" in feats and "high_cpu" not in feats
    ):
        w["performance"] += 0.30
        if "high_cpu" not in feats and any(
            k in uses for k in ("cad_3d", "workstation", "gaming", "ml_ai")
        ):
            w["gpu_compute"] += 0.28
    if "creator" in uses or "video_editing" in feats:
        w["display"] += 0.20
        w["performance"] += 0.18
        w["gpu_compute"] += 0.12
    if "coding" in uses or "programming" in feats:
        w["programming_fit"] += 0.28
        w["battery"] += 0.06
    if "upgradeable_ram" in feats:
        w["programming_fit"] += 0.06
    if "quiet_cool" in feats:
        w["build_quality"] += 0.06

    # Explicitly down-weight dimensions the user marked as secondary / less important.
    for sec_dim in intent.secondary_dimensions:
        if sec_dim in w:
            w[sec_dim] = w[sec_dim] * 0.25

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
    if dims["battery"] is not None and dims["battery"] >= 78.0:
        if hw["battery_runtime_wifi_h"] is not None:
            reasons.append(f"Measured Wi-Fi battery runtime ({hw['battery_runtime_wifi_h']:.1f} h)")
        elif hw["battery_wh"] is not None:
            reasons.append(f"Large battery capacity ({hw['battery_wh']:.0f} Wh)")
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
    workload_gpu_mismatch = (
        wants_dgpu
        and dims["gpu_compute"] is not None
        and dims["gpu_compute"] < 45.0
    )
    if workload_gpu_mismatch:
        tradeoffs.append(
            "Integrated graphics only — limited suitability for requested GPU-intensive workload"
        )
    heavy_for_lightweight = (
        wants_light
        and hw["weight_kg"] is not None
        and hw["weight_kg"] > 2.3
    )
    if heavy_for_lightweight:
        tradeoffs.append(
            f"Heavy chassis ({hw['weight_kg']:.2f} kg) relative to lightweight preference"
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
            "affordability_confidence": (
                "confirmed_indian_retail"
                if card.get("price_source_kind") in {"verified_indian_live", "cached_indian_retailer"}
                else (
                    "international_reference_only"
                    if card.get("price_source_kind") == "converted_international_reference"
                    else "unverified_price_unavailable"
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
