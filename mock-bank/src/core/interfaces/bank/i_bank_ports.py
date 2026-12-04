from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol, runtime_checkable
from uuid import UUID

from core.entities.lending import LoanApplication, LoanDocument
from core.entities.mambu import (
    Account,
    Client,
    CustomerAccount,
    Loan,
    OtpEvent,
    Product,
    Transaction,
)
from core.entities.ops import (
    ApiPatLog,
    BspCircular,
    InboundEmail,
    JiraIssue,
    SbomFinding,
    TeamsMessage,
)


@runtime_checkable
class ICoreBankingPort(Protocol):
    """Port for Mambu-style core banking clients, deposits, transactions, holds, loans, and OTP."""

    async def create_client(
        self,
        *,
        client_code: str,
        full_name: str,
        email: str,
        phone: str,
        city: str,
        branch: str,
        philsys_id_masked: str,
        kyc_status: str = "VERIFIED",
        risk_tier: str = "LOW",
    ) -> Client: ...

    async def get_client_by_code(self, client_code: str) -> Client | None: ...

    async def get_client_by_id(self, client_id: UUID) -> Client | None: ...

    async def create_deposit_account(
        self,
        *,
        account_number: str,
        client_code: str,
        product_code: str,
        initial_balance: Decimal = Decimal("0.00"),
        currency: str = "PHP",
        notice_hours: int | None = None,
    ) -> Account: ...

    async def get_account_by_number(self, account_number: str) -> Account | None: ...

    async def list_accounts(
        self,
        *,
        status: str | None = None,
        limit: int = 100,
    ) -> list[CustomerAccount]: ...

    async def get_account_baseline(self, account_number: str) -> dict[str, Any] | None: ...

    async def list_account_transactions(
        self,
        account_number: str,
        *,
        limit: int = 50,
    ) -> list[Transaction]: ...

    async def record_transaction(
        self,
        *,
        account_number: str,
        tx_type: str,
        channel: str,
        amount: Decimal,
        counterparty_name: str,
        counterparty_account: str,
        description: str,
        tx_ref: str | None = None,
        metadata_json: dict[str, Any] | None = None,
    ) -> Transaction: ...

    async def place_hold(
        self,
        *,
        account_number: str,
        hold_type: str,
        reason: str,
        hold_expires_at: datetime | None = None,
    ) -> Account: ...

    async def create_loan(
        self,
        *,
        loan_code: str,
        client_code: str,
        product_code: str,
        principal_amount: Decimal,
        interest_rate: Decimal,
        term_months: int,
    ) -> Loan: ...

    async def get_loan(self, loan_id: str) -> Loan | None: ...

    async def update_loan_status(self, loan_id: str, *, status: str) -> Loan: ...

    async def disburse_loan(self, loan_id: str, *, account_number: str | None = None) -> Loan: ...

    async def record_otp_event(
        self,
        *,
        client_code: str,
        channel: str,
        purpose: str,
        status: str,
        device_id: str,
        ip_address: str,
        ttl_seconds: int = 300,
    ) -> OtpEvent: ...


@runtime_checkable
class ILoanPort(Protocol):
    """Port for Loan Origination System (LOS) applications and documents."""

    async def list_applications(
        self,
        *,
        status: str | None = None,
        branch: str | None = None,
        limit: int = 50,
    ) -> list[LoanApplication]: ...

    async def get_application(self, app_id: str) -> LoanApplication | None: ...

    async def list_documents(self, app_id: str) -> list[LoanDocument]: ...

    async def get_document(self, app_id: str, doc_id: str) -> LoanDocument | None: ...


@runtime_checkable
class ISecurityPort(Protocol):
    """Port for SBOM vulnerabilities, API PAT telemetry, and inbound email quarantine."""

    async def list_sbom_findings(
        self,
        *,
        service_name: str | None = None,
        package_name: str | None = None,
        reachable_only: bool = False,
    ) -> list[SbomFinding]: ...

    async def list_pat_logs(
        self,
        *,
        anomalous_only: bool = False,
        token_id: str | None = None,
        limit: int = 100,
    ) -> list[ApiPatLog]: ...

    async def list_inbound_emails(
        self,
        *,
        mailbox: str | None = None,
        limit: int = 50,
    ) -> list[InboundEmail]: ...

    async def quarantine_email(
        self,
        message_id: str,
        *,
        reason: str | None = None,
    ) -> InboundEmail | None: ...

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
    ) -> tuple[InboundEmail, bool]: ...


@runtime_checkable
class ICompliancePort(Protocol):
    """Port for BSP regulatory circulars and product metadata."""

    async def list_circulars(
        self,
        *,
        status: str | None = None,
        category: str | None = None,
    ) -> list[BspCircular]: ...

    async def get_circular(self, circular_number: str) -> BspCircular | None: ...

    async def list_products(self) -> list[Product]: ...


@runtime_checkable
class IEnterpriseToolsPort(Protocol):
    """Port for Jira issue tracking and Microsoft Teams alerts."""

    async def list_jira_issues(
        self,
        *,
        status: str | None = None,
        project_key: str | None = None,
        limit: int = 50,
    ) -> list[JiraIssue]: ...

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
    ) -> JiraIssue: ...

    async def list_teams_messages(
        self,
        *,
        channel_name: str | None = None,
        limit: int = 50,
    ) -> list[TeamsMessage]: ...

    async def post_teams_message(
        self,
        *,
        channel_name: str,
        sender: str,
        subject: str,
        body: str,
        severity: str = "INFO",
        metadata_json: dict[str, Any] | None = None,
    ) -> TeamsMessage: ...
