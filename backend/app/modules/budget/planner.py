"""Pure deterministic 4-bucket Semester Budget Shopping Planner (Phase 4C-D, Feature #17).

Strict Integrity Invariants:
- Never invents prices or treats missing/unlinked items as ₹0.00.
- Partitions every checklist item into strictly one of four buckets:
  1. `items_owned_excluded` (status in `owned`, `purchased`, `rented`, `skipped`)
  2. `items_unlinked_to_catalog` (`academic_resources.product_id IS NULL`)
  3. `items_unpriced` (linked product inactive/deleted or zero eligible active `new` offers)
  4. `items_priced` (best deterministic eligible active `new` offer)
- Keeps shipping-unknown and tax-excluded base prices strictly segregated from
  `total_confirmed_tac_inr`.
- Prefers official verified offers over `community_verified` offers when both exist.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from app.modules.academic.models import AcademicResource, StudentChecklistItem
from app.modules.budget.repository import OfferJoinRow
from app.modules.budget.schemas import PlannerItemDTO, ShoppingPlanResponseDTO
from app.modules.pricing.normalizer import (
    TaxStatus,
    compute_cost_breakdown,
    compute_effective_price_state,
)

OWNED_EXCLUDED_STATUSES: frozenset[str] = frozenset({"owned", "purchased", "rented", "skipped"})
_QUANT_2DP = Decimal("0.01")
_ZERO = Decimal("0.00")

_FRESHNESS_RANK: dict[str, int] = {
    "live_lt_15m": 4,
    "recent_24h": 3,
    "aging_7d": 2,
    "stale_gt_7d": 1,
    "unavailable": 0,
}


def _to_tax_status(raw: str | None) -> TaxStatus:
    if raw == "included":
        return "included"
    if raw == "excluded":
        return "excluded"
    return "unknown"


@dataclass(frozen=True)
class _CandidateOffer:
    offer_id: uuid.UUID
    variant_id: uuid.UUID
    seller_name: str
    comparable_total_inr: Decimal | None
    base_known_cost_inr: Decimal
    shipping_unknown: bool
    tax_status: TaxStatus
    price_state: str
    freshness_tier: str
    is_community: bool
    last_verified_at: datetime

    @property
    def is_confirmed_delivered(self) -> bool:
        return not self.shipping_unknown and self.tax_status != "excluded"

    @property
    def tier(self) -> int:
        # Tier 0: confirmed shipping + tax-compatible
        # Tier 1: unconfirmed shipping + tax-compatible
        # Tier 2: tax-excluded (cannot be mixed into confirmed delivered totals)
        if self.is_confirmed_delivered:
            return 0
        if self.tax_status != "excluded":
            return 1
        return 2


def _select_best_offer(
    rows: list[OfferJoinRow],
    *,
    include_stale: bool,
    ref_now: datetime,
) -> _CandidateOffer | None:
    candidates: list[_CandidateOffer] = []
    for offer, variant, seller, prov, provider_cfg in rows:
        live_ttl = provider_cfg.live_ttl_minutes if provider_cfg is not None else None
        eff_state, eff_tier = compute_effective_price_state(
            last_verified_at=offer.last_verified_at,
            expires_at=offer.expires_at,
            availability=offer.availability,
            is_active=offer.is_active,
            source_type=prov.source_type,
            live_ttl_minutes=live_ttl,
            now=ref_now,
        )
        if eff_state == "unavailable":
            continue
        if not include_stale and eff_tier == "stale_gt_7d":
            continue
        if offer.anomaly_flagged:
            continue

        tax_status = _to_tax_status(offer.tax_status)
        breakdown = compute_cost_breakdown(
            current_price_inr=offer.current_price,
            shipping_charge_inr=offer.shipping_charge,
            platform_fee_inr=offer.platform_fee,
            other_charges_inr=offer.other_charges,
            tax_status=tax_status,
        )
        verified_dt = (
            offer.last_verified_at
            if offer.last_verified_at.tzinfo
            else offer.last_verified_at.replace(tzinfo=UTC)
        )
        candidates.append(
            _CandidateOffer(
                offer_id=offer.id,
                variant_id=variant.id,
                seller_name=seller.name,
                comparable_total_inr=breakdown.comparable_total_inr,
                base_known_cost_inr=breakdown.base_known_cost_inr,
                shipping_unknown=breakdown.shipping_unknown,
                tax_status=tax_status,
                price_state=eff_state,
                freshness_tier=eff_tier,
                is_community=(prov.source_type == "community_verified"),
                last_verified_at=verified_dt,
            )
        )

    if not candidates:
        return None

    return min(
        candidates,
        key=lambda c: (
            c.is_community,
            c.tier,
            (
                c.comparable_total_inr
                if c.is_confirmed_delivered and c.comparable_total_inr is not None
                else c.base_known_cost_inr
            ),
            -_FRESHNESS_RANK.get(c.freshness_tier, 0),
            -c.last_verified_at.timestamp(),
            str(c.offer_id),
        ),
    )


def build_semester_shopping_plan(
    *,
    semester_number: int,
    budget_cap_inr: Decimal | None,
    checklist_rows: list[Any],
    offers_by_product: dict[uuid.UUID, list[OfferJoinRow]],
    include_stale: bool = False,
    now: datetime | None = None,
) -> ShoppingPlanResponseDTO:
    """Partition checklist items into the 4 approved buckets without inventing missing prices."""
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    items_priced: list[PlannerItemDTO] = []
    items_unpriced: list[PlannerItemDTO] = []
    items_unlinked: list[PlannerItemDTO] = []
    owned_excluded_count = 0

    total_confirmed = _ZERO
    total_unconfirmed_base = _ZERO
    has_community_pick = False
    has_tax_excluded_pick = False

    for row in checklist_rows:
        item: StudentChecklistItem = row[0]
        res: AcademicResource = row[1]
        course_id: uuid.UUID = row.course_id
        subject_code = str(row.subject_code)
        subject_title = str(row.subject_title)
        product_is_active: bool | None = row.product_is_active
        product_deleted_at: datetime | None = row.product_deleted_at

        # Bucket 1: owned / purchased / rented / skipped -> excluded count only
        if item.status in OWNED_EXCLUDED_STATUSES:
            owned_excluded_count += 1
            continue

        # Bucket 2: academic resource not linked to a catalog product
        if res.product_id is None:
            items_unlinked.append(
                PlannerItemDTO(
                    checklist_item_id=item.id,
                    academic_resource_id=res.id,
                    course_id=course_id,
                    subject_code=subject_code,
                    subject_title=subject_title,
                    title=res.title,
                    resource_category=res.resource_category,
                    requirement_level=res.requirement_level,
                    checklist_status=item.status,
                    bucket="unlinked_to_catalog",
                    note="Not linked to a catalog product; price is unknown (never counted as INR 0.00).",
                )
            )
            continue

        # Bucket 3: linked product inactive/deleted or zero eligible active `new` offers
        if product_is_active is not True or product_deleted_at is not None:
            items_unpriced.append(
                PlannerItemDTO(
                    checklist_item_id=item.id,
                    academic_resource_id=res.id,
                    course_id=course_id,
                    subject_code=subject_code,
                    subject_title=subject_title,
                    title=res.title,
                    resource_category=res.resource_category,
                    requirement_level=res.requirement_level,
                    checklist_status=item.status,
                    bucket="unpriced",
                    product_id=res.product_id,
                    note="Linked catalog product is inactive or removed; price is unknown.",
                )
            )
            continue

        best = _select_best_offer(
            offers_by_product.get(res.product_id, []),
            include_stale=include_stale,
            ref_now=ref_now,
        )
        if best is None:
            items_unpriced.append(
                PlannerItemDTO(
                    checklist_item_id=item.id,
                    academic_resource_id=res.id,
                    course_id=course_id,
                    subject_code=subject_code,
                    subject_title=subject_title,
                    title=res.title,
                    resource_category=res.resource_category,
                    requirement_level=res.requirement_level,
                    checklist_status=item.status,
                    bucket="unpriced",
                    product_id=res.product_id,
                    note="No eligible active new offer available; price is unknown (never counted as INR 0.00).",
                )
            )
            continue

        # Bucket 4: priced — segregate confirmed delivered TAC vs unconfirmed shipping / tax-excluded
        if best.is_community:
            has_community_pick = True
        if best.is_confirmed_delivered and best.comparable_total_inr is not None:
            total_confirmed = (total_confirmed + best.comparable_total_inr).quantize(
                _QUANT_2DP, rounding=ROUND_HALF_UP
            )
            comp_total_out: Decimal | None = best.comparable_total_inr
            note: str | None = (
                "Student-submitted community_verified offer." if best.is_community else None
            )
        else:
            total_unconfirmed_base = (total_unconfirmed_base + best.base_known_cost_inr).quantize(
                _QUANT_2DP, rounding=ROUND_HALF_UP
            )
            comp_total_out = None
            if best.tax_status == "excluded":
                has_tax_excluded_pick = True
                note = (
                    "Tax is excluded; base price is excluded from confirmed delivered total "
                    "to avoid understating cost."
                )
            else:
                note = (
                    "Shipping charge is unknown; base price is tracked separately from "
                    "confirmed delivered total."
                )
            if best.is_community:
                note = f"{note} (Student-submitted community_verified offer.)"

        items_priced.append(
            PlannerItemDTO(
                checklist_item_id=item.id,
                academic_resource_id=res.id,
                course_id=course_id,
                subject_code=subject_code,
                subject_title=subject_title,
                title=res.title,
                resource_category=res.resource_category,
                requirement_level=res.requirement_level,
                checklist_status=item.status,
                bucket="priced",
                product_id=res.product_id,
                selected_variant_id=best.variant_id,
                selected_offer_id=best.offer_id,
                seller_name=best.seller_name,
                comparable_total_inr=comp_total_out,
                base_known_cost_inr=best.base_known_cost_inr,
                shipping_unknown=best.shipping_unknown,
                tax_status=best.tax_status,
                price_state=best.price_state,
                freshness_tier=best.freshness_tier,
                note=note,
            )
        )

    minimum_known_spend = (total_confirmed + total_unconfirmed_base).quantize(
        _QUANT_2DP, rounding=ROUND_HALF_UP
    )
    remaining_budget: Decimal | None = None
    over_budget = False
    confirmed_over_budget = False
    known_min_over_budget = False
    if budget_cap_inr is not None:
        remaining_budget = (budget_cap_inr - total_confirmed).quantize(
            _QUANT_2DP, rounding=ROUND_HALF_UP
        )
        confirmed_over_budget = remaining_budget < _ZERO
        known_min_over_budget = minimum_known_spend > budget_cap_inr
        over_budget = confirmed_over_budget or known_min_over_budget

    warnings: list[str] = []
    if items_unpriced:
        warnings.append(
            f"{len(items_unpriced)} linked item(s) have no eligible active new offer and are excluded "
            "from totals (never treated as INR 0.00)."
        )
    if items_unlinked:
        warnings.append(
            f"{len(items_unlinked)} checklist resource(s) are not linked to a catalog product and are "
            "excluded from totals (never treated as INR 0.00)."
        )
    if total_unconfirmed_base > _ZERO:
        warnings.append(
            f"INR {total_unconfirmed_base} in unconfirmed-shipping or tax-excluded base price(s) is "
            "tracked separately and excluded from total_confirmed_tac_inr."
        )
    if has_tax_excluded_pick:
        warnings.append(
            "One or more selected offers exclude tax; actual checkout totals will be higher."
        )
    if has_community_pick:
        warnings.append(
            "One or more selected offers are student-submitted community_verified entries."
        )
    if confirmed_over_budget and remaining_budget is not None:
        warnings.append(
            f"Confirmed delivered total exceeds semester budget cap by INR {abs(remaining_budget)}."
        )
    elif known_min_over_budget and budget_cap_inr is not None:
        known_overage = (minimum_known_spend - budget_cap_inr).quantize(
            _QUANT_2DP, rounding=ROUND_HALF_UP
        )
        warnings.append(
            f"Confirmed delivered total plus known unconfirmed-shipping/tax-excluded base prices "
            f"(INR {minimum_known_spend}) already exceeds semester budget cap by at least "
            f"INR {known_overage}; final affordability remains uncertain and actual cost will be "
            "higher once unknown shipping/tax are confirmed."
        )
    elif budget_cap_inr is not None and (items_unpriced or items_unlinked or total_unconfirmed_base > _ZERO):
        warnings.append(
            "Known prices are within semester budget cap, but final affordability cannot be confirmed "
            "because unpriced, unlinked, or unconfirmed-shipping/tax-excluded items remain."
        )

    return ShoppingPlanResponseDTO(
        semester_number=semester_number,
        budget_cap_inr=budget_cap_inr,
        total_confirmed_tac_inr=total_confirmed,
        total_unconfirmed_shipping_base_inr=total_unconfirmed_base,
        remaining_budget_inr=remaining_budget,
        over_budget=over_budget,
        items_priced=items_priced,
        items_unpriced=items_unpriced,
        items_unlinked_to_catalog=items_unlinked,
        items_owned_excluded=owned_excluded_count,
        warnings=warnings,
    )
