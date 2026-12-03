import json
from typing import Any

from core.config import settings
from core.interfaces.agents.louis_underwriting.i_louis_agent import ILouisAgent
from core.interfaces.governance.i_token_budget import ITokenBudgetService
from core.interfaces.mcp.i_mcp_client import IMcpClientPort
from domain.agents._shared.governed_runner import run_governed_agent
from domain.agents.louis_underwriting import tools as _tools  # noqa: F401
from domain.agents.louis_underwriting.deps import LouisAgentDeps
from domain.agents.louis_underwriting.limits import LouisLimits
from domain.agents.louis_underwriting.pydantic_agent import louis_agent

_FALLBACK_FAILURE_REPLY = (
    "Louis could not complete the underwriting review due to an internal execution error. "
    "Escalate to Credit Officer / Lending Ops manual review."
)


class LouisAgent(ILouisAgent):
    """Domain runner for Louis, UNO's Credit Underwriting & Loan Origination Agent."""

    def __init__(
        self,
        *,
        mcp_client: IMcpClientPort,
        token_budget: ITokenBudgetService,
        limits: LouisLimits | None = None,
        tenant_id: str = "uno-ph",
        model_name: str | None = None,
    ) -> None:
        self._mcp_client = mcp_client
        self._token_budget = token_budget
        self._limits = limits or LouisLimits()
        self._tenant_id = tenant_id
        self._model_name = model_name or settings.LOUIS_MODEL_NAME

    async def _run_with_governance(
        self,
        *,
        actor: str,
        user_prompt: str,
        correlation_id: str,
    ) -> str:
        deps = LouisAgentDeps(
            mcp_client=self._mcp_client,
            token_budget=self._token_budget,
            actor=actor,
            correlation_id=correlation_id,
            max_tool_calls=self._limits.max_tool_calls,
        )
        return await run_governed_agent(
            agent=louis_agent,
            deps=deps,
            user_prompt=user_prompt,
            token_budget=self._token_budget,
            tenant_id=self._tenant_id,
            model_name=self._model_name,
            estimated_tokens=self._limits.estimated_tokens,
            max_tool_calls=self._limits.max_tool_calls,
            agent_label="Louis",
            fallback_reply=_FALLBACK_FAILURE_REPLY,
        )

    async def respond(
        self,
        actor: str,
        *,
        user_prompt: str,
        correlation_id: str = "",
    ) -> str:
        return await self._run_with_governance(
            actor=actor,
            user_prompt=user_prompt,
            correlation_id=correlation_id,
        )

    async def review_application(
        self,
        application_code: str,
        *,
        actor: str = "louis-worker",
        correlation_id: str = "",
    ) -> str:
        corr = correlation_id or application_code
        prompt = (
            f"Loan Underwriting Review Required for application '{application_code}'.\n"
            "Execute the Loan Application Review SOP: inspect the application, list and "
            "verify uploaded KYC/income documents, assess DTI affordability, create a Jira "
            "tracking ticket if needed, and queue a HITL LOAN_DECISION approval request "
            "with your recommendation. Never approve or decline autonomously."
        )
        return await self._run_with_governance(
            actor=actor,
            user_prompt=prompt,
            correlation_id=corr,
        )

    async def handle_loan_email(
        self,
        email_payload: dict[str, Any],
        *,
        actor: str = "louis-worker",
        correlation_id: str = "",
    ) -> str:
        corr = correlation_id or str(
            email_payload.get("message_id") or email_payload.get("application_code") or ""
        )
        prompt = (
            "Inbound Loan Origination Email Received.\n"
            f"Email payload:\n{json.dumps(email_payload, default=str, indent=2)}\n\n"
            "Execute the Inbound Loan Email SOP: look up the referenced loan application, "
            "verify documents and affordability, send a masked follow-up email if documents "
            "remain incomplete, or queue a HITL LOAN_DECISION approval request if ready."
        )
        return await self._run_with_governance(
            actor=actor,
            user_prompt=prompt,
            correlation_id=corr,
        )
