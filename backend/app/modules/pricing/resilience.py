"""Per-provider Redis resilience guard: RPM throttle, 95% daily quota cap, circuit breaker, cancel flag."""

from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

import structlog
from redis.asyncio import Redis

from app.core.redis import get_redis
from app.core.safe_http import ProviderRateLimitError

logger = structlog.get_logger(__name__)

CB_FAILURE_THRESHOLD = 5
CB_COOLDOWN_SECONDS = 900  # 15 minutes
DAILY_QUOTA_SAFETY_RATIO = 0.95
CircuitState = Literal["closed", "open", "half_open"]


class ProviderQuotaExhaustedError(Exception):
    """Raised when a provider reaches its 95% daily safety quota ceiling."""

    def __init__(self, provider_key: str, *, used: int, cap: int) -> None:
        super().__init__(f"Provider '{provider_key}' reached daily safety quota ({used}/{cap}).")
        self.provider_key = provider_key
        self.used = used
        self.cap = cap


class ProviderCircuitOpenError(Exception):
    """Raised when a provider's circuit breaker is open."""

    def __init__(self, provider_key: str, *, retry_after_seconds: int) -> None:
        super().__init__(f"Circuit breaker open for provider '{provider_key}' (retry in {retry_after_seconds}s).")
        self.provider_key = provider_key
        self.retry_after_seconds = retry_after_seconds


@dataclass(frozen=True)
class QuotaSnapshot:
    rpm_used: int
    rpm_limit: int | None
    daily_used: int
    daily_cap: int | None
    daily_limit: int | None


@dataclass(frozen=True)
class ProviderTelemetry:
    circuit_state: CircuitState
    consecutive_failures: int
    rpm_used: int
    rpm_limit: int | None
    daily_quota_used: int
    daily_quota_cap: int | None
    daily_quota_limit: int | None


def compute_effective_daily_cap(daily_quota_limit: int | None) -> int | None:
    """Apply mandatory 95% safety margin on positive daily quotas."""
    if daily_quota_limit is None:
        return None
    if daily_quota_limit <= 1:
        return daily_quota_limit
    return max(1, int(daily_quota_limit * DAILY_QUOTA_SAFETY_RATIO))


class ProviderResilienceGuard:
    """Redis-backed per-provider resilience layer isolating outages across adapters."""

    def __init__(
        self,
        redis: Redis | None = None,
        *,
        failure_threshold: int = CB_FAILURE_THRESHOLD,
        cooldown_seconds: int = CB_COOLDOWN_SECONDS,
        clock_fn: object | None = None,
    ) -> None:
        self._injected_redis = redis
        self.failure_threshold = failure_threshold
        self.cooldown_seconds = cooldown_seconds
        self._clock_fn = clock_fn

    def _redis(self) -> Redis:
        return self._injected_redis if self._injected_redis is not None else get_redis()

    def _now(self) -> float:
        if callable(self._clock_fn):
            val = self._clock_fn()
            if isinstance(val, int | float):
                return float(val)
        return time.time()

    @staticmethod
    def _rpm_key(provider_key: str, now_ts: float) -> str:
        minute_bucket = int(now_ts // 60)
        return f"prov:rpm:{provider_key}:{minute_bucket}"

    @staticmethod
    def _quota_key(provider_key: str, now_ts: float) -> str:
        day_utc = datetime.fromtimestamp(now_ts, tz=UTC).strftime("%Y-%m-%d")
        return f"prov:quota:{provider_key}:{day_utc}"

    @staticmethod
    def _cb_state_key(provider_key: str) -> str:
        return f"prov:cb:{provider_key}:state"

    @staticmethod
    def _cb_fail_key(provider_key: str) -> str:
        return f"prov:cb:{provider_key}:failures"

    @staticmethod
    def _cb_opened_key(provider_key: str) -> str:
        return f"prov:cb:{provider_key}:opened_at"

    @staticmethod
    def _cancel_key(sync_run_id: str) -> str:
        return f"prov:sync_cancel:{sync_run_id}"

    async def check_circuit(self, provider_key: str) -> CircuitState:
        """Return current circuit state, transitioning open -> half_open after cooldown."""
        r = self._redis()
        state = await r.get(self._cb_state_key(provider_key))
        if state == "open":
            opened_raw = await r.get(self._cb_opened_key(provider_key))
            opened_at = float(opened_raw) if opened_raw else 0.0
            if self._now() - opened_at >= self.cooldown_seconds:
                await r.set(self._cb_state_key(provider_key), "half_open", ex=86400)
                return "half_open"
            return "open"
        if state == "half_open":
            return "half_open"
        return "closed"

    async def consume_rate_and_quota(
        self,
        provider_key: str,
        *,
        rpm_limit: int | None,
        daily_quota_limit: int | None,
    ) -> QuotaSnapshot:
        """Enforce circuit breaker, 95% daily quota ceiling, and per-minute RPM limit."""
        r = self._redis()
        now_ts = self._now()
        cb_state = await self.check_circuit(provider_key)
        if cb_state == "open":
            opened_raw = await r.get(self._cb_opened_key(provider_key))
            opened_at = float(opened_raw) if opened_raw else now_ts
            remaining = max(1, int(self.cooldown_seconds - (now_ts - opened_at)))
            raise ProviderCircuitOpenError(provider_key, retry_after_seconds=remaining)

        daily_cap = compute_effective_daily_cap(daily_quota_limit)
        quota_key = self._quota_key(provider_key, now_ts)
        rpm_key = self._rpm_key(provider_key, now_ts)

        # Check current counters BEFORE incrementing so blocked calls don't consume quota.
        current_daily = int(await r.get(quota_key) or 0)
        if daily_cap is not None and current_daily >= daily_cap:
            logger.warning(
                "provider_quota_exhausted",
                provider_key=provider_key,
                used=current_daily,
                cap=daily_cap,
            )
            raise ProviderQuotaExhaustedError(provider_key, used=current_daily, cap=daily_cap)

        current_rpm = int(await r.get(rpm_key) or 0)
        if rpm_limit is not None and current_rpm >= rpm_limit:
            retry_after = max(1.0, 60.0 - (now_ts % 60.0))
            logger.warning(
                "provider_rpm_throttled",
                provider_key=provider_key,
                rpm_used=current_rpm,
                rpm_limit=rpm_limit,
            )
            raise ProviderRateLimitError(
                f"Provider '{provider_key}' RPM throttle reached ({current_rpm}/{rpm_limit}).",
                retry_after_seconds=retry_after,
            )

        pipe = r.pipeline(transaction=True)
        pipe.incr(rpm_key)
        pipe.expire(rpm_key, 120)
        pipe.incr(quota_key)
        pipe.expire(quota_key, 172800)
        res = await pipe.execute()
        return QuotaSnapshot(
            rpm_used=int(res[0]),
            rpm_limit=rpm_limit,
            daily_used=int(res[2]),
            daily_cap=daily_cap,
            daily_limit=daily_quota_limit,
        )

    async def record_success(self, provider_key: str) -> CircuitState:
        """Reset failure counter and close circuit breaker after a successful probe/call."""
        r = self._redis()
        pipe = r.pipeline(transaction=True)
        pipe.set(self._cb_state_key(provider_key), "closed", ex=86400)
        pipe.delete(self._cb_fail_key(provider_key))
        pipe.delete(self._cb_opened_key(provider_key))
        await pipe.execute()
        return "closed"

    async def record_transient_failure(self, provider_key: str) -> CircuitState:
        """Increment transient failure count; trip circuit open at failure_threshold."""
        r = self._redis()
        state = await r.get(self._cb_state_key(provider_key))
        failures = int(await r.incr(self._cb_fail_key(provider_key)))
        await r.expire(self._cb_fail_key(provider_key), 3600)
        if state == "half_open" or failures >= self.failure_threshold:
            await self.trip_circuit_open(
                provider_key,
                reason="half_open_probe_failed" if state == "half_open" else "failure_threshold_reached",
            )
            return "open"
        return "closed"

    async def trip_circuit_open(self, provider_key: str, *, reason: str) -> CircuitState:
        """Immediately open circuit breaker (e.g., on 401/403 auth failure or repeated 5xx)."""
        r = self._redis()
        pipe = r.pipeline(transaction=True)
        pipe.set(self._cb_state_key(provider_key), "open", ex=86400)
        pipe.set(self._cb_opened_key(provider_key), str(self._now()), ex=86400)
        await pipe.execute()
        logger.warning(
            "provider_circuit_opened",
            provider_key=provider_key,
            reason=reason,
            cooldown_seconds=self.cooldown_seconds,
        )
        return "open"

    async def reset_circuit(self, provider_key: str) -> CircuitState:
        """Admin manual reset of circuit breaker state."""
        return await self.record_success(provider_key)

    async def get_telemetry(
        self,
        provider_key: str,
        *,
        rpm_limit: int | None,
        daily_quota_limit: int | None,
    ) -> ProviderTelemetry:
        """Read current circuit, RPM, and daily quota counters safely."""
        try:
            r = self._redis()
            now_ts = self._now()
            cb_state = await self.check_circuit(provider_key)
            failures = int(await r.get(self._cb_fail_key(provider_key)) or 0)
            rpm_used = int(await r.get(self._rpm_key(provider_key, now_ts)) or 0)
            daily_used = int(await r.get(self._quota_key(provider_key, now_ts)) or 0)
        except Exception as exc:
            logger.warning(
                "provider_telemetry_redis_unavailable", provider_key=provider_key, error=type(exc).__name__
            )
            return ProviderTelemetry(
                circuit_state="closed",
                consecutive_failures=0,
                rpm_used=0,
                rpm_limit=rpm_limit,
                daily_quota_used=0,
                daily_quota_cap=compute_effective_daily_cap(daily_quota_limit),
                daily_quota_limit=daily_quota_limit,
            )
        return ProviderTelemetry(
            circuit_state=cb_state,
            consecutive_failures=failures,
            rpm_used=rpm_used,
            rpm_limit=rpm_limit,
            daily_quota_used=daily_used,
            daily_quota_cap=compute_effective_daily_cap(daily_quota_limit),
            daily_quota_limit=daily_quota_limit,
        )

    async def request_sync_cancel(self, sync_run_id: str) -> None:
        """Set cooperative cancellation flag for a running sync job."""
        r = self._redis()
        await r.set(self._cancel_key(sync_run_id), "1", ex=3600)

    async def is_sync_cancelled(self, sync_run_id: str) -> bool:
        """Check whether cooperative cancellation was requested."""
        try:
            r = self._redis()
            return bool(await r.get(self._cancel_key(sync_run_id)))
        except Exception:
            return False
