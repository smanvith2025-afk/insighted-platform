"""Lightweight typed in-process domain event bus for modular monolith decoupling."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from app.core.ids import new_uuid7


@dataclass(frozen=True, slots=True)
class DomainEvent:
    """Base immutable domain event emitted across bounded modules."""

    event_name: str
    payload: dict[str, Any]
    event_id: UUID = field(default_factory=new_uuid7)
    occurred_at: datetime = field(default_factory=lambda: datetime.now(UTC))


EventHandler = Callable[[DomainEvent], Awaitable[None]]


class DomainEventBus:
    """Simple async pub/sub bus preventing tight coupling across module boundaries."""

    def __init__(self) -> None:
        self._subscribers: dict[str, list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_name: str, handler: EventHandler) -> None:
        self._subscribers[event_name].append(handler)

    async def publish(self, event: DomainEvent) -> None:
        for handler in self._subscribers.get(event.event_name, []):
            await handler(event)


event_bus = DomainEventBus()
