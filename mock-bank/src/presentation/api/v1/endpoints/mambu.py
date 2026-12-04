from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from container.dependencies import (
    get_audit_repo,
    get_core_banking_port,
    get_event_bus,
    get_pii_masker,
    get_policy_gate,
)
from core.entities.mambu import Account, Client, CustomerAccount, Loan, OtpEvent, Transaction
from core.interfaces.bank.i_bank_ports import ICoreBankingPort
from core.interfaces.events.i_event_bus import DomainEvent, IEventBus
from core.interfaces.governance.i_governance import (
    IAuditRepository,
    IPiiMasker,
    IPolicyGate,
)

router = APIRouter(prefix="/mambu/api/v2", tags=["mambu"])


class CreateClientRequest(BaseModel):
    client_code: str
    full_name: str
    email: str
    phone: str
    city: str
    branch: str
    philsys_id_masked: str
    kyc_status: str = "VERIFIED"
    risk_tier: str = "LOW"


class CreateDepositRequest(BaseModel):
    account_number: str
    client_code: str
    product_code: str
    initial_balance: Decimal = Decimal("0.00")
    currency: str = "PHP"
    notice_hours: int | None = None


class PostTransactionRequest(BaseModel):
    tx_type: str
    channel: str
    amount: Decimal
    counterparty_name: str
    counterparty_account: str
    description: str
    tx_ref: str | None = None
    metadata_json: dict[str, Any] = Field(default_factory=dict)
    actor: str = "mambu-api"
    correlation_id: str = ""


class PlaceHoldRequest(BaseModel):
    hold_type: str
    reason: str
    actor: str = "system"
    approval_code: str | None = None
    correlation_id: str = ""


class CreateLoanRequest(BaseModel):
    loan_code: str
    client_code: str
    product_code: str
    principal_amount: Decimal
    interest_rate: Decimal
    term_months: int


class DecideLoanRequest(BaseModel):
    decision: str
    actor: str = "system"
    approval_code: str | None = None
    correlation_id: str = ""


class DisburseLoanRequest(BaseModel):
    account_number: str | None = None
    actor: str = "mambu-api"
    correlation_id: str = ""


class RecordOtpEventRequest(BaseModel):
    client_code: str
    channel: str
    purpose: str
    status: str = "SENT"
    device_id: str
    ip_address: str
    ttl_seconds: int = 300
    correlation_id: str = ""


def _map_domain_error(exc: Exception) -> HTTPException:
    if isinstance(exc, LookupError):
        return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    return HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))


@router.post("/clients", response_model=Client, status_code=status.HTTP_201_CREATED)
async def create_client(
    body: CreateClientRequest,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
) -> Client:
    try:
        return await core_banking.create_client(**body.model_dump())
    except (LookupError, ValueError, PermissionError) as exc:
        raise _map_domain_error(exc) from exc


@router.get("/clients/{client_code}", response_model=Client)
async def get_client(
    client_code: str,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
) -> Client:
    client = await core_banking.get_client_by_code(client_code)
    if client is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Client '{client_code}' not found.",
        )
    return client


@router.get("/deposits", response_model=list[CustomerAccount])
async def list_deposit_accounts(
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[CustomerAccount]:
    return await core_banking.list_accounts(status=status_filter, limit=limit)


@router.post("/deposits", response_model=Account, status_code=status.HTTP_201_CREATED)
async def create_deposit_account(
    body: CreateDepositRequest,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
) -> Account:
    try:
        return await core_banking.create_deposit_account(**body.model_dump())
    except (LookupError, ValueError, PermissionError) as exc:
        raise _map_domain_error(exc) from exc


@router.get("/deposits/{account_number}", response_model=Account)
async def get_deposit_account(
    account_number: str,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
) -> Account:
    account = await core_banking.get_account_by_number(account_number)
    if account is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Account '{account_number}' not found.",
        )
    return account


@router.get("/deposits/{account_number}/baseline")
async def get_deposit_account_baseline(
    account_number: str,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
) -> dict[str, Any]:
    baseline = await core_banking.get_account_baseline(account_number)
    if baseline is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Account '{account_number}' not found.",
        )
    return baseline


@router.get("/deposits/{account_number}/transactions", response_model=list[Transaction])
async def list_deposit_transactions(
    account_number: str,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[Transaction]:
    try:
        return await core_banking.list_account_transactions(account_number, limit=limit)
    except (LookupError, ValueError, PermissionError) as exc:
        raise _map_domain_error(exc) from exc


@router.post(
    "/deposits/{account_number}/transactions",
    response_model=Transaction,
    status_code=status.HTTP_201_CREATED,
)
async def post_deposit_transaction(
    account_number: str,
    body: PostTransactionRequest,
    response: Response,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
    event_bus: Annotated[IEventBus, Depends(get_event_bus)],
    audit_repo: Annotated[IAuditRepository, Depends(get_audit_repo)],
    pii_masker: Annotated[IPiiMasker, Depends(get_pii_masker)],
) -> Transaction:
    try:
        tx = await core_banking.record_transaction(
            account_number=account_number,
            tx_type=body.tx_type,
            channel=body.channel,
            amount=body.amount,
            counterparty_name=body.counterparty_name,
            counterparty_account=body.counterparty_account,
            description=body.description,
            tx_ref=body.tx_ref,
            metadata_json=body.metadata_json,
        )
    except (LookupError, ValueError, PermissionError) as exc:
        raise _map_domain_error(exc) from exc

    corr_id = body.correlation_id or str(uuid4())
    message_id = await event_bus.publish(
        "bank.tx.events",
        DomainEvent(
            stream="bank.tx.events",
            event_type="TX_POSTED",
            correlation_id=corr_id,
            payload={
                "tx_ref": tx.tx_ref,
                "account_number": account_number,
                "tx_type": tx.tx_type,
                "channel": tx.channel,
                "amount": str(tx.amount),
                "currency": tx.currency,
                "balance_after": str(tx.balance_after),
                "counterparty_account": pii_masker.mask_text(tx.counterparty_account),
            },
        ),
    )
    await audit_repo.append_event(
        event_type="MAMBU_TX_POSTED",
        actor=body.actor,
        subject_ref=account_number,
        policy_name="Autonomous Standard Operation",
        outcome="ALLOWED",
        details=pii_masker.mask_payload(
            {
                "tx_ref": tx.tx_ref,
                "tx_type": tx.tx_type,
                "amount": str(tx.amount),
                "balance_after": str(tx.balance_after),
            }
        ),
        correlation_id=corr_id,
    )
    response.headers["X-Event-Stream"] = "bank.tx.events"
    response.headers["X-Event-ID"] = message_id
    response.headers["X-Event-Backend"] = event_bus.backend
    return tx


@router.post("/deposits/{account_number}/holds", response_model=Account)
async def place_account_hold(
    account_number: str,
    body: PlaceHoldRequest,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
    policy_gate: Annotated[IPolicyGate, Depends(get_policy_gate)],
    audit_repo: Annotated[IAuditRepository, Depends(get_audit_repo)],
    pii_masker: Annotated[IPiiMasker, Depends(get_pii_masker)],
) -> Account:
    hold_type = body.hold_type.strip().upper()
    if hold_type not in {"WATCHLIST", "AFASA_HOLD_30D"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="hold_type must be WATCHLIST or AFASA_HOLD_30D.",
        )

    corr_id = body.correlation_id or str(uuid4())
    hold_expires_at: datetime | None = None
    policy_name = "Autonomous Watchlist Flag"

    if hold_type == "AFASA_HOLD_30D":
        decision = await policy_gate.evaluate(
            action_type="AFASA_HOLD_30D",
            target_ref=account_number,
            actor=body.actor,
            approval_code=body.approval_code,
        )
        policy_name = decision.policy_name
        if not decision.allowed:
            await audit_repo.append_event(
                event_type="AFASA_HOLD_30D",
                actor=body.actor,
                subject_ref=account_number,
                policy_name=policy_name,
                outcome="DENIED",
                details=pii_masker.mask_payload({"reason": decision.reason}),
                correlation_id=corr_id,
            )
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=decision.reason)
        hold_expires_at = datetime.now(UTC) + timedelta(days=30)

    try:
        updated = await core_banking.place_hold(
            account_number=account_number,
            hold_type=hold_type,
            reason=body.reason,
            hold_expires_at=hold_expires_at,
        )
    except (LookupError, ValueError, PermissionError) as exc:
        raise _map_domain_error(exc) from exc

    await audit_repo.append_event(
        event_type=hold_type,
        actor=body.actor,
        subject_ref=account_number,
        policy_name=policy_name,
        outcome="ALLOWED",
        details=pii_masker.mask_payload(
            {
                "hold_type": hold_type,
                "approval_code": body.approval_code,
                "hold_expires_at": (
                    updated.hold_expires_at.isoformat() if updated.hold_expires_at else None
                ),
            }
        ),
        correlation_id=corr_id,
    )
    return updated


@router.post("/loans", response_model=Loan, status_code=status.HTTP_201_CREATED)
async def create_loan(
    body: CreateLoanRequest,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
) -> Loan:
    try:
        return await core_banking.create_loan(**body.model_dump())
    except (LookupError, ValueError, PermissionError) as exc:
        raise _map_domain_error(exc) from exc


@router.get("/loans/{loan_id}", response_model=Loan)
async def get_loan(
    loan_id: str,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
) -> Loan:
    loan = await core_banking.get_loan(loan_id)
    if loan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Loan '{loan_id}' not found.",
        )
    return loan


@router.post("/loans/{loan_id}/decide", response_model=Loan)
async def decide_loan(
    loan_id: str,
    body: DecideLoanRequest,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
    policy_gate: Annotated[IPolicyGate, Depends(get_policy_gate)],
    audit_repo: Annotated[IAuditRepository, Depends(get_audit_repo)],
    pii_masker: Annotated[IPiiMasker, Depends(get_pii_masker)],
) -> Loan:
    loan = await core_banking.get_loan(loan_id)
    if loan is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Loan '{loan_id}' not found.",
        )
    target_status = body.decision.strip().upper()
    if target_status not in {"APPROVED", "REJECTED"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="decision must be APPROVED or REJECTED.",
        )

    corr_id = body.correlation_id or str(uuid4())
    decision = await policy_gate.evaluate(
        action_type="LOAN_DECISION",
        target_ref=loan.loan_code,
        actor=body.actor,
        approval_code=body.approval_code,
    )
    if not decision.allowed:
        await audit_repo.append_event(
            event_type="LOAN_DECISION",
            actor=body.actor,
            subject_ref=loan.loan_code,
            policy_name=decision.policy_name,
            outcome="DENIED",
            details=pii_masker.mask_payload({"reason": decision.reason}),
            correlation_id=corr_id,
        )
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=decision.reason)

    updated = await core_banking.update_loan_status(loan.loan_code, status=target_status)
    await audit_repo.append_event(
        event_type="LOAN_DECISION",
        actor=body.actor,
        subject_ref=loan.loan_code,
        policy_name=decision.policy_name,
        outcome="ALLOWED",
        details={"decision": target_status, "approval_code": decision.approval_code},
        correlation_id=corr_id,
    )
    return updated


@router.post("/loans/{loan_id}/disbursements", response_model=Loan)
async def disburse_loan(
    loan_id: str,
    body: DisburseLoanRequest,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
    event_bus: Annotated[IEventBus, Depends(get_event_bus)],
    audit_repo: Annotated[IAuditRepository, Depends(get_audit_repo)],
) -> Loan:
    try:
        loan = await core_banking.disburse_loan(loan_id, account_number=body.account_number)
    except (LookupError, ValueError, PermissionError) as exc:
        raise _map_domain_error(exc) from exc

    corr_id = body.correlation_id or str(uuid4())
    if body.account_number:
        await event_bus.publish(
            "bank.tx.events",
            DomainEvent(
                stream="bank.tx.events",
                event_type="LOAN_DISBURSED",
                correlation_id=corr_id,
                payload={
                    "loan_code": loan.loan_code,
                    "account_number": body.account_number,
                    "amount": str(loan.principal_amount),
                },
            ),
        )
    await audit_repo.append_event(
        event_type="LOAN_DISBURSEMENT",
        actor=body.actor,
        subject_ref=loan.loan_code,
        policy_name="Approved Loan Disbursement",
        outcome="ALLOWED",
        details={"account_number": body.account_number, "amount": str(loan.principal_amount)},
        correlation_id=corr_id,
    )
    return loan


@router.post("/auth/otp-events", response_model=OtpEvent, status_code=status.HTTP_201_CREATED)
async def record_otp_event(
    body: RecordOtpEventRequest,
    response: Response,
    core_banking: Annotated[ICoreBankingPort, Depends(get_core_banking_port)],
    event_bus: Annotated[IEventBus, Depends(get_event_bus)],
) -> OtpEvent:
    try:
        otp = await core_banking.record_otp_event(
            client_code=body.client_code,
            channel=body.channel,
            purpose=body.purpose,
            status=body.status,
            device_id=body.device_id,
            ip_address=body.ip_address,
            ttl_seconds=body.ttl_seconds,
        )
    except (LookupError, ValueError, PermissionError) as exc:
        raise _map_domain_error(exc) from exc

    message_id = await event_bus.publish(
        "bank.otp.events",
        DomainEvent(
            stream="bank.otp.events",
            event_type="OTP_EVENT_RECORDED",
            correlation_id=body.correlation_id or str(uuid4()),
            payload={
                "otp_id": str(otp.id),
                "client_code": body.client_code,
                "channel": otp.channel,
                "purpose": otp.purpose,
                "status": otp.status,
                "device_id": otp.device_id,
            },
        ),
    )
    response.headers["X-Event-Stream"] = "bank.otp.events"
    response.headers["X-Event-ID"] = message_id
    response.headers["X-Event-Backend"] = event_bus.backend
    return otp
