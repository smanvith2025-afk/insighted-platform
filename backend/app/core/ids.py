"""RFC 9562 UUIDv7 primary key generator for Python 3.12 (ADR-013).

Uses the pure-Python `uuid6` library for fresh millisecond ticks and advances
only the random bits (`rand_a` / `rand_b`) within the same millisecond so tight
loops stay strictly monotonic without drifting the embedded timestamp forward.
"""

from __future__ import annotations

import threading
import time
import uuid
from datetime import UTC, datetime

import uuid6

_lock = threading.Lock()
_last_ts_ms: int = 0
_last_int: int = 0


def new_uuid7() -> uuid.UUID:
    """Return a pure stdlib `uuid.UUID` (RFC 9562 version 7) with strict monotonicity."""
    global _last_ts_ms, _last_int
    with _lock:
        now_ms = time.time_ns() // 1_000_000
        if now_ms > _last_ts_ms:
            raw = uuid.UUID(bytes=uuid6.uuid7().bytes)
            # Always anchor bits 0..47 to real wall-clock epoch ms so tight-loop calls
            # in prior ticks cannot drift timestamps into the future.
            lower_80 = raw.int & ((1 << 80) - 1)
            candidate_int = (now_ms << 80) | (0x7 << 76) | (lower_80 & ~(0xF << 76))
            candidate_int = (candidate_int & ~(0b11 << 62)) | (0b10 << 62)
            _last_ts_ms = now_ms
            _last_int = candidate_int
            return uuid.UUID(int=candidate_int)

        # Same millisecond (or slight backward clock step): increment 74-bit random counter.
        rand_a = (_last_int >> 64) & 0x0FFF
        rand_b = _last_int & ((1 << 62) - 1)
        rand_b += 1
        if rand_b >= (1 << 62):
            rand_b = 0
            rand_a += 1
            if rand_a > 0x0FFF:
                rand_a = 0
                _last_ts_ms += 1
        candidate_int = (
            (_last_ts_ms << 80) | (0x7 << 76) | (rand_a << 64) | (0b10 << 62) | rand_b
        )
        _last_int = candidate_int
        return uuid.UUID(int=candidate_int)


def uuid7_to_datetime(value: uuid.UUID) -> datetime:
    """Extract the UTC timestamp (bits 0..47, Unix ms) from a UUIDv7 value."""
    if value.version != 7:
        raise ValueError(f"Expected UUIDv7, got version {value.version}")
    timestamp_ms = value.int >> 80
    return datetime.fromtimestamp(timestamp_ms / 1000.0, tz=UTC)
