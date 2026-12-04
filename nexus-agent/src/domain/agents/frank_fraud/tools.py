from typing import Any

from pydantic_ai import RunContext

from domain.agents._shared.mcp_tool_helpers import call_mcp_tool
from domain.agents.frank_fraud.deps import FrankAgentDeps
from domain.agents.frank_fraud.pydantic_agent import frank_agent


@frank_agent.tool
async def list_flagged_accounts(
    ctx: RunContext[FrankAgentDeps],
    status: str | None = None,
    limit: int = 25,
) -> dict[str, Any] | list[Any] | str:
    """List deposit accounts filtered optionally by WATCHLIST, HOLD_REQUESTED, or AFASA_HOLD_30D."""
    arguments: dict[str, Any] = {"limit": limit}
    if status is not None and status.strip():
        arguments["status"] = status.strip()
    return await call_mcp_tool(
        ctx,
        server_name="accounts_risk",
        tool_name="list_accounts",
        arguments=arguments,
        empty_message="No deposit accounts matched the fraud status filter.",
    )


@frank_agent.tool
async def list_fraud_approvals(
    ctx: RunContext[FrankAgentDeps],
    status: str | None = "PENDING",
    limit: int = 25,
) -> dict[str, Any] | list[Any] | str:
    """List HITL approval requests (filter by PENDING, APPROVED, REJECTED, or None for all)."""
    arguments: dict[str, Any] = {"limit": limit}
    if status is not None and status.strip():
        arguments["status"] = status.strip()
    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="list_approvals",
        arguments=arguments,
        empty_message="No approval requests matched the requested filter.",
    )


@frank_agent.tool
async def list_fraud_tickets(
    ctx: RunContext[FrankAgentDeps],
    project_key: str | None = None,
    status: str | None = None,
    limit: int = 25,
) -> dict[str, Any] | list[Any] | str:
    """List Jira investigation tickets (optionally filtered by project_key or status)."""
    arguments: dict[str, Any] = {"limit": limit}
    if project_key is not None and project_key.strip():
        arguments["project_key"] = project_key.strip()
    if status is not None and status.strip():
        arguments["status"] = status.strip()
    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="list_jira_issues",
        arguments=arguments,
        empty_message="No Jira issues matched the requested filter.",
    )


@frank_agent.tool
async def get_account_baseline(
    ctx: RunContext[FrankAgentDeps],
    account_number: str,
) -> dict[str, Any] | list[Any] | str:
    """Fetch account balance, 90-day ADB baseline, and masked KYC profile."""
    return await call_mcp_tool(
        ctx,
        server_name="accounts_risk",
        tool_name="get_account_baseline",
        arguments={"account_number": account_number},
        empty_message=f"No baseline profile found for account '{account_number}'.",
    )


@frank_agent.tool
async def fetch_account_transactions(
    ctx: RunContext[FrankAgentDeps],
    account_number: str,
    limit: int = 25,
) -> dict[str, Any] | list[Any] | str:
    """Fetch recent ledger transactions for the given deposit account."""
    return await call_mcp_tool(
        ctx,
        server_name="accounts_risk",
        tool_name="fetch_account_transactions",
        arguments={"account_number": account_number, "limit": limit},
        empty_message=f"No recent transactions found for account '{account_number}'.",
    )


@frank_agent.tool
async def flag_account(
    ctx: RunContext[FrankAgentDeps],
    account_number: str,
    reason: str,
) -> dict[str, Any] | list[Any] | str:
    """Place an autonomous WATCHLIST hold on an account pending investigation."""
    return await call_mcp_tool(
        ctx,
        server_name="accounts_risk",
        tool_name="flag_account",
        arguments={"account_number": account_number, "reason": reason},
        empty_message=(
            f"WATCHLIST flag submitted for account '{account_number}', no details returned."
        ),
    )


@frank_agent.tool
async def create_jira_issue(
    ctx: RunContext[FrankAgentDeps],
    project_key: str,
    summary: str,
    description: str,
    issue_type: str = "Incident",
    priority: str = "High",
    labels: list[str] | None = None,
) -> dict[str, Any] | list[Any] | str:
    """Create a fraud or AFASA investigation ticket in Jira."""
    if ctx.deps.ticket_after_response:
        return "The posted-debit workflow files one ticket with your final response."

    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="create_jira_issue",
        arguments={
            "project_key": project_key,
            "summary": summary,
            "description": description,
            "issue_type": issue_type,
            "priority": priority,
            "labels": labels or ["fraud", "frank"],
        },
        empty_message="Jira issue created, but no ticket details were returned.",
    )


@frank_agent.tool
async def post_teams_alert(
    ctx: RunContext[FrankAgentDeps],
    channel_name: str,
    subject: str,
    body: str,
    severity: str = "HIGH",
) -> dict[str, Any] | list[Any] | str:
    """Post a fraud alert card to a Microsoft Teams operations channel."""
    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="post_teams_alert",
        arguments={
            "channel_name": channel_name,
            "subject": subject,
            "body": body,
            "sender": "Frank Fraud Agent",
            "severity": severity,
        },
        empty_message=f"Teams alert dispatched to '{channel_name}', no receipt details returned.",
    )


@frank_agent.tool
async def request_afasa_freeze_approval(
    ctx: RunContext[FrankAgentDeps],
    account_number: str,
    reason: str,
    policy_name: str = "AFASA 4-Hour Hold Policy",
    amount: str | None = None,
    currency: str = "PHP",
) -> dict[str, Any] | list[Any] | str:
    """Submit a HITL approval request to freeze an account under AFASA."""
    arguments: dict[str, Any] = {
        "action_type": "FREEZE_ACCOUNT",
        "policy_name": policy_name,
        "requester": ctx.deps.actor,
        "target_ref": account_number,
        "reason": reason,
        "currency": currency,
    }
    if amount is not None:
        arguments["amount"] = amount

    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="create_approval_request",
        arguments=arguments,
        empty_message=f"Freeze approval request queued for account '{account_number}'.",
    )
