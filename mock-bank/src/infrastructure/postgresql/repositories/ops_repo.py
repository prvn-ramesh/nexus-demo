import hashlib
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from core.entities.mambu import Product
from core.entities.ops import (
    ApiPatLog,
    BspCircular,
    InboundEmail,
    JiraIssue,
    SbomFinding,
    TeamsMessage,
)
from core.interfaces.bank.i_bank_ports import (
    ICompliancePort,
    IEnterpriseToolsPort,
    ISecurityPort,
)
from infrastructure.postgresql.models.mambu_core import MambuProductModel
from infrastructure.postgresql.models.ops_channels import (
    ApiPatLogModel,
    BspCircularModel,
    InboundEmailModel,
    MockJiraIssueModel,
    MockTeamsMessageModel,
    SbomInventoryModel,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


class PostgresSecurityRepository(ISecurityPort):
    """PostgreSQL adapter for SBOM findings, API PAT telemetry, and inbound email quarantine."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_sbom_findings(
        self,
        *,
        service_name: str | None = None,
        package_name: str | None = None,
        reachable_only: bool = False,
    ) -> list[SbomFinding]:
        stmt = select(SbomInventoryModel).order_by(SbomInventoryModel.detected_at.desc())
        if service_name:
            stmt = stmt.where(SbomInventoryModel.service_name == service_name)
        if package_name:
            stmt = stmt.where(SbomInventoryModel.package_name == package_name)
        if reachable_only:
            stmt = stmt.where(SbomInventoryModel.is_reachable.is_(True))
        rows = (await self._session.execute(stmt)).scalars().all()
        return [SbomFinding.model_validate(r) for r in rows]

    async def list_pat_logs(
        self,
        *,
        anomalous_only: bool = False,
        token_id: str | None = None,
        limit: int = 100,
    ) -> list[ApiPatLog]:
        stmt = select(ApiPatLogModel).order_by(ApiPatLogModel.logged_at.desc())
        if anomalous_only:
            stmt = stmt.where(ApiPatLogModel.is_anomalous.is_(True))
        if token_id:
            stmt = stmt.where(ApiPatLogModel.token_id == token_id)
        rows = (await self._session.execute(stmt.limit(limit))).scalars().all()
        return [ApiPatLog.model_validate(r) for r in rows]

    async def list_inbound_emails(
        self,
        *,
        mailbox: str | None = None,
        limit: int = 50,
    ) -> list[InboundEmail]:
        stmt = select(InboundEmailModel).order_by(InboundEmailModel.received_at.desc())
        if mailbox:
            stmt = stmt.where(InboundEmailModel.mailbox == mailbox)
        rows = (await self._session.execute(stmt.limit(limit))).scalars().all()
        return [InboundEmail.model_validate(r) for r in rows]

    async def quarantine_email(
        self,
        message_id: str,
        *,
        reason: str | None = None,
    ) -> InboundEmail | None:
        del reason
        stmt = select(InboundEmailModel).where(InboundEmailModel.message_id == message_id)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        if row is None:
            return None
        row.quarantined = True
        row.status = "QUARANTINED"
        await self._session.commit()
        await self._session.refresh(row)
        return InboundEmail.model_validate(row)

    async def ingest_inbound_email(
        self,
        *,
        message_id: str,
        mailbox: str,
        sender: str,
        recipient: str,
        subject: str,
        body_text: str,
        has_prompt_injection: bool = False,
        quarantined: bool = False,
        status: str = "UNREAD",
        received_at: datetime | None = None,
    ) -> tuple[InboundEmail, bool]:
        stmt = select(InboundEmailModel).where(InboundEmailModel.message_id == message_id)
        existing = (await self._session.execute(stmt)).scalar_one_or_none()
        if existing is not None:
            return InboundEmail.model_validate(existing), False

        model = InboundEmailModel(
            id=uuid4(),
            message_id=message_id[:128],
            mailbox=mailbox[:48],
            sender=sender[:200],
            recipient=recipient[:200],
            subject=subject[:255],
            body_text=body_text,
            has_prompt_injection=has_prompt_injection,
            quarantined=quarantined,
            status=status[:32],
            received_at=received_at or _utcnow(),
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return InboundEmail.model_validate(model), True


class PostgresComplianceRepository(ICompliancePort):
    """PostgreSQL adapter for BSP circulars and product catalog lookups."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_circulars(
        self,
        *,
        status: str | None = None,
        category: str | None = None,
    ) -> list[BspCircular]:
        stmt = select(BspCircularModel).order_by(BspCircularModel.published_at.desc())
        if status:
            stmt = stmt.where(BspCircularModel.status == status)
        if category:
            stmt = stmt.where(BspCircularModel.category == category)
        rows = (await self._session.execute(stmt)).scalars().all()
        return [BspCircular.model_validate(r) for r in rows]

    async def get_circular(self, circular_number: str) -> BspCircular | None:
        stmt = select(BspCircularModel).where(BspCircularModel.circular_number == circular_number)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return BspCircular.model_validate(row) if row is not None else None

    async def list_products(self) -> list[Product]:
        stmt = select(MambuProductModel).order_by(MambuProductModel.product_code.asc())
        rows = (await self._session.execute(stmt)).scalars().all()
        return [Product.model_validate(r) for r in rows]


class PostgresEnterpriseToolsRepository(IEnterpriseToolsPort):
    """PostgreSQL adapter for mock Jira issues and Teams messages."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_jira_issues(
        self,
        *,
        status: str | None = None,
        project_key: str | None = None,
        limit: int = 50,
    ) -> list[JiraIssue]:
        stmt = select(MockJiraIssueModel).order_by(MockJiraIssueModel.created_at.desc())
        if status:
            stmt = stmt.where(MockJiraIssueModel.status == status)
        if project_key:
            stmt = stmt.where(MockJiraIssueModel.project_key == project_key)
        rows = (await self._session.execute(stmt.limit(limit))).scalars().all()
        return [JiraIssue.model_validate(r) for r in rows]

    async def create_jira_issue(
        self,
        *,
        project_key: str,
        summary: str,
        description: str,
        issue_type: str = "Task",
        priority: str = "Medium",
        assignee: str | None = None,
        labels: list[str] | None = None,
        dedupe_key: str | None = None,
    ) -> JiraIssue:
        now = _utcnow()
        suffix = (
            hashlib.sha256(dedupe_key.encode()).hexdigest()[:16] if dedupe_key else uuid4().hex[:6]
        )
        key = f"{project_key.upper()}-{suffix.upper()}"
        stmt = insert(MockJiraIssueModel).values(
            id=uuid4(),
            issue_key=key,
            project_key=project_key.upper(),
            summary=summary,
            description=description,
            issue_type=issue_type,
            priority=priority,
            status="OPEN",
            assignee=assignee,
            labels=labels or [],
            created_at=now,
            updated_at=now,
        )
        if dedupe_key:
            stmt = stmt.on_conflict_do_nothing(index_elements=[MockJiraIssueModel.issue_key])
        await self._session.execute(stmt)
        await self._session.commit()
        model = (
            await self._session.scalars(
                select(MockJiraIssueModel).where(MockJiraIssueModel.issue_key == key)
            )
        ).one()
        return JiraIssue.model_validate(model)

    async def list_teams_messages(
        self,
        *,
        channel_name: str | None = None,
        limit: int = 50,
    ) -> list[TeamsMessage]:
        stmt = select(MockTeamsMessageModel).order_by(MockTeamsMessageModel.posted_at.desc())
        if channel_name:
            stmt = stmt.where(MockTeamsMessageModel.channel_name == channel_name)
        rows = (await self._session.execute(stmt.limit(limit))).scalars().all()
        return [TeamsMessage.model_validate(r) for r in rows]

    async def post_teams_message(
        self,
        *,
        channel_name: str,
        sender: str,
        subject: str,
        body: str,
        severity: str = "INFO",
        metadata_json: dict[str, Any] | None = None,
    ) -> TeamsMessage:
        model = MockTeamsMessageModel(
            id=uuid4(),
            channel_name=channel_name,
            sender=sender,
            subject=subject,
            body=body,
            severity=severity.upper(),
            metadata_json=metadata_json or {},
            posted_at=_utcnow(),
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return TeamsMessage.model_validate(model)
