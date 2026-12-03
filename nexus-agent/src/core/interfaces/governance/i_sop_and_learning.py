from abc import ABC, abstractmethod
from decimal import Decimal
from typing import Any
from uuid import UUID

from core.entities.governance import LearningRecord, SopRecord


class ISopRepository(ABC):
    """Persistence port for SOP lifecycle records."""

    @abstractmethod
    async def create(self, sop: SopRecord) -> SopRecord:
        """Persist a new SOP draft record."""

    @abstractmethod
    async def get_by_id(self, sop_id: UUID) -> SopRecord | None:
        """Fetch an SOP record by UUID."""

    @abstractmethod
    async def get_by_code(self, sop_code: str) -> SopRecord | None:
        """Fetch an SOP record by unique sop_code."""

    @abstractmethod
    async def update(self, sop: SopRecord) -> SopRecord:
        """Persist updates to an existing SOP record."""

    @abstractmethod
    async def list_sops(
        self,
        *,
        agent_name: str | None = None,
        status: str | None = None,
    ) -> list[SopRecord]:
        """List SOP records optionally filtered by agent_name and status."""


class ILearningRepository(ABC):
    """Persistence port for personal and global agent learnings."""

    @abstractmethod
    async def create(self, learning: LearningRecord) -> LearningRecord:
        """Persist a new personal or global learning record."""

    @abstractmethod
    async def get_by_id(self, learning_id: UUID) -> LearningRecord | None:
        """Fetch a learning record by UUID."""

    @abstractmethod
    async def update(self, learning: LearningRecord) -> LearningRecord:
        """Persist updates to a learning record."""

    @abstractmethod
    async def list_personal(
        self,
        *,
        user_id: str,
        agent_name: str | None = None,
    ) -> list[LearningRecord]:
        """List personal learnings strictly belonging to user_id."""

    @abstractmethod
    async def list_global(
        self,
        *,
        agent_name: str | None = None,
        status: str | None = None,
    ) -> list[LearningRecord]:
        """List global learning proposals/records optionally filtered by agent/status."""


class ISopLifecycleService(ABC):
    """Domain service port for Maker-Checker SOP lifecycle management."""

    @abstractmethod
    async def create_draft(
        self,
        *,
        sop_code: str,
        title: str,
        agent_name: str,
        content_md: str,
        author_id: str,
        version: int = 1,
    ) -> SopRecord:
        """Create a new SOP in DRAFT status."""

    @abstractmethod
    async def record_fixture_results(
        self,
        *,
        sop_id: UUID,
        passed: bool,
        results: dict[str, Any] | None = None,
    ) -> SopRecord:
        """Record automated fixture/regression results for a draft SOP."""

    @abstractmethod
    async def submit_for_review(self, *, sop_id: UUID, actor: str) -> SopRecord:
        """Submit an SOP for Checker review (requires passing fixtures)."""

    @abstractmethod
    async def review_sop(
        self,
        *,
        sop_id: UUID,
        reviewer_id: str,
        approve: bool,
        comment: str = "",
    ) -> SopRecord:
        """Review an IN_REVIEW SOP enforcing reviewer != author."""

    @abstractmethod
    async def suspend_sop(
        self,
        *,
        sop_id: UUID,
        actor: str,
        reason: str = "",
    ) -> SopRecord:
        """Suspend an SOP and deactivate it."""

    @abstractmethod
    async def list_sops(
        self,
        *,
        agent_name: str | None = None,
        status: str | None = None,
    ) -> list[SopRecord]:
        """List SOPs optionally filtered by agent_name or status."""


class ILearningService(ABC):
    """Domain service port for private personal and PII-checked global learnings."""

    @abstractmethod
    async def add_personal_learning(
        self,
        *,
        user_id: str,
        agent_name: str,
        subject_ref: str,
        category: str,
        summary: str,
        confidence: Decimal = Decimal("0.8000"),
        source_run_id: UUID | None = None,
    ) -> LearningRecord:
        """Store a personal learning scoped exclusively to user_id."""

    @abstractmethod
    async def list_personal_learnings(
        self,
        *,
        user_id: str,
        agent_name: str | None = None,
    ) -> list[LearningRecord]:
        """List personal learnings belonging exclusively to user_id."""

    @abstractmethod
    async def propose_global_learning(
        self,
        *,
        proposer_id: str,
        agent_name: str,
        subject_ref: str,
        category: str,
        summary: str,
        confidence: Decimal = Decimal("0.8000"),
        source_run_id: UUID | None = None,
    ) -> LearningRecord:
        """Propose a global learning after rejecting any unmasked Philippine PII."""

    @abstractmethod
    async def review_global_learning(
        self,
        *,
        learning_id: UUID,
        reviewer_id: str,
        approve: bool,
        comment: str = "",
    ) -> LearningRecord:
        """Approve or reject a PENDING_REVIEW global learning (reviewer != proposer)."""

    @abstractmethod
    async def list_global_learnings(
        self,
        *,
        agent_name: str | None = None,
        status: str | None = None,
    ) -> list[LearningRecord]:
        """List global learnings optionally filtered by agent_name and status."""
