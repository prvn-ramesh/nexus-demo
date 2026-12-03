from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import AliasChoices, BaseModel, Field

from container.dependencies import (
    get_charlie_agent,
    get_frank_agent,
    get_louis_agent,
    get_sarah_agent,
)
from core.entities.auth import AuthenticatedIdentity
from core.interfaces.agents.charlie_compliance.i_charlie_agent import ICharlieAgent
from core.interfaces.agents.frank_fraud.i_frank_agent import IFrankAgent
from core.interfaces.agents.louis_underwriting.i_louis_agent import ILouisAgent
from core.interfaces.agents.sarah_security.i_sarah_agent import ISarahAgent
from presentation.api.v1.deps import require_roles

router = APIRouter(prefix="/agents", tags=["agents"])

FRANK_ALLOWED_ROLES = frozenset({"FRAUD_ANALYST", "RISK_LEAD", "CXO", "ADMIN"})
LOUIS_ALLOWED_ROLES = frozenset({"CREDIT_OFFICER", "LENDING_OPS", "CXO", "ADMIN"})
SARAH_ALLOWED_ROLES = frozenset({"SECOPS", "CISO", "CXO", "ADMIN"})
CHARLIE_ALLOWED_ROLES = frozenset({"COMPLIANCE_OFFICER", "CCO", "CXO", "ADMIN"})


class AgentRespondRequest(BaseModel):
    """Request payload for direct agent invocation."""

    prompt: str = Field(
        min_length=1,
        validation_alias=AliasChoices("prompt", "user_prompt"),
    )
    correlation_id: str = ""


class AgentRespondResponse(BaseModel):
    """Response payload returned by an agent endpoint."""

    agent: str
    actor: str
    correlation_id: str = ""
    output: str


@router.post("/frank/respond", response_model=AgentRespondResponse)
async def frank_respond(
    body: AgentRespondRequest,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(
                FRANK_ALLOWED_ROLES,
                detail="Insufficient role to access Frank fraud agent.",
            )
        ),
    ],
    frank_agent: Annotated[IFrankAgent, Depends(get_frank_agent)],
) -> AgentRespondResponse:
    """Invoke Frank directly for fraud analyst and executive investigations."""
    output = await frank_agent.respond(
        identity.user_id,
        user_prompt=body.prompt,
        correlation_id=body.correlation_id,
    )
    return AgentRespondResponse(
        agent="frank",
        actor=identity.user_id,
        correlation_id=body.correlation_id,
        output=output,
    )


@router.post("/louis/respond", response_model=AgentRespondResponse)
async def louis_respond(
    body: AgentRespondRequest,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(
                LOUIS_ALLOWED_ROLES,
                detail="Insufficient role to access Louis underwriting agent.",
            )
        ),
    ],
    louis_agent: Annotated[ILouisAgent, Depends(get_louis_agent)],
) -> AgentRespondResponse:
    """Invoke Louis directly for credit officer and lending operations inquiries."""
    output = await louis_agent.respond(
        identity.user_id,
        user_prompt=body.prompt,
        correlation_id=body.correlation_id,
    )
    return AgentRespondResponse(
        agent="louis",
        actor=identity.user_id,
        correlation_id=body.correlation_id,
        output=output,
    )


@router.post("/sarah/respond", response_model=AgentRespondResponse)
async def sarah_respond(
    body: AgentRespondRequest,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(
                SARAH_ALLOWED_ROLES,
                detail="Insufficient role to access Sarah security agent.",
            )
        ),
    ],
    sarah_agent: Annotated[ISarahAgent, Depends(get_sarah_agent)],
) -> AgentRespondResponse:
    """Invoke Sarah directly for SecOps and CISO threat/SBOM investigations."""
    output = await sarah_agent.respond(
        identity.user_id,
        user_prompt=body.prompt,
        correlation_id=body.correlation_id,
    )
    return AgentRespondResponse(
        agent="sarah",
        actor=identity.user_id,
        correlation_id=body.correlation_id,
        output=output,
    )


@router.post("/charlie/respond", response_model=AgentRespondResponse)
async def charlie_respond(
    body: AgentRespondRequest,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(
                CHARLIE_ALLOWED_ROLES,
                detail="Insufficient role to access Charlie compliance agent.",
            )
        ),
    ],
    charlie_agent: Annotated[ICharlieAgent, Depends(get_charlie_agent)],
) -> AgentRespondResponse:
    """Invoke Charlie directly for compliance officer and CCO BSP inquiries."""
    output = await charlie_agent.respond(
        identity.user_id,
        user_prompt=body.prompt,
        correlation_id=body.correlation_id,
    )
    return AgentRespondResponse(
        agent="charlie",
        actor=identity.user_id,
        correlation_id=body.correlation_id,
        output=output,
    )
