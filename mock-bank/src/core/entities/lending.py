from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class _EntityBase(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class LoanApplication(_EntityBase):
    id: UUID
    application_code: str
    client_id: UUID
    applicant_name: str
    branch: str
    loan_purpose: str
    requested_amount: Decimal
    currency: str = "PHP"
    term_months: int
    monthly_income: Decimal
    credit_score: int
    status: str
    blocker_reason: str | None = None
    assigned_officer: str | None = None
    submitted_at: datetime
    updated_at: datetime


class LoanDocument(_EntityBase):
    id: UUID
    application_id: UUID
    doc_type: str
    filename: str
    s3_key: str
    content_type: str = "application/pdf"
    ocr_quality: str
    verified: bool = False
    uploaded_at: datetime
