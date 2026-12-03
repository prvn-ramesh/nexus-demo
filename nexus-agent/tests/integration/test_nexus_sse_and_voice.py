import base64
import json
from typing import Any

from fastapi.testclient import TestClient
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from container.dependencies import (
    get_charlie_agent,
    get_dataprism_bridge,
    get_frank_agent,
    get_identity_provider,
    get_livekit_voice_bridge,
    get_louis_agent,
    get_nexus_orchestrator,
    get_nexus_thread_repository,
    get_sarah_agent,
    get_una_bridge,
)
from domain.agents.nexus_orchestrator.agent import NexusOrchestrator
from domain.agents.nexus_orchestrator.pydantic_agent import nexus_agent
from infrastructure.auth.identity_provider import IdentityProvider
from infrastructure.bridges.peer_bridges import HttpDataPrismBridge, HttpUnaBridge
from infrastructure.governance.redis_token_budget import TokenBudgetService
from infrastructure.postgresql.repositories.nexus_thread_repo import InMemoryNexusThreadRepository
from infrastructure.voice.livekit_bridge import LiveKitVoiceBridge
from presentation.api.app import create_app
from tests.unit.test_nexus_orchestrator import FakeMcpClient, FakeSpecialistSet, NamedFakeAgent


def _decode_jwt_claims(jwt_token: str) -> dict[str, Any]:
    payload_b64 = jwt_token.split(".")[1]
    payload_b64 += "=" * (-len(payload_b64) % 4)
    return json.loads(base64.urlsafe_b64decode(payload_b64.encode("ascii")).decode("utf-8"))


def _build_test_orchestrator() -> tuple[NexusOrchestrator, InMemoryNexusThreadRepository]:
    shared = FakeSpecialistSet()
    repo = InMemoryNexusThreadRepository()
    orchestrator = NexusOrchestrator(
        frank=NamedFakeAgent("frank", shared),
        louis=NamedFakeAgent("louis", shared),
        sarah=NamedFakeAgent("sarah", shared),
        charlie=NamedFakeAgent("charlie", shared),
        una=HttpUnaBridge(base_url=None),
        dataprism=HttpDataPrismBridge(base_url=None),
        mcp_client=FakeMcpClient(),
        token_budget=TokenBudgetService(daily_cap_php=5000.0),
        thread_repo=repo,
    )
    return orchestrator, repo


def test_nexus_ask_json_sse_thread_access_and_rbac() -> None:
    app = create_app()
    orchestrator, repo = _build_test_orchestrator()
    bypass_auth = IdentityProvider(dev_auth_bypass=True)

    app.dependency_overrides[get_nexus_orchestrator] = lambda: orchestrator
    app.dependency_overrides[get_nexus_thread_repository] = lambda: repo
    app.dependency_overrides[get_identity_provider] = lambda: bypass_auth

    client = TestClient(app)

    # Disallowed role -> 403
    forbidden = client.post(
        "/v1/nexus/ask",
        json={"prompt": "Summary please"},
        headers={"X-Dev-Role": "VIEWER", "X-Dev-User": "viewer-1"},
    )
    assert forbidden.status_code == 403

    def _build_model() -> FunctionModel:
        step = 0

        def _fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            nonlocal step
            step += 1
            if step == 1:
                return ModelResponse(
                    parts=[ToolCallPart("consult_frank", {"query": "Check ACC-77"})]
                )
            return ModelResponse(parts=[TextPart("Executive brief: ACC-77 under AFASA review.")])

        return FunctionModel(_fn)

    # JSON mode
    with nexus_agent.override(model=_build_model()):
        json_resp = client.post(
            "/v1/nexus/ask",
            json={"prompt": "Status of ACC-77?", "correlation_id": "corr-json-1"},
            headers={"X-Dev-Role": "FRAUD_ANALYST", "X-Dev-User": "analyst.kim"},
        )
    assert json_resp.status_code == 200
    body = json_resp.json()
    assert body["actor"] == "analyst.kim"
    assert body["agents_invoked"] == ["frank"]
    assert "ACC-77" in body["answer"]
    thread_id = body["thread_id"]

    # Thread access: owner -> 200, CXO -> 200, AUDITOR -> 200, unrelated FRAUD_ANALYST -> 403
    assert (
        client.get(
            f"/v1/nexus/threads/{thread_id}",
            headers={"X-Dev-Role": "FRAUD_ANALYST", "X-Dev-User": "analyst.kim"},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/v1/nexus/threads/{thread_id}",
            headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/v1/nexus/threads/{thread_id}",
            headers={"X-Dev-Role": "AUDITOR", "X-Dev-User": "audit.ben"},
        ).status_code
        == 200
    )
    assert (
        client.get(
            f"/v1/nexus/threads/{thread_id}",
            headers={"X-Dev-Role": "FRAUD_ANALYST", "X-Dev-User": "other.analyst"},
        ).status_code
        == 403
    )

    # SSE mode via body.stream=True
    with nexus_agent.override(model=_build_model()):
        sse_resp = client.post(
            "/v1/nexus/ask",
            json={"prompt": "Stream ACC-77", "stream": True, "correlation_id": "corr-sse-1"},
            headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
        )
    assert sse_resp.status_code == 200
    assert sse_resp.headers["content-type"].startswith("text/event-stream")
    raw_sse = sse_resp.text
    assert "event: routing\n" in raw_sse
    assert "event: agent_joined\n" in raw_sse
    assert "event: evidence_card\n" in raw_sse
    assert "event: final_answer\n" in raw_sse

    # SSE mode via Accept: text/event-stream header (even when stream=False)
    with nexus_agent.override(model=_build_model()):
        accept_sse = client.post(
            "/v1/nexus/ask",
            json={"prompt": "Stream ACC-77 via Accept"},
            headers={
                "X-Dev-Role": "CXO",
                "X-Dev-User": "cxo.elena",
                "Accept": "text/event-stream",
            },
        )
    assert accept_sse.status_code == 200
    assert accept_sse.headers["content-type"].startswith("text/event-stream")
    assert "event: final_answer\n" in accept_sse.text

    # Fail-closed 401 when auth is strict
    strict_auth = IdentityProvider(dev_auth_bypass=False, api_auth_token="secret")
    app.dependency_overrides[get_identity_provider] = lambda: strict_auth
    unauth = client.post("/v1/nexus/ask", json={"prompt": "Hi"})
    assert unauth.status_code == 401


def test_voice_token_fail_closed_minting_and_voice_turn() -> None:
    app = create_app()
    orchestrator, repo = _build_test_orchestrator()
    bypass_auth = IdentityProvider(dev_auth_bypass=True)

    # Blank LiveKit creds -> fail closed (503)
    unconfigured_bridge = LiveKitVoiceBridge(
        orchestrator=orchestrator,
        livekit_url="wss://livekit.example",
        api_key="",
        api_secret="",
    )
    app.dependency_overrides[get_identity_provider] = lambda: bypass_auth
    app.dependency_overrides[get_livekit_voice_bridge] = lambda: unconfigured_bridge
    app.dependency_overrides[get_nexus_orchestrator] = lambda: orchestrator
    app.dependency_overrides[get_nexus_thread_repository] = lambda: repo
    # Keep unused overrides clean
    _ = (get_frank_agent, get_louis_agent, get_sarah_agent, get_charlie_agent)
    _ = (get_una_bridge, get_dataprism_bridge)

    client = TestClient(app)
    fail_resp = client.post(
        "/v1/voice/token",
        json={"room_name": "cxo-briefing"},
        headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
    )
    assert fail_resp.status_code == 503

    # Configured LiveKit creds -> valid HS256 JWT minted
    configured_bridge = LiveKitVoiceBridge(
        orchestrator=orchestrator,
        livekit_url="wss://livekit.example",
        api_key="devkey_nexus",
        api_secret="super_secret_livekit_signing_key_123456",
    )
    app.dependency_overrides[get_livekit_voice_bridge] = lambda: configured_bridge

    ok_token_resp = client.post(
        "/v1/voice/token",
        json={"room_name": "cxo-briefing"},
        headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
    )
    assert ok_token_resp.status_code == 200
    token_body = ok_token_resp.json()
    assert token_body["identity"] == "cxo.elena"
    assert token_body["room_name"] == "cxo-briefing"
    assert token_body["livekit_url"] == "wss://livekit.example"
    claims = _decode_jwt_claims(token_body["token"])
    assert claims["sub"] == "cxo.elena"
    assert claims["iss"] == "devkey_nexus"
    assert claims["video"]["room"] == "cxo-briefing"
    assert claims["video"]["roomJoin"] is True

    # Voice turn routes through NexusOrchestrator with channel='voice'
    step = 0

    def _voice_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal step
        step += 1
        if step == 1:
            return ModelResponse(
                parts=[ToolCallPart("consult_data_prism", {"question": "MTD disbursements"})]
            )
        return ModelResponse(
            parts=[
                TextPart(
                    "## Briefing\nMTD loan disbursements stand at **PHP 485M** with 2.15% NPL."
                )
            ]
        )

    with nexus_agent.override(model=FunctionModel(_voice_model)):
        turn_resp = client.post(
            "/v1/voice/turn",
            json={"transcript": "Give me MTD loan disbursements", "correlation_id": "voice-1"},
            headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
        )
    assert turn_resp.status_code == 200
    turn_body = turn_resp.json()
    assert turn_body["agents_invoked"] == ["dataprism"]
    assert "PHP 485M" in turn_body["spoken_summary"]
    assert "#" not in turn_body["spoken_summary"]
    assert "*" not in turn_body["spoken_summary"]

    # Confirm persisted thread recorded channel='voice'
    thread_resp = client.get(
        f"/v1/nexus/threads/{turn_body['thread_id']}",
        headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
    )
    assert thread_resp.status_code == 200
    assert thread_resp.json()["metadata_json"]["channel"] == "voice"
