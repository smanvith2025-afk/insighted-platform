"""Pure deterministic Decimal four-winner comparison engine (Phase 4C-B).

Invariants:
- Zero floating-point monetary or scoring arithmetic; Decimal + ROUND_HALF_UP only.
- Dynamic weight renormalization strictly over evidenced criteria (NO 0.50 imputation,
  NO fabricated seller reliability, NO silent zero for missing evidence).
- `shipping_unknown=True` offers are strictly excluded from `cheapest` and confirmed
  `within_budget`; never substitute INR 0.00 for unknown shipping.
- `tax_status="excluded"` offers are excluded from confirmed `cheapest` and
  `within_budget` comparisons with explicit notices.
- `refurbished` and `used` offers are strictly segregated from `new` winners.
- `most_reliable` requires both non-empty `reliability_evidence_basis` AND
  `reliability_score >= 0.600`.
- Every winner carries a concise machine-readable explanation including tie-breaking
  outcome and limitations.
"""

from __future__ import annotations

import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict

from app.modules.pricing.normalizer import (
    COMMUNITY_EXPIRY_DAYS,
    DEFAULT_LIVE_TTL_MINUTES,
    compute_cost_breakdown,
    compute_discount,
    compute_effective_price_state,
)
from app.modules.pricing.schemas import (
    ComparisonResponseDTO,
    ComparisonWinnerDTO,
    ComparisonWinnersDTO,
    ItemConditionLiteral,
    OfferDTO,
    OfferFxSnapshotDTO,
    OfferSellerDTO,
    TaxStatusLiteral,
    WinnerCategoryLiteral,
    WinnerExplanationDTO,
)

BASE_WEIGHTS: dict[str, Decimal] = {
    "price_competitiveness": Decimal("0.40"),
    "seller_reliability": Decimal("0.25"),
    "freshness_provenance": Decimal("0.15"),
    "return_policy": Decimal("0.10"),
    "stock_shipping_clarity": Decimal("0.10"),
}

ALL_CRITERIA: tuple[str, ...] = (
    "price_competitiveness",
    "seller_reliability",
    "freshness_provenance",
    "return_policy",
    "stock_shipping_clarity",
)

MOST_RELIABLE_MIN_SCORE = Decimal("0.600")
MIN_BEST_VALUE_EVIDENCE_PCT = 50
SCORE_QUANT = Decimal("0.0001")
INT_QUANT = Decimal("1")
_HUNDRED = Decimal("100")

FRESHNESS_TIER_RANK: dict[str, int] = {
    "live_lt_15m": 4,
    "recent_24h": 3,
    "aging_7d": 2,
    "stale_gt_7d": 1,
    "unavailable": 0,
}


class CachedOfferSnapshot(BaseModel):
    """JSON-serializable immutable offer + seller snapshot for dynamic freshness re-evaluation."""

    model_config = ConfigDict(frozen=True)

    id: uuid.UUID
    variant_id: uuid.UUID
    seller_id: uuid.UUID
    seller_name: str
    seller_type: str
    seller_domain: str | None = None
    reliability_score: Decimal | None = None
    reliability_evidence_basis: str | None = None
    return_policy_days: int | None = None
    current_price: Decimal
    mrp: Decimal | None = None
    shipping_charge: Decimal | None = None
    platform_fee: Decimal = Decimal("0.00")
    other_charges: Decimal = Decimal("0.00")
    native_price: Decimal | None = None
    native_currency: str | None = None
    fx_rate_to_inr: Decimal | None = None
    fx_source: str | None = None
    fx_observed_at: datetime | None = None
    tax_status: str = "unknown"
    item_condition: str = "new"
    availability: str = "unknown"
    stock_quantity: int | None = None
    is_active: bool = True
    anomaly_flagged: bool = False
    seller_url: str
    confirmation_count: int = 0
    last_verified_at: datetime
    expires_at: datetime | None = None
    source_type: str = "official_api"
    provider_live_ttl_minutes: int | None = None


@dataclass(frozen=True)
class ScoredOffer:
    offer: OfferDTO
    best_value_score_q: Decimal
    score_int: int
    evidence_coverage_pct: int
    effective_weights: dict[str, Decimal]
    component_scores: dict[str, Decimal]
    included_criteria: list[str]
    missing_criteria: list[str]


def _ensure_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _to_tax_status(raw: str | None) -> TaxStatusLiteral:
    if raw == "included":
        return "included"
    if raw == "excluded":
        return "excluded"
    return "unknown"


def _to_item_condition(raw: str | None) -> ItemConditionLiteral:
    if raw == "refurbished":
        return "refurbished"
    if raw == "used":
        return "used"
    return "new"


def _has_verified_reliability(seller: OfferSellerDTO) -> bool:
    return bool(
        seller.reliability_score is not None
        and seller.reliability_evidence_basis is not None
        and seller.reliability_evidence_basis.strip() != ""
    )


def _return_policy_subscore(days: int | None) -> Decimal | None:
    if days is None or days < 0:
        return None
    if days >= 30:
        return Decimal("1.00")
    if days >= 10:
        return Decimal("0.85")
    if days >= 7:
        return Decimal("0.60")
    if days >= 1:
        return Decimal("0.40")
    return Decimal("0.20")


def _freshness_subscore(price_state: str, freshness_tier: str) -> Decimal:
    if price_state == "community_verified":
        if freshness_tier == "stale_gt_7d":
            return Decimal("0.20")
        if freshness_tier == "aging_7d":
            return Decimal("0.45")
        return Decimal("0.60")
    if freshness_tier == "live_lt_15m":
        return Decimal("1.00") if price_state == "live" else Decimal("0.80")
    if freshness_tier == "recent_24h":
        return Decimal("0.80")
    if freshness_tier == "aging_7d":
        return Decimal("0.45")
    return Decimal("0.20")


def _provenance_freshness_sort_key(offer: OfferDTO) -> tuple[Decimal, int, int]:
    """Rank freshness by provenance quality so official live > cached > community_verified (CB-05)."""
    score = _freshness_subscore(offer.price_state, offer.freshness_tier)
    tier_rank = FRESHNESS_TIER_RANK.get(offer.freshness_tier, 0)
    official_rank = 0 if offer.price_state == "community_verified" else 1
    return (-score, -tier_rank, -official_rank)


def _stock_shipping_clarity_subscore(availability: str, shipping_unknown: bool) -> Decimal | None:
    if availability == "in_stock":
        return Decimal("0.60") if shipping_unknown else Decimal("1.00")
    if availability == "limited_stock":
        return Decimal("0.30") if shipping_unknown else Decimal("0.50")
    return None


def _build_offer_dto(
    snap: CachedOfferSnapshot,
    *,
    ref_now: datetime,
) -> OfferDTO:
    verified = _ensure_utc(snap.last_verified_at)
    expires = _ensure_utc(snap.expires_at) if snap.expires_at is not None else None
    eff_state, eff_tier = compute_effective_price_state(
        last_verified_at=verified,
        expires_at=expires,
        availability=snap.availability,
        is_active=snap.is_active,
        source_type=snap.source_type,
        live_ttl_minutes=snap.provider_live_ttl_minutes,
        now=ref_now,
    )
    if (
        snap.source_type == "community_verified"
        and (ref_now - verified) > timedelta(days=COMMUNITY_EXPIRY_DAYS)
    ):
        eff_state, eff_tier = "unavailable", "unavailable"

    tax_status = _to_tax_status(snap.tax_status)
    breakdown = compute_cost_breakdown(
        current_price_inr=snap.current_price,
        shipping_charge_inr=snap.shipping_charge,
        platform_fee_inr=snap.platform_fee,
        other_charges_inr=snap.other_charges,
        tax_status=tax_status,
    )
    discount = compute_discount(snap.current_price, snap.mrp)

    fx_dto: OfferFxSnapshotDTO | None = None
    if (
        snap.native_currency
        and snap.native_currency != "INR"
        and snap.fx_rate_to_inr is not None
        and snap.fx_source is not None
        and snap.fx_observed_at is not None
    ):
        fx_dto = OfferFxSnapshotDTO(
            rate=snap.fx_rate_to_inr,
            source_name=snap.fx_source,
            observed_at=_ensure_utc(snap.fx_observed_at),
        )

    return OfferDTO(
        id=snap.id,
        variant_id=snap.variant_id,
        seller=OfferSellerDTO(
            id=snap.seller_id,
            name=snap.seller_name,
            seller_type=snap.seller_type,
            domain=snap.seller_domain,
            reliability_score=snap.reliability_score,
            reliability_evidence_basis=snap.reliability_evidence_basis,
            return_policy_days=snap.return_policy_days,
        ),
        current_price_inr=breakdown.current_price_inr,
        native_price=snap.native_price,
        native_currency=snap.native_currency,
        fx_snapshot=fx_dto,
        mrp_inr=snap.mrp,
        discount_amount_inr=discount.discount_amount_inr,
        discount_pct=discount.discount_pct,
        shipping_charge_inr=breakdown.shipping_charge_inr,
        shipping_unknown=breakdown.shipping_unknown,
        platform_fee_inr=breakdown.platform_fee_inr,
        other_charges_inr=breakdown.other_charges_inr,
        tax_status=tax_status,
        base_known_cost_inr=breakdown.base_known_cost_inr,
        comparable_total_inr=breakdown.comparable_total_inr,
        item_condition=_to_item_condition(snap.item_condition),
        availability=snap.availability,
        stock_quantity=snap.stock_quantity,
        price_state=eff_state,
        freshness_tier=eff_tier,
        anomaly_flagged=snap.anomaly_flagged,
        source_type=snap.source_type,
        seller_url=snap.seller_url,
        confirmation_count=snap.confirmation_count,
        last_verified_at=verified,
        expires_at=expires,
    )


def compute_next_freshness_transition_at(
    snapshots: Sequence[CachedOfferSnapshot],
    now: datetime,
) -> datetime | None:
    """Return earliest future timestamp when any active snapshot changes state, freshness, or expiry."""
    ref_now = _ensure_utc(now)
    earliest: datetime | None = None
    for snap in snapshots:
        if not snap.is_active:
            continue
        verified = _ensure_utc(snap.last_verified_at)
        ttl_min = (
            snap.provider_live_ttl_minutes
            if snap.provider_live_ttl_minutes is not None
            else DEFAULT_LIVE_TTL_MINUTES
        )
        candidates: list[datetime] = [
            verified + timedelta(minutes=15),
            verified + timedelta(hours=24),
            verified + timedelta(days=7),
        ]
        if ttl_min > 0:
            # compute_effective_price_state uses `age <= ttl_min`, so transition fires just past ttl_min.
            candidates.append(verified + timedelta(minutes=ttl_min, microseconds=1))
        if snap.source_type == "community_verified":
            candidates.append(verified + timedelta(days=COMMUNITY_EXPIRY_DAYS, microseconds=1))
        if snap.expires_at is not None:
            candidates.append(_ensure_utc(snap.expires_at))

        for ts in candidates:
            if ts > ref_now and (earliest is None or ts < earliest):
                earliest = ts
    return earliest


def score_offer_best_value(
    offer: OfferDTO,
    *,
    min_cost: Decimal,
    max_cost: Decimal,
    use_comparable_total: bool,
    include_price: bool = True,
) -> ScoredOffer:
    """Score one eligible offer strictly over evidenced criteria with dynamic weight renormalization."""
    cost: Decimal | None = offer.comparable_total_inr if use_comparable_total else offer.base_known_cost_inr

    sub_scores: dict[str, Decimal] = {}
    if include_price and cost is not None:
        if max_cost == min_cost:
            sub_scores["price_competitiveness"] = Decimal("1.0000")
        else:
            sub_scores["price_competitiveness"] = (max_cost - cost) / (max_cost - min_cost)

    if _has_verified_reliability(offer.seller) and offer.seller.reliability_score is not None:
        sub_scores["seller_reliability"] = offer.seller.reliability_score

    sub_scores["freshness_provenance"] = _freshness_subscore(offer.price_state, offer.freshness_tier)

    ret_score = _return_policy_subscore(offer.seller.return_policy_days)
    if ret_score is not None:
        sub_scores["return_policy"] = ret_score

    clarity_score = _stock_shipping_clarity_subscore(offer.availability, offer.shipping_unknown)
    if clarity_score is not None:
        sub_scores["stock_shipping_clarity"] = clarity_score

    included_criteria = [k for k in ALL_CRITERIA if k in sub_scores]
    missing_criteria = [k for k in ALL_CRITERIA if k not in sub_scores]

    total_evidenced_weight = sum((BASE_WEIGHTS[k] for k in included_criteria), Decimal("0"))
    if total_evidenced_weight <= Decimal("0"):
        return ScoredOffer(
            offer=offer,
            best_value_score_q=Decimal("0.0000"),
            score_int=0,
            evidence_coverage_pct=0,
            effective_weights={},
            component_scores={},
            included_criteria=[],
            missing_criteria=list(ALL_CRITERIA),
        )

    effective_weights: dict[str, Decimal] = {}
    component_scores: dict[str, Decimal] = {}
    raw_score = Decimal("0")
    for k in included_criteria:
        eff_w = BASE_WEIGHTS[k] / total_evidenced_weight
        raw_score += eff_w * sub_scores[k]
        effective_weights[k] = eff_w.quantize(SCORE_QUANT, rounding=ROUND_HALF_UP)
        component_scores[k] = sub_scores[k].quantize(SCORE_QUANT, rounding=ROUND_HALF_UP)

    best_value_score_q = raw_score.quantize(SCORE_QUANT, rounding=ROUND_HALF_UP)
    score_int = int((raw_score * _HUNDRED).quantize(INT_QUANT, rounding=ROUND_HALF_UP))
    coverage_pct = int((total_evidenced_weight * _HUNDRED).quantize(INT_QUANT, rounding=ROUND_HALF_UP))

    return ScoredOffer(
        offer=offer,
        best_value_score_q=best_value_score_q,
        score_int=score_int,
        evidence_coverage_pct=coverage_pct,
        effective_weights=effective_weights,
        component_scores=component_scores,
        included_criteria=included_criteria,
        missing_criteria=missing_criteria,
    )


def _offer_display_sort_key(offer: OfferDTO) -> tuple[bool, Decimal, Decimal, str]:
    cost = offer.comparable_total_inr if offer.comparable_total_inr is not None else offer.base_known_cost_inr
    return (offer.shipping_unknown, cost, offer.base_known_cost_inr, str(offer.id))


def _pick_winner_with_tie_info[T](
    candidates: Sequence[T],
    key_specs: Sequence[tuple[str, Callable[[T], Any]]],
) -> tuple[T, bool, str | None]:
    def _full_key(item: T) -> tuple[Any, ...]:
        return tuple(fn(item) for _, fn in key_specs)

    ordered = sorted(candidates, key=_full_key)
    winner = ordered[0]
    if len(ordered) < 2:
        return winner, False, None

    runner_up = ordered[1]
    if key_specs[0][1](winner) != key_specs[0][1](runner_up):
        return winner, False, None

    for name, fn in key_specs[1:]:
        if fn(winner) != fn(runner_up):
            return winner, True, name
    return winner, True, key_specs[-1][0]


def _collect_evidence_used(offer: OfferDTO, included_criteria: Sequence[str]) -> list[str]:
    evidence: list[str] = [f"source_type:{offer.source_type}", f"freshness:{offer.freshness_tier}"]
    if offer.comparable_total_inr is not None and not offer.shipping_unknown:
        evidence.append("confirmed_shipping_inr")
    if "seller_reliability" in included_criteria and offer.seller.reliability_evidence_basis:
        evidence.append(f"reliability_basis:{offer.seller.reliability_evidence_basis}")
    if "return_policy" in included_criteria and offer.seller.return_policy_days is not None:
        evidence.append(f"return_policy_days:{offer.seller.return_policy_days}")
    if offer.tax_status == "included":
        evidence.append("tax_included")
    if offer.fx_snapshot is not None:
        evidence.append(f"fx_snapshot:{offer.fx_snapshot.source_name}")
    return evidence


def _collect_limitations(
    offer: OfferDTO,
    missing_criteria: Sequence[str],
    *,
    allow_unconfirmed_flag: bool = False,
) -> list[str]:
    limits: list[str] = []
    if offer.shipping_unknown:
        limits.append("shipping_unknown")
    if allow_unconfirmed_flag:
        limits.append("unconfirmed_shipping_allowed_by_query")
    if offer.tax_status == "unknown":
        limits.append("tax_status_unknown")
    elif offer.tax_status == "excluded":
        limits.append("tax_excluded_checkout_higher")
    if offer.availability == "limited_stock":
        limits.append("limited_stock")
    if offer.price_state == "community_verified":
        limits.append("community_verified_source")
    elif offer.price_state == "cached":
        limits.append("cached_price_not_live")
    if offer.freshness_tier == "stale_gt_7d":
        limits.append("stale_gt_7d")
    if "seller_reliability" in missing_criteria:
        limits.append("missing_seller_reliability_evidence")
    if "return_policy" in missing_criteria:
        limits.append("missing_return_policy_evidence")
    if offer.fx_snapshot is not None:
        limits.append("fx_converted_settlement_may_differ")
    return limits


def _build_winner_dto(
    category: WinnerCategoryLiteral,
    scored: ScoredOffer,
    *,
    tie_broken: bool,
    tie_break_criterion: str | None,
    summary: str,
    budget_cap_inr: Decimal | None = None,
    budget_headroom_inr: Decimal | None = None,
    allow_unconfirmed_flag: bool = False,
) -> ComparisonWinnerDTO:
    offer = scored.offer
    limitations = _collect_limitations(
        offer,
        scored.missing_criteria,
        allow_unconfirmed_flag=allow_unconfirmed_flag,
    )
    explanation = WinnerExplanationDTO(
        winner_category=category,
        offer_id=offer.id,
        seller_id=offer.seller.id,
        seller_name=offer.seller.name,
        comparable_total_inr=offer.comparable_total_inr,
        base_known_cost_inr=offer.base_known_cost_inr,
        tax_status=offer.tax_status,
        shipping_unknown=offer.shipping_unknown,
        evidence_used=_collect_evidence_used(offer, scored.included_criteria),
        included_criteria=list(scored.included_criteria),
        missing_criteria=list(scored.missing_criteria),
        evidence_coverage_pct=scored.evidence_coverage_pct,
        effective_weights=dict(scored.effective_weights),
        component_scores=dict(scored.component_scores),
        best_value_score=scored.best_value_score_q,
        score_int=scored.score_int,
        reliability_score=offer.seller.reliability_score,
        reliability_evidence_basis=offer.seller.reliability_evidence_basis,
        budget_cap_inr=budget_cap_inr,
        budget_headroom_inr=budget_headroom_inr,
        tie_broken=tie_broken,
        tie_break_criterion=tie_break_criterion,
        limitations=limitations,
        summary=summary,
    )
    return ComparisonWinnerDTO(
        offer=offer,
        best_value_score=scored.best_value_score_q,
        score_int=scored.score_int,
        evidence_coverage_pct=scored.evidence_coverage_pct,
        effective_weights=dict(scored.effective_weights),
        component_scores=dict(scored.component_scores),
        included_criteria=list(scored.included_criteria),
        missing_criteria=list(scored.missing_criteria),
        ineligible_reason=None,
        explanation=explanation,
    )


def evaluate_variant_comparison(
    variant_id: uuid.UUID,
    snapshots: Sequence[CachedOfferSnapshot],
    *,
    budget_cap_inr: Decimal | None = None,
    include_stale: bool = False,
    allow_unconfirmed_shipping: bool = False,
    now: datetime | None = None,
) -> ComparisonResponseDTO:
    """Compute all four deterministic comparison winners and honest segregation buckets."""
    ref_now = _ensure_utc(now) if now is not None else datetime.now(UTC)

    eligible_new: list[OfferDTO] = []
    refurbished_and_used: list[OfferDTO] = []
    stale_offers: list[OfferDTO] = []
    excluded_anomaly_offers: list[OfferDTO] = []
    notices: list[str] = []
    ineligible_reasons: dict[str, str] = {}

    dropped_unavailable = 0
    has_tax_excluded = False

    for snap in snapshots:
        dto = _build_offer_dto(snap, ref_now=ref_now)
        if (
            not snap.is_active
            or dto.price_state == "unavailable"
            or dto.availability not in ("in_stock", "limited_stock")
        ):
            dropped_unavailable += 1
            continue
        # CB-07: Classify anomaly-flagged and stale offers BEFORE condition buckets so
        # refurbished_and_used[] never silently presents anomalous or stale offers as ordinary alternatives.
        if dto.anomaly_flagged:
            excluded_anomaly_offers.append(dto)
            continue
        if dto.freshness_tier == "stale_gt_7d" and not include_stale:
            stale_offers.append(dto)
            continue
        if dto.item_condition in ("refurbished", "used"):
            refurbished_and_used.append(dto)
            continue
        if dto.tax_status == "excluded":
            has_tax_excluded = True
        eligible_new.append(dto)

    eligible_new.sort(key=_offer_display_sort_key)
    refurbished_and_used.sort(key=_offer_display_sort_key)
    stale_offers.sort(key=_offer_display_sort_key)
    excluded_anomaly_offers.sort(key=_offer_display_sort_key)

    if excluded_anomaly_offers:
        notices.append(
            f"{len(excluded_anomaly_offers)} offer(s) excluded from winners due to unresolved "
            "price-jump anomaly (see excluded_anomaly_offers)."
        )
    if stale_offers:
        notices.append(
            f"{len(stale_offers)} stale offer(s) (>7d) segregated from winners; "
            "pass include_stale=true to include them."
        )
    if refurbished_and_used:
        notices.append(
            f"{len(refurbished_and_used)} refurbished/used offer(s) strictly segregated from new winners."
        )
    if has_tax_excluded:
        notices.append(
            "One or more new offers exclude tax and are omitted from price-based winners "
            "(cheapest, best_value, within_budget) and price-competitiveness scoring."
        )
    if dropped_unavailable > 0:
        notices.append(f"{dropped_unavailable} inactive, expired, or unavailable offer(s) excluded.")

    if not eligible_new:
        ineligible_reasons = {
            "cheapest": "no_eligible_new_offers",
            "best_value": "no_eligible_new_offers",
            "most_reliable": "no_eligible_new_offers",
            "within_budget": "budget_not_provided" if budget_cap_inr is None else "no_eligible_new_offers",
        }
        notices.append("No eligible new offers available for comparison.")
        return ComparisonResponseDTO(
            variant_id=variant_id,
            winners=ComparisonWinnersDTO(),
            lowest_base_price_unconfirmed_shipping=None,
            ineligible_reasons=ineligible_reasons,
            active_new_offers=[],
            refurbished_and_used=refurbished_and_used,
            stale_offers=stale_offers,
            excluded_anomaly_offers=excluded_anomaly_offers,
            weights_used=dict(BASE_WEIGHTS),
            notices=notices,
        )

    # CB-02: Compute price competitiveness strictly over tax-compatible new offers so pre-tax
    # (tax_status="excluded") offers never distort min-max scoring or beat tax-inclusive prices.
    tax_compatible_new = [o for o in eligible_new if o.tax_status != "excluded"]
    tax_excluded_new = [o for o in eligible_new if o.tax_status == "excluded"]

    all_confirmed_shipping = bool(tax_compatible_new) and all(
        not o.shipping_unknown and o.comparable_total_inr is not None for o in tax_compatible_new
    )
    if tax_compatible_new and not all_confirmed_shipping:
        notices.append(
            "Some tax-compatible eligible offers have unknown shipping; price_competitiveness uses "
            "base_known_cost_inr, and unconfirmed-shipping offers are excluded from cheapest and "
            "confirmed within_budget winners."
        )

    tax_comp_costs = [
        (
            o.comparable_total_inr
            if all_confirmed_shipping and o.comparable_total_inr is not None
            else o.base_known_cost_inr
        )
        for o in tax_compatible_new
    ]
    min_cost = min(tax_comp_costs) if tax_comp_costs else Decimal("0.00")
    max_cost = max(tax_comp_costs) if tax_comp_costs else Decimal("0.00")

    tax_compatible_scored = [
        score_offer_best_value(
            o,
            min_cost=min_cost,
            max_cost=max_cost,
            use_comparable_total=all_confirmed_shipping,
            include_price=True,
        )
        for o in tax_compatible_new
    ]
    # Pre-tax offers remain visible in active_new_offers and eligible for reliability-only evaluation
    # without price_competitiveness comparison against tax-inclusive/unknown offers.
    tax_excluded_scored = [
        score_offer_best_value(
            o,
            min_cost=Decimal("0.00"),
            max_cost=Decimal("0.00"),
            use_comparable_total=False,
            include_price=False,
        )
        for o in tax_excluded_new
    ]
    all_scored_offers = [*tax_compatible_scored, *tax_excluded_scored]

    # Lowest base price among tax-compatible unconfirmed-shipping offers.
    unconfirmed_shipping_offers = [o for o in tax_compatible_new if o.shipping_unknown]
    lowest_unconfirmed: OfferDTO | None = None
    if unconfirmed_shipping_offers:
        unconf_key_specs: list[tuple[str, Callable[[OfferDTO], Any]]] = [
            ("base_known_cost_inr", lambda o: o.base_known_cost_inr),
            ("freshness_provenance", _provenance_freshness_sort_key),
            (
                "seller_reliability",
                lambda o: (
                    -o.seller.reliability_score
                    if _has_verified_reliability(o.seller) and o.seller.reliability_score is not None
                    else Decimal("1")
                ),
            ),
            ("last_verified_at", lambda o: -o.last_verified_at.timestamp()),
            ("offer_id", lambda o: str(o.id)),
        ]
        lowest_unconf_pick, _, _ = _pick_winner_with_tie_info(unconfirmed_shipping_offers, unconf_key_specs)
        lowest_unconfirmed = lowest_unconf_pick

    # 1. Winner: cheapest (confirmed shipping + tax compatible only)
    all_confirmed_any_tax = [
        o for o in eligible_new if not o.shipping_unknown and o.comparable_total_inr is not None
    ]
    cheapest_pool = [
        s
        for s in tax_compatible_scored
        if not s.offer.shipping_unknown and s.offer.comparable_total_inr is not None
    ]
    cheapest_winner: ComparisonWinnerDTO | None = None
    if cheapest_pool:
        ch, ch_tied, ch_by = _pick_winner_with_tie_info(
            cheapest_pool,
            [
                ("comparable_total_inr", lambda s: s.offer.comparable_total_inr),
                ("tax_status", lambda s: s.offer.tax_status != "included"),
                ("freshness_provenance", lambda s: _provenance_freshness_sort_key(s.offer)),
                (
                    "seller_reliability",
                    lambda s: (
                        -s.offer.seller.reliability_score
                        if _has_verified_reliability(s.offer.seller)
                        and s.offer.seller.reliability_score is not None
                        else Decimal("1")
                    ),
                ),
                ("last_verified_at", lambda s: -s.offer.last_verified_at.timestamp()),
                ("offer_id", lambda s: str(s.offer.id)),
            ],
        )
        ch_summary = f"Lowest confirmed delivered total at INR {ch.offer.comparable_total_inr}."
        if ch_tied and ch_by:
            ch_summary += f" Tie broken by {ch_by}."
        cheapest_winner = _build_winner_dto(
            "cheapest",
            ch,
            tie_broken=ch_tied,
            tie_break_criterion=ch_by,
            summary=ch_summary,
        )
    elif not all_confirmed_any_tax:
        ineligible_reasons["cheapest"] = "no_confirmed_shipping_offers"
    else:
        ineligible_reasons["cheapest"] = "no_tax_compatible_confirmed_offers"

    # Shared best_value key hierarchy (CB-05 provenance-aware freshness tie-break)
    bv_key_specs: list[tuple[str, Callable[[ScoredOffer], Any]]] = [
        ("best_value_score", lambda s: -s.best_value_score_q),
        ("evidence_coverage_pct", lambda s: -s.evidence_coverage_pct),
        (
            "comparable_total_inr",
            lambda s: (
                s.offer.comparable_total_inr is None,
                s.offer.comparable_total_inr
                if s.offer.comparable_total_inr is not None
                else s.offer.base_known_cost_inr,
            ),
        ),
        ("freshness_provenance", lambda s: _provenance_freshness_sort_key(s.offer)),
        ("last_verified_at", lambda s: -s.offer.last_verified_at.timestamp()),
        ("offer_id", lambda s: str(s.offer.id)),
    ]

    # 2. Winner: best_value (tax-compatible pool only; dynamic weight renormalization)
    bv_pool = [s for s in tax_compatible_scored if s.evidence_coverage_pct >= MIN_BEST_VALUE_EVIDENCE_PCT]
    best_value_winner: ComparisonWinnerDTO | None = None
    if not tax_compatible_new:
        ineligible_reasons["best_value"] = "no_tax_compatible_offers"
    elif bv_pool:
        bv, bv_tied, bv_by = _pick_winner_with_tie_info(bv_pool, bv_key_specs)
        bv_summary = (
            f"Highest renormalized value score ({bv.score_int}/100, exact {bv.best_value_score_q}) "
            f"across {bv.evidence_coverage_pct}% evidenced criteria."
        )
        if bv.missing_criteria:
            bv_summary += f" Excluded missing criteria: {', '.join(bv.missing_criteria)}."
        if bv_tied and bv_by:
            bv_summary += f" Tie broken by {bv_by}."
        best_value_winner = _build_winner_dto(
            "best_value",
            bv,
            tie_broken=bv_tied,
            tie_break_criterion=bv_by,
            summary=bv_summary,
        )
    else:
        ineligible_reasons["best_value"] = "insufficient_evidence_coverage"

    # 3. Winner: most_reliable (requires documented basis + score >= 0.600)
    reliable_pool = [
        s
        for s in all_scored_offers
        if _has_verified_reliability(s.offer.seller)
        and s.offer.seller.reliability_score is not None
        and s.offer.seller.reliability_score >= MOST_RELIABLE_MIN_SCORE
    ]
    most_reliable_winner: ComparisonWinnerDTO | None = None
    if reliable_pool:
        mr, mr_tied, mr_by = _pick_winner_with_tie_info(
            reliable_pool,
            [
                (
                    "seller_reliability",
                    lambda s: (
                        -s.offer.seller.reliability_score
                        if s.offer.seller.reliability_score is not None
                        else Decimal("1")
                    ),
                ),
                (
                    "comparable_total_inr",
                    lambda s: (
                        s.offer.comparable_total_inr is None,
                        s.offer.comparable_total_inr
                        if s.offer.comparable_total_inr is not None
                        else s.offer.base_known_cost_inr,
                    ),
                ),
                (
                    "return_policy_days",
                    lambda s: -(
                        s.offer.seller.return_policy_days
                        if s.offer.seller.return_policy_days is not None
                        else -1
                    ),
                ),
                ("freshness_provenance", lambda s: _provenance_freshness_sort_key(s.offer)),
                ("last_verified_at", lambda s: -s.offer.last_verified_at.timestamp()),
                ("offer_id", lambda s: str(s.offer.id)),
            ],
        )
        mr_summary = (
            f"Highest verified seller reliability ({mr.offer.seller.reliability_score}) "
            f"backed by '{mr.offer.seller.reliability_evidence_basis}' (>= {MOST_RELIABLE_MIN_SCORE})."
        )
        if mr_tied and mr_by:
            mr_summary += f" Tie broken by {mr_by}."
        most_reliable_winner = _build_winner_dto(
            "most_reliable",
            mr,
            tie_broken=mr_tied,
            tie_break_criterion=mr_by,
            summary=mr_summary,
        )
    else:
        ineligible_reasons["most_reliable"] = "insufficient_reliability_evidence"

    # 4. Winner: within_budget (tax-compatible; confirmed delivered total <= budget_cap_inr unless opted in)
    within_budget_winner: ComparisonWinnerDTO | None = None
    if budget_cap_inr is None:
        ineligible_reasons["within_budget"] = "budget_not_provided"
    elif not tax_compatible_new:
        ineligible_reasons["within_budget"] = "no_tax_compatible_offers"
    else:
        if allow_unconfirmed_shipping:
            wb_pool = [
                s
                for s in bv_pool
                if (
                    s.offer.comparable_total_inr
                    if s.offer.comparable_total_inr is not None
                    else s.offer.base_known_cost_inr
                )
                <= budget_cap_inr
            ]
        else:
            wb_pool = [
                s
                for s in bv_pool
                if not s.offer.shipping_unknown
                and s.offer.comparable_total_inr is not None
                and s.offer.comparable_total_inr <= budget_cap_inr
            ]

        if wb_pool:
            wb, wb_tied, wb_by = _pick_winner_with_tie_info(wb_pool, bv_key_specs)
            effective_cost = (
                wb.offer.comparable_total_inr
                if wb.offer.comparable_total_inr is not None
                else wb.offer.base_known_cost_inr
            )
            headroom = (budget_cap_inr - effective_cost).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
            unconfirmed_used = wb.offer.shipping_unknown
            if unconfirmed_used:
                wb_summary = (
                    f"Best value within INR {budget_cap_inr} based on unconfirmed base cost "
                    f"INR {effective_cost} (shipping unknown; final delivered total may exceed budget)."
                )
                notices.append(
                    "within_budget winner has unknown shipping because allow_unconfirmed_shipping=true."
                )
            else:
                wb_summary = (
                    f"Best value within INR {budget_cap_inr} confirmed delivered budget "
                    f"(total INR {effective_cost}, headroom INR {headroom})."
                )
            if wb_tied and wb_by:
                wb_summary += f" Tie broken by {wb_by}."
            within_budget_winner = _build_winner_dto(
                "within_budget",
                wb,
                tie_broken=wb_tied,
                tie_break_criterion=wb_by,
                summary=wb_summary,
                budget_cap_inr=budget_cap_inr,
                budget_headroom_inr=headroom,
                allow_unconfirmed_flag=unconfirmed_used,
            )
        else:
            ineligible_reasons["within_budget"] = "no_offer_within_budget"

    return ComparisonResponseDTO(
        variant_id=variant_id,
        winners=ComparisonWinnersDTO(
            cheapest=cheapest_winner,
            best_value=best_value_winner,
            most_reliable=most_reliable_winner,
            within_budget=within_budget_winner,
        ),
        lowest_base_price_unconfirmed_shipping=lowest_unconfirmed,
        ineligible_reasons=ineligible_reasons,
        active_new_offers=eligible_new,
        refurbished_and_used=refurbished_and_used,
        stale_offers=stale_offers,
        excluded_anomaly_offers=excluded_anomaly_offers,
        weights_used=dict(BASE_WEIGHTS),
        notices=notices,
    )
