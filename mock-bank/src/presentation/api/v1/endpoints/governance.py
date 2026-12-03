from datetime import UTC, datetime
from decimal import Decimal
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel

from container.dependencies import get_approval_repo, get_audit_repo, get_pii_masker
from core.entities.governance import ApprovalItem, AuditChainVerification, AuditEvent
from core.interfaces.governance.i_governance import (
    IApprovalRepository,
    IAuditRepository,
    IPiiMasker,
)

approvals_router = APIRouter(prefix="/approvals/api/v1", tags=["approvals"])
audit_router = APIRouter(prefix="/audit/api/v1", tags=["audit"])


class CreateApprovalRequest(BaseModel):
    approval_code: str | None = None
    action_type: str
    policy_name: str
    requester: str
    target_ref: str
    amount: Decimal | None = None
    currency: str = "PHP"
    reason: str
    correlation_id: str = ""


class DecideApprovalRequest(BaseModel):
    decision: str
    decided_by: str
    decision_notes: str | None = None
    correlation_id: str = ""


@approvals_router.get("/", response_model=list[ApprovalItem])
async def list_approvals(
    approval_repo: Annotated[IApprovalRepository, Depends(get_approval_repo)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[ApprovalItem]:
    return await approval_repo.list_approvals(status=status_filter, limit=limit)


@approvals_router.post("/", response_model=ApprovalItem, status_code=status.HTTP_201_CREATED)
async def create_approval(
    body: CreateApprovalRequest,
    approval_repo: Annotated[IApprovalRepository, Depends(get_approval_repo)],
    audit_repo: Annotated[IAuditRepository, Depends(get_audit_repo)],
    pii_masker: Annotated[IPiiMasker, Depends(get_pii_masker)],
) -> ApprovalItem:
    item = ApprovalItem(
        id=uuid4(),
        approval_code=body.approval_code or f"APR-{uuid4().hex[:6].upper()}",
        action_type=body.action_type.strip().upper(),
        policy_name=body.policy_name,
        requester=body.requester,
        target_ref=body.target_ref,
        amount=body.amount,
        currency=body.currency,
        reason=body.reason,
        status="PENDING",
        created_at=datetime.now(UTC),
    )
    created = await approval_repo.create_approval(item)
    await audit_repo.append_event(
        event_type="APPROVAL_REQUESTED",
        actor=created.requester,
        subject_ref=created.target_ref,
        policy_name=created.policy_name,
        outcome="PENDING",
        details=pii_masker.mask_payload(
            {
                "approval_code": created.approval_code,
                "action_type": created.action_type,
                "reason": created.reason,
            }
        ),
        correlation_id=body.correlation_id or str(uuid4()),
    )
    return created


@approvals_router.post("/{approval_code}/decide", response_model=ApprovalItem)
async def decide_approval(
    approval_code: str,
    body: DecideApprovalRequest,
    approval_repo: Annotated[IApprovalRepository, Depends(get_approval_repo)],
    audit_repo: Annotated[IAuditRepository, Depends(get_audit_repo)],
    pii_masker: Annotated[IPiiMasker, Depends(get_pii_masker)],
) -> ApprovalItem:
    corr_id = body.correlation_id or str(uuid4())
    try:
        decided = await approval_repo.decide_approval(
            approval_code=approval_code,
            decision=body.decision,
            decided_by=body.decided_by,
            decision_notes=body.decision_notes,
        )
    except PermissionError as exc:
        await audit_repo.append_event(
            event_type="APPROVAL_DECISION",
            actor=body.decided_by,
            subject_ref=approval_code,
            policy_name="Maker-Checker Separation",
            outcome="DENIED",
            details=pii_masker.mask_payload({"reason": str(exc)}),
            correlation_id=corr_id,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    await audit_repo.append_event(
        event_type="APPROVAL_DECISION",
        actor=decided.decided_by or body.decided_by,
        subject_ref=decided.target_ref,
        policy_name=decided.policy_name,
        outcome=decided.status,
        details=pii_masker.mask_payload(
            {
                "approval_code": decided.approval_code,
                "action_type": decided.action_type,
                "decision_notes": decided.decision_notes,
            }
        ),
        correlation_id=corr_id,
    )
    return decided


@audit_router.get("/events", response_model=list[AuditEvent])
async def list_audit_events(
    audit_repo: Annotated[IAuditRepository, Depends(get_audit_repo)],
    event_type: str | None = None,
    subject_ref: str | None = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[AuditEvent]:
    return await audit_repo.list_events(
        event_type=event_type, subject_ref=subject_ref, limit=limit
    )


@audit_router.get("/verify-chain", response_model=AuditChainVerification)
async def verify_audit_chain(
    audit_repo: Annotated[IAuditRepository, Depends(get_audit_repo)],
) -> AuditChainVerification:
    return await audit_repo.verify_chain()
