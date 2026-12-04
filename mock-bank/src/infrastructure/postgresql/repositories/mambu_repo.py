from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.entities.mambu import Account, Client, CustomerAccount, Loan, OtpEvent, Transaction
from core.interfaces.bank.i_bank_ports import ICoreBankingPort
from infrastructure.postgresql.models.mambu_core import (
    AuthOtpEventModel,
    MambuAccountModel,
    MambuClientModel,
    MambuLoanModel,
    MambuProductModel,
    MambuTransactionModel,
)


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _try_uuid(raw: str) -> UUID | None:
    try:
        return UUID(raw)
    except ValueError:
        return None


class PostgresCoreBankingRepository(ICoreBankingPort):
    """PostgreSQL adapter for Mambu core banking operations."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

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
    ) -> Client:
        model = MambuClientModel(
            id=uuid4(),
            client_code=client_code,
            full_name=full_name,
            email=email,
            phone=phone,
            city=city,
            branch=branch,
            kyc_status=kyc_status,
            risk_tier=risk_tier,
            philsys_id_masked=philsys_id_masked,
            created_at=_utcnow(),
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return Client.model_validate(model)

    async def get_client_by_code(self, client_code: str) -> Client | None:
        stmt = select(MambuClientModel).where(MambuClientModel.client_code == client_code)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return Client.model_validate(row) if row is not None else None

    async def get_client_by_id(self, client_id: UUID) -> Client | None:
        row = await self._session.get(MambuClientModel, client_id)
        return Client.model_validate(row) if row is not None else None

    async def create_deposit_account(
        self,
        *,
        account_number: str,
        client_code: str,
        product_code: str,
        initial_balance: Decimal = Decimal("0.00"),
        currency: str = "PHP",
        notice_hours: int | None = None,
    ) -> Account:
        client = (
            await self._session.execute(
                select(MambuClientModel).where(MambuClientModel.client_code == client_code)
            )
        ).scalar_one_or_none()
        if client is None:
            raise LookupError(f"Client '{client_code}' not found.")

        product = (
            await self._session.execute(
                select(MambuProductModel).where(MambuProductModel.product_code == product_code)
            )
        ).scalar_one_or_none()
        if product is None:
            raise LookupError(f"Product '{product_code}' not found.")

        now = _utcnow()
        digits_only = "".join(ch for ch in account_number if ch.isdigit())
        last4 = digits_only[-4:] if len(digits_only) >= 4 else account_number[-4:]
        model = MambuAccountModel(
            id=uuid4(),
            account_number=account_number,
            account_last4=last4.zfill(4),
            client_id=client.id,
            product_id=product.id,
            status="ACTIVE",
            currency=currency,
            balance=initial_balance,
            avg_daily_balance_90d=initial_balance,
            notice_hours=notice_hours,
            hold_reason=None,
            hold_expires_at=None,
            opened_at=now,
            updated_at=now,
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return Account.model_validate(model)

    async def get_account_by_number(self, account_number: str) -> Account | None:
        stmt = select(MambuAccountModel).where(MambuAccountModel.account_number == account_number)
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return Account.model_validate(row) if row is not None else None

    async def list_accounts(
        self,
        *,
        status: str | None = None,
        limit: int = 100,
    ) -> list[CustomerAccount]:
        stmt = select(MambuAccountModel, MambuClientModel.full_name).join(
            MambuClientModel, MambuClientModel.id == MambuAccountModel.client_id
        )
        if status is not None:
            stmt = stmt.where(MambuAccountModel.status == status.strip().upper())
        stmt = stmt.order_by(MambuAccountModel.account_number.asc()).limit(limit)
        rows = (await self._session.execute(stmt)).all()
        return [
            CustomerAccount(**Account.model_validate(account).model_dump(), client_name=name)
            for account, name in rows
        ]

    async def get_account_baseline(self, account_number: str) -> dict[str, Any] | None:
        account = await self.get_account_by_number(account_number)
        if account is None:
            return None
        client = await self.get_client_by_id(account.client_id)
        return {
            "account_number": account.account_number,
            "account_last4": account.account_last4,
            "status": account.status,
            "currency": account.currency,
            "balance": str(account.balance),
            "avg_daily_balance_90d": str(account.avg_daily_balance_90d),
            "notice_hours": account.notice_hours,
            "hold_reason": account.hold_reason,
            "hold_expires_at": (
                account.hold_expires_at.isoformat() if account.hold_expires_at else None
            ),
            "client_code": client.client_code if client else None,
            "client_name": client.full_name if client else None,
            "client_email": client.email if client else None,
            "client_phone": client.phone if client else None,
            "kyc_status": client.kyc_status if client else None,
            "risk_tier": client.risk_tier if client else None,
        }

    async def list_account_transactions(
        self,
        account_number: str,
        *,
        limit: int = 50,
    ) -> list[Transaction]:
        account = await self.get_account_by_number(account_number)
        if account is None:
            raise LookupError(f"Account '{account_number}' not found.")
        stmt = (
            select(MambuTransactionModel)
            .where(MambuTransactionModel.account_id == account.id)
            .order_by(MambuTransactionModel.occurred_at.desc())
            .limit(limit)
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [Transaction.model_validate(r) for r in rows]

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
    ) -> Transaction:
        normalized_type = tx_type.strip().upper()
        if normalized_type not in {"CREDIT", "DEBIT"}:
            raise ValueError(f"Unsupported tx_type '{tx_type}'. Must be CREDIT or DEBIT.")
        if amount <= Decimal("0"):
            raise ValueError("Transaction amount must be positive.")

        stmt = (
            select(MambuAccountModel)
            .where(MambuAccountModel.account_number == account_number)
            .with_for_update()
        )
        account = (await self._session.execute(stmt)).scalar_one_or_none()
        if account is None:
            raise LookupError(f"Account '{account_number}' not found.")

        if normalized_type == "DEBIT":
            if account.status in {"FROZEN", "AFASA_HOLD_30D"}:
                raise ValueError(f"Account '{account_number}' is frozen ({account.status}).")
            if account.balance < amount:
                raise ValueError(f"Insufficient balance on '{account_number}'.")
            new_balance = (account.balance - amount).quantize(Decimal("0.01"))
        else:
            new_balance = (account.balance + amount).quantize(Decimal("0.01"))

        now = _utcnow()
        account.balance = new_balance
        account.updated_at = now

        tx = MambuTransactionModel(
            id=uuid4(),
            tx_ref=tx_ref or f"TX-{uuid4().hex[:12].upper()}",
            account_id=account.id,
            tx_type=normalized_type,
            channel=channel.strip().upper(),
            amount=amount.quantize(Decimal("0.01")),
            currency=account.currency,
            counterparty_name=counterparty_name,
            counterparty_account=counterparty_account,
            description=description,
            balance_after=new_balance,
            occurred_at=now,
            metadata_json=metadata_json or {},
        )
        self._session.add(tx)
        await self._session.commit()
        await self._session.refresh(tx)
        return Transaction.model_validate(tx)

    async def place_hold(
        self,
        *,
        account_number: str,
        hold_type: str,
        reason: str,
        hold_expires_at: datetime | None = None,
    ) -> Account:
        stmt = (
            select(MambuAccountModel)
            .where(MambuAccountModel.account_number == account_number)
            .with_for_update()
        )
        account = (await self._session.execute(stmt)).scalar_one_or_none()
        if account is None:
            raise LookupError(f"Account '{account_number}' not found.")

        normalized_hold = hold_type.strip().upper()
        account.status = normalized_hold
        account.hold_reason = reason
        account.hold_expires_at = hold_expires_at
        account.updated_at = _utcnow()
        await self._session.commit()
        await self._session.refresh(account)
        return Account.model_validate(account)

    async def create_loan(
        self,
        *,
        loan_code: str,
        client_code: str,
        product_code: str,
        principal_amount: Decimal,
        interest_rate: Decimal,
        term_months: int,
    ) -> Loan:
        client = (
            await self._session.execute(
                select(MambuClientModel).where(MambuClientModel.client_code == client_code)
            )
        ).scalar_one_or_none()
        if client is None:
            raise LookupError(f"Client '{client_code}' not found.")

        product = (
            await self._session.execute(
                select(MambuProductModel).where(MambuProductModel.product_code == product_code)
            )
        ).scalar_one_or_none()
        if product is None:
            raise LookupError(f"Product '{product_code}' not found.")

        now = _utcnow()
        model = MambuLoanModel(
            id=uuid4(),
            loan_code=loan_code,
            client_id=client.id,
            product_id=product.id,
            principal_amount=principal_amount,
            outstanding_balance=principal_amount,
            interest_rate=interest_rate,
            term_months=term_months,
            dpd_days=0,
            status="PENDING_APPROVAL",
            disbursed_at=now,
            next_due_date=now + timedelta(days=30),
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return Loan.model_validate(model)

    async def _find_loan_model(self, loan_id: str) -> MambuLoanModel | None:
        uid = _try_uuid(loan_id)
        if uid is not None:
            by_id = await self._session.get(MambuLoanModel, uid)
            if by_id is not None:
                return by_id
        stmt = select(MambuLoanModel).where(MambuLoanModel.loan_code == loan_id)
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_loan(self, loan_id: str) -> Loan | None:
        row = await self._find_loan_model(loan_id)
        return Loan.model_validate(row) if row is not None else None

    async def update_loan_status(self, loan_id: str, *, status: str) -> Loan:
        row = await self._find_loan_model(loan_id)
        if row is None:
            raise LookupError(f"Loan '{loan_id}' not found.")
        row.status = status.strip().upper()
        await self._session.commit()
        await self._session.refresh(row)
        return Loan.model_validate(row)

    async def disburse_loan(self, loan_id: str, *, account_number: str | None = None) -> Loan:
        row = await self._find_loan_model(loan_id)
        if row is None:
            raise LookupError(f"Loan '{loan_id}' not found.")
        if row.status not in {"APPROVED", "ACTIVE"}:
            raise ValueError(f"Loan '{row.loan_code}' must be APPROVED before disbursement.")
        now = _utcnow()
        row.status = "ACTIVE"
        row.disbursed_at = now
        row.next_due_date = now + timedelta(days=30)
        await self._session.commit()
        await self._session.refresh(row)
        if account_number:
            await self.record_transaction(
                account_number=account_number,
                tx_type="CREDIT",
                channel="INTERNAL_SWEEP",
                amount=row.principal_amount,
                counterparty_name="UnoBank Loan Disbursement",
                counterparty_account=row.loan_code,
                description=f"Disbursement for loan {row.loan_code}",
            )
        return Loan.model_validate(row)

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
    ) -> OtpEvent:
        client = (
            await self._session.execute(
                select(MambuClientModel).where(MambuClientModel.client_code == client_code)
            )
        ).scalar_one_or_none()
        if client is None:
            raise LookupError(f"Client '{client_code}' not found.")

        now = _utcnow()
        model = AuthOtpEventModel(
            id=uuid4(),
            client_id=client.id,
            channel=channel.strip().upper(),
            purpose=purpose.strip().upper(),
            status=status.strip().upper(),
            device_id=device_id,
            ip_address=ip_address,
            created_at=now,
            expires_at=now + timedelta(seconds=ttl_seconds),
        )
        self._session.add(model)
        await self._session.commit()
        await self._session.refresh(model)
        return OtpEvent.model_validate(model)
