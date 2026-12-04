from typing import Annotated

from fastapi import APIRouter, Depends

from container.dependencies import get_frank_agent, get_fraud_scoring_engine, get_mcp_client
from core.entities.auth import AuthenticatedIdentity
from core.entities.fraud import AnomalyTriggerEvent, FraudDecision, FraudEventInput
from core.interfaces.agents.frank_fraud.i_frank_agent import IFrankAgent
from core.interfaces.mcp.i_mcp_client import IMcpClientPort
from domain.services.fraud_scorer import FraudScoringEngine
from domain.services.runtime_activity import activity
from presentation.api.v1.deps import require_identity

router = APIRouter(prefix="/triggers", tags=["triggers"])


@router.post("/fraud", response_model=FraudDecision)
async def trigger_fraud_evaluation(
    payload: AnomalyTriggerEvent | FraudEventInput,
    identity: Annotated[AuthenticatedIdentity, Depends(require_identity)],
    scorer: Annotated[FraudScoringEngine, Depends(get_fraud_scoring_engine)],
    frank_agent: Annotated[IFrankAgent, Depends(get_frank_agent)],
    mcp: Annotated[IMcpClientPort, Depends(get_mcp_client)],
    dispatch_agent: bool = False,
) -> FraudDecision:
    """Score a raw transaction/OTP event or accept a bank-side Edge Trigger event."""
    if isinstance(payload, AnomalyTriggerEvent):
        decision = await scorer.evaluate_edge_trigger(payload)
    else:
        decision = await scorer.evaluate(payload)

    should_dispatch = dispatch_agent or payload.dispatch_agent
    detail = f"{decision.decision} · {decision.score:g}/100"
    if decision.suppressed_by_cooldown:
        detail += " · cooldown"
    elif not should_dispatch:
        detail += " · score only"
    activity.record("Fraud API", detail, decision.event_id)
    if (
        should_dispatch
        and decision.decision == "CRITICAL_TRIGGER"
        and not decision.suppressed_by_cooldown
    ):
        trigger = (
            payload
            if isinstance(payload, AnomalyTriggerEvent)
            else AnomalyTriggerEvent(
                event_id=decision.event_id,
                account_number=decision.account_number,
                score=decision.score,
                decision=decision.decision,
                reason_codes=decision.reason_codes,
                detector_scores=decision.detector_scores,
                source=decision.source,
                timestamp=payload.timestamp,
                session_observations=payload.session_observations(),
                verified_debit_ref=payload.verified_debit_ref,
            )
        )
        summary = await frank_agent.investigate_trigger(
            trigger,
            actor=identity.user_id,
            correlation_id=decision.event_id,
        )
        decision = decision.model_copy(update={"agent_summary": summary})
        if trigger.verified_debit_ref:
            key = await file_debit_ticket(mcp, trigger, summary, identity.user_id)
            decision = decision.model_copy(
                update={"ticket_key": key, "ticket_unconfirmed": not key}
            )
            activity.record(
                "Frank", f"Ticket {key}" if key else "Ticket unconfirmed", trigger.event_id
            )

    return decision


async def file_debit_ticket(
    mcp: IMcpClientPort, trigger: AnomalyTriggerEvent, summary: str, actor: str
) -> str | None:
    ref = trigger.verified_debit_ref
    try:
        result = await mcp.call_tool(
            "enterprise_tools",
            "create_jira_issue",
            {
                "project_key": "FRAUD",
                "issue_type": "Incident",
                "priority": "High",
                "assignee": "Frank",
                "labels": ["fraud", "frank", "verified-debit"],
                "summary": f"Investigate OTP-verified debit {ref}",
                "description": f"Transfer {ref} · Run {trigger.event_id}\n"
                + "\n".join(trigger.session_observations)
                + f"\n\nFrank’s response\n{summary}",
                "dedupe_key": ref,
            },
            actor=actor,
            correlation_id=trigger.event_id,
        )
    except (RuntimeError, ValueError, OSError):
        return None
    issue = result.get("structuredContent")
    if result.get("isError") or not isinstance(issue, dict):
        return None
    return issue.get("issue_key")
