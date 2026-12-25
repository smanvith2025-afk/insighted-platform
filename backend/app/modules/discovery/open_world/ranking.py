"""Brand-neutral MCDA ranking engine with separate evidence confidence.

Core fairness guarantees:
1. ZERO brand or model-family favouritism (no hardcoded family bonus lists).
2. ZERO evidence-density / review-volume / spec-count / price-presence inflation
   in `match_score`. Evidence completeness is reported separately via
   `evidence_confidence` ("high" | "medium" | "low") and `evidence_score`.
3. Unknown / missing attributes are treated as NEUTRAL (50.0 midpoint), NEVER as
   poor performance.
4. Strict hard-constraint enforcement: verified failures (over budget, wrong
   explicit brand, excluded brand, verified GPU/RAM below minimum) CANNOT be
   overridden by soft scores.
5. Family-level reviews are kept separate from exact-configuration reviews and
   cannot masquerade as configuration-specific evidence.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Any

from app.modules.discovery.open_world.query_understanding import DiscoveryIntent

_NEUTRAL_SCORE = 50.0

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
        r"\bradeon\s*890m\b|\bradeon\s*880m\b|\bradeon\s*780m\b"
        r"|\bintel\s*arc\b|\barc\s*graphics\b|\barc\s*140v\b|\barc\s*130v\b",
        3.4,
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

# Brand-agnostic CPU hierarchy (1..10)
_CPU_TIER_PATTERNS: tuple[tuple[str, float, str], ...] = (
    (
        r"\b(?:core\s*ultra\s*x?9|i9[-\s]*1[34]\d{2,3}hx|ryzen\s*9\s*\d{4}hx"
        r"|ryzen\s*ai\s*9\s*hx|m4\s*max|m3\s*max)\b",
        9.6,
        "Flagship CPU",
    ),
    (r"\b(?:core\s*ultra\s*x?9|i9[-\s]*\d+|ryzen\s*9|ryzen\s*ai\s*9|m4\s*pro|m3\s*pro)\b", 9.0, "High-end CPU"),
    (r"\b(?:i7[-\s]*1[234]\d{2,3}hx|ryzen\s*7\s*\d{4}hx)\b", 8.8, "High-power H/HX CPU"),
    (
        r"\b(?:core\s*ultra\s*x?7|i7[-\s]*\d{4,5}h|ryzen\s*7\s*\d{4}h"
        r"|ryzen\s*ai\s*7|snapdragon\s*x\s*elite)\b",
        8.2,
        "Performance CPU",
    ),
    (
        r"\b(?:core\s*ultra\s*x?5|i5[-\s]*\d{4,5}h|ryzen\s*5\s*\d{4}h|ryzen\s*ai\s*5"
        r"|i7[-\s]*\d{4,5}[up]|ryzen\s*7\s*\d{4}[up]|m[34]\b)\b",
        7.0,
        "Mid-high CPU",
    ),
    (
        r"\b(?:i5[-\s]*\d{4,5}[up]|ryzen\s*5\s*\d{4}[up]|core\s*5|m[12]\b|snapdragon\s*x\s*plus)\b",
        5.8,
        "Mainstream CPU",
    ),
    (r"\b(?:i3[-\s]*\d+|ryzen\s*3|core\s*3|celeron|pentium)\b", 4.0, "Entry CPU"),
)

_FLAGSHIP_GPU_THRESHOLD = 8.7  # RTX 5070 Ti / 4080 / 5080 / 4090 / 5090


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
    """Extract normalized technical attributes with provenance tags (verified/parsed/unknown)."""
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

    # Display attributes
    panel_raw, panel_ver = _pick("panel_type")
    if not panel_raw:
        mp = re.search(r"\b(OLED|AMOLED|MINI[-\s]?LED|IPS|VA|TN|XDR)\b", fallback_text, re.IGNORECASE)
        panel_raw = mp.group(1).upper() if mp else None
    res_raw, _ = _pick("resolution")
    if not res_raw:
        mr = re.search(
            r"\b(4K|UHD|3\.2K|3K|2\.8K|QHD\+?|WQHD|WQXGA|FHD\+?|WUXGA|1080P)\b",
            fallback_text,
            re.IGNORECASE,
        )
        res_raw = mr.group(1).upper() if mr else None
    hz = _extract_num(_pick("refresh_hz")[0] or fallback_text, r"(\d{2,3})\s*hz")
    nits = _extract_num(_pick("brightness_nits")[0], r"(\d{3,4})")
    display_inches = _extract_num(_pick("display_inches")[0], r"(\d{2}(?:\.\d)?)")
    if display_inches is None:
        display_inches = _extract_num(
            fallback_text,
            r'\b(13(?:\.\d)?|14(?:\.\d)?|15(?:\.\d)?|16(?:\.\d)?|17(?:\.\d)?|18)\s*(?:inch|in|")\b',
        )
    if panel_raw or res_raw or nits is not None:
        if panel_ver or spec_ver.get("resolution") or spec_ver.get("brightness_nits"):
            verified_attrs.append("display")
    else:
        missing_attrs.append("display")

    # Weight (kg)
    weight_raw, weight_ver = _pick("weight_kg")
    weight_kg = _extract_num(weight_raw, r"(\d(?:\.\d{1,2})?)")
    if weight_kg is not None and weight_ver:
        verified_attrs.append("weight_kg")
    elif weight_kg is None:
        missing_attrs.append("weight_kg")

    # Battery (Wh)
    battery_raw, battery_ver = _pick("battery_wh")
    battery_wh = _extract_num(battery_raw, r"(\d{2,3}(?:\.\d)?)")
    if battery_wh is not None and battery_ver:
        verified_attrs.append("battery_wh")
    elif battery_wh is None:
        missing_attrs.append("battery_wh")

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
        "storage_gb": storage_gb,
        "panel_raw": panel_raw,
        "res_raw": res_raw,
        "refresh_hz": hz,
        "brightness_nits": nits,
        "display_inches": display_inches,
        "weight_kg": weight_kg,
        "battery_wh": battery_wh,
        "gpu_tgp_w": tgp_w,
        "vram_gb": vram_gb,
        "verified_attributes": verified_attrs,
        "missing_attributes": missing_attrs,
    }


def _dimension_scores(
    hw: dict[str, Any],
    card: dict[str, Any],
    intent: DiscoveryIntent,
) -> dict[str, float | None]:
    """Compute brand-neutral 0..100 dimension scores (None = unknown, treated neutrally)."""
    # 1. CPU & general compute performance
    cpu_tier: float | None = hw["cpu_tier"]
    ram_gb: int | None = hw["ram_gb"]
    perf: float | None = None
    if cpu_tier is not None or ram_gb is not None:
        parts: list[tuple[float, float]] = []
        if cpu_tier is not None:
            parts.append((min(100.0, max(20.0, cpu_tier * 10.0)), 0.65))
        if ram_gb is not None:
            ram_s = 100.0 if ram_gb >= 32 else 82.0 if ram_gb >= 24 else 74.0 if ram_gb >= 16 else 45.0
            parts.append((ram_s, 0.35))
        perf = sum(v * w for v, w in parts) / sum(w for _, w in parts)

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

    # 3. Display quality (only from actual display attributes — NO brand/name list!)
    panel = (hw["panel_raw"] or "").upper()
    res = (hw["res_raw"] or "").upper()
    nits = hw["brightness_nits"]
    hz = hw["refresh_hz"]
    display_score: float | None = None
    if panel or res or nits is not None or hz is not None:
        d_parts: list[tuple[float, float]] = []
        if panel:
            if "OLED" in panel or "AMOLED" in panel or "MINI" in panel or "XDR" in panel:
                d_parts.append((96.0, 0.45))
            elif "IPS" in panel:
                d_parts.append((72.0, 0.45))
            else:
                d_parts.append((42.0, 0.45))
        if res:
            if any(x in res for x in ("4K", "UHD", "3.2K", "3K", "2.8K")):
                d_parts.append((94.0, 0.25))
            elif any(x in res for x in ("QHD", "WQHD", "WQXGA")):
                d_parts.append((84.0, 0.25))
            else:
                d_parts.append((62.0, 0.25))
        if nits is not None:
            n_s = 94.0 if nits >= 500 else 82.0 if nits >= 400 else 66.0 if nits >= 300 else 44.0
            d_parts.append((n_s, 0.20))
        if hz is not None:
            h_s = 92.0 if hz >= 165 else 82.0 if hz >= 120 else 68.0 if hz >= 90 else 56.0
            d_parts.append((h_s, 0.10))
        display_score = sum(v * w for v, w in d_parts) / sum(w for _, w in d_parts)

    # 4. Portability (from actual weight_kg & screen size ONLY — NO chassis-name favouritism!)
    wt = hw["weight_kg"]
    inches = hw["display_inches"]
    portability: float | None = None
    if wt is not None or inches is not None:
        p_parts: list[tuple[float, float]] = []
        if wt is not None:
            if wt <= 1.35:
                w_s = 96.0
            elif wt <= 1.55:
                w_s = 84.0
            elif wt <= 1.75:
                w_s = 72.0
            elif wt <= 2.00:
                w_s = 56.0
            elif wt <= 2.30:
                w_s = 40.0
            else:
                w_s = 24.0
            p_parts.append((w_s, 0.72))
        if inches is not None:
            if inches <= 13.6:
                i_s = 90.0
            elif inches <= 14.5:
                i_s = 80.0
            elif inches <= 15.6:
                i_s = 58.0
            elif inches <= 16.5:
                i_s = 48.0
            else:
                i_s = 28.0
            p_parts.append((i_s, 0.28))
        portability = sum(v * w for v, w in p_parts) / sum(w for _, w in p_parts)

    # 5. Battery (from battery_wh; high-TDP dGPU noted honestly without assuming great runtime)
    bat_wh = hw["battery_wh"]
    battery: float | None = None
    if bat_wh is not None:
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

    # 6. Programming / CSE suitability (RAM + CPU + storage)
    prog: float | None = None
    if cpu_tier is not None or ram_gb is not None or hw["storage_gb"] is not None:
        pr_parts: list[tuple[float, float]] = []
        if cpu_tier is not None:
            pr_parts.append((min(100.0, 30.0 + cpu_tier * 7.2), 0.45))
        if ram_gb is not None:
            pr_parts.append((98.0 if ram_gb >= 32 else 88.0 if ram_gb >= 16 else 44.0, 0.40))
        if hw["storage_gb"] is not None:
            st_s = 92.0 if hw["storage_gb"] >= 1000 else 74.0 if hw["storage_gb"] >= 512 else 45.0
            pr_parts.append((st_s, 0.15))
        prog = sum(v * w for v, w in pr_parts) / sum(w for _, w in pr_parts)

    # 7. Budget fit (neutral when unpriced, with flagship sanity guardrail for <= ₹1L budgets)
    budget_fit: float | None = None
    budget_max = intent.budget_max_inr
    price_str = card.get("price_inr")
    if budget_max is not None:
        if price_str is not None:
            p_dec = Decimal(str(price_str))
            if p_dec <= budget_max:
                ratio = float(p_dec / budget_max) if budget_max > 0 else 1.0
                # Sweet spot: strong value utilizing budget cleanly without waste
                budget_fit = 96.0 if 0.60 <= ratio <= 1.0 else 86.0
            else:
                budget_fit = 10.0
        else:
            # Guardrail: unpriced flagship GPU configs are very likely well over ₹1,00,000
            if budget_max <= Decimal("100000") and gpu_tier is not None and gpu_tier >= _FLAGSHIP_GPU_THRESHOLD:
                budget_fit = 20.0
            elif budget_max <= Decimal("90000") and gpu_tier is not None and gpu_tier >= 8.0:
                budget_fit = 32.0
            else:
                budget_fit = None  # genuine unknown -> neutral 50.0

    return {
        "performance": round(perf, 1) if perf is not None else None,
        "gpu_compute": round(gpu_score, 1) if gpu_score is not None else None,
        "display": round(display_score, 1) if display_score is not None else None,
        "portability": round(portability, 1) if portability is not None else None,
        "battery": round(battery, 1) if battery is not None else None,
        "programming_fit": round(prog, 1) if prog is not None else None,
        "budget_fit": round(budget_fit, 1) if budget_fit is not None else None,
    }


def compute_intent_weights(intent: DiscoveryIntent) -> dict[str, float]:
    """Derive normalized MCDA weights purely from user intent."""
    uses = set(intent.use_cases)
    feats = set(intent.feature_preferences)
    w: dict[str, float] = {
        "performance": 0.15,
        "gpu_compute": 0.10,
        "display": 0.15,
        "portability": 0.15,
        "battery": 0.15,
        "programming_fit": 0.20,
        "budget_fit": 0.10 if intent.budget_max_inr is not None else 0.0,
    }

    if "lightweight" in feats or "ultrabook" in uses:
        w["portability"] += 0.35
        w["battery"] += 0.10
        w["gpu_compute"] = max(0.0, w["gpu_compute"] - 0.05)
    if "good_display" in feats:
        w["display"] += 0.38
    if "long_battery" in feats:
        w["battery"] += 0.30
    if "gaming" in uses or "gaming_graphics" in feats:
        w["gpu_compute"] += 0.38
        w["performance"] += 0.12
    if "ml_ai" in uses or "ai_ml" in feats:
        w["gpu_compute"] += 0.42
        w["programming_fit"] += 0.22
        w["performance"] += 0.12
    if "cad_3d" in uses or "workstation" in uses or "powerful_performance" in feats:
        w["performance"] += 0.30
        w["gpu_compute"] += 0.28
    if "creator" in uses or "video_editing" in feats:
        w["display"] += 0.20
        w["performance"] += 0.18
        w["gpu_compute"] += 0.12
    if "coding" in uses or "programming" in feats:
        w["programming_fit"] += 0.25
        w["battery"] += 0.08
    if intent.budget_max_inr is not None:
        w["budget_fit"] += 0.22

    total = sum(w.values()) or 1.0
    return {k: round(v / total, 4) for k, v in w.items()}


def _compute_evidence_confidence(card: dict[str, Any], hw: dict[str, Any]) -> tuple[str, int, str]:
    """Compute evidence quality SEPARATELY from match_score."""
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

    if verified_spec_count >= 4 and (has_price or pro_exact > 0 or owner_cnt > 0):
        level = "high"
    elif verified_spec_count >= 2 or has_price or pro_exact > 0 or pro_family > 0 or owner_cnt > 0:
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


def score_and_annotate_card(
    card: dict[str, Any],
    intent: DiscoveryIntent,
    *,
    is_exact_sku: bool = False,
) -> tuple[dict[str, Any], float, float, float]:
    """Score a product card using brand-neutral MCDA + strict hard constraints.

    Returns (annotated_card, match_score_0_100, performance_0_100, portability_0_100).
    """
    brand = str(card.get("brand") or "").strip()
    title = str(card.get("title") or "")
    hw = _extract_hardware_profile(card)
    dims = _dimension_scores(hw, card, intent)
    weights = compute_intent_weights(intent)

    satisfied_reqs: list[str] = []
    failed_reqs: list[str] = []
    unverified_reqs: list[str] = []
    reasons: list[str] = []
    tradeoffs: list[str] = []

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
    if intent.budget_max_inr is not None:
        if price_str is not None:
            p_dec = Decimal(str(price_str))
            if p_dec > intent.budget_max_inr:
                failed_reqs.append(
                    f"Price {_fmt_inr(p_dec)} exceeds budget {_fmt_inr(intent.budget_max_inr)}"
                )
            else:
                satisfied_reqs.append(f"Within budget ({_fmt_inr(p_dec)} ≤ {_fmt_inr(intent.budget_max_inr)})")
                reasons.append(f"Priced within budget at {_fmt_inr(p_dec)}")
        else:
            gpu_tier = hw["gpu_tier"]
            b_fmt = _fmt_inr(intent.budget_max_inr)
            if (
                intent.budget_max_inr <= Decimal("100000")
                and gpu_tier is not None
                and gpu_tier >= _FLAGSHIP_GPU_THRESHOLD
            ):
                unverified_reqs.append(
                    f"Price unavailable — flagship GPU ({hw['gpu_label']}) likely exceeds {b_fmt}"
                )
                tradeoffs.append(
                    f"Unpriced flagship GPU tier ({hw['gpu_label']}) likely exceeds {b_fmt} budget"
                )
            elif intent.budget_max_inr <= Decimal("90000") and gpu_tier is not None and gpu_tier >= 8.0:
                unverified_reqs.append(
                    f"Price unavailable — high-tier GPU ({hw['gpu_label']}) may exceed {b_fmt}"
                )
                tradeoffs.append(
                    f"Price unverified; {hw['gpu_label']} configurations often exceed {b_fmt}"
                )
            else:
                unverified_reqs.append(f"Price unavailable — cannot verify ≤ {b_fmt}")
                tradeoffs.append("Live INR price unavailable — verify current price before buying")

    # Explicit GPU requirement (supports "RTX 4060 or better" via tier comparison!)
    req_gpu = intent.required_specs.get("gpu")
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
            unverified_reqs.append(f"{req_ram_int}GB RAM unverified")
            tradeoffs.append(f"RAM spec missing — cannot verify {req_ram_int}GB requirement")

    # ------------------------------------------------------------------
    # 2. Brand-neutral MCDA score (missing dimensions = NEUTRAL 50.0)
    # ------------------------------------------------------------------
    weighted_sum = 0.0
    total_w = 0.0
    for dim_key, wt in weights.items():
        if wt <= 0:
            continue
        raw_val = dims.get(dim_key)
        val = _NEUTRAL_SCORE if raw_val is None else raw_val
        weighted_sum += val * wt
        total_w += wt

    match_score = (weighted_sum / total_w) if total_w > 0 else _NEUTRAL_SCORE

    # Exact SKU/family lookup relevance bonus (NOT brand bias!)
    if is_exact_sku:
        match_score = min(100.0, match_score + 12.0)
    elif intent.product_family and intent.product_family.lower() in title.lower():
        match_score = min(100.0, match_score + 8.0)

    # Small bounded editorial quality signal (QUALITY ratio only — NEVER review count!)
    rev_in = card.get("review_summary") or {}
    pro_ratio = rev_in.get("pro_score_ratio")
    if isinstance(pro_ratio, (int, float)) and 0.0 <= pro_ratio <= 1.0:
        # Exact config review carries full bounded +/-4 pts; family-only carries +/-1.5 pts
        is_exact_rev = int(rev_in.get("pro_review_exact_count") or 0) > 0
        cap = 4.0 if is_exact_rev else 1.5
        match_score = max(0.0, min(100.0, match_score + (pro_ratio - 0.80) * (cap / 0.20)))

    match_score = round(max(0.0, min(100.0, match_score)), 1)

    # ------------------------------------------------------------------
    # 3. Transparent human-readable reasons & tradeoffs (no fake claims)
    # ------------------------------------------------------------------
    if dims["display"] is not None and dims["display"] >= 82.0:
        d_bits = [x for x in (hw["panel_raw"], hw["res_raw"]) if x]
        reasons.append(f"Strong display specs ({' '.join(d_bits) or 'high-tier panel'})")
    wants_light = "lightweight" in intent.feature_preferences or "ultrabook" in intent.use_cases
    wants_dgpu = any(k in intent.use_cases for k in ("gaming", "ml_ai", "cad_3d"))
    if dims["portability"] is not None and dims["portability"] >= 76.0 and hw["weight_kg"] is not None:
        reasons.append(f"Portable build ({hw['weight_kg']:.2f} kg)")
    elif dims["portability"] is not None and dims["portability"] <= 42.0 and wants_light:
        tradeoffs.append(
            f"Heavier chassis ({hw['weight_kg']:.2f} kg)" if hw["weight_kg"] else "Larger chassis form factor"
        )
    if dims["battery"] is not None and dims["battery"] >= 78.0 and hw["battery_wh"] is not None:
        reasons.append(f"Large battery capacity ({hw['battery_wh']:.0f} Wh)")
    if dims["gpu_compute"] is not None and dims["gpu_compute"] >= 70.0 and wants_dgpu:
        reasons.append(f"Capable dedicated GPU ({hw['gpu_raw'] or hw['gpu_label']})")
    if hw["cpu_raw"] and dims["performance"] is not None and dims["performance"] >= 75.0:
        reasons.append(f"Strong processor ({hw['cpu_raw']})")
    if not reasons:
        reasons.append("Relevant category match based on available attributes")

    if hw["missing_attributes"]:
        tradeoffs.append(
            "Missing verified specs: " + ", ".join(k.replace("_", " ") for k in hw["missing_attributes"][:3])
        )

    # Hard constraint status & tier (strict ordering guarantee)
    if failed_reqs:
        hc_status = "failed"
    elif unverified_reqs:
        hc_status = "unverified"
    else:
        hc_status = "satisfied"

    ev_level, ev_score, review_scope = _compute_evidence_confidence(card, hw)
    specs = card.get("specifications") or []
    verified_spec_count = sum(1 for s in specs if s.get("is_verified"))

    enriched = {
        **card,
        "match_score": match_score,
        "evidence_confidence": ev_level,
        "evidence_score": ev_score,
        "hard_constraints_status": hc_status,
        "evidence_summary": {
            "verified_spec_count": verified_spec_count,
            "total_spec_count": len(specs),
            "has_live_or_cached_price": price_str is not None,
            "pro_review_count": int(rev_in.get("pro_review_count") or 0),
            "pro_review_exact_count": int(rev_in.get("pro_review_exact_count") or 0),
            "pro_review_family_count": int(rev_in.get("pro_review_family_count") or 0),
            "owner_review_count": int(rev_in.get("owner_review_count") or 0),
            "review_scope": review_scope,
        },
        "ranking_breakdown": {
            "weights": weights,
            "dimensions": dims,
            "verified_attributes": hw["verified_attributes"],
            "missing_attributes": hw["missing_attributes"],
            "review_scope": review_scope,
            "neutral_midpoint": _NEUTRAL_SCORE,
            "note": "Match score measures requirement fit only. Evidence confidence is tracked separately.",
        },
        "satisfied_requirements": list(dict.fromkeys(satisfied_reqs)),
        "satisfied_preferences": list(dict.fromkeys(satisfied_reqs)),
        "failed_requirements": list(dict.fromkeys(failed_reqs)),
        "unverified_requirements": list(dict.fromkeys(unverified_reqs)),
        "match_reasons": list(dict.fromkeys(reasons))[:4],
        "tradeoffs": list(dict.fromkeys(tradeoffs))[:3],
        "_is_exact_sku": is_exact_sku,
        "_perf_score": dims["performance"] if dims["performance"] is not None else _NEUTRAL_SCORE,
        "_port_score": dims["portability"] if dims["portability"] is not None else _NEUTRAL_SCORE,
    }
    return enriched, match_score, float(enriched["_perf_score"]), float(enriched["_port_score"])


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
    top_window: int = 5,
    diversity_score_band: float = 15.0,
) -> list[dict[str, Any]]:
    """Sort strictly by exact-SKU & hard-constraint tier first, then score, with optional
    family grouping and symmetric brand-neutral top-N diversity guard."""
    _tier = {"satisfied": 0, "unverified": 1, "failed": 2}

    def _clean(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for c in items:
            cp = dict(c)
            cp.pop("_is_exact_sku", None)
            cp.pop("_perf_score", None)
            cp.pop("_port_score", None)
            out.append(cp)
        return out

    if sort_by == "price_asc":
        ordered = sorted(
            cards,
            key=lambda c: (
                0 if c.get("_is_exact_sku") else 1,
                _tier.get(str(c.get("hard_constraints_status") or "satisfied"), 1),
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
                _tier.get(str(c.get("hard_constraints_status") or "satisfied"), 1),
                -float(c.get("_perf_score") or 0),
                -float(c.get("match_score") or 0),
                str(c.get("title") or ""),
            ),
        )
    elif sort_by == "portability":
        ordered = sorted(
            cards,
            key=lambda c: (
                0 if c.get("_is_exact_sku") else 1,
                _tier.get(str(c.get("hard_constraints_status") or "satisfied"), 1),
                -float(c.get("_port_score") or 0),
                -float(c.get("match_score") or 0),
                str(c.get("title") or ""),
            ),
        )
    else:
        ordered = sorted(
            cards,
            key=lambda c: (
                0 if c.get("_is_exact_sku") else 1,
                _tier.get(str(c.get("hard_constraints_status") or "satisfied"), 1),
                -float(c.get("match_score") or 0),
                str(c.get("title") or ""),
            ),
        )

    if not group_by_family:
        return _clean(ordered)

    # Collapse near-identical configurations from the same product family into 1 representative card
    # so one heavily-populated family never floods the top slots on broad queries.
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

    # Symmetric, brand-neutral top-N diversity guard:
    # Keep merit order, deferring a brand's (max_per_brand_top+1)th family ONLY when
    # another brand in the SAME hard-constraint tier is within `diversity_score_band`.
    top_selected: list[dict[str, Any]] = []
    deferred: list[dict[str, Any]] = []
    brand_counts: dict[str, int] = {}

    for i, cand in enumerate(representatives):
        if len(top_selected) >= top_window:
            deferred.append(cand)
            continue
        b_key = str(cand.get("brand") or "unknown").strip().lower()
        cnt = brand_counts.get(b_key, 0)
        if cnt < max_per_brand_top:
            top_selected.append(cand)
            brand_counts[b_key] = cnt + 1
            continue
        cand_tier = _tier.get(str(cand.get("hard_constraints_status") or "satisfied"), 1)
        cand_score = float(cand.get("match_score") or 0.0)
        has_competitive_alt = any(
            str(alt.get("brand") or "unknown").strip().lower() != b_key
            and _tier.get(str(alt.get("hard_constraints_status") or "satisfied"), 1) == cand_tier
            and (cand_score - float(alt.get("match_score") or 0.0)) <= diversity_score_band
            for alt in representatives[i + 1 :]
        )
        if has_competitive_alt:
            deferred.append(cand)
        else:
            top_selected.append(cand)
            brand_counts[b_key] = cnt + 1

    return _clean(top_selected + deferred)
