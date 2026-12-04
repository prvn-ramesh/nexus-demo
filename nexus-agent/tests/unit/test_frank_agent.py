from dataclasses import dataclass, field
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel

from core.entities.fraud import AnomalyTriggerEvent
from core.interfaces.mcp.i_mcp_client import IMcpClientPort
from domain.agents.frank_fraud.agent import _FALLBACK_FAILURE_REPLY, FrankAgent
from domain.agents.frank_fraud.limits import FrankLimits
from domain.agents.frank_fraud.pydantic_agent import frank_agent
from infrastructure.governance.redis_token_budget import TokenBudgetService


@dataclass
class FakeMcpClient(IMcpClientPort):
    """In-memory fake MCP client recording all tool invocations."""

    responses: dict[str, dict[str, Any]] = field(default_factory=dict)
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
        return self.responses.get(
            tool_name,
            {"structuredContent": {"ok": True, "tool": tool_name}},
        )


async def test_frank_investigates_trigger_calls_mcp_tools_and_never_freezes() -> None:
    mcp = FakeMcpClient(
        responses={
            "get_account_baseline": {
                "structuredContent": {
                    "account_number": "ACC-9001",
                    "avg_bal_90d": 15000.0,
                    "status": "ACTIVE",
                }
            },
            "fetch_account_transactions": {
                "structuredContent": [{"tx_ref": "TX-1", "amount": 120000.0, "type": "OUTBOUND"}]
            },
            "flag_account": {
                "structuredContent": {"account_number": "ACC-9001", "status": "WATCHLIST"}
            },
            "create_jira_issue": {"structuredContent": {"key": "FRAUD-101"}},
            "post_teams_alert": {"structuredContent": {"id": "msg-1", "channel": "fraud-ops"}},
            "create_approval_request": {
                "structuredContent": {
                    "approval_code": "APR-123456",
                    "action_type": "FREEZE_ACCOUNT",
                    "status": "PENDING",
                }
            },
        }
    )
    budget = TokenBudgetService(daily_cap_php=1000.0, warn_ratio=0.8)
    agent = FrankAgent(mcp_client=mcp, token_budget=budget)

    scripted_calls = [
        ("get_account_baseline", {"account_number": "ACC-9001"}),
        ("fetch_account_transactions", {"account_number": "ACC-9001", "limit": 25}),
        ("flag_account", {"account_number": "ACC-9001", "reason": "CRITICAL_TRIGGER ATO/Spike"}),
        (
            "create_jira_issue",
            {
                "project_key": "FRAUD",
                "summary": "Critical anomaly on ACC-9001",
                "description": "Watchlist placed; freeze approval queued.",
            },
        ),
        (
            "post_teams_alert",
            {
                "channel_name": "fraud-ops",
                "subject": "CRITICAL_TRIGGER ACC-9001",
                "body": "Watchlist placed and HITL freeze queued.",
                "severity": "CRITICAL",
            },
        ),
        (
            "request_afasa_freeze_approval",
            {
                "account_number": "ACC-9001",
                "reason": "Suspected ATO & rapid outbound drain",
            },
        ),
    ]
    step = 0

    def model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal step
        if step < len(scripted_calls):
            tool_name, args = scripted_calls[step]
            step += 1
            return ModelResponse(parts=[ToolCallPart(tool_name, args)])
        return ModelResponse(
            parts=[
                TextPart(
                    "ACC-9001 placed on WATCHLIST; Jira FRAUD-101 and freeze APR-123456 queued."
                )
            ]
        )

    trigger = AnomalyTriggerEvent(
        event_id="evt-crit-9001",
        account_number="ACC-9001",
        score=92.5,
        decision="CRITICAL_TRIGGER",
        reason_codes=["ATO_IMSI_PHISHING", "AMOUNT_SPIKE"],
        detector_scores={"ATO_IMSI_PHISHING": 92.0},
    )

    with frank_agent.override(model=FunctionModel(model_fn)):
        summary = await agent.investigate_trigger(
            trigger, actor="frank-worker", correlation_id="corr-9001"
        )

    assert "WATCHLIST" in summary
    called_tools = [call["tool_name"] for call in mcp.calls]
    assert called_tools == [
        "get_account_baseline",
        "fetch_account_transactions",
        "flag_account",
        "create_jira_issue",
        "post_teams_alert",
        "create_approval_request",
    ]
    assert "freeze_account" not in called_tools

    approval_call = mcp.calls[-1]
    assert approval_call["server_name"] == "enterprise_tools"
    assert approval_call["arguments"]["action_type"] == "FREEZE_ACCOUNT"
    assert approval_call["arguments"]["target_ref"] == "ACC-9001"
    assert approval_call["actor"] == "frank-worker"
    assert approval_call["correlation_id"] == "corr-9001"


async def test_frank_handles_bsf_notice_and_non_empty_tool_outputs() -> None:
    mcp = FakeMcpClient(
        responses={
            "get_account_baseline": {"structuredContent": {}},
            "fetch_account_transactions": {"structuredContent": []},
            "flag_account": {},
            "create_jira_issue": {"structuredContent": None},
            "post_teams_alert": {"structuredContent": {"sent": True}},
            "create_approval_request": {"structuredContent": {"approval_code": "APR-BSF-1"}},
        }
    )
    budget = TokenBudgetService(daily_cap_php=1000.0)
    agent = FrankAgent(mcp_client=mcp, token_budget=budget)

    seen_tool_returns: list[Any] = []

    def inspect_messages(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        for msg in messages:
            for part in getattr(msg, "parts", []):
                if getattr(part, "part_kind", None) == "tool-return":
                    seen_tool_returns.append(part.content)
        if not seen_tool_returns:
            return ModelResponse(
                parts=[ToolCallPart("fetch_account_transactions", {"account_number": "ACC-BSF-1"})]
            )
        return ModelResponse(parts=[TextPart("BSF notice processed with non-empty tool results.")])

    with frank_agent.override(model=FunctionModel(inspect_messages)):
        out = await agent.handle_bsf_notice(
            {
                "message_id": "bsf-msg-1",
                "mailbox": "FRAUD_BSF",
                "subject": "4-Hr AFASA Hold Notice for ACC-BSF-1",
                "body_text": "Disputed transfer PHP 85,000.",
            }
        )

    assert "BSF notice processed" in out
    assert seen_tool_returns == ["No recent transactions found for account 'ACC-BSF-1'."]

    # Also verify TestModel executes cleanly with no live credentials
    with frank_agent.override(model=TestModel()):
        test_out = await agent.respond("analyst-1", user_prompt="Summarize ACC-BSF-1 status")
    assert isinstance(test_out, str) and len(test_out) > 0


async def test_frank_recovers_gracefully_on_usage_limit_exceeded() -> None:
    mcp = FakeMcpClient(
        responses={
            "get_account_baseline": {
                "structuredContent": {"account_number": "ACC-LIM-1", "status": "ACTIVE"}
            }
        }
    )
    budget = TokenBudgetService(daily_cap_php=1000.0)
    agent = FrankAgent(
        mcp_client=mcp,
        token_budget=budget,
        limits=FrankLimits(max_tool_calls=2, estimated_tokens=1000),
    )

    step = 0

    def exceed_after_baseline_model(
        messages: list[ModelMessage], info: AgentInfo
    ) -> ModelResponse:
        nonlocal step
        step += 1
        if info.model_settings and info.model_settings.get("tool_choice") == "none":
            prior_parts = [
                part.content
                for msg in messages
                for part in getattr(msg, "parts", [])
                if getattr(part, "part_kind", None) == "tool-return"
            ]
            assert any("ACC-LIM-1" in str(p) for p in prior_parts)
            return ModelResponse(
                parts=[
                    TextPart(
                        "Synthesized recovery output from baseline snapshot: ACC-LIM-1 ACTIVE."
                    )
                ]
            )
        if step == 1:
            return ModelResponse(
                parts=[ToolCallPart("get_account_baseline", {"account_number": "ACC-LIM-1"})]
            )
        # Step 2 emits 2 parallel tool calls while only 1 remains -> triggers UsageLimitExceeded
        return ModelResponse(
            parts=[
                ToolCallPart("fetch_account_transactions", {"account_number": "ACC-LIM-1"}),
                ToolCallPart("flag_account", {"account_number": "ACC-LIM-1", "reason": "Spike"}),
            ]
        )

    with frank_agent.override(model=FunctionModel(exceed_after_baseline_model)):
        reply = await agent.respond("analyst-1", user_prompt="Check ACC-LIM-1")

    assert reply == "Synthesized recovery output from baseline snapshot: ACC-LIM-1 ACTIVE."
    assert reply != _FALLBACK_FAILURE_REPLY
    assert [c["tool_name"] for c in mcp.calls] == ["get_account_baseline"]


async def test_frank_budget_cap_blocks_execution() -> None:
    mcp = FakeMcpClient()
    budget = TokenBudgetService(daily_cap_php=0.0001)
    agent = FrankAgent(mcp_client=mcp, token_budget=budget)

    with frank_agent.override(model=TestModel()):
        reply = await agent.respond("analyst-1", user_prompt="Check ACC-1")

    assert "budget" in reply.lower()
    assert mcp.calls == []


async def test_frank_broad_fraud_overview_uses_list_tools() -> None:
    mcp = FakeMcpClient(
        responses={
            "list_accounts": {
                "structuredContent": [
                    {
                        "account_number": "ACC-0001-4471",
                        "status": "HOLD_REQUESTED",
                        "balance": "37530.00",
                        "hold_reason": "Pending AFASA human approval (FA-24118)",
                    }
                ]
            },
            "list_approvals": {
                "structuredContent": [
                    {
                        "approval_code": "APR-24118",
                        "action_type": "FREEZE_ACCOUNT",
                        "target_ref": "ACC-0001-4471",
                        "status": "PENDING",
                    }
                ]
            },
            "list_jira_issues": {
                "structuredContent": "No Jira issues matched the requested filter."
            },
        }
    )
    agent = FrankAgent(mcp_client=mcp, token_budget=TokenBudgetService())

    def overview_model(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del info
        tool_returns = [
            part
            for msg in messages
            for part in getattr(msg, "parts", [])
            if getattr(part, "part_kind", None) == "tool-return"
        ]
        if not tool_returns:
            return ModelResponse(
                parts=[
                    ToolCallPart("list_flagged_accounts", {"status": "HOLD_REQUESTED"}),
                    ToolCallPart("list_fraud_approvals", {"status": "PENDING"}),
                    ToolCallPart("list_fraud_tickets", {}),
                ]
            )
        return ModelResponse(
            parts=[
                TextPart(
                    "Active fraud queue: ACC-0001-4471 (HOLD_REQUESTED), HITL APR-24118 pending."
                )
            ]
        )

    with frank_agent.override(model=FunctionModel(overview_model)):
        reply = await agent.respond("cfo@unobank.ph", user_prompt="Pull the latest fraud summary")

    assert "ACC-0001-4471" in reply
    assert "APR-24118" in reply
    assert [c["tool_name"] for c in mcp.calls] == [
        "list_accounts",
        "list_approvals",
        "list_jira_issues",
    ]
