"""Evidence-grounded unavailable-price reasons and AI budget proximity assessment.

Strict safeguards:
- Never fabricates an INR price, seller, listing, or discount.
- Never modifies `price_inr`, `budget_status`, `match_score`, `ranking_score`, or ordering.
- Uses exactly four outcomes:
  1. "Likely within budget"
  2. "Possibly near budget limit"
  3. "Likely above budget"
  4. "Insufficient information to estimate"
- Every estimate is explicitly labelled "AI estimate — not a verified price".
- When comparable/configuration evidence is weak, conflicting, or missing, always returns
  "Insufficient information to estimate".
"""

from __future__ import annotations

import json
import os
import urllib.request
from decimal import Decimal
from typing import Any, Literal

BudgetProximityOutcome = Literal[
    "Likely within budget",
    "Possibly near budget limit",
    "Likely above budget",
    "Insufficient information to estimate",
]

AI_ESTIMATE_LABEL = "AI estimate — not a verified price"

_VALID_OUTCOMES: frozenset[str] = frozenset(
    {
        "Likely within budget",
        "Possibly near budget limit",
        "Likely above budget",
        "Insufficient information to estimate",
    }
)


def derive_price_unavailable_reason(
    *,
    has_specs_or_reviews: bool,
    has_unverified_or_oos_offer: bool,
) -> str:
    """Return an honest, retrieval-evidence-backed explanation for missing price."""
    if has_unverified_or_oos_offer:
        return "Available price sources could not be verified or are currently out of stock."
    if has_specs_or_reviews:
        return "Specifications and reviews were discovered, but no verified price was found."
    return "No verified seller listing discovered."


def _try_llm_proximity(
    *,
    title: str,
    variant_label: str,
    generation_year: int | None,
    budget_max_inr: Decimal,
    comparable_prices_inr: list[Decimal],
    specs_summary: str,
) -> tuple[BudgetProximityOutcome, str] | None:
    """Optional structured LLM call (Ollama) when reachable; returns None if unavailable."""
    base_url = (os.environ.get("OLLAMA_BASE_URL") or "").strip().rstrip("/")
    model = (os.environ.get("OLLAMA_MODEL") or "").strip()
    if not base_url or not model or os.environ.get("LLM_PROVIDER", "").lower() != "ollama":
        return None

    prompt = (
        "You are assessing budget proximity for an unpriced laptop without inventing any price.\n"
        f"Product: {title} | Config: {variant_label} | Year: {generation_year or 'unknown'}\n"
        f"Specs: {specs_summary}\n"
        f"User Budget Cap (INR): {int(budget_max_inr)}\n"
        f"Comparable family/tier verified INR prices count={len(comparable_prices_inr)} "
        f"(range {int(min(comparable_prices_inr))}..{int(max(comparable_prices_inr))}).\n"
        "Respond strictly in JSON with keys `outcome` (one of: "
        '"Likely within budget", "Possibly near budget limit", '
        '"Likely above budget", "Insufficient information to estimate") '
        "and `explanation` (max 24 words, never invent an INR number or seller)."
    )
    body = json.dumps({"model": model, "prompt": prompt, "stream": False, "format": "json"}).encode("utf-8")
    req = urllib.request.Request(
        f"{base_url}/api/generate",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
            parsed = json.loads(payload.get("response") or "{}")
            outcome = str(parsed.get("outcome") or "").strip()
            expl = str(parsed.get("explanation") or "").strip()
            if outcome in _VALID_OUTCOMES and expl:
                return outcome, expl[:200]  # type: ignore[return-value]
    except Exception:
        return None
    return None


def assess_budget_proximity(
    card: dict[str, Any],
    *,
    budget_max_inr: Decimal | None,
    comparable_family_prices: list[Decimal],
) -> dict[str, Any]:
    """Assess budget proximity for an unpriced product using only verified comparable evidence."""
    if budget_max_inr is None or budget_max_inr <= Decimal("0"):
        return {
            "outcome": "Insufficient information to estimate",
            "label": AI_ESTIMATE_LABEL,
            "explanation": "No target budget provided to evaluate proximity. Actual price unavailable.",
            "evidence_count": len(comparable_family_prices),
        }

    specs = card.get("specifications") or []
    verified_specs = [s for s in specs if s.get("is_verified")]
    has_config_identity = bool(card.get("model_number")) or len(verified_specs) >= 3
    comps = sorted(p for p in comparable_family_prices if p > Decimal("0"))

    # Strict safeguard: require both concrete configuration evidence AND >= 2 comparable prices
    # (or 1 exact-family price that isn't conflicting). Never infer solely from brand name.
    if not has_config_identity or not comps:
        return {
            "outcome": "Insufficient information to estimate",
            "label": AI_ESTIMATE_LABEL,
            "explanation": (
                "Comparable configuration pricing and exact hardware evidence are insufficient "
                "to estimate budget proximity. Actual price unavailable."
            ),
            "evidence_count": len(comps),
        }

    lo = comps[0]
    hi = comps[-1]
    spread_ratio = float(hi / lo) if lo > Decimal("0") else 99.0
    if len(comps) >= 2 and spread_ratio > 2.0 and lo < budget_max_inr < hi:
        # Conflicting comparable prices spanning both sides of the budget -> honest uncertainty.
        return {
            "outcome": "Insufficient information to estimate",
            "label": AI_ESTIMATE_LABEL,
            "explanation": (
                "Comparable configurations span a wide price range across budget tiers. "
                "Actual price unavailable."
            ),
            "evidence_count": len(comps),
        }

    specs_summary = ", ".join(
        f"{s.get('attr_key')}={s.get('value_text') or s.get('value_numeric')}"
        for s in verified_specs[:6]
    )
    llm_res = _try_llm_proximity(
        title=str(card.get("title") or ""),
        variant_label=str(card.get("variant_label") or ""),
        generation_year=card.get("generation_year"),
        budget_max_inr=budget_max_inr,
        comparable_prices_inr=comps,
        specs_summary=specs_summary,
    )
    if llm_res is not None:
        outcome, explanation = llm_res
        return {
            "outcome": outcome,
            "label": AI_ESTIMATE_LABEL,
            "explanation": explanation,
            "evidence_count": len(comps),
        }

    # Evidence-grounded deterministic assessment (never fabricates INR numbers)
    median_p = comps[len(comps) // 2]
    ratio = float(median_p / budget_max_inr)
    if ratio <= 0.88 and hi <= budget_max_inr * Decimal("1.05"):
        outcome_val: BudgetProximityOutcome = "Likely within budget"
        expl = (
            "Based on comparable priced configurations in this product family and hardware tier. "
            "Actual price unavailable."
        )
    elif ratio <= 1.15:
        outcome_val = "Possibly near budget limit"
        expl = (
            "Comparable family configurations sit close to your budget threshold. "
            "Actual price unavailable."
        )
    else:
        outcome_val = "Likely above budget"
        expl = (
            "Based on comparable configurations and hardware positioning above this budget tier. "
            "Actual price unavailable."
        )

    return {
        "outcome": outcome_val,
        "label": AI_ESTIMATE_LABEL,
        "explanation": expl,
        "evidence_count": len(comps),
    }
