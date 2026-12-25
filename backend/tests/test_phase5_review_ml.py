"""Phase 5 ML tests: feature pipeline, trained LightGBM artifact, TreeSHAP additivity & fallback."""

from __future__ import annotations

import json
from pathlib import Path

from app.modules.reviews.features import FEATURE_NAMES, extract_review_features
from app.modules.reviews.schemas import ReviewAuthenticityAuditRequest
from app.modules.reviews.service import audit_review_text_ml_or_fallback

ARTIFACT_PATH = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "modules"
    / "reviews"
    / "artifacts"
    / "review_auth_lgbm_v1.json"
)


def test_feature_extractor_deterministic_and_finite() -> None:
    f1 = extract_review_features("Used for 6 months in CAD lab. Battery lasts 5 hours, fan loud!", rating=4)
    f2 = extract_review_features("Used for 6 months in CAD lab. Battery lasts 5 hours, fan loud!", rating=4)
    assert f1 == f2
    assert len(f1) == len(FEATURE_NAMES)


def test_trained_lgbm_artifact_metrics_and_treeshap_inference() -> None:
    assert ARTIFACT_PATH.exists(), "Trained LightGBM artifact must exist."
    meta = json.loads(ARTIFACT_PATH.read_text(encoding="utf-8"))
    assert meta["model_version"] == "lgbm-salminen-v1-calibrated"
    assert meta["dataset"]["license"] == "CC BY 4.0"
    assert meta["held_out_metrics"]["treeshap_max_additivity_error"] < 1e-4
    assert meta["held_out_metrics"]["lightgbm_calibrated"]["roc_auc"] >= 0.70

    res = audit_review_text_ml_or_fallback(
        ReviewAuthenticityAuditRequest(
            title="Two semesters of MATLAB & lab work",
            body=(
                "I used this laptop for 8 months in college labs running MATLAB and Linux builds. "
                "Battery gives about 5 hours, charger is 65W USB-C, fan gets audible during heavy "
                "compiling, however keyboard and display are comfortable for long coding sessions."
            ),
            rating=4,
            verified_purchase=True,
        )
    )
    assert res.explanation_method == "treeshap"
    assert res.model_version == "lgbm-salminen-v1-calibrated"
    assert len(res.drivers) >= 3
    assert any(d.shap_value is not None for d in res.drivers)
    assert len(res.unavailable_signals) >= 3

    short = audit_review_text_ml_or_fallback(ReviewAuthenticityAuditRequest(body="Good item"))
    assert short.label == "insufficient_evidence"
