from abc import ABC, abstractmethod
from typing import Any


class IUnaBridgePort(ABC):
    """Port for querying the peer Una Customer Experience (CX) agent."""

    @abstractmethod
    async def query_cx_summary(
        self,
        *,
        topic: str,
        actor: str,
        correlation_id: str = "",
    ) -> dict[str, Any] | str:
        """Retrieve CX sentiment, NPS, complaint trends, or dispute backlog summary."""


class IDataPrismBridgePort(ABC):
    """Port for querying the peer Data Prism BI & Analytics agent."""

    @abstractmethod
    async def query_analytics(
        self,
        *,
        question: str,
        actor: str,
        correlation_id: str = "",
    ) -> dict[str, Any] | str:
        """Query KPI, cohort, disbursement, NIM, or deposit growth analytics."""
