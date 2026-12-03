from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx

REPO_ROOT = Path(__file__).resolve().parents[2]
DEMO_SCRIPT = REPO_ROOT / "scripts" / "run_demo_flow.py"


def _load_demo_module() -> Any:
    spec = importlib.util.spec_from_file_location("run_demo_flow", DEMO_SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["run_demo_flow"] = module
    spec.loader.exec_module(module)
    return module


async def test_cross_system_end_to_end_flows_with_mock_bank() -> None:
    demo = _load_demo_module()
    sandbox = demo.build_in_process_mock_bank()
    nexus_app = demo.build_in_process_nexus(sandbox.app)

    bank_transport = httpx.ASGITransport(app=sandbox.app)
    nexus_transport = httpx.ASGITransport(app=nexus_app)

    with demo.demo_model_overrides():
        async with (
            httpx.AsyncClient(transport=bank_transport, base_url="http://mock-bank.test") as bank,
            httpx.AsyncClient(
                transport=nexus_transport, base_url="http://nexus-agent.test"
            ) as nexus,
        ):
            # a) Frank Pre-Factor + HITL Freeze Flow (••••4471, PHP 12,500 spike + 5 failed OTPs)
            trig_resp = await nexus.post(
                "/v1/triggers/fraud?dispatch_agent=true",
                json={
                    "event_id": "evt-e2e-4471",
                    "account_number": "ACC-0001-4471",
                    "amount": 12500.0,
                    "timestamp": "2026-12-03T10:00:00Z",
                    "is_outbound": True,
                    "avg_bal_90d": 30.0,
                    "new_device": True,
                    "otp_fail_10m": 5,
                },
                headers={"X-Dev-Role": "FRAUD_ANALYST", "X-Dev-User": "analyst.e2e"},
            )
            assert trig_resp.status_code == 200
            trig_body = trig_resp.json()
            assert trig_body["decision"] == "CRITICAL_TRIGGER"
            assert trig_body["score"] >= 75.0
            assert "AMOUNT_SPIKE" in trig_body["reason_codes"]
            assert "ATO_IMSI_PHISHING" in trig_body["reason_codes"]
            assert trig_body["suppressed_by_cooldown"] is False
            assert trig_body["agent_summary"]

            # Account must be WATCHLIST (NOT frozen autonomously)
            acct = (await bank.get("/mambu/api/v2/deposits/ACC-0001-4471")).json()
            assert acct["account_last4"] == "4471"
            assert acct["status"] == "WATCHLIST"

            # Jira + Teams records exist in mock-bank
            fraud_jira = (await bank.get("/ops/api/v1/jira/issues?project_key=FRAUD")).json()
            assert any(issue["issue_key"].startswith("FRAUD-") for issue in fraud_jira)

            teams_msgs = (
                await bank.get("/ops/api/v1/teams/messages?channel_name=fraud-ops")
            ).json()
            assert any(msg["channel_name"] == "fraud-ops" for msg in teams_msgs)

            # FREEZE_ACCOUNT approval is PENDING; freeze without approval is blocked
            approvals = (await bank.get("/approvals/api/v1/?status=PENDING")).json()
            freeze_apr = next(
                a
                for a in approvals
                if a["action_type"] == "FREEZE_ACCOUNT" and a["target_ref"] == "ACC-0001-4471"
            )
            assert freeze_apr["status"] == "PENDING"

            denied_freeze = await bank.post(
                "/mcp/accounts_risk",
                json={
                    "jsonrpc": "2.0",
                    "id": "freeze-denied",
                    "method": "tools/call",
                    "params": {
                        "name": "freeze_account",
                        "actor": "frank-worker",
                        "arguments": {
                            "account_number": "ACC-0001-4471",
                            "reason": "Unapproved freeze attempt",
                        },
                    },
                },
            )
            assert denied_freeze.status_code == 200
            assert denied_freeze.json()["result"]["isError"] is True
            assert denied_freeze.json()["result"]["policyMode"] == "HITL_REQUIRED"

            # Risk Lead approves via mock-bank -> MCP freeze_account succeeds (AFASA_HOLD_30D)
            approve_resp = await bank.post(
                f"/approvals/api/v1/{freeze_apr['approval_code']}/decide",
                json={
                    "decision": "APPROVED",
                    "decided_by": "risk-lead.ana",
                    "decision_notes": "Confirmed ATO on ••••4471",
                },
            )
            assert approve_resp.status_code == 200
            assert approve_resp.json()["status"] == "APPROVED"

            freeze_ok = await bank.post(
                "/mcp/accounts_risk",
                json={
                    "jsonrpc": "2.0",
                    "id": "freeze-ok",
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
            assert freeze_ok.status_code == 200
            assert freeze_ok.json()["result"]["isError"] is False
            assert freeze_ok.json()["result"]["structuredContent"]["status"] == "AFASA_HOLD_30D"

            acct_frozen = (await bank.get("/mambu/api/v2/deposits/ACC-0001-4471")).json()
            assert acct_frozen["status"] == "AFASA_HOLD_30D"

            # b) Louis Underwriting Flow (LN-77412)
            louis_resp = await nexus.post(
                "/v1/agents/louis/respond",
                json={"prompt": "Review loan application LN-77412"},
                headers={"X-Dev-Role": "CREDIT_OFFICER", "X-Dev-User": "louis.op"},
            )
            assert louis_resp.status_code == 200
            assert "LN-77412" in louis_resp.json()["output"]

            assert len(sandbox.mailbox.sent) >= 1
            sent_mail = sandbox.mailbox.sent[0]
            assert "09*******4567" in sent_mail["subject"]
            assert "PSN-****-****-9012" in sent_mail["body_text"]
            assert "m***@unobank-demo.ph" in sent_mail["body_text"]

            all_pending = (await bank.get("/approvals/api/v1/?status=PENDING")).json()
            loan_apr = next(
                a
                for a in all_pending
                if a["action_type"] == "LOAN_DECISION" and a["target_ref"] == "LN-77412"
            )
            assert loan_apr["status"] == "PENDING"

            # c) Sarah Security Flow (paygate-sdk@2.4.0 CVE + PAT anomaly + SEC_PR_MERGE HITL)
            sarah_resp = await nexus.post(
                "/v1/agents/sarah/respond",
                json={"prompt": "Investigate paygate-sdk@2.4.0 CVE and PAT anomalies"},
                headers={"X-Dev-Role": "SECOPS", "X-Dev-User": "sarah.op"},
            )
            assert sarah_resp.status_code == 200
            assert "CVE-2026-9001" in sarah_resp.json()["output"]

            sec_jira = (await bank.get("/ops/api/v1/jira/issues?project_key=SEC")).json()
            assert any(issue["issue_key"].startswith("SEC-") for issue in sec_jira)

            all_pending = (await bank.get("/approvals/api/v1/?status=PENDING")).json()
            sec_apr = next(a for a in all_pending if a["action_type"] == "SEC_PR_MERGE")
            assert sec_apr["status"] == "PENDING"

            # d) Charlie Compliance Flow (BSP-2026-88 + COMP-* Jira + BSP_FILING HITL)
            charlie_resp = await nexus.post(
                "/v1/agents/charlie/respond",
                json={"prompt": "Evaluate BSP-2026-88 impact and queue BSP_FILING"},
                headers={"X-Dev-Role": "COMPLIANCE_OFFICER", "X-Dev-User": "charlie.op"},
            )
            assert charlie_resp.status_code == 200
            assert "BSP-2026-88" in charlie_resp.json()["output"]

            comp_jira = (await bank.get("/ops/api/v1/jira/issues?project_key=COMP")).json()
            assert any(issue["issue_key"].startswith("COMP-") for issue in comp_jira)

            all_pending = (await bank.get("/approvals/api/v1/?status=PENDING")).json()
            bsp_apr = next(
                a
                for a in all_pending
                if a["action_type"] == "BSP_FILING" and a["target_ref"] == "BSP-2026-88"
            )
            assert bsp_apr["status"] == "PENDING"

            # e) Nexus CXO SSE + Voice Flow + Audit Chain Verification
            sse_resp = await nexus.post(
                "/v1/nexus/ask",
                json={
                    "prompt": "Executive brief on ••••4471 fraud and BSP-2026-88 compliance.",
                    "stream": True,
                    "correlation_id": "e2e-sse-1",
                },
                headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
            )
            assert sse_resp.status_code == 200
            assert sse_resp.headers["content-type"].startswith("text/event-stream")
            sse_events = demo._parse_sse_events(sse_resp.text)
            sse_types = [ev["event"] for ev in sse_events]
            assert "routing" in sse_types
            assert "agent_joined" in sse_types
            assert "evidence_card" in sse_types
            assert "final_answer" in sse_types
            final_ev = next(ev for ev in sse_events if ev["event"] == "final_answer")
            assert set(final_ev["data"]["data"]["agents_invoked"]) == {"frank", "charlie"}
            assert "AFASA_HOLD_30D" in final_ev["data"]["data"]["answer"]

            voice_resp = await nexus.post(
                "/v1/voice/turn",
                json={
                    "transcript": "Brief me on paygate-sdk security and MTD disbursements.",
                    "correlation_id": "e2e-voice-1",
                },
                headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
            )
            assert voice_resp.status_code == 200
            voice_body = voice_resp.json()
            assert voice_body["agents_invoked"] == ["sarah", "dataprism"]
            assert "#" not in voice_body["spoken_summary"]
            assert "*" not in voice_body["spoken_summary"]
            assert "PHP 485M" in voice_body["spoken_summary"]

            thread_resp = await nexus.get(
                f"/v1/nexus/threads/{voice_body['thread_id']}",
                headers={"X-Dev-Role": "CXO", "X-Dev-User": "cxo.elena"},
            )
            assert thread_resp.status_code == 200
            assert thread_resp.json()["metadata_json"]["channel"] == "voice"

            # Verify mock-bank SHA-256 audit hash chain integrity across all cross-system calls
            verify_resp = await bank.get("/audit/api/v1/verify-chain")
            assert verify_resp.status_code == 200
            verify_body = verify_resp.json()
            assert verify_body["valid"] is True
            assert verify_body["total_events"] >= 20

            audit_events = (await bank.get("/audit/api/v1/events?limit=200")).json()
            recorded_types = {ev["event_type"] for ev in audit_events}
            assert {
                "MCP_READ_ACCOUNT_BASELINE",
                "MCP_WATCHLIST",
                "MCP_FREEZE_ACCOUNT",
                "MCP_QUERY_LOAN_APPLICATION",
                "MCP_SCAN_SBOM_DEPENDENCIES",
                "MCP_LIST_BSP_CIRCULARS",
                "MCP_CREATE_APPROVAL_REQUEST",
                "APPROVAL_DECISION",
            }.issubset(recorded_types)


def test_run_demo_flow_cli_in_process_exits_zero() -> None:
    proc = subprocess.run(
        [sys.executable, str(DEMO_SCRIPT), "--mode", "in-process"],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"stdout:\n{proc.stdout}\nstderr:\n{proc.stderr}"
    assert "[1/5] Frank trigger:" in proc.stdout
    assert "AFASA_HOLD_30D" in proc.stdout
    assert "Audit chain valid=True" in proc.stdout
