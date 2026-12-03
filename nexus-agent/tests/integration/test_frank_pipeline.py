import json
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient

from container.dependencies import (
    get_frank_agent,
    get_fraud_scoring_engine,
    get_identity_provider,
)
from core.entities.fraud import AnomalyTriggerEvent, FraudEventInput
from core.interfaces.agents.frank_fraud.i_frank_agent import IFrankAgent
from domain.services.fraud_scorer import FraudScoringEngine
from infrastructure.auth.identity_provider import IdentityProvider
from infrastructure.fraud.fraud_state_store import InMemoryFraudStateStore
from infrastructure.workers.frank_stream_worker import (
    STREAM_MAIL_INBOUND,
    STREAM_TX_EVENTS,
    FrankStreamProcessor,
)
from presentation.api.app import create_app


@dataclass
class SpyFrankAgent(IFrankAgent):
    """Spy implementation of IFrankAgent for stream and API integration tests."""

    respond_calls: list[dict[str, Any]] = field(default_factory=list)
    trigger_calls: list[dict[str, Any]] = field(default_factory=list)
    bsf_calls: list[dict[str, Any]] = field(default_factory=list)

    async def respond(
        self,
        actor: str,
        *,
        user_prompt: str,
        correlation_id: str = "",
    ) -> str:
        self.respond_calls.append(
            {"actor": actor, "user_prompt": user_prompt, "correlation_id": correlation_id}
        )
        return f"frank-reply:{actor}:{user_prompt[:30]}"

    async def investigate_trigger(
        self,
        trigger: AnomalyTriggerEvent,
        *,
        actor: str = "frank-worker",
        correlation_id: str = "",
    ) -> str:
        self.trigger_calls.append(
            {"trigger": trigger, "actor": actor, "correlation_id": correlation_id}
        )
        return f"investigated:{trigger.event_id}:{trigger.account_number}"

    async def handle_bsf_notice(
        self,
        notice: dict[str, Any],
        *,
        actor: str = "frank-worker",
        correlation_id: str = "",
    ) -> str:
        self.bsf_calls.append(
            {"notice": notice, "actor": actor, "correlation_id": correlation_id}
        )
        return f"bsf-handled:{notice.get('message_id', 'unknown')}"


async def test_stream_processor_skips_llm_on_allow_payday_and_cooldown() -> None:
    spy = SpyFrankAgent()
    scorer = FraudScoringEngine(state_store=InMemoryFraudStateStore(), cooldown_seconds=600)
    processor = FrankStreamProcessor(scorer=scorer, frank_agent=spy)

    # Payday inbound credit -> ALLOW -> 0 LLM calls
    payday_event = FraudEventInput(
        event_id="evt-payday-15",
        account_number="ACC-STR-1",
        amount=120_000.0,
        timestamp=datetime(2026, 12, 15, 9, 0, tzinfo=UTC),
        is_outbound=False,
        median_tx_amount=2_000.0,
        mad_tx_amount=500.0,
        avg_bal_90d=15_000.0,
    )
    res_allow = await processor.process_fraud_event(payday_event, stream=STREAM_TX_EVENTS)
    assert res_allow.decision is not None
    assert res_allow.decision.decision == "ALLOW"
    assert res_allow.llm_invoked is False
    assert spy.trigger_calls == []

    # Outbound ATO critical trigger -> invokes Frank once
    crit_event = FraudEventInput(
        event_id="evt-crit-1",
        account_number="ACC-STR-2",
        amount=50_000.0,
        timestamp=datetime(2026, 12, 8, 10, 0, tzinfo=UTC),
        is_outbound=True,
        new_device=True,
        otp_fail_10m=4,
    )
    res_crit = await processor.process_fraud_event(crit_event, stream=STREAM_TX_EVENTS)
    assert res_crit.decision is not None
    assert res_crit.decision.decision == "CRITICAL_TRIGGER"
    assert res_crit.llm_invoked is True
    assert res_crit.agent_summary == "investigated:evt-crit-1:ACC-STR-2"
    assert len(spy.trigger_calls) == 1

    # Repeat trigger within 10-min cooldown -> skipped without invoking Frank
    res_dup = await processor.process_fraud_event(
        crit_event.model_copy(update={"event_id": "evt-crit-2"}),
        stream=STREAM_TX_EVENTS,
    )
    assert res_dup.decision is not None
    assert res_dup.decision.suppressed_by_cooldown is True
    assert res_dup.llm_invoked is False
    assert len(spy.trigger_calls) == 1


async def test_stream_processor_dispatches_fraud_bsf_and_consumes_redis_batch() -> None:
    spy = SpyFrankAgent()
    scorer = FraudScoringEngine(state_store=InMemoryFraudStateStore(), cooldown_seconds=600)
    processor = FrankStreamProcessor(scorer=scorer, frank_agent=spy)

    # Non-BSF mail is ignored
    res_other = await processor.process_mail_event(
        {"message_id": "m-1", "mailbox": "OPS_GENERAL", "subject": "Hello"}
    )
    assert res_other.llm_invoked is False
    assert spy.bsf_calls == []

    # FRAUD_BSF mail invokes handle_bsf_notice
    res_bsf = await processor.process_mail_event(
        {
            "correlation_id": "bsf-corr-1",
            "payload": {
                "message_id": "m-bsf-1",
                "mailbox": "FRAUD_BSF",
                "subject": "AFASA 4-Hour Hold Notice",
            },
        }
    )
    assert res_bsf.llm_invoked is True
    assert res_bsf.agent_summary == "bsf-handled:m-bsf-1"
    assert len(spy.bsf_calls) == 1

    # Redis XREADGROUP + XACK batch flow
    class FakeStreamRedis:
        def __init__(self) -> None:
            self.acked: list[tuple[str, str, str]] = []

        async def xgroup_create(
            self, stream: str, group: str, id: str = "0", mkstream: bool = True
        ) -> None:
            return None

        async def xreadgroup(
            self, **kwargs: Any
        ) -> list[tuple[str, list[tuple[str, dict[str, Any]]]]]:
            return [
                (
                    STREAM_MAIL_INBOUND,
                    [
                        (
                            "1700000-0",
                            {
                                "data": json.dumps(
                                    {
                                        "message_id": "m-bsf-2",
                                        "mailbox": "FRAUD_BSF",
                                        "subject": "Urgent BSF Notice",
                                    }
                                )
                            },
                        )
                    ],
                )
            ]

        async def xack(self, stream: str, group: str, msg_id: str) -> int:
            self.acked.append((stream, group, msg_id))
            return 1

    fake_redis = FakeStreamRedis()
    batch = await processor.consume_once(fake_redis)
    assert len(batch) == 1
    assert batch[0].llm_invoked is True
    assert batch[0].agent_summary == "bsf-handled:m-bsf-2"
    assert fake_redis.acked == [(STREAM_MAIL_INBOUND, "cg-frank-worker", "1700000-0")]


def test_frank_respond_endpoint_rbac() -> None:
    app = create_app()
    spy = SpyFrankAgent()
    bypass_auth = IdentityProvider(dev_auth_bypass=True)

    app.dependency_overrides[get_frank_agent] = lambda: spy
    app.dependency_overrides[get_identity_provider] = lambda: bypass_auth

    client = TestClient(app)

    forbidden = client.post(
        "/v1/agents/frank/respond",
        json={"prompt": "Inspect ACC-100"},
        headers={"X-Dev-Role": "CREDIT_OFFICER", "X-Dev-User": "louis-user"},
    )
    assert forbidden.status_code == 403
    assert spy.respond_calls == []

    allowed = client.post(
        "/v1/agents/frank/respond",
        json={"prompt": "Inspect ACC-100", "correlation_id": "corr-api-1"},
        headers={"X-Dev-Role": "FRAUD_ANALYST", "X-Dev-User": "analyst-1"},
    )
    assert allowed.status_code == 200
    body = allowed.json()
    assert body["agent"] == "frank"
    assert body["actor"] == "analyst-1"
    assert body["correlation_id"] == "corr-api-1"
    assert body["output"] == "frank-reply:analyst-1:Inspect ACC-100"
    assert len(spy.respond_calls) == 1


def test_triggers_fraud_dispatch_agent_true_and_false() -> None:
    app = create_app()
    spy = SpyFrankAgent()
    scorer = FraudScoringEngine(state_store=InMemoryFraudStateStore(), cooldown_seconds=600)
    strict_auth = IdentityProvider(dev_auth_bypass=False, api_auth_token="secret-nexus-token")

    app.dependency_overrides[get_frank_agent] = lambda: spy
    app.dependency_overrides[get_fraud_scoring_engine] = lambda: scorer
    app.dependency_overrides[get_identity_provider] = lambda: strict_auth

    client = TestClient(app)
    headers = {"Authorization": "Bearer secret-nexus-token"}

    # Default dispatch_agent=false -> Milestone 1 behavior, no Frank call
    resp_no_dispatch = client.post(
        "/v1/triggers/fraud",
        json={
            "event_id": "evt-no-disp",
            "account_number": "ACC-TRIG-1",
            "amount": 50_000.0,
            "timestamp": datetime(2026, 12, 8, 10, 0, tzinfo=UTC).isoformat(),
            "new_device": True,
            "otp_fail_10m": 4,
            "is_outbound": True,
        },
        headers=headers,
    )
    assert resp_no_dispatch.status_code == 200
    assert resp_no_dispatch.json()["decision"] == "CRITICAL_TRIGGER"
    assert resp_no_dispatch.json()["agent_summary"] is None
    assert spy.trigger_calls == []

    # dispatch_agent=true on fresh account -> invokes Frank and returns agent_summary
    resp_dispatch = client.post(
        "/v1/triggers/fraud?dispatch_agent=true",
        json={
            "event_id": "evt-disp-1",
            "account_number": "ACC-TRIG-2",
            "score": 88.0,
            "decision": "CRITICAL_TRIGGER",
            "reason_codes": ["MULE_VELOCITY"],
            "detector_scores": {"MULE_VELOCITY": 88.0},
            "source": "edge_trigger",
        },
        headers=headers,
    )
    assert resp_dispatch.status_code == 200
    body = resp_dispatch.json()
    assert body["decision"] == "CRITICAL_TRIGGER"
    assert body["suppressed_by_cooldown"] is False
    assert body["agent_summary"] == "investigated:evt-disp-1:ACC-TRIG-2"
    assert len(spy.trigger_calls) == 1

    # Repeat within cooldown with dispatch_agent=true -> suppressed, Frank not called again
    resp_cooldown = client.post(
        "/v1/triggers/fraud?dispatch_agent=true",
        json={
            "event_id": "evt-disp-2",
            "account_number": "ACC-TRIG-2",
            "score": 88.0,
            "decision": "CRITICAL_TRIGGER",
            "reason_codes": ["MULE_VELOCITY"],
            "detector_scores": {"MULE_VELOCITY": 88.0},
            "source": "edge_trigger",
        },
        headers=headers,
    )
    assert resp_cooldown.status_code == 200
    assert resp_cooldown.json()["suppressed_by_cooldown"] is True
    assert resp_cooldown.json()["agent_summary"] is None
    assert len(spy.trigger_calls) == 1
