"""Deterministic natural-language search filter parser for InsightEd discovery.

Zero LLM calls: extracts category hints, Indian-format INR budgets (including lakh/k/comma
notation such as "under 2 lakhs", "2L", "₹1,45,000"), and cleaned residual search tokens
without poisoning PostgreSQL full-text search with filler words.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

from app.modules.discovery.identity import sanitize_text

_INR_NUM = r"(?:₹|rs\.?|inr)?\s*(\d[\d,]*(?:\.\d+)?)\s*(lakh|lakhs|lac|lacs|l|k)?\b"
_BETWEEN_RE = re.compile(rf"\bbetween\s*{_INR_NUM}\s*(?:and|to|-)\s*{_INR_NUM}", re.IGNORECASE)
_UNDER_RE = re.compile(
    rf"\b(?:under|below|less\s+than|max|upto|up\s+to|within|budget(?:\s+of)?)\s*{_INR_NUM}",
    re.IGNORECASE,
)
_OVER_RE = re.compile(rf"\b(?:above|over|min|at\s+least|starting)\s*{_INR_NUM}", re.IGNORECASE)

_STOP_FILLER_WORDS = frozenset(
    {
        "show", "me", "find", "give", "best", "good", "great", "nice", "need", "want", "looking",
        "for", "with", "and", "or", "the", "a", "an", "that", "which", "oriented", "friendly",
        "light", "weight", "lightweight", "portable", "thin", "slim", "display", "screen", "battery",
        "life", "long", "quiet", "cool", "powerful", "performance", "gaming", "programming", "coding",
        "developer", "student", "students", "oled", "simulations", "simulation", "video", "editing",
        "ai", "ml", "workloads", "workload", "upgradeable", "upgradable", "in", "on", "of", "to",
        "india", "indian", "rupees", "inr", "lakh", "lakhs", "lac", "lacs", "please", "under",
        "below", "above", "over", "budget", "laptops", "laptop", "notebook", "notebooks",
    }
)

_CATEGORY_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "monitors-displays",
        ("monitor", "monitors", "gaming monitor", "ultrawide", "qd-oled"),
    ),
    (
        "mini-pcs-desktops",
        ("mini pc", "mini-pc", "desktop pc", "nuc"),
    ),
    (
        "microcontrollers-dev-boards",
        ("arduino", "esp32", "esp8266", "stm32", "raspberry pi", "microcontroller", "pico", "teensy"),
    ),
    ("sensors-modules", ("sensor", "ultrasonic", "dht22", "bmp280", "bme280", "mpu6050", "lidar", "module")),
    ("circuit-prototyping", ("breadboard", "jumper", "pcb", "prototyping", "resistor kit", "capacitor kit")),
    ("robotics-actuators", ("servo", "stepper", "motor driver", "l298n", "robotics", "chassis", "actuator")),
    (
        "test-measurement",
        ("multimeter", "oscilloscope", "logic analyzer", "clamp meter", "function generator", "power supply"),
    ),
    ("soldering-rework", ("soldering", "solder", "desoldering", "flux", "hot air", "rework")),
    (
        "mechanical-drafting-tools",
        ("caliper", "micrometer", "drafting", "vernier", "wrench", "screwdriver", "pliers", "crimper"),
    ),
    ("lab-safety-ppe", ("safety goggles", "lab coat", "gloves", "helmet", "earplug", "esd mat", "wrist strap")),
    ("scientific-calculators", ("calculator", "fx-991", "fx-82", "ti-36x", "casio")),
    (
        "engineering-textbooks",
        ("textbook", "book", "edition", "algorithms", "cormen", "sedra", "boylestad", "oppenheim"),
    ),
    (
        "laptops-workstations",
        (
            "laptop", "notebook", "ultrabook", "thinkpad", "macbook", "ideapad", "vivobook",
            "zenbook", "pavilion", "inspiron", "probook", "elitebook", "zephyrus", "victus",
            "omen", "legion", "loq", "predator", "nitro", "swift", "xps", "workstation",
            "rtx", "gtx", "gaming", "oled", "coding", "programming", "video editing",
        ),
    ),
    ("3d-printing-materials", ("filament", "pla", "petg", "abs", "tpu", "3d printer", "nozzle")),
)


@dataclass(frozen=True)
class ParsedQuery:
    raw_query: str
    search_text: str
    category_hint: str | None = None
    min_price_hint_inr: Decimal | None = None
    max_price_hint_inr: Decimal | None = None
    exam_allowed_hint: bool | None = None
    notes: list[str] = field(default_factory=list)


def _to_inr_decimal(token: str, suffix: str | None = None) -> Decimal | None:
    try:
        val = Decimal(token.replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    if not val.is_finite() or val < 0:
        return None
    suf = (suffix or "").lower()
    if suf in {"lakh", "lakhs", "lac", "lacs", "l"}:
        val = val * Decimal("100000")
    elif suf == "k":
        val = val * Decimal("1000")
    quantized = val.quantize(Decimal("0.01"))
    if quantized == quantized.to_integral_value():
        return quantized.quantize(Decimal("1"))
    return quantized


def parse_search_query(raw: str | None) -> ParsedQuery:
    """Safely extract deterministic structured filter hints from user search text."""
    if not raw:
        return ParsedQuery(raw_query="", search_text="")

    cleaned = sanitize_text(raw, max_len=300)
    if not cleaned:
        return ParsedQuery(raw_query="", search_text="")

    residual = cleaned
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    notes: list[str] = []

    m_between = _BETWEEN_RE.search(residual)
    if m_between:
        low = _to_inr_decimal(m_between.group(1), m_between.group(2))
        high = _to_inr_decimal(m_between.group(3), m_between.group(4))
        if low is not None and high is not None and lo_ok(low, high):
            min_price, max_price = low, high
            residual = _BETWEEN_RE.sub(" ", residual)
            notes.append(f"Budget range: ₹{int(low):,}–₹{int(high):,}")
    else:
        m_under = _UNDER_RE.search(residual)
        if m_under:
            max_price = _to_inr_decimal(m_under.group(1), m_under.group(2))
            if max_price is not None:
                residual = _UNDER_RE.sub(" ", residual)
                notes.append(f"Budget cap detected: ₹{int(max_price):,}")
        m_over = _OVER_RE.search(residual)
        if m_over:
            min_price = _to_inr_decimal(m_over.group(1), m_over.group(2))
            if min_price is not None:
                residual = _OVER_RE.sub(" ", residual)
                notes.append(f"Minimum budget detected: ₹{int(min_price):,}")

    exam_allowed: bool | None = None
    lowered = cleaned.lower()
    if "non-programmable" in lowered or "non programmable" in lowered or "exam allowed" in lowered:
        exam_allowed = True

    category_hint: str | None = None
    for slug, keywords in _CATEGORY_HINTS:
        if any(re.search(rf"(?<!\w){re.escape(kw)}(?!\w)", lowered) for kw in keywords):
            category_hint = slug
            break

    residual = re.sub(r"\s+", " ", residual).strip()
    meaningful = [
        tok for tok in re.findall(r"[a-zA-Z0-9.+_-]+", residual.lower())
        if len(tok) >= 2 and tok not in _STOP_FILLER_WORDS
    ]
    # Keep concise specific terms (brands, models, GPU/RAM) or fall back to empty string
    # when category hint already captures the intent cleanly.
    search_text = " ".join(meaningful) if meaningful else ("" if category_hint else residual)
    return ParsedQuery(
        raw_query=cleaned,
        search_text=search_text,
        category_hint=category_hint,
        min_price_hint_inr=min_price,
        max_price_hint_inr=max_price,
        exam_allowed_hint=exam_allowed,
        notes=notes,
    )


def lo_ok(low: Decimal, high: Decimal) -> bool:
    return low <= high
