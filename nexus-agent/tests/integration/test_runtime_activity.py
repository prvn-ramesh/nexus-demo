from fastapi.testclient import TestClient
from redis.exceptions import ConnectionError

from container.dependencies import get_identity_provider
from domain.services.runtime_activity import RuntimeActivity
from infrastructure.auth.identity_provider import IdentityProvider
from presentation.api.app import create_app
from presentation.api.v1.endpoints import activity as monitor


def test_monitor_preserves_scoped_activity_when_streams_are_offline(monkeypatch) -> None:
    journal = RuntimeActivity()
    journal.start("Louis", "credit-run")
    journal.start("Frank", "first")
    journal.start("Frank", "second")
    journal.finish("Frank", "Manual review required", "first")

    async def unavailable():
        raise ConnectionError("unavailable")

    monkeypatch.setattr(monitor, "activity", journal)
    monkeypatch.setattr(monitor, "recent_bank_entries", unavailable)
    app = create_app()
    app.dependency_overrides[get_identity_provider] = lambda: IdentityProvider(dev_auth_bypass=True)
    client = TestClient(app)
    assert client.get("/v1/activity", headers={"X-Dev-Role": "USER"}).status_code == 403
    data = client.get("/v1/activity", headers={"X-Dev-Role": "FRAUD_ANALYST"}).json()
    assert data["redis_available"] is False
    assert data["active"] == {"Frank": 1}
    assert {event["source"] for event in data["events"]} == {"Frank"}
    assert data["events"][0]["message"] == "Manual review required"
    assert client.get("/v1/activity", headers={"X-Dev-Role": "CXO"}).json()["active"]["Louis"] == 1
