from datetime import UTC, datetime
from typing import Any, Protocol, runtime_checkable
from uuid import uuid4

from pydantic import BaseModel, Field


class DomainEvent(BaseModel):
    """Domain event published to an event stream."""

    event_id: str = Field(default_factory=lambda: str(uuid4()))
    stream: str
    event_type: str
    correlation_id: str = ""
    payload: dict[str, Any] = Field(default_factory=dict)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class EventEnvelope(BaseModel):
    """Consumed event envelope with stream message identifier."""

    message_id: str
    stream: str
    event: DomainEvent


@runtime_checkable
class IEventBus(Protocol):
    """Port for stream-based domain event publishing and consumer groups."""

    backend: str

    async def publish(self, stream: str, event: DomainEvent) -> str: ...

    async def consume(
        self,
        stream: str,
        group: str,
        consumer: str,
        count: int = 10,
        block_ms: int = 100,
    ) -> list[EventEnvelope]: ...

    async def ack(self, stream: str, group: str, message_id: str) -> int: ...

    async def claim_pending(
        self,
        stream: str,
        group: str,
        consumer: str,
        min_idle_ms: int = 5000,
        count: int = 10,
    ) -> list[EventEnvelope]: ...


class InMemoryEventBus:
    """Lightweight in-memory IEventBus implementation for local/test runs."""

    backend = "memory"

    def __init__(self) -> None:
        self._seq: int = 0
        self._streams: dict[str, list[EventEnvelope]] = {}
        self._delivered: dict[tuple[str, str], list[EventEnvelope]] = {}
        self._acked: dict[tuple[str, str], set[str]] = {}
        self._read_cursor: dict[tuple[str, str], int] = {}

    @property
    def published_events(self) -> list[EventEnvelope]:
        return [env for envelopes in self._streams.values() for env in envelopes]

    def events_for_stream(self, stream: str) -> list[EventEnvelope]:
        return list(self._streams.get(stream, ()))

    async def publish(self, stream: str, event: DomainEvent) -> str:
        self._seq += 1
        message_id = f"{int(datetime.now(UTC).timestamp() * 1000)}-{self._seq}"
        stored_event = (
            event if event.stream == stream else event.model_copy(update={"stream": stream})
        )
        envelope = EventEnvelope(message_id=message_id, stream=stream, event=stored_event)
        self._streams.setdefault(stream, []).append(envelope)
        return message_id

    async def consume(
        self,
        stream: str,
        group: str,
        consumer: str,
        count: int = 10,
        block_ms: int = 100,
    ) -> list[EventEnvelope]:
        del consumer, block_ms
        key = (stream, group)
        items = self._streams.get(stream, [])
        cursor = self._read_cursor.get(key, 0)
        batch = items[cursor : cursor + count]
        self._read_cursor[key] = cursor + len(batch)
        if batch:
            self._delivered.setdefault(key, []).extend(batch)
        return list(batch)

    async def ack(self, stream: str, group: str, message_id: str) -> int:
        key = (stream, group)
        acked = self._acked.setdefault(key, set())
        if message_id in acked:
            return 0
        acked.add(message_id)
        return 1

    async def claim_pending(
        self,
        stream: str,
        group: str,
        consumer: str,
        min_idle_ms: int = 5000,
        count: int = 10,
    ) -> list[EventEnvelope]:
        del consumer, min_idle_ms
        key = (stream, group)
        acked = self._acked.get(key, set())
        pending = [env for env in self._delivered.get(key, ()) if env.message_id not in acked]
        return pending[:count]
