"""Structured JSON logging with automatic sensitive-field redaction."""

from __future__ import annotations

import logging
from collections.abc import MutableMapping
from typing import Any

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
        "cookie",
        "otp",
        "otp_hash",
        "api_key",
        "secret",
        "jwt_secret_key",
        "id_encryption_key",
        "hash_salt",
        "ephemeral_object_key",
        "smtp_password",
        "gemini_api_key",
        "mouser_api_key",
        "element14_api_key",
        "digikey_client_secret",
    }
)


def sanitize_mapping(data: dict[str, Any]) -> dict[str, Any]:
    """Recursively strip or redact sensitive keys from dictionaries (logs & audit metadata)."""
    cleaned: dict[str, Any] = {}
    for key, value in data.items():
        if key.lower() in REDACTED_KEYS:
            cleaned[key] = "[REDACTED]"
        elif isinstance(value, dict):
            cleaned[key] = sanitize_mapping(value)
        else:
            cleaned[key] = value
    return cleaned


def _redact_sensitive_keys(
    _logger: Any,
    _method_name: str,
    event_dict: MutableMapping[str, Any],
) -> MutableMapping[str, Any]:
    for key in list(event_dict.keys()):
        if key.lower() in REDACTED_KEYS:
            event_dict[key] = "[REDACTED]"
        elif isinstance(event_dict[key], dict):
            event_dict[key] = sanitize_mapping(event_dict[key])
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
