import json
from typing import Any

from core.config import settings
from core.interfaces.agents.charlie_compliance.i_charlie_agent import ICharlieAgent
from core.interfaces.governance.i_token_budget import ITokenBudgetService
from core.interfaces.mcp.i_mcp_client import IMcpClientPort
from domain.agents._shared.governed_runner import run_governed_agent
from domain.agents.charlie_compliance import tools as _tools  # noqa: F401
from domain.agents.charlie_compliance.deps import CharlieAgentDeps
from domain.agents.charlie_compliance.limits import CharlieLimits
from domain.agents.charlie_compliance.pydantic_agent import charlie_agent

_FALLBACK_FAILURE_REPLY = (
    "Charlie could not complete the regulatory compliance assessment due to an internal "
    "execution error. Escalate to Compliance Officer / CCO manual review."
)


class CharlieAgent(ICharlieAgent):
    """Domain runner for Charlie, UNO's BSP Regulatory Compliance Agent."""

    def __init__(
        self,
        *,
        mcp_client: IMcpClientPort,
        token_budget: ITokenBudgetService,
        limits: CharlieLimits | None = None,
        tenant_id: str = "uno-ph",
        model_name: str | None = None,
    ) -> None:
        self._mcp_client = mcp_client
        self._token_budget = token_budget
        self._limits = limits or CharlieLimits()
        self._tenant_id = tenant_id
        self._model_name = model_name or settings.CHARLIE_MODEL_NAME

    async def _run_with_governance(
        self,
        *,
        actor: str,
        user_prompt: str,
        correlation_id: str,
    ) -> str:
        deps = CharlieAgentDeps(
            mcp_client=self._mcp_client,
            token_budget=self._token_budget,
            actor=actor,
            correlation_id=correlation_id,
            max_tool_calls=self._limits.max_tool_calls,
        )
        return await run_governed_agent(
            agent=charlie_agent,
            deps=deps,
            user_prompt=user_prompt,
            token_budget=self._token_budget,
            tenant_id=self._tenant_id,
            model_name=self._model_name,
            estimated_tokens=self._limits.estimated_tokens,
            max_tool_calls=self._limits.max_tool_calls,
            agent_label="Charlie",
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

    async def handle_bsp_circular(
        self,
        circular_event: dict[str, Any],
        *,
        actor: str = "charlie-worker",
        correlation_id: str = "",
    ) -> str:
        corr = correlation_id or str(
            circular_event.get("circular_number") or circular_event.get("event_id") or ""
        )
        prompt = (
            "BSP Regulatory Circular Assessment Required.\n"
            f"Circular payload:\n{json.dumps(circular_event, default=str, indent=2)}\n\n"
            "Execute the BSP Circular Impact & Filing SOP: list relevant circulars, map "
            "product impact, open a compliance Jira ticket and Teams alert, and queue a "
            "HITL BSP_FILING approval request. Never submit regulator filings autonomously."
        )
        return await self._run_with_governance(
            actor=actor,
            user_prompt=prompt,
            correlation_id=corr,
        )
