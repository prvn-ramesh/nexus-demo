from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _EntityBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class InboundEmail(_EntityBase):
    id: UUID
    message_id: str
    mailbox: str
    sender: str
    recipient: str
    subject: str
    body_text: str
    has_prompt_injection: bool = False
    quarantined: bool = False
    status: str
    received_at: datetime
    sla_deadline_at: datetime | None = None


class SbomFinding(_EntityBase):
    id: UUID
    package_name: str
    package_version: str
    service_name: str
    cve_id: str
    severity: str
    is_reachable: bool
    remediation: str
    status: str
    detected_at: datetime


class ApiPatLog(_EntityBase):
    id: UUID
    token_id: str
    service_name: str
    actor_email: str
    source_ip: str
    country_code: str
    endpoint: str
    http_method: str
    status_code: int
    is_anomalous: bool = False
    anomaly_reason: str | None = None
    logged_at: datetime


class BspCircular(_EntityBase):
    id: UUID
    circular_number: str
    title: str
    category: str
    effective_date: date
    deadline_date: date
    fd_rate_pct: Decimal | None = None
    s3_key: str
    summary: str
    status: str
    published_at: datetime


class JiraIssue(_EntityBase):
    id: UUID
    issue_key: str
    project_key: str
    summary: str
    description: str
    issue_type: str
    priority: str
    status: str
    assignee: str | None = None
    labels: list[str] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class TeamsMessage(_EntityBase):
    id: UUID
    channel_name: str
    sender: str
    subject: str
    body: str
    severity: str
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    posted_at: datetime
