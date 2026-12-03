from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from container.dependencies import get_learning_service, get_sop_service
from core.entities.auth import AuthenticatedIdentity
from core.entities.governance import LearningRecord, SopRecord
from core.interfaces.governance.i_sop_and_learning import (
    ILearningService,
    ISopLifecycleService,
)
from presentation.api.v1.deps import require_identity, require_roles

router = APIRouter(tags=["sops-and-learning"])

SOP_AUTHOR_ROLES = frozenset(
    {
        "FRAUD_ANALYST",
        "RISK_LEAD",
        "CREDIT_OFFICER",
        "LENDING_OPS",
        "SECOPS",
        "CISO",
        "COMPLIANCE_OFFICER",
        "CCO",
        "CXO",
        "ADMIN",
        "SOP_AUTHOR",
    }
)
SOP_REVIEW_ROLES = frozenset(
    {
        "RISK_LEAD",
        "LENDING_OPS",
        "CISO",
        "CCO",
        "CXO",
        "ADMIN",
        "COMPLIANCE_OFFICER",
        "SOP_REVIEWER",
    }
)


class CreateSopDraftRequest(BaseModel):
    sop_code: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)
    agent_name: str = Field(min_length=1, max_length=64)
    content_md: str = Field(min_length=1)
    version: int = Field(default=1, ge=1)


class RecordFixturesRequest(BaseModel):
    passed: bool
    results: dict[str, Any] = Field(default_factory=dict)


class ReviewDecisionRequest(BaseModel):
    approve: bool
    comment: str = ""


class SuspendSopRequest(BaseModel):
    reason: str = ""


class CreateLearningRequest(BaseModel):
    agent_name: str = Field(min_length=1, max_length=64)
    subject_ref: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=64)
    summary: str = Field(min_length=1)
    confidence: Decimal = Field(default=Decimal("0.8000"), ge=Decimal("0"), le=Decimal("1"))
    source_run_id: UUID | None = None


def _raise_http_for_domain_error(exc: Exception) -> None:
    if isinstance(exc, PermissionError):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if isinstance(exc, ValueError):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    raise exc


@router.post("/sops/drafts", response_model=SopRecord, status_code=status.HTTP_201_CREATED)
async def create_sop_draft(
    body: CreateSopDraftRequest,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(SOP_AUTHOR_ROLES, detail="Insufficient role to create SOP drafts.")
        ),
    ],
    sop_service: Annotated[ISopLifecycleService, Depends(get_sop_service)],
) -> SopRecord:
    """Create a new SOP draft under Maker-Checker governance."""
    try:
        return await sop_service.create_draft(
            sop_code=body.sop_code,
            title=body.title,
            agent_name=body.agent_name,
            content_md=body.content_md,
            author_id=identity.user_id,
            version=body.version,
        )
    except (PermissionError, LookupError, ValueError) as exc:
        _raise_http_for_domain_error(exc)
        raise


@router.get("/sops", response_model=list[SopRecord])
async def list_sops(
    _: Annotated[AuthenticatedIdentity, Depends(require_identity)],
    sop_service: Annotated[ISopLifecycleService, Depends(get_sop_service)],
    agent_name: str | None = None,
    sop_status: str | None = None,
) -> list[SopRecord]:
    """List SOPs optionally filtered by agent_name or status."""
    return await sop_service.list_sops(agent_name=agent_name, status=sop_status)


@router.post("/sops/{sop_id}/fixtures", response_model=SopRecord)
async def record_sop_fixtures(
    sop_id: UUID,
    body: RecordFixturesRequest,
    _: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(
                SOP_AUTHOR_ROLES, detail="Insufficient role to record SOP fixture results."
            )
        ),
    ],
    sop_service: Annotated[ISopLifecycleService, Depends(get_sop_service)],
) -> SopRecord:
    """Record automated fixture test results for an SOP draft."""
    try:
        return await sop_service.record_fixture_results(
            sop_id=sop_id,
            passed=body.passed,
            results=body.results,
        )
    except (PermissionError, LookupError, ValueError) as exc:
        _raise_http_for_domain_error(exc)
        raise


@router.post("/sops/{sop_id}/submit", response_model=SopRecord)
async def submit_sop_for_review(
    sop_id: UUID,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(SOP_AUTHOR_ROLES, detail="Insufficient role to submit SOP for review.")
        ),
    ],
    sop_service: Annotated[ISopLifecycleService, Depends(get_sop_service)],
) -> SopRecord:
    """Submit a fixture-verified SOP draft for Checker review."""
    try:
        return await sop_service.submit_for_review(sop_id=sop_id, actor=identity.user_id)
    except (PermissionError, LookupError, ValueError) as exc:
        _raise_http_for_domain_error(exc)
        raise


@router.post("/sops/{sop_id}/review", response_model=SopRecord)
async def review_sop(
    sop_id: UUID,
    body: ReviewDecisionRequest,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(SOP_REVIEW_ROLES, detail="Insufficient role to review SOP drafts.")
        ),
    ],
    sop_service: Annotated[ISopLifecycleService, Depends(get_sop_service)],
) -> SopRecord:
    """Approve or request changes on an IN_REVIEW SOP (reviewer != author enforced)."""
    try:
        return await sop_service.review_sop(
            sop_id=sop_id,
            reviewer_id=identity.user_id,
            approve=body.approve,
            comment=body.comment,
        )
    except (PermissionError, LookupError, ValueError) as exc:
        _raise_http_for_domain_error(exc)
        raise


@router.post("/sops/{sop_id}/suspend", response_model=SopRecord)
async def suspend_sop(
    sop_id: UUID,
    body: SuspendSopRequest,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(require_roles(SOP_REVIEW_ROLES, detail="Insufficient role to suspend SOPs.")),
    ],
    sop_service: Annotated[ISopLifecycleService, Depends(get_sop_service)],
) -> SopRecord:
    """Suspend an active or pending SOP."""
    try:
        return await sop_service.suspend_sop(
            sop_id=sop_id,
            actor=identity.user_id,
            reason=body.reason,
        )
    except (PermissionError, LookupError, ValueError) as exc:
        _raise_http_for_domain_error(exc)
        raise


@router.post(
    "/learnings/personal",
    response_model=LearningRecord,
    status_code=status.HTTP_201_CREATED,
)
async def add_personal_learning(
    body: CreateLearningRequest,
    identity: Annotated[AuthenticatedIdentity, Depends(require_identity)],
    learning_service: Annotated[ILearningService, Depends(get_learning_service)],
) -> LearningRecord:
    """Create a private personal learning scoped strictly to the caller's user_id."""
    try:
        return await learning_service.add_personal_learning(
            user_id=identity.user_id,
            agent_name=body.agent_name,
            subject_ref=body.subject_ref,
            category=body.category,
            summary=body.summary,
            confidence=body.confidence,
            source_run_id=body.source_run_id,
        )
    except (PermissionError, LookupError, ValueError) as exc:
        _raise_http_for_domain_error(exc)
        raise


@router.get("/learnings/personal", response_model=list[LearningRecord])
async def list_personal_learnings(
    identity: Annotated[AuthenticatedIdentity, Depends(require_identity)],
    learning_service: Annotated[ILearningService, Depends(get_learning_service)],
    agent_name: str | None = None,
) -> list[LearningRecord]:
    """List personal learnings visible exclusively to the authenticated caller."""
    return await learning_service.list_personal_learnings(
        user_id=identity.user_id,
        agent_name=agent_name,
    )


@router.post(
    "/learnings/global",
    response_model=LearningRecord,
    status_code=status.HTTP_201_CREATED,
)
async def propose_global_learning(
    body: CreateLearningRequest,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(
                SOP_AUTHOR_ROLES, detail="Insufficient role to propose global learnings."
            )
        ),
    ],
    learning_service: Annotated[ILearningService, Depends(get_learning_service)],
) -> LearningRecord:
    """Propose a global learning (rejects unmasked RA 10173 Philippine PII)."""
    try:
        return await learning_service.propose_global_learning(
            proposer_id=identity.user_id,
            agent_name=body.agent_name,
            subject_ref=body.subject_ref,
            category=body.category,
            summary=body.summary,
            confidence=body.confidence,
            source_run_id=body.source_run_id,
        )
    except (PermissionError, LookupError, ValueError) as exc:
        _raise_http_for_domain_error(exc)
        raise


@router.get("/learnings/global", response_model=list[LearningRecord])
async def list_global_learnings(
    _: Annotated[AuthenticatedIdentity, Depends(require_identity)],
    learning_service: Annotated[ILearningService, Depends(get_learning_service)],
    agent_name: str | None = None,
    learning_status: str | None = None,
) -> list[LearningRecord]:
    """List global learning proposals and approved records."""
    return await learning_service.list_global_learnings(
        agent_name=agent_name,
        status=learning_status,
    )


@router.post("/learnings/global/{learning_id}/review", response_model=LearningRecord)
async def review_global_learning(
    learning_id: UUID,
    body: ReviewDecisionRequest,
    identity: Annotated[
        AuthenticatedIdentity,
        Depends(
            require_roles(
                SOP_REVIEW_ROLES, detail="Insufficient role to review global learnings."
            )
        ),
    ],
    learning_service: Annotated[ILearningService, Depends(get_learning_service)],
) -> LearningRecord:
    """Approve or reject a global learning proposal (reviewer != proposer enforced)."""
    try:
        return await learning_service.review_global_learning(
            learning_id=learning_id,
            reviewer_id=identity.user_id,
            approve=body.approve,
            comment=body.comment,
        )
    except (PermissionError, LookupError, ValueError) as exc:
        _raise_http_for_domain_error(exc)
        raise
