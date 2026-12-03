from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.entities.governance import ApprovalItem, AuditChainVerification, AuditEvent
from core.interfaces.governance.i_governance import IApprovalRepository, IAuditRepository
from domain.services.hash_chain import (
    GENESIS_HASH,
    build_audit_payload,
    compute_chain_hash,
    compute_payload_hash,
    verify_audit_chain,
)
from infrastructure.postgresql.models.governance import ApprovalInboxModel, AuditEventModel


def _utcnow() -> datetime:
    return datetime.now(UTC)


class PostgresApprovalRepository(IApprovalRepository):
    """PostgreSQL adapter for HITL approvals_inbox with Maker != Checker guard."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_approvals(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[ApprovalItem]:
        stmt = select(ApprovalInboxModel).order_by(ApprovalInboxModel.created_at.desc())
        if status:
            stmt = stmt.where(ApprovalInboxModel.status == status.upper())
        rows = (await self._session.execute(stmt.limit(limit))).scalars().all()
        return [ApprovalItem.model_validate(r) for r in rows]

    async def get_by_code(self, approval_code: str) -> ApprovalItem | None:
        stmt = select(ApprovalInboxModel).where(
            ApprovalInboxModel.approval_code == approval_code
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return ApprovalItem.model_validate(row) if row is not None else None

    async def get_approved_for_target(
        self,
        *,
        action_types: set[str],
        target_ref: str,
        approval_code: str | None = None,
    ) -> ApprovalItem | None:
        stmt = select(ApprovalInboxModel).where(
            ApprovalInboxModel.action_type.in_(action_types),
            ApprovalInboxModel.target_ref == target_ref,
            ApprovalInboxModel.status == "APPROVED",
        )
        if approval_code:
            stmt = stmt.where(ApprovalInboxModel.approval_code == approval_code)
        stmt = stmt.order_by(ApprovalInboxModel.decided_at.desc())
        row = (await self._session.execute(stmt.limit(1))).scalar_one_or_none()
        return ApprovalItem.model_validate(row) if row is not None else None

    async def create_approval(self, item: ApprovalItem) -> ApprovalItem:
        model = ApprovalInboxModel(
            id=item.id,
            approval_code=item.approval_code,
            action_type=item.action_type.upper(),
            policy_name=item.policy_name,
            requester=item.requester,
            target_ref=item.target_ref,
            amount=item.amount,
            currency=item.currency,
            reason=item.reason,
            status=item.status.upper(),
            decided_by=item.decided_by,
            decision_notes=item.decision_notes,
            created_at=item.created_at,
            decided_at=item.decided_at,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return ApprovalItem.model_validate(model)

    async def decide_approval(
        self,
        *,
        approval_code: str,
        decision: str,
        decided_by: str,
        decision_notes: str | None = None,
    ) -> ApprovalItem:
        stmt = (
            select(ApprovalInboxModel)
            .where(ApprovalInboxModel.approval_code == approval_code)
            .with_for_update()
        )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            raise LookupError(f"Approval '{approval_code}' not found.")

        normalized_decision = decision.strip().upper()
        if normalized_decision not in {"APPROVED", "REJECTED"}:
            raise ValueError("Decision must be APPROVED or REJECTED.")
        if not decided_by.strip():
            raise ValueError("decided_by must not be empty.")
        if row.requester.strip().lower() == decided_by.strip().lower():
            raise PermissionError(
                f"Maker-checker violation: requester and approver ('{decided_by}') must differ."
            )
        if row.status != "PENDING":
            raise ValueError(f"Approval '{approval_code}' is already {row.status}.")

        row.status = normalized_decision
        row.decided_by = decided_by.strip()
        row.decision_notes = decision_notes
        row.decided_at = _utcnow()
        await self._session.commit()
        await self._session.refresh(row)
        return ApprovalItem.model_validate(row)


class PostgresAuditRepository(IAuditRepository):
    """PostgreSQL adapter for hash-chained audit_events."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def append_event(
        self,
        *,
        event_type: str,
        actor: str,
        subject_ref: str,
        outcome: str,
        policy_name: str | None = None,
        details: dict[str, Any] | None = None,
        correlation_id: str = "",
    ) -> AuditEvent:
        latest_stmt = (
            select(AuditEventModel)
            .order_by(AuditEventModel.created_at.desc(), AuditEventModel.id.desc())
            .limit(1)
            .with_for_update()
        )
        latest = (await self._session.execute(latest_stmt)).scalar_one_or_none()
        prev_hash = (
            GENESIS_HASH
            if latest is None
            else compute_chain_hash(latest.prev_hash, latest.payload_hash)
        )

        now = _utcnow()
        payload_dict = details or {}
        payload_hash = compute_payload_hash(
            build_audit_payload(
                event_type=event_type,
                actor=actor,
                subject_ref=subject_ref,
                policy_name=policy_name,
                outcome=outcome,
                details=payload_dict,
                correlation_id=correlation_id,
                created_at=now,
            )
        )
        model = AuditEventModel(
            id=uuid4(),
            event_type=event_type,
            actor=actor,
            subject_ref=subject_ref,
            policy_name=policy_name,
            outcome=outcome,
            details=payload_dict,
            correlation_id=correlation_id,
            payload_hash=payload_hash,
            prev_hash=prev_hash,
            created_at=now,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return AuditEvent.model_validate(model)

    async def list_events(
        self,
        *,
        event_type: str | None = None,
        subject_ref: str | None = None,
        limit: int = 100,
    ) -> list[AuditEvent]:
        stmt = select(AuditEventModel).order_by(
            AuditEventModel.created_at.desc(), AuditEventModel.id.desc()
        )
        if event_type:
            stmt = stmt.where(AuditEventModel.event_type == event_type)
        if subject_ref:
            stmt = stmt.where(AuditEventModel.subject_ref == subject_ref)
        rows = (await self._session.execute(stmt.limit(limit))).scalars().all()
        return [AuditEvent.model_validate(r) for r in rows]

    async def verify_chain(self) -> AuditChainVerification:
        stmt = select(AuditEventModel).order_by(
            AuditEventModel.created_at.asc(), AuditEventModel.id.asc()
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        events = [AuditEvent.model_validate(r) for r in rows]
        return verify_audit_chain(events)
