import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from core.interfaces.agents.charlie_compliance.i_charlie_agent import ICharlieAgent
from core.interfaces.agents.frank_fraud.i_frank_agent import IFrankAgent
from core.interfaces.agents.louis_underwriting.i_louis_agent import ILouisAgent
from core.interfaces.agents.sarah_security.i_sarah_agent import ISarahAgent
from core.interfaces.mcp.i_mcp_client import IMcpClientPort
from domain.agents.nexus_orchestrator.agent import NexusOrchestrator
from domain.agents.nexus_orchestrator.limits import NexusLimits
from domain.agents.nexus_orchestrator.pydantic_agent import nexus_agent
from infrastructure.bridges.peer_bridges import HttpDataPrismBridge, HttpUnaBridge
from infrastructure.governance.redis_token_budget import TokenBudgetService
from infrastructure.postgresql.repositories.nexus_thread_repo import InMemoryNexusThreadRepository


@dataclass
class FakeSpecialistSet:
    """Fake specialists with optional delay to verify concurrent parallel execution."""

    delay_seconds: float = 0.0
    active_count: int = 0
    max_concurrent: int = 0
    calls: list[tuple[str, str, str]] = field(default_factory=list)

    async def _track(self, name: str, actor: str, user_prompt: str) -> str:
        self.calls.append((name, actor, user_prompt))
        self.active_count += 1
        self.max_concurrent = max(self.max_concurrent, self.active_count)
        try:
            if self.delay_seconds > 0:
                await asyncio.sleep(self.delay_seconds)
        finally:
            self.active_count -= 1
        return f"{name} finding for '{user_prompt}'"


@dataclass
class NamedFakeAgent(IFrankAgent, ILouisAgent, ISarahAgent, ICharlieAgent):
    """Single-agent fake implementing respond(...) for distinct specialist tracking."""

    name: str
    shared: FakeSpecialistSet

    async def respond(
        self,
        actor: str,
        *,
        user_prompt: str,
        correlation_id: str = "",
    ) -> str:
        return await self.shared._track(self.name, actor, user_prompt)

    async def investigate_trigger(
        self,
        trigger: Any,
        *,
        actor: str = "frank-worker",
        correlation_id: str = "",
    ) -> str:
        return await self._track(self.name, actor, str(trigger))

    async def handle_bsf_notice(
        self,
        notice: dict[str, Any],
        *,
        actor: str = "frank-worker",
        correlation_id: str = "",
    ) -> str:
        return await self._track(self.name, actor, str(notice))

    async def review_application(
        self,
        application_code: str,
        *,
        actor: str = "louis-worker",
        correlation_id: str = "",
    ) -> str:
        return await self._track(self.name, actor, application_code)

    async def handle_loan_email(
        self,
        email_payload: dict[str, Any],
        *,
        actor: str = "louis-worker",
        correlation_id: str = "",
    ) -> str:
        return await self._track(self.name, actor, str(email_payload))

    async def investigate_security_event(
        self,
        event: dict[str, Any],
        *,
        actor: str = "sarah-worker",
        correlation_id: str = "",
    ) -> str:
        return await self._track(self.name, actor, str(event))

    async def handle_bsp_circular(
        self,
        circular_event: dict[str, Any],
        *,
        actor: str = "charlie-worker",
        correlation_id: str = "",
    ) -> str:
        return await self._track(self.name, actor, str(circular_event))


@dataclass
class FakeMcpClient(IMcpClientPort):
    """In-memory fake MCP client recording enterprise_tools invocations."""

    calls: list[dict[str, Any]] = field(default_factory=list)

    async def list_tools(self, server_name: str) -> list[dict[str, Any]]:
        return []

    async def call_tool(
        self,
        server_name: str,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        actor: str = "nexus-agent",
        approval_code: str | None = None,
        correlation_id: str = "",
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "server_name": server_name,
                "tool_name": tool_name,
                "arguments": arguments,
                "actor": actor,
                "approval_code": approval_code,
                "correlation_id": correlation_id,
            }
        )
        return {"structuredContent": {"ok": True, "tool": tool_name}}


def test_nexus_port_has_zero_pydantic_ai_imports() -> None:
    port_path = (
        Path(__file__).resolve().parents[2]
        / "src"
        / "core"
        / "interfaces"
        / "agents"
        / "nexus_orchestrator"
        / "i_nexus_orchestrator.py"
    )
    assert "pydantic_ai" not in port_path.read_text(encoding="utf-8")


async def test_peer_bridges_fallback_and_http_paths() -> None:
    unset_una = HttpUnaBridge(base_url=None)
    unset_dp = HttpDataPrismBridge(base_url="")
    una_fb = await unset_una.query_cx_summary(topic="instapay", actor="cxo-1")
    dp_fb = await unset_dp.query_analytics(question="npl", actor="cxo-1")
    assert isinstance(una_fb, str) and len(una_fb) > 10
    assert isinstance(dp_fb, str) and len(dp_fb) > 10

    def _ok_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/cx/summary":
            return httpx.Response(200, json={"source": "una", "nps_score": 71})
        if request.url.path == "/v1/analytics/query":
            return httpx.Response(200, json={"source": "dataprism", "npl_ratio_pct": 1.9})
        return httpx.Response(404)

    ok_transport = httpx.MockTransport(_ok_handler)
    live_una = HttpUnaBridge(base_url="http://una.local", transport=ok_transport)
    live_dp = HttpDataPrismBridge(base_url="http://dataprism.local", transport=ok_transport)
    assert await live_una.query_cx_summary(topic="nps", actor="cxo-1") == {
        "source": "una",
        "nps_score": 71,
    }
    assert await live_dp.query_analytics(question="npl", actor="cxo-1") == {
        "source": "dataprism",
        "npl_ratio_pct": 1.9,
    }

    def _fail_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1/cx/summary":
            raise httpx.ConnectError("connection refused", request=request)
        return httpx.Response(200, json={})

    fail_transport = httpx.MockTransport(_fail_handler)
    err_una = HttpUnaBridge(base_url="http://una.local", transport=fail_transport)
    empty_dp = HttpDataPrismBridge(base_url="http://dataprism.local", transport=fail_transport)
    una_err_fb = await err_una.query_cx_summary(topic="nps", actor="cxo-1")
    dp_empty_fb = await empty_dp.query_analytics(question="npl", actor="cxo-1")
    assert isinstance(una_err_fb, str) and "unreachable" in una_err_fb.lower()
    assert isinstance(dp_empty_fb, str) and len(dp_empty_fb) > 10


async def test_nexus_parallel_frank_louis_persists_thread_and_escalates_without_hitl_bypass() -> (
    None
):
    shared = FakeSpecialistSet(delay_seconds=0.05)
    mcp = FakeMcpClient()
    repo = InMemoryNexusThreadRepository()
    orchestrator = NexusOrchestrator(
        frank=NamedFakeAgent("frank", shared),
        louis=NamedFakeAgent("louis", shared),
        sarah=NamedFakeAgent("sarah", shared),
        charlie=NamedFakeAgent("charlie", shared),
        una=HttpUnaBridge(base_url=None),
        dataprism=HttpDataPrismBridge(base_url=None),
        mcp_client=mcp,
        token_budget=TokenBudgetService(daily_cap_php=5000.0),
        thread_repo=repo,
    )

    step = 0

    def model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal step
        step += 1
        if step == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "consult_specialists_parallel",
                        {
                            "queries": {
                                "frank": "Check AFASA hold on ACC-9001",
                                "louis": "Check loan status for LOAN-2026-009",
                            }
                        },
                    )
                ]
            )
        if step == 2:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "escalate_approval_priority",
                        {
                            "target_ref": "ACC-9001",
                            "directive": "CXO requests urgent risk lead review",
                            "approval_code": "APR-9001",
                        },
                    )
                ]
            )
        return ModelResponse(
            parts=[
                TextPart(
                    "Frank and Louis findings consolidated. Escalation APR-9001 sent; "
                    "HITL review remains mandatory."
                )
            ]
        )

    with nexus_agent.override(model=FunctionModel(model_fn)):
        result = await orchestrator.respond(
            "cxo.maria",
            user_prompt="Check fraud & loan risk for ACC-9001 and expedite APR-9001.",
            caller_roles=["CXO"],
            channel="web",
            correlation_id="corr-cxo-1",
        )

    # Concurrent execution verified: max_concurrent == 2 across Frank & Louis
    assert shared.max_concurrent == 2
    assert set(result.agents_invoked) == {"frank", "louis"}
    assert len(result.evidence_cards) == 2
    assert "HITL review remains mandatory" in result.answer

    # Enterprise escalation called Teams + Jira, never approve_request
    called_tools = {c["tool_name"] for c in mcp.calls}
    assert called_tools == {"post_teams_alert", "create_jira_issue"}
    assert all(c["server_name"] == "enterprise_tools" for c in mcp.calls)

    # Thread, messages, and COMPLETED run persisted
    summary = await repo.get_thread_summary(result.thread_id)
    assert summary is not None
    assert summary.user_id == "cxo.maria"
    assert [m.role for m in summary.messages] == ["user", "assistant"]
    assert len(summary.runs) == 1
    assert summary.runs[0].status == "COMPLETED"
    assert summary.runs[0].output_payload is not None
    assert set(summary.runs[0].output_payload["agents_invoked"]) == {"frank", "louis"}


async def test_nexus_enforces_caller_rbac_and_recovers_on_usage_limit() -> None:
    shared = FakeSpecialistSet()
    mcp = FakeMcpClient()
    repo = InMemoryNexusThreadRepository()
    orchestrator = NexusOrchestrator(
        frank=NamedFakeAgent("frank", shared),
        louis=NamedFakeAgent("louis", shared),
        sarah=NamedFakeAgent("sarah", shared),
        charlie=NamedFakeAgent("charlie", shared),
        una=HttpUnaBridge(base_url=None),
        dataprism=HttpDataPrismBridge(base_url=None),
        mcp_client=mcp,
        token_budget=TokenBudgetService(daily_cap_php=5000.0),
        thread_repo=repo,
        limits=NexusLimits(max_tool_calls=2, estimated_tokens=2000),
    )

    # 1) RBAC: FRAUD_ANALYST can consult Frank, is denied Sarah, and UsageLimitExceeded recovers
    step = 0

    def model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal step
        step += 1
        if info.model_settings and info.model_settings.get("tool_choice") == "none":
            tool_returns = [
                str(part.content)
                for msg in messages
                for part in getattr(msg, "parts", [])
                if getattr(part, "part_kind", None) == "tool-return"
            ]
            assert any("Access denied" in tr for tr in tool_returns)
            return ModelResponse(
                parts=[TextPart("Recovered: Sarah access-denied; budget exhausted.")]
            )
        if step == 1:
            return ModelResponse(
                parts=[ToolCallPart("consult_sarah", {"query": "Check CVEs"})]
            )
        return ModelResponse(
            parts=[
                ToolCallPart("consult_frank", {"query": "Check ACC-1"}),
                ToolCallPart("consult_louis", {"query": "Check loan"}),
            ]
        )

    with nexus_agent.override(model=FunctionModel(model_fn)):
        denied_result = await orchestrator.respond(
            "fraud.analyst",
            user_prompt="Check CVEs and ACC-1",
            caller_roles=["FRAUD_ANALYST"],
            channel="web",
            correlation_id="corr-rbac-1",
        )

    assert "Recovered:" in denied_result.answer
    assert shared.calls == []
    assert denied_result.agents_invoked == []

    # 2) Streaming + UsageLimitExceeded recovery after Frank succeeds
    stream_step = 0

    def stream_model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal stream_step
        stream_step += 1
        if info.model_settings and info.model_settings.get("tool_choice") == "none":
            tool_returns = [
                str(part.content)
                for msg in messages
                for part in getattr(msg, "parts", [])
                if getattr(part, "part_kind", None) == "tool-return"
            ]
            assert any("frank finding" in tr for tr in tool_returns)
            return ModelResponse(
                parts=[TextPart("Recovered: Frank findings collected for ACC-1.")]
            )
        if stream_step == 1:
            return ModelResponse(
                parts=[ToolCallPart("consult_frank", {"query": "Check ACC-1"})]
            )
        return ModelResponse(
            parts=[
                ToolCallPart("consult_una", {"topic": "NPS"}),
                ToolCallPart("consult_data_prism", {"question": "NPL"}),
            ]
        )

    with nexus_agent.override(model=FunctionModel(stream_model_fn)):
        events = [
            ev
            async for ev in orchestrator.stream_ask(
                "cxo.exec",
                user_prompt="Check ACC-1 and portfolio",
                caller_roles=["CXO"],
                channel="web",
                correlation_id="corr-stream-limit-1",
            )
        ]

    assert [c[0] for c in shared.calls] == ["frank"]
    event_types = [ev.event_type for ev in events]
    assert event_types[0] == "routing"
    assert "agent_joined" in event_types
    assert "evidence_card" in event_types
    assert event_types[-1] == "final_answer"
    final_data = events[-1].data
    assert "Recovered: Frank findings collected" in final_data["answer"]
    assert final_data["agents_invoked"] == ["frank"]
    assert json.loads(events[-1].model_dump_json())["event_type"] == "final_answer"
