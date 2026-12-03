from abc import ABC, abstractmethod
from typing import Any


class ISarahAgent(ABC):
    """Port for Sarah, the SecOps, SBOM & Threat Investigation specialist agent."""

    @abstractmethod
    async def respond(
        self,
        actor: str,
        *,
        user_prompt: str,
        correlation_id: str = "",
    ) -> str:
        """Handle a direct SecOps or CISO inquiry."""

    @abstractmethod
    async def investigate_security_event(
        self,
        event: dict[str, Any],
        *,
        actor: str = "sarah-worker",
        correlation_id: str = "",
    ) -> str:
        """Investigate an SBOM CVE, anomalous PAT usage, or suspected phishing/injection event."""
