"""Email delivery provider abstraction (in-memory tests, dev-only outbox, optional SMTP)."""

from __future__ import annotations

import asyncio
import json
import os
import smtplib
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage as StdEmailMessage
from pathlib import Path

import structlog

from app.core.config import settings
from app.core.ids import new_uuid7

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class EmailMessage:
    to: str
    subject: str
    body_text: str
    category: str


class EmailDeliveryProvider(ABC):
    """Interchangeable email delivery interface."""

    @abstractmethod
    async def send(self, message: EmailMessage) -> None:
        """Deliver an email message without logging its sensitive body."""


class InMemoryEmailProvider(EmailDeliveryProvider):
    """Test-only in-memory email collector."""

    def __init__(self) -> None:
        self.sent: list[EmailMessage] = []

    async def send(self, message: EmailMessage) -> None:
        self.sent.append(message)

    def clear(self) -> None:
        self.sent.clear()


class LocalDevFileOutboxProvider(EmailDeliveryProvider):
    """Development/test-only outbox writing messages with mode 0600 (never active in prod)."""

    def __init__(self, outbox_dir: str) -> None:
        if not settings.is_dev_or_test:
            raise RuntimeError("LocalDevFileOutboxProvider is forbidden outside development/test.")
        self._outbox = Path(outbox_dir)
        self._outbox.mkdir(parents=True, exist_ok=True)
        os.chmod(self._outbox, 0o700)

    async def send(self, message: EmailMessage) -> None:
        if not settings.is_dev_or_test:
            raise RuntimeError("LocalDevFileOutboxProvider is forbidden outside development/test.")
        filename = f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}_{new_uuid7().hex}.json"
        target = self._outbox / filename
        payload = json.dumps(
            {
                "to": message.to,
                "from": settings.email_from,
                "subject": message.subject,
                "category": message.category,
                "body_text": message.body_text,
                "created_at": datetime.now(UTC).isoformat(),
            },
            indent=2,
        ).encode("utf-8")

        def _write() -> None:
            fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                os.write(fd, payload)
            finally:
                os.close(fd)

        await asyncio.to_thread(_write)
        logger.info("dev_email_outbox_written", category=message.category, outbox_file=filename)


class SmtpEmailProvider(EmailDeliveryProvider):
    """Standard SMTP email provider configured via environment variables."""

    async def send(self, message: EmailMessage) -> None:
        if not settings.smtp_host:
            raise RuntimeError("SMTP_HOST is required when EMAIL_PROVIDER='smtp'.")

        msg = StdEmailMessage()
        msg["From"] = settings.email_from
        msg["To"] = message.to
        msg["Subject"] = message.subject
        msg.set_content(message.body_text)

        def _send_sync() -> None:
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
                if settings.smtp_use_tls:
                    smtp.starttls()
                if settings.smtp_username:
                    smtp.login(settings.smtp_username, settings.smtp_password)
                smtp.send_message(msg)

        await asyncio.to_thread(_send_sync)
        logger.info("smtp_email_sent", category=message.category)


_provider_override: EmailDeliveryProvider | None = None


def set_email_provider_override(provider: EmailDeliveryProvider | None) -> None:
    """Override email provider cleanly in automated tests."""
    global _provider_override
    _provider_override = provider


def get_email_provider() -> EmailDeliveryProvider:
    """Resolve the active EmailDeliveryProvider honoring strict env gating."""
    if _provider_override is not None:
        return _provider_override
    provider_name = settings.email_provider.strip().lower()
    if provider_name == "in_memory":
        if not settings.is_dev_or_test:
            raise RuntimeError("EMAIL_PROVIDER='in_memory' is forbidden outside development/test.")
        return InMemoryEmailProvider()
    if provider_name == "smtp":
        return SmtpEmailProvider()
    if not settings.is_dev_or_test:
        raise RuntimeError("EMAIL_PROVIDER='dev_outbox' is forbidden outside development/test.")
    return LocalDevFileOutboxProvider(settings.dev_email_outbox_dir)
