from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from infrastructure.postgresql.base import Base

SCHEMA = "mock_mambu_core"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class MambuClientModel(Base):
    __tablename__ = "mambu_clients"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    client_code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160))
    email: Mapped[str] = mapped_column(String(200), unique=True)
    phone: Mapped[str] = mapped_column(String(32))
    city: Mapped[str] = mapped_column(String(80))
    branch: Mapped[str] = mapped_column(String(80), index=True)
    kyc_status: Mapped[str] = mapped_column(String(32), default="VERIFIED")
    risk_tier: Mapped[str] = mapped_column(String(24), default="LOW")
    philsys_id_masked: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MambuProductModel(Base):
    __tablename__ = "mambu_products"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    product_code: Mapped[str] = mapped_column(String(48), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    product_type: Mapped[str] = mapped_column(String(32))
    currency: Mapped[str] = mapped_column(String(3), default="PHP")
    interest_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    min_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2), default=Decimal("0.00"))
    term_months: Mapped[int | None] = mapped_column(Integer, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MambuAccountModel(Base):
    __tablename__ = "mambu_accounts"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    account_number: Mapped[str] = mapped_column(String(48), unique=True, index=True)
    account_last4: Mapped[str] = mapped_column(String(4), index=True)
    client_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.mambu_clients.id", ondelete="CASCADE"),
        index=True,
    )
    product_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.mambu_products.id", ondelete="RESTRICT"),
        index=True,
    )
    status: Mapped[str] = mapped_column(String(32), default="ACTIVE", index=True)
    currency: Mapped[str] = mapped_column(String(3), default="PHP")
    balance: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    avg_daily_balance_90d: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    notice_hours: Mapped[int | None] = mapped_column(Integer, nullable=True)
    hold_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    hold_expires_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class MambuTransactionModel(Base):
    __tablename__ = "mambu_transactions"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    tx_ref: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    account_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.mambu_accounts.id", ondelete="CASCADE"),
        index=True,
    )
    tx_type: Mapped[str] = mapped_column(String(16))
    channel: Mapped[str] = mapped_column(String(32), index=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3), default="PHP")
    counterparty_name: Mapped[str] = mapped_column(String(160))
    counterparty_account: Mapped[str] = mapped_column(String(64))
    description: Mapped[str] = mapped_column(Text)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


class AuthOtpEventModel(Base):
    __tablename__ = "auth_otp_events"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    client_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.mambu_clients.id", ondelete="CASCADE"),
        index=True,
    )
    channel: Mapped[str] = mapped_column(String(24))
    purpose: Mapped[str] = mapped_column(String(32))
    status: Mapped[str] = mapped_column(String(24))
    device_id: Mapped[str] = mapped_column(String(80))
    ip_address: Mapped[str] = mapped_column(String(45))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class MambuLoanModel(Base):
    __tablename__ = "mambu_loans"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    loan_code: Mapped[str] = mapped_column(String(48), unique=True, index=True)
    client_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.mambu_clients.id", ondelete="CASCADE"),
        index=True,
    )
    product_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.mambu_products.id", ondelete="RESTRICT"),
        index=True,
    )
    principal_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    outstanding_balance: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    interest_rate: Mapped[Decimal] = mapped_column(Numeric(7, 4))
    term_months: Mapped[int] = mapped_column(Integer)
    dpd_days: Mapped[int] = mapped_column(Integer, default=0)
    status: Mapped[str] = mapped_column(String(32), index=True)
    disbursed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    next_due_date: Mapped[datetime] = mapped_column(DateTime(timezone=True))
