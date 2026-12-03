from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID, uuid4

from pydantic import BaseModel, Field

SopStatus = Literal["DRAFT", "IN_REVIEW", "PUBLISHED", "CHANGES_NEEDED", "SUSPENDED"]
LearningScope = Literal["PERSONAL", "GLOBAL"]
LearningStatus = Literal["PRIVATE", "PENDING_REVIEW", "APPROVED", "REJECTED"]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class SopRecord(BaseModel):
    """Domain entity representing an agent SOP version under Maker-Checker lifecycle."""

    id: UUID = Field(default_factory=uuid4)
    sop_code: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=255)
    agent_name: str = Field(min_length=1, max_length=64)
    version: int = Field(default=1, ge=1)
    content_md: str = Field(min_length=1)
    status: SopStatus = "DRAFT"
    author_id: str = Field(min_length=1, max_length=120)
    reviewer_id: str | None = Field(default=None, max_length=120)
    review_comment: str | None = None
    fixture_passed: bool | None = None
    fixture_results: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = False
    created_at: datetime = Field(default_factory=_utcnow)
    updated_at: datetime = Field(default_factory=_utcnow)


class LearningRecord(BaseModel):
    """Domain entity representing a personal (private) or global (maker-checker) learning."""

    id: UUID = Field(default_factory=uuid4)
    agent_name: str = Field(min_length=1, max_length=64)
    subject_ref: str = Field(min_length=1, max_length=120)
    category: str = Field(min_length=1, max_length=64)
    summary: str = Field(min_length=1)
    confidence: Decimal = Field(default=Decimal("0.8000"), ge=Decimal("0"), le=Decimal("1"))
    scope: LearningScope = "PERSONAL"
    user_id: str = Field(min_length=1, max_length=120)
    status: LearningStatus = "PRIVATE"
    reviewer_id: str | None = Field(default=None, max_length=120)
    review_comment: str | None = None
    source_run_id: UUID | None = None
    created_at: datetime = Field(default_factory=_utcnow)
