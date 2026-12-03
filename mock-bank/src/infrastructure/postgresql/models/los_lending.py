from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from infrastructure.postgresql.base import Base

SCHEMA = "mock_los_lending"


def _utcnow() -> datetime:
    return datetime.now(UTC)


class LoanApplicationModel(Base):
    __tablename__ = "loan_applications"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    application_code: Mapped[str] = mapped_column(String(32), unique=True, index=True)
    client_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey("mock_mambu_core.mambu_clients.id", ondelete="CASCADE"),
        index=True,
    )
    applicant_name: Mapped[str] = mapped_column(String(160))
    branch: Mapped[str] = mapped_column(String(80), index=True)
    loan_purpose: Mapped[str] = mapped_column(String(160))
    requested_amount: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    currency: Mapped[str] = mapped_column(String(3), default="PHP")
    term_months: Mapped[int] = mapped_column(Integer)
    monthly_income: Mapped[Decimal] = mapped_column(Numeric(18, 2))
    credit_score: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(32), index=True)
    blocker_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    assigned_officer: Mapped[str | None] = mapped_column(String(120), nullable=True)
    submitted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)


class LoanDocumentModel(Base):
    __tablename__ = "loan_documents"
    __table_args__ = {"schema": SCHEMA}

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    application_id: Mapped[UUID] = mapped_column(
        Uuid,
        ForeignKey(f"{SCHEMA}.loan_applications.id", ondelete="CASCADE"),
        index=True,
    )
    doc_type: Mapped[str] = mapped_column(String(32))
    filename: Mapped[str] = mapped_column(String(160))
    s3_key: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(80), default="application/pdf")
    ocr_quality: Mapped[str] = mapped_column(String(24))
    verified: Mapped[bool] = mapped_column(Boolean, default=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_utcnow)
