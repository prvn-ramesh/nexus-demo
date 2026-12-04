from fastapi.testclient import TestClient

from presentation.api.app import create_app


def test_ui_serves_console_without_voice_controls() -> None:
    app = create_app()
    client = TestClient(app)

    resp = client.get("/ui")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/html")

    html = resp.text
    for landmark in (
        "NEXUS",
        "UNO Digital Bank",
        "X-Dev-User",
        "X-Dev-Role",
        "Ask Nexus",
        "Operations monitor",
        "Activity timeline",
        "Specialist Agents",
        "Fraud Scoring Lab",
        "SOP &amp; Learnings",
        "/v1/nexus/ask",
        "/v1/triggers/fraud",
        "escHtml",
    ):
        assert landmark in html

    lowered = html.lower()
    assert "speechrecognition" not in lowered
    assert "webkitspeechrecognition" not in lowered
    assert "speechsynthesis" not in lowered


def test_cors_preflight_allows_mock_bank_origin() -> None:
    app = create_app()
    client = TestClient(app)

    resp = client.options(
        "/v1/nexus/ask",
        headers={
            "Origin": "http://localhost:8000",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "Authorization, X-Dev-Role, X-Dev-User, Content-Type",
        },
    )
    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") in ("*", "http://localhost:8000")
    assert "POST" in resp.headers.get("access-control-allow-methods", "")
    assert resp.headers.get("access-control-allow-headers")
