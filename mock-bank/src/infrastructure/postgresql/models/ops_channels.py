from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Boolean, Date, DateTime, Integer, Numeric, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from infrastructure.postgresql.base import Base

SCHEMA = "mock_ops_channels"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class InboundEmailModel(Base):
    __tablename__ = "inbound_emails"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    message_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    mailbox: Mapped[str] = mapped_column(String(48), index=True)
    sender: Mapped[str] = mapped_column(String(200))
    recipient: Mapped[str] = mapped_column(String(200))
    subject: Mapped[str] = mapped_column(String(255))
    body_text: Mapped[str] = mapped_column(Text)
    has_prompt_injection: Mapped[bool] = mapped_column(Boolean, default=False)
    quarantined: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(32), default="UNREAD", index=True)
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class SbomInventoryModel(Base):
    __tablename__ = "sbom_inventory"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    package_name: Mapped[str] = mapped_column(String(120), index=True)
    package_version: Mapped[str] = mapped_column(String(48))
    service_name: Mapped[str] = mapped_column(String(80), index=True)
    cve_id: Mapped[str] = mapped_column(String(48), index=True)
    severity: Mapped[str] = mapped_column(String(24))
    is_reachable: Mapped[bool] = mapped_column(Boolean, default=False)
    remediation: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="OPEN")
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class ApiPatLogModel(Base):
    __tablename__ = "api_pat_logs"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    token_id: Mapped[str] = mapped_column(String(64), index=True)
    service_name: Mapped[str] = mapped_column(String(80))
    actor_email: Mapped[str] = mapped_column(String(200))
    source_ip: Mapped[str] = mapped_column(String(45))
    country_code: Mapped[str] = mapped_column(String(8))
    endpoint: Mapped[str] = mapped_column(String(200))
    http_method: Mapped[str] = mapped_column(String(12))
    status_code: Mapped[int] = mapped_column(Integer)
    is_anomalous: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    anomaly_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    logged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)


class BspCircularModel(Base):
    __tablename__ = "bsp_circulars"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    circular_number: Mapped[str] = mapped_column(String(48), unique=True, index=True)
    title: Mapped[str] = mapped_column(String(255))
    category: Mapped[str] = mapped_column(String(64))
    effective_date: Mapped[date] = mapped_column(Date)
    deadline_date: Mapped[date] = mapped_column(Date)
    fd_rate_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2), nullable=True)
    s3_key: Mapped[str] = mapped_column(String(255))
    summary: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(32), default="NEW", index=True)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MockJiraIssueModel(Base):
    __tablename__ = "mock_jira_issues"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    issue_key: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    project_key: Mapped[str] = mapped_column(String(24))
    summary: Mapped[str] = mapped_column(String(255))
    description: Mapped[str] = mapped_column(Text)
    issue_type: Mapped[str] = mapped_column(String(32))
    priority: Mapped[str] = mapped_column(String(24))
    status: Mapped[str] = mapped_column(String(32), index=True)
    assignee: Mapped[str | None] = mapped_column(String(120), nullable=True)
    labels: Mapped[list[str]] = mapped_column(JSONB, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MockTeamsMessageModel(Base):
    __tablename__ = "mock_teams_messages"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    channel_name: Mapped[str] = mapped_column(String(80), index=True)
    sender: Mapped[str] = mapped_column(String(120))
    subject: Mapped[str] = mapped_column(String(255))
    body: Mapped[str] = mapped_column(Text)
    severity: Mapped[str] = mapped_column(String(24), default="INFO")
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
