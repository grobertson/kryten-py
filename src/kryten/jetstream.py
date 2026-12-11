"""Explicitly acknowledged JetStream delivery on a Kryten connection."""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import isfinite
from typing import Any, Protocol

from nats.errors import TimeoutError as NatsTimeout
from nats.js.client import JetStreamContext


@dataclass(frozen=True)
class JetStreamReceipt:
    stream: str
    sequence: int
    duplicate: bool


@dataclass(frozen=True)
class JetStreamDelivery:
    subject: str
    data: bytes
    stream_sequence: int
    deliveries: int
    _ack: Callable[[float], Awaitable[Any]]
    _nak: Callable[[float | None], Awaitable[None]]

    async def ack(self, timeout: float = 1.0) -> None:
        """Confirm the acknowledgment after committing application state."""
        require_timeout(timeout)
        await self._ack(timeout)

    async def nak(self, delay: float | None = None) -> None:
        """Request redelivery of work that could not commit."""
        await self._nak(delay)


class JetStreamConsumer(Protocol):
    async def fetch(self, batch: int = 1, timeout: float = 1.0) -> list[JetStreamDelivery]: ...

    async def close(self) -> None: ...


class DurablePullConsumer:
    def __init__(self, subscription: JetStreamContext.PullSubscription) -> None:
        self._subscription = subscription

    async def fetch(self, batch: int = 1, timeout: float = 1.0) -> list[JetStreamDelivery]:
        require_timeout(timeout)
        if batch < 1:
            raise ValueError("batch must be positive")
        try:
            messages = await self._subscription.fetch(batch, timeout=timeout)
        except NatsTimeout:
            return []
        return [
            JetStreamDelivery(
                message.subject,
                message.data,
                message.metadata.sequence.stream,
                message.metadata.num_delivered,
                message.ack_sync,
                message.nak,
            )
            for message in messages
        ]

    async def close(self) -> None:
        """Close this binding. The durable consumer remains on the broker."""
        await self._subscription.unsubscribe()


def require_timeout(timeout: float) -> None:
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("timeout must be finite and positive")


def encode_payload(data: bytes | str | dict[str, Any]) -> bytes:
    if isinstance(data, dict):
        return json.dumps(data, allow_nan=False).encode("utf-8")
    if isinstance(data, str):
        return data.encode("utf-8")
    return data
