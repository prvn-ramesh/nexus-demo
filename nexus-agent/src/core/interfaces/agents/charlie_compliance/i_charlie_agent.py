from abc import ABC, abstractmethod
from typing import Any


class ICharlieAgent(ABC):
    """Port for Charlie, the BSP Regulatory Compliance specialist agent."""

    @abstractmethod
    async def respond(
        self,
        actor: str,
        *,
        user_prompt: str,
        correlation_id: str = "",
    ) -> str:
        """Handle a direct compliance officer or CCO inquiry."""

    @abstractmethod
    async def handle_bsp_circular(
        self,
        circular_event: dict[str, Any],
        *,
        actor: str = "charlie-worker",
        correlation_id: str = "",
    ) -> str:
        """Analyze a BSP circular, map product impact, and queue HITL BSP_FILING approval."""
