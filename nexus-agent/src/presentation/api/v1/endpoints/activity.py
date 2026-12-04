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


async def recent_bank_entries() -> list[dict[str, str]]:
    """Inspect recent entries without advancing or acknowledging any consumer group."""
    async with Redis.from_url(
        settings.REDIS_URL, decode_responses=True, socket_connect_timeout=1, socket_timeout=1
    ) as client:
        streams = (STREAM_TX_EVENTS, STREAM_OTP_EVENTS)
        async with client.pipeline(transaction=False) as pipe:
            for stream in streams:
                pipe.xrevrange(stream, count=32)
            batches = await pipe.execute()
    return [
        {
            "source": stream,
            "message": fields.get("event_type", "Published"),
            "correlation_id": fields.get("correlation_id", ""),
            "id": entry_id,
        }
        for stream, entries in zip(streams, batches, strict=True)
        for entry_id, fields in entries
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
