"""Structured JSON logging with automatic sensitive-field redaction."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, MutableMapping
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import structlog

REDACTED_KEYS = frozenset(
    {
        "password",
        "password_hash",
        "current_password",
        "new_password",
        "token",
        "access_token",
        "refresh_token",
        "reset_token",
        "csrf_token",
        "token_hash",
        "authorization",
        "bearer",
        "cookie",
        "set-cookie",
        "otp",
        "otp_hash",
        "api_key",
        "apikey",
        "callinfo.apikey",
        "x-api-key",
        "secret",
        "client_secret",
        "x-digikey-client-secret",
        "x-digikey-client-id",
        "fk-affiliate-token",
        "jwt_secret_key",
        "id_encryption_key",
        "hash_salt",
        "ephemeral_object_key",
        "smtp_password",
        "gemini_api_key",
        "mouser_api_key",
        "element14_api_key",
        "digikey_client_secret",
        "digikey_client_id",
        "serpapi_api_key",
        "tavily_api_key",
        "serper_api_key",
        "exa_api_key",
        "keepa_api_key",
    }
)

_SENSITIVE_QUERY_PARAMS = frozenset(
    {
        "apikey",
        "api_key",
        "callinfo.apikey",
        "token",
        "access_token",
        "refresh_token",
        "secret",
        "client_secret",
        "key",
        "password",
        "auth",
    }
)

_SENSITIVE_TEXT_PATTERN = re.compile(
    r"(?i)((?:callinfo\.apikey|api_?key|access_token|client_secret|token|password|secret)\s*[=:]\s*|\bbearer\s+)([^\s&;,'\"}\]]+)"
)


def scrub_url_secrets(url: str) -> str:
    """Strip embedded userinfo and redact sensitive query parameter values from a URL."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "[INVALID_URL]"
    netloc = parts.netloc
    if "@" in netloc:
        netloc = f"[REDACTED]@{netloc.rsplit('@', 1)[1]}"
    if parts.query:
        pairs = parse_qsl(parts.query, keep_blank_values=True)
        scrubbed_pairs = [
            (k, "[REDACTED]" if k.strip().lower() in _SENSITIVE_QUERY_PARAMS else v) for k, v in pairs
        ]
        query = urlencode(scrubbed_pairs, doseq=True)
    else:
        query = ""
    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


def scrub_text_secrets(text: str, secret_values: Iterable[str] = ()) -> str:
    """Redact known secret substrings and sensitive key=value patterns from text."""
    cleaned = text
    for secret in secret_values:
        if secret and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = _SENSITIVE_TEXT_PATTERN.sub(r"\1[REDACTED]", cleaned)
    return cleaned


def _sanitize_value(value: Any) -> Any:
    """Recursively sanitize dicts nested inside lists, tuples, and dicts."""
    if isinstance(value, dict):
        return sanitize_mapping(value)
    if isinstance(value, list):
        return [_sanitize_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(_sanitize_value(item) for item in value)
    if isinstance(value, set):
        return {_sanitize_value(item) for item in value}
    return value


def sanitize_mapping(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively strip or redact sensitive keys from dictionaries (logs & audit metadata)."""
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if str(key).lower() in REDACTED_KEYS:
            cleaned[key] = "[REDACTED]"
        else:
            cleaned[key] = _sanitize_value(value)
    return cleaned


def _redact_sensitive_keys(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    for key in list(event_dict.keys()):
        if str(key).lower() in REDACTED_KEYS:
            event_dict[key] = "[REDACTED]"
        else:
            event_dict[key] = _sanitize_value(event_dict[key])
    return event_dict


def configure_logging(level: str = "INFO") -> None:
    """Configure structlog JSON renderer and standard logging level."""
    numeric_level = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(level=numeric_level, format="%(message)s")

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            _redact_sensitive_keys,
            structlog.processors.JSONRenderer(),
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
