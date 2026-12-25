"""Decimal-only FX snapshot service with 72h staleness refusal and Redis cache invalidation (Phase 4C-A)."""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, Overflow

import structlog
from sqlalchemy import desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.redis import get_redis
from app.core.security import hash_ip
from app.modules.analytics_explainability.models import AuditLog
from app.modules.auth_profiles.models import User
from app.modules.pricing.models import FxRateSnapshot

logger = structlog.get_logger(__name__)

INR_QUANT = Decimal("0.01")
RATE_QUANT = Decimal("0.000001")
MAX_INR_AMOUNT = Decimal("9999999999.99")
MAX_FX_RATE = Decimal("999999.999999")
MIN_FX_RATE = Decimal("0.000001")
FX_MAX_STALE_HOURS = 72
FX_MAX_FUTURE_SKEW = timedelta(minutes=5)
_CURRENCY_RE = re.compile(r"^[A-Z]{3}$")


class FxUnavailableError(ValueError):
    """Raised when no verified, unexpired, non-stale FX snapshot exists for a currency pair."""


class FxDuplicateError(ValueError):
    """Raised when an FX snapshot conflicts with an existing unique (pair, source, observed_at) row."""


def ensure_finite_decimal(
    value: Decimal,
    field_name: str,
    *,
    allow_zero: bool = True,
    max_value: Decimal | None = MAX_INR_AMOUNT,
) -> Decimal:
    """Validate that value is a finite, bounded, non-negative (or strictly positive) Decimal (C-02/C-14)."""
    if not isinstance(value, Decimal):
        raise TypeError(f"{field_name} must be Decimal, got {type(value).__name__}")
    if not value.is_finite():
        raise ValueError(f"{field_name} must be a finite Decimal.")
    if allow_zero:
        if value < Decimal("0"):
            raise ValueError(f"{field_name} cannot be negative.")
        if value == Decimal("0"):
            return Decimal("0")
    else:
        if value <= Decimal("0"):
            raise ValueError(f"{field_name} must be strictly positive.")
    if max_value is not None and value > max_value:
        raise ValueError(f"{field_name} exceeds maximum supported value ({max_value}).")
    return value


@dataclass(frozen=True)
class FxConversionResult:
    amount_inr: Decimal
    native_amount: Decimal
    native_currency: str
    fx_rate_to_inr: Decimal | None
    fx_source: str | None
    fx_observed_at: datetime | None
    fx_snapshot_id: uuid.UUID | None


def quantize_inr(value: Decimal, *, allow_zero: bool = True) -> Decimal:
    """Round a finite, bounded INR monetary Decimal using ROUND_HALF_UP to 2 decimal places."""
    checked = ensure_finite_decimal(value, "amount_inr", allow_zero=allow_zero, max_value=MAX_INR_AMOUNT)
    try:
        quantized = checked.quantize(INR_QUANT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, Overflow) as exc:
        raise ValueError(f"amount_inr could not be quantized within supported precision: {exc}") from exc
    if not allow_zero and quantized <= Decimal("0"):
        raise ValueError(
            f"amount_inr is below minimum supported precision ({INR_QUANT}) and quantizes to zero."
        )
    if quantized > MAX_INR_AMOUNT:
        raise ValueError(f"amount_inr exceeds maximum supported value ({MAX_INR_AMOUNT}).")
    return quantized


def quantize_rate(value: Decimal) -> Decimal:
    """Quantize a finite, bounded positive FX rate Decimal to 6 decimal places using ROUND_HALF_UP."""
    checked = ensure_finite_decimal(value, "fx_rate", allow_zero=False, max_value=MAX_FX_RATE)
    try:
        quantized = checked.quantize(RATE_QUANT, rounding=ROUND_HALF_UP)
    except (InvalidOperation, Overflow) as exc:
        raise ValueError(f"fx_rate could not be quantized within supported precision: {exc}") from exc
    if quantized <= Decimal("0"):
        raise ValueError(
            f"fx_rate is below minimum supported precision ({MIN_FX_RATE}) and quantizes to zero."
        )
    if quantized > MAX_FX_RATE:
        raise ValueError(f"fx_rate exceeds maximum supported value ({MAX_FX_RATE}).")
    return quantized


def normalize_currency_code(currency: str) -> str:
    """Validate and uppercase an ISO 4217 3-letter currency code."""
    code = currency.strip().upper()
    if not _CURRENCY_RE.fullmatch(code):
        raise ValueError(f"Invalid ISO 4217 currency code: {currency!r}")
    return code


def _fx_cache_key(base_currency: str, quote_currency: str = "INR") -> str:
    return f"cache:fx:{base_currency}:{quote_currency}"


async def invalidate_fx_cache(base_currency: str, quote_currency: str = "INR") -> None:
    """Best-effort invalidation of cached FX lookup in Redis."""
    try:
        redis = get_redis()
        await redis.delete(_fx_cache_key(base_currency, quote_currency))
    except Exception as exc:  # pragma: no cover - best effort cache invalidation
        logger.warning(
            "fx_cache_invalidate_failed",
            base_currency=base_currency,
            quote_currency=quote_currency,
            error=type(exc).__name__,
        )


def _is_snapshot_usable(snap: FxRateSnapshot, now: datetime) -> bool:
    if not snap.is_verified:
        return False
    if snap.quote_currency != "INR":
        return False
    if snap.base_currency == snap.quote_currency:
        return False
    ref_now = now if now.tzinfo else now.replace(tzinfo=UTC)
    obs = snap.observed_at if snap.observed_at.tzinfo else snap.observed_at.replace(tzinfo=UTC)
    exp = snap.expires_at if snap.expires_at.tzinfo else snap.expires_at.replace(tzinfo=UTC)
    if obs > ref_now + FX_MAX_FUTURE_SKEW:
        return False
    if exp < ref_now:
        return False
    if (ref_now - obs) > timedelta(hours=FX_MAX_STALE_HOURS):
        return False
    if not isinstance(snap.rate, Decimal) or not snap.rate.is_finite():
        return False
    try:
        quantize_rate(snap.rate)
    except (TypeError, ValueError, InvalidOperation, Overflow):
        return False
    return True


async def get_latest_valid_fx_snapshot(
    db: AsyncSession,
    base_currency: str,
    *,
    quote_currency: str = "INR",
    now: datetime | None = None,
) -> FxRateSnapshot:
    """Return the latest verified, unexpired FX snapshot <= 72h old, or raise FxUnavailableError."""
    base = normalize_currency_code(base_currency)
    quote = normalize_currency_code(quote_currency)
    if base == quote:
        raise ValueError("base_currency and quote_currency must be distinct.")
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    stale_cutoff = ref_now - timedelta(hours=FX_MAX_STALE_HOURS)

    stmt = (
        select(FxRateSnapshot)
        .where(
            FxRateSnapshot.base_currency == base,
            FxRateSnapshot.quote_currency == quote,
            FxRateSnapshot.is_verified.is_(True),
            FxRateSnapshot.expires_at >= ref_now,
            FxRateSnapshot.observed_at >= stale_cutoff,
            FxRateSnapshot.observed_at <= ref_now + FX_MAX_FUTURE_SKEW,
            FxRateSnapshot.rate > 0,
        )
        .order_by(desc(FxRateSnapshot.observed_at), desc(FxRateSnapshot.created_at))
        .limit(1)
    )
    snap = (await db.execute(stmt)).scalar_one_or_none()
    if snap is None or not _is_snapshot_usable(snap, ref_now):
        raise FxUnavailableError(
            f"No verified, unexpired FX rate snapshot within {FX_MAX_STALE_HOURS}h found for {base}/{quote}."
        )
    return snap


async def convert_to_inr(
    db: AsyncSession,
    amount: Decimal,
    currency: str,
    *,
    snapshot: FxRateSnapshot | None = None,
    now: datetime | None = None,
) -> FxConversionResult:
    """Convert a finite Decimal monetary amount into INR using a verified FX snapshot."""
    checked_amount = ensure_finite_decimal(amount, "amount", allow_zero=True, max_value=MAX_INR_AMOUNT)

    code = normalize_currency_code(currency)
    native_quant = quantize_inr(checked_amount)
    if code == "INR":
        return FxConversionResult(
            amount_inr=native_quant,
            native_amount=native_quant,
            native_currency="INR",
            fx_rate_to_inr=None,
            fx_source=None,
            fx_observed_at=None,
            fx_snapshot_id=None,
        )

    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    fx_snap = snapshot
    if fx_snap is None:
        fx_snap = await get_latest_valid_fx_snapshot(db, code, quote_currency="INR", now=ref_now)
    else:
        if fx_snap.base_currency != code or not _is_snapshot_usable(fx_snap, ref_now):
            raise FxUnavailableError(
                f"Provided FX snapshot is unverified, expired, future-dated, wrong pair, "
                f"or older than {FX_MAX_STALE_HOURS}h."
            )

    try:
        raw_rate = ensure_finite_decimal(
            Decimal(str(fx_snap.rate)), "fx_rate", allow_zero=False, max_value=MAX_FX_RATE
        )
        rate = quantize_rate(raw_rate)
    except (InvalidOperation, Overflow, TypeError, ValueError) as exc:
        raise FxUnavailableError(f"Invalid FX rate value for {code}/INR.") from exc

    try:
        inr_amount = quantize_inr(checked_amount * rate)
    except (InvalidOperation, Overflow, ValueError) as exc:
        raise ValueError(f"Converted INR amount for {code}/INR is out of supported range: {exc}") from exc

    obs_ts = fx_snap.observed_at if fx_snap.observed_at.tzinfo else fx_snap.observed_at.replace(tzinfo=UTC)
    return FxConversionResult(
        amount_inr=inr_amount,
        native_amount=native_quant,
        native_currency=code,
        fx_rate_to_inr=rate,
        fx_source=fx_snap.source_name,
        fx_observed_at=obs_ts,
        fx_snapshot_id=fx_snap.id,
    )


async def admin_create_fx_snapshot(
    db: AsyncSession,
    *,
    admin_user: User,
    base_currency: str,
    quote_currency: str,
    rate: Decimal,
    source_name: str,
    source_url: str | None,
    observed_at: datetime,
    expires_at: datetime,
    is_verified: bool,
    client_ip: str | None = None,
) -> FxRateSnapshot:
    """Persist an auditable FX snapshot (platform_admin only) and invalidate Redis cache."""
    base = normalize_currency_code(base_currency)
    quote = normalize_currency_code(quote_currency)
    if quote != "INR":
        raise ValueError("Only quote_currency='INR' is supported in Phase 4C.")
    if base == quote:
        raise ValueError("base_currency and quote_currency must be distinct.")
    checked_rate = ensure_finite_decimal(rate, "rate", allow_zero=False, max_value=MAX_FX_RATE)
    quantized_rate = quantize_rate(checked_rate)
    obs_utc = observed_at if observed_at.tzinfo else observed_at.replace(tzinfo=UTC)
    exp_utc = expires_at if expires_at.tzinfo else expires_at.replace(tzinfo=UTC)
    if obs_utc > datetime.now(UTC) + FX_MAX_FUTURE_SKEW:
        raise ValueError("observed_at cannot be more than 5 minutes in the future.")
    if exp_utc < obs_utc:
        raise ValueError("expires_at must be greater than or equal to observed_at.")

    snap = FxRateSnapshot(
        base_currency=base,
        quote_currency=quote,
        rate=quantized_rate,
        source_name=source_name.strip()[:64],
        source_url=source_url,
        observed_at=obs_utc,
        expires_at=exp_utc,
        is_verified=is_verified,
        created_by_id=admin_user.id,
    )
    db.add(snap)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        err_text = str(exc.orig or exc)
        if "uq_fx_rate_snapshots_pair_source_ts" in err_text:
            raise FxDuplicateError(
                "An FX rate snapshot for this currency pair, source_name, and observed_at already exists."
            ) from exc
        raise ValueError(f"FX rate snapshot violated database constraint: {err_text}") from exc

    db.add(
        AuditLog(
            actor_user_id=admin_user.id,
            action="pricing.fx_snapshot_created",
            resource_type="fx_rate_snapshot",
            resource_id=str(snap.id),
            ip_hash=hash_ip(client_ip),
            metadata_json={
                "base_currency": base,
                "quote_currency": quote,
                "rate": str(snap.rate),
                "source_name": snap.source_name,
                "is_verified": is_verified,
                "observed_at": obs_utc.isoformat(),
                "expires_at": exp_utc.isoformat(),
            },
        )
    )
    await db.commit()
    await db.refresh(snap)
    await invalidate_fx_cache(base, quote)
    return snap


async def admin_list_fx_snapshots(
    db: AsyncSession,
    *,
    base_currency: str | None = None,
    is_verified: bool | None = None,
    page: int = 1,
    page_size: int = 25,
) -> tuple[list[FxRateSnapshot], int]:
    stmt = select(FxRateSnapshot)
    if base_currency is not None:
        stmt = stmt.where(FxRateSnapshot.base_currency == normalize_currency_code(base_currency))
    if is_verified is not None:
        stmt = stmt.where(FxRateSnapshot.is_verified.is_(is_verified))
    total = int((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalar_one())
    stmt = (
        stmt.order_by(desc(FxRateSnapshot.observed_at), desc(FxRateSnapshot.created_at))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    rows = list((await db.execute(stmt)).scalars().all())
    return rows, total
