"""Redis Streams implementation of the IEventBus port.

Kafka Swap Seam:
    All producers and consumers depend solely on ``core.interfaces.events.i_event_bus.IEventBus``
    (``publish``, ``consume``, ``ack``, ``claim_pending``) and ``DomainEvent`` / ``EventEnvelope``.
    To swap Redis Streams for Apache Kafka / Redpanda without modifying domain, application, or
    presentation code:
      1. Leave ``core/interfaces/events/i_event_bus.py`` untouched.
      2. Add ``KafkaEventBus(IEventBus)`` in ``infrastructure/events/kafka_bus.py`` mapping
         ``stream -> topic``, ``group -> consumer group.id``, and ``claim_pending -> retry/DLQ``.
      3. Select ``KafkaEventBus`` in ``container/dependencies.py::get_event_bus()``.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import redis.asyncio as aioredis
from redis.exceptions import ResponseError

from core.interfaces.events.i_event_bus import DomainEvent, EventEnvelope, IEventBus

STREAM_TX_EVENTS = "bank.tx.events"
STREAM_OTP_EVENTS = "bank.otp.events"
STREAM_SEC_EVENTS = "bank.sec.events"
STREAM_MAIL_INBOUND = "bank.mail.inbound"
STREAM_AUDIT_EVENTS = "nexus.audit.events"

STANDARD_STREAMS = (
    STREAM_TX_EVENTS,
    STREAM_OTP_EVENTS,
    STREAM_SEC_EVENTS,
    STREAM_MAIL_INBOUND,
    STREAM_AUDIT_EVENTS,
)


def _decode(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8")
    return str(value)


def _decode_fields(raw_fields: dict[Any, Any]) -> dict[str, str]:
    return {_decode(k): _decode(v) for k, v in raw_fields.items()}


def _deserialize_envelope(stream: str, raw_id: Any, raw_fields: dict[Any, Any]) -> EventEnvelope:
    message_id = _decode(raw_id)
    fields = _decode_fields(raw_fields)
    raw_payload = fields.get("payload", "{}")
    payload = json.loads(raw_payload) if isinstance(raw_payload, str) else dict(raw_payload)
    occurred_raw = fields.get("occurred_at")
    occurred_at = datetime.fromisoformat(occurred_raw) if occurred_raw else datetime.now(UTC)
    event = DomainEvent(
        event_id=fields.get("event_id") or message_id,
        stream=fields.get("stream") or stream,
        event_type=fields.get("event_type") or "UNKNOWN",
        correlation_id=fields.get("correlation_id", ""),
        payload=payload if isinstance(payload, dict) else {"value": payload},
        occurred_at=occurred_at,
    )
    return EventEnvelope(message_id=message_id, stream=stream, event=event)


class RedisStreamsEventBus(IEventBus):
    """Durable stream-based event bus backed by Redis Streams consumer groups."""

    backend = "redis_streams"

    def __init__(
        self,
        *,
        redis_url: str = "redis://localhost:6379/0",
        client: Any | None = None,
        max_retries: int = 3,
    ) -> None:
        if max_retries < 1:
            raise ValueError("max_retries must be >= 1")
        self._redis_url = redis_url
        self._client = client
        self._owns_client = client is None
        self._max_retries = max_retries

    def _get_client(self) -> Any:
        if self._client is None:
            self._client = aioredis.from_url(self._redis_url, decode_responses=True)
        return self._client

    async def close(self) -> None:
        """Close the underlying Redis client if owned by this bus."""
        if self._owns_client and self._client is not None:
            await self._client.aclose()
            self._client = None

    async def _ensure_group(self, stream: str, group: str) -> None:
        client = self._get_client()
        try:
            await client.xgroup_create(name=stream, groupname=group, id="0", mkstream=True)
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def publish(self, stream: str, event: DomainEvent) -> str:
        client = self._get_client()
        stored_event = (
            event if event.stream == stream else event.model_copy(update={"stream": stream})
        )
        fields = {
            "event_id": stored_event.event_id,
            "stream": stored_event.stream,
            "event_type": stored_event.event_type,
            "correlation_id": stored_event.correlation_id,
            "payload": json.dumps(stored_event.payload, default=str),
            "occurred_at": stored_event.occurred_at.isoformat(),
        }
        msg_id = await client.xadd(stream, fields)
        return _decode(msg_id)

    async def consume(
        self,
        stream: str,
        group: str,
        consumer: str,
        count: int = 10,
        block_ms: int = 100,
    ) -> list[EventEnvelope]:
        await self._ensure_group(stream, group)
        client = self._get_client()
        response = await client.xreadgroup(
            groupname=group,
            consumername=consumer,
            streams={stream: ">"},
            count=count,
            block=block_ms,
        )
        if not response:
            return []

        envelopes: list[EventEnvelope] = []
        for _stream_name, entries in response:
            for raw_id, raw_fields in entries:
                if raw_fields is None:
                    continue
                envelopes.append(_deserialize_envelope(stream, raw_id, raw_fields))
        return envelopes

    async def ack(self, stream: str, group: str, message_id: str) -> int:
        client = self._get_client()
        return int(await client.xack(stream, group, message_id))

    async def move_to_dlq(
        self,
        stream: str,
        group: str,
        message_id: str,
        event: DomainEvent | None = None,
        *,
        reason: str = "max_retries_exceeded",
        delivery_count: int | None = None,
    ) -> str:
        """Route a poisoned/exceeded stream entry to ``<stream>.dlq`` and XACK the source."""
        client = self._get_client()
        dlq_stream = f"{stream}.dlq"
        if event is None:
            payload: dict[str, Any] = {}
            event_id = message_id
            event_type = "DLQ_DEAD_LETTER"
            correlation_id = ""
            occurred_at = datetime.now(UTC).isoformat()
        else:
            payload = dict(event.payload)
            event_id = event.event_id
            event_type = event.event_type
            correlation_id = event.correlation_id
            occurred_at = event.occurred_at.isoformat()

        dlq_fields = {
            "event_id": event_id,
            "stream": dlq_stream,
            "event_type": event_type,
            "correlation_id": correlation_id,
            "payload": json.dumps(
                {
                    "original_stream": stream,
                    "consumer_group": group,
                    "original_message_id": message_id,
                    "dlq_reason": reason,
                    "delivery_count": delivery_count,
                    "event_payload": payload,
                },
                default=str,
            ),
            "occurred_at": occurred_at,
        }
        dlq_id = await client.xadd(dlq_stream, dlq_fields)
        await self.ack(stream, group, message_id)
        return _decode(dlq_id)

    async def _get_delivery_counts(
        self, stream: str, group: str, message_ids: list[str]
    ) -> dict[str, int]:
        if not message_ids:
            return {}
        client = self._get_client()
        counts: dict[str, int] = {}
        for msg_id in message_ids:
            pending = await client.xpending_range(
                name=stream,
                groupname=group,
                min=msg_id,
                max=msg_id,
                count=1,
            )
            if pending:
                entry = pending[0]
                counts[msg_id] = int(entry.get("times_delivered", 1))
        return counts

    async def claim_pending(
        self,
        stream: str,
        group: str,
        consumer: str,
        min_idle_ms: int = 5000,
        count: int = 10,
    ) -> list[EventEnvelope]:
        await self._ensure_group(stream, group)
        client = self._get_client()
        result = await client.xautoclaim(
            name=stream,
            groupname=group,
            consumername=consumer,
            min_idle_time=min_idle_ms,
            start_id="0-0",
            count=count,
        )
        claimed_entries = (
            result[1] if isinstance(result, (list, tuple)) and len(result) >= 2 else []
        )
        if not claimed_entries:
            return []

        envelopes: list[EventEnvelope] = []
        valid_ids: list[str] = []
        for raw_id, raw_fields in claimed_entries:
            if raw_fields is None:
                continue
            env = _deserialize_envelope(stream, raw_id, raw_fields)
            envelopes.append(env)
            valid_ids.append(env.message_id)

        delivery_counts = await self._get_delivery_counts(stream, group, valid_ids)
        ready: list[EventEnvelope] = []
        for env in envelopes:
            deliveries = delivery_counts.get(env.message_id, 1)
            if deliveries > self._max_retries:
                await self.move_to_dlq(
                    stream,
                    group,
                    env.message_id,
                    env.event,
                    reason="max_retries_exceeded",
                    delivery_count=deliveries,
                )
            else:
                ready.append(env)
        return ready
