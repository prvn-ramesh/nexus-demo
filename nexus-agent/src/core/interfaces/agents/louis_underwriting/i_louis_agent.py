from abc import ABC, abstractmethod
from typing import Any


class ILouisAgent(ABC):
    """Port for Louis, the Credit Underwriting & Loan Origination specialist agent."""

    @abstractmethod
    async def respond(
        self,
        actor: str,
        *,
        user_prompt: str,
        correlation_id: str = "",
    ) -> str:
        """Handle a direct credit officer or lending operations inquiry."""

    @abstractmethod
    async def review_application(
        self,
        application_code: str,
        *,
        actor: str = "louis-worker",
        correlation_id: str = "",
    ) -> str:
        """Review a loan application, verify KYC/income documents, and queue HITL decision."""

    @abstractmethod
    async def handle_loan_email(
        self,
        email_payload: dict[str, Any],
        *,
        actor: str = "louis-worker",
        correlation_id: str = "",
    ) -> str:
        """Process an inbound loan underwriting email or borrower document update."""
