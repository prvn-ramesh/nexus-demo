from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from container.dependencies import get_event_bus, get_pii_masker, get_security_port
from core.entities.ops import ApiPatLog, SbomFinding
from core.interfaces.bank.i_bank_ports import ISecurityPort
from core.interfaces.events.i_event_bus import DomainEvent, IEventBus
from core.interfaces.governance.i_governance import IPiiMasker

router = APIRouter(prefix="/security/api/v1", tags=["security"])


class SecurityEventIngestRequest(BaseModel):
    event_type: str = Field(min_length=1, max_length=64)
    severity: str = Field(default="HIGH", min_length=1, max_length=24)
    source: str = Field(default="security-sensor", min_length=1, max_length=120)
    title: str = ""
    description: str = ""
    target_ref: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    actor: str = "security-ingest"
    correlation_id: str = ""


class SecurityEventIngestResponse(BaseModel):
    status: str = "accepted"
    stream: str
    message_id: str
    backend: str
    event_id: str
    event_type: str
    correlation_id: str


@router.get("/sbom", response_model=list[SbomFinding])
async def list_sbom_findings(
    security_port: Annotated[ISecurityPort, Depends(get_security_port)],
    service_name: str | None = None,
    package_name: str | None = None,
    reachable_only: bool = False,
) -> list[SbomFinding]:
    return await security_port.list_sbom_findings(
        service_name=service_name,
        package_name=package_name,
        reachable_only=reachable_only,
    )


@router.get("/pat-logs", response_model=list[ApiPatLog])
async def list_pat_logs(
    security_port: Annotated[ISecurityPort, Depends(get_security_port)],
    anomalous_only: bool = False,
    token_id: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[ApiPatLog]:
    return await security_port.list_pat_logs(
        anomalous_only=anomalous_only,
        token_id=token_id,
        limit=limit,
    )


@router.post(
    "/events",
    response_model=SecurityEventIngestResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def ingest_security_event(
    body: SecurityEventIngestRequest,
    event_bus: Annotated[IEventBus, Depends(get_event_bus)],
    pii_masker: Annotated[IPiiMasker, Depends(get_pii_masker)],
) -> SecurityEventIngestResponse:
    norm_type = body.event_type.strip().upper()
    norm_severity = body.severity.strip().upper()
    corr_id = body.correlation_id or str(uuid4())
    masked_payload = pii_masker.mask_payload(
        {
            "severity": norm_severity,
            "source": body.source.strip(),
            "title": body.title,
            "description": body.description,
            "target_ref": body.target_ref,
            "actor": body.actor,
            "metadata": body.metadata,
        }
    )
    event = DomainEvent(
        stream="bank.sec.events",
        event_type=norm_type,
        correlation_id=corr_id,
        payload=masked_payload,
    )
    message_id = await event_bus.publish("bank.sec.events", event)
    return SecurityEventIngestResponse(
        status="accepted",
        stream="bank.sec.events",
        message_id=message_id,
        backend=event_bus.backend,
        event_id=event.event_id,
        event_type=event.event_type,
        correlation_id=corr_id,
    )
