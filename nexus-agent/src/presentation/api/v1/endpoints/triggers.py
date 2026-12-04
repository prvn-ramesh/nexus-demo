from typing import Annotated

from fastapi import APIRouter, Depends

from container.dependencies import get_frank_agent, get_fraud_scoring_engine
from core.entities.auth import AuthenticatedIdentity
from core.entities.fraud import AnomalyTriggerEvent, FraudDecision, FraudEventInput
from core.interfaces.agents.frank_fraud.i_frank_agent import IFrankAgent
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
            )
        )
        summary = await frank_agent.investigate_trigger(
            trigger,
            actor=identity.user_id,
            correlation_id=decision.event_id,
        )
        decision = decision.model_copy(update={"agent_summary": summary})

    return decision
