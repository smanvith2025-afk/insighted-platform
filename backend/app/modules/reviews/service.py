"""S5 Review Intelligence service with calibrated LightGBM + exact TreeSHAP & heuristic fallback."""

from __future__ import annotations

import json
import math
import re
import uuid
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.auth_profiles.models import StudentProfile, User
from app.modules.discovery.identity import sanitize_text
from app.modules.discovery.models import Product, ProductVariant
from app.modules.reviews.features import (
    FEATURE_DESCRIPTIONS,
    FEATURE_NAMES,
    UNAVAILABLE_SINGLE_TEXT_SIGNALS,
    detect_commercialized_review,
    extract_review_features,
)
from app.modules.reviews.models import (
    BenchmarkMeasurement,
    BrandReliabilityStat,
    ProfessionalReview,
    Review,
    ReviewAuthenticityAssessment,
    ReviewSource,
    ReviewTopicSentiment,
    StudentExperience,
)
from app.modules.reviews.schemas import (
    AuthenticityDriverDTO,
    BenchmarkDTO,
    BrandReliabilityDTO,
    ProfessionalReviewDTO,
    ReviewAuthenticityAuditDTO,
    ReviewAuthenticityAuditRequest,
    ReviewItemDTO,
    StudentExperienceCreateRequest,
    StudentExperienceDTO,
    TopicSentimentDTO,
    VariantReviewsSummaryDTO,
)

_ARTIFACT_PATH = Path(__file__).resolve().parent / "artifacts" / "review_auth_lgbm_v1.json"

_HYPE_PHRASES = (
    "best product ever",
    "must buy",
    "life changing",
    "mind blowing",
    "100% recommend",
    "buy without thinking",
    "paisa vasool",
    "awesome product",
    "superb quality",
    "nice product",
    "very good product",
)

_SPECIFIC_TECHNICAL_TERMS = (
    "battery", "thermal", "fan", "hinge", "screen", "display", "keyboard", "port",
    "charger", "usb", "hdmi", "ram", "ssd", "bios", "driver", "linux", "ubuntu",
    "matlab", "cad", "solidworks", "voltage", "accuracy", "calibration", "probe",
    "warranty", "service center", "months", "weeks", "semester", "lab",
)

_ML_DISCLAIMER = (
    "Advisory probabilistic signal from calibrated LightGBM trained on Salminen et al. (2022, CC BY 4.0) "
    "with exact TreeSHAP explanations. Does NOT prove a review is fake; always compare independent sources."
)

_HEURISTIC_DISCLAIMER = (
    "Heuristic advisory signal only (fallback when ML artifact unavailable; not definitive proof "
    "of review authenticity). Always weigh multiple independent sources."
)


def _logit(p: float) -> float:
    eps = 1e-6
    clipped = max(eps, min(1.0 - eps, p))
    return math.log(clipped / (1.0 - clipped))


def _sigmoid(z: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


@lru_cache(maxsize=1)
def _load_lgbm_bundle() -> tuple[Any, dict[str, Any]] | None:
    if not _ARTIFACT_PATH.exists():
        return None
    try:
        import lightgbm as lgb

        meta = json.loads(_ARTIFACT_PATH.read_text(encoding="utf-8"))
        booster = lgb.Booster(model_str=meta["lgbm_model_str"])
        return booster, meta
    except Exception:
        return None


def clear_model_cache() -> None:
    _load_lgbm_bundle.cache_clear()


def _build_commercialized_override(
    comm: dict[str, Any],
    *,
    model_version: str,
    explanation_method: str,
    existing_drivers: list[AuthenticityDriverDTO] | None = None,
) -> ReviewAuthenticityAuditDTO:
    conf_val = max(0.88, float(comm["commercialized_score"]))
    signals = list(comm["commercialized_signals"])
    category = str(comm["commercialized_category"])
    comm_driver = AuthenticityDriverDTO(
        feature="commercialized_or_sponsored_signal",
        impact="negative",
        detail=f"Commercialized ({category}): {'; '.join(signals[:3])}",
        shap_value=round(float(comm["commercialized_score"]), 4),
    )
    drivers = [comm_driver, *(existing_drivers or [])][:6]
    return ReviewAuthenticityAuditDTO(
        label="suspicious",
        confidence=Decimal(f"{conf_val:.3f}"),
        suspicious_probability=round(conf_val, 4),
        model_version=model_version,
        explanation_method=explanation_method,  # type: ignore[arg-type]
        drivers=drivers,
        unavailable_signals=list(UNAVAILABLE_SINGLE_TEXT_SIGNALS),
        disclaimer=(
            "Commercialized/sponsored/affiliate/incentivized or promotional hype signals detected "
            "deterministically. Excluded from genuine independent review views and sentiment aggregates."
        ),
        assessed_at=datetime.now(UTC),
        is_commercialized=True,
        commercialized_category=category,  # type: ignore[arg-type]
        commercialized_signals=signals,
    )


def audit_review_text_heuristic(payload: ReviewAuthenticityAuditRequest) -> ReviewAuthenticityAuditDTO:
    """Deterministic transparent fallback audit of user-pasted review text."""
    comm = detect_commercialized_review(
        payload.title,
        payload.body,
        source_url=payload.source_url,
        rating=payload.rating,
    )
    if comm["is_commercialized"]:
        return _build_commercialized_override(
            comm,
            model_version="heuristic-v1-transparent",
            explanation_method="heuristic",
        )

    text = f"{payload.title or ''} {payload.body}".strip()
    lowered = text.lower()
    words = re.findall(r"[a-zA-Z0-9]+", lowered)
    word_count = len(words)
    drivers: list[AuthenticityDriverDTO] = []

    if word_count < 8:
        drivers.append(
            AuthenticityDriverDTO(
                feature="review_length",
                impact="neutral",
                detail=f"Only {word_count} words provided; insufficient detail for an authenticity signal.",
            )
        )
        return ReviewAuthenticityAuditDTO(
            label="insufficient_evidence",
            confidence=Decimal("0.300"),
            model_version="heuristic-v1-transparent",
            explanation_method="heuristic",
            drivers=drivers,
            unavailable_signals=list(UNAVAILABLE_SINGLE_TEXT_SIGNALS),
            disclaimer=_HEURISTIC_DISCLAIMER,
            assessed_at=datetime.now(UTC),
        )

    score = Decimal("0.500")
    specific_hits = [term for term in _SPECIFIC_TECHNICAL_TERMS if term in lowered]
    if specific_hits:
        score += min(Decimal("0.220"), Decimal("0.045") * len(specific_hits))
        drivers.append(
            AuthenticityDriverDTO(
                feature="technical_specificity",
                impact="positive",
                detail=f"Mentions concrete usage/hardware attributes: {', '.join(specific_hits[:6])}.",
            )
        )

    hype_hits = [p for p in _HYPE_PHRASES if p in lowered]
    if hype_hits:
        score -= min(Decimal("0.300"), Decimal("0.110") * len(hype_hits))
        drivers.append(
            AuthenticityDriverDTO(
                feature="generic_promotional_phrases",
                impact="negative",
                detail=f"Contains generic hype phrasing: {', '.join(hype_hits[:4])}.",
            )
        )

    has_caveat = bool(re.search(r"\b(but|however|although|except|con|downside|issue|minor|weak)\b", lowered))
    if has_caveat:
        score += Decimal("0.100")
        drivers.append(
            AuthenticityDriverDTO(
                feature="balanced_tradeoff_language",
                impact="positive",
                detail="Includes nuance or tradeoff commentary alongside evaluation.",
            )
        )

    if payload.verified_purchase:
        score += Decimal("0.120")
        drivers.append(
            AuthenticityDriverDTO(
                feature="verified_purchase_flag",
                impact="positive",
                detail="Caller indicated a verified purchase context (self-reported unless platform-verified).",
            )
        )

    score = max(Decimal("0.050"), min(Decimal("0.950"), score)).quantize(Decimal("0.001"))
    if score >= Decimal("0.620"):
        label = "likely_genuine"
        confidence = score
    elif score <= Decimal("0.380"):
        label = "suspicious"
        confidence = (Decimal("1.000") - score).quantize(Decimal("0.001"))
    else:
        label = "insufficient_evidence"
        confidence = Decimal("0.500")

    return ReviewAuthenticityAuditDTO(
        label=label,  # type: ignore[arg-type]
        confidence=confidence,
        model_version="heuristic-v1-transparent",
        explanation_method="heuristic",
        drivers=drivers,
        unavailable_signals=list(UNAVAILABLE_SINGLE_TEXT_SIGNALS),
        disclaimer=_HEURISTIC_DISCLAIMER,
        assessed_at=datetime.now(UTC),
    )


def audit_review_text_ml_or_fallback(payload: ReviewAuthenticityAuditRequest) -> ReviewAuthenticityAuditDTO:
    """Run calibrated LightGBM + exact TreeSHAP attribution + commercialized-review override."""
    comm = detect_commercialized_review(
        payload.title,
        payload.body,
        source_url=payload.source_url,
        rating=payload.rating,
    )
    if comm["is_commercialized"]:
        return _build_commercialized_override(
            comm,
            model_version="lgbm-salminen-v1-commercialized-filter",
            explanation_method="heuristic",
        )

    text = f"{payload.title or ''} {payload.body}".strip()
    words = re.findall(r"[a-zA-Z0-9]+", text)
    if len(words) < 8:
        return audit_review_text_heuristic(payload)

    bundle = _load_lgbm_bundle()
    if bundle is None:
        return audit_review_text_heuristic(payload)

    try:
        import numpy as np

        booster, meta = bundle
        feat_vals = extract_review_features(text, rating=payload.rating)
        x = np.asarray([feat_vals], dtype=np.float64)

        raw_prob = float(booster.predict(x)[0])
        cal = meta["calibration"]
        cal_prob = _sigmoid(float(cal["platt_a"]) * _logit(raw_prob) + float(cal["platt_b"]))
        cal_prob = max(0.001, min(0.999, cal_prob))

        contrib = booster.predict(x, pred_contrib=True)[0]
        feat_names = list(meta.get("feature_names") or FEATURE_NAMES)
        feat_contribs = [
            (feat_names[i], float(contrib[i]), feat_vals[i])
            for i in range(min(len(feat_names), len(contrib) - 1))
        ]
        feat_contribs.sort(key=lambda t: abs(t[1]), reverse=True)

        drivers: list[AuthenticityDriverDTO] = []
        for fname, shap_val, raw_v in feat_contribs[:6]:
            # Positive SHAP increases P(suspicious / CG), so impact is "negative" for trust
            impact: str = "negative" if shap_val > 0.01 else "positive" if shap_val < -0.01 else "neutral"
            direction = "increases suspiciousness" if shap_val > 0 else "supports authenticity"
            desc = FEATURE_DESCRIPTIONS.get(fname, fname)
            drivers.append(
                AuthenticityDriverDTO(
                    feature=fname,
                    impact=impact,  # type: ignore[arg-type]
                    detail=f"{desc} (value={raw_v:g}) {direction}.",
                    shap_value=round(shap_val, 4),
                )
            )

        thr = meta.get("thresholds", {})
        susp_min = float(thr.get("suspicious_min_prob", 0.65))
        gen_max = float(thr.get("likely_genuine_max_prob", 0.35))
        if cal_prob >= susp_min:
            label = "suspicious"
            confidence = Decimal(f"{cal_prob:.3f}")
        elif cal_prob <= gen_max:
            label = "likely_genuine"
            confidence = Decimal(f"{(1.0 - cal_prob):.3f}")
        else:
            label = "insufficient_evidence"
            confidence = Decimal(f"{max(cal_prob, 1.0 - cal_prob):.3f}")

        return ReviewAuthenticityAuditDTO(
            label=label,  # type: ignore[arg-type]
            confidence=confidence,
            suspicious_probability=round(cal_prob, 4),
            model_version=str(meta.get("model_version", "lgbm-salminen-v1-calibrated")),
            explanation_method="treeshap",
            drivers=drivers,
            unavailable_signals=list(meta.get("unavailable_signals") or UNAVAILABLE_SINGLE_TEXT_SIGNALS),
            disclaimer=_ML_DISCLAIMER,
            assessed_at=datetime.now(UTC),
        )
    except Exception:
        return audit_review_text_heuristic(payload)


async def get_variant_reviews_summary(
    db: AsyncSession,
    variant_id: uuid.UUID,
    *,
    include_filtered: bool = False,
) -> VariantReviewsSummaryDTO:
    """Retrieve stored genuine reviews, authenticity distributions, durability patterns & brand reliability."""
    variant = await db.get(ProductVariant, variant_id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found.")
    product = await db.get(Product, variant.product_id)

    review_rows = (
        await db.execute(
            select(Review, ReviewSource, ReviewAuthenticityAssessment)
            .join(ReviewSource, Review.source_id == ReviewSource.id)
            .outerjoin(
                ReviewAuthenticityAssessment,
                ReviewAuthenticityAssessment.review_id == Review.id,
            )
            .where(Review.variant_id == variant_id)
            .order_by(Review.reviewed_at.desc())
            .limit(100)
        )
    ).all()

    auth_dist: dict[str, int] = {
        "likely_genuine": 0,
        "suspicious": 0,
        "insufficient_evidence": 0,
        "unassessed": 0,
    }
    source_cov: dict[str, int] = {}
    reviews: list[ReviewItemDTO] = []
    seen_clusters: set[str] = set()
    exact_cfg_cnt = 0
    family_lvl_cnt = 0
    commercialized_filtered_count = 0
    suspicious_filtered_count = 0
    filtered_review_reasons: list[str] = []
    for r, src, assess in review_rows:
        comm = detect_commercialized_review(
            r.title,
            r.body,
            source_url=r.source_url,
            rating=r.rating,
        )
        eff_label: str | None = (
            "suspicious"
            if comm["is_commercialized"]
            else (assess.label if assess is not None else None)
        )
        if eff_label is not None:
            auth_dist[eff_label] = auth_dist.get(eff_label, 0) + 1
        else:
            auth_dist["unassessed"] += 1

        is_excluded = comm["is_commercialized"] or eff_label == "suspicious"
        if not include_filtered and is_excluded:
            suspicious_filtered_count += 1
            if comm["is_commercialized"]:
                commercialized_filtered_count += 1
                for sig in comm["commercialized_signals"]:
                    reason_lbl = f"{comm['commercialized_category']}: {sig}"
                    if reason_lbl not in filtered_review_reasons and len(filtered_review_reasons) < 6:
                        filtered_review_reasons.append(reason_lbl)
            else:
                reason_lbl = "suspicious authenticity assessment"
                if reason_lbl not in filtered_review_reasons and len(filtered_review_reasons) < 6:
                    filtered_review_reasons.append(reason_lbl)
            continue

        ck = r.dedup_cluster_hash or r.content_hash
        is_dup = ck in seen_clusters
        seen_clusters.add(ck)
        if not is_dup:
            source_cov[src.source_type] = source_cov.get(src.source_type, 0) + 1
            if r.config_match_level == "exact_configuration":
                exact_cfg_cnt += 1
            else:
                family_lvl_cnt += 1
        reviews.append(
            ReviewItemDTO(
                id=r.id,
                source_type=src.source_type,
                base_trust_weight=src.base_trust_weight,
                rating=r.rating,
                title=r.title,
                body=r.body,
                verified_purchase=r.verified_purchase,
                config_match_level=r.config_match_level,
                source_url=r.source_url,
                reviewed_at=r.reviewed_at,
                assessment_label=eff_label,  # type: ignore[arg-type]
                assessment_confidence=(
                    Decimal(f"{max(0.88, float(comm['commercialized_score'])):.3f}")
                    if comm["is_commercialized"]
                    else (assess.confidence if assess is not None else None)
                ),
                assessment_disclaimer=assess.disclaimer if assess is not None else None,
                shap_drivers=list(assess.shap_drivers or []) if assess is not None else [],
                is_commercialized=bool(comm["is_commercialized"]),
                commercialized_category=str(comm["commercialized_category"]),
                commercialized_signals=list(comm["commercialized_signals"]),
            )
        )

    # Load professional reviews (exact variant first, then family-level clearly labelled)
    pro_rows = (
        await db.execute(
            select(ProfessionalReview)
            .where(
                (ProfessionalReview.variant_id == variant_id)
                | (ProfessionalReview.product_id == variant.product_id)
            )
            .order_by(ProfessionalReview.published_at.desc().nulls_last(), ProfessionalReview.created_at.desc())
            .limit(25)
        )
    ).scalars().all()
    pro_dtos: list[ProfessionalReviewDTO] = []
    for pr in pro_rows:
        pr_comm = detect_commercialized_review(
            pr.headline,
            pr.summary or "",
            source_url=pr.review_url,
        )
        if not include_filtered and pr_comm["is_commercialized"]:
            commercialized_filtered_count += 1
            suspicious_filtered_count += 1
            for sig in pr_comm["commercialized_signals"]:
                reason_lbl = f"editorial {pr_comm['commercialized_category']}: {sig}"
                if reason_lbl not in filtered_review_reasons and len(filtered_review_reasons) < 6:
                    filtered_review_reasons.append(reason_lbl)
            continue
        pro_dtos.append(
            ProfessionalReviewDTO(
                id=pr.id,
                publication=pr.publication,
                author=pr.author,
                headline=pr.headline,
                summary=pr.summary,
                review_url=pr.review_url,
                score_value=pr.score_value,
                score_scale=pr.score_scale,
                pros=[str(x) for x in (pr.pros_json or [])],
                cons=[str(x) for x in (pr.cons_json or [])],
                config_match_level="exact_configuration" if pr.variant_id == variant_id else "family_level",
                published_at=pr.published_at,
            )
        )

    # Load measured benchmarks for this exact variant
    bm_rows = (
        await db.execute(
            select(BenchmarkMeasurement)
            .where(BenchmarkMeasurement.variant_id == variant_id)
            .order_by(BenchmarkMeasurement.category, BenchmarkMeasurement.metric_name)
        )
    ).scalars().all()
    bm_dtos = [
        BenchmarkDTO(
            id=bm.id,
            category=bm.category,
            metric_name=bm.metric_name,
            value_numeric=bm.value_numeric,
            value_text=bm.value_text,
            unit=bm.unit,
            test_methodology=bm.test_methodology,
            is_independently_measured=bm.is_independently_measured,
            source_name=bm.source_name,
            source_url=bm.source_url,
            measured_at=bm.measured_at,
        )
        for bm in bm_rows
    ]

    # Load 12-topic sentiment rows
    topic_rows = (
        await db.execute(
            select(ReviewTopicSentiment).where(ReviewTopicSentiment.variant_id == variant_id)
        )
    ).scalars().all()
    topic_dtos = [
        TopicSentimentDTO(
            topic=tr.topic,
            positive_count=tr.positive_count,
            negative_count=tr.negative_count,
            mixed_count=tr.mixed_count,
            recurring_praise=[str(x) for x in (tr.recurring_praise_json or [])],
            recurring_complaints=[str(x) for x in (tr.recurring_complaints_json or [])],
            sample_excerpts=list(tr.sample_excerpts_json or []),
            config_match_level=tr.config_match_level,
        )
        for tr in topic_rows
    ]

    exp_rows = (
        (
            await db.execute(
                select(StudentExperience)
                .where(StudentExperience.variant_id == variant_id)
                .order_by(StudentExperience.created_at.desc())
                .limit(50)
            )
        )
        .scalars()
        .all()
    )

    endorsement_counts: dict[str, int] = {"recommended": 0, "conditional": 0, "avoid": 0}
    failure_counter: Counter[str] = Counter()
    failure_count = 0
    total_months = 0
    experiences: list[StudentExperienceDTO] = []
    for e in exp_rows:
        endorsement_counts[e.endorsement_type] = endorsement_counts.get(e.endorsement_type, 0) + 1
        if e.failure_occurred:
            failure_count += 1
            if e.failure_component:
                failure_counter[e.failure_component.strip().lower()] += 1
        total_months += e.months_owned
        experiences.append(
            StudentExperienceDTO(
                id=e.id,
                variant_id=e.variant_id,
                semester_used=e.semester_used,
                months_owned=e.months_owned,
                condition_now=e.condition_now,
                failure_occurred=e.failure_occurred,
                failure_component=e.failure_component,
                endorsement_type=e.endorsement_type,  # type: ignore[arg-type]
                pros=e.pros,
                cons=e.cons,
                created_at=e.created_at,
            )
        )

    avg_months = (
        (Decimal(total_months) / Decimal(len(exp_rows))).quantize(Decimal("0.1"))
        if exp_rows
        else None
    )

    brand_rel: BrandReliabilityDTO | None = None
    if product is not None and product.brand_id is not None:
        rel_row = (
            await db.execute(
                select(BrandReliabilityStat).where(
                    BrandReliabilityStat.brand_id == product.brand_id,
                    BrandReliabilityStat.category_id == product.category_id,
                )
            )
        ).scalar_one_or_none()
        if rel_row is not None:
            brand_rel = BrandReliabilityDTO(
                brand_id=rel_row.brand_id,
                category_id=rel_row.category_id,
                sample_size=rel_row.sample_size,
                reliability_band=rel_row.reliability_band,
                failure_rate_ci=dict(rel_row.failure_rate_ci or {}),
                updated_at=rel_row.updated_at,
            )

    has_research = bool(reviews or pro_dtos or bm_dtos or exp_rows)
    seen_pro_keys: set[str] = set()
    unique_pro_dtos: list[ProfessionalReviewDTO] = []
    for pr_dto in pro_dtos:
        pkey = (pr_dto.review_url or pr_dto.headline or str(pr_dto.id)).strip().lower()
        if pkey in seen_pro_keys:
            continue
        seen_pro_keys.add(pkey)
        unique_pro_dtos.append(pr_dto)
    exact_pro_cnt = sum(1 for p in unique_pro_dtos if p.config_match_level == "exact_configuration")
    family_pro_cnt = sum(1 for p in unique_pro_dtos if p.config_match_level != "exact_configuration")
    total_collected = len(reviews) + len(pro_dtos)
    total_deduplicated = len(seen_clusters) + len(unique_pro_dtos)
    cat_counts = {
        "professional": len(unique_pro_dtos),
        "retailer": source_cov.get("marketplace", 0),
        "owner_verified": len(experiences),
        "community": source_cov.get("general_customer", 0),
    }
    match_counts = {
        "exact_configuration": exact_cfg_cnt + exact_pro_cnt,
        "closely_related": 0,
        "family_level": family_lvl_cnt + family_pro_cnt,
        "unresolved": 0,
    }
    if match_counts["exact_configuration"] > 0:
        coverage_state: str = "extracted_exact"
    elif has_research:
        coverage_state = "extracted_family_only"
    else:
        coverage_state = "no_reviews_found"

    source_names = sorted(
        {
            *(p.publication for p in unique_pro_dtos),
            *(s.replace("_", " ").title() for s in source_cov),
            *(["Verified Student Reports"] if experiences else []),
        }
    )
    recurring_strengths: list[str] = []
    recurring_complaints: list[str] = []
    conflicting_findings: list[dict[str, Any]] = []
    for t in topic_dtos:
        for p in t.recurring_praise[:1]:
            recurring_strengths.append(f"{t.topic.replace('_', ' ').title()}: {p}")
        for c in t.recurring_complaints[:1]:
            recurring_complaints.append(f"{t.topic.replace('_', ' ').title()}: {c}")
        if t.positive_count > 0 and t.negative_count > 0:
            conflicting_findings.append(
                {
                    "topic": t.topic,
                    "positive_count": t.positive_count,
                    "negative_count": t.negative_count,
                    "note": (
                        f"Mixed feedback on {t.topic.replace('_', ' ')}: "
                        f"{t.positive_count} positive vs {t.negative_count} negative report(s)."
                    ),
                }
            )
    for pr in unique_pro_dtos[:3]:
        for p in pr.pros[:2]:
            recurring_strengths.append(f"{pr.publication}: {p}")
        for c in pr.cons[:2]:
            recurring_complaints.append(f"{pr.publication}: {c}")

    return VariantReviewsSummaryDTO(
        variant_id=variant_id,
        research_status="researched" if has_research else "not_yet_researched",
        coverage_state=coverage_state,  # type: ignore[arg-type]
        review_count=len(reviews),
        total_reviews_collected=total_collected,
        deduplicated_review_count=total_deduplicated,
        exact_config_review_count=match_counts["exact_configuration"],
        family_level_review_count=match_counts["family_level"],
        category_counts=cat_counts,
        match_level_counts=match_counts,
        source_names=source_names,
        recurring_strengths=list(dict.fromkeys(recurring_strengths))[:8],
        recurring_complaints=list(dict.fromkeys(recurring_complaints))[:8],
        conflicting_findings=conflicting_findings[:6],
        student_experience_count=len(experiences),
        endorsement_counts=endorsement_counts,
        authenticity_distribution=auth_dist,
        source_coverage=source_cov,
        failure_reports_count=failure_count,
        common_failure_components=dict(failure_counter.most_common(5)),
        average_months_owned=avg_months,
        reviews=reviews,
        professional_reviews=pro_dtos,
        benchmarks=bm_dtos,
        topic_sentiments=topic_dtos,
        student_experiences=experiences,
        brand_reliability=brand_rel,
        genuine_only_enforced=not include_filtered,
        commercialized_filtered_count=commercialized_filtered_count,
        suspicious_filtered_count=suspicious_filtered_count,
        filtered_review_reasons=filtered_review_reasons,
        trust_notice=(
            "Genuine reviews only: InsightEd automatically detects and excludes commercialized, "
            "sponsored, affiliate, incentivized, and suspicious reviews (calibrated LightGBM + "
            "TreeSHAP + commercialized-signal filter). Family-level evidence is separated from "
            "exact-configuration matches."
        ),
    )


async def submit_student_experience(
    db: AsyncSession,
    *,
    variant_id: uuid.UUID,
    student_user: User,
    payload: StudentExperienceCreateRequest,
) -> StudentExperienceDTO:
    """Persist a verified student durability & endorsement report (sanitized plain text)."""
    variant = await db.get(ProductVariant, variant_id)
    if variant is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Product variant not found.")

    profile = (
        await db.execute(select(StudentProfile).where(StudentProfile.user_id == student_user.id))
    ).scalar_one_or_none()

    exp_kwargs: dict[str, Any] = {
        "variant_id": variant_id,
        "user_id": student_user.id,
        "branch_id": profile.branch_id if profile is not None else None,
        "semester_used": payload.semester_used,
        "months_owned": payload.months_owned,
        "condition_now": sanitize_text(payload.condition_now, max_len=64),
        "failure_occurred": payload.failure_occurred,
        "failure_component": (
            sanitize_text(payload.failure_component, max_len=160) if payload.failure_component else None
        ),
        "endorsement_type": payload.endorsement_type,
        "pros": sanitize_text(payload.pros, max_len=1000) if payload.pros else None,
        "cons": sanitize_text(payload.cons, max_len=1000) if payload.cons else None,
    }
    record = StudentExperience(**exp_kwargs)
    db.add(record)
    await db.commit()
    await db.refresh(record)
    return StudentExperienceDTO(
        id=record.id,
        variant_id=record.variant_id,
        semester_used=record.semester_used,
        months_owned=record.months_owned,
        condition_now=record.condition_now,
        failure_occurred=record.failure_occurred,
        failure_component=record.failure_component,
        endorsement_type=record.endorsement_type,  # type: ignore[arg-type]
        pros=record.pros,
        cons=record.cons,
        created_at=record.created_at,
    )
