from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

NexusEventType = Literal[
    "routing",
    "agent_joined",
    "tool_call",
    "evidence_card",
    "approval_prompt",
    "final_answer",
    "error",
]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class NexusStreamEvent(BaseModel):
    """Server-Sent Event emitted during Nexus CXO orchestration."""

    event_type: NexusEventType
    thread_id: UUID | None = None
    correlation_id: str = ""
    agent: str | None = None
    title: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=_utcnow)

    def to_sse(self) -> str:
        """Format event as a Server-Sent Events frame."""
        return f"event: {self.event_type}\ndata: {self.model_dump_json()}\n\n"


class NexusAskResult(BaseModel):
    """Structured final result of one Nexus orchestration turn."""

    thread_id: UUID
    run_id: UUID
    actor: str
    channel: str = "chat"
    correlation_id: str = ""
    answer: str
    agents_invoked: list[str] = Field(default_factory=list)
    evidence_cards: list[dict[str, Any]] = Field(default_factory=list)


class NexusMessageRecord(BaseModel):
    """Persisted conversational message within a Nexus thread."""

    id: UUID = Field(default_factory=uuid4)
    thread_id: UUID
    role: str
    content: str
    tool_calls: dict[str, Any] | None = None
    created_at: datetime = Field(default_factory=_utcnow)


class NexusRunRecord(BaseModel):
    """Persisted Nexus or specialist orchestration run record."""

    id: UUID = Field(default_factory=uuid4)
    thread_id: UUID | None = None
    agent_name: str = "nexus"
    correlation_id: str = ""
    trigger_type: str = "CXO_ASK"
    status: str = "RUNNING"
    input_payload: dict[str, Any] = Field(default_factory=dict)
    output_payload: dict[str, Any] | None = None
    error_message: str | None = None
    started_at: datetime = Field(default_factory=_utcnow)
    completed_at: datetime | None = None


class NexusThreadSummary(BaseModel):
    """Thread overview including persisted messages and execution runs."""

    id: UUID = Field(default_factory=uuid4)
    user_id: str
    agent_name: str = "nexus"
    title: str | None = None
    status: str = "ACTIVE"
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)
    messages: list[NexusMessageRecord] = Field(default_factory=list)
    runs: list[NexusRunRecord] = Field(default_factory=list)


class VoiceTurnResult(BaseModel):
    """Structured voice gateway response returned to LiveKit / voice callers."""

    spoken_summary: str
    full_answer: str
    agents_invoked: list[str] = Field(default_factory=list)
    evidence_cards: list[dict[str, Any]] = Field(default_factory=list)
    thread_id: UUID
