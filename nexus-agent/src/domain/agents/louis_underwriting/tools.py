from typing import Any

from pydantic_ai import RunContext

from domain.agents._shared.mcp_tool_helpers import call_mcp_tool
from domain.agents.louis_underwriting.deps import LouisAgentDeps
from domain.agents.louis_underwriting.pydantic_agent import louis_agent


@louis_agent.tool
async def query_loan_application(
    ctx: RunContext[LouisAgentDeps],
    application_code: str | None = None,
    status: str | None = None,
    branch: str | None = None,
) -> dict[str, Any] | list[Any] | str:
    """Lookup a loan application by code or list applications by status or branch."""
    arguments: dict[str, Any] = {}
    if application_code is not None:
        arguments["application_code"] = application_code
    if status is not None:
        arguments["status"] = status
    if branch is not None:
        arguments["branch"] = branch
    return await call_mcp_tool(
        ctx,
        server_name="loan_origination",
        tool_name="query_loan_application",
        arguments=arguments,
        empty_message="No matching loan applications found.",
    )


@louis_agent.tool
async def list_loan_documents(
    ctx: RunContext[LouisAgentDeps],
    application_code: str,
) -> dict[str, Any] | list[Any] | str:
    """List uploaded KYC and income documents for a loan application."""
    return await call_mcp_tool(
        ctx,
        server_name="loan_origination",
        tool_name="list_loan_documents",
        arguments={"application_code": application_code},
        empty_message=f"No documents found for loan application '{application_code}'.",
    )


@louis_agent.tool
async def get_document_payload(
    ctx: RunContext[LouisAgentDeps],
    application_code: str,
    doc_id: str,
) -> dict[str, Any] | list[Any] | str:
    """Retrieve loan document metadata and artifact payload from storage."""
    return await call_mcp_tool(
        ctx,
        server_name="loan_origination",
        tool_name="get_document_payload",
        arguments={"application_code": application_code, "doc_id": doc_id},
        empty_message=(
            f"Document '{doc_id}' was not found for loan application '{application_code}'."
        ),
    )


@louis_agent.tool
async def assess_loan_affordability(
    ctx: RunContext[LouisAgentDeps],
    application_code: str,
) -> dict[str, Any] | list[Any] | str:
    """Calculate DTI affordability, credit score readiness, and unverified documents."""
    return await call_mcp_tool(
        ctx,
        server_name="loan_origination",
        tool_name="assess_loan_affordability",
        arguments={"application_code": application_code},
        empty_message=f"No affordability assessment available for '{application_code}'.",
    )


@louis_agent.tool
async def send_masked_email(
    ctx: RunContext[LouisAgentDeps],
    to_addr: str,
    subject: str,
    body_text: str,
) -> dict[str, Any] | list[Any] | str:
    """Send an RA 10173 PII-masked email for borrower follow-up."""
    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="send_masked_email",
        arguments={"to_addr": to_addr, "subject": subject, "body_text": body_text},
        empty_message=f"Masked email queued to '{to_addr}', no delivery receipt returned.",
    )


@louis_agent.tool
async def create_jira_issue(
    ctx: RunContext[LouisAgentDeps],
    project_key: str,
    summary: str,
    description: str,
    issue_type: str = "Task",
    priority: str = "Medium",
    labels: list[str] | None = None,
) -> dict[str, Any] | list[Any] | str:
    """Create a loan underwriting tracking ticket in Jira."""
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
            "labels": labels or ["underwriting", "louis"],
        },
        empty_message="Jira issue created, but no ticket details were returned.",
    )


@louis_agent.tool
async def request_loan_decision_approval(
    ctx: RunContext[LouisAgentDeps],
    application_code: str,
    recommendation: str,
    reason: str,
    amount: str | None = None,
    currency: str = "PHP",
    policy_name: str = "Human Approval for Loan Decisions",
) -> dict[str, Any] | list[Any] | str:
    """Submit a mandatory HITL LOAN_DECISION approval request for credit officer sign-off."""
    arguments: dict[str, Any] = {
        "action_type": "LOAN_DECISION",
        "policy_name": policy_name,
        "requester": ctx.deps.actor,
        "target_ref": application_code,
        "reason": f"[{recommendation.strip().upper()}] {reason}",
        "currency": currency,
    }
    if amount is not None:
        arguments["amount"] = amount

    return await call_mcp_tool(
        ctx,
        server_name="enterprise_tools",
        tool_name="create_approval_request",
        arguments=arguments,
        empty_message=f"Loan decision approval request queued for '{application_code}'.",
    )
