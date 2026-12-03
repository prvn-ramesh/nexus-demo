from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from pydantic import AliasChoices, BaseModel, Field

from container.dependencies import get_nexus_orchestrator, get_nexus_thread_repository
from core.entities.auth import AuthenticatedIdentity
from core.entities.nexus import NexusAskResult, NexusThreadSummary
from core.interfaces.agents.nexus_orchestrator.i_nexus_orchestrator import INexusOrchestrator
from core.interfaces.repositories.i_nexus_thread_repo import INexusThreadRepository
from presentation.api.v1.deps import require_identity, require_roles

router = APIRouter(prefix="/nexus", tags=["nexus"])

NEXUS_ASK_ALLOWED_ROLES = frozenset(
    {
        "CXO",
        "ADMIN",
        "AUDITOR",
        "FRAUD_ANALYST",
        "RISK_LEAD",
        "CREDIT_OFFICER",
        "LENDING_OPS",
        "SECOPS",
        "CISO",
        "COMPLIANCE_OFFICER",
        "CCO",
    }
)
NEXUS_THREAD_PRIVILEGED_ROLES = frozenset({"CXO", "AUDITOR", "ADMIN"})


class NexusAskRequest(BaseModel):
    """Executive orchestration request supporting JSON or SSE streaming."""

    prompt: str = Field(
        min_length=1,
        validation_alias=AliasChoices("prompt", "user_prompt", "question"),
    )
    channel: str = Field(default="web", min_length=1, max_length=32)
    thread_id: UUID | str | None = None
    correlation_id: str = ""
    stream: bool = False


@router.post("/ask", response_model=NexusAskResult)
async def nexus_ask(
    request: Request,
    body: NexusAskRequest,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(
                NEXUS_ASK_ALLOWED_ROLES,
                detail="Insufficient role to access Nexus executive orchestrator.",
            )
        ),
    ],
    orchestrator: Annotated[INexusOrchestrator, Depends(get_nexus_orchestrator)],
) -> NexusAskResult | StreamingResponse:
    """Invoke Nexus CXO orchestrator in JSON mode or Server-Sent Events (SSE) mode."""
    accept = request.headers.get("accept", "")
    wants_sse = body.stream or "text/event-stream" in accept.lower()
    if wants_sse:

        async def _event_stream() -> AsyncIterator[str]:
            async for event in orchestrator.stream_ask(
                identity.user_id,
                user_prompt=body.prompt,
                caller_roles=identity.roles,
                channel=body.channel,
                thread_id=body.thread_id,
                correlation_id=body.correlation_id,
            ):
                yield event.to_sse()

        return StreamingResponse(
            _event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",
            },
        )

    return await orchestrator.respond(
        identity.user_id,
        user_prompt=body.prompt,
        caller_roles=identity.roles,
        channel=body.channel,
        thread_id=body.thread_id,
        correlation_id=body.correlation_id,
    )


@router.get("/threads/{thread_id}", response_model=NexusThreadSummary)
async def get_nexus_thread(
    thread_id: str,
    identity: Annotated[AuthenticatedIdentity, Depends(require_identity)],
    thread_repo: Annotated[INexusThreadRepository, Depends(get_nexus_thread_repository)],
) -> NexusThreadSummary:
    """Fetch persisted messages and execution runs for a Nexus thread (owner/CXO/AUDITOR)."""
    summary = await thread_repo.get_thread_summary(thread_id)
    if summary is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Nexus thread '{thread_id}' not found.",
        )
    caller_roles = {role.strip().upper() for role in identity.roles if role.strip()}
    if summary.user_id != identity.user_id and not (caller_roles & NEXUS_THREAD_PRIVILEGED_ROLES):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions to view this Nexus thread.",
        )
    return summary
