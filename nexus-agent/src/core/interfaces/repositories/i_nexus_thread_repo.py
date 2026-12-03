from abc import ABC, abstractmethod
from typing import Any
from uuid import UUID

from core.entities.nexus import NexusMessageRecord, NexusRunRecord, NexusThreadSummary


class INexusThreadRepository(ABC):
    """Port for persisting Nexus threads, messages, and execution runs."""

    @abstractmethod
    async def get_or_create_thread(
        self,
        *,
        thread_id: UUID | str | None,
        user_id: str,
        agent_name: str = "nexus",
        title: str | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> NexusThreadSummary:
        """Return an existing thread or create a new thread record."""

    @abstractmethod
    async def append_message(
        self,
        *,
        thread_id: UUID,
        role: str,
        content: str,
        tool_calls: dict[str, Any] | None = None,
    ) -> NexusMessageRecord:
        """Append a message to an existing thread."""

    @abstractmethod
    async def create_run(
        self,
        *,
        thread_id: UUID,
        agent_name: str,
        correlation_id: str,
        trigger_type: str,
        input_payload: dict[str, Any],
    ) -> NexusRunRecord:
        """Create a RUNNING execution record for a thread."""

    @abstractmethod
    async def complete_run(
        self,
        *,
        run_id: UUID,
        status: str,
        output_payload: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> NexusRunRecord:
        """Finalize an execution run with status and output/error details."""

    @abstractmethod
    async def get_thread_summary(self, thread_id: UUID | str) -> NexusThreadSummary | None:
        """Load a thread with all persisted messages and runs, or None if missing."""
