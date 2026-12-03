from typing import Any, Protocol, runtime_checkable

from core.entities.governance import (
    ApprovalItem,
    AuditChainVerification,
    AuditEvent,
    PolicyDecision,
)


@runtime_checkable
class IPiiMasker(Protocol):
    """Port for RA 10173 PII masking across text and nested payloads."""

    def mask_text(self, text: str) -> str: ...

    def mask_payload(self, payload: Any) -> Any: ...


@runtime_checkable
class IPolicyGate(Protocol):
    """Port for Autonomous vs. HITL policy enforcement."""

    async def evaluate(
        self,
        *,
        action_type: str,
        target_ref: str,
        actor: str,
        approval_code: str | None = None,
    ) -> PolicyDecision: ...


@runtime_checkable
class IApprovalRepository(Protocol):
    """Port for HITL approval inbox persistence."""

    async def list_approvals(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
    ) -> list[ApprovalItem]: ...

    async def get_by_code(self, approval_code: str) -> ApprovalItem | None: ...

    async def get_approved_for_target(
        self,
        *,
        action_types: set[str],
        target_ref: str,
        approval_code: str | None = None,
    ) -> ApprovalItem | None: ...

    async def create_approval(self, item: ApprovalItem) -> ApprovalItem: ...

    async def decide_approval(
        self,
        *,
        approval_code: str,
        decision: str,
        decided_by: str,
        decision_notes: str | None = None,
    ) -> ApprovalItem: ...


@runtime_checkable
class IAuditRepository(Protocol):
    """Port for tamper-evident hash-chained audit event persistence."""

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
    ) -> AuditEvent: ...

    async def list_events(
        self,
        *,
        event_type: str | None = None,
        subject_ref: str | None = None,
        limit: int = 100,
    ) -> list[AuditEvent]: ...

    async def verify_chain(self) -> AuditChainVerification: ...
