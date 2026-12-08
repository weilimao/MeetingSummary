"""Lightweight async/thread-safe event bus for cross-module decoupling."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
from typing import Any, Awaitable, Callable, DefaultDict, Union

logger = logging.getLogger(__name__)

EventHandler = Callable[["DomainEvent"], Union[None, Awaitable[None]]]


@dataclass(slots=True)
class DomainEvent:
    """Envelope published on the internal event bus."""

    topic: str
    payload: dict[str, Any]
    timestamp: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class EventBus:
    """In-process pub/sub bus supporting sync and async subscribers."""

    def __init__(self) -> None:
        self._subscribers: DefaultDict[str, list[EventHandler]] = defaultdict(list)
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind an asyncio event loop so worker threads can safely dispatch events."""
        self._loop = loop

    def subscribe(self, topic: str, handler: EventHandler) -> Callable[[], None]:
        """Register a handler for a topic and return an unsubscribe callback."""
        self._subscribers[topic].append(handler)

        def unsubscribe() -> None:
            handlers = self._subscribers.get(topic)
            if handlers and handler in handlers:
                handlers.remove(handler)

        return unsubscribe

    async def publish(self, topic: str, payload: dict[str, Any]) -> None:
        """Publish an event to all subscribers asynchronously."""
        event = DomainEvent(topic=topic, payload=payload)
        for handler in list(self._subscribers.get(topic, ())):
            try:
                result = handler(event)
                if asyncio.iscoroutine(result):
                    await result
            except Exception:
                logger.exception("Event handler failed for topic=%s", topic)

    def publish_threadsafe(self, topic: str, payload: dict[str, Any]) -> None:
        """Schedule event publication from a background OS thread."""
        if self._loop is not None and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.publish(topic, payload), self._loop)
            return

        # Fallback for synchronous unit test contexts without a running loop.
        event = DomainEvent(topic=topic, payload=payload)
        for handler in list(self._subscribers.get(topic, ())):
            try:
                if not asyncio.iscoroutinefunction(handler):
                    handler(event)
            except Exception:
                logger.exception("Sync fallback handler failed for topic=%s", topic)
