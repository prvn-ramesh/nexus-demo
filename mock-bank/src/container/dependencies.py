from functools import lru_cache
from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import get_settings
from core.interfaces.bank.i_bank_ports import (
    ICompliancePort,
    ICoreBankingPort,
    IEnterpriseToolsPort,
    ILoanPort,
    ISecurityPort,
)
from core.interfaces.events.i_event_bus import IEventBus, InMemoryEventBus
from core.interfaces.governance.i_governance import (
    IApprovalRepository,
    IAuditRepository,
    IPiiMasker,
    IPolicyGate,
)
from core.interfaces.mail.i_mailbox_port import IMailboxPort
from core.interfaces.mcp.i_tool_broker import IToolBroker
from core.interfaces.storage.i_artifact_store import IArtifactStore
from domain.services.health_service import HealthService
from domain.services.pii_masker import PiiMasker
from domain.services.policy_gate import PolicyGate
from infrastructure.events.redis_streams_bus import RedisStreamsEventBus
from infrastructure.mail.mailpit_client import MailpitClient
from infrastructure.mcp.servers import build_mcp_broker
from infrastructure.postgresql.repositories.governance_repo import (
    PostgresApprovalRepository,
    PostgresAuditRepository,
)
from infrastructure.postgresql.repositories.los_repo import PostgresLoanRepository
from infrastructure.postgresql.repositories.mambu_repo import PostgresCoreBankingRepository
from infrastructure.postgresql.repositories.ops_repo import (
    PostgresComplianceRepository,
    PostgresEnterpriseToolsRepository,
    PostgresSecurityRepository,
)
from infrastructure.postgresql.session import get_db_session
from infrastructure.storage.s3_artifact_store import S3ArtifactStore


def get_health_service() -> HealthService:
    """Build HealthService with current settings."""
    return HealthService(settings=get_settings())


def get_artifact_store() -> IArtifactStore:
    """Build S3/MinIO artifact store wired from settings."""
    return S3ArtifactStore(settings=get_settings())


def get_mailbox_port() -> IMailboxPort:
    """Build Mailpit SMTP/API client wired from settings."""
    return MailpitClient(settings=get_settings())


@lru_cache
def _singleton_event_bus(backend: str, redis_url: str, max_retries: int) -> IEventBus:
    if backend == "memory":
        return InMemoryEventBus()
    if backend == "redis_streams":
        return RedisStreamsEventBus(redis_url=redis_url, max_retries=max_retries)
    raise ValueError(f"Unsupported event_bus_backend: {backend!r}")


def get_event_bus() -> IEventBus:
    """Return the configured event bus instance."""
    cfg = get_settings()
    return _singleton_event_bus(
        cfg.event_bus_backend,
        cfg.redis_url,
        cfg.stream_max_retries,
    )


@lru_cache
def _singleton_pii_masker() -> PiiMasker:
    return PiiMasker()


def get_pii_masker() -> IPiiMasker:
    """Return the RA 10173 PII masker."""
    return _singleton_pii_masker()


def get_core_banking_port(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ICoreBankingPort:
    return PostgresCoreBankingRepository(session)


def get_loan_port(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ILoanPort:
    return PostgresLoanRepository(session)


def get_security_port(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ISecurityPort:
    return PostgresSecurityRepository(session)


def get_compliance_port(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> ICompliancePort:
    return PostgresComplianceRepository(session)


def get_enterprise_tools_port(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> IEnterpriseToolsPort:
    return PostgresEnterpriseToolsRepository(session)


def get_approval_repo(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> IApprovalRepository:
    return PostgresApprovalRepository(session)


def get_audit_repo(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> IAuditRepository:
    return PostgresAuditRepository(session)


def get_policy_gate(
    approval_repo: Annotated[IApprovalRepository, Depends(get_approval_repo)],
) -> IPolicyGate:
    return PolicyGate(approval_repo=approval_repo)


def get_tool_broker(
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
    loan_port: Annotated[ILoanPort, Depends(get_loan_port)],
    security_port: Annotated[ISecurityPort, Depends(get_security_port)],
    compliance_port: Annotated[ICompliancePort, Depends(get_compliance_port)],
    enterprise_tools: Annotated[IEnterpriseToolsPort, Depends(get_enterprise_tools_port)],
    artifact_store: Annotated[IArtifactStore, Depends(get_artifact_store)],
    mailbox_port: Annotated[IMailboxPort, Depends(get_mailbox_port)],
    approval_repo: Annotated[IApprovalRepository, Depends(get_approval_repo)],
    audit_repo: Annotated[IAuditRepository, Depends(get_audit_repo)],
    policy_gate: Annotated[IPolicyGate, Depends(get_policy_gate)],
    pii_masker: Annotated[IPiiMasker, Depends(get_pii_masker)],
    event_bus: Annotated[IEventBus, Depends(get_event_bus)],
) -> IToolBroker:
    return build_mcp_broker(
        core_banking=core_banking,
        loan_port=loan_port,
        security_port=security_port,
        compliance_port=compliance_port,
        enterprise_tools=enterprise_tools,
        artifact_store=artifact_store,
        mailbox_port=mailbox_port,
        approval_repo=approval_repo,
        audit_repo=audit_repo,
        policy_gate=policy_gate,
        pii_masker=pii_masker,
        event_bus=event_bus,
    )
