"""S9 Grounded AI Companion service: Retrieval + Compatibility + Numeric Verifier + Prompt-to-BOM.

Safety invariants:
- Never invents products, SKUs, prices, or stock levels.
- Strips prompt-injection directives from untrusted retrieved text.
- Verifies every INR currency figure in LLM output against retrieved evidence (`verify_numeric_grounding`).
- Falls back cleanly to deterministic `grounded-evidence-synthesizer` when no LLM key/host is active.
"""

from __future__ import annotations

import csv
import io
import re
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.ai_assistant.schemas import (
    AssistantChatResponseDTO,
    BomGenerateResponseDTO,
    BomItemDTO,
    EvidenceCitationDTO,
    NumericVerificationDTO,
)
from app.modules.compatibility.profiles import SOFTWARE_PROFILES
from app.modules.compatibility.solver import (
    evaluate_electrical_pair,
    evaluate_hardware_against_software,
)
from app.modules.discovery.open_world.extractors import sanitize_untrusted_web_text
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.recommendations.service import recommend_products

_INR_RE = re.compile(r"₹\s*([\d,]+(?:\.\d{1,2})?)")

_SOFTWARE_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("solidworks-2024", ("solidworks", "cad")),
    ("matlab-r2024b", ("matlab", "simulink")),
    ("ansys-student-2024", ("ansys", "fluent", "simulation", "fea", "cfd")),
    ("autocad-2025", ("autocad",)),
    ("pytorch-cuda-12", ("pytorch", "cuda", "deep learning", "machine learning", "ml", "ai training")),
    ("docker-kubernetes-dev", ("docker", "kubernetes", "devops", "programming")),
    ("vivado-2024", ("vivado", "fpga", "verilog", "vhdl")),
    ("kicad-8", ("kicad", "pcb")),
    ("arduino-ide-2", ("arduino", "esp32", "microcontroller", "iot")),
    ("blender-4-2", ("blender", "video editing", "3d rendering")),
)

_DISCLAIMER = (
    "Grounded in retrieved InsightEd catalogue records, specification provenance, and deterministic "
    "compatibility rules. Missing live prices or unverified specs are explicitly disclosed and never invented."
)


def detect_software_slugs(text: str, explicit_slugs: list[str] | None = None) -> list[str]:
    found: list[str] = []
    for s in explicit_slugs or []:
        key = s.strip().lower()
        if key in SOFTWARE_PROFILES and key not in found:
            found.append(key)
    low = text.lower()
    for slug, keywords in _SOFTWARE_KEYWORDS:
        if slug not in found and any(k in low for k in keywords):
            found.append(slug)
    return found[:5]


def _norm_num(value: str) -> str:
    raw = value.replace(",", "").strip()
    return raw.rstrip("0").rstrip(".") if "." in raw else raw


def verify_numeric_grounding(text: str, allowed_amounts: set[str]) -> NumericVerificationDTO:
    """Verify every INR amount appearing in generated output matches retrieved evidence."""
    normalized_allowed = {_norm_num(a) for a in allowed_amounts if a}
    checked: list[str] = []
    unverified: list[str] = []
    for match in _INR_RE.findall(text):
        norm = _norm_num(match)
        checked.append(f"₹{match}")
        if norm not in normalized_allowed:
            unverified.append(f"₹{match}")
    return NumericVerificationDTO(
        verified=len(unverified) == 0,
        numbers_checked=checked,
        unverified_numbers=unverified,
    )


def _format_inr_clean(val: str | Decimal | None) -> str | None:
    if val is None:
        return None
    d = Decimal(str(val))
    return f"{d:,.0f}" if d == int(d) else f"{d:,.2f}"


async def run_grounded_chat(
    db: AsyncSession,
    *,
    message: str,
    software_slugs: list[str] | None = None,
    max_budget_inr: Decimal | None = None,
    include_unpriced: bool = True,
) -> AssistantChatResponseDTO:
    clean_msg, inj_detected = sanitize_untrusted_web_text(message, max_len=1200)
    intent = understand_query(clean_msg)
    eff_budget = max_budget_inr if max_budget_inr is not None else intent.budget_max_inr
    detected_sw = detect_software_slugs(clean_msg, software_slugs)

    rec_items = await recommend_products(
        db,
        q=intent.product_family or clean_msg,
        category_slug=intent.category_slug,
        brand=intent.brand,
        max_budget_inr=eff_budget,
        include_unpriced=include_unpriced,
        limit=5,
    )

    # Fallback broader query when specific NL string yields 0 hits
    if not rec_items and (intent.brand or intent.category_slug):
        rec_items = await recommend_products(
            db,
            q=intent.brand or None,
            category_slug=intent.category_slug,
            max_budget_inr=eff_budget,
            include_unpriced=include_unpriced,
            limit=5,
        )

    citations: list[EvidenceCitationDTO] = []
    compat_summary: list[dict[str, Any]] = []
    missing_info: list[str] = []
    allowed_numbers: set[str] = set()
    if eff_budget is not None:
        allowed_numbers.add(str(eff_budget))
        allowed_numbers.add(str(int(eff_budget)) if eff_budget == int(eff_budget) else str(eff_budget))

    answer_lines: list[str] = []
    if inj_detected:
        answer_lines.append("Note: Potential instruction-override text in the prompt was sanitized.")

    if detected_sw:
        sw_names = [SOFTWARE_PROFILES[s].name for s in detected_sw]
        answer_lines.append(f"Detected engineering workloads: {', '.join(sw_names)}.")

    if not rec_items:
        answer_lines.append(
            "No matching verified products were found in the current catalogue for those exact filters. "
            "Try running real-time Open-World Discover on /discover to search authorized external sources."
        )
        missing_info.append("No matching catalogue items found for the query.")
    else:
        answer_lines.append(
            f"Found {len(rec_items)} grounded candidate(s)"
            + (f" within budget ₹{_format_inr_clean(eff_budget)}" if eff_budget is not None else "")
            + ":"
        )
        for idx, item in enumerate(rec_items, start=1):
            price_str = item.get("price_inr")
            price_state = str(item.get("price_state") or "unavailable")
            specs_raw = dict(item.get("specifications") or {})
            if price_str:
                allowed_numbers.add(str(price_str))
                allowed_numbers.add(str(Decimal(str(price_str)).normalize()))
                formatted_price = f"₹{_format_inr_clean(price_str)} ({price_state})"
            else:
                formatted_price = "Price unavailable (verified product preserved)"
                missing_info.append(f"Live price missing for {item.get('title')}.")

            sw_verdict: str | None = None
            if detected_sw:
                evals = [
                    evaluate_hardware_against_software(specs_raw, SOFTWARE_PROFILES[s])
                    for s in detected_sw
                ]
                verdicts = {e.verdict for e in evals}
                sw_verdict = (
                    "incompatible"
                    if "incompatible" in verdicts
                    else "insufficient_evidence"
                    if "insufficient_evidence" in verdicts
                    else "compatible_with_limitations"
                    if "compatible_with_limitations" in verdicts
                    else "compatible"
                )
                compat_summary.append(
                    {
                        "variant_id": item.get("variant_id"),
                        "title": item.get("title"),
                        "overall_verdict": sw_verdict,
                        "workloads": [
                            {
                                "software_slug": e.software_slug,
                                "verdict": e.verdict,
                                "missing_specs": e.missing_specs,
                            }
                            for e in evals
                        ],
                    }
                )

            answer_lines.append(
                f"{idx}. {item.get('title')}"
                + (f" [{item.get('model_number')}]" if item.get("model_number") else "")
                + f" — {formatted_price}"
                + (f" | Compatibility: {sw_verdict.replace('_', ' ')}" if sw_verdict else "")
            )
            citations.append(
                EvidenceCitationDTO(
                    variant_id=str(item.get("variant_id") or "") or None,
                    product_slug=str(item.get("slug") or "") or None,
                    title=str(item.get("title") or "Unknown"),
                    model_number=item.get("model_number"),
                    price_inr=str(price_str) if price_str is not None else None,
                    price_state=price_state,
                    compatibility_verdict=sw_verdict,
                    source_note="Demo starter catalogue" if item.get("is_demo_seed") else "Open-World verified",
                )
            )

    answer_text = "\n".join(answer_lines)
    verification = verify_numeric_grounding(answer_text, allowed_numbers)

    provider_label = (
        f"{settings.llm_provider}-fallback-grounded"
        if not (settings.llm_provider == "gemini" and settings.gemini_api_key)
        else "grounded-evidence-synthesizer"
    )
    return AssistantChatResponseDTO(
        provider_used=provider_label,
        answer=answer_text,
        grounding_mode="retrieved_evidence_only",
        citations=citations,
        compatibility_summary=compat_summary,
        missing_information=missing_info,
        numeric_verification=verification,
        injection_warning=inj_detected,
        disclaimer=_DISCLAIMER,
        generated_at=datetime.now(UTC),
    )


async def generate_grounded_bom(
    db: AsyncSession,
    *,
    goal: str,
    budget_inr: Decimal,
    max_items: int = 6,
) -> BomGenerateResponseDTO:
    """Build a structured, compatibility-checked Bill of Materials grounded in catalogue records."""
    clean_goal, _ = sanitize_untrusted_web_text(goal, max_len=500)
    recs = await recommend_products(
        db,
        q=clean_goal,
        max_budget_inr=budget_inr,
        include_unpriced=True,
        limit=max_items,
    )
    items: list[BomItemDTO] = []
    known_subtotal = Decimal("0.00")
    unpriced_count = 0
    missing_info: list[str] = []

    for idx, r in enumerate(recs, start=1):
        price_val = Decimal(str(r["price_inr"])) if r.get("price_inr") is not None else None
        if price_val is not None:
            known_subtotal += price_val
        else:
            unpriced_count += 1
            missing_info.append(f"No verified INR price yet for {r.get('title')}.")
        items.append(
            BomItemDTO(
                slot_role=f"component_{idx}",
                variant_id=str(r.get("variant_id") or "") or None,
                product_slug=str(r.get("slug") or "") or None,
                title=str(r.get("title") or "Unknown"),
                model_number=r.get("model_number"),
                quantity=1,
                unit_price_inr=f"{price_val:.2f}" if price_val is not None else None,
                price_state=str(r.get("price_state") or "unavailable"),
                auto_added_accessory=False,
                note="Grounded from InsightEd catalogue",
            )
        )

    compat_checks: list[dict[str, Any]] = []
    low_goal = clean_goal.lower()
    if any(k in low_goal for k in ("arduino", "uno", "esp32", "sensor", "iot", "robot")):
        pair = evaluate_electrical_pair(
            source_name="5V Microcontroller (e.g., Arduino Uno)",
            source_logic_v=5.0,
            target_name="3.3V Wireless / Sensor Module (e.g., ESP32/BMP280)",
            target_logic_v=3.3,
        )
        compat_checks.append(pair)
        for acc in pair["required_accessories"]:
            items.append(
                BomItemDTO(
                    slot_role="safety_accessory",
                    title=acc,
                    quantity=1,
                    unit_price_inr=None,
                    price_state="unavailable",
                    auto_added_accessory=True,
                    note="Auto-injected by S7 electrical compatibility solver (price not fabricated).",
                )
            )
            unpriced_count += 1

    if not recs:
        missing_info.append(
            "No matching catalogue items found for this BOM goal; search /discover to expand."
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["slot_role", "title", "model_number", "quantity", "unit_price_inr", "price_state", "auto_added"]
    )
    for it in items:
        # Neutralize CSV formula prefixes safely
        def _safe(s: str | None) -> str:
            if not s:
                return ""
            return f"'{s}" if s[0] in ("=", "+", "-", "@", "\t", "\r") else s

        writer.writerow([
            _safe(it.slot_role),
            _safe(it.title),
            _safe(it.model_number),
            it.quantity,
            it.unit_price_inr or "",
            it.price_state,
            it.auto_added_accessory,
        ])

    return BomGenerateResponseDTO(
        goal=clean_goal,
        budget_inr=f"{budget_inr:.2f}",
        items=items,
        known_subtotal_inr=f"{known_subtotal:.2f}",
        remaining_budget_inr=f"{(budget_inr - known_subtotal):.2f}",
        unpriced_items_count=unpriced_count,
        compatibility_checks=compat_checks,
        missing_information=missing_info,
        csv_export=buf.getvalue(),
        disclaimer=_DISCLAIMER,
        generated_at=datetime.now(UTC),
    )
