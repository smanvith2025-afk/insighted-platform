# InsightEd S5 — Review Authenticity Dataset & Model Card

**Model Version:** `lgbm-salminen-v1-calibrated`  
**Trained At:** `2026-12-25T17:47:08Z`  
**Artifact:** `backend/app/modules/reviews/artifacts/review_auth_lgbm_v1.json` (pure JSON + LightGBM model string; zero `pickle`)  
**Evaluation Report:** `backend/ml/reviews/evaluation_report.json`

## 1. Dataset Provenance & Limitations

- **Name:** Salminen et al. (2022) Fake Reviews Dataset
- **License:** Creative Commons Attribution 4.0 International (**CC BY 4.0**)
- **Citation:** Salminen, J., Kandpal, C., Kamel, A. M., Jung, S., & Jansen, B. J. (2022). *Creating and detecting fake reviews of online products.* Journal of Retailing and Consumer Services, 64, 102771.
- **SHA-256:** `ea03422988824bc917b5f7217e3867e27b597c647d5261adfae73cd7a85e1e1a`
- **Rows after normalized-text deduplication:** `40,405` (`27` duplicates removed, `0` invalid skipped, positive ratio `0.49969`)
- **Labels:** `CG` = computer-generated (positive / `suspicious`), `OR` = original human review (`likely_genuine`).
- **Known biases & limitations:**
  - `CG` labels represent GPT-2-generated product reviews, not all real-world incentivized or human-written deceptive reviews. Verified during integration testing: synthetic human-style all-caps promotional spam (`"BEST PRODUCT EVER!!!! Must buy..."`) scores as `likely_genuine` under this model because GPT-2 fake reviews are fluent rather than shouty; `audit_review_text_heuristic()` provides the complementary transparent hype-phrase rule check.
  - Domain is predominantly English e-commerce reviews (US/global); Indian college-student vernacular phrasing can increase false positives.
  - Behavioral signals (`reviewer_account_age_and_velocity`, `temporal_review_burst_cluster`, `cross_product_reviewer_similarity_graph`, `platform_cryptographic_purchase_verification`, `incentivized_refund_or_coupon_metadata`) are **unavailable** for single pasted review texts and are explicitly disclosed on every API response.
  - **Advisory only:** Output MUST never be presented as conclusive proof that a review is fake.

## 2. Leakage-Free Split & Calibration

- **Split:** Stratified `70 / 15 / 15` performed **after** exact lowercase/whitespace deduplication (`28,283` train / `6,061` validation / `6,061` held-out test, `random_state=42`).
- **Calibration:** Platt sigmoid scaling fitted on validation logits **only** (`a=1.02709912`, `b=-0.03909904`).
- **Explainability:** Exact native C++ Lundberg TreeSHAP via `booster.predict(..., pred_contrib=True)` (max additivity error `1.33e-14`).
- **Fallback:** `heuristic-v1-transparent` remains active automatically if LightGBM or the artifact is unavailable, or for short reviews (`< 8` words → `insufficient_evidence`).

## 3. Held-Out Test Evaluation (6,061 Reviews)

| Model | Precision | Recall | F1 | PR-AUC | ROC-AUC | Brier | ECE (10-bin) | FPR | FNR |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Logistic Regression | 0.8111 | 0.8210 | 0.8160 | 0.9010 | 0.9005 | 0.1280 | 0.0081 | 0.1909 | 0.1790 |
| Random Forest | 0.8512 | 0.8781 | 0.8644 | 0.9385 | 0.9399 | 0.1006 | 0.0471 | 0.1533 | 0.1219 |
| LightGBM (uncalibrated) | 0.8610 | 0.8854 | 0.8730 | 0.9484 | 0.9489 | 0.0902 | 0.0072 | 0.1428 | 0.1146 |
| **LightGBM (Platt-calibrated)** | **0.8630** | **0.8821** | **0.8725** | **0.9484** | **0.9489** | **0.0902** | **0.0071** | **0.1398** | **0.1179** |
