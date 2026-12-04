from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import uuid4

import httpx
import pytest

from container.dependencies import get_core_banking_port
from core.entities.mambu import CustomerAccount
from presentation.api.app import create_app


class _StubCoreBanking:
    def __init__(self) -> None:
        now = datetime.now(UTC)
        client_id = uuid4()
        product_id = uuid4()
        self.accounts: list[CustomerAccount] = [
            CustomerAccount(
                id=uuid4(),
                account_number="ACC-0001-4471",
                account_last4="4471",
                client_name="Juan Dela Cruz",
                client_id=client_id,
                product_id=product_id,
                status="ACTIVE",
                currency="PHP",
                balance=Decimal("1000.00"),
                avg_daily_balance_90d=Decimal("30.00"),
                opened_at=now - timedelta(days=90),
                updated_at=now,
            ),
            CustomerAccount(
                id=uuid4(),
                account_number="ACC-0002-3157",
                account_last4="3157",
                client_name="Maria Santos",
                client_id=client_id,
                product_id=product_id,
                status="WATCHLIST",
                currency="PHP",
                balance=Decimal("485000.00"),
                avg_daily_balance_90d=Decimal("15000.00"),
                hold_reason="AFASA 4-hr notice review",
                opened_at=now - timedelta(days=60),
                updated_at=now,
            ),
        ]

    async def list_accounts(
        self,
        *,
        status: str | None = None,
        limit: int = 100,
    ) -> list[CustomerAccount]:
        accounts = sorted(self.accounts, key=lambda acct: acct.account_number)
        if status is not None:
            norm = status.strip().upper()
            accounts = [acct for acct in accounts if acct.status == norm]
        return accounts[:limit]

    async def get_account_baseline(self, account_number: str) -> dict[str, Any] | None:
        acct = next((a for a in self.accounts if a.account_number == account_number), None)
        if acct is None:
            return None
        return {
            "account_number": acct.account_number,
            "account_last4": acct.account_last4,
            "status": acct.status,
            "currency": acct.currency,
            "balance": str(acct.balance),
            "avg_daily_balance_90d": str(acct.avg_daily_balance_90d),
            "client_code": "CLI-0001",
            "client_name": "Juan Dela Cruz",
        }


@pytest.fixture
async def ui_client():
    app = create_app()
    stub = _StubCoreBanking()
    app.dependency_overrides[get_core_banking_port] = lambda: stub
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client
    app.dependency_overrides.clear()


async def test_ui_endpoint_serves_operations_console(ui_client: httpx.AsyncClient) -> None:
    resp = await ui_client.get("/ui")

    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    html = resp.text
    for landmark in (
        "UNO Digital Bank",
        "Account overview",
        "Loan origination",
        "Operations desk",
        "Approvals &amp; audit",
        "Simulate fraud spike",
        "Execution trace",
        "View run in Nexus",
        "Verify SHA-256 Audit Chain",
        "escHtml",
    ):
        assert landmark in html


async def test_cors_preflight_allows_nexus_origin(ui_client: httpx.AsyncClient) -> None:
    resp = await ui_client.options(
        "/mambu/api/v2/deposits",
        headers={
            "Origin": "http://localhost:8001",
            "Access-Control-Request-Method": "GET",
            "Access-Control-Request-Headers": "Content-Type",
        },
    )

    assert resp.status_code == 200
    assert resp.headers.get("access-control-allow-origin") in {"*", "http://localhost:8001"}
    allow_methods = resp.headers.get("access-control-allow-methods", "")
    assert "GET" in allow_methods or "*" in allow_methods


async def test_list_deposits_and_baseline_routes(ui_client: httpx.AsyncClient) -> None:
    resp = await ui_client.get("/mambu/api/v2/deposits")
    assert resp.status_code == 200
    accounts = resp.json()
    assert [a["account_number"] for a in accounts] == ["ACC-0001-4471", "ACC-0002-3157"]

    assert [a["client_name"] for a in accounts] == ["Juan Dela Cruz", "Maria Santos"]

    filtered = await ui_client.get("/mambu/api/v2/deposits", params={"status": "WATCHLIST"})
    assert filtered.status_code == 200
    assert [a["account_number"] for a in filtered.json()] == ["ACC-0002-3157"]

    baseline = await ui_client.get("/mambu/api/v2/deposits/ACC-0001-4471/baseline")
    assert baseline.status_code == 200
    assert baseline.json()["account_number"] == "ACC-0001-4471"
    assert baseline.json()["avg_daily_balance_90d"] == "30.00"

    missing = await ui_client.get("/mambu/api/v2/deposits/ACC-9999-0000/baseline")
    assert missing.status_code == 404
