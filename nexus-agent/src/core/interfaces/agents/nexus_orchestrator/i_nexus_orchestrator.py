from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from uuid import UUID

from core.entities.nexus import NexusAskResult, NexusStreamEvent


class INexusOrchestrator(ABC):
    """Port for Nexus, the CXO Executive Orchestrator across UNO specialist agents."""

    @abstractmethod
    async def respond(
        self,
        actor: str,
        *,
        user_prompt: str,
        caller_roles: list[str] | None = None,
        channel: str = "web",
        thread_id: UUID | str | None = None,
        correlation_id: str = "",
    ) -> NexusAskResult:
        """Execute a governed CXO orchestration turn and persist thread/run history."""

    @abstractmethod
    def stream_ask(
        self,
        actor: str,
        *,
        user_prompt: str,
        caller_roles: list[str] | None = None,
        channel: str = "web",
        thread_id: UUID | str | None = None,
        correlation_id: str = "",
    ) -> AsyncIterator[NexusStreamEvent]:
        """Stream routing, specialist progress, evidence cards, and final answer events."""
