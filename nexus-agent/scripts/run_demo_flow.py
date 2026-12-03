from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import os
import sys
import types
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx

NEXUS_ROOT = Path(__file__).resolve().parents[1]
NEXUS_SRC = NEXUS_ROOT / "src"
DEFAULT_MOCK_BANK_ROOT = NEXUS_ROOT.parent / "mock-bank"

if str(NEXUS_SRC) not in sys.path:
    sys.path.insert(0, str(NEXUS_SRC))

from fastapi import FastAPI  # noqa: E402
from pydantic_ai.messages import (  # noqa: E402
    ModelMessage,
    ModelResponse,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
    UserPromptPart,
)
from pydantic_ai.models.function import AgentInfo, FunctionModel  # noqa: E402

from container.dependencies import (  # noqa: E402
    get_charlie_agent,
    get_dataprism_bridge,
    get_frank_agent,
    get_fraud_scoring_engine,
    get_identity_provider,
    get_livekit_voice_bridge,
    get_louis_agent,
    get_mcp_client,
    get_nexus_orchestrator,
    get_nexus_thread_repository,
    get_sarah_agent,
    get_token_budget_service,
    get_una_bridge,
)
from domain.agents.charlie_compliance.agent import CharlieAgent  # noqa: E402
from domain.agents.charlie_compliance.pydantic_agent import charlie_agent  # noqa: E402
from domain.agents.frank_fraud.agent import FrankAgent  # noqa: E402
from domain.agents.frank_fraud.pydantic_agent import frank_agent  # noqa: E402
from domain.agents.louis_underwriting.agent import LouisAgent  # noqa: E402
from domain.agents.louis_underwriting.pydantic_agent import louis_agent  # noqa: E402
from domain.agents.nexus_orchestrator.agent import NexusOrchestrator  # noqa: E402
from domain.agents.nexus_orchestrator.pydantic_agent import nexus_agent  # noqa: E402
from domain.agents.sarah_security.agent import SarahAgent  # noqa: E402
from domain.agents.sarah_security.pydantic_agent import sarah_agent  # noqa: E402
from domain.services.fraud_scorer import FraudScoringEngine  # noqa: E402
from infrastructure.auth.identity_provider import IdentityProvider  # noqa: E402
from infrastructure.bridges.peer_bridges import HttpDataPrismBridge, HttpUnaBridge  # noqa: E402
from infrastructure.fraud.fraud_state_store import InMemoryFraudStateStore  # noqa: E402
from infrastructure.governance.redis_token_budget import TokenBudgetService  # noqa: E402
from infrastructure.mcp.http_mcp_client import HttpMcpClient  # noqa: E402
from infrastructure.postgresql.repositories.nexus_thread_repo import (  # noqa: E402
    InMemoryNexusThreadRepository,
)
from infrastructure.voice.livekit_bridge import LiveKitVoiceBridge  # noqa: E402
from presentation.api.app import create_app as create_nexus_app  # noqa: E402

_COLLIDING_ROOTS = ("core", "container", "domain", "infrastructure", "presentation", "tests")


@dataclass
class MockBankSandbox:
    """In-process mock-bank FastAPI app and its seeded in-memory repositories."""

    app: FastAPI
    core: Any
    loan_port: Any
    ops: Any
    approvals: Any
    audit: Any
    bus: Any
    artifacts: Any
    mailbox: Any


def _is_colliding_module(name: str) -> bool:
    return any(name == root or name.startswith(f"{root}.") for root in _COLLIDING_ROOTS)


def build_in_process_mock_bank(mock_bank_root: Path = DEFAULT_MOCK_BANK_ROOT) -> MockBankSandbox:
    """Boot mock-bank's FastAPI app with seeded in-memory repos in an isolated module context."""
    mb_root = mock_bank_root.resolve()
    mb_src = mb_root / "src"
    if not mb_src.is_dir():
        raise FileNotFoundError(f"mock-bank source directory not found at {mb_src}")

    orig_sys_path = list(sys.path)
    saved_modules = {
        name: mod for name, mod in sys.modules.items() if _is_colliding_module(name)
    }
    injected_pytest_stub = False

    try:
        for name in list(saved_modules):
            sys.modules.pop(name, None)

        if "pytest" not in sys.modules:
            try:
                importlib.import_module("pytest")
            except ImportError:
                stub = types.ModuleType("pytest")
                stub.fixture = lambda fn: fn  # type: ignore[attr-defined]
                sys.modules["pytest"] = stub
                injected_pytest_stub = True

        excluded_roots = {NEXUS_ROOT.resolve(), NEXUS_SRC.resolve()}
        cleaned_path = [
            p for p in orig_sys_path if Path(p or ".").resolve() not in excluded_roots
        ]
        sys.path[:] = [str(mb_src), str(mb_root), *cleaned_path]

        mb_app_mod = importlib.import_module("presentation.api.app")
        mb_deps = importlib.import_module("container.dependencies")
        mb_bus_mod = importlib.import_module("core.interfaces.events.i_event_bus")
        mb_seed = importlib.import_module("tests.integration.test_mambu_and_mcp")

        core = mb_seed._InMemoryCoreBanking()
        loan_port = mb_seed._InMemoryLoanPort()
        ops = mb_seed._InMemoryOpsPorts(list(core.products.values()))
        approvals = mb_seed._InMemoryApprovalRepo()
        audit = mb_seed._InMemoryAuditRepo()
        bus = mb_bus_mod.InMemoryEventBus()
        artifacts = mb_seed._InMemoryArtifactStore()
        mailbox = mb_seed._InMemoryMailbox()

        app = mb_app_mod.create_app()
        app.dependency_overrides[mb_deps.get_core_banking_port] = lambda: core
        app.dependency_overrides[mb_deps.get_loan_port] = lambda: loan_port
        app.dependency_overrides[mb_deps.get_security_port] = lambda: ops
        app.dependency_overrides[mb_deps.get_compliance_port] = lambda: ops
        app.dependency_overrides[mb_deps.get_enterprise_tools_port] = lambda: ops
        app.dependency_overrides[mb_deps.get_approval_repo] = lambda: approvals
        app.dependency_overrides[mb_deps.get_audit_repo] = lambda: audit
        app.dependency_overrides[mb_deps.get_event_bus] = lambda: bus
        app.dependency_overrides[mb_deps.get_artifact_store] = lambda: artifacts
        app.dependency_overrides[mb_deps.get_mailbox_port] = lambda: mailbox

        return MockBankSandbox(
            app=app,
            core=core,
            loan_port=loan_port,
            ops=ops,
            approvals=approvals,
            audit=audit,
            bus=bus,
            artifacts=artifacts,
            mailbox=mailbox,
        )
    finally:
        for name in list(sys.modules):
            if _is_colliding_module(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved_modules)
        if injected_pytest_stub:
            sys.modules.pop("pytest", None)
        sys.path[:] = orig_sys_path


def build_in_process_nexus(mock_bank_app: FastAPI) -> FastAPI:
    """Wire nexus-agent's FastAPI app directly to an in-process mock-bank app via ASGITransport."""
    mcp_client = HttpMcpClient(
        base_url="http://mock-bank.test",
        transport=httpx.ASGITransport(app=mock_bank_app),
    )
    token_budget = TokenBudgetService(daily_cap_php=5000.0)
    scorer = FraudScoringEngine(state_store=InMemoryFraudStateStore(), cooldown_seconds=600)
    identity_provider = IdentityProvider(dev_auth_bypass=True)
    thread_repo = InMemoryNexusThreadRepository()

    frank = FrankAgent(mcp_client=mcp_client, token_budget=token_budget)
    louis = LouisAgent(mcp_client=mcp_client, token_budget=token_budget)
    sarah = SarahAgent(mcp_client=mcp_client, token_budget=token_budget)
    charlie = CharlieAgent(mcp_client=mcp_client, token_budget=token_budget)
    una = HttpUnaBridge(base_url=None)
    dataprism = HttpDataPrismBridge(base_url=None)
    orchestrator = NexusOrchestrator(
        frank=frank,
        louis=louis,
        sarah=sarah,
        charlie=charlie,
        una=una,
        dataprism=dataprism,
        mcp_client=mcp_client,
        token_budget=token_budget,
        thread_repo=thread_repo,
    )
    voice_bridge = LiveKitVoiceBridge(
        orchestrator=orchestrator,
        livekit_url="wss://livekit.demo.local",
        api_key="devkey_nexus",
        api_secret="super_secret_livekit_signing_key_123456",
    )

    app = create_nexus_app()
    app.dependency_overrides[get_mcp_client] = lambda: mcp_client
    app.dependency_overrides[get_token_budget_service] = lambda: token_budget
    app.dependency_overrides[get_fraud_scoring_engine] = lambda: scorer
    app.dependency_overrides[get_identity_provider] = lambda: identity_provider
    app.dependency_overrides[get_frank_agent] = lambda: frank
    app.dependency_overrides[get_louis_agent] = lambda: louis
    app.dependency_overrides[get_sarah_agent] = lambda: sarah
    app.dependency_overrides[get_charlie_agent] = lambda: charlie
    app.dependency_overrides[get_una_bridge] = lambda: una
    app.dependency_overrides[get_dataprism_bridge] = lambda: dataprism
    app.dependency_overrides[get_nexus_thread_repository] = lambda: thread_repo
    app.dependency_overrides[get_nexus_orchestrator] = lambda: orchestrator
    app.dependency_overrides[get_livekit_voice_bridge] = lambda: voice_bridge
    return app


def _first_user_prompt(messages: list[ModelMessage]) -> str:
    for msg in messages:
        for part in msg.parts:
            if isinstance(part, UserPromptPart) and isinstance(part.content, str):
                return part.content
    return ""


def _completed_tool_returns(messages: list[ModelMessage]) -> list[ToolReturnPart]:
    return [
        part
        for msg in messages
        for part in msg.parts
        if isinstance(part, ToolReturnPart)
    ]


def _make_frank_demo_model() -> FunctionModel:
    investigate_steps: list[tuple[str, dict[str, Any]]] = [
        ("get_account_baseline", {"account_number": "ACC-0001-4471"}),
        ("fetch_account_transactions", {"account_number": "ACC-0001-4471", "limit": 25}),
        (
            "flag_account",
            {
                "account_number": "ACC-0001-4471",
                "reason": "Pre-Factor CRITICAL_TRIGGER: PHP 12,500 spike + 5 failed OTPs",
            },
        ),
        (
            "create_jira_issue",
            {
                "project_key": "FRAUD",
                "summary": "AFASA Pre-Factor Anomaly: ACC-0001-4471 (••••4471)",
                "description": (
                    "Autonomous WATCHLIST flag placed after PHP 12,500 outbound spike "
                    "vs PHP 30 ADB and 5 failed OTP attempts."
                ),
            },
        ),
        (
            "post_teams_alert",
            {
                "channel_name": "fraud-ops",
                "subject": "CRITICAL_TRIGGER: ACC-0001-4471 (••••4471)",
                "body": "Placed WATCHLIST hold and queued FREEZE_ACCOUNT HITL approval.",
                "severity": "CRITICAL",
            },
        ),
        (
            "request_afasa_freeze_approval",
            {
                "account_number": "ACC-0001-4471",
                "reason": "PHP 12,500 spike + 5 failed OTPs; AFASA 30-day freeze awaits Risk Lead.",
                "amount": "12500.00",
            },
        ),
    ]
    brief_steps: list[tuple[str, dict[str, Any]]] = [
        ("get_account_baseline", {"account_number": "ACC-0001-4471"}),
        ("fetch_account_transactions", {"account_number": "ACC-0001-4471", "limit": 10}),
    ]

    def _fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del info
        prompt = _first_user_prompt(messages)
        returns = _completed_tool_returns(messages)
        is_trigger = "CRITICAL_TRIGGER" in prompt or "Pre-Factor" in prompt
        steps = investigate_steps if is_trigger else brief_steps
        if len(returns) < len(steps):
            name, args = steps[len(returns)]
            return ModelResponse(parts=[ToolCallPart(name, args)])

        if is_trigger:
            return ModelResponse(
                parts=[
                    TextPart(
                        "ACC-0001-4471 (••••4471) placed on WATCHLIST (not frozen). "
                        "Created FRAUD Jira ticket, alerted #fraud-ops, and queued PENDING "
                        "FREEZE_ACCOUNT HITL approval."
                    )
                ]
            )
        baseline = returns[0].content if returns else {}
        status = baseline.get("status", "UNKNOWN") if isinstance(baseline, dict) else "UNKNOWN"
        return ModelResponse(
            parts=[TextPart(f"Frank brief: ACC-0001-4471 current status is {status}.")]
        )

    return FunctionModel(_fn)


def _make_louis_demo_model() -> FunctionModel:
    steps: list[tuple[str, dict[str, Any]]] = [
        ("query_loan_application", {"application_code": "LN-77412"}),
        ("list_loan_documents", {"application_code": "LN-77412"}),
        ("get_document_payload", {"application_code": "LN-77412", "doc_id": "philsys_blurry.pdf"}),
        ("assess_loan_affordability", {"application_code": "LN-77412"}),
        (
            "send_masked_email",
            {
                "to_addr": "maria.santos@unobank-demo.ph",
                "subject": "Re-upload PhilSys ID for LN-77412 (09171234567)",
                "body_text": (
                    "Hello Maria Santos (PSN-1234-5678-9012, maria.santos@unobank-demo.ph), "
                    "please re-upload a clear PhilSys ID for application LN-77412."
                ),
            },
        ),
        (
            "request_loan_decision_approval",
            {
                "application_code": "LN-77412",
                "recommendation": "HOLD_FOR_DOCS",
                "reason": "DTI 0.25 and score 720 pass; philsys_blurry.pdf OCR is BLURRY.",
                "amount": "240000.00",
            },
        ),
    ]

    def _fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del info
        done = len(_completed_tool_returns(messages))
        if done < len(steps):
            name, args = steps[done]
            return ModelResponse(parts=[ToolCallPart(name, args)])
        return ModelResponse(
            parts=[
                TextPart(
                    "LN-77412 assessed: DTI 0.25, score 720, masked borrower follow-up sent, "
                    "and PENDING LOAN_DECISION HITL approval queued."
                )
            ]
        )

    return FunctionModel(_fn)


def _make_sarah_demo_model() -> FunctionModel:
    remediation_steps: list[tuple[str, dict[str, Any]]] = [
        (
            "scan_sbom_dependencies",
            {"package_name": "paygate-sdk", "reachable_only": True},
        ),
        ("check_pat_anomalies", {"anomalous_only": True}),
        (
            "open_patch_pr_record",
            {
                "service_name": "payments-api",
                "package_name": "paygate-sdk",
                "target_version": "2.4.3",
                "cve_id": "CVE-2026-9001",
            },
        ),
        (
            "request_pr_merge_approval",
            {
                "pr_ref": "payments-api:paygate-sdk@2.4.3",
                "reason": "Patch reachable CRITICAL CVE-2026-9001 in paygate-sdk@2.4.0.",
            },
        ),
    ]
    brief_steps = remediation_steps[:2]

    def _fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del info
        prompt = _first_user_prompt(messages).lower()
        is_brief = "brief" in prompt or "executive" in prompt
        steps = brief_steps if is_brief else remediation_steps
        done = len(_completed_tool_returns(messages))
        if done < len(steps):
            name, args = steps[done]
            return ModelResponse(parts=[ToolCallPart(name, args)])
        if is_brief:
            return ModelResponse(
                parts=[
                    TextPart(
                        "Sarah brief: CVE-2026-9001 on paygate-sdk@2.4.0 is reachable in "
                        "payments-api and PAT pat-ci-991 showed foreign DE access."
                    )
                ]
            )
        return ModelResponse(
            parts=[
                TextPart(
                    "Confirmed reachable CVE-2026-9001 on paygate-sdk@2.4.0 and foreign PAT "
                    "pat-ci-991. Opened SEC Jira patch PR and queued PENDING SEC_PR_MERGE HITL."
                )
            ]
        )

    return FunctionModel(_fn)


def _make_charlie_demo_model() -> FunctionModel:
    assessment_steps: list[tuple[str, dict[str, Any]]] = [
        ("list_bsp_circulars", {"status": "NEW"}),
        ("map_circular_impact", {"circular_number": "BSP-2026-88"}),
        (
            "create_jira_issue",
            {
                "project_key": "COMP",
                "summary": "BSP-2026-88 FD Rate Adjustment Impact (7.25%)",
                "description": (
                    "Map BSP-2026-88 ceiling 7.25% onto PROD-TD-PHP (current 6.50%, "
                    "deadline 2026-12-15)."
                ),
            },
        ),
        (
            "request_bsp_filing_approval",
            {
                "circular_number": "BSP-2026-88",
                "reason": "CCO HITL sign-off required prior to BSP-2026-88 regulatory filing.",
            },
        ),
    ]
    brief_steps = assessment_steps[:2]

    def _fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del info
        prompt = _first_user_prompt(messages).lower()
        is_brief = "brief" in prompt or "executive" in prompt
        steps = brief_steps if is_brief else assessment_steps
        done = len(_completed_tool_returns(messages))
        if done < len(steps):
            name, args = steps[done]
            return ModelResponse(parts=[ToolCallPart(name, args)])
        if is_brief:
            return ModelResponse(
                parts=[
                    TextPart(
                        "Charlie brief: BSP-2026-88 updates FD ceiling to 7.25%, impacting "
                        "PROD-TD-PHP with COMP tracking and BSP_FILING HITL queued."
                    )
                ]
            )
        return ModelResponse(
            parts=[
                TextPart(
                    "BSP-2026-88 impacts PROD-TD-PHP (6.50% -> 7.25%). Created COMP Jira "
                    "ticket and queued PENDING BSP_FILING HITL approval."
                )
            ]
        )

    return FunctionModel(_fn)


def _make_nexus_demo_model() -> FunctionModel:
    def _fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        del info
        prompt = _first_user_prompt(messages).lower()
        returns = _completed_tool_returns(messages)
        if "disbursement" in prompt or "security" in prompt or "voice" in prompt:
            voice_steps: list[tuple[str, dict[str, Any]]] = [
                (
                    "consult_sarah",
                    {"query": "Executive brief on paygate-sdk CVE-2026-9001 and PAT anomalies"},
                ),
                (
                    "consult_data_prism",
                    {"question": "MTD loan disbursements and fraud prevented KPIs"},
                ),
            ]
            if len(returns) < len(voice_steps):
                name, args = voice_steps[len(returns)]
                return ModelResponse(parts=[ToolCallPart(name, args)])
            return ModelResponse(
                parts=[
                    TextPart(
                        "## Executive Voice Brief\n"
                        "Sarah confirmed **CVE-2026-9001** on paygate-sdk@2.4.0 is queued for "
                        "CISO merge approval, and Data Prism reports **PHP 485M** MTD loan "
                        "disbursements with **PHP 12.4M** fraud prevented."
                    )
                ]
            )

        if not returns:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "consult_specialists_parallel",
                        {
                            "queries": {
                                "frank": "Executive brief on ACC-0001-4471 status",
                                "charlie": "Executive brief on BSP-2026-88 impact",
                            }
                        },
                    )
                ]
            )
        return ModelResponse(
            parts=[
                TextPart(
                    "Executive brief: ACC-0001-4471 is now on AFASA_HOLD_30D after Risk Lead "
                    "approval, and BSP-2026-88 (7.25% FD ceiling) impacts PROD-TD-PHP pending CCO."
                )
            ]
        )

    return FunctionModel(_fn)


@contextmanager
def demo_model_overrides() -> Iterator[None]:
    """Override all 5 pydantic-ai agents with deterministic FunctionModels for demo/E2E runs."""
    with ExitStack() as stack:
        stack.enter_context(frank_agent.override(model=_make_frank_demo_model()))
        stack.enter_context(louis_agent.override(model=_make_louis_demo_model()))
        stack.enter_context(sarah_agent.override(model=_make_sarah_demo_model()))
        stack.enter_context(charlie_agent.override(model=_make_charlie_demo_model()))
        stack.enter_context(nexus_agent.override(model=_make_nexus_demo_model()))
        yield


def _nexus_headers(role: str, user: str, auth_token: str | None) -> dict[str, str]:
    headers = {"X-Dev-Role": role, "X-Dev-User": user}
    if auth_token:
        headers["Authorization"] = f"Bearer {auth_token}"
    return headers


def _parse_sse_events(raw_sse: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    current_event = "message"
    data_lines: list[str] = []
    for line in raw_sse.splitlines():
        if not line.strip():
            if data_lines:
                payload = json.loads("\n".join(data_lines))
                events.append({"event": current_event, "data": payload})
                current_event = "message"
                data_lines = []
            continue
        if line.startswith("event:"):
            current_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data_lines.append(line.split(":", 1)[1].strip())
    if data_lines:
        events.append({"event": current_event, "data": json.loads("\n".join(data_lines))})
    return events


async def run_cross_system_demo(
    *,
    bank_client: httpx.AsyncClient,
    nexus_client: httpx.AsyncClient,
    auth_token: str | None = None,
    strict: bool = True,
) -> dict[str, Any]:
    """Execute the 5-act cross-system verification/demo flow against bank & nexus clients."""
    summary: dict[str, Any] = {}

    # 1. Frank Pre-Factor + HITL Freeze Flow
    event_id = f"evt-4471-{uuid4().hex[:6]}"
    trig_resp = await nexus_client.post(
        "/v1/triggers/fraud?dispatch_agent=true",
        json={
            "event_id": event_id,
            "account_number": "ACC-0001-4471",
            "amount": 12500.0,
            "timestamp": "2026-12-03T10:00:00Z",
            "is_outbound": True,
            "avg_bal_90d": 30.0,
            "new_device": True,
            "otp_fail_10m": 5,
        },
        headers=_nexus_headers("FRAUD_ANALYST", "frank.demo", auth_token),
    )
    trig_resp.raise_for_status()
    trig_data = trig_resp.json()
    if strict:
        assert trig_data["decision"] == "CRITICAL_TRIGGER", trig_data
        assert trig_data["agent_summary"], "Expected Frank investigation summary"
    print(f"[1/5] Frank trigger: decision={trig_data['decision']} score={trig_data['score']}")

    acct_before = (await bank_client.get("/mambu/api/v2/deposits/ACC-0001-4471")).json()
    if strict:
        assert acct_before["status"] == "WATCHLIST", acct_before
    pending_approvals = (await bank_client.get("/approvals/api/v1/?status=PENDING")).json()
    freeze_apr = next(
        (
            a
            for a in pending_approvals
            if a["action_type"] == "FREEZE_ACCOUNT" and a["target_ref"] == "ACC-0001-4471"
        ),
        None,
    )
    if freeze_apr is not None:
        decide_resp = await bank_client.post(
            f"/approvals/api/v1/{freeze_apr['approval_code']}/decide",
            json={
                "decision": "APPROVED",
                "decided_by": "risk-lead.ana",
                "decision_notes": "Confirmed ATO/spike on ••••4471",
            },
        )
        decide_resp.raise_for_status()
        freeze_rpc = await bank_client.post(
            "/mcp/accounts_risk",
            json={
                "jsonrpc": "2.0",
                "id": "demo-freeze",
                "method": "tools/call",
                "params": {
                    "name": "freeze_account",
                    "actor": "frank-worker",
                    "approval_code": freeze_apr["approval_code"],
                    "arguments": {
                        "account_number": "ACC-0001-4471",
                        "reason": "Risk Lead approved AFASA 30-day hold",
                    },
                },
            },
        )
        freeze_rpc.raise_for_status()
        freeze_res = freeze_rpc.json()["result"]
        if strict:
            assert freeze_res["isError"] is False, freeze_res
            assert freeze_res["structuredContent"]["status"] == "AFASA_HOLD_30D", freeze_res
        print(
            f"      HITL approved ({freeze_apr['approval_code']}) -> "
            f"status={freeze_res['structuredContent']['status']}"
        )
    elif strict:
        raise AssertionError("Expected PENDING FREEZE_ACCOUNT approval for ACC-0001-4471")
    summary["frank_approval_code"] = freeze_apr["approval_code"] if freeze_apr else None

    # 2. Louis Underwriting Flow
    louis_resp = await nexus_client.post(
        "/v1/agents/louis/respond",
        json={"prompt": "Review loan application LN-77412 and process docs/affordability."},
        headers=_nexus_headers("CREDIT_OFFICER", "credit.officer", auth_token),
    )
    louis_resp.raise_for_status()
    print(f"[2/5] Louis underwriting: {louis_resp.json()['output'][:90]}")

    # 3. Sarah Security Flow
    sarah_resp = await nexus_client.post(
        "/v1/agents/sarah/respond",
        json={"prompt": "Scan paygate-sdk@2.4.0 SBOM CVE, PAT anomalies, and open patch PR."},
        headers=_nexus_headers("SECOPS", "secops.lead", auth_token),
    )
    sarah_resp.raise_for_status()
    print(f"[3/5] Sarah security: {sarah_resp.json()['output'][:90]}")

    # 4. Charlie Compliance Flow
    charlie_resp = await nexus_client.post(
        "/v1/agents/charlie/respond",
        json={"prompt": "Assess BSP-2026-88 circular product impact and queue BSP_FILING HITL."},
        headers=_nexus_headers("COMPLIANCE_OFFICER", "compliance.lead", auth_token),
    )
    charlie_resp.raise_for_status()
    print(f"[4/5] Charlie compliance: {charlie_resp.json()['output'][:90]}")

    # 5. Nexus CXO SSE + Voice + Audit Chain
    sse_resp = await nexus_client.post(
        "/v1/nexus/ask",
        json={
            "prompt": "Give me an executive brief on ••••4471 fraud and BSP-2026-88.",
            "stream": True,
        },
        headers=_nexus_headers("CXO", "cxo.elena", auth_token),
    )
    sse_resp.raise_for_status()
    sse_events = _parse_sse_events(sse_resp.text)
    if strict:
        event_names = [e["event"] for e in sse_events]
        assert "routing" in event_names and "final_answer" in event_names, event_names

    voice_resp = await nexus_client.post(
        "/v1/voice/turn",
        json={"transcript": "Give me a voice brief on paygate-sdk security and MTD disbursements."},
        headers=_nexus_headers("CXO", "cxo.elena", auth_token),
    )
    voice_resp.raise_for_status()
    voice_data = voice_resp.json()

    audit_resp = await bank_client.get("/audit/api/v1/verify-chain")
    audit_resp.raise_for_status()
    audit_data = audit_resp.json()
    if strict:
        assert audit_data["valid"] is True, audit_data
    print(
        f"[5/5] Nexus SSE events={len(sse_events)}, "
        f"Voice agents={voice_data['agents_invoked']}, "
        f"Audit chain valid={audit_data['valid']} (events={audit_data['total_events']})"
    )

    summary["sse_events"] = sse_events
    summary["voice"] = voice_data
    summary["audit"] = audit_data
    return summary


async def _run_in_process(mock_bank_root: Path) -> None:
    sandbox = build_in_process_mock_bank(mock_bank_root)
    nexus_app = build_in_process_nexus(sandbox.app)
    with demo_model_overrides():
        async with (
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=sandbox.app),
                base_url="http://mock-bank.test",
            ) as bank_client,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=nexus_app),
                base_url="http://nexus-agent.test",
            ) as nexus_client,
        ):
            await run_cross_system_demo(
                bank_client=bank_client,
                nexus_client=nexus_client,
                strict=True,
            )


async def _run_http(bank_url: str, nexus_url: str, auth_token: str | None) -> None:
    async with (
        httpx.AsyncClient(base_url=bank_url.rstrip("/"), timeout=30.0) as bank_client,
        httpx.AsyncClient(base_url=nexus_url.rstrip("/"), timeout=30.0) as nexus_client,
    ):
        await run_cross_system_demo(
            bank_client=bank_client,
            nexus_client=nexus_client,
            auth_token=auth_token,
            strict=False,
        )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the UNO Nexus cross-system demo across mock-bank and nexus-agent."
    )
    parser.add_argument(
        "--mode",
        choices=("offline", "live", "in-process", "http"),
        default="offline",
        help="Execution mode: self-contained 'offline'/'in-process' or live 'live'/'http' servers.",
    )
    parser.add_argument(
        "--mock-bank-url",
        "--bank-url",
        dest="mock_bank_url",
        default="http://localhost:8000",
        help="Base URL of live mock-bank server (used in --mode live|http).",
    )
    parser.add_argument(
        "--nexus-url",
        default="http://localhost:8001",
        help="Base URL of live nexus-agent server (used in --mode live|http).",
    )
    parser.add_argument(
        "--mock-bank-root",
        default=str(DEFAULT_MOCK_BANK_ROOT),
        help="Path to mock-bank repo root (used in --mode offline|in-process).",
    )
    parser.add_argument(
        "--auth-token",
        default=os.environ.get("API_AUTH_TOKEN"),
        help="Optional Bearer token for nexus-agent in --mode live|http.",
    )
    args = parser.parse_args(argv)

    if args.mode in {"offline", "in-process"}:
        asyncio.run(_run_in_process(Path(args.mock_bank_root)))
    else:
        asyncio.run(_run_http(args.mock_bank_url, args.nexus_url, args.auth_token))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
