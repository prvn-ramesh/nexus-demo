from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, status
from pydantic import BaseModel, Field

from container.dependencies import (
    get_compliance_port,
    get_enterprise_tools_port,
    get_security_port,
)
from core.entities.ops import BspCircular, InboundEmail, JiraIssue, TeamsMessage
from core.interfaces.bank.i_bank_ports import (
    ICompliancePort,
    IEnterpriseToolsPort,
    ISecurityPort,
)

router = APIRouter(prefix="/ops/api/v1", tags=["ops"])


class CreateJiraIssueRequest(BaseModel):
    project_key: str
    summary: str
    description: str
    issue_type: str = "Task"
    priority: str = "Medium"
    assignee: str | None = None
    labels: list[str] = Field(default_factory=list)


class PostTeamsMessageRequest(BaseModel):
    channel_name: str
    sender: str = "Agent"
    subject: str
    body: str
    severity: str = "INFO"
    metadata_json: dict[str, Any] = Field(default_factory=dict)


@router.get("/emails", response_model=list[InboundEmail])
async def list_emails(
    security_port: Annotated[ISecurityPort, Depends(get_security_port)],
    mailbox: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[InboundEmail]:
    return await security_port.list_inbound_emails(mailbox=mailbox, limit=limit)


@router.get("/jira/issues", response_model=list[JiraIssue])
async def list_jira_issues(
    enterprise_tools: Annotated[IEnterpriseToolsPort, Depends(get_enterprise_tools_port)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    project_key: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[JiraIssue]:
    return await enterprise_tools.list_jira_issues(
        status=status_filter, project_key=project_key, limit=limit
    )


@router.post("/jira/issues", response_model=JiraIssue, status_code=status.HTTP_201_CREATED)
async def create_jira_issue(
    body: CreateJiraIssueRequest,
    enterprise_tools: Annotated[IEnterpriseToolsPort, Depends(get_enterprise_tools_port)],
) -> JiraIssue:
    return await enterprise_tools.create_jira_issue(**body.model_dump())


@router.get("/teams/messages", response_model=list[TeamsMessage])
async def list_teams_messages(
    enterprise_tools: Annotated[IEnterpriseToolsPort, Depends(get_enterprise_tools_port)],
    channel_name: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[TeamsMessage]:
    return await enterprise_tools.list_teams_messages(channel_name=channel_name, limit=limit)


@router.post(
    "/teams/messages",
    response_model=TeamsMessage,
    status_code=status.HTTP_201_CREATED,
)
async def post_teams_message(
    body: PostTeamsMessageRequest,
    enterprise_tools: Annotated[IEnterpriseToolsPort, Depends(get_enterprise_tools_port)],
) -> TeamsMessage:
    return await enterprise_tools.post_teams_message(**body.model_dump())


@router.get("/circulars", response_model=list[BspCircular])
async def list_circulars(
    compliance_port: Annotated[ICompliancePort, Depends(get_compliance_port)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    category: str | None = None,
) -> list[BspCircular]:
    return await compliance_port.list_circulars(status=status_filter, category=category)
