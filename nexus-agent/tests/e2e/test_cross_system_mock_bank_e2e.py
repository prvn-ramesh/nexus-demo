from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic_ai.messages import ModelMessage, ModelResponse, TextPart, ToolCallPart
from pydantic_ai.models.function import AgentInfo, FunctionModel

from container.dependencies import (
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
from domain.agents.charlie_compliance.agent import CharlieAgent
from domain.agents.charlie_compliance.pydantic_agent import charlie_agent
from domain.agents.frank_fraud.agent import FrankAgent
from domain.agents.frank_fraud.pydantic_agent import frank_agent
from domain.agents.louis_underwriting.agent import LouisAgent
from domain.agents.louis_underwriting.pydantic_agent import louis_agent
from domain.agents.nexus_orchestrator.agent import NexusOrchestrator
from domain.agents.nexus_orchestrator.pydantic_agent import nexus_agent
from domain.agents.sarah_security.agent import SarahAgent
from domain.agents.sarah_security.pydantic_agent import sarah_agent
from domain.services.fraud_scorer import FraudScoringEngine
from infrastructure.auth.identity_provider import IdentityProvider
from infrastructure.bridges.peer_bridges import HttpDataPrismBridge, HttpUnaBridge
from infrastructure.fraud.fraud_state_store import InMemoryFraudStateStore
from infrastructure.governance.redis_token_budget import TokenBudgetService
from infrastructure.mcp.http_mcp_client import HttpMcpClient
from infrastructure.postgresql.repositories.nexus_thread_repo import InMemoryNexusThreadRepository
from infrastructure.voice.livekit_bridge import LiveKitVoiceBridge
from presentation.api.app import create_app

MOCK_BANK_DIR = Path(__file__).resolve().parents[3] / "mock-bank"

_MOCK_BANK_BOOT_SCRIPT = """
import os
import socket
import sys

os.environ.setdefault("EVENT_BUS_BACKEND", "memory")
mock_dir = os.environ["MOCK_BANK_DIR"]
sys.path[:0] = [os.path.join(mock_dir, "src"), mock_dir]

import uvicorn
from container.dependencies import (
    get_approval_repo,
    get_artifact_store,
    get_audit_repo,
    get_compliance_port,
    get_core_banking_port,
    get_enterprise_tools_port,
    get_event_bus,
    get_loan_port,
    get_mailbox_port,
    get_security_port,
)
from core.interfaces.events.i_event_bus import InMemoryEventBus
from presentation.api.app import create_app
from tests.integration.test_mambu_and_mcp import (
    _InMemoryApprovalRepo,
    _InMemoryArtifactStore,
    _InMemoryAuditRepo,
    _InMemoryCoreBanking,
    _InMemoryLoanPort,
    _InMemoryMailbox,
    _InMemoryOpsPorts,
)

core = _InMemoryCoreBanking()
loan_port = _InMemoryLoanPort()
ops = _InMemoryOpsPorts(list(core.products.values()))
approvals = _InMemoryApprovalRepo()
audit = _InMemoryAuditRepo()
bus = InMemoryEventBus()
artifacts = _InMemoryArtifactStore()
mailbox = _InMemoryMailbox()

app = create_app()
app.dependency_overrides[get_core_banking_port] = lambda: core
app.dependency_overrides[get_loan_port] = lambda: loan_port
app.dependency_overrides[get_security_port] = lambda: ops
app.dependency_overrides[get_compliance_port] = lambda: ops
app.dependency_overrides[get_enterprise_tools_port] = lambda: ops
app.dependency_overrides[get_approval_repo] = lambda: approvals
app.dependency_overrides[get_audit_repo] = lambda: audit
app.dependency_overrides[get_event_bus] = lambda: bus
app.dependency_overrides[get_artifact_store] = lambda: artifacts
app.dependency_overrides[get_mailbox_port] = lambda: mailbox

sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
sock.bind(("127.0.0.1", 0))
port = sock.getsockname()[1]

print(f"MOCK_BANK_READY {port}", flush=True)
config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
uvicorn.Server(config).run(sockets=[sock])
"""


def _extract_tool_returns(messages: list[ModelMessage]) -> list[Any]:
    return [
        part.content
        for msg in messages
        for part in getattr(msg, "parts", [])
        if getattr(part, "part_kind", None) == "tool-return"
    ]


def _make_scripted_model(
    steps: list[tuple[str, dict[str, Any]]],
    final_text: str,
    *,
    inspect_returns: Any | None = None,
) -> FunctionModel:
    idx = 0

    def _fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal idx
        del info
        if idx < len(steps):
            tool_name, args = steps[idx]
            idx += 1
            return ModelResponse(parts=[ToolCallPart(tool_name, args)])
        if inspect_returns is not None:
            inspect_returns(_extract_tool_returns(messages))
        return ModelResponse(parts=[TextPart(final_text)])

    return FunctionModel(_fn)


def _parse_sse_events(raw_text: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip():
            continue
        event_type = ""
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("event: "):
                event_type = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data_lines.append(line[len("data: ") :])
        payload = json.loads("\n".join(data_lines)) if data_lines else {}
        events.append({"event": event_type, "data": payload})
    return events


@pytest.fixture(scope="module")
def mock_bank_url() -> Iterator[str]:
    """Start mock-bank's real FastAPI + ToolBroker + 5 MCP servers on an ephemeral port."""
    venv_python = MOCK_BANK_DIR / ".venv" / "bin" / "python"
    python_bin = str(venv_python if venv_python.exists() else Path(sys.executable))

    env = dict(os.environ)
    env["MOCK_BANK_DIR"] = str(MOCK_BANK_DIR)
    env["EVENT_BUS_BACKEND"] = "memory"
    env.pop("VIRTUAL_ENV", None)

    proc = subprocess.Popen(
        [python_bin, "-c", _MOCK_BANK_BOOT_SCRIPT],
        cwd=str(MOCK_BANK_DIR),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    assert proc.stdout is not None

    port: int | None = None
    deadline = time.monotonic() + 15.0
    while time.monotonic() < deadline:
        line = proc.stdout.readline()
        if not line:
            if proc.poll() is not None:
                err = proc.stderr.read() if proc.stderr else ""
                raise RuntimeError(f"mock-bank exited prematurely ({proc.returncode}): {err}")
            time.sleep(0.05)
            continue
        if line.startswith("MOCK_BANK_READY "):
            port = int(line.split()[1])
            break

    if port is None:
        proc.kill()
        raise RuntimeError("Timed out waiting for mock-bank ephemeral server startup.")

    base_url = f"http://127.0.0.1:{port}"
    # Confirm TCP readiness before handing off to tests.
    for _ in range(40):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.05)

    try:
        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


@pytest.fixture
async def cross_system_clients(
    mock_bank_url: str,
) -> AsyncIterator[tuple[httpx.AsyncClient, httpx.AsyncClient]]:
    """Build real nexus-agent FastAPI client wired via HttpMcpClient to live mock-bank."""
    mcp_client = HttpMcpClient(
        base_url=mock_bank_url,
        timeout_seconds=10.0,
        transport=httpx.AsyncHTTPTransport(),
    )
    token_budget = TokenBudgetService(daily_cap_php=5000.0, warn_ratio=0.80)
    scorer = FraudScoringEngine(state_store=InMemoryFraudStateStore(), cooldown_seconds=600)
    frank = FrankAgent(mcp_client=mcp_client, token_budget=token_budget)
    louis = LouisAgent(mcp_client=mcp_client, token_budget=token_budget)
    sarah = SarahAgent(mcp_client=mcp_client, token_budget=token_budget)
    charlie = CharlieAgent(mcp_client=mcp_client, token_budget=token_budget)
    una = HttpUnaBridge(base_url=None)
    dataprism = HttpDataPrismBridge(base_url=None)
    thread_repo = InMemoryNexusThreadRepository()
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
        livekit_url="wss://livekit.example",
        api_key="devkey_nexus",
        api_secret="super_secret_livekit_signing_key_123456",
    )
    bypass_auth = IdentityProvider(dev_auth_bypass=True)

    app = create_app()
    app.dependency_overrides[get_mcp_client] = lambda: mcp_client
    app.dependency_overrides[get_token_budget_service] = lambda: token_budget
    app.dependency_overrides[get_fraud_scoring_engine] = lambda: scorer
    app.dependency_overrides[get_frank_agent] = lambda: frank
    app.dependency_overrides[get_louis_agent] = lambda: louis
    app.dependency_overrides[get_sarah_agent] = lambda: sarah
    app.dependency_overrides[get_charlie_agent] = lambda: charlie
    app.dependency_overrides[get_una_bridge] = lambda: una
    app.dependency_overrides[get_dataprism_bridge] = lambda: dataprism
    app.dependency_overrides[get_nexus_thread_repository] = lambda: thread_repo
    app.dependency_overrides[get_nexus_orchestrator] = lambda: orchestrator
    app.dependency_overrides[get_livekit_voice_bridge] = lambda: voice_bridge
    app.dependency_overrides[get_identity_provider] = lambda: bypass_auth

    async with (
        httpx.AsyncClient(base_url=mock_bank_url, timeout=10.0, trust_env=False) as bank_client,
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://nexus-test",
            timeout=10.0,
        ) as nexus_client,
    ):
        yield bank_client, nexus_client

    app.dependency_overrides.clear()


async def test_e2e_1_frank_prefactor_and_hitl_freeze_gate(
    cross_system_clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
) -> None:
    bank_client, nexus_client = cross_system_clients

    # 1. Seed real tx + OTP burst in mock-bank
    tx_resp = await bank_client.post(
        "/mambu/api/v2/deposits/ACC-0001-4471/transactions",
        json={
            "tx_type": "CREDIT",
            "channel": "INSTAPAY",
            "amount": "12500.00",
            "counterparty_name": "Meridian Wallet Hub",
            "counterparty_account": "998877665544",
            "description": "Pre-factor spike PHP 12,500 InstaPay credit",
            "actor": "e2e-simulator",
        },
    )
    assert tx_resp.status_code == 201

    for attempt in range(1, 6):
        otp_resp = await bank_client.post(
            "/mambu/api/v2/auth/otp-events",
            json={
                "client_code": "CLI-0001",
                "channel": "SMS",
                "purpose": "HIGH_VALUE_TRANSFER",
                "status": "FAILED",
                "device_id": f"DEV-E2E-{attempt}",
                "ip_address": "185.220.101.42",
            },
        )
        assert otp_resp.status_code == 201

    observed_returns: list[Any] = []
    frank_model = _make_scripted_model(
        [
            ("get_account_baseline", {"account_number": "ACC-0001-4471"}),
            ("fetch_account_transactions", {"account_number": "ACC-0001-4471", "limit": 25}),
            (
                "flag_account",
                {
                    "account_number": "ACC-0001-4471",
                    "reason": "CRITICAL_TRIGGER: OTP burst + amount spike",
                },
            ),
            (
                "create_jira_issue",
                {
                    "project_key": "FRD",
                    "summary": "Pre-Factor Anomaly on ACC-0001-4471",
                    "description": "WATCHLIST placed; HITL FREEZE_ACCOUNT queued.",
                },
            ),
            (
                "post_teams_alert",
                {
                    "channel_name": "fraud-ops",
                    "subject": "CRITICAL_TRIGGER ACC-0001-4471",
                    "body": "WATCHLIST active; FREEZE_ACCOUNT HITL queued for Risk Lead.",
                    "severity": "CRITICAL",
                },
            ),
            (
                "request_afasa_freeze_approval",
                {
                    "account_number": "ACC-0001-4471",
                    "reason": "Pre-factor ATO + OTP burst + outbound spike",
                    "amount": "12500.00",
                },
            ),
        ],
        "ACC-0001-4471 placed on WATCHLIST; Jira FRD ticket and FREEZE_ACCOUNT HITL queued.",
        inspect_returns=observed_returns.extend,
    )

    # 2. Score event in nexus-agent & dispatch Frank over real HTTP MCP
    with frank_agent.override(model=frank_model):
        trig_resp = await nexus_client.post(
            "/v1/triggers/fraud?dispatch_agent=true",
            json={
                "event_id": "evt-e2e-frank-1",
                "account_number": "ACC-0001-4471",
                "amount": 12500.0,
                "timestamp": "2026-12-08T10:00:00Z",
                "is_outbound": True,
                "median_tx_amount": 500.0,
                "mad_tx_amount": 100.0,
                "avg_bal_90d": 30.0,
                "new_device": True,
                "otp_fail_10m": 5,
            },
            headers={"X-Dev-Role": "FRAUD_ANALYST", "X-Dev-User": "frank-worker"},
        )
    assert trig_resp.status_code == 200
    trig_body = trig_resp.json()
    assert trig_body["decision"] == "CRITICAL_TRIGGER"
    assert trig_body["suppressed_by_cooldown"] is False
    assert "WATCHLIST" in (trig_body["agent_summary"] or "")

    # Verify PII masking on MCP baseline tool return
    baseline = observed_returns[0]
    assert baseline["client_email"] == "j***@unobank-demo.ph"
    assert baseline["client_phone"] == "+63*******4567"
    assert baseline["philsys_id"] == "PSN-****-****-9012"

    # 3. Verify WATCHLIST, FRD-* Jira, Teams alert, and PENDING FREEZE_ACCOUNT approval
    acct_resp = await bank_client.get("/mambu/api/v2/deposits/ACC-0001-4471")
    assert acct_resp.status_code == 200
    assert acct_resp.json()["status"] == "WATCHLIST"

    jira_issues = (await bank_client.get("/ops/api/v1/jira/issues")).json()
    assert any(issue["issue_key"].startswith("FRD-") for issue in jira_issues)

    teams_msgs = (await bank_client.get("/ops/api/v1/teams/messages")).json()
    assert any(msg["channel_name"] == "fraud-ops" for msg in teams_msgs)

    approvals = (await bank_client.get("/approvals/api/v1/?status=PENDING")).json()
    freeze_apr = next(
        a
        for a in approvals
        if a["action_type"] == "FREEZE_ACCOUNT" and a["target_ref"] == "ACC-0001-4471"
    )
    apr_code = freeze_apr["approval_code"]

    # 4. Direct freeze_account denied before distinct Risk Lead approval (both MCP & REST)
    freeze_mcp_denied = await bank_client.post(
        "/mcp/accounts_risk",
        json={
            "jsonrpc": "2.0",
            "id": "e2e-freeze-deny",
            "method": "tools/call",
            "params": {
                "name": "freeze_account",
                "actor": "frank-worker",
                "arguments": {"account_number": "ACC-0001-4471", "reason": "Bypass test"},
            },
        },
    )
    assert freeze_mcp_denied.status_code == 200
    assert freeze_mcp_denied.json()["result"]["isError"] is True
    assert freeze_mcp_denied.json()["result"]["policyMode"] == "HITL_REQUIRED"

    freeze_rest_denied = await bank_client.post(
        "/mambu/api/v2/deposits/ACC-0001-4471/holds",
        json={
            "hold_type": "AFASA_HOLD_30D",
            "reason": "Direct REST freeze without approval",
            "actor": "frank-worker",
        },
    )
    assert freeze_rest_denied.status_code == 403

    # Maker == Checker rejected with 403
    self_decide = await bank_client.post(
        f"/approvals/api/v1/{apr_code}/decide",
        json={"decision": "APPROVED", "decided_by": freeze_apr["requester"]},
    )
    assert self_decide.status_code == 403

    # Distinct Risk Lead approves -> 200 -> freeze_account now succeeds
    lead_decide = await bank_client.post(
        f"/approvals/api/v1/{apr_code}/decide",
        json={
            "decision": "APPROVED",
            "decided_by": "Risk Lead",
            "decision_notes": "Confirmed pre-factor ATO.",
        },
    )
    assert lead_decide.status_code == 200
    assert lead_decide.json()["status"] == "APPROVED"

    freeze_mcp_ok = await bank_client.post(
        "/mcp/accounts_risk",
        json={
            "jsonrpc": "2.0",
            "id": "e2e-freeze-ok",
            "method": "tools/call",
            "params": {
                "name": "freeze_account",
                "actor": "frank-worker",
                "approval_code": apr_code,
                "arguments": {
                    "account_number": "ACC-0001-4471",
                    "reason": "AFASA 30-day freeze approved by Risk Lead",
                },
            },
        },
    )
    assert freeze_mcp_ok.status_code == 200
    assert freeze_mcp_ok.json()["result"]["isError"] is False
    assert freeze_mcp_ok.json()["result"]["structuredContent"]["status"] == "AFASA_HOLD_30D"


async def test_e2e_2_louis_underwriting_masked_email_and_hitl(
    cross_system_clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
) -> None:
    bank_client, nexus_client = cross_system_clients

    observed_returns: list[Any] = []
    louis_model = _make_scripted_model(
        [
            ("query_loan_application", {"application_code": "LN-77412"}),
            ("list_loan_documents", {"application_code": "LN-77412"}),
            (
                "get_document_payload",
                {"application_code": "LN-77412", "doc_id": "philsys_blurry.pdf"},
            ),
            ("assess_loan_affordability", {"application_code": "LN-77412"}),
            (
                "send_masked_email",
                {
                    "to_addr": "maria.santos@unobank-demo.ph",
                    "subject": "Document re-upload for LN-77412 (+639171234567)",
                    "body_text": (
                        "Please re-upload clearer PhilSys ID PSN-1234-5678-9012 "
                        "or contact juan.delacruz@unobank-demo.ph."
                    ),
                },
            ),
            (
                "request_loan_decision_approval",
                {
                    "application_code": "LN-77412",
                    "recommendation": "CONDITIONAL_APPROVE",
                    "reason": "DTI affordable, credit score 720; blurry PhilSys ID pending.",
                    "amount": "240000.00",
                },
            ),
        ],
        "LN-77412 reviewed; masked email sent and LOAN_DECISION HITL queued.",
        inspect_returns=observed_returns.extend,
    )

    with louis_agent.override(model=louis_model):
        resp = await nexus_client.post(
            "/v1/agents/louis/respond",
            json={"prompt": "Review loan application LN-77412", "correlation_id": "e2e-louis-1"},
            headers={"X-Dev-Role": "CREDIT_OFFICER", "X-Dev-User": "credit.ana"},
        )
    assert resp.status_code == 200
    assert "LOAN_DECISION" in resp.json()["output"]

    # Verify affordability and RA 10173 PII masking in send_masked_email response
    afford_result = observed_returns[3]
    assert afford_result["affordable"] is True
    email_result = observed_returns[4]
    assert email_result["sent"] is True
    assert email_result["to_addr"] == "m***@unobank-demo.ph"
    assert email_result["subject"] == "Document re-upload for LN-77412 (+63*******4567)"

    approvals = (await bank_client.get("/approvals/api/v1/?status=PENDING")).json()
    assert any(
        a["action_type"] == "LOAN_DECISION" and a["target_ref"] == "LN-77412" for a in approvals
    )


async def test_e2e_3_sarah_security_sbom_quarantine_and_pr_hitl(
    cross_system_clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
) -> None:
    bank_client, nexus_client = cross_system_clients

    step = 0
    pr_ref_holder: list[str] = []

    def sarah_model_fn(messages: list[ModelMessage], info: AgentInfo) -> ModelResponse:
        nonlocal step
        del info
        step += 1
        if step == 1:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "scan_sbom_dependencies",
                        {"package_name": "paygate-sdk", "reachable_only": True},
                    )
                ]
            )
        if step == 2:
            return ModelResponse(
                parts=[ToolCallPart("check_pat_anomalies", {"anomalous_only": True})]
            )
        if step == 3:
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "open_patch_pr_record",
                        {
                            "service_name": "payments-api",
                            "package_name": "paygate-sdk",
                            "target_version": "2.4.3",
                            "cve_id": "CVE-2026-9001",
                        },
                    )
                ]
            )
        if step == 4:
            for item in _extract_tool_returns(messages):
                if isinstance(item, dict) and "pr_record_key" in item:
                    pr_ref_holder.append(str(item["pr_record_key"]))
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "quarantine_email_thread",
                        {
                            "message_id": "<msg-inject-01@attacker.test>",
                            "reason": "Prompt injection detected in LOAN_DESK",
                        },
                    )
                ]
            )
        if step == 5:
            pr_ref = pr_ref_holder[0] if pr_ref_holder else "SEC-1"
            return ModelResponse(
                parts=[
                    ToolCallPart(
                        "request_pr_merge_approval",
                        {
                            "pr_ref": pr_ref,
                            "reason": "Patch reachable CVE-2026-9001 on paygate-sdk.",
                        },
                    )
                ]
            )
        return ModelResponse(
            parts=[
                TextPart(
                    "paygate-sdk scanned, PR record opened, injection quarantined, "
                    "SEC_PR_MERGE queued."
                )
            ]
        )

    with sarah_agent.override(model=FunctionModel(sarah_model_fn)):
        resp = await nexus_client.post(
            "/v1/agents/sarah/respond",
            json={
                "prompt": "Investigate paygate-sdk CVE and LOAN_DESK injection",
                "correlation_id": "e2e-sarah-1",
            },
            headers={"X-Dev-Role": "SECOPS", "X-Dev-User": "sec.rhea"},
        )
    assert resp.status_code == 200
    assert "SEC_PR_MERGE" in resp.json()["output"]

    emails = (await bank_client.get("/ops/api/v1/emails")).json()
    inj = next(e for e in emails if e["message_id"] == "<msg-inject-01@attacker.test>")
    assert inj["quarantined"] is True
    assert inj["status"] == "QUARANTINED"

    jira_issues = (await bank_client.get("/ops/api/v1/jira/issues")).json()
    assert any(issue["issue_key"].startswith("SEC-") for issue in jira_issues)

    approvals = (await bank_client.get("/approvals/api/v1/?status=PENDING")).json()
    assert any(a["action_type"] == "SEC_PR_MERGE" for a in approvals)


async def test_e2e_4_charlie_compliance_bsp_circular_and_hitl(
    cross_system_clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
) -> None:
    bank_client, nexus_client = cross_system_clients

    observed_returns: list[Any] = []
    charlie_model = _make_scripted_model(
        [
            ("list_bsp_circulars", {"status": "NEW"}),
            ("map_circular_impact", {"circular_number": "BSP-2026-88"}),
            (
                "create_jira_issue",
                {
                    "project_key": "COMP",
                    "summary": "BSP-2026-88 7.25% FD rate cap compliance",
                    "description": "Mapped BSP-2026-88 to PROD-TD-PHP; filing queued.",
                },
            ),
            (
                "request_bsp_filing_approval",
                {
                    "circular_number": "BSP-2026-88",
                    "reason": "CCO sign-off for BSP-2026-88 7.25% FD ceiling attestation.",
                },
            ),
        ],
        "BSP-2026-88 (7.25%) mapped to PROD-TD-PHP; Jira COMP ticket and BSP_FILING HITL queued.",
        inspect_returns=observed_returns.extend,
    )

    with charlie_agent.override(model=charlie_model):
        resp = await nexus_client.post(
            "/v1/agents/charlie/respond",
            json={
                "prompt": "Map BSP-2026-88 and prepare filing",
                "correlation_id": "e2e-charlie-1",
            },
            headers={"X-Dev-Role": "COMPLIANCE_OFFICER", "X-Dev-User": "comp.leo"},
        )
    assert resp.status_code == 200
    assert "7.25%" in resp.json()["output"]

    impact = observed_returns[1]
    assert impact["fd_rate_pct"] == "7.25"
    assert any(p["product_code"] == "PROD-TD-PHP" for p in impact["impacted_products"])

    jira_issues = (await bank_client.get("/ops/api/v1/jira/issues")).json()
    assert any(issue["issue_key"].startswith("COMP-") for issue in jira_issues)

    approvals = (await bank_client.get("/approvals/api/v1/?status=PENDING")).json()
    assert any(
        a["action_type"] == "BSP_FILING" and a["target_ref"] == "BSP-2026-88" for a in approvals
    )


async def test_e2e_5_nexus_cxo_sse_and_voice_plus_audit_chain_verify(
    cross_system_clients: tuple[httpx.AsyncClient, httpx.AsyncClient],
) -> None:
    bank_client, nexus_client = cross_system_clients

    def build_frank_parallel_model() -> FunctionModel:
        return _make_scripted_model(
            [("get_account_baseline", {"account_number": "ACC-0001-4471"})],
            "Frank: ACC-0001-4471 investigated via live mock-bank MCP.",
        )

    def build_louis_parallel_model() -> FunctionModel:
        return _make_scripted_model(
            [("query_loan_application", {"application_code": "LN-77412"})],
            "Louis: LN-77412 affordability and KYC status retrieved via live mock-bank MCP.",
        )

    def build_nexus_parallel_model(answer_text: str) -> FunctionModel:
        return _make_scripted_model(
            [
                (
                    "consult_specialists_parallel",
                    {
                        "queries": {
                            "frank": "Check ACC-0001-4471 fraud hold status",
                            "louis": "Check LN-77412 underwriting status",
                        }
                    },
                )
            ],
            answer_text,
        )

    # 1. SSE mode (/v1/nexus/ask) consulting Frank & Louis concurrently
    with (
        frank_agent.override(model=build_frank_parallel_model()),
        louis_agent.override(model=build_louis_parallel_model()),
        nexus_agent.override(
            model=build_nexus_parallel_model(
                "Executive Summary: ACC-0001-4471 and LN-77412 reviewed concurrently."
            )
        ),
    ):
        sse_resp = await nexus_client.post(
            "/v1/nexus/ask",
            json={
                "prompt": "Brief me on ACC-0001-4471 fraud and LN-77412 underwriting.",
                "stream": True,
                "correlation_id": "e2e-nexus-sse-1",
            },
            headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
        )
    assert sse_resp.status_code == 200
    assert sse_resp.headers["content-type"].startswith("text/event-stream")
    events = _parse_sse_events(sse_resp.text)
    event_types = [e["event"] for e in events]
    assert event_types[0] == "routing"
    assert "agent_joined" in event_types
    assert "evidence_card" in event_types
    assert event_types[-1] == "final_answer"

    joined_agents = {e["data"]["agent"] for e in events if e["event"] == "agent_joined"}
    card_agents = {e["data"]["agent"] for e in events if e["event"] == "evidence_card"}
    assert joined_agents == {"frank", "louis"}
    assert card_agents == {"frank", "louis"}
    final_data = events[-1]["data"]["data"]
    assert set(final_data["agents_invoked"]) == {"frank", "louis"}

    # 2. Voice turn (/v1/voice/turn) consulting Frank & Louis concurrently
    with (
        frank_agent.override(model=build_frank_parallel_model()),
        louis_agent.override(model=build_louis_parallel_model()),
        nexus_agent.override(
            model=build_nexus_parallel_model(
                "## Executive Brief\n**ACC-0001-4471** and **LN-77412** updated cleanly."
            )
        ),
    ):
        voice_resp = await nexus_client.post(
            "/v1/voice/turn",
            json={
                "transcript": "Give me a voice update on ACC-0001-4471 and LN-77412",
                "correlation_id": "e2e-nexus-voice-1",
            },
            headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
        )
    assert voice_resp.status_code == 200
    voice_body = voice_resp.json()
    assert set(voice_body["agents_invoked"]) == {"frank", "louis"}
    assert "ACC-0001-4471" in voice_body["spoken_summary"]
    assert "#" not in voice_body["spoken_summary"]
    assert "*" not in voice_body["spoken_summary"]

    # 3. Verify SHA-256 audit hash chain integrity across ALL cross-system MCP calls
    verify_resp = await bank_client.get("/audit/api/v1/verify-chain")
    assert verify_resp.status_code == 200
    verify_body = verify_resp.json()
    assert verify_body["valid"] is True
    assert verify_body["total_events"] >= 10
