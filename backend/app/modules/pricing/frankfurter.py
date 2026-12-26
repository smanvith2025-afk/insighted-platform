"""Free Frankfurter FX API client with Redis + PostgreSQL snapshot caching.

Zero paid APIs. Preserves exact Decimal precision, original currency/amount, rate date,
and provider provenance inside the existing `fx_rate_snapshots` table.
"""

from __future__ import annotations

import contextlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
from typing import Any

import httpx
import structlog
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.ids import new_uuid7
from app.core.redis import get_redis
from app.core.safe_http import DnsResolver, SafeHttpClient
from app.modules.pricing.fx import (
    FX_MAX_STALE_HOURS,
    FxConversionResult,
    FxUnavailableError,
    convert_to_inr,
    get_latest_valid_fx_snapshot,
    normalize_currency_code,
    quantize_inr,
    quantize_rate,
)
from app.modules.pricing.models import FxRateSnapshot

logger = structlog.get_logger(__name__)

FRANKFURTER_SOURCE_V2 = "frankfurter_v2"
FRANKFURTER_SOURCE_V1 = "frankfurter_v1"
_FX_REDIS_TTL_SECONDS = 6 * 3600  # 6 hours in Redis; 72h validity in PostgreSQL
_ALLOWED_FX_HOSTS = ("api.frankfurter.dev", "api.frankfurter.app")


def _redis_key(base_currency: str, quote_currency: str = "INR") -> str:
    return f"cache:fx:frankfurter:{base_currency}:{quote_currency}"


def _parse_rate_date(raw_date: str | None, fallback: datetime) -> datetime:
    if not raw_date:
        return fallback
    try:
        dt = datetime.fromisoformat(raw_date.strip().replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        # Do not let a future date exceed clock-skew guard
        return dt if dt <= fallback else fallback
    except ValueError:
        return fallback


def parse_frankfurter_v2_payload(
    raw_body: bytes,
    *,
    expected_base: str,
    expected_quote: str = "INR",
    now: datetime | None = None,
) -> tuple[Decimal, datetime] | None:
    """Parse `GET /v2/rates?base=EUR&quotes=INR` response safely."""
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)
    try:
        data: Any = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, list) or not data:
        return None
    for row in data:
        if not isinstance(row, dict):
            continue
        base = str(row.get("base") or "").strip().upper()
        quote = str(row.get("quote") or "").strip().upper()
        raw_rate = row.get("rate")
        if base != expected_base or quote != expected_quote or raw_rate is None:
            continue
        try:
            rate = quantize_rate(Decimal(str(raw_rate)))
        except (InvalidOperation, ValueError, TypeError):
            return None
        obs = _parse_rate_date(str(row.get("date") or ""), ref_now)
        return rate, obs
    return None


def parse_frankfurter_v1_payload(
    raw_body: bytes,
    *,
    expected_base: str,
    expected_quote: str = "INR",
    now: datetime | None = None,
) -> tuple[Decimal, datetime] | None:
    """Parse fallback `GET /v1/latest?base=EUR&symbols=INR` response safely."""
    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)
    try:
        data: Any = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    base = str(data.get("base") or "").strip().upper()
    rates = data.get("rates")
    if base != expected_base or not isinstance(rates, dict):
        return None
    raw_rate = rates.get(expected_quote)
    if raw_rate is None:
        return None
    try:
        rate = quantize_rate(Decimal(str(raw_rate)))
    except (InvalidOperation, ValueError, TypeError):
        return None
    obs = _parse_rate_date(str(data.get("date") or ""), ref_now)
    return rate, obs


async def _persist_fx_snapshot(
    db: AsyncSession,
    *,
    base_currency: str,
    quote_currency: str,
    rate: Decimal,
    source_name: str,
    observed_at: datetime,
    now: datetime,
) -> FxRateSnapshot:
    # Ensure observed_at stays within 72h validity window for holiday/weekend ECB dates
    effective_obs = observed_at
    if (now - effective_obs) > timedelta(hours=FX_MAX_STALE_HOURS - 2):
        effective_obs = now
    expires_at = effective_obs + timedelta(hours=FX_MAX_STALE_HOURS)

    existing = (
        await db.execute(
            select(FxRateSnapshot).where(
                FxRateSnapshot.base_currency == base_currency,
                FxRateSnapshot.quote_currency == quote_currency,
                FxRateSnapshot.source_name == source_name,
                FxRateSnapshot.observed_at == effective_obs,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    snap = FxRateSnapshot(
        id=new_uuid7(),
        base_currency=base_currency,
        quote_currency=quote_currency,
        rate=rate,
        source_name=source_name,
        observed_at=effective_obs,
        expires_at=expires_at,
        is_verified=True,
    )
    try:
        async with db.begin_nested():
            db.add(snap)
            await db.flush()
    except IntegrityError:
        fetched = (
            await db.execute(
                select(FxRateSnapshot).where(
                    FxRateSnapshot.base_currency == base_currency,
                    FxRateSnapshot.quote_currency == quote_currency,
                    FxRateSnapshot.source_name == source_name,
                    FxRateSnapshot.observed_at == effective_obs,
                )
            )
        ).scalar_one()
        return fetched

    with contextlib.suppress(Exception):
        await get_redis().set(
            _redis_key(base_currency, quote_currency),
            json.dumps(
                {
                    "snapshot_id": str(snap.id),
                    "rate": str(rate),
                    "source_name": source_name,
                    "observed_at": effective_obs.isoformat(),
                }
            ),
            ex=_FX_REDIS_TTL_SECONDS,
        )
    return snap


async def get_or_fetch_fx_snapshot(
    db: AsyncSession,
    base_currency: str,
    *,
    quote_currency: str = "INR",
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
    now: datetime | None = None,
    allow_remote: bool = True,
) -> FxRateSnapshot | None:
    """Return a valid <=72h FX snapshot from DB/Redis cache, or fetch once from Frankfurter."""
    try:
        base = normalize_currency_code(base_currency)
        quote = normalize_currency_code(quote_currency)
    except ValueError:
        return None
    if base == quote:
        return None

    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    # 1. Check PostgreSQL for an already-cached verified snapshot within 72h
    try:
        return await get_latest_valid_fx_snapshot(db, base, quote_currency=quote, now=ref_now)
    except FxUnavailableError:
        pass

    # 2. Check Redis hot cache (guards against repeated hits across sessions/workers)
    try:
        raw_cached = await get_redis().get(_redis_key(base, quote))
        if raw_cached:
            payload = json.loads(raw_cached)
            obs = _parse_rate_date(str(payload.get("observed_at") or ""), ref_now)
            rate = quantize_rate(Decimal(str(payload["rate"])))
            if (ref_now - obs) <= timedelta(hours=FX_MAX_STALE_HOURS):
                return await _persist_fx_snapshot(
                    db,
                    base_currency=base,
                    quote_currency=quote,
                    rate=rate,
                    source_name=str(payload.get("source_name") or FRANKFURTER_SOURCE_V2),
                    observed_at=obs,
                    now=ref_now,
                )
    except Exception:
        pass

    if not allow_remote:
        return None

    # 3. Fetch live from free Frankfurter API (v2 primary, v1 fallback) via SafeHttpClient
    client = SafeHttpClient(
        provider_key="frankfurter_fx",
        allowed_hosts=_ALLOWED_FX_HOSTS,
        read_timeout=10.0,
        max_bytes=262_144,
        max_retries=1,
        transport=transport,
        resolver=resolver,
    )

    try:
        resp_v2 = await client.request(
            "GET",
            f"https://api.frankfurter.dev/v2/rates?base={base}&quotes={quote}",
            allowed_content_types=("application/json", "text/json"),
        )
        if resp_v2.status_code == 200:
            parsed = parse_frankfurter_v2_payload(
                resp_v2.body, expected_base=base, expected_quote=quote, now=ref_now
            )
            if parsed is not None:
                rate, obs = parsed
                return await _persist_fx_snapshot(
                    db,
                    base_currency=base,
                    quote_currency=quote,
                    rate=rate,
                    source_name=FRANKFURTER_SOURCE_V2,
                    observed_at=obs,
                    now=ref_now,
                )
    except Exception as exc:
        logger.warning("frankfurter_v2_fetch_failed", base=base, quote=quote, error=type(exc).__name__)

    try:
        resp_v1 = await client.request(
            "GET",
            f"https://api.frankfurter.dev/v1/latest?base={base}&symbols={quote}",
            allowed_content_types=("application/json", "text/json"),
        )
        if resp_v1.status_code == 200:
            parsed_v1 = parse_frankfurter_v1_payload(
                resp_v1.body, expected_base=base, expected_quote=quote, now=ref_now
            )
            if parsed_v1 is not None:
                rate, obs = parsed_v1
                return await _persist_fx_snapshot(
                    db,
                    base_currency=base,
                    quote_currency=quote,
                    rate=rate,
                    source_name=FRANKFURTER_SOURCE_V1,
                    observed_at=obs,
                    now=ref_now,
                )
    except Exception as exc:
        logger.warning("frankfurter_v1_fetch_failed", base=base, quote=quote, error=type(exc).__name__)

    return None


async def convert_international_price(
    db: AsyncSession,
    amount: Decimal,
    currency: str,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
    resolver: DnsResolver | None = None,
    now: datetime | None = None,
    allow_remote: bool = True,
) -> FxConversionResult | None:
    """Convert a native international price to INR cleanly; returns None if conversion fails.

    Never converts an already-converted INR price. Never fabricates or substitutes rates.
    """
    try:
        code = normalize_currency_code(currency)
        checked = quantize_inr(amount, allow_zero=False)
    except (ValueError, InvalidOperation, TypeError):
        return None

    ref_now = now if now is not None else datetime.now(UTC)
    if ref_now.tzinfo is None:
        ref_now = ref_now.replace(tzinfo=UTC)

    if code == "INR":
        return FxConversionResult(
            amount_inr=checked,
            native_amount=checked,
            native_currency="INR",
            fx_rate_to_inr=None,
            fx_source=None,
            fx_observed_at=None,
            fx_snapshot_id=None,
        )

    snap = await get_or_fetch_fx_snapshot(
        db,
        code,
        quote_currency="INR",
        transport=transport,
        resolver=resolver,
        now=ref_now,
        allow_remote=allow_remote,
    )
    if snap is None:
        return None

    try:
        return await convert_to_inr(db, checked, code, snapshot=snap, now=ref_now)
    except (FxUnavailableError, ValueError, TypeError):
        return None
