from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel
from pydantic_ai.models.test import TestModel

from core.interfaces.mcp.i_mcp_client import IMcpClientPort
from domain.agents.charlie_compliance.agent import CharlieAgent
from domain.agents.charlie_compliance.limits import CharlieLimits
from domain.agents.charlie_compliance.pydantic_agent import charlie_agent
from domain.agents.louis_underwriting.agent import LouisAgent
from domain.agents.louis_underwriting.limits import LouisLimits
from domain.agents.louis_underwriting.pydantic_agent import louis_agent
from domain.agents.sarah_security.agent import SarahAgent
from domain.agents.sarah_security.limits import SarahLimits
from domain.agents.sarah_security.pydantic_agent import sarah_agent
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


def test_agent_ports_have_zero_pydantic_ai_imports() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "core" / "interfaces" / "agents"
    for port_file in (
        root / "louis_underwriting" / "i_louis_agent.py",
        root / "sarah_security" / "i_sarah_agent.py",
        root / "charlie_compliance" / "i_charlie_agent.py",
    ):
        text = port_file.read_text(encoding="utf-8")
        assert "pydantic_ai" not in text


async def test_louis_reviews_application_and_queues_loan_decision_hitl() -> None:
    mcp = FakeMcpClient(
        responses={
            "query_loan_application": {
                "structuredContent": {
                    "application_code": "LOAN-2026-001",
                    "requested_amount": "250000.00",
                    "status": "UNDER_REVIEW",
                }
            },
            "list_loan_documents": {
                "structuredContent": [
                    {"doc_id": "doc-1", "doc_type": "ITR", "verified": True},
                    {"doc_id": "doc-2", "doc_type": "PAYSLIP", "verified": False},
                ]
            },
            "get_document_payload": {
                "structuredContent": {"doc_id": "doc-2", "ocr_quality": "LOW", "verified": False}
            },
            "assess_loan_affordability": {
                "structuredContent": {
                    "application_code": "LOAN-2026-001",
                    "debt_to_income_ratio": "0.3100",
                    "credit_score": 720,
                    "affordable": True,
                }
            },
            "send_masked_email": {"structuredContent": {"sent": True, "message_id": "mail-1"}},
            "create_jira_issue": {"structuredContent": {"key": "LEND-42"}},
            "create_approval_request": {
                "structuredContent": {
                    "approval_code": "APR-LOAN-1",
                    "action_type": "LOAN_DECISION",
                    "status": "PENDING",
                }
            },
        }
    )
    budget = TokenBudgetService(daily_cap_php=1000.0)
    agent = LouisAgent(mcp_client=mcp, token_budget=budget)

    scripted_calls = [
        ("query_loan_application", {"application_code": "LOAN-2026-001"}),
        ("list_loan_documents", {"application_code": "LOAN-2026-001"}),
        ("get_document_payload", {"application_code": "LOAN-2026-001", "doc_id": "doc-2"}),
        ("assess_loan_affordability", {"application_code": "LOAN-2026-001"}),
        (
            "send_masked_email",
            {
                "to_addr": "applicant@example.com",
                "subject": "Document re-upload for LOAN-2026-001",
                "body_text": "Please re-upload a clearer payslip.",
            },
        ),
        (
            "create_jira_issue",
            {
                "project_key": "LEND",
                "summary": "Underwriting review LOAN-2026-001",
                "description": "DTI 0.31, score 720; HITL LOAN_DECISION queued.",
            },
        ),
        (
            "request_loan_decision_approval",
            {
                "application_code": "LOAN-2026-001",
                "recommendation": "APPROVE",
                "reason": "DTI 31%, credit score 720, pending final payslip check.",
                "amount": "250000.00",
            },
        ),
    ]
    step = 0

    def model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal step
        if step < len(scripted_calls):
            name, args = scripted_calls[step]
            step += 1
            return ModelResponse(parts=[ToolCallPart(name, args)])
        return ModelResponse(
            parts=[TextPart("LOAN-2026-001 assessed; LOAN_DECISION APR-LOAN-1 queued for HITL.")]
        )

    with louis_agent.override(model=FunctionModel(model_fn)):
        out = await agent.review_application(
            "LOAN-2026-001", actor="credit-1", correlation_id="corr-loan-1"
        )

    assert "LOAN_DECISION" in out
    assert [c["tool_name"] for c in mcp.calls] == [
        "query_loan_application",
        "list_loan_documents",
        "get_document_payload",
        "assess_loan_affordability",
        "send_masked_email",
        "create_jira_issue",
        "create_approval_request",
    ]
    assert mcp.calls[0]["server_name"] == "loan_origination"
    approval_call = mcp.calls[-1]
    assert approval_call["server_name"] == "enterprise_tools"
    assert approval_call["arguments"]["action_type"] == "LOAN_DECISION"
    assert approval_call["arguments"]["target_ref"] == "LOAN-2026-001"
    assert approval_call["actor"] == "credit-1"
    assert approval_call["correlation_id"] == "corr-loan-1"

    with louis_agent.override(model=TestModel()):
        email_out = await agent.handle_loan_email(
            {"message_id": "msg-l1", "application_code": "LOAN-2026-001"}
        )
    assert isinstance(email_out, str) and len(email_out) > 0


async def test_sarah_investigates_security_event_and_queues_pr_merge_hitl() -> None:
    mcp = FakeMcpClient(
        responses={
            "scan_sbom_dependencies": {
                "structuredContent": [
                    {
                        "service_name": "payments-api",
                        "package_name": "cryptography",
                        "cve_id": "CVE-2026-0001",
                        "reachable": True,
                    }
                ]
            },
            "check_pat_anomalies": {
                "structuredContent": [{"token_id": "pat-9", "foreign_ip": "198.51.100.77"}]
            },
            "open_patch_pr_record": {
                "structuredContent": {"pr_record_key": "SEC-77", "status": "OPENED_DRAFT"}
            },
            "quarantine_email_thread": {
                "structuredContent": {"message_id": "mail-inj-1", "quarantined": True}
            },
            "create_jira_issue": {"structuredContent": {"key": "SEC-78"}},
            "post_teams_alert": {"structuredContent": {"channel": "secops", "sent": True}},
            "create_approval_request": {
                "structuredContent": {
                    "approval_code": "APR-SEC-1",
                    "action_type": "SEC_PR_MERGE",
                    "status": "PENDING",
                }
            },
        }
    )
    budget = TokenBudgetService(daily_cap_php=1000.0)
    agent = SarahAgent(mcp_client=mcp, token_budget=budget)

    scripted_calls = [
        ("scan_sbom_dependencies", {"service_name": "payments-api", "reachable_only": True}),
        ("check_pat_anomalies", {"anomalous_only": True}),
        (
            "quarantine_email_thread",
            {"message_id": "mail-inj-1", "reason": "Prompt injection detected"},
        ),
        (
            "open_patch_pr_record",
            {
                "service_name": "payments-api",
                "package_name": "cryptography",
                "target_version": "44.0.1",
                "cve_id": "CVE-2026-0001",
            },
        ),
        (
            "create_jira_issue",
            {
                "project_key": "SEC",
                "summary": "PAT anomaly & CVE-2026-0001 on payments-api",
                "description": "Quarantined mail-inj-1; draft PR SEC-77 opened.",
            },
        ),
        (
            "post_teams_alert",
            {
                "channel_name": "secops",
                "subject": "Reachable CVE + PAT Anomaly",
                "body": "Draft PR SEC-77 opened; HITL SEC_PR_MERGE queued.",
                "severity": "CRITICAL",
            },
        ),
        (
            "request_pr_merge_approval",
            {
                "pr_ref": "SEC-77",
                "reason": "Remediate reachable CVE-2026-0001 in payments-api.",
            },
        ),
    ]
    step = 0

    def model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal step
        if step < len(scripted_calls):
            name, args = scripted_calls[step]
            step += 1
            return ModelResponse(parts=[ToolCallPart(name, args)])
        return ModelResponse(
            parts=[TextPart("Draft PR SEC-77 opened; SEC_PR_MERGE APR-SEC-1 queued for CISO.")]
        )

    with sarah_agent.override(model=FunctionModel(model_fn)):
        out = await agent.investigate_security_event(
            {"event_id": "sec-evt-1", "service_name": "payments-api"},
            actor="secops-1",
            correlation_id="corr-sec-1",
        )

    assert "SEC_PR_MERGE" in out
    called = [c["tool_name"] for c in mcp.calls]
    assert called == [
        "scan_sbom_dependencies",
        "check_pat_anomalies",
        "quarantine_email_thread",
        "open_patch_pr_record",
        "create_jira_issue",
        "post_teams_alert",
        "create_approval_request",
    ]
    assert mcp.calls[-1]["arguments"]["action_type"] == "SEC_PR_MERGE"
    assert mcp.calls[-1]["arguments"]["target_ref"] == "SEC-77"

    with sarah_agent.override(model=TestModel()):
        test_out = await agent.respond("secops-1", user_prompt="List reachable CVEs")
    assert isinstance(test_out, str) and len(test_out) > 0


async def test_charlie_handles_bsp_circular_and_queues_filing_hitl() -> None:
    mcp = FakeMcpClient(
        responses={
            "list_bsp_circulars": {
                "structuredContent": [
                    {"circular_number": "BSP-1201", "title": "TD Rate Cap Update"}
                ]
            },
            "map_circular_impact": {
                "structuredContent": {
                    "circular_number": "BSP-1201",
                    "impacted_products": [{"product_code": "UNO-TD-12M"}],
                }
            },
            "create_jira_issue": {"structuredContent": {"key": "COMP-19"}},
            "post_teams_alert": {"structuredContent": {"channel": "compliance-ops", "sent": True}},
            "send_masked_email": {"structuredContent": {"sent": True, "message_id": "mail-c1"}},
            "create_approval_request": {
                "structuredContent": {
                    "approval_code": "APR-BSP-1",
                    "action_type": "BSP_FILING",
                    "status": "PENDING",
                }
            },
        }
    )
    budget = TokenBudgetService(daily_cap_php=1000.0)
    agent = CharlieAgent(mcp_client=mcp, token_budget=budget)

    scripted_calls = [
        ("list_bsp_circulars", {"status": "ACTIVE"}),
        ("map_circular_impact", {"circular_number": "BSP-1201"}),
        (
            "create_jira_issue",
            {
                "project_key": "COMP",
                "summary": "BSP-1201 impact on UNO-TD-12M",
                "description": "Mapped impacted time-deposit product; HITL BSP_FILING queued.",
            },
        ),
        (
            "post_teams_alert",
            {
                "channel_name": "compliance-ops",
                "subject": "BSP-1201 Impact Assessment",
                "body": "UNO-TD-12M impacted; filing queued for CCO sign-off.",
                "severity": "HIGH",
            },
        ),
        (
            "send_masked_email",
            {
                "to_addr": "compliance@uno.ph",
                "subject": "BSP-1201 Impact Summary",
                "body_text": "Filing approval APR-BSP-1 queued for review.",
            },
        ),
        (
            "request_bsp_filing_approval",
            {
                "circular_number": "BSP-1201",
                "reason": "Submit compliance attestation for UNO-TD-12M before deadline.",
            },
        ),
    ]
    step = 0

    def model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal step
        if step < len(scripted_calls):
            name, args = scripted_calls[step]
            step += 1
            return ModelResponse(parts=[ToolCallPart(name, args)])
        return ModelResponse(
            parts=[TextPart("BSP-1201 mapped; HITL BSP_FILING APR-BSP-1 queued for CCO.")]
        )

    with charlie_agent.override(model=FunctionModel(model_fn)):
        out = await agent.handle_bsp_circular(
            {"circular_number": "BSP-1201"},
            actor="cco-1",
            correlation_id="corr-bsp-1",
        )

    assert "BSP_FILING" in out
    assert [c["tool_name"] for c in mcp.calls] == [
        "list_bsp_circulars",
        "map_circular_impact",
        "create_jira_issue",
        "post_teams_alert",
        "send_masked_email",
        "create_approval_request",
    ]
    assert mcp.calls[-1]["arguments"]["action_type"] == "BSP_FILING"
    assert mcp.calls[-1]["arguments"]["target_ref"] == "BSP-1201"

    with charlie_agent.override(model=TestModel()):
        test_out = await agent.respond("cco-1", user_prompt="Check active BSP circulars")
    assert isinstance(test_out, str) and len(test_out) > 0


async def test_specialist_agents_normalize_empty_outputs_and_recover_on_usage_limit() -> None:
    mcp = FakeMcpClient(
        responses={
            "query_loan_application": {"structuredContent": {}},
            "scan_sbom_dependencies": {"structuredContent": []},
            "list_bsp_circulars": {"structuredContent": None},
        }
    )
    budget = TokenBudgetService(daily_cap_php=1000.0)

    louis = LouisAgent(
        mcp_client=mcp,
        token_budget=budget,
        limits=LouisLimits(max_tool_calls=2, estimated_tokens=1000),
    )
    sarah = SarahAgent(
        mcp_client=mcp,
        token_budget=budget,
        limits=SarahLimits(max_tool_calls=2, estimated_tokens=1000),
    )
    charlie = CharlieAgent(
        mcp_client=mcp,
        token_budget=budget,
        limits=CharlieLimits(max_tool_calls=2, estimated_tokens=1000),
    )

    def make_limit_exceeding_model(
        first_tool: str,
        first_args: dict[str, Any],
        parallel_calls: list[tuple[str, dict[str, Any]]],
        expected_empty_substr: str,
    ) -> Any:
        step = 0

        def _fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
            nonlocal step
            step += 1
            if info.model_settings and info.model_settings.get("tool_choice") == "none":
                tool_returns = [
                    str(part.content)
                    for msg in messages
                    for part in getattr(msg, "parts", [])
                    if getattr(part, "part_kind", None) == "tool-return"
                ]
                assert any(expected_empty_substr in r for r in tool_returns)
                return ModelResponse(parts=[TextPart(f"Recovered with: {tool_returns[0]}")])
            if step == 1:
                return ModelResponse(parts=[ToolCallPart(first_tool, first_args)])
            return ModelResponse(parts=[ToolCallPart(name, args) for name, args in parallel_calls])

        return FunctionModel(_fn)

    with louis_agent.override(
        model=make_limit_exceeding_model(
            "query_loan_application",
            {"application_code": "LOAN-EMPTY"},
            [
                ("list_loan_documents", {"application_code": "LOAN-EMPTY"}),
                ("assess_loan_affordability", {"application_code": "LOAN-EMPTY"}),
            ],
            "No matching loan applications found.",
        )
    ):
        louis_reply = await louis.respond("credit-1", user_prompt="Check LOAN-EMPTY")
    assert "No matching loan applications found." in louis_reply

    with sarah_agent.override(
        model=make_limit_exceeding_model(
            "scan_sbom_dependencies",
            {"service_name": "clean-svc"},
            [
                ("check_pat_anomalies", {"anomalous_only": True}),
                ("quarantine_email_thread", {"message_id": "m-1"}),
            ],
            "No matching SBOM vulnerabilities found.",
        )
    ):
        sarah_reply = await sarah.respond("secops-1", user_prompt="Scan clean-svc")
    assert "No matching SBOM vulnerabilities found." in sarah_reply

    with charlie_agent.override(
        model=make_limit_exceeding_model(
            "list_bsp_circulars",
            {"status": "ARCHIVED"},
            [
                ("map_circular_impact", {"circular_number": "BSP-0"}),
                ("create_jira_issue", {"project_key": "COMP", "summary": "s", "description": "d"}),
            ],
            "No BSP circulars matched the requested filter.",
        )
    ):
        charlie_reply = await charlie.respond("cco-1", user_prompt="List archived circulars")
    assert "No BSP circulars matched the requested filter." in charlie_reply
