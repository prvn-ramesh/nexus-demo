from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class _EntityBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class Client(_EntityBase):
    id: UUID
    client_code: str
    full_name: str
    email: str
    phone: str
    city: str
    branch: str
    kyc_status: str
    risk_tier: str
    philsys_id_masked: str
    created_at: datetime


class Product(_EntityBase):
    id: UUID
    product_code: str
    name: str
    product_type: str
    currency: str = "PHP"
    interest_rate: Decimal
    min_balance: Decimal = Decimal("0.00")
    term_months: int | None = None
    is_active: bool = True
    created_at: datetime


class Account(_EntityBase):
    id: UUID
    account_number: str
    account_last4: str
    client_id: UUID
    product_id: UUID
    status: str
    currency: str = "PHP"
    balance: Decimal
    avg_daily_balance_90d: Decimal
    notice_hours: int | None = None
    hold_reason: str | None = None
    hold_expires_at: datetime | None = None
    opened_at: datetime
    updated_at: datetime


class CustomerAccount(Account):
    client_name: str


class Transaction(_EntityBase):
    id: UUID
    tx_ref: str
    account_id: UUID
    tx_type: str
    channel: str
    amount: Decimal
    currency: str = "PHP"
    counterparty_name: str
    counterparty_account: str
    description: str
    balance_after: Decimal
    occurred_at: datetime
    metadata_json: dict[str, Any] = Field(default_factory=dict)


class OtpEvent(_EntityBase):
    id: UUID
    client_id: UUID
    channel: str
    purpose: str
    status: str
    device_id: str
    ip_address: str
    created_at: datetime
    expires_at: datetime


class Loan(_EntityBase):
    id: UUID
    loan_code: str
    client_id: UUID
    product_id: UUID
    principal_amount: Decimal
    outstanding_balance: Decimal
    interest_rate: Decimal
    term_months: int
    dpd_days: int = 0
    status: str
    disbursed_at: datetime
    next_due_date: datetime
