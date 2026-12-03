from typing import Any

from pydantic_ai import RunContext

from domain.agents._shared.mcp_tool_helpers import call_mcp_tool
from domain.agents.charlie_compliance.deps import CharlieAgentDeps
from domain.agents.charlie_compliance.pydantic_agent import charlie_agent


@charlie_agent.tool
async def list_bsp_circulars(
    ctx: RunContext[CharlieAgentDeps],
    status: str | None = None,
    category: str | None = None,
) -> dict[str, Any] | list[Any] | str:
    """List BSP regulatory circulars filtered by status or category."""
    arguments: dict[str, Any] = {}
    if status is not None:
        arguments["status"] = status
    if category is not None:
        arguments["category"] = category
    return await call_mcp_tool(
        ctx,
        server_name="compliance_circulars",
        tool_name="list_bsp_circulars",
        arguments=arguments,
        empty_message="No BSP circulars matched the requested filter.",
    )


@charlie_agent.tool
async def map_circular_impact(
    ctx: RunContext[CharlieAgentDeps],
    circular_number: str,
) -> dict[str, Any] | list[Any] | str:
    """Map a BSP circular's rate and deadline rules onto UNO banking products."""
    return await call_mcp_tool(
        ctx,
        server_name="compliance_circulars",
        tool_name="map_circular_impact",
        arguments={"circular_number": circular_number},
        empty_message=f"No product impact mapping found for BSP circular '{circular_number}'.",
    )


@charlie_agent.tool
async def create_jira_issue(
    ctx: RunContext[CharlieAgentDeps],
    project_key: str,
    summary: str,
    description: str,
    issue_type: str = "Task",
    priority: str = "High",
    labels: list[str] | None = None,
) -> dict[str, Any] | list[Any] | str:
    """Create a BSP regulatory compliance tracking ticket in Jira."""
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
            "labels": labels or ["compliance", "bsp", "charlie"],
        },
        empty_message="Jira issue created, but no ticket details were returned.",
    )


@charlie_agent.tool
async def post_teams_alert(
    ctx: RunContext[CharlieAgentDeps],
    channel_name: str,
    subject: str,
    body: str,
    severity: str = "HIGH",
) -> dict[str, Any] | list[Any] | str:
    """Post a regulatory compliance alert card to Microsoft Teams."""
    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="post_teams_alert",
        arguments={
            "channel_name": channel_name,
            "subject": subject,
            "body": body,
            "sender": "Charlie Compliance Agent",
            "severity": severity,
        },
        empty_message=f"Teams alert dispatched to '{channel_name}', no receipt details returned.",
    )


@charlie_agent.tool
async def send_masked_email(
    ctx: RunContext[CharlieAgentDeps],
    to_addr: str,
    subject: str,
    body_text: str,
) -> dict[str, Any] | list[Any] | str:
    """Send an RA 10173 PII-masked compliance briefing email."""
    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="send_masked_email",
        arguments={"to_addr": to_addr, "subject": subject, "body_text": body_text},
        empty_message=f"Masked email queued to '{to_addr}', no delivery receipt returned.",
    )


@charlie_agent.tool
async def request_bsp_filing_approval(
    ctx: RunContext[CharlieAgentDeps],
    circular_number: str,
    reason: str,
    policy_name: str = "Human Approval for BSP Regulatory Filings",
) -> dict[str, Any] | list[Any] | str:
    """Submit a mandatory HITL BSP_FILING approval request for CCO sign-off."""
    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="create_approval_request",
        arguments={
            "action_type": "BSP_FILING",
            "policy_name": policy_name,
            "requester": ctx.deps.actor,
            "target_ref": circular_number,
            "reason": reason,
        },
        empty_message=f"BSP filing approval request queued for circular '{circular_number}'.",
    )
