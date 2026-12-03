from abc import ABC, abstractmethod
from typing import Any

from core.entities.fraud import AnomalyTriggerEvent


class IFrankAgent(ABC):
    """Port for Frank, the Pre-Factor & Post-Factor fraud investigation agent."""

    @abstractmethod
    async def respond(
        self,
        actor: str,
        *,
        user_prompt: str,
        correlation_id: str = "",
    ) -> str:
        """Handle a direct fraud analyst or operations inquiry."""

    @abstractmethod
    async def investigate_trigger(
        self,
        trigger: AnomalyTriggerEvent,
        *,
        actor: str = "frank-worker",
        correlation_id: str = "",
    ) -> str:
        """Investigate a CRITICAL_TRIGGER anomaly event under the Pre-Factor SOP."""

    @abstractmethod
    async def handle_bsf_notice(
        self,
        notice: dict[str, Any],
        *,
        actor: str = "frank-worker",
        correlation_id: str = "",
    ) -> str:
        """Process a Post-Factor 4-hour AFASA BSF notice from FRAUD_BSF."""
