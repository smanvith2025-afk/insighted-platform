"""Deterministic natural-language search filter parser for Phase 4A discovery.

Zero LLM calls: extracts category hints, price hints (returned strictly as parsed hints in
4A since full pricing engine arrives in 4C), and cleaned residual text for PostgreSQL
`tsvector` + `pg_trgm` queries.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal

from app.modules.discovery.identity import sanitize_text

_BETWEEN_RE = re.compile(
    r"\bbetween\s*(?:₹|rs\.?|inr)?\s*([\d,]+)\s*(?:and|to|-)\s*(?:₹|rs\.?|inr)?\s*([\d,]+)",
    re.IGNORECASE,
)
_UNDER_RE = re.compile(
    r"\b(?:under|below|less\s+than|max|upto|up\s+to)\s*(?:₹|rs\.?|inr)?\s*([\d,]+)",
    re.IGNORECASE,
)
_OVER_RE = re.compile(
    r"\b(?:above|over|min|at\s+least)\s*(?:₹|rs\.?|inr)?\s*([\d,]+)",
    re.IGNORECASE,
)

_CATEGORY_HINTS: tuple[tuple[str, tuple[str, ...]], ...] = (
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
        ("laptop", "thinkpad", "macbook", "ideapad", "vivobook", "pavilion", "inspiron", "workstation"),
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


def _to_decimal(token: str) -> Decimal | None:
    try:
        val = Decimal(token.replace(",", ""))
        return val if val >= 0 else None
    except Exception:
        return None


def parse_search_query(raw: str | None) -> ParsedQuery:
    """Safely extract deterministic structured filter hints from user search text."""
    if not raw:
        return ParsedQuery(raw_query="", search_text="")

    cleaned = sanitize_text(raw, max_len=200)
    if not cleaned:
        return ParsedQuery(raw_query="", search_text="")

    residual = cleaned
    min_price: Decimal | None = None
    max_price: Decimal | None = None
    notes: list[str] = []

    m_between = _BETWEEN_RE.search(residual)
    if m_between:
        low = _to_decimal(m_between.group(1))
        high = _to_decimal(m_between.group(2))
        if low is not None and high is not None and low <= high:
            min_price, max_price = low, high
            residual = _BETWEEN_RE.sub(" ", residual)
            notes.append("price_hint_deferred_to_phase_4c")
    else:
        m_under = _UNDER_RE.search(residual)
        if m_under:
            max_price = _to_decimal(m_under.group(1))
            residual = _UNDER_RE.sub(" ", residual)
            notes.append("price_hint_deferred_to_phase_4c")
        m_over = _OVER_RE.search(residual)
        if m_over:
            min_price = _to_decimal(m_over.group(1))
            residual = _OVER_RE.sub(" ", residual)
            notes.append("price_hint_deferred_to_phase_4c")

    exam_allowed: bool | None = None
    lowered = cleaned.lower()
    if "non-programmable" in lowered or "non programmable" in lowered or "exam allowed" in lowered:
        exam_allowed = True

    category_hint: str | None = None
    for slug, keywords in _CATEGORY_HINTS:
        if any(kw in lowered for kw in keywords):
            category_hint = slug
            break

    residual = re.sub(r"\s+", " ", residual).strip()
    return ParsedQuery(
        raw_query=cleaned,
        search_text=residual or cleaned,
        category_hint=category_hint,
        min_price_hint_inr=min_price,
        max_price_hint_inr=max_price,
        exam_allowed_hint=exam_allowed,
        notes=notes,
    )
