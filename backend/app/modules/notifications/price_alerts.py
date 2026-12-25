"""Pure deterministic price-alert eligibility, evaluation, and deduplication engine (Phase 4C-E).

Strict Data-Integrity Invariants:
- Never fires from community_verified, aging_7d, stale_gt_7d, unavailable, out_of_stock,
  discontinued, anomaly_flagged, wrong-condition, tax_status='excluded', or stale-FX (>72h) offers.
- Enforces compatible price bases: `drop_pct_threshold` compares strictly confirmed delivered
  totals (`shipping_unknown=False`, `tax_status!='excluded'`).
- `target_price_inr` prefers confirmed delivered offers and falls back to `base_known_cost_inr`
  with an explicit `"Excludes unconfirmed shipping charges"` warning in notification body & payload.
- Deduplicates using both `cooldown_hours` and price/offer novelty (`last_triggered_price_inr`,
  `last_triggered_offer_id`).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, Overflow, localcontext
from typing import Any

from app.modules.discovery.identity import sanitize_text
from app.modules.notifications.models import PriceAlert
from app.modules.pricing.fx import FX_MAX_FUTURE_SKEW, FX_MAX_STALE_HOURS, ensure_finite_decimal
from app.modules.pricing.models import Offer, ProviderConfig, Seller
from app.modules.pricing.normalizer import (
    TaxStatus,
    compute_cost_breakdown,
    compute_effective_price_state,
)
from app.modules.specifications.models import SourceProvenance

MAX_ACTIVE_ALERTS_PER_USER = 25
MAX_TOTAL_ALERTS_PER_USER = 100
MIN_DROP_PCT = Decimal("1.00")
MAX_DROP_PCT = Decimal("90.00")
_QUANT_2DP = Decimal("0.01")
_HUNDRED = Decimal("100")

_FRESHNESS_RANK: dict[str, int] = {
    "live_lt_15m": 4,
    "recent_24h": 3,
    "aging_7d": 2,
    "stale_gt_7d": 1,
    "unavailable": 0,
}

AlertOfferJoinRow = tuple[Offer, Seller, SourceProvenance, ProviderConfig | None]


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _to_tax_status(raw: str | None) -> TaxStatus:
    if raw == "included":
        return "included"
    if raw == "excluded":
        return "excluded"
    return "unknown"


def validate_drop_pct_threshold(raw: Decimal) -> Decimal:
    """Validate raw drop percentage in [1.00, 90.00] before ROUND_HALF_UP quantization."""
    checked = ensure_finite_decimal(raw, "drop_pct_threshold", allow_zero=False, max_value=None)
    if checked < MIN_DROP_PCT or checked > MAX_DROP_PCT:
        raise ValueError(
            f"drop_pct_threshold must be between {MIN_DROP_PCT} and {MAX_DROP_PCT}."
        )
    try:
        return checked.quantize(_QUANT_2DP, rounding=ROUND_HALF_UP)
    except (InvalidOperation, Overflow) as exc:
        raise ValueError(f"Invalid drop_pct_threshold: {exc}") from exc


@dataclass(frozen=True)
class AlertCandidateOffer:
    offer_id: uuid.UUID
    variant_id: uuid.UUID
    seller_name: str
    eval_price_inr: Decimal
    comparable_total_inr: Decimal | None
    base_known_cost_inr: Decimal
    shipping_unknown: bool
    tax_status: TaxStatus
    price_state: str
    freshness_tier: str
    source_type: str
    last_verified_at: datetime


@dataclass(frozen=True)
class AlertTriggerDecision:
    candidate: AlertCandidateOffer
    trigger_reason: str
    drop_pct_achieved: Decimal | None
    title: str
    body: str
    payload: dict[str, Any]


def is_fx_fresh_for_offer(offer: Offer, ref_now: datetime) -> bool:
    """Validate INR currency and finite, positive, unexpired, non-future FX provenance (<=72h)."""
    if str(offer.currency).strip().upper() != "INR":
        return False
    native_curr = offer.native_currency.strip().upper() if offer.native_currency else None
    if not native_curr or native_curr == "INR":
        return True
    rate = offer.fx_rate_to_inr
    if not isinstance(rate, Decimal) or not rate.is_finite() or rate <= Decimal("0"):
        return False
    if offer.fx_observed_at is None:
        return False
    fx_obs = _ensure_utc(offer.fx_observed_at)
    if fx_obs > ref_now + FX_MAX_FUTURE_SKEW:
        return False
    return (ref_now - fx_obs) <= timedelta(hours=FX_MAX_STALE_HOURS)


def select_alert_eligible_offer(
    rows: list[AlertOfferJoinRow],
    *,
    item_condition: str,
    ref_now: datetime,
    confirmed_only: bool = False,
) -> AlertCandidateOffer | None:
    """Return the best strictly eligible offer for alert evaluation or baseline snapshotting."""
    candidates: list[AlertCandidateOffer] = []
    for offer, seller, prov, pcfg in rows:
        if not offer.is_active:
            continue
        if offer.item_condition != item_condition:
            continue
        if offer.availability not in ("in_stock", "limited_stock"):
            continue
        if offer.anomaly_flagged:
            continue
        if prov.source_type == "community_verified":
            continue
        if not is_fx_fresh_for_offer(offer, ref_now):
            continue

        live_ttl = pcfg.live_ttl_minutes if pcfg is not None else None
        eff_state, eff_tier = compute_effective_price_state(
            last_verified_at=offer.last_verified_at,
            expires_at=offer.expires_at,
            availability=offer.availability,
            is_active=offer.is_active,
            source_type=prov.source_type,
            live_ttl_minutes=live_ttl,
            now=ref_now,
        )
        if not (eff_state == "live" or (eff_state == "cached" and eff_tier == "recent_24h")):
            continue

        tax_status = _to_tax_status(offer.tax_status)
        if tax_status == "excluded":
            continue

        breakdown = compute_cost_breakdown(
            current_price_inr=offer.current_price,
            shipping_charge_inr=offer.shipping_charge,
            platform_fee_inr=offer.platform_fee,
            other_charges_inr=offer.other_charges,
            tax_status=tax_status,
        )
        if confirmed_only and (breakdown.shipping_unknown or breakdown.comparable_total_inr is None):
            continue

        eval_price = (
            breakdown.comparable_total_inr
            if (not breakdown.shipping_unknown and breakdown.comparable_total_inr is not None)
            else breakdown.base_known_cost_inr
        )
        verified_dt = _ensure_utc(offer.last_verified_at)
        candidates.append(
            AlertCandidateOffer(
                offer_id=offer.id,
                variant_id=offer.variant_id,
                seller_name=seller.name,
                eval_price_inr=eval_price,
                comparable_total_inr=breakdown.comparable_total_inr,
                base_known_cost_inr=breakdown.base_known_cost_inr,
                shipping_unknown=breakdown.shipping_unknown,
                tax_status=tax_status,
                price_state=eff_state,
                freshness_tier=eff_tier,
                source_type=prov.source_type,
                last_verified_at=verified_dt,
            )
        )

    if not candidates:
        return None
    return min(
        candidates,
        key=lambda c: (
            c.shipping_unknown,
            c.eval_price_inr,
            -_FRESHNESS_RANK.get(c.freshness_tier, 0),
            -c.last_verified_at.timestamp(),
            str(c.offer_id),
        ),
    )


def evaluate_alert_against_offers(
    alert: PriceAlert,
    offers: list[AlertOfferJoinRow],
    *,
    product_title: str,
    variant_label: str,
    ref_now: datetime,
) -> AlertTriggerDecision | None:
    """Evaluate a single active alert against candidate offers honoring cooldown & novelty dedup."""
    if not alert.is_active:
        return None

    # 1. Cooldown check
    if alert.last_triggered_at is not None:
        last_trig = _ensure_utc(alert.last_triggered_at)
        if (ref_now - last_trig) < timedelta(hours=int(alert.cooldown_hours)):
            return None

    # 2. Evaluate target_price_inr (prefers confirmed; allows shipping_unknown with explicit warning)
    target_cand: AlertCandidateOffer | None = None
    if alert.target_price_inr is not None:
        cand = select_alert_eligible_offer(
            offers,
            item_condition=alert.item_condition,
            ref_now=ref_now,
            confirmed_only=False,
        )
        if cand is not None and cand.eval_price_inr <= alert.target_price_inr:
            target_cand = cand

    # 3. Evaluate drop_pct_threshold (STRICTLY confirmed delivered totals for compatible comparison)
    drop_cand: AlertCandidateOffer | None = None
    drop_pct_achieved: Decimal | None = None
    if (
        alert.drop_pct_threshold is not None
        and alert.baseline_price_inr is not None
        and alert.baseline_price_inr > Decimal("0")
    ):
        cand_conf = select_alert_eligible_offer(
            offers,
            item_condition=alert.item_condition,
            ref_now=ref_now,
            confirmed_only=True,
        )
        if cand_conf is not None and cand_conf.eval_price_inr < alert.baseline_price_inr:
            with localcontext() as ctx:
                ctx.prec = 28
                pct = (
                    (alert.baseline_price_inr - cand_conf.eval_price_inr) * _HUNDRED
                ) / alert.baseline_price_inr
            if pct >= alert.drop_pct_threshold:
                drop_cand = cand_conf
                drop_pct_achieved = pct.quantize(_QUANT_2DP, rounding=ROUND_HALF_UP)

    if target_cand is None and drop_cand is None:
        return None

    if target_cand is not None and drop_cand is not None:
        chosen = drop_cand if (target_cand.shipping_unknown and not drop_cand.shipping_unknown) else target_cand
        reason = "target_and_drop"
    elif drop_cand is not None:
        chosen = drop_cand
        reason = "drop_pct"
    else:
        assert target_cand is not None
        chosen = target_cand
        reason = "target_price"

    # 4. Strict price-improvement novelty check (CE-02): once triggered, any subsequent trigger
    #    must be strictly cheaper than `last_triggered_price_inr` regardless of seller/offer_id.
    if (
        alert.last_triggered_price_inr is not None
        and chosen.eval_price_inr >= alert.last_triggered_price_inr
    ):
        return None

    safe_prod = sanitize_text(product_title, max_len=100) or "Tracked product"
    safe_var = sanitize_text(variant_label, max_len=60) or "variant"
    safe_seller = sanitize_text(chosen.seller_name, max_len=80) or "Verified seller"

    title = f"Price alert: {safe_prod} ({safe_var}) at INR {chosen.eval_price_inr}"[:220]
    parts = [
        f"Eligible {alert.item_condition} offer from {safe_seller} reached INR {chosen.eval_price_inr}."
    ]
    if reason in ("drop_pct", "target_and_drop") and drop_pct_achieved is not None:
        parts.append(f"That is a {drop_pct_achieved}% drop from your baseline (INR {alert.baseline_price_inr}).")
    if reason in ("target_price", "target_and_drop") and alert.target_price_inr is not None:
        parts.append(f"Meets your target of INR {alert.target_price_inr}.")
    if chosen.shipping_unknown:
        parts.append(
            "Excludes unconfirmed shipping charges — actual delivered cost may be higher."
        )
    body = " ".join(parts)

    payload: dict[str, Any] = {
        "alert_id": str(alert.id),
        "variant_id": str(alert.variant_id),
        "offer_id": str(chosen.offer_id),
        "seller_name": safe_seller,
        "item_condition": alert.item_condition,
        "triggered_price_inr": str(chosen.eval_price_inr),
        "shipping_unknown": chosen.shipping_unknown,
        "price_basis": "base_excluding_shipping" if chosen.shipping_unknown else "confirmed_delivered",
        "tax_status": chosen.tax_status,
        "price_state": chosen.price_state,
        "freshness_tier": chosen.freshness_tier,
        "trigger_reason": reason,
    }
    if drop_pct_achieved is not None:
        payload["drop_pct_achieved"] = str(drop_pct_achieved)

    return AlertTriggerDecision(
        candidate=chosen,
        trigger_reason=reason,
        drop_pct_achieved=drop_pct_achieved,
        title=title,
        body=body,
        payload=payload,
    )
