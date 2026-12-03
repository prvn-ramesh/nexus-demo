import base64
import json
import subprocess
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from container.dependencies import get_fraud_scoring_engine, get_identity_provider
from core.interfaces.auth.i_identity_provider import AuthenticationError
from domain.services.fraud_scorer import FraudScoringEngine
from infrastructure.auth.identity_provider import IdentityProvider
from infrastructure.fraud.fraud_state_store import InMemoryFraudStateStore
from infrastructure.governance.redis_token_budget import TokenBudgetService
from infrastructure.mcp.http_mcp_client import HttpMcpClient, McpClientError
from presentation.api.app import create_app


def _make_jwt(claims: dict[str, object]) -> str:
    header = base64.urlsafe_b64encode(json.dumps({"alg": "RS256"}).encode()).rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"{header}.{payload}.sig"


def test_health_endpoints() -> None:
    app = create_app()
    client = TestClient(app)

    for path in ("/health", "/v1/health"):
        resp = client.get(path)
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["service"] == "nexus-agent"
        assert body["llm_provider"] == "bedrock"


def test_triggers_fraud_fail_closed_and_scoring_paths() -> None:
    app = create_app()
    scorer = FraudScoringEngine(state_store=InMemoryFraudStateStore(), cooldown_seconds=600)
    strict_auth = IdentityProvider(dev_auth_bypass=False, api_auth_token="secret-nexus-token")

    app.dependency_overrides[get_fraud_scoring_engine] = lambda: scorer
    app.dependency_overrides[get_identity_provider] = lambda: strict_auth

    client = TestClient(app)

    raw_payload = {
        "event_id": "evt-raw-1",
        "account_number": "ACC-INT-1",
        "amount": 50000.0,
        "timestamp": datetime(2026, 12, 8, 10, 0, tzinfo=UTC).isoformat(),
        "new_device": True,
        "otp_fail_10m": 4,
        "is_outbound": True,
    }

    # Unauthenticated request must fail closed (401), even with X-Dev-Role header
    unauth = client.post("/v1/triggers/fraud", json=raw_payload, headers={"X-Dev-Role": "ADMIN"})
    assert unauth.status_code == 401

    # Valid bearer scores raw FraudEventInput
    resp = client.post(
        "/v1/triggers/fraud",
        json=raw_payload,
        headers={"Authorization": "Bearer secret-nexus-token"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["decision"] == "CRITICAL_TRIGGER"
    assert "ATO_IMSI_PHISHING" in body["reason_codes"]
    assert body["suppressed_by_cooldown"] is False
    assert body["source"] == "algorithmic_engine"

    # Bank-side pre-scored AnomalyTriggerEvent pass-through
    edge_payload = {
        "event_id": "evt-edge-1",
        "account_number": "ACC-INT-2",
        "score": 82.5,
        "decision": "CRITICAL_TRIGGER",
        "reason_codes": ["MULE_VELOCITY"],
        "detector_scores": {"MULE_VELOCITY": 82.5},
        "source": "edge_trigger",
    }
    edge_resp_1 = client.post(
        "/v1/triggers/fraud",
        json=edge_payload,
        headers={"Authorization": "Bearer secret-nexus-token"},
    )
    assert edge_resp_1.status_code == 200
    assert edge_resp_1.json()["source"] == "edge_trigger"
    assert edge_resp_1.json()["suppressed_by_cooldown"] is False

    # Repeat triggers 10-min cooldown suppression
    edge_resp_2 = client.post(
        "/v1/triggers/fraud",
        json={**edge_payload, "event_id": "evt-edge-2"},
        headers={"Authorization": "Bearer secret-nexus-token"},
    )
    assert edge_resp_2.status_code == 200
    assert edge_resp_2.json()["suppressed_by_cooldown"] is True


async def test_http_mcp_client_with_mock_transport() -> None:
    seen_requests: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_requests.append({"path": request.url.path, "body": body})
        if body["method"] == "tools/list":
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "tools": [{"name": "get_account_baseline", "description": "Baseline"}]
                    },
                },
            )
        if body["method"] == "tools/call":
            if body["params"]["name"] == "missing_tool":
                return httpx.Response(
                    200,
                    json={
                        "jsonrpc": "2.0",
                        "id": body["id"],
                        "error": {"code": -32601, "message": "Unknown tool"},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": body["id"],
                    "result": {
                        "content": [{"type": "text", "text": '{"balance": 1000}'}],
                        "structuredContent": {"balance": 1000},
                        "isError": False,
                    },
                },
            )
        return httpx.Response(404)

    client = HttpMcpClient(
        base_url="http://mock-bank:8000",
        transport=httpx.MockTransport(handler),
    )

    tools = await client.list_tools("accounts-risk")
    assert tools == [{"name": "get_account_baseline", "description": "Baseline"}]

    call_res = await client.call_tool(
        "accounts-risk",
        "get_account_baseline",
        {"account_number": "ACC-100"},
        actor="frank",
        correlation_id="corr-1",
    )
    assert call_res["isError"] is False
    assert call_res["structuredContent"] == {"balance": 1000}
    assert seen_requests[1]["path"] == "/mcp/accounts-risk"

    with pytest.raises(McpClientError, match="Unknown tool"):
        await client.call_tool("accounts-risk", "missing_tool", {})


async def test_token_budget_atomic_cap_and_reconcile() -> None:
    budget = TokenBudgetService(daily_cap_php=100.0, warn_ratio=0.80)

    # claude-sonnet output_per_1m_php = 870.0; 100_000 output tokens => 87.0 PHP (triggers 80% warn)
    res1 = await budget.reserve(
        tenant_id="uno-ph",
        model_name="global.anthropic.claude-sonnet-4-5",
        estimated_input_tokens=0,
        estimated_output_tokens=100_000,
    )
    assert res1.allowed is True
    assert res1.warn_triggered is True
    assert res1.used_php == pytest.approx(87.0)

    # Next reservation of 20_000 output tokens (17.4 PHP) exceeds 100.0 PHP cap -> blocked
    res2 = await budget.reserve(
        tenant_id="uno-ph",
        model_name="global.anthropic.claude-sonnet-4-5",
        estimated_input_tokens=0,
        estimated_output_tokens=20_000,
    )
    assert res2.allowed is False
    assert res2.reserved_php == 0.0
    assert res2.used_php == pytest.approx(87.0)

    # Reconcile actual spend down to 50_000 output tokens (43.5 PHP)
    final_used = await budget.reconcile(
        tenant_id="uno-ph",
        model_name="global.anthropic.claude-sonnet-4-5",
        reserved_php=res1.reserved_php,
        actual_input_tokens=0,
        actual_output_tokens=50_000,
    )
    assert final_used == pytest.approx(43.5)


async def test_identity_provider_fail_closed_and_bypass_modes() -> None:
    strict = IdentityProvider(
        dev_auth_bypass=False,
        api_auth_token="tok-123",
        entra_tenant_id="tenant-1",
        entra_client_id="client-1",
    )

    with pytest.raises(AuthenticationError):
        await strict.authenticate(authorization=None, dev_role="ADMIN")

    with pytest.raises(AuthenticationError):
        await strict.authenticate(authorization="Bearer wrong-token")

    ident = await strict.authenticate(authorization="Bearer tok-123")
    assert ident.auth_mode == "bearer_token"

    valid_jwt = _make_jwt(
        {
            "sub": "analyst-7",
            "tid": "tenant-1",
            "aud": "client-1",
            "exp": time.time() + 300,
            "roles": ["SOC_LEAD"],
        }
    )
    entra_ident = await strict.authenticate(authorization=f"Bearer {valid_jwt}")
    assert entra_ident.user_id == "analyst-7"
    assert entra_ident.roles == ["SOC_LEAD"]

    expired_jwt = _make_jwt(
        {"sub": "analyst-7", "tid": "tenant-1", "aud": "client-1", "exp": time.time() - 10}
    )
    with pytest.raises(AuthenticationError, match="expired"):
        await strict.authenticate(authorization=f"Bearer {expired_jwt}")

    bypass = IdentityProvider(dev_auth_bypass=True)
    dev_ident = await bypass.authenticate(
        authorization=None, dev_role="FRAUD_ANALYST", dev_user="frank-dev"
    )
    assert dev_ident.auth_mode == "dev_bypass"
    assert dev_ident.user_id == "frank-dev"
    assert dev_ident.roles == ["FRAUD_ANALYST"]


def test_alembic_upgrade_sql_head() -> None:
    project_root = Path(__file__).resolve().parents[2]
    proc = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "--sql", "head"],
        cwd=project_root,
        capture_output=True,
        text=True,
        check=True,
    )
    sql = proc.stdout
    assert "CREATE SCHEMA IF NOT EXISTS nexus_core" in sql
    for table in (
        "nexus_threads",
        "nexus_messages",
        "nexus_runs",
        "nexus_sops",
        "nexus_learnings",
        "nexus_token_ledger",
    ):
        assert f"nexus_core.{table}" in sql
