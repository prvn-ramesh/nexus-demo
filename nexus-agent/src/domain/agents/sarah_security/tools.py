from typing import Any

from pydantic_ai import RunContext

from domain.agents._shared.mcp_tool_helpers import call_mcp_tool
from domain.agents.sarah_security.deps import SarahAgentDeps
from domain.agents.sarah_security.pydantic_agent import sarah_agent


@sarah_agent.tool
async def scan_sbom_dependencies(
    ctx: RunContext[SarahAgentDeps],
    service_name: str | None = None,
    package_name: str | None = None,
    reachable_only: bool = False,
) -> dict[str, Any] | list[Any] | str:
    """Query SBOM vulnerability inventory filtered by service, package, or reachability."""
    arguments: dict[str, Any] = {"reachable_only": reachable_only}
    if service_name is not None:
        arguments["service_name"] = service_name
    if package_name is not None:
        arguments["package_name"] = package_name
    return await call_mcp_tool(
        ctx,
        server_name="security_sbom",
        tool_name="scan_sbom_dependencies",
        arguments=arguments,
        empty_message="No matching SBOM vulnerabilities found.",
    )


@sarah_agent.tool
async def check_pat_anomalies(
    ctx: RunContext[SarahAgentDeps],
    anomalous_only: bool = True,
    token_id: str | None = None,
    limit: int = 50,
) -> dict[str, Any] | list[Any] | str:
    """Inspect API Personal Access Token (PAT) telemetry logs and foreign-IP anomalies."""
    arguments: dict[str, Any] = {"anomalous_only": anomalous_only, "limit": limit}
    if token_id is not None:
        arguments["token_id"] = token_id
    return await call_mcp_tool(
        ctx,
        server_name="security_sbom",
        tool_name="check_pat_anomalies",
        arguments=arguments,
        empty_message="No matching API PAT anomalies found.",
    )


@sarah_agent.tool
async def open_patch_pr_record(
    ctx: RunContext[SarahAgentDeps],
    service_name: str,
    package_name: str,
    target_version: str,
    cve_id: str,
    summary: str | None = None,
) -> dict[str, Any] | list[Any] | str:
    """Create a tracked draft security patch PR record in Jira without merging it."""
    arguments: dict[str, Any] = {
        "service_name": service_name,
        "package_name": package_name,
        "target_version": target_version,
        "cve_id": cve_id,
    }
    if summary is not None:
        arguments["summary"] = summary
    return await call_mcp_tool(
        ctx,
        server_name="security_sbom",
        tool_name="open_patch_pr_record",
        arguments=arguments,
        empty_message=(
            f"Patch PR record requested for {package_name} ({cve_id}), no details returned."
        ),
    )


@sarah_agent.tool
async def quarantine_email_thread(
    ctx: RunContext[SarahAgentDeps],
    message_id: str,
    reason: str = "Prompt injection / security quarantine",
) -> dict[str, Any] | list[Any] | str:
    """Quarantine an inbound email suspected of prompt injection or phishing."""
    return await call_mcp_tool(
        ctx,
        server_name="security_sbom",
        tool_name="quarantine_email_thread",
        arguments={"message_id": message_id, "reason": reason},
        empty_message=f"Inbound email '{message_id}' was not found for quarantine.",
    )


@sarah_agent.tool
async def create_jira_issue(
    ctx: RunContext[SarahAgentDeps],
    project_key: str,
    summary: str,
    description: str,
    issue_type: str = "Incident",
    priority: str = "High",
    labels: list[str] | None = None,
) -> dict[str, Any] | list[Any] | str:
    """Create a security incident or remediation ticket in Jira."""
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
            "labels": labels or ["security", "sarah"],
        },
        empty_message="Jira issue created, but no ticket details were returned.",
    )


@sarah_agent.tool
async def post_teams_alert(
    ctx: RunContext[SarahAgentDeps],
    channel_name: str,
    subject: str,
    body: str,
    severity: str = "HIGH",
) -> dict[str, Any] | list[Any] | str:
    """Post a security alert card to a Microsoft Teams SecOps channel."""
    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="post_teams_alert",
        arguments={
            "channel_name": channel_name,
            "subject": subject,
            "body": body,
            "sender": "Sarah Security Agent",
            "severity": severity,
        },
        empty_message=f"Teams alert dispatched to '{channel_name}', no receipt details returned.",
    )


@sarah_agent.tool
async def request_pr_merge_approval(
    ctx: RunContext[SarahAgentDeps],
    pr_ref: str,
    reason: str,
    policy_name: str = "Human Approval for Security PR Merges",
) -> dict[str, Any] | list[Any] | str:
    """Submit a mandatory HITL SEC_PR_MERGE approval request for security PR merge."""
    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="create_approval_request",
        arguments={
            "action_type": "SEC_PR_MERGE",
            "policy_name": policy_name,
            "requester": ctx.deps.actor,
            "target_ref": pr_ref,
            "reason": reason,
        },
        empty_message=f"Security PR merge approval request queued for '{pr_ref}'.",
    )
