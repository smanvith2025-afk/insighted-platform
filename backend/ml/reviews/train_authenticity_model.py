"""Offline training, evaluation, calibration, and pure-JSON export for S5 review authenticity.

Dataset provenance:
- Salminen, J., Kandpal, C., Kamel, A. M., Jung, S., & Jansen, B. J. (2022).
  "Creating and detecting fake reviews of online products." Journal of Retailing and Consumer
  Services, 64, 102771.
- License: CC BY 4.0 (attribution required).
- Labels: CG = Computer-Generated (positive class = 1, suspicious), OR = Original human (0).
- Important limitation: CG labels represent GPT-2 generated reviews, not all real-world
  incentivized or human-written deceptive reviews. Output is strictly advisory.

Exports a pure-JSON artifact (`backend/app/modules/reviews/artifacts/review_auth_lgbm_v1.json`)
containing the LightGBM text model, Platt scaling parameters, feature schema, dataset SHA-256,
and held-out test metrics — zero pickle/joblib deserialization risks in production.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import sys
import urllib.request
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import lightgbm as lgb
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.model_selection import train_test_split
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

# Allow running directly as a script from /app
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.modules.reviews.features import (  # noqa: E402
    FEATURE_NAMES,
    UNAVAILABLE_SINGLE_TEXT_SIGNALS,
    extract_review_features,
    normalize_review_for_dedup,
)

DEFAULT_DATASET_URL = (
    "https://raw.githubusercontent.com/SayamAlt/Fake-Reviews-Detection/main/fake%20reviews%20dataset.csv"
)
DEFAULT_DATA_PATH = ROOT / "ml" / "data" / "salminen_fake_reviews.csv"
DEFAULT_ARTIFACT_PATH = ROOT / "app" / "modules" / "reviews" / "artifacts" / "review_auth_lgbm_v1.json"
DEFAULT_REPORT_PATH = ROOT / "ml" / "reviews" / "evaluation_report.json"


def _download_dataset(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": "InsightEd-ML-Trainer/1.0"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        raw = resp.read()
    dest.write_bytes(raw)


def _compute_ece(y_true: np.ndarray, y_prob: np.ndarray, n_bins: int = 10) -> float:
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    ece = 0.0
    n = len(y_true)
    for lo, hi in zip(bins[:-1], bins[1:], strict=False):
        mask = (y_prob >= lo) & (y_prob < hi if hi < 1.0 else y_prob <= hi)
        if not np.any(mask):
            continue
        acc = float(np.mean(y_true[mask]))
        conf = float(np.mean(y_prob[mask]))
        ece += (float(np.sum(mask)) / n) * abs(acc - conf)
    return round(float(ece), 5)


def _evaluate_binary(y_true: np.ndarray, y_prob: np.ndarray, threshold: float = 0.5) -> dict[str, float]:
    y_pred = (y_prob >= threshold).astype(int)
    tn, fp, fn, tp = confusion_matrix(y_true, y_pred, labels=[0, 1]).ravel()
    fpr = float(fp / (fp + tn)) if (fp + tn) > 0 else 0.0
    fnr = float(fn / (fn + tp)) if (fn + tp) > 0 else 0.0
    return {
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 5),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 5),
        "f1": round(float(f1_score(y_true, y_pred, zero_division=0)), 5),
        "pr_auc": round(float(average_precision_score(y_true, y_prob)), 5),
        "roc_auc": round(float(roc_auc_score(y_true, y_prob)), 5),
        "brier_score": round(float(brier_score_loss(y_true, y_prob)), 5),
        "ece_10bin": _compute_ece(y_true, y_prob, 10),
        "fpr": round(fpr, 5),
        "fnr": round(fnr, 5),
    }


def _logit(p: np.ndarray) -> np.ndarray:
    eps = 1e-6
    clipped = np.clip(p, eps, 1.0 - eps)
    return np.log(clipped / (1.0 - clipped))


def _sigmoid(z: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


def train(data_path: Path, artifact_path: Path, report_path: Path, dataset_url: str) -> dict[str, Any]:
    if not data_path.exists():
        print(f"Downloading Salminen et al. (2022) CC-BY-4.0 dataset from {dataset_url} ...")
        _download_dataset(dataset_url, data_path)

    raw_bytes = data_path.read_bytes()
    dataset_sha256 = hashlib.sha256(raw_bytes).hexdigest()

    seen_hashes: set[str] = set()
    rows_x: list[list[float]] = []
    rows_y: list[int] = []
    duplicates_removed = 0
    skipped_invalid = 0

    with data_path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
        reader = csv.DictReader(fh)
        for row in reader:
            text = (row.get("text_") or row.get("text") or "").strip()
            lbl = (row.get("label") or "").strip().upper()
            if not text or lbl not in {"CG", "OR"}:
                skipped_invalid += 1
                continue
            dedup_key = hashlib.sha256(normalize_review_for_dedup(text).encode("utf-8")).hexdigest()
            if dedup_key in seen_hashes:
                duplicates_removed += 1
                continue
            seen_hashes.add(dedup_key)
            rating_val: int | None = None
            raw_rating = (row.get("rating") or "").strip()
            if raw_rating:
                try:
                    rating_val = int(round(float(raw_rating)))
                except ValueError:
                    rating_val = None
            rows_x.append(extract_review_features(text, rating=rating_val))
            rows_y.append(1 if lbl == "CG" else 0)

    x_all = np.asarray(rows_x, dtype=np.float64)
    y = np.asarray(rows_y, dtype=np.int64)
    if len(y) < 1000:
        raise RuntimeError(f"Unexpectedly small dataset after parsing: {len(y)} rows.")

    # Leakage-free stratified 70 / 15 / 15 split on deduplicated texts
    x_train, x_temp, y_train, y_temp = train_test_split(
        x_all, y, test_size=0.30, random_state=42, stratify=y
    )
    x_val, x_test, y_val, y_test = train_test_split(
        x_temp, y_temp, test_size=0.50, random_state=42, stratify=y_temp
    )

    # 1. Baseline: Logistic Regression
    lr_model = make_pipeline(
        StandardScaler(),
        LogisticRegression(max_iter=1000, class_weight="balanced", random_state=42),
    )
    lr_model.fit(x_train, y_train)
    lr_test_prob = lr_model.predict_proba(x_test)[:, 1]
    lr_metrics = _evaluate_binary(y_test, lr_test_prob)

    # 2. Comparison: Random Forest
    rf_model = RandomForestClassifier(
        n_estimators=200,
        max_depth=14,
        min_samples_leaf=5,
        class_weight="balanced_subsample",
        random_state=42,
        n_jobs=-1,
    )
    rf_model.fit(x_train, y_train)
    rf_test_prob = rf_model.predict_proba(x_test)[:, 1]
    rf_metrics = _evaluate_binary(y_test, rf_test_prob)

    # 3. Primary: LightGBM (supports exact native C++ TreeSHAP via pred_contrib=True)
    pos_count = float(np.sum(y_train == 1))
    neg_count = float(np.sum(y_train == 0))
    scale_pos_weight = neg_count / max(1.0, pos_count)

    lgbm_model = lgb.LGBMClassifier(
        n_estimators=350,
        learning_rate=0.05,
        num_leaves=31,
        subsample_for_bin=50000,
        colsample_bytree=0.85,
        subsample=0.85,
        min_child_samples=30,
        scale_pos_weight=scale_pos_weight,
        random_state=42,
        verbose=-1,
    )
    lgbm_model.fit(
        x_train,
        y_train,
        eval_set=[(x_val, y_val)],
        callbacks=[lgb.early_stopping(stopping_rounds=25, verbose=False)],
    )

    val_raw_prob = lgbm_model.predict_proba(x_val)[:, 1]
    test_raw_prob = lgbm_model.predict_proba(x_test)[:, 1]
    lgbm_raw_metrics = _evaluate_binary(y_test, test_raw_prob)

    # Fit Platt sigmoid calibration on validation logits ONLY (zero test leakage)
    calibrator = LogisticRegression(C=1.0, solver="lbfgs")
    calibrator.fit(_logit(val_raw_prob).reshape(-1, 1), y_val)
    platt_a = float(calibrator.coef_[0][0])
    platt_b = float(calibrator.intercept_[0])

    test_cal_prob = _sigmoid(platt_a * _logit(test_raw_prob) + platt_b)
    lgbm_cal_metrics = _evaluate_binary(y_test, test_cal_prob)

    # Verify TreeSHAP additivity sanity on 10 held-out samples
    booster = lgbm_model.booster_
    shap_sample = booster.predict(x_test[:10], pred_contrib=True)
    raw_margin = booster.predict(x_test[:10], raw_score=True)
    max_shap_err = float(np.max(np.abs(np.sum(shap_sample, axis=1) - raw_margin)))
    if not math.isfinite(max_shap_err) or max_shap_err > 1e-4:
        raise RuntimeError(f"TreeSHAP additivity check failed: max_err={max_shap_err}")

    model_str = booster.model_to_string()
    artifact = {
        "model_version": "lgbm-salminen-v1-calibrated",
        "trained_at": datetime.now(UTC).isoformat(),
        "dataset": {
            "name": "Salminen et al. (2022) Fake Reviews Dataset",
            "license": "CC BY 4.0",
            "source_url": dataset_url,
            "sha256": dataset_sha256,
            "citation": (
                "Salminen, J., Kandpal, C., Kamel, A. M., Jung, S., & Jansen, B. J. (2022). "
                "Creating and detecting fake reviews of online products. "
                "Journal of Retailing and Consumer Services, 64, 102771."
            ),
            "total_deduplicated_rows": int(len(y)),
            "duplicates_removed": int(duplicates_removed),
            "skipped_invalid": int(skipped_invalid),
            "label_positive": "CG (computer-generated / suspicious)",
            "label_negative": "OR (original human review)",
            "class_balance_positive_ratio": round(float(np.mean(y)), 5),
        },
        "split": {
            "strategy": "stratified_70_15_15_post_dedup",
            "random_state": 42,
            "train_rows": int(len(y_train)),
            "val_rows": int(len(y_val)),
            "test_rows": int(len(y_test)),
        },
        "feature_names": list(FEATURE_NAMES),
        "unavailable_signals": list(UNAVAILABLE_SINGLE_TEXT_SIGNALS),
        "calibration": {
            "method": "platt_sigmoid_on_val_logits",
            "platt_a": round(platt_a, 8),
            "platt_b": round(platt_b, 8),
        },
        "thresholds": {
            "suspicious_min_prob": 0.65,
            "likely_genuine_max_prob": 0.35,
            "min_word_count": 8,
        },
        "held_out_metrics": {
            "logistic_regression": lr_metrics,
            "random_forest": rf_metrics,
            "lightgbm_uncalibrated": lgbm_raw_metrics,
            "lightgbm_calibrated": lgbm_cal_metrics,
            "treeshap_max_additivity_error": max_shap_err,
        },
        "lgbm_model_str": model_str,
    }

    artifact_path.parent.mkdir(parents=True, exist_ok=True)
    artifact_path.write_text(json.dumps(artifact), encoding="utf-8")

    report = {k: v for k, v in artifact.items() if k != "lgbm_model_str"}
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Train calibrated LightGBM review authenticity model.")
    parser.add_argument("--data-path", type=Path, default=DEFAULT_DATA_PATH)
    parser.add_argument("--dataset-url", type=str, default=DEFAULT_DATASET_URL)
    parser.add_argument("--artifact-path", type=Path, default=DEFAULT_ARTIFACT_PATH)
    parser.add_argument("--report-path", type=Path, default=DEFAULT_REPORT_PATH)
    args = parser.parse_args()
    report = train(args.data_path, args.artifact_path, args.report_path, args.dataset_url)
    print(json.dumps(report["held_out_metrics"], indent=2))


if __name__ == "__main__":
    main()
