import json
from typing import Annotated

from fastapi import APIRouter, Depends
from redis.asyncio import Redis
from redis.exceptions import RedisError

from core.config import settings
from core.entities.auth import AuthenticatedIdentity
from domain.services.runtime_activity import activity
from infrastructure.workers.frank_stream_worker import STREAM_OTP_EVENTS, STREAM_TX_EVENTS
from presentation.api.v1.deps import require_roles

router = APIRouter(tags=["activity"])
MONITOR_ROLES = frozenset({"ADMIN", "CXO", "FRAUD_ANALYST", "RISK_LEAD"})


SESSION_EVENT_LABELS = {
    "LOCATION_CHANGED": "Location",
    "WIFI_NETWORK_CHANGED": "Wi-Fi access point and signal",
    "DEVICE_MAC_CHANGED": "Device Wi-Fi MAC",
    "SIM_CHANGED": "SIM profile",
}


def publication_message(stream: str, fields: dict[str, str]) -> str | None:
    event_type = fields.get("event_type", "Published")
    if stream == "bank.sec.events" and event_type not in SESSION_EVENT_LABELS:
        return None
    try:
        payload = json.loads(fields.get("payload", "{}"))
    except ValueError:
        payload = {}
    if stream == STREAM_OTP_EVENTS and isinstance(payload, dict):
        status = payload.get("status")
        if status in ("FAILED", "VERIFIED"):
            return f"OTP {status.lower()}"
    if (
        stream == STREAM_TX_EVENTS
        and isinstance(payload, dict)
        and payload.get("tx_type") == "DEBIT"
    ):
        return "Debit posted"
    if stream != "bank.sec.events":
        return event_type
    if not isinstance(payload, dict) or payload.get("source") != "fraud-spike-simulator":
        return None
    metadata = payload.get("metadata")
    label = SESSION_EVENT_LABELS[event_type]
    if (
        isinstance(metadata, dict)
        and isinstance(metadata.get("before"), str)
        and isinstance(metadata.get("after"), str)
    ):
        return f"{label} · {metadata['before'][:120]} → {metadata['after'][:120]}"
    return label


async def recent_bank_entries() -> list[dict[str, str]]:
    """Inspect recent entries without advancing or acknowledging any consumer group."""
    async with Redis.from_url(
        settings.REDIS_URL, decode_responses=True, socket_connect_timeout=1, socket_timeout=1
    ) as client:
        streams = (STREAM_TX_EVENTS, STREAM_OTP_EVENTS, "bank.sec.events")
        async with client.pipeline(transaction=False) as pipe:
            for stream in streams:
                pipe.xrevrange(stream, count=32)
            batches = await pipe.execute()
    return [
        {
            "source": stream,
            "message": message,
            "correlation_id": fields.get("correlation_id", ""),
            "id": entry_id,
        }
        for stream, entries in zip(streams, batches, strict=True)
        for entry_id, fields in entries
        if (message := publication_message(stream, fields)) is not None
    ]


@router.get("/activity")
async def runtime_activity(
    identity: Annotated[AuthenticatedIdentity, Depends(require_roles(MONITOR_ROLES))],
) -> dict:
    snapshot = activity.snapshot()
    if not {"ADMIN", "CXO"}.intersection(role.upper() for role in identity.roles):
        snapshot["active"] = {"Frank": snapshot["active"].get("Frank", 0)}
        snapshot["events"] = [
            event for event in snapshot["events"] if event["source"] in {"Frank", "Fraud API"}
        ]
    try:
        entries = await recent_bank_entries()
    except RedisError:
        return {**snapshot, "streams": [], "redis_available": False}
    return {**snapshot, "streams": entries, "redis_available": True}
