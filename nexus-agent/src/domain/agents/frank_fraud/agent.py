import json
from typing import Any

from core.config import settings
from core.entities.fraud import AnomalyTriggerEvent
from core.interfaces.agents.frank_fraud.i_frank_agent import IFrankAgent
from core.interfaces.governance.i_token_budget import ITokenBudgetService
from core.interfaces.mcp.i_mcp_client import IMcpClientPort
from domain.agents._shared.governed_runner import run_governed_agent
from domain.agents.frank_fraud import tools as _tools  # noqa: F401
from domain.agents.frank_fraud.deps import FrankAgentDeps
from domain.agents.frank_fraud.limits import FrankLimits
from domain.agents.frank_fraud.pydantic_agent import frank_agent

_FALLBACK_FAILURE_REPLY = (
    "Frank could not complete the fraud investigation due to an internal execution error. "
    "Escalate immediately to SOC / Fraud Ops manual review."
)


class FrankAgent(IFrankAgent):
    """Domain runner for Frank, UNO's Pre-Factor & Post-Factor Fraud Agent."""

    def __init__(
        self,
        *,
        mcp_client: IMcpClientPort,
        token_budget: ITokenBudgetService,
        limits: FrankLimits | None = None,
        tenant_id: str = "uno-ph",
        model_name: str | None = None,
    ) -> None:
        self._mcp_client = mcp_client
        self._token_budget = token_budget
        self._limits = limits or FrankLimits()
        self._tenant_id = tenant_id
        self._model_name = model_name or settings.FRANK_MODEL_NAME

    async def _run_with_governance(
        self,
        *,
        actor: str,
        user_prompt: str,
        correlation_id: str,
        ticket_after_response: bool = False,
    ) -> str:
        deps = FrankAgentDeps(
            mcp_client=self._mcp_client,
            token_budget=self._token_budget,
            actor=actor,
            correlation_id=correlation_id,
            max_tool_calls=self._limits.max_tool_calls,
            ticket_after_response=ticket_after_response,
        )
        return await run_governed_agent(
            agent=frank_agent,
            deps=deps,
            user_prompt=user_prompt,
            token_budget=self._token_budget,
            tenant_id=self._tenant_id,
            model_name=self._model_name,
            estimated_tokens=self._limits.estimated_tokens,
            max_tool_calls=self._limits.max_tool_calls,
            agent_label="Frank",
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

    async def investigate_trigger(
        self,
        trigger: AnomalyTriggerEvent,
        *,
        actor: str = "frank-worker",
        correlation_id: str = "",
    ) -> str:
        corr = correlation_id or trigger.event_id
        prompt = (
            "Pre-Factor CRITICAL_TRIGGER Investigation Required.\n"
            f"- Event ID: {trigger.event_id}\n"
            f"- Account Number: {trigger.account_number}\n"
            f"- Score: {trigger.score:.2f} ({trigger.decision})\n"
            f"- Reason Codes: {', '.join(trigger.reason_codes) or 'none'}\n"
            f"- Session observations: {json.dumps(trigger.session_observations)}\n"
            f"- Detector Scores: {json.dumps(trigger.detector_scores)}\n"
            f"- Source: {trigger.source}\n"
            f"- Timestamp: {trigger.timestamp.isoformat()}\n\n"
            "Execute the Pre-Factor Anomaly Investigation SOP: inspect baseline and "
            "transactions, place an autonomous WATCHLIST flag if risk is confirmed, create a "
            "Jira issue and Teams alert, and queue a HITL FREEZE_ACCOUNT approval request if "
            "temporary asset preservation is warranted."
        )
        if trigger.verified_debit_ref:
            prompt += (
                " The workflow will file your final response in the debit investigation ticket."
                " Describe the OTP sequence, transfer and recommended action."
            )
        return await self._run_with_governance(
            actor=actor,
            user_prompt=prompt,
            correlation_id=corr,
            ticket_after_response=bool(trigger.verified_debit_ref),
        )

    async def handle_bsf_notice(
        self,
        notice: dict[str, Any],
        *,
        actor: str = "frank-worker",
        correlation_id: str = "",
    ) -> str:
        corr = correlation_id or str(notice.get("message_id") or notice.get("email_id") or "")
        prompt = (
            "Post-Factor 4-Hour AFASA BSF Notice Received (mailbox=FRAUD_BSF).\n"
            f"Notice payload:\n{json.dumps(notice, default=str, indent=2)}\n\n"
            "Execute the Post-Factor 4-Hour AFASA BSF Notice SOP: inspect account baseline and "
            "transactions, place an autonomous WATCHLIST flag, queue a mandatory HITL "
            "FREEZE_ACCOUNT approval request, and create Jira + Teams alerts noting the "
            "4-hour AFASA SLA."
        )
        return await self._run_with_governance(
            actor=actor,
            user_prompt=prompt,
            correlation_id=corr,
        )
