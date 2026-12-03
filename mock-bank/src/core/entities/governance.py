from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _EntityBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class ApprovalItem(_EntityBase):
    id: UUID
    approval_code: str
    action_type: str
    policy_name: str
    requester: str
    target_ref: str
    amount: Decimal | None = None
    currency: str = "PHP"
    reason: str
    status: str
    decided_by: str | None = None
    decision_notes: str | None = None
    created_at: datetime
    decided_at: datetime | None = None


class AuditEvent(_EntityBase):
    id: UUID
    event_type: str
    actor: str
    subject_ref: str
    policy_name: str | None = None
    outcome: str
    details: dict[str, Any] = Field(default_factory=dict)
    correlation_id: str = ""
    payload_hash: str = ""
    prev_hash: str = ""
    created_at: datetime


class PolicyDecision(BaseModel):
    allowed: bool
    mode: str
    policy_name: str
    reason: str
    approval_code: str | None = None


class AuditChainVerification(BaseModel):
    valid: bool
    total_events: int
    broken_event_id: str | None = None
    reason: str | None = None
