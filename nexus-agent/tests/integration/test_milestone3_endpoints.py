from dataclasses import dataclass, field
from typing import Any

from fastapi.testclient import TestClient

from container.dependencies import (
    get_charlie_agent,
    get_identity_provider,
    get_learning_service,
    get_louis_agent,
    get_sarah_agent,
    get_sop_service,
)
from core.interfaces.agents.charlie_compliance.i_charlie_agent import ICharlieAgent
from core.interfaces.agents.louis_underwriting.i_louis_agent import ILouisAgent
from core.interfaces.agents.sarah_security.i_sarah_agent import ISarahAgent
from domain.services.learning_service import LearningService
from domain.services.sop_service import SopLifecycleService
from infrastructure.auth.identity_provider import IdentityProvider
from infrastructure.postgresql.repositories.sop_learning_repo import (
    InMemoryLearningRepository,
    InMemorySopRepository,
)
from presentation.api.app import create_app


@dataclass
class SpySpecialistAgents(ILouisAgent, ISarahAgent, ICharlieAgent):
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def respond(
        self,
        actor: str,
        *,
        user_prompt: str,
        correlation_id: str = "",
    ) -> str:
        self.calls.append(
            {"method": "respond", "actor": actor, "prompt": user_prompt, "corr": correlation_id}
        )
        return f"reply:{actor}:{user_prompt}"

    async def review_application(
        self,
        application_code: str,
        *,
        actor: str = "louis-worker",
        correlation_id: str = "",
    ) -> str:
        return f"review:{application_code}"

    async def handle_loan_email(
        self,
        email_payload: dict[str, Any],
        *,
        actor: str = "louis-worker",
        correlation_id: str = "",
    ) -> str:
        return "loan-email"

    async def investigate_security_event(
        self,
        event: dict[str, Any],
        *,
        actor: str = "sarah-worker",
        correlation_id: str = "",
    ) -> str:
        return "sec-event"

    async def handle_bsp_circular(
        self,
        circular_event: dict[str, Any],
        *,
        actor: str = "charlie-worker",
        correlation_id: str = "",
    ) -> str:
        return "bsp-circular"


def test_louis_sarah_charlie_respond_endpoints_rbac() -> None:
    app = create_app()
    spy = SpySpecialistAgents()
    bypass_auth = IdentityProvider(dev_auth_bypass=True)

    app.dependency_overrides[get_louis_agent] = lambda: spy
    app.dependency_overrides[get_sarah_agent] = lambda: spy
    app.dependency_overrides[get_charlie_agent] = lambda: spy
    app.dependency_overrides[get_identity_provider] = lambda: bypass_auth

    client = TestClient(app)

    cases = [
        ("louis", "CREDIT_OFFICER", "FRAUD_ANALYST"),
        ("sarah", "SECOPS", "CREDIT_OFFICER"),
        ("charlie", "COMPLIANCE_OFFICER", "SECOPS"),
    ]
    for agent_name, allowed_role, denied_role in cases:
        denied = client.post(
            f"/v1/agents/{agent_name}/respond",
            json={"prompt": f"Check {agent_name}"},
            headers={"X-Dev-Role": denied_role, "X-Dev-User": "denied-user"},
        )
        assert denied.status_code == 403

        ok = client.post(
            f"/v1/agents/{agent_name}/respond",
            json={"prompt": f"Check {agent_name}", "correlation_id": f"corr-{agent_name}"},
            headers={"X-Dev-Role": allowed_role, "X-Dev-User": f"{agent_name}-op"},
        )
        assert ok.status_code == 200
        body = ok.json()
        assert body["agent"] == agent_name
        assert body["actor"] == f"{agent_name}-op"
        assert body["correlation_id"] == f"corr-{agent_name}"
        assert body["output"] == f"reply:{agent_name}-op:Check {agent_name}"

        admin_ok = client.post(
            f"/v1/agents/{agent_name}/respond",
            json={"prompt": "Exec summary"},
            headers={"X-Dev-Role": "ADMIN", "X-Dev-User": "admin-1"},
        )
        assert admin_ok.status_code == 200


def test_sops_and_learnings_endpoints_rbac_and_maker_checker() -> None:
    app = create_app()
    sop_service = SopLifecycleService(repo=InMemorySopRepository())
    learning_service = LearningService(repo=InMemoryLearningRepository())
    bypass_auth = IdentityProvider(dev_auth_bypass=True)

    app.dependency_overrides[get_sop_service] = lambda: sop_service
    app.dependency_overrides[get_learning_service] = lambda: learning_service
    app.dependency_overrides[get_identity_provider] = lambda: bypass_auth

    client = TestClient(app)

    # Disallowed role cannot author SOP drafts
    forbidden_draft = client.post(
        "/v1/sops/drafts",
        json={
            "sop_code": "SOP-SEC-001",
            "title": "SBOM Patch SOP",
            "agent_name": "sarah",
            "content_md": "# Steps\nScan SBOM.",
        },
        headers={"X-Dev-Role": "VIEWER", "X-Dev-User": "viewer-1"},
    )
    assert forbidden_draft.status_code == 403

    # Author creates draft
    draft_resp = client.post(
        "/v1/sops/drafts",
        json={
            "sop_code": "SOP-SEC-001",
            "title": "SBOM Patch SOP",
            "agent_name": "sarah",
            "content_md": "# Steps\nScan SBOM and queue SEC_PR_MERGE.",
        },
        headers={"X-Dev-Role": "SECOPS", "X-Dev-User": "alice"},
    )
    assert draft_resp.status_code == 201
    sop_id = draft_resp.json()["id"]

    # Cannot submit before fixtures pass -> 400
    premature_submit = client.post(
        f"/v1/sops/{sop_id}/submit",
        headers={"X-Dev-Role": "SECOPS", "X-Dev-User": "alice"},
    )
    assert premature_submit.status_code == 400

    # Record passing fixtures and submit
    fix_resp = client.post(
        f"/v1/sops/{sop_id}/fixtures",
        json={"passed": True, "results": {"passed": 5, "failed": 0}},
        headers={"X-Dev-Role": "SECOPS", "X-Dev-User": "alice"},
    )
    assert fix_resp.status_code == 200
    assert fix_resp.json()["fixture_passed"] is True

    sub_resp = client.post(
        f"/v1/sops/{sop_id}/submit",
        headers={"X-Dev-Role": "SECOPS", "X-Dev-User": "alice"},
    )
    assert sub_resp.status_code == 200
    assert sub_resp.json()["status"] == "IN_REVIEW"

    # Non-reviewer role (SECOPS) -> 403 on review
    wrong_role_review = client.post(
        f"/v1/sops/{sop_id}/review",
        json={"approve": True, "comment": "ok"},
        headers={"X-Dev-Role": "SECOPS", "X-Dev-User": "charlie"},
    )
    assert wrong_role_review.status_code == 403

    # Maker == Checker (even with CISO role) -> 403
    self_review = client.post(
        f"/v1/sops/{sop_id}/review",
        json={"approve": True, "comment": "Self review"},
        headers={"X-Dev-Role": "CISO", "X-Dev-User": "alice"},
    )
    assert self_review.status_code == 403

    # Distinct reviewer with CISO role -> 200 PUBLISHED
    ok_review = client.post(
        f"/v1/sops/{sop_id}/review",
        json={"approve": True, "comment": "Approved by CISO"},
        headers={"X-Dev-Role": "CISO", "X-Dev-User": "bob.ciso"},
    )
    assert ok_review.status_code == 200
    assert ok_review.json()["status"] == "PUBLISHED"
    assert ok_review.json()["is_active"] is True

    # Personal learning isolation
    p1 = client.post(
        "/v1/learnings/personal",
        json={
            "agent_name": "louis",
            "subject_ref": "LOAN-1",
            "category": "note",
            "summary": "Alice personal note",
        },
        headers={"X-Dev-Role": "CREDIT_OFFICER", "X-Dev-User": "alice"},
    )
    assert p1.status_code == 201
    bob_personal = client.get(
        "/v1/learnings/personal",
        headers={"X-Dev-Role": "CREDIT_OFFICER", "X-Dev-User": "bob"},
    )
    assert bob_personal.status_code == 200
    assert bob_personal.json() == []

    # Global learning blocks unmasked PII -> 400
    bad_global = client.post(
        "/v1/learnings/global",
        json={
            "agent_name": "frank",
            "subject_ref": "ACC-1",
            "category": "pattern",
            "summary": "Client email maria@uno.ph is safe.",
        },
        headers={"X-Dev-Role": "FRAUD_ANALYST", "X-Dev-User": "alice"},
    )
    assert bad_global.status_code == 400

    # Clean global learning + Maker != Checker review
    good_global = client.post(
        "/v1/learnings/global",
        json={
            "agent_name": "frank",
            "subject_ref": "PAYROLL",
            "category": "pattern",
            "summary": "Payroll credits on 15th/30th from m***@uno.ph are benign.",
        },
        headers={"X-Dev-Role": "FRAUD_ANALYST", "X-Dev-User": "alice"},
    )
    assert good_global.status_code == 201
    learning_id = good_global.json()["id"]

    self_global_review = client.post(
        f"/v1/learnings/global/{learning_id}/review",
        json={"approve": True},
        headers={"X-Dev-Role": "RISK_LEAD", "X-Dev-User": "alice"},
    )
    assert self_global_review.status_code == 403

    ok_global_review = client.post(
        f"/v1/learnings/global/{learning_id}/review",
        json={"approve": True, "comment": "Verified"},
        headers={"X-Dev-Role": "RISK_LEAD", "X-Dev-User": "lead-bob"},
    )
    assert ok_global_review.status_code == 200
    assert ok_global_review.json()["status"] == "APPROVED"


def test_sops_endpoints_fail_closed_without_auth() -> None:
    app = create_app()
    strict_auth = IdentityProvider(dev_auth_bypass=False, api_auth_token="secret")
    app.dependency_overrides[get_identity_provider] = lambda: strict_auth

    client = TestClient(app)
    resp = client.post(
        "/v1/sops/drafts",
        json={
            "sop_code": "SOP-X",
            "title": "X",
            "agent_name": "frank",
            "content_md": "body",
        },
        headers={"X-Dev-Role": "ADMIN"},
    )
    assert resp.status_code == 401
