"""Immutable append-only price history ledger, lineage, and trend intelligence (Phase 4C-C).

Strict Data-Integrity Invariants:
- Append-only: application code NEVER updates or deletes `price_history` rows.
- Zero synthetic backfill: empty or single-point series are returned honestly as-is.
- Cached reads NEVER duplicate history; writes happen only on fresh ingestion.
- Deduplication is database-enforced via partial unique index `uq_price_history_dedup`
  using PostgreSQL `ON CONFLICT DO NOTHING`.
- Corrections and retractions append immutable child rows linked via `supersedes_history_id`,
  serialized by row lock (`FOR UPDATE`) + advisory lock, with cycle/depth guards.
- Community-verified observations are strictly isolated from default official series/stats.
- All monetary arithmetic uses finite bounded `Decimal` with `ROUND_HALF_UP`.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, Overflow
from typing import Literal

from sqlalchemy import and_, exists, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.ids import new_uuid7
from app.core.security import hash_ip
from app.modules.analytics_explainability.models import AuditLog
from app.modules.discovery.identity import sanitize_text
from app.modules.pricing import repository as pricing_repo
from app.modules.pricing.fx import (
    MAX_INR_AMOUNT,
    ensure_finite_decimal,
    normalize_currency_code,
    quantize_inr,
    quantize_rate,
)
from app.modules.pricing.models import Offer, PriceHistory
from app.modules.specifications.models import SourceProvenance

HEARTBEAT_INTERVAL = timedelta(hours=6)
GAP_THRESHOLD = timedelta(hours=48)
MIN_TREND_DISTINCT_DAYS = 3
MIN_TREND_SPAN = timedelta(days=7)
TREND_DELTA_THRESHOLD = Decimal("0.03")
DOWNSAMPLE_THRESHOLD = 500
MAX_LINEAGE_DEPTH = 64
HISTORY_NORMALIZATION_VERSION = "v2_4cc"

_VALID_TAX_STATUSES = frozenset({"included", "excluded", "unknown"})
_VALID_CONDITIONS = frozenset({"new", "refurbished", "used"})
_VALID_PRICE_STATES = frozenset({"live", "cached", "community_verified", "unavailable"})
_VALID_FRESHNESS_TIERS = frozenset(
    {"live_lt_15m", "recent_24h", "aging_7d", "stale_gt_7d", "unavailable"}
)
_PCT_INT_QUANT = Decimal("1")
_HUNDRED = Decimal("100")
_TWO = Decimal("2")

TrendDirection = Literal["falling", "rising", "stable"]
EffectiveStatus = Literal["active", "corrected", "retracted", "retraction"]


class PriceHistoryValidationError(ValueError):
    """Raised when a price history observation, correction, or retraction fails validation."""


class PriceHistoryNotFoundError(LookupError):
    """Raised when a referenced price_history record does not exist."""


class PriceHistoryConflictError(RuntimeError):
    """Raised when a price_history record has already been superseded or conflicts."""


class PriceHistoryCycleError(ValueError):
    """Raised when correction/retraction lineage would introduce a cycle or exceed max depth."""


@dataclass(frozen=True)
class PriceObservationInput:
    variant_id: uuid.UUID
    seller_id: uuid.UUID
    provenance_id: uuid.UUID
    amount: Decimal
    product_url: str
    observed_at: datetime
    shipping_charge: Decimal | None = None
    currency: str = "INR"
    availability: str = "unknown"
    price_state: str = "cached"
    freshness_tier: str = "recent_24h"
    item_condition: str = "new"
    mrp: Decimal | None = None
    other_charges: Decimal = Decimal("0.00")
    provider_response_ref: str | None = None
    normalization_version: str = HISTORY_NORMALIZATION_VERSION
    native_amount: Decimal | None = None
    native_currency: str | None = None
    fx_rate_to_inr: Decimal | None = None
    fx_observed_at: datetime | None = None
    tax_status: str = "unknown"
    is_anomaly_flagged: bool = False
    is_expired: bool = False


@dataclass(frozen=True)
class RecordObservationResult:
    history_id: uuid.UUID | None
    recorded: bool
    reason: str


@dataclass(frozen=True)
class ComputedPricePoint:
    id: uuid.UUID
    observed_at: datetime
    record_kind: str
    effective_status: EffectiveStatus
    supersedes_history_id: uuid.UUID | None
    superseded_by_id: uuid.UUID | None
    amount_inr: Decimal
    mrp_inr: Decimal | None
    native_amount: Decimal | None
    native_currency: str | None
    fx_rate_to_inr: Decimal | None
    fx_observed_at: datetime | None
    shipping_charge_inr: Decimal | None
    other_charges_inr: Decimal
    tax_status: str
    availability: str
    price_state: str
    freshness_tier: str
    source_type: str
    seller_id: uuid.UUID
    provenance_id: uuid.UUID
    normalization_version: str
    gap_after: bool = False


@dataclass(frozen=True)
class ComputedHistorySummary:
    observation_count: int
    distinct_days: int
    first_observed_at: datetime | None
    last_observed_at: datetime | None
    min_observed_inr: Decimal | None
    max_observed_inr: Decimal | None
    median_observed_inr: Decimal | None
    trend_direction: TrendDirection | None
    price_percentile: int | None
    insufficient_data_reason: str | None


@dataclass(frozen=True)
class PriceHistoryAnalyticsResult:
    series: list[ComputedPricePoint]
    total_series_points: int
    summary: ComputedHistorySummary
    has_sufficient_data: bool
    downsampled: bool
    gap_notice: str | None
    notices: list[str]


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _validate_inr_amount(
    value: Decimal,
    field_name: str,
    *,
    allow_zero: bool = True,
) -> Decimal:
    try:
        checked = ensure_finite_decimal(
            value, field_name, allow_zero=allow_zero, max_value=MAX_INR_AMOUNT
        )
        return quantize_inr(checked, allow_zero=allow_zero)
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise PriceHistoryValidationError(f"Invalid {field_name}: {exc}") from exc


def _validate_optional_inr(
    value: Decimal | None,
    field_name: str,
    *,
    allow_zero: bool = True,
) -> Decimal | None:
    if value is None:
        return None
    return _validate_inr_amount(value, field_name, allow_zero=allow_zero)


def _validate_optional_fx_rate(value: Decimal | None) -> Decimal | None:
    if value is None:
        return None
    try:
        return quantize_rate(value)
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise PriceHistoryValidationError(f"Invalid fx_rate_to_inr: {exc}") from exc


def _validate_currency(code: str, field_name: str) -> str:
    try:
        return normalize_currency_code(code)
    except (TypeError, ValueError) as exc:
        raise PriceHistoryValidationError(f"Invalid {field_name}: {exc}") from exc


def _is_community_bucket(source_type: str | None, price_state: str) -> bool:
    """Determine source isolation bucket from authoritative provenance when available."""
    if source_type is not None:
        return source_type == "community_verified"
    return price_state == "community_verified"


def compute_observation_dedup_hash(
    *,
    variant_id: uuid.UUID,
    seller_id: uuid.UUID,
    provenance_id: uuid.UUID,
    amount: Decimal,
    shipping_charge: Decimal | None,
    availability: str,
    item_condition: str,
    tax_status: str,
    observed_at: datetime,
    other_charges: Decimal = Decimal("0.00"),
    mrp: Decimal | None = None,
    native_amount: Decimal | None = None,
    native_currency: str | None = None,
    fx_rate_to_inr: Decimal | None = None,
    prior_history_id: uuid.UUID | None = None,
    record_kind: str = "observation",
    supersedes_history_id: uuid.UUID | None = None,
) -> str:
    """Compute deterministic SHA-256 dedup hash over all 9 tracked fields per UTC minute bucket."""
    amount_q = _validate_inr_amount(amount, "amount", allow_zero=True)
    native_amt_q = _validate_optional_inr(native_amount, "native_amount", allow_zero=True)
    native_ccy_norm = (
        _validate_currency(native_currency, "native_currency") if native_currency is not None else None
    )
    fx_rate_q = _validate_optional_fx_rate(fx_rate_to_inr)
    ship_q = _validate_optional_inr(shipping_charge, "shipping_charge", allow_zero=True)
    other_q = _validate_inr_amount(other_charges, "other_charges", allow_zero=True)
    mrp_q = _validate_optional_inr(mrp, "mrp", allow_zero=True)

    native_amt_str = "NULL" if native_amt_q is None else str(native_amt_q)
    native_ccy_str = "NULL" if native_ccy_norm is None else native_ccy_norm
    fx_rate_str = "NULL" if fx_rate_q is None else str(fx_rate_q)
    ship_str = "NULL" if ship_q is None else str(ship_q)
    mrp_str = "NULL" if mrp_q is None else str(mrp_q)
    prior_tag = "NONE" if prior_history_id is None else str(prior_history_id)
    observed_minute = _ensure_utc(observed_at).strftime("%Y-%m-%dT%H:%M")

    base = (
        f"{variant_id}|{seller_id}|{provenance_id}|{amount_q}|{native_amt_str}|"
        f"{native_ccy_str}|{fx_rate_str}|{ship_str}|{other_q}|{mrp_str}|"
        f"{availability}|{item_condition}|{tax_status}|{observed_minute}|{prior_tag}"
    )
    payload = f"{record_kind}|{supersedes_history_id}|{base}" if record_kind != "observation" else base
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _observations_match(existing: PriceHistory, incoming: _ValidatedObs) -> bool:
    """Return True if all 9 tracked price/FX/availability/tax fields match identically."""
    existing_ccy = existing.native_currency.strip().upper() if existing.native_currency else None
    incoming_ccy = incoming.native_currency.strip().upper() if incoming.native_currency else None
    return (
        existing.amount == incoming.amount
        and existing.native_amount == incoming.native_amount
        and existing_ccy == incoming_ccy
        and existing.fx_rate_to_inr == incoming.fx_rate_to_inr
        and existing.shipping_charge == incoming.shipping_charge
        and existing.other_charges == incoming.other_charges
        and existing.mrp == incoming.mrp
        and existing.tax_status == incoming.tax_status
        and existing.availability == incoming.availability
    )


@dataclass(frozen=True)
class _ValidatedObs:
    amount: Decimal
    shipping_charge: Decimal | None
    other_charges: Decimal
    mrp: Decimal | None
    native_amount: Decimal | None
    currency: str
    native_currency: str | None
    fx_rate_to_inr: Decimal | None
    fx_observed_at: datetime | None
    tax_status: str
    item_condition: str
    price_state: str
    freshness_tier: str
    availability: str
    observed_at: datetime


def _validate_observation_input(payload: PriceObservationInput) -> _ValidatedObs:
    if payload.tax_status not in _VALID_TAX_STATUSES:
        raise PriceHistoryValidationError(f"Invalid tax_status: {payload.tax_status!r}")
    if payload.item_condition not in _VALID_CONDITIONS:
        raise PriceHistoryValidationError(f"Invalid item_condition: {payload.item_condition!r}")
    if payload.price_state not in _VALID_PRICE_STATES:
        raise PriceHistoryValidationError(f"Invalid price_state: {payload.price_state!r}")
    if payload.freshness_tier not in _VALID_FRESHNESS_TIERS:
        raise PriceHistoryValidationError(f"Invalid freshness_tier: {payload.freshness_tier!r}")
    clean_url = payload.product_url.strip()
    if not clean_url:
        raise PriceHistoryValidationError("product_url cannot be empty.")

    amount_q = _validate_inr_amount(payload.amount, "amount", allow_zero=True)
    ship_q = _validate_optional_inr(payload.shipping_charge, "shipping_charge", allow_zero=True)
    other_q = _validate_inr_amount(payload.other_charges, "other_charges", allow_zero=True)
    mrp_q = _validate_optional_inr(payload.mrp, "mrp", allow_zero=True)
    native_q = _validate_optional_inr(payload.native_amount, "native_amount", allow_zero=True)
    fx_rate_q = _validate_optional_fx_rate(payload.fx_rate_to_inr)
    currency = _validate_currency(payload.currency, "currency")
    native_currency = (
        _validate_currency(payload.native_currency, "native_currency")
        if payload.native_currency is not None
        else None
    )
    obs_at = _ensure_utc(payload.observed_at)
    fx_obs_at = _ensure_utc(payload.fx_observed_at) if payload.fx_observed_at is not None else None
    avail = payload.availability.strip() if payload.availability else "unknown"
    if len(avail) > 32:
        raise PriceHistoryValidationError("availability exceeds maximum length of 32.")

    return _ValidatedObs(
        amount=amount_q,
        shipping_charge=ship_q,
        other_charges=other_q,
        mrp=mrp_q,
        native_amount=native_q,
        currency=currency,
        native_currency=native_currency,
        fx_rate_to_inr=fx_rate_q,
        fx_observed_at=fx_obs_at,
        tax_status=payload.tax_status,
        item_condition=payload.item_condition,
        price_state=payload.price_state,
        freshness_tier=payload.freshness_tier,
        availability=avail,
        observed_at=obs_at,
    )


async def _get_latest_effective_observation(
    db: AsyncSession,
    *,
    variant_id: uuid.UUID,
    seller_id: uuid.UUID,
    item_condition: str,
    is_community: bool,
) -> PriceHistory | None:
    """Return latest non-superseded, non-retraction row for (variant, seller, condition, bucket)."""
    child = aliased(PriceHistory)
    is_superseded = exists(select(1).where(child.supersedes_history_id == PriceHistory.id))
    source_filter = (
        SourceProvenance.source_type == "community_verified"
        if is_community
        else SourceProvenance.source_type != "community_verified"
    )
    stmt = (
        select(PriceHistory)
        .join(SourceProvenance, PriceHistory.provenance_id == SourceProvenance.id)
        .where(
            and_(
                PriceHistory.variant_id == variant_id,
                PriceHistory.seller_id == seller_id,
                PriceHistory.item_condition == item_condition,
                PriceHistory.record_kind != "retraction",
                ~is_superseded,
                source_filter,
            )
        )
        .order_by(PriceHistory.observed_at.desc(), PriceHistory.id.desc())
        .limit(1)
    )
    return (await db.execute(stmt)).scalar_one_or_none()


async def record_price_observation(
    db: AsyncSession,
    payload: PriceObservationInput,
) -> RecordObservationResult:
    """Append an observation to `price_history` iff eligible, changed, or >= 6h heartbeat."""
    if payload.is_anomaly_flagged:
        return RecordObservationResult(history_id=None, recorded=False, reason="anomaly_flagged")
    if payload.is_expired:
        return RecordObservationResult(history_id=None, recorded=False, reason="expired")
    if payload.price_state == "unavailable":
        return RecordObservationResult(history_id=None, recorded=False, reason="unavailable")

    validated = _validate_observation_input(payload)

    # CC-01: Partition locks and heartbeat lookup by authoritative source bucket.
    prov_source_type = (
        await db.execute(
            select(SourceProvenance.source_type).where(SourceProvenance.id == payload.provenance_id)
        )
    ).scalar_one_or_none()
    is_community = _is_community_bucket(prov_source_type, validated.price_state)
    bucket = "community" if is_community else "official"

    # Serialize concurrent observation writers per (variant, seller, condition, bucket).
    await pricing_repo.acquire_advisory_xact_lock(
        db,
        "price_history_obs",
        str(payload.variant_id),
        str(payload.seller_id),
        validated.item_condition,
        bucket,
    )

    last = await _get_latest_effective_observation(
        db,
        variant_id=payload.variant_id,
        seller_id=payload.seller_id,
        item_condition=validated.item_condition,
        is_community=is_community,
    )

    if last is None:
        reason = "first_observation"
    elif not _observations_match(last, validated):
        reason = "field_changed"
    elif (validated.observed_at - _ensure_utc(last.observed_at)) >= HEARTBEAT_INTERVAL:
        reason = "heartbeat_6h"
    else:
        return RecordObservationResult(
            history_id=None,
            recorded=False,
            reason="unchanged_within_heartbeat",
        )

    # CC-02: Tag forward transitions with prior_history_id so A->B->A in the same minute is preserved,
    # while out-of-order retries (observed_at < last.observed_at) remain deduplicated by PostgreSQL.
    prior_for_hash = (
        last.id if (last is not None and validated.observed_at >= _ensure_utc(last.observed_at)) else None
    )

    dedup_hash = compute_observation_dedup_hash(
        variant_id=payload.variant_id,
        seller_id=payload.seller_id,
        provenance_id=payload.provenance_id,
        amount=validated.amount,
        shipping_charge=validated.shipping_charge,
        other_charges=validated.other_charges,
        mrp=validated.mrp,
        native_amount=validated.native_amount,
        native_currency=validated.native_currency,
        fx_rate_to_inr=validated.fx_rate_to_inr,
        availability=validated.availability,
        item_condition=validated.item_condition,
        tax_status=validated.tax_status,
        observed_at=validated.observed_at,
        prior_history_id=prior_for_hash,
        record_kind="observation",
    )

    new_id = new_uuid7()
    stmt = (
        pg_insert(PriceHistory)
        .values(
            id=new_id,
            variant_id=payload.variant_id,
            seller_id=payload.seller_id,
            provenance_id=payload.provenance_id,
            amount=validated.amount,
            shipping_charge=validated.shipping_charge,
            currency=validated.currency,
            availability=validated.availability,
            price_state=validated.price_state,
            freshness_tier=validated.freshness_tier,
            product_url=payload.product_url.strip(),
            observed_at=validated.observed_at,
            item_condition=validated.item_condition,
            mrp=validated.mrp,
            other_charges=validated.other_charges,
            provider_response_ref=(
                payload.provider_response_ref[:255] if payload.provider_response_ref else None
            ),
            normalization_version=payload.normalization_version[:32],
            observation_dedup_hash=dedup_hash,
            record_kind="observation",
            supersedes_history_id=None,
            native_amount=validated.native_amount,
            native_currency=validated.native_currency,
            fx_rate_to_inr=validated.fx_rate_to_inr,
            fx_observed_at=validated.fx_observed_at,
            tax_status=validated.tax_status,
        )
        .on_conflict_do_nothing(
            index_elements=["variant_id", "seller_id", "observation_dedup_hash"],
            index_where=PriceHistory.observation_dedup_hash.is_not(None),
        )
        .returning(PriceHistory.id)
    )
    inserted_id = (await db.execute(stmt)).scalar_one_or_none()
    if inserted_id is None:
        return RecordObservationResult(history_id=None, recorded=False, reason="duplicate_hash")
    return RecordObservationResult(history_id=inserted_id, recorded=True, reason=reason)


async def record_price_observation_from_offer(
    db: AsyncSession,
    offer: Offer,
    *,
    is_expired: bool = False,
) -> RecordObservationResult:
    """Record an append-only history point from a flushed Offer within the same transaction."""
    obs = PriceObservationInput(
        variant_id=offer.variant_id,
        seller_id=offer.seller_id,
        provenance_id=offer.provenance_id,
        amount=offer.current_price,
        shipping_charge=offer.shipping_charge,
        currency=offer.currency,
        availability=offer.availability,
        price_state=offer.price_state,
        freshness_tier=offer.freshness_tier,
        product_url=offer.seller_url,
        observed_at=offer.last_verified_at,
        item_condition=offer.item_condition,
        mrp=offer.mrp,
        other_charges=offer.other_charges,
        provider_response_ref=offer.provider_offer_ref,
        normalization_version=HISTORY_NORMALIZATION_VERSION,
        native_amount=offer.native_price,
        native_currency=offer.native_currency,
        fx_rate_to_inr=offer.fx_rate_to_inr,
        fx_observed_at=offer.fx_observed_at,
        tax_status=offer.tax_status,
        is_anomaly_flagged=bool(offer.anomaly_flagged),
        is_expired=is_expired,
    )
    return await record_price_observation(db, obs)


async def validate_lineage_chain(
    db: AsyncSession,
    start_id: uuid.UUID,
    *,
    max_depth: int = MAX_LINEAGE_DEPTH,
    candidate_child_id: uuid.UUID | None = None,
) -> list[PriceHistory]:
    """Walk `supersedes_history_id` ancestors verifying acyclicity and bounded depth."""
    if candidate_child_id is not None and candidate_child_id == start_id:
        raise PriceHistoryCycleError("A history record cannot supersede itself.")

    visited: set[uuid.UUID] = set()
    if candidate_child_id is not None:
        visited.add(candidate_child_id)

    chain: list[PriceHistory] = []
    expected_identity: tuple[uuid.UUID, uuid.UUID, str] | None = None
    current_id: uuid.UUID | None = start_id
    while current_id is not None:
        if current_id in visited:
            raise PriceHistoryCycleError(
                f"Cyclic lineage detected involving price_history id {current_id}."
            )
        if len(chain) >= max_depth:
            raise PriceHistoryCycleError(
                f"Lineage chain exceeds maximum allowed depth of {max_depth}."
            )
        visited.add(current_id)
        row = (
            await db.execute(select(PriceHistory).where(PriceHistory.id == current_id))
        ).scalar_one_or_none()
        if row is None:
            raise PriceHistoryNotFoundError(f"Referenced price_history row {current_id} not found.")
        row_identity = (row.variant_id, row.seller_id, row.item_condition)
        if expected_identity is None:
            expected_identity = row_identity
        elif row_identity != expected_identity:
            raise PriceHistoryValidationError(
                "Lineage chain crosses variant, seller, or item_condition boundary."
            )
        chain.append(row)
        current_id = row.supersedes_history_id
    return chain


async def _lock_and_validate_supersede_target(
    db: AsyncSession,
    target_history_id: uuid.UUID,
    *,
    candidate_child_id: uuid.UUID,
) -> tuple[PriceHistory, str]:
    """Lock target row, serialize lineage per (variant, seller), and reject invalid targets."""
    target = (
        await db.execute(
            select(PriceHistory).where(PriceHistory.id == target_history_id).with_for_update()
        )
    ).scalar_one_or_none()
    if target is None:
        raise PriceHistoryNotFoundError(f"Price history record {target_history_id} not found.")

    await pricing_repo.acquire_advisory_xact_lock(
        db,
        "price_history_lineage",
        str(target.variant_id),
        str(target.seller_id),
    )

    if target.record_kind == "retraction":
        raise PriceHistoryValidationError("Cannot correct or retract a retraction record.")

    existing_child = (
        await db.execute(
            select(PriceHistory.id, PriceHistory.record_kind)
            .where(PriceHistory.supersedes_history_id == target.id)
            .limit(1)
        )
    ).first()
    if existing_child is not None:
        raise PriceHistoryConflictError(
            f"Price history record {target.id} is already superseded by {existing_child[0]} "
            f"({existing_child[1]})."
        )

    await validate_lineage_chain(
        db,
        target.id,
        max_depth=MAX_LINEAGE_DEPTH,
        candidate_child_id=candidate_child_id,
    )

    prov_source_type = (
        await db.execute(
            select(SourceProvenance.source_type).where(SourceProvenance.id == target.provenance_id)
        )
    ).scalar_one_or_none()
    return target, str(prov_source_type or "admin_curated")


async def append_history_correction(
    db: AsyncSession,
    *,
    target_history_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    amount_inr: Decimal,
    reason: str,
    shipping_charge_inr: Decimal | None = None,
    preserve_shipping: bool = False,
    other_charges_inr: Decimal | None = None,
    mrp_inr: Decimal | None = None,
    preserve_mrp: bool = False,
    tax_status: str | None = None,
    availability: str | None = None,
    observed_at: datetime | None = None,
    native_amount: Decimal | None = None,
    native_currency: str | None = None,
    fx_rate_to_inr: Decimal | None = None,
    fx_observed_at: datetime | None = None,
    clear_fx: bool = False,
    client_ip: str | None = None,
) -> PriceHistory:
    """Append an immutable `record_kind='correction'` row superseding `target_history_id`."""
    clean_reason = sanitize_text(reason, max_len=500)
    if len(clean_reason) < 3:
        raise PriceHistoryValidationError("Correction reason must be at least 3 characters.")

    new_id = new_uuid7()
    target, source_type = await _lock_and_validate_supersede_target(
        db,
        target_history_id,
        candidate_child_id=new_id,
    )

    corr_amount = _validate_inr_amount(amount_inr, "amount_inr", allow_zero=True)
    corr_ship = (
        target.shipping_charge
        if preserve_shipping
        else _validate_optional_inr(shipping_charge_inr, "shipping_charge_inr", allow_zero=True)
    )
    corr_other = (
        target.other_charges
        if other_charges_inr is None
        else _validate_inr_amount(other_charges_inr, "other_charges_inr", allow_zero=True)
    )
    corr_mrp = (
        target.mrp
        if preserve_mrp
        else _validate_optional_inr(mrp_inr, "mrp_inr", allow_zero=True)
    )
    corr_tax = target.tax_status if tax_status is None else tax_status
    if corr_tax not in _VALID_TAX_STATUSES:
        raise PriceHistoryValidationError(f"Invalid tax_status: {corr_tax!r}")
    corr_avail = target.availability if availability is None else availability.strip()
    if not corr_avail or len(corr_avail) > 32:
        raise PriceHistoryValidationError("availability must be between 1 and 32 characters.")
    corr_obs_at = _ensure_utc(target.observed_at if observed_at is None else observed_at)

    # CC-03: Enforce strict FX metadata coherence BEFORE creating any SourceProvenance row.
    target_ccy = target.native_currency.strip().upper() if target.native_currency else None
    corr_native_amt: Decimal | None
    corr_native_ccy: str | None
    corr_fx_rate: Decimal | None
    corr_fx_obs: datetime | None

    if clear_fx:
        if native_amount is not None or fx_rate_to_inr is not None or fx_observed_at is not None:
            raise PriceHistoryValidationError(
                "Cannot supply native_amount, fx_rate_to_inr, or fx_observed_at when clear_fx=True."
            )
        if native_currency is not None and _validate_currency(native_currency, "native_currency") != "INR":
            raise PriceHistoryValidationError(
                "Cannot supply a non-INR native_currency when clear_fx=True."
            )
        corr_native_amt = None
        corr_native_ccy = None
        corr_fx_rate = None
        corr_fx_obs = None
    else:
        eff_native_ccy = (
            target_ccy if native_currency is None else _validate_currency(native_currency, "native_currency")
        )
        if eff_native_ccy == "INR":
            if fx_rate_to_inr is not None or fx_observed_at is not None:
                raise PriceHistoryValidationError(
                    "INR corrections cannot carry fx_rate_to_inr or fx_observed_at."
                )
            corr_native_ccy = "INR"
            corr_fx_rate = None
            corr_fx_obs = None
            if native_amount is not None:
                checked_native = _validate_inr_amount(native_amount, "native_amount", allow_zero=True)
                if checked_native != corr_amount:
                    raise PriceHistoryValidationError(
                        "For INR corrections, native_amount must equal amount_inr."
                    )
                corr_native_amt = checked_native
            else:
                corr_native_amt = corr_amount
        elif eff_native_ccy is not None:
            if (
                (corr_amount != target.amount or eff_native_ccy != target_ccy)
                and native_amount is None
                and fx_rate_to_inr is None
            ):
                raise PriceHistoryValidationError(
                    "Updating amount_inr or native_currency on a non-INR observation requires explicit "
                    "coherent native_amount/fx_rate_to_inr, or switching to native_currency='INR' / "
                    "clear_fx=True."
                )
            corr_native_ccy = eff_native_ccy
            corr_native_amt = (
                target.native_amount
                if native_amount is None
                else _validate_inr_amount(native_amount, "native_amount", allow_zero=True)
            )
            corr_fx_rate = (
                target.fx_rate_to_inr
                if fx_rate_to_inr is None
                else _validate_optional_fx_rate(fx_rate_to_inr)
            )
            corr_fx_obs = (
                target.fx_observed_at if fx_observed_at is None else _ensure_utc(fx_observed_at)
            )
            if corr_native_amt is None or corr_fx_rate is None:
                raise PriceHistoryValidationError(
                    "Non-INR corrections require both native_amount and fx_rate_to_inr."
                )
            try:
                expected_inr = quantize_inr(corr_native_amt * corr_fx_rate)
            except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
                raise PriceHistoryValidationError(f"FX conversion overflow or error: {exc}") from exc
            if expected_inr != corr_amount:
                raise PriceHistoryValidationError(
                    f"Contradictory FX values: {corr_native_amt} {corr_native_ccy} * {corr_fx_rate} "
                    f"= {expected_inr} INR != amount_inr ({corr_amount} INR)."
                )
        else:
            if native_amount is not None or fx_rate_to_inr is not None or fx_observed_at is not None:
                raise PriceHistoryValidationError(
                    "native_currency is required when specifying native_amount, fx_rate_to_inr, "
                    "or fx_observed_at."
                )
            corr_native_amt = None
            corr_native_ccy = None
            corr_fx_rate = None
            corr_fx_obs = None

    now = datetime.now(UTC)
    prov = SourceProvenance(
        source_type=source_type,
        provider_name="admin_history_correction",
        external_ref=str(actor_user_id),
        source_url=target.product_url,
        fetched_at=now,
        normalization_version=HISTORY_NORMALIZATION_VERSION,
    )
    db.add(prov)
    await db.flush()

    dedup_hash = compute_observation_dedup_hash(
        variant_id=target.variant_id,
        seller_id=target.seller_id,
        provenance_id=prov.id,
        amount=corr_amount,
        shipping_charge=corr_ship,
        other_charges=corr_other,
        mrp=corr_mrp,
        native_amount=corr_native_amt,
        native_currency=corr_native_ccy,
        fx_rate_to_inr=corr_fx_rate,
        availability=corr_avail,
        item_condition=target.item_condition,
        tax_status=corr_tax,
        observed_at=corr_obs_at,
        record_kind="correction",
        supersedes_history_id=target.id,
    )

    stmt = (
        pg_insert(PriceHistory)
        .values(
            id=new_id,
            variant_id=target.variant_id,
            seller_id=target.seller_id,
            provenance_id=prov.id,
            amount=corr_amount,
            shipping_charge=corr_ship,
            currency="INR",
            availability=corr_avail,
            price_state=target.price_state,
            freshness_tier=target.freshness_tier,
            product_url=target.product_url,
            observed_at=corr_obs_at,
            item_condition=target.item_condition,
            mrp=corr_mrp,
            other_charges=corr_other,
            provider_response_ref=target.provider_response_ref,
            normalization_version=HISTORY_NORMALIZATION_VERSION,
            observation_dedup_hash=dedup_hash,
            record_kind="correction",
            supersedes_history_id=target.id,
            native_amount=corr_native_amt,
            native_currency=corr_native_ccy,
            fx_rate_to_inr=corr_fx_rate,
            fx_observed_at=corr_fx_obs,
            tax_status=corr_tax,
        )
        .on_conflict_do_nothing(
            index_elements=["variant_id", "seller_id", "observation_dedup_hash"],
            index_where=PriceHistory.observation_dedup_hash.is_not(None),
        )
        .returning(PriceHistory.id)
    )
    inserted_id = (await db.execute(stmt)).scalar_one_or_none()
    if inserted_id is None:
        raise PriceHistoryConflictError("Duplicate correction record.")

    created = (
        await db.execute(select(PriceHistory).where(PriceHistory.id == inserted_id))
    ).scalar_one()

    db.add(
        AuditLog(
            actor_user_id=actor_user_id,
            action="pricing.history_corrected",
            resource_type="price_history",
            resource_id=str(created.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "target_history_id": str(target.id),
                "variant_id": str(target.variant_id),
                "seller_id": str(target.seller_id),
                "old_amount_inr": str(target.amount),
                "new_amount_inr": str(corr_amount),
                "reason": clean_reason,
            },
        )
    )
    await db.flush()
    return created


async def append_history_retraction(
    db: AsyncSession,
    *,
    target_history_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    reason: str,
    client_ip: str | None = None,
) -> PriceHistory:
    """Append an immutable `record_kind='retraction'` marker superseding `target_history_id`."""
    clean_reason = sanitize_text(reason, max_len=500)
    if len(clean_reason) < 3:
        raise PriceHistoryValidationError("Retraction reason must be at least 3 characters.")

    new_id = new_uuid7()
    target, source_type = await _lock_and_validate_supersede_target(
        db,
        target_history_id,
        candidate_child_id=new_id,
    )

    now = datetime.now(UTC)
    prov = SourceProvenance(
        source_type=source_type,
        provider_name="admin_history_retraction",
        external_ref=str(actor_user_id),
        source_url=target.product_url,
        fetched_at=now,
        normalization_version=HISTORY_NORMALIZATION_VERSION,
    )
    db.add(prov)
    await db.flush()

    dedup_hash = compute_observation_dedup_hash(
        variant_id=target.variant_id,
        seller_id=target.seller_id,
        provenance_id=prov.id,
        amount=target.amount,
        shipping_charge=target.shipping_charge,
        other_charges=target.other_charges,
        mrp=target.mrp,
        native_amount=target.native_amount,
        native_currency=target.native_currency,
        fx_rate_to_inr=target.fx_rate_to_inr,
        availability=target.availability,
        item_condition=target.item_condition,
        tax_status=target.tax_status,
        observed_at=target.observed_at,
        record_kind="retraction",
        supersedes_history_id=target.id,
    )

    stmt = (
        pg_insert(PriceHistory)
        .values(
            id=new_id,
            variant_id=target.variant_id,
            seller_id=target.seller_id,
            provenance_id=prov.id,
            amount=target.amount,
            shipping_charge=target.shipping_charge,
            currency=target.currency,
            availability=target.availability,
            price_state=target.price_state,
            freshness_tier=target.freshness_tier,
            product_url=target.product_url,
            observed_at=target.observed_at,
            item_condition=target.item_condition,
            mrp=target.mrp,
            other_charges=target.other_charges,
            provider_response_ref=target.provider_response_ref,
            normalization_version=HISTORY_NORMALIZATION_VERSION,
            observation_dedup_hash=dedup_hash,
            record_kind="retraction",
            supersedes_history_id=target.id,
            native_amount=target.native_amount,
            native_currency=target.native_currency,
            fx_rate_to_inr=target.fx_rate_to_inr,
            fx_observed_at=target.fx_observed_at,
            tax_status=target.tax_status,
        )
        .on_conflict_do_nothing(
            index_elements=["variant_id", "seller_id", "observation_dedup_hash"],
            index_where=PriceHistory.observation_dedup_hash.is_not(None),
        )
        .returning(PriceHistory.id)
    )
    inserted_id = (await db.execute(stmt)).scalar_one_or_none()
    if inserted_id is None:
        raise PriceHistoryConflictError("Duplicate retraction record.")

    created = (
        await db.execute(select(PriceHistory).where(PriceHistory.id == inserted_id))
    ).scalar_one()

    db.add(
        AuditLog(
            actor_user_id=actor_user_id,
            action="pricing.history_retracted",
            resource_type="price_history",
            resource_id=str(created.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "target_history_id": str(target.id),
                "variant_id": str(target.variant_id),
                "seller_id": str(target.seller_id),
                "retracted_amount_inr": str(target.amount),
                "reason": clean_reason,
            },
        )
    )
    await db.flush()
    return created


def _decimal_median(values: list[Decimal]) -> Decimal:
    ordered = sorted(values)
    n = len(ordered)
    mid = n // 2
    if n % 2 == 1:
        return quantize_inr(ordered[mid])
    return quantize_inr((ordered[mid - 1] + ordered[mid]) / _TWO)


def _mark_gaps(points: list[ComputedPricePoint]) -> tuple[list[ComputedPricePoint], bool]:
    if len(points) < 2:
        return points, False
    result: list[ComputedPricePoint] = []
    has_gap = False
    for idx, pt in enumerate(points):
        gap = False
        if idx + 1 < len(points):
            diff = _ensure_utc(points[idx + 1].observed_at) - _ensure_utc(pt.observed_at)
            if diff > GAP_THRESHOLD:
                gap = True
                has_gap = True
        if gap != pt.gap_after:
            result.append(
                ComputedPricePoint(
                    id=pt.id,
                    observed_at=pt.observed_at,
                    record_kind=pt.record_kind,
                    effective_status=pt.effective_status,
                    supersedes_history_id=pt.supersedes_history_id,
                    superseded_by_id=pt.superseded_by_id,
                    amount_inr=pt.amount_inr,
                    mrp_inr=pt.mrp_inr,
                    native_amount=pt.native_amount,
                    native_currency=pt.native_currency,
                    fx_rate_to_inr=pt.fx_rate_to_inr,
                    fx_observed_at=pt.fx_observed_at,
                    shipping_charge_inr=pt.shipping_charge_inr,
                    other_charges_inr=pt.other_charges_inr,
                    tax_status=pt.tax_status,
                    availability=pt.availability,
                    price_state=pt.price_state,
                    freshness_tier=pt.freshness_tier,
                    source_type=pt.source_type,
                    seller_id=pt.seller_id,
                    provenance_id=pt.provenance_id,
                    normalization_version=pt.normalization_version,
                    gap_after=gap,
                )
            )
        else:
            result.append(pt)
    return result, has_gap


def _downsample_daily_min_max(points: list[ComputedPricePoint]) -> list[ComputedPricePoint]:
    """Preserve genuine daily min and max observations without smoothing spikes or dips."""
    by_day: dict[str, list[ComputedPricePoint]] = {}
    for pt in points:
        day_key = _ensure_utc(pt.observed_at).date().isoformat()
        by_day.setdefault(day_key, []).append(pt)

    kept: list[ComputedPricePoint] = []
    for day_key in sorted(by_day):
        day_pts = by_day[day_key]
        min_pt = min(day_pts, key=lambda p: (p.amount_inr, _ensure_utc(p.observed_at), str(p.id)))
        max_pt = min(day_pts, key=lambda p: (-p.amount_inr, _ensure_utc(p.observed_at), str(p.id)))
        if min_pt.id == max_pt.id:
            kept.append(min_pt)
        else:
            pair = sorted(
                (min_pt, max_pt),
                key=lambda p: (_ensure_utc(p.observed_at), str(p.id)),
            )
            kept.extend(pair)
    return kept


def compute_price_history_analytics(
    rows: list[tuple[PriceHistory, str]],
    superseding_edges: list[tuple[uuid.UUID, uuid.UUID, str]],
    *,
    source_type_filter: str | None = None,
    include_superseded: bool = False,
    page: int = 1,
    page_size: int = DOWNSAMPLE_THRESHOLD,
) -> PriceHistoryAnalyticsResult:
    """Resolve immutable lineage across window boundaries and compute honest trend analytics."""
    # Map target_id -> (superseding_child_id, child_record_kind)
    superseded_by: dict[uuid.UUID, tuple[uuid.UUID, str]] = {}
    for target_id, child_id, child_kind in superseding_edges:
        superseded_by[target_id] = (child_id, child_kind)

    ordered_rows = sorted(
        rows,
        key=lambda pair: (_ensure_utc(pair[0].observed_at), str(pair[0].id)),
    )

    notices: list[str] = []
    all_points: list[ComputedPricePoint] = []
    community_excluded = False

    for hist, src_type in ordered_rows:
        child_info = superseded_by.get(hist.id)
        if hist.record_kind == "retraction":
            eff_status: EffectiveStatus = "retraction"
            sup_by_id: uuid.UUID | None = None
        elif child_info is not None:
            sup_by_id = child_info[0]
            eff_status = "retracted" if child_info[1] == "retraction" else "corrected"
        else:
            sup_by_id = None
            eff_status = "active"

        if source_type_filter is not None:
            if src_type != source_type_filter:
                continue
        elif src_type == "community_verified":
            if eff_status == "active":
                community_excluded = True
            continue

        all_points.append(
            ComputedPricePoint(
                id=hist.id,
                observed_at=_ensure_utc(hist.observed_at),
                record_kind=hist.record_kind,
                effective_status=eff_status,
                supersedes_history_id=hist.supersedes_history_id,
                superseded_by_id=sup_by_id,
                amount_inr=quantize_inr(hist.amount),
                mrp_inr=quantize_inr(hist.mrp) if hist.mrp is not None else None,
                native_amount=(
                    quantize_inr(hist.native_amount) if hist.native_amount is not None else None
                ),
                native_currency=hist.native_currency,
                fx_rate_to_inr=hist.fx_rate_to_inr,
                fx_observed_at=(
                    _ensure_utc(hist.fx_observed_at) if hist.fx_observed_at is not None else None
                ),
                shipping_charge_inr=(
                    quantize_inr(hist.shipping_charge) if hist.shipping_charge is not None else None
                ),
                other_charges_inr=quantize_inr(hist.other_charges),
                tax_status=hist.tax_status,
                availability=hist.availability,
                price_state=hist.price_state,
                freshness_tier=hist.freshness_tier,
                source_type=src_type,
                seller_id=hist.seller_id,
                provenance_id=hist.provenance_id,
                normalization_version=hist.normalization_version,
                gap_after=False,
            )
        )

    if community_excluded:
        notices.append(
            "Community-verified observations are excluded from the default official price series "
            "and summary statistics. Pass source_type=community_verified to view them separately."
        )

    effective_points = [pt for pt in all_points if pt.effective_status == "active"]
    obs_count = len(effective_points)
    distinct_days = len({pt.observed_at.date() for pt in effective_points})
    first_obs = effective_points[0].observed_at if effective_points else None
    last_obs = effective_points[-1].observed_at if effective_points else None

    if obs_count == 0:
        summary = ComputedHistorySummary(
            observation_count=0,
            distinct_days=0,
            first_observed_at=None,
            last_observed_at=None,
            min_observed_inr=None,
            max_observed_inr=None,
            median_observed_inr=None,
            trend_direction=None,
            price_percentile=None,
            insufficient_data_reason="No effective price observations recorded for this filter.",
        )
        has_sufficient = False
    else:
        amounts = [pt.amount_inr for pt in effective_points]
        min_amt = min(amounts)
        max_amt = max(amounts)
        med_amt = _decimal_median(amounts)
        assert first_obs is not None and last_obs is not None
        span = last_obs - first_obs
        has_sufficient = distinct_days >= MIN_TREND_DISTINCT_DAYS and span >= MIN_TREND_SPAN

        trend_dir: TrendDirection | None = None
        percentile: int | None = None
        insuff_reason: str | None = None

        if has_sufficient:
            k = max(1, obs_count // 3)
            first_med = _decimal_median(amounts[:k])
            last_med = _decimal_median(amounts[-k:])
            if first_med == Decimal("0"):
                trend_dir = "stable" if last_med == Decimal("0") else "rising"
            else:
                delta = (last_med - first_med) / first_med
                if delta < -TREND_DELTA_THRESHOLD:
                    trend_dir = "falling"
                elif delta > TREND_DELTA_THRESHOLD:
                    trend_dir = "rising"
                else:
                    trend_dir = "stable"
            latest_amt = effective_points[-1].amount_inr
            le_count = sum(1 for a in amounts if a <= latest_amt)
            percentile = int(
                ((Decimal(le_count) * _HUNDRED) / Decimal(obs_count)).quantize(
                    _PCT_INT_QUANT, rounding=ROUND_HALF_UP
                )
            )
        else:
            if distinct_days < MIN_TREND_DISTINCT_DAYS:
                insuff_reason = (
                    f"Requires at least {MIN_TREND_DISTINCT_DAYS} distinct observation days "
                    f"(found {distinct_days})."
                )
            else:
                insuff_reason = (
                    f"Requires observations spanning at least {MIN_TREND_SPAN.days} days "
                    f"(found {span.days} days)."
                )

        summary = ComputedHistorySummary(
            observation_count=obs_count,
            distinct_days=distinct_days,
            first_observed_at=first_obs,
            last_observed_at=last_obs,
            min_observed_inr=min_amt,
            max_observed_inr=max_amt,
            median_observed_inr=med_amt,
            trend_direction=trend_dir,
            price_percentile=percentile,
            insufficient_data_reason=insuff_reason,
        )

    display_points = all_points if include_superseded else effective_points
    downsampled = False
    if not include_superseded and len(display_points) > DOWNSAMPLE_THRESHOLD:
        display_points = _downsample_daily_min_max(display_points)
        downsampled = True
        notices.append(
            f"Series exceeded {DOWNSAMPLE_THRESHOLD} points and was downsampled using daily "
            "min/max buckets to preserve spikes and dips."
        )

    display_points, has_gap = _mark_gaps(display_points)
    gap_notice = (
        "One or more gaps between consecutive observations exceed 48 hours; "
        "do not interpolate missing prices across gaps."
        if has_gap
        else None
    )

    total_display = len(display_points)
    start = (page - 1) * page_size
    paged = display_points[start : start + page_size]

    return PriceHistoryAnalyticsResult(
        series=paged,
        total_series_points=total_display,
        summary=summary,
        has_sufficient_data=has_sufficient,
        downsampled=downsampled,
        gap_notice=gap_notice,
        notices=notices,
    )
