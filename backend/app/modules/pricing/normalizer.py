"""Decimal-only offer normalizer, freshness evaluator, and conflict/anomaly detector (Phase 4C-A).

Strict Data-Integrity Invariants:
- Zero floating-point monetary arithmetic; all math uses Decimal with ROUND_HALF_UP.
- Unknown shipping stays NULL (`shipping_unknown=True`, `comparable_total_inr=None`).
  Never substitute 0.00 for unknown shipping or present `base_known_cost_inr` as delivered cost.
- `tax_status` is explicitly 3-state (`included` | `excluded` | `unknown`).
- Discounts are computed ONLY when `mrp_inr is not None and mrp_inr > price_inr`.
- Offers attach strictly to exact-matched canonical variants (`match_status == 'exact_match'`
  and non-null `canonical_variant_id`).
- Price jumps > 45% within 24h flag `anomaly_flagged=True` and log `price_jump_anomaly`.
- Cross-source disagreements > 5% on active comparable offers or stock mismatches log
  `price_disagreement` / `stock_disagreement` in `offer_conflict_logs` without erasing evidence.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, Overflow
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.discovery.models import Product, ProductVariant, SellerProductMapping
from app.modules.pricing import repository as pricing_repo
from app.modules.pricing.fx import (
    MAX_INR_AMOUNT,
    FxUnavailableError,
    convert_to_inr,
    ensure_finite_decimal,
    get_latest_valid_fx_snapshot,
    normalize_currency_code,
    quantize_inr,
)
from app.modules.pricing.history import record_price_observation_from_offer
from app.modules.pricing.models import (
    FxRateSnapshot,
    Offer,
    OfferConflictLog,
    ProviderConfig,
    Seller,
)
from app.modules.specifications.models import SourceProvenance

TaxStatus = Literal["included", "excluded", "unknown"]
ItemCondition = Literal["new", "refurbished", "used"]
AvailabilityStatus = Literal["in_stock", "limited_stock", "out_of_stock", "pre_order", "discontinued", "unknown"]
PriceState = Literal["live", "cached", "community_verified", "unavailable"]
FreshnessTier = Literal["live_lt_15m", "recent_24h", "aging_7d", "stale_gt_7d", "unavailable"]

PRICE_JUMP_ANOMALY_THRESHOLD = Decimal("0.45")
CROSS_SOURCE_PRICE_DISAGREEMENT_THRESHOLD = Decimal("0.05")
COMMUNITY_EXPIRY_DAYS = 14
DEFAULT_LIVE_TTL_MINUTES = 15
NORMALIZATION_VERSION = "v2_4ca"
_ANOMALY_WINDOW = timedelta(hours=24)
_PCT_QUANT = Decimal("0.01")
_HUNDRED = Decimal("100")

_TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "ref",
        "ref_",
        "tag",
        "affid",
        "gclid",
        "fbclid",
    }
)


def canonicalize_offer_url(url: str) -> str:
    """Strip tracking query params and normalize scheme/host/path deterministically."""
    parts = urlsplit(url.strip())
    kept_q = [
        (k, v)
        for k, v in sorted(parse_qsl(parts.query, keep_blank_values=False))
        if k.lower() not in _TRACKING_PARAMS
    ]
    return urlunsplit((parts.scheme.lower(), parts.netloc.lower(), parts.path.rstrip("/"), urlencode(kept_q), ""))


def compute_offer_url_hash(url: str, *, namespace_prefix: str = "") -> str:
    """Compute SHA-256 hex hash of canonicalized offer URL with optional segregation prefix."""
    canon = canonicalize_offer_url(url)
    payload = f"{namespace_prefix}{canon}" if namespace_prefix else canon
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class DiscountResult:
    discount_amount_inr: Decimal | None
    discount_pct: Decimal | None


@dataclass(frozen=True)
class CostBreakdown:
    current_price_inr: Decimal
    shipping_charge_inr: Decimal | None
    shipping_unknown: bool
    platform_fee_inr: Decimal
    other_charges_inr: Decimal
    base_known_cost_inr: Decimal
    comparable_total_inr: Decimal | None
    tax_status: TaxStatus


@dataclass(frozen=True)
class NormalizedOfferInput:
    seller_id: uuid.UUID
    provenance_id: uuid.UUID
    source_type: str
    seller_url: str
    current_price: Decimal
    currency: str = "INR"
    mrp: Decimal | None = None
    shipping_charge: Decimal | None = None
    platform_fee: Decimal = Decimal("0.00")
    other_charges: Decimal = Decimal("0.00")
    tax_status: TaxStatus = "unknown"
    item_condition: ItemCondition = "new"
    availability: AvailabilityStatus = "unknown"
    stock_quantity: int | None = None
    delivery_note: str | None = None
    observed_at: datetime | None = None
    provider_config_id: uuid.UUID | None = None
    live_ttl_minutes: int | None = None
    provider_offer_ref: str | None = None
    is_community: bool = False
    mapping_id: uuid.UUID | None = None
    variant_id: uuid.UUID | None = None
    url_hash_override: str | None = None


@dataclass(frozen=True)
class UpsertOfferResult:
    offer: Offer
    created: bool
    anomaly_flagged: bool
    conflict_log_ids: tuple[uuid.UUID, ...]
    ignored_stale: bool = False
    history_recorded: bool = False
    history_id: uuid.UUID | None = None


class OfferNormalizationError(ValueError):
    """Raised when an offer fails strict identity, money, or provenance validation."""


def compute_discount(price_inr: Decimal, mrp_inr: Decimal | None) -> DiscountResult:
    """Compute discount amount and percentage strictly after 2dp INR quantization (C-02/C-14/CB-06)."""
    try:
        checked_price = quantize_inr(
            ensure_finite_decimal(price_inr, "price_inr", allow_zero=True, max_value=MAX_INR_AMOUNT)
        )
        if mrp_inr is None:
            return DiscountResult(discount_amount_inr=None, discount_pct=None)
        checked_mrp = quantize_inr(
            ensure_finite_decimal(mrp_inr, "mrp_inr", allow_zero=True, max_value=MAX_INR_AMOUNT)
        )
        if checked_mrp <= Decimal("0") or checked_mrp <= checked_price:
            return DiscountResult(discount_amount_inr=None, discount_pct=None)
        amount = quantize_inr(checked_mrp - checked_price)
        if amount <= Decimal("0"):
            return DiscountResult(discount_amount_inr=None, discount_pct=None)
        pct = ((amount * _HUNDRED) / checked_mrp).quantize(_PCT_QUANT, rounding=ROUND_HALF_UP)
        return DiscountResult(discount_amount_inr=amount, discount_pct=pct)
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise OfferNormalizationError(str(exc)) from exc


def compute_cost_breakdown(
    *,
    current_price_inr: Decimal,
    shipping_charge_inr: Decimal | None,
    platform_fee_inr: Decimal,
    other_charges_inr: Decimal,
    tax_status: TaxStatus,
) -> CostBreakdown:
    """Compute known base cost and nullable comparable delivered total (NULL if shipping unknown)."""
    try:
        price_q = quantize_inr(
            ensure_finite_decimal(current_price_inr, "current_price_inr", max_value=MAX_INR_AMOUNT)
        )
        fee_q = quantize_inr(
            ensure_finite_decimal(platform_fee_inr, "platform_fee_inr", max_value=MAX_INR_AMOUNT)
        )
        other_q = quantize_inr(
            ensure_finite_decimal(other_charges_inr, "other_charges_inr", max_value=MAX_INR_AMOUNT)
        )
        ship_q = (
            quantize_inr(
                ensure_finite_decimal(shipping_charge_inr, "shipping_charge_inr", max_value=MAX_INR_AMOUNT)
            )
            if shipping_charge_inr is not None
            else None
        )
        base_known = quantize_inr(price_q + fee_q + other_q)
        if ship_q is None:
            return CostBreakdown(
                current_price_inr=price_q,
                shipping_charge_inr=None,
                shipping_unknown=True,
                platform_fee_inr=fee_q,
                other_charges_inr=other_q,
                base_known_cost_inr=base_known,
                comparable_total_inr=None,
                tax_status=tax_status,
            )
        comparable_total = quantize_inr(base_known + ship_q)
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise OfferNormalizationError(str(exc)) from exc

    return CostBreakdown(
        current_price_inr=price_q,
        shipping_charge_inr=ship_q,
        shipping_unknown=False,
        platform_fee_inr=fee_q,
        other_charges_inr=other_q,
        base_known_cost_inr=base_known,
        comparable_total_inr=comparable_total,
        tax_status=tax_status,
    )


def compute_effective_price_state(
    *,
    last_verified_at: datetime,
    expires_at: datetime | None,
    availability: str,
    is_active: bool,
    source_type: str,
    live_ttl_minutes: int | None = None,
    now: datetime | None = None,
) -> tuple[PriceState, FreshnessTier]:
    """Derive current price_state and freshness_tier dynamically from timestamps and availability."""
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)
    verified = last_verified_at if last_verified_at.tzinfo else last_verified_at.replace(tzinfo=UTC)

    if not is_active or availability == "discontinued":
        return "unavailable", "unavailable"
    if expires_at is not None:
        exp = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=UTC)
        if exp <= ref_now:
            return "unavailable", "unavailable"

    age = ref_now - verified
    if age < timedelta(0):
        age = timedelta(0)

    ttl_min = live_ttl_minutes if live_ttl_minutes is not None else DEFAULT_LIVE_TTL_MINUTES
    if ttl_min < 0:
        ttl_min = 0

    if age < timedelta(minutes=15):
        tier: FreshnessTier = "live_lt_15m"
    elif age < timedelta(hours=24):
        tier = "recent_24h"
    elif age < timedelta(days=7):
        tier = "aging_7d"
    else:
        tier = "stale_gt_7d"

    if source_type == "community_verified":
        return "community_verified", tier
    if age <= timedelta(minutes=ttl_min) and availability != "unknown":
        return "live", tier
    return "cached", tier


def _is_stock_disagreement(avail_a: str, avail_b: str) -> bool:
    in_stock_set = {"in_stock", "limited_stock"}
    out_of_stock_set = {"out_of_stock", "discontinued"}
    if avail_a in in_stock_set and avail_b in out_of_stock_set:
        return True
    return avail_a in out_of_stock_set and avail_b in in_stock_set


async def _resolve_exact_variant_id(db: AsyncSession, payload: NormalizedOfferInput) -> uuid.UUID:
    """Enforce exact-variant integrity, mapping ownership, and active parent product (C-03)."""
    if not payload.is_community and payload.mapping_id is None:
        raise OfferNormalizationError(
            "Commercial offers require an exact_match SellerProductMapping (mapping_id)."
        )

    if payload.mapping_id is not None:
        mapping = (
            await db.execute(
                select(SellerProductMapping).where(SellerProductMapping.id == payload.mapping_id)
            )
        ).scalar_one_or_none()
        if mapping is None:
            raise OfferNormalizationError(f"SellerProductMapping {payload.mapping_id} does not exist.")
        if mapping.match_status != "exact_match" or mapping.canonical_variant_id is None:
            raise OfferNormalizationError(
                "Offers may only attach to exact_match seller product mappings with a canonical_variant_id."
            )
        if mapping.seller_id != payload.seller_id:
            raise OfferNormalizationError("mapping.seller_id does not match payload.seller_id.")
        if (
            payload.provider_config_id is not None
            and mapping.provider_config_id != payload.provider_config_id
        ):
            raise OfferNormalizationError(
                "mapping.provider_config_id does not match payload.provider_config_id."
            )
        if payload.variant_id is not None and payload.variant_id != mapping.canonical_variant_id:
            raise OfferNormalizationError("variant_id disagrees with mapping.canonical_variant_id.")
        variant_id = mapping.canonical_variant_id
    elif payload.variant_id is not None:
        variant_id = payload.variant_id
    else:
        raise OfferNormalizationError("Either an exact_match mapping_id or a variant_id is required.")

    variant = (
        await db.execute(
            select(ProductVariant)
            .join(Product, ProductVariant.product_id == Product.id)
            .where(
                ProductVariant.id == variant_id,
                Product.is_active.is_(True),
                Product.deleted_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if variant is None:
        raise OfferNormalizationError(
            f"ProductVariant {variant_id} does not exist or its parent product is inactive/deleted."
        )
    return variant.id


async def normalize_and_upsert_offer(
    db: AsyncSession,
    payload: NormalizedOfferInput,
    *,
    now: datetime | None = None,
) -> UpsertOfferResult:
    """Normalize monetary fields via verified FX, enforce exact variant gate, upsert offer & log conflicts."""
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)
    obs_at = payload.observed_at if payload.observed_at is not None else ref_now
    if obs_at.tzinfo is None:
        obs_at = obs_at.replace(tzinfo=UTC)

    # 1. Exact-variant gate
    variant_id = await _resolve_exact_variant_id(db, payload)

    # 2. Verify Seller & Provenance exist
    seller = (await db.execute(select(Seller).where(Seller.id == payload.seller_id))).scalar_one_or_none()
    if seller is None:
        raise OfferNormalizationError(f"Seller {payload.seller_id} does not exist.")
    prov = (
        await db.execute(select(SourceProvenance).where(SourceProvenance.id == payload.provenance_id))
    ).scalar_one_or_none()
    if prov is None:
        raise OfferNormalizationError(f"SourceProvenance {payload.provenance_id} does not exist.")

    # 3. Validate finite bounded non-negative Decimal amounts (C-02/C-14)
    try:
        checked_price = ensure_finite_decimal(
            payload.current_price, "current_price", allow_zero=True, max_value=MAX_INR_AMOUNT
        )
        checked_fee = ensure_finite_decimal(
            payload.platform_fee, "platform_fee", allow_zero=True, max_value=MAX_INR_AMOUNT
        )
        checked_other = ensure_finite_decimal(
            payload.other_charges, "other_charges", allow_zero=True, max_value=MAX_INR_AMOUNT
        )
        checked_mrp = (
            ensure_finite_decimal(payload.mrp, "mrp", allow_zero=True, max_value=MAX_INR_AMOUNT)
            if payload.mrp is not None
            else None
        )
        checked_ship = (
            ensure_finite_decimal(
                payload.shipping_charge, "shipping_charge", allow_zero=True, max_value=MAX_INR_AMOUNT
            )
            if payload.shipping_charge is not None
            else None
        )
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise OfferNormalizationError(str(exc)) from exc
    if payload.stock_quantity is not None and payload.stock_quantity < 0:
        raise OfferNormalizationError("stock_quantity must be >= 0 when provided.")

    # 4. FX conversion using a single consistent snapshot for all monetary fields on the offer
    try:
        currency = normalize_currency_code(payload.currency)
    except ValueError as exc:
        raise OfferNormalizationError(str(exc)) from exc
    fx_snapshot: FxRateSnapshot | None = None
    if currency != "INR":
        try:
            fx_snapshot = await get_latest_valid_fx_snapshot(db, currency, quote_currency="INR", now=ref_now)
        except (FxUnavailableError, ValueError) as exc:
            raise OfferNormalizationError(str(exc)) from exc

    try:
        price_fx = await convert_to_inr(db, checked_price, currency, snapshot=fx_snapshot, now=ref_now)
        mrp_inr = (
            (await convert_to_inr(db, checked_mrp, currency, snapshot=fx_snapshot, now=ref_now)).amount_inr
            if checked_mrp is not None
            else None
        )
        ship_inr = (
            (await convert_to_inr(db, checked_ship, currency, snapshot=fx_snapshot, now=ref_now)).amount_inr
            if checked_ship is not None
            else None
        )
        fee_inr = (
            await convert_to_inr(db, checked_fee, currency, snapshot=fx_snapshot, now=ref_now)
        ).amount_inr
        other_inr = (
            await convert_to_inr(db, checked_other, currency, snapshot=fx_snapshot, now=ref_now)
        ).amount_inr
    except (FxUnavailableError, InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise OfferNormalizationError(str(exc)) from exc

    # Verify combined base_known_cost_inr and comparable_total_inr fit within NUMERIC(12,2) before writing.
    compute_cost_breakdown(
        current_price_inr=price_fx.amount_inr,
        shipping_charge_inr=ship_inr,
        platform_fee_inr=fee_inr,
        other_charges_inr=other_inr,
        tax_status=payload.tax_status,
    )

    # 5. Provider TTL & expiry policy
    live_ttl_minutes = payload.live_ttl_minutes
    if live_ttl_minutes is None and payload.provider_config_id is not None:
        cfg = (
            await db.execute(select(ProviderConfig).where(ProviderConfig.id == payload.provider_config_id))
        ).scalar_one_or_none()
        if cfg is not None:
            live_ttl_minutes = cfg.live_ttl_minutes
    if live_ttl_minutes is None:
        live_ttl_minutes = DEFAULT_LIVE_TTL_MINUTES

    if payload.is_community:
        expires_at = obs_at + timedelta(days=COMMUNITY_EXPIRY_DAYS)
        effective_source_type = "community_verified"
    else:
        expires_at = obs_at + timedelta(days=7)
        effective_source_type = payload.source_type

    price_state, freshness_tier = compute_effective_price_state(
        last_verified_at=obs_at,
        expires_at=expires_at,
        availability=payload.availability,
        is_active=True,
        source_type=effective_source_type,
        live_ttl_minutes=live_ttl_minutes,
        now=ref_now,
    )

    url_hash = payload.url_hash_override or compute_offer_url_hash(
        payload.seller_url,
        namespace_prefix="community:" if payload.is_community else "",
    )

    # 6. Serialize concurrent first-inserts via advisory lock, then lock existing offer row (C-04)
    await pricing_repo.acquire_advisory_xact_lock(
        db, "offer", str(variant_id), str(payload.seller_id), url_hash, payload.item_condition
    )
    existing_stmt = (
        select(Offer)
        .where(
            Offer.variant_id == variant_id,
            Offer.seller_id == payload.seller_id,
            Offer.offer_url_hash == url_hash,
            Offer.item_condition == payload.item_condition,
        )
        .with_for_update()
    )
    existing = (await db.execute(existing_stmt)).scalar_one_or_none()

    # 6b. Reject/ignore out-of-order stale observations (C-07)
    if existing is not None:
        existing_ts = (
            existing.last_verified_at
            if existing.last_verified_at.tzinfo
            else existing.last_verified_at.replace(tzinfo=UTC)
        )
        if obs_at < existing_ts:
            return UpsertOfferResult(
                offer=existing,
                created=False,
                anomaly_flagged=existing.anomaly_flagged,
                conflict_log_ids=(),
                ignored_stale=True,
            )

    conflict_ids: list[uuid.UUID] = []
    anomaly_flagged = False
    pending_conflicts: list[OfferConflictLog] = []

    # 7. Anomaly check (> 45% jump within 24h on same offer)
    if existing is not None and existing.current_price > Decimal("0"):
        prev_ts = (
            existing.last_verified_at
            if existing.last_verified_at.tzinfo
            else existing.last_verified_at.replace(tzinfo=UTC)
        )
        if abs(obs_at - prev_ts) <= _ANOMALY_WINDOW:
            delta_ratio = abs(price_fx.amount_inr - existing.current_price) / existing.current_price
            if delta_ratio > PRICE_JUMP_ANOMALY_THRESHOLD:
                anomaly_flagged = True
                delta_pct = (delta_ratio * _HUNDRED).quantize(_PCT_QUANT, rounding=ROUND_HALF_UP)
                pending_conflicts.append(
                    OfferConflictLog(
                        variant_id=variant_id,
                        offer_id=existing.id,
                        conflict_type="price_jump_anomaly",
                        source_a_provenance_id=existing.provenance_id,
                        source_b_provenance_id=payload.provenance_id,
                        value_a={
                            "current_price_inr": str(existing.current_price),
                            "observed_at": prev_ts.isoformat(),
                            "availability": existing.availability,
                        },
                        value_b={
                            "current_price_inr": str(price_fx.amount_inr),
                            "observed_at": obs_at.isoformat(),
                            "availability": payload.availability,
                        },
                        delta_pct=delta_pct,
                        resolution_rule="flag_anomaly_pending_review",
                        resolved_status="pending_review",
                    )
                )

    # 8. Upsert offer row (preserving confirmed vs unknown shipping semantics)
    if existing is None:
        offer = Offer(
            variant_id=variant_id,
            seller_id=payload.seller_id,
            provenance_id=payload.provenance_id,
            provider_config_id=payload.provider_config_id,
            offer_url_hash=url_hash,
            seller_url=payload.seller_url.strip(),
            current_price=price_fx.amount_inr,
            mrp=mrp_inr,
            shipping_charge=ship_inr,
            platform_fee=fee_inr,
            other_charges=other_inr,
            currency="INR",
            native_price=price_fx.native_amount,
            native_currency=price_fx.native_currency,
            fx_rate_to_inr=price_fx.fx_rate_to_inr,
            fx_source=price_fx.fx_source,
            fx_observed_at=price_fx.fx_observed_at,
            availability=payload.availability,
            stock_quantity=payload.stock_quantity,
            price_state=price_state,
            freshness_tier=freshness_tier,
            confirmation_count=1 if payload.is_community else 0,
            last_verified_at=obs_at,
            item_condition=payload.item_condition,
            tax_included=(payload.tax_status == "included"),
            tax_status=payload.tax_status,
            delivery_note=payload.delivery_note[:255] if payload.delivery_note else None,
            expires_at=expires_at,
            is_active=True,
            anomaly_flagged=anomaly_flagged,
            provider_offer_ref=payload.provider_offer_ref,
            normalization_version=NORMALIZATION_VERSION,
        )
        db.add(offer)
        await db.flush()
        created = True
    else:
        offer = existing
        offer.provenance_id = payload.provenance_id
        offer.provider_config_id = payload.provider_config_id
        offer.seller_url = payload.seller_url.strip()
        offer.current_price = price_fx.amount_inr
        offer.mrp = mrp_inr
        offer.shipping_charge = ship_inr
        offer.platform_fee = fee_inr
        offer.other_charges = other_inr
        offer.currency = "INR"
        offer.native_price = price_fx.native_amount
        offer.native_currency = price_fx.native_currency
        offer.fx_rate_to_inr = price_fx.fx_rate_to_inr
        offer.fx_source = price_fx.fx_source
        offer.fx_observed_at = price_fx.fx_observed_at
        offer.availability = payload.availability
        offer.stock_quantity = payload.stock_quantity
        offer.price_state = price_state
        offer.freshness_tier = freshness_tier
        offer.last_verified_at = obs_at
        offer.tax_included = payload.tax_status == "included"
        offer.tax_status = payload.tax_status
        offer.delivery_note = payload.delivery_note[:255] if payload.delivery_note else offer.delivery_note
        offer.expires_at = expires_at
        offer.is_active = True
        offer.anomaly_flagged = bool(existing.anomaly_flagged or anomaly_flagged)
        offer.provider_offer_ref = payload.provider_offer_ref
        offer.normalization_version = NORMALIZATION_VERSION
        # Note (C-01): confirmation_count is governed exclusively by offer_confirmations.
        await db.flush()
        created = False

    # 9. Cross-source disagreement detection (>5% price or stock mismatch against non-expired peers, C-07)
    peer_offers = list(
        (
            await db.execute(
                select(Offer).where(
                    and_(
                        Offer.variant_id == variant_id,
                        Offer.seller_id == payload.seller_id,
                        Offer.item_condition == payload.item_condition,
                        Offer.is_active.is_(True),
                        or_(Offer.expires_at.is_(None), Offer.expires_at > ref_now),
                        Offer.id != offer.id,
                    )
                )
            )
        )
        .scalars()
        .all()
    )
    for peer in peer_offers:
        if peer.current_price > Decimal("0") and price_fx.amount_inr > Decimal("0"):
            denom = max(peer.current_price, price_fx.amount_inr)
            diff_ratio = abs(peer.current_price - price_fx.amount_inr) / denom
            if diff_ratio > CROSS_SOURCE_PRICE_DISAGREEMENT_THRESHOLD:
                diff_pct = (diff_ratio * _HUNDRED).quantize(_PCT_QUANT, rounding=ROUND_HALF_UP)
                pending_conflicts.append(
                    OfferConflictLog(
                        variant_id=variant_id,
                        offer_id=offer.id,
                        conflict_type="price_disagreement",
                        source_a_provenance_id=peer.provenance_id,
                        source_b_provenance_id=payload.provenance_id,
                        value_a={
                            "offer_id": str(peer.id),
                            "current_price_inr": str(peer.current_price),
                            "price_state": peer.price_state,
                            "seller_url": peer.seller_url,
                        },
                        value_b={
                            "offer_id": str(offer.id),
                            "current_price_inr": str(price_fx.amount_inr),
                            "price_state": offer.price_state,
                            "seller_url": offer.seller_url,
                        },
                        delta_pct=diff_pct,
                        resolution_rule="retain_both_pending_review",
                        resolved_status="pending_review",
                    )
                )
        if _is_stock_disagreement(peer.availability, payload.availability):
            pending_conflicts.append(
                OfferConflictLog(
                    variant_id=variant_id,
                    offer_id=offer.id,
                    conflict_type="stock_disagreement",
                    source_a_provenance_id=peer.provenance_id,
                    source_b_provenance_id=payload.provenance_id,
                    value_a={
                        "offer_id": str(peer.id),
                        "availability": peer.availability,
                        "price_state": peer.price_state,
                    },
                    value_b={
                        "offer_id": str(offer.id),
                        "availability": payload.availability,
                        "price_state": offer.price_state,
                    },
                    delta_pct=None,
                    resolution_rule="retain_both_pending_review",
                    resolved_status="pending_review",
                )
            )

    for conflict in pending_conflicts:
        conflict.offer_id = offer.id
        db.add(conflict)
    if pending_conflicts:
        await db.flush()
        conflict_ids = [c.id for c in pending_conflicts]

    # 10. Append eligible observation to immutable price_history in the same transaction (Phase 4C-C).
    exp_dt = offer.expires_at
    if exp_dt is not None and exp_dt.tzinfo is None:
        exp_dt = exp_dt.replace(tzinfo=UTC)
    is_offer_expired = exp_dt is not None and exp_dt <= ref_now
    hist_result = await record_price_observation_from_offer(
        db,
        offer,
        is_expired=is_offer_expired,
    )

    return UpsertOfferResult(
        offer=offer,
        created=created,
        anomaly_flagged=offer.anomaly_flagged,
        conflict_log_ids=tuple(conflict_ids),
        history_recorded=hist_result.recorded,
        history_id=hist_result.history_id,
    )
