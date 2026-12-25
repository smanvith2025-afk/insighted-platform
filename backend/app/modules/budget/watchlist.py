"""S10 Student Watchlists service with offer enrichment and concurrency-safe cap (Phase 4C-E)."""

from __future__ import annotations

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, Overflow
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_uuid7
from app.core.rate_limit import enforce_rate_limit
from app.core.security import hash_ip
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.budget.models import StudentWatchlist
from app.modules.budget.schemas import (
    WatchlistCreateRequest,
    WatchlistItemDTO,
    WatchlistSortLiteral,
    WatchlistUpdateRequest,
)
from app.modules.discovery.identity import sanitize_text
from app.modules.discovery.models import Product, ProductVariant
from app.modules.notifications.price_alerts import is_fx_fresh_for_offer
from app.modules.pricing import repository as pricing_repo
from app.modules.pricing.fx import MAX_INR_AMOUNT, ensure_finite_decimal, quantize_inr
from app.modules.pricing.models import Offer, ProviderConfig, Seller
from app.modules.pricing.normalizer import (
    TaxStatus,
    compute_cost_breakdown,
    compute_effective_price_state,
)
from app.modules.specifications.models import SourceProvenance

WATCHLIST_MAX_ITEMS = 100
_QUANT_2DP = Decimal("0.01")
_ZERO = Decimal("0.00")

_FRESHNESS_RANK: dict[str, int] = {
    "live_lt_15m": 4,
    "recent_24h": 3,
    "aging_7d": 2,
    "stale_gt_7d": 1,
    "unavailable": 0,
}

OfferJoinRow = tuple[Offer, Seller, SourceProvenance, ProviderConfig | None]


@dataclass(frozen=True)
class _BestWatchlistOffer:
    offer_id: uuid.UUID
    seller_name: str
    comparable_total_inr: Decimal | None
    base_known_cost_inr: Decimal
    shipping_unknown: bool
    tax_status: TaxStatus
    price_state: str
    freshness_tier: str
    source_type: str
    is_community: bool
    last_verified_at: datetime

    @property
    def is_confirmed_delivered(self) -> bool:
        return not self.shipping_unknown and self.tax_status != "excluded"

    @property
    def tier(self) -> int:
        if self.is_confirmed_delivered:
            return 0
        if self.tax_status != "excluded":
            return 1
        return 2


def _to_tax_status(raw: str | None) -> TaxStatus:
    if raw == "included":
        return "included"
    if raw == "excluded":
        return "excluded"
    return "unknown"


def _validate_target_budget(raw: Decimal | None) -> Decimal | None:
    if raw is None:
        return None
    try:
        checked = ensure_finite_decimal(
            raw, "target_budget_inr", allow_zero=False, max_value=MAX_INR_AMOUNT
        )
        return quantize_inr(checked, allow_zero=False)
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Invalid target_budget_inr: {exc}",
        ) from exc


def _normalize_notes(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = sanitize_text(raw, max_len=300)
    return cleaned or None


def _select_best_watchlist_offer(
    rows: list[OfferJoinRow],
    *,
    ref_now: datetime,
) -> _BestWatchlistOffer | None:
    candidates: list[_BestWatchlistOffer] = []
    for offer, seller, prov, pcfg in rows:
        if offer.anomaly_flagged or offer.item_condition != "new":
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
        if eff_state == "unavailable" or eff_tier == "stale_gt_7d":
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
            _BestWatchlistOffer(
                offer_id=offer.id,
                seller_name=seller.name,
                comparable_total_inr=breakdown.comparable_total_inr,
                base_known_cost_inr=breakdown.base_known_cost_inr,
                shipping_unknown=breakdown.shipping_unknown,
                tax_status=tax_status,
                price_state=eff_state,
                freshness_tier=eff_tier,
                source_type=prov.source_type,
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


async def _load_active_new_offers_for_variants(
    db: AsyncSession,
    variant_ids: set[uuid.UUID],
) -> dict[uuid.UUID, list[OfferJoinRow]]:
    grouped: dict[uuid.UUID, list[OfferJoinRow]] = defaultdict(list)
    if not variant_ids:
        return grouped
    stmt = (
        select(Offer, Seller, SourceProvenance, ProviderConfig)
        .join(ProductVariant, Offer.variant_id == ProductVariant.id)
        .join(Product, ProductVariant.product_id == Product.id)
        .join(Seller, Offer.seller_id == Seller.id)
        .join(SourceProvenance, Offer.provenance_id == SourceProvenance.id)
        .outerjoin(ProviderConfig, Offer.provider_config_id == ProviderConfig.id)
        .where(
            Offer.variant_id.in_(variant_ids),
            Product.is_active.is_(True),
            Product.deleted_at.is_(None),
            Offer.item_condition == "new",
            Offer.is_active.is_(True),
            Offer.anomaly_flagged.is_(False),
            Offer.availability.in_(("in_stock", "limited_stock")),
        )
    )
    for offer, seller, prov, pcfg in (await db.execute(stmt)).all():
        grouped[offer.variant_id].append((offer, seller, prov, pcfg))
    return grouped


def _build_dto(
    wl: StudentWatchlist,
    variant: ProductVariant,
    product: Product,
    best: _BestWatchlistOffer | None,
) -> WatchlistItemDTO:
    target_q = (
        quantize_inr(wl.target_budget_inr, allow_zero=False)
        if wl.target_budget_inr is not None
        else None
    )
    comp_total: Decimal | None = None
    base_cost: Decimal | None = None
    ship_unknown: bool | None = None
    tax_status: str | None = None
    price_state: str | None = None
    freshness_tier: str | None = None
    source_type: str | None = None
    seller_name: str | None = None
    best_offer_id: uuid.UUID | None = None
    last_verified_at: datetime | None = None
    target_delta: Decimal | None = None

    if best is not None:
        best_offer_id = best.offer_id
        seller_name = best.seller_name
        base_cost = best.base_known_cost_inr
        ship_unknown = best.shipping_unknown
        tax_status = best.tax_status
        price_state = best.price_state
        freshness_tier = best.freshness_tier
        source_type = best.source_type
        last_verified_at = best.last_verified_at
        if best.is_confirmed_delivered and best.comparable_total_inr is not None:
            comp_total = best.comparable_total_inr
            if target_q is not None:
                target_delta = (comp_total - target_q).quantize(_QUANT_2DP, rounding=ROUND_HALF_UP)

    return WatchlistItemDTO(
        id=wl.id,
        variant_id=variant.id,
        product_id=product.id,
        product_title=product.title,
        variant_label=variant.variant_label,
        product_is_active=(bool(product.is_active) and product.deleted_at is None),
        target_budget_inr=target_q,
        notes=wl.notes,
        best_offer_id=best_offer_id,
        seller_name=seller_name,
        comparable_total_inr=comp_total,
        base_known_cost_inr=base_cost,
        shipping_unknown=ship_unknown,
        tax_status=tax_status,
        price_state=price_state,
        freshness_tier=freshness_tier,
        source_type=source_type,
        last_verified_at=last_verified_at,
        target_delta_inr=target_delta,
        created_at=wl.created_at,
        updated_at=wl.updated_at,
    )


async def list_watchlist(
    db: AsyncSession,
    *,
    current_user: User,
    under_target_only: bool = False,
    sort: WatchlistSortLiteral = "created_at_desc",
    page: int = 1,
    page_size: int = 20,
    now: datetime | None = None,
) -> tuple[list[WatchlistItemDTO], int]:
    """List the authenticated student's watched variants enriched with active new offers."""
    await enforce_rate_limit(
        scope="watchlist_read",
        identifier=str(current_user.id),
        limit=60,
        window_seconds=60,
    )
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    stmt = (
        select(StudentWatchlist, ProductVariant, Product)
        .join(ProductVariant, StudentWatchlist.variant_id == ProductVariant.id)
        .join(Product, ProductVariant.product_id == Product.id)
        .where(StudentWatchlist.user_id == current_user.id)
    )
    rows = (await db.execute(stmt)).all()
    if not rows:
        return [], 0

    active_variant_ids: set[uuid.UUID] = {
        variant.id for _wl, variant, product in rows if product.is_active is True and product.deleted_at is None
    }
    offers_by_variant = await _load_active_new_offers_for_variants(db, active_variant_ids)

    dtos: list[WatchlistItemDTO] = []
    for wl, variant, product in rows:
        best = (
            _select_best_watchlist_offer(offers_by_variant.get(variant.id, []), ref_now=ref_now)
            if product.is_active is True and product.deleted_at is None
            else None
        )
        dto = _build_dto(wl, variant, product, best)
        if under_target_only and (dto.target_delta_inr is None or dto.target_delta_inr > _ZERO):
            continue
        dtos.append(dto)

    if sort == "delta_asc":
        dtos.sort(
            key=lambda d: (
                d.target_delta_inr is None,
                d.target_delta_inr if d.target_delta_inr is not None else _ZERO,
                -d.created_at.timestamp(),
                str(d.id),
            )
        )
    else:
        dtos.sort(key=lambda d: (-d.created_at.timestamp(), str(d.id)))

    total = len(dtos)
    start = (page - 1) * page_size
    return dtos[start : start + page_size], total


async def add_watchlist_item(
    db: AsyncSession,
    *,
    current_user: User,
    payload: WatchlistCreateRequest,
    client_ip: str | None = None,
    now: datetime | None = None,
) -> WatchlistItemDTO:
    """Add an exact active product variant to the authenticated student's watchlist (cap 100)."""
    await enforce_rate_limit(
        scope="watchlist_write",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    target_q = _validate_target_budget(payload.target_budget_inr)
    notes_clean = _normalize_notes(payload.notes)

    variant = await pricing_repo.get_active_variant_with_product(db, payload.variant_id)
    if variant is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Active product variant not found.",
        )
    product = (await db.execute(select(Product).where(Product.id == variant.product_id))).scalar_one()

    await pricing_repo.acquire_advisory_xact_lock(db, "watchlist_cap", str(current_user.id))

    existing = (
        await db.execute(
            select(StudentWatchlist.id).where(
                StudentWatchlist.user_id == current_user.id,
                StudentWatchlist.variant_id == payload.variant_id,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Variant is already in your watchlist.",
        )

    current_count = int(
        (
            await db.execute(
                select(func.count(StudentWatchlist.id)).where(
                    StudentWatchlist.user_id == current_user.id
                )
            )
        ).scalar_one()
    )
    if current_count >= WATCHLIST_MAX_ITEMS:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Watchlist limit reached ({WATCHLIST_MAX_ITEMS} items maximum).",
        )

    wl = StudentWatchlist(
        id=new_uuid7(),
        user_id=current_user.id,
        variant_id=payload.variant_id,
        target_budget_inr=target_q,
        notes=notes_clean,
        created_at=ref_now,
        updated_at=ref_now,
    )
    db.add(wl)
    db.add(
        AuditLog(
            actor_user_id=current_user.id,
            action="watchlist.item_added",
            resource_type="student_watchlist",
            resource_id=str(wl.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "variant_id": str(payload.variant_id),
                "has_target_budget": target_q is not None,
            },
        )
    )
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Variant is already in your watchlist.",
        ) from exc
    await db.refresh(wl)

    offers_map = await _load_active_new_offers_for_variants(db, {variant.id})
    best = _select_best_watchlist_offer(offers_map.get(variant.id, []), ref_now=ref_now)
    return _build_dto(wl, variant, product, best)


async def update_watchlist_item(
    db: AsyncSession,
    *,
    current_user: User,
    variant_id: uuid.UUID,
    payload: WatchlistUpdateRequest,
    client_ip: str | None = None,
    now: datetime | None = None,
) -> WatchlistItemDTO:
    """Update target budget and/or notes on a student-owned watchlist entry (IDOR -> 404)."""
    await enforce_rate_limit(
        scope="watchlist_write",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    fields: set[str] = payload.model_fields_set
    if not fields:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="At least one field must be provided for update.",
        )

    stmt = (
        select(StudentWatchlist, ProductVariant, Product)
        .join(ProductVariant, StudentWatchlist.variant_id == ProductVariant.id)
        .join(Product, ProductVariant.product_id == Product.id)
        .where(
            StudentWatchlist.user_id == current_user.id,
            StudentWatchlist.variant_id == variant_id,
        )
    )
    row = (await db.execute(stmt)).first()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Watchlist item not found.",
        )
    wl: StudentWatchlist = row[0]
    variant: ProductVariant = row[1]
    product: Product = row[2]

    if "target_budget_inr" in fields:
        wl.target_budget_inr = _validate_target_budget(payload.target_budget_inr)
    if "notes" in fields:
        wl.notes = _normalize_notes(payload.notes)
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)
    wl.updated_at = ref_now

    meta: dict[str, Any] = {
        "variant_id": str(variant_id),
        "updated_fields": sorted(fields),
    }
    db.add(
        AuditLog(
            actor_user_id=current_user.id,
            action="watchlist.item_updated",
            resource_type="student_watchlist",
            resource_id=str(wl.id),
            ip_hash=hash_ip(client_ip),
            metadata_json=meta,
        )
    )
    await db.commit()
    await db.refresh(wl)

    best: _BestWatchlistOffer | None = None
    if product.is_active is True and product.deleted_at is None:
        offers_map = await _load_active_new_offers_for_variants(db, {variant.id})
        best = _select_best_watchlist_offer(offers_map.get(variant.id, []), ref_now=ref_now)
    return _build_dto(wl, variant, product, best)


async def remove_watchlist_item(
    db: AsyncSession,
    *,
    current_user: User,
    variant_id: uuid.UUID,
    client_ip: str | None = None,
) -> None:
    """Delete a student-owned watchlist entry (IDOR -> 404)."""
    await enforce_rate_limit(
        scope="watchlist_write",
        identifier=str(current_user.id),
        limit=30,
        window_seconds=60,
        fail_closed_on_outage=True,
    )
    deleted_id = (
        await db.execute(
            delete(StudentWatchlist)
            .where(
                StudentWatchlist.user_id == current_user.id,
                StudentWatchlist.variant_id == variant_id,
            )
            .returning(StudentWatchlist.id)
        )
    ).scalar_one_or_none()
    if deleted_id is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Watchlist item not found.",
        )
    db.add(
        AuditLog(
            actor_user_id=current_user.id,
            action="watchlist.item_deleted",
            resource_type="student_watchlist",
            resource_id=str(deleted_id),
            ip_hash=hash_ip(client_ip),
            metadata_json={"variant_id": str(variant_id)},
        )
    )
    await db.commit()
