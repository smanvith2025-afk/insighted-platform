"""Fair, symmetrical, research-triggered side-by-side product comparison engine."""

from __future__ import annotations

import asyncio
import uuid
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.discovery.models import Brand, Product, ProductVariant
from app.modules.discovery.open_world.integrator import format_canonical_card
from app.modules.discovery.open_world.notebookcheck_price import select_best_offer_with_provenance
from app.modules.discovery.open_world.query_understanding import understand_query
from app.modules.discovery.open_world.ranking import (
    build_benchmarks_summary,
    candidate_ranking_sort_key,
    score_and_annotate_card,
)
from app.modules.pricing.models import Offer, Seller
from app.modules.reviews.collector import collect_reviews_for_variant
from app.modules.reviews.models import BenchmarkMeasurement, ProfessionalReview, Review
from app.modules.reviews.service import get_variant_reviews_summary
from app.modules.specifications.enrichment import assess_spec_completeness, enrich_variant_specifications
from app.modules.specifications.models import ProductSpecification

WORKLOAD_QUERIES: dict[str, str] = {
    "all_round": "Best all-round laptop for a CSE student",
    "programming": "Best programming laptop",
    "ai_ml": "Best laptop for AI/ML development",
    "gaming": "Gaming laptop with good battery life",
    "video_editing": "Best laptop for programming and light video editing",
    "lightweight_display": "Lightweight laptop with excellent display quality",
    "simulations": "Best laptop for simulations and engineering workloads",
}

COMPARISON_SECTIONS: tuple[tuple[str, tuple[tuple[str, str], ...]], ...] = (
    ("Processor", (("cpu", "CPU"), ("cpu_cores", "Cores / Threads"), ("cpu_clock_ghz", "Clock Speed"))),
    ("Graphics", (("gpu", "GPU"), ("gpu_type", "Type"), ("vram_gb", "VRAM"), ("gpu_tgp_w", "TGP / TDP"))),
    (
        "Memory & Upgradeability",
        (
            ("ram_gb", "Installed RAM"),
            ("ram_type", "Memory Type"),
            ("ram_speed_mhz", "Speed"),
            ("ram_slots", "Slots"),
            ("upgradeable_ram", "Upgradeable"),
            ("max_ram_gb", "Max Capacity"),
        ),
    ),
    (
        "Storage & Upgradeability",
        (("storage_gb", "Installed Storage"), ("storage_interface", "Interface"), ("storage_slots", "Slots")),
    ),
    (
        "Display",
        (
            ("display_inches", "Size"),
            ("resolution", "Resolution"),
            ("panel_type", "Panel Type"),
            ("refresh_hz", "Refresh Rate"),
            ("brightness_nits", "Brightness"),
            ("color_gamut", "Colour Gamut"),
            ("color_accuracy_delta_e", "Colour Accuracy (ΔE)"),
            ("hdr", "HDR"),
            ("response_time_ms", "Response Time"),
        ),
    ),
    (
        "Battery & Charging",
        (
            ("battery_wh", "Capacity"),
            ("battery_runtime_wifi_h", "Measured Wi-Fi Runtime"),
            ("charging", "Charging Power"),
        ),
    ),
    (
        "Portability",
        (("weight_kg", "Chassis Weight"), ("charger_weight_g", "Charger Weight"), ("dimensions", "Dimensions")),
    ),
    (
        "Build, Cooling & Noise",
        (("chassis_material", "Build Materials"), ("cooling_fan_noise_db", "Fan Noise (Load)")),
    ),
    (
        "Connectivity & Ports",
        (
            ("ports", "Ports"),
            ("thunderbolt_usb4", "Thunderbolt / USB4"),
            ("hdmi", "HDMI"),
            ("ethernet", "Ethernet"),
            ("wireless", "Wi-Fi"),
            ("bluetooth", "Bluetooth"),
        ),
    ),
    (
        "Input, Audio & Other",
        (
            ("keyboard", "Keyboard"),
            ("webcam", "Webcam"),
            ("speakers", "Speakers"),
            ("os", "OS"),
            ("warranty", "Warranty"),
        ),
    ),
)


class CompareFullRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    variant_ids: list[uuid.UUID] = Field(min_length=2, max_length=4)
    workload: str = Field(default="all_round", max_length=40)
    query: str | None = Field(default=None, max_length=300)
    budget_cap_inr: Decimal | None = Field(default=None, gt=0)
    auto_research: bool = True
    diff_only: bool = False


def _format_spec(sp: ProductSpecification) -> str:
    if sp.value_text:
        return sp.value_text
    if sp.value_numeric is not None:
        return f"{sp.value_numeric:g}{f' {sp.unit}' if sp.unit else ''}"
    if sp.value_bool is not None:
        return "Yes" if sp.value_bool else "No"
    return "Unavailable"


async def build_fair_comparison(
    db: AsyncSession,
    *,
    variant_ids: list[uuid.UUID],
    workload: str = "all_round",
    query: str | None = None,
    budget_cap_inr: Decimal | None = None,
    auto_research: bool = True,
    diff_only: bool = False,
) -> dict[str, Any]:
    """Compare 2–4 exact variants symmetrically with optional live enrichment & honest verdict."""
    unique_ids = list(dict.fromkeys(variant_ids))
    if len(unique_ids) < 2 or len(unique_ids) > 4:
        return {"error": "Provide between 2 and 4 distinct variant IDs."}

    # 1. Symmetrical research trigger when selected variants have sparse specs or reviews
    research_log: dict[str, dict[str, Any]] = {}
    if auto_research:
        for vid in unique_ids:
            v_specs = list(
                (await db.execute(select(ProductSpecification).where(ProductSpecification.variant_id == vid)))
                .scalars()
                .all()
            )
            v_revs = len(
                (await db.execute(select(Review.id).where(Review.variant_id == vid))).scalars().all()
            )
            v_obj = await db.get(ProductVariant, vid)
            v_pro = (
                len(
                    (
                        await db.execute(
                            select(ProfessionalReview.id).where(
                                (ProfessionalReview.variant_id == vid)
                                | (ProfessionalReview.product_id == v_obj.product_id)
                            )
                        )
                    ).scalars().all()
                )
                if v_obj
                else 0
            )
            entry: dict[str, Any] = {"specs": None, "reviews": None}
            if len(v_specs) < 6:
                try:
                    entry["specs"] = await asyncio.wait_for(enrich_variant_specifications(db, vid), timeout=10.0)
                except Exception as exc:
                    entry["specs"] = {"status": "failed", "reason": type(exc).__name__}
            if v_revs == 0 and v_pro == 0:
                try:
                    entry["reviews"] = await asyncio.wait_for(collect_reviews_for_variant(db, vid), timeout=10.0)
                except Exception as exc:
                    entry["reviews"] = {"status": "failed", "reason": type(exc).__name__}
            research_log[str(vid)] = entry
        await db.commit()

    # 2. Load canonical data for every variant
    base_q = (query.strip() if query and query.strip() else WORKLOAD_QUERIES.get(workload, WORKLOAD_QUERIES["all_round"]))
    intent = understand_query(base_q, budget_max_inr=budget_cap_inr)

    headers: list[dict[str, Any]] = []
    specs_by_vid: dict[uuid.UUID, dict[str, ProductSpecification]] = {}
    offers_by_vid: dict[uuid.UUID, Offer | None] = {}
    rev_summaries: dict[uuid.UUID, dict[str, Any]] = {}
    bms_by_vid: dict[uuid.UUID, list[BenchmarkMeasurement]] = {}
    scored_cards: list[dict[str, Any]] = []

    for vid in unique_ids:
        variant = await db.get(ProductVariant, vid)
        if variant is None:
            continue
        product = await db.get(Product, variant.product_id)
        if product is None:
            continue
        brand = await db.get(Brand, product.brand_id) if product.brand_id else None
        specs = list(
            (await db.execute(select(ProductSpecification).where(ProductSpecification.variant_id == vid)))
            .scalars()
            .all()
        )
        specs_by_vid[vid] = {s.attr_key.lower(): s for s in specs}

        var_offer_pairs = list(
            (
                await db.execute(
                    select(Offer, Seller.name)
                    .join(Seller, Seller.id == Offer.seller_id)
                    .where(
                        Offer.variant_id == vid,
                        Offer.is_active.is_(True),
                        Offer.anomaly_flagged.is_(False),
                        Offer.item_condition == "new",
                    )
                    .order_by(Offer.current_price.asc())
                )
            ).all()
        )
        best_offer, best_prov, secondary_ref = select_best_offer_with_provenance(
            [(o, sn) for o, sn in var_offer_pairs]
        )
        offers_by_vid[vid] = best_offer

        rev_dto = await get_variant_reviews_summary(db, vid)
        rev_dict = rev_dto.model_dump(mode="json")
        rev_summaries[vid] = rev_dict

        bms = list(
            (await db.execute(select(BenchmarkMeasurement).where(BenchmarkMeasurement.variant_id == vid)))
            .scalars()
            .all()
        )
        bms_by_vid[vid] = bms

        card = format_canonical_card(
            product,
            variant,
            brand,
            specs,
            best_offer,
            price_provenance=best_prov,
            secondary_price_reference=secondary_ref,
        )
        card["benchmarks_summary"] = build_benchmarks_summary(bms)
        pro_list = rev_dict.get("professional_reviews") or []
        scored_pr = next(
            (p for p in pro_list if p.get("score_value") is not None and p.get("score_scale")),
            None,
        )
        pro_ratio = (
            float(scored_pr["score_value"]) / float(scored_pr["score_scale"])
            if scored_pr and float(scored_pr["score_scale"]) > 0
            else None
        )
        card["review_summary"] = {
            "pro_review_count": len(pro_list),
            "pro_review_exact_count": sum(
                1 for p in pro_list if p.get("config_match_level") == "exact_configuration"
            ),
            "pro_review_family_count": sum(
                1 for p in pro_list if p.get("config_match_level") != "exact_configuration"
            ),
            "pro_score_ratio": pro_ratio,
            "owner_review_count": rev_dict.get("deduplicated_review_count", 0),
        }
        annotated, m_score, _, _ = score_and_annotate_card(card, intent, is_exact_sku=False)
        comp = assess_spec_completeness(specs)
        annotated["completeness"] = comp
        rb = annotated.get("ranking_breakdown") or {}
        scored_cards.append(annotated)

        headers.append(
            {
                "variant_id": str(vid),
                "slug": product.slug,
                "product_title": product.family_name or product.title,
                "variant_label": variant.variant_label,
                "brand_name": brand.name if brand else None,
                "generation_year": variant.generation_year,
                "model_number": variant.model_number,
                "has_spec_conflict": any(s.has_spec_conflict for s in specs),
                "match_score": m_score,
                "ranking_score": annotated.get("ranking_score", m_score),
                "rank_tier": rb.get("rank_tier", 0),
                "battery_evidence_type": rb.get("battery_evidence_type"),
                "evidence_confidence": annotated["evidence_confidence"],
                "spec_completeness_pct": comp["completeness_pct"],
                "critical_missing": comp["critical_missing"],
                "hard_constraints_status": annotated["hard_constraints_status"],
                "price_inr": str(best_offer.current_price) if best_offer else None,
                "price_state": best_offer.price_state if best_offer else "unavailable",
                "price_source_kind": best_prov["price_source_kind"],
                "price_provenance": best_prov,
                "secondary_price_reference": secondary_ref,
                "budget_status": annotated.get("budget_status"),
                "seller_url": best_offer.seller_url if best_offer else None,
                "review_coverage_state": rev_dict.get("coverage_state"),
                "category_counts": rev_dict.get("category_counts"),
                "recurring_strengths": (rev_dict.get("recurring_strengths") or [])[:4],
                "recurring_complaints": (rev_dict.get("recurring_complaints") or [])[:4],
                "conflicting_findings": (rev_dict.get("conflicting_findings") or [])[:3],
            }
        )

    # 3. Build structured 10-section specification comparison matrix with honest cell states
    sections: list[dict[str, Any]] = []
    for sec_title, fields in COMPARISON_SECTIONS:
        sec_rows: list[dict[str, Any]] = []
        for attr_key, label in fields:
            cells: list[dict[str, Any]] = []
            for h in headers:
                vid = uuid.UUID(h["variant_id"])
                sp = specs_by_vid.get(vid, {}).get(attr_key)
                if sp is not None:
                    state = (
                        "conflicting"
                        if sp.has_spec_conflict
                        else ("verified" if sp.is_verified else "family_level")
                    )
                    cells.append(
                        {
                            "variant_id": h["variant_id"],
                            "value": _format_spec(sp),
                            "state": state,
                        }
                    )
                else:
                    cells.append(
                        {
                            "variant_id": h["variant_id"],
                            "value": "Unavailable",
                            "state": "unavailable",
                        }
                    )
            if all(c["state"] == "unavailable" for c in cells):
                continue
            unique_vals = {c["value"].lower() for c in cells if c["state"] != "unavailable"}
            has_diff = len(unique_vals) > 1 or any(c["state"] == "unavailable" for c in cells)
            if diff_only and not has_diff:
                continue
            sec_rows.append({"attr_key": attr_key, "label": label, "has_difference": has_diff, "cells": cells})
        if sec_rows:
            sections.append({"section": sec_title, "rows": sec_rows})

    # 4. Comparable independent benchmarks section (NEVER mixes measured & claimed without labels!)
    bm_names = sorted({bm.metric_name for vid in unique_ids for bm in bms_by_vid.get(vid, [])})
    bm_rows: list[dict[str, Any]] = []
    for m_name in bm_names[:12]:
        cells = []
        for h in headers:
            vid = uuid.UUID(h["variant_id"])
            hit = next((b for b in bms_by_vid.get(vid, []) if b.metric_name == m_name), None)
            if hit and hit.value_numeric is not None:
                kind = "Measured" if hit.is_independently_measured else "Claimed"
                cells.append(
                    {
                        "variant_id": h["variant_id"],
                        "value": f"{hit.value_numeric:g} {hit.unit or ''} ({kind})".strip(),
                        "state": "verified" if hit.is_independently_measured else "partially_verified",
                    }
                )
            else:
                cells.append({"variant_id": h["variant_id"], "value": "Unavailable", "state": "unavailable"})
        bm_rows.append(
            {
                "attr_key": m_name.lower().replace(" ", "_"),
                "label": m_name,
                "has_difference": True,
                "cells": cells,
            }
        )
    if bm_rows:
        sections.append({"section": "Benchmarks & Measurements", "rows": bm_rows})

    # 5. Fair Verdict (explicitly declines to invent a winner when evidence is insufficient!)
    verdict = _compute_fair_verdict(headers, scored_cards, workload=workload, budget_cap_inr=budget_cap_inr)
    return {
        "workload": workload,
        "budget_cap_inr": str(budget_cap_inr) if budget_cap_inr is not None else None,
        "headers": headers,
        "sections": sections,
        "verdict": verdict,
        "research_triggered": research_log,
    }


def _compute_fair_verdict(
    headers: list[dict[str, Any]],
    scored_cards: list[dict[str, Any]],
    *,
    workload: str,
    budget_cap_inr: Decimal | None,
) -> dict[str, Any]:
    if len(headers) < 2:
        return {
            "status": "insufficient_evidence",
            "summary": "At least two valid variants are required for a fair comparison.",
            "recommended_variant_id": None,
            "recommended_title": None,
            "why_recommended": [],
            "other_strengths": {},
            "uncertainties": [],
            "missing_fields_that_could_change_verdict": [],
        }

    comp_vals = [float(h["spec_completeness_pct"]) for h in headers]
    min_comp = min(comp_vals)
    max_comp = max(comp_vals)
    all_missing = sorted({k for h in headers for k in (h.get("critical_missing") or [])})

    # Refuse to declare a winner if any side is too sparse or asymmetry exceeds 45%
    if min_comp < 30.0 or (max_comp - min_comp) > 45.0:
        return {
            "status": "insufficient_evidence",
            "summary": (
                f"Evidence asymmetry is too high for a fair winner "
                f"(spec completeness spans {min_comp:.0f}% to {max_comp:.0f}%). "
                "Verify missing specifications before choosing."
            ),
            "recommended_variant_id": None,
            "recommended_title": None,
            "why_recommended": [],
            "other_strengths": {
                h["variant_id"]: h.get("recurring_strengths") or [] for h in headers
            },
            "uncertainties": [
                f"{h['product_title']} is missing: {', '.join(h['critical_missing'][:4])}"
                for h in headers
                if h.get("critical_missing")
            ],
            "missing_fields_that_could_change_verdict": all_missing[:8],
        }

    # Rank strictly with the same merit ordering key as Discovery (tier, ranking_score, match_score)
    ordered = sorted(scored_cards, key=candidate_ranking_sort_key)
    winner = ordered[0]
    w_id = str(winner["variant_id"])
    w_hdr = next(h for h in headers if h["variant_id"] == w_id)
    w_rb = winner.get("ranking_breakdown") or {}
    w_dims = w_rb.get("dimensions") or {}

    why = list(winner.get("match_reasons") or [])
    if budget_cap_inr is not None and w_hdr.get("price_inr"):
        why.append(f"Verified within budget cap (₹{float(w_hdr['price_inr']):,.0f})")

    other_strengths: dict[str, list[str]] = {}
    for c in ordered[1:]:
        oid = str(c["variant_id"])
        oh = next(h for h in headers if h["variant_id"] == oid)
        s_list: list[str] = []
        if (
            oh.get("price_inr")
            and w_hdr.get("price_inr")
            and Decimal(oh["price_inr"]) < Decimal(w_hdr["price_inr"])
        ):
            s_list.append(
                f"Lower verified price (₹{float(oh['price_inr']):,.0f} vs ₹{float(w_hdr['price_inr']):,.0f})"
            )
        s_list.extend(oh.get("recurring_strengths") or [])
        if not s_list:
            s_list.extend(c.get("match_reasons") or [])
        other_strengths[oid] = list(dict.fromkeys(s_list))[:3]

    uncertainties: list[str] = []
    for h in headers:
        if h["price_state"] == "unavailable":
            uncertainties.append(f"{h['product_title']}: INR price currently unavailable.")
        elif h.get("price_source_kind") == "converted_international_reference":
            prov = h.get("price_provenance") or {}
            nat = (
                f" ({prov['native_price']} {prov['native_currency']})"
                if prov.get("native_price") and prov.get("native_currency")
                else ""
            )
            uncertainties.append(
                f"{h['product_title']}: price is a converted Notebookcheck international reference{nat}, "
                "not a guaranteed Indian retail selling price."
            )
        if h["review_coverage_state"] == "no_reviews_found":
            uncertainties.append(f"{h['product_title']}: no owner/professional reviews extracted yet.")
        elif h["review_coverage_state"] == "extracted_family_only":
            uncertainties.append(f"{h['product_title']}: reviews are family-level only (not exact SKU).")

    # Flag battery evidence asymmetry when the winner has a measured test and others only have capacity
    for c in ordered[1:]:
        c_rb = c.get("ranking_breakdown") or {}
        if (
            w_rb.get("battery_evidence_type") == "measured_independent"
            and c_rb.get("battery_evidence_type") == "capacity_supporting_only"
        ):
            oh = next(h for h in headers if h["variant_id"] == str(c["variant_id"]))
            uncertainties.append(
                f"{oh['product_title']}: battery runtime is not independently measured (capacity only), "
                f"whereas {w_hdr['product_title']} has a measured Wi-Fi test."
            )

    return {
        "status": "evidence_backed",
        "summary": (
            f"For {workload.replace('_', ' ')}, {w_hdr['product_title']} ({w_hdr['variant_label']}) "
            f"leads with Rank {float(w_hdr.get('ranking_score', w_hdr['match_score'])):.1f}/100 "
            f"(Fit {w_hdr['match_score']:.1f}/100, Evidence: {w_hdr['evidence_confidence']}, "
            f"Specs: {w_hdr['spec_completeness_pct']:.0f}%)."
        ),
        "recommended_variant_id": w_id,
        "recommended_title": f"{w_hdr['product_title']} ({w_hdr['variant_label']})",
        "why_recommended": why[:4],
        "other_strengths": other_strengths,
        "uncertainties": uncertainties[:6],
        "missing_fields_that_could_change_verdict": all_missing[:8],
    }
