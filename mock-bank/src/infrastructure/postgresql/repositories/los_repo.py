from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.entities.lending import LoanApplication, LoanDocument
from core.interfaces.bank.i_bank_ports import ILoanPort
from infrastructure.postgresql.models.los_lending import LoanApplicationModel, LoanDocumentModel


def _try_uuid(raw: str) -> UUID | None:
    try:
        return UUID(raw)
    except ValueError:
        return None


class PostgresLoanRepository(ILoanPort):
    """PostgreSQL adapter for Loan Origination System (LOS) applications & documents."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list_applications(
        self,
        *,
        status: str | None = None,
        branch: str | None = None,
        limit: int = 50,
    ) -> list[LoanApplication]:
        stmt = select(LoanApplicationModel).order_by(LoanApplicationModel.submitted_at.desc())
        if status:
            stmt = stmt.where(LoanApplicationModel.status == status)
        if branch:
            stmt = stmt.where(LoanApplicationModel.branch == branch)
        rows = (await self._session.execute(stmt.limit(limit))).scalars().all()
        return [LoanApplication.model_validate(r) for r in rows]

    async def _find_app_model(self, app_id: str) -> LoanApplicationModel | None:
        uid = _try_uuid(app_id)
        if uid is not None:
            by_id = await self._session.get(LoanApplicationModel, uid)
            if by_id is not None:
                return by_id
        stmt = select(LoanApplicationModel).where(
            LoanApplicationModel.application_code == app_id
        )
        return (await self._session.execute(stmt)).scalar_one_or_none()

    async def get_application(self, app_id: str) -> LoanApplication | None:
        row = await self._find_app_model(app_id)
        return LoanApplication.model_validate(row) if row is not None else None

    async def list_documents(self, app_id: str) -> list[LoanDocument]:
        app = await self._find_app_model(app_id)
        if app is None:
            return []
        stmt = (
            select(LoanDocumentModel)
            .where(LoanDocumentModel.application_id == app.id)
            .order_by(LoanDocumentModel.uploaded_at.asc())
        )
        rows = (await self._session.execute(stmt)).scalars().all()
        return [LoanDocument.model_validate(r) for r in rows]

    async def get_document(self, app_id: str, doc_id: str) -> LoanDocument | None:
        app = await self._find_app_model(app_id)
        if app is None:
            return None
        uid = _try_uuid(doc_id)
        if uid is not None:
            stmt = select(LoanDocumentModel).where(
                LoanDocumentModel.application_id == app.id,
                LoanDocumentModel.id == uid,
            )
        else:
            stmt = select(LoanDocumentModel).where(
                LoanDocumentModel.application_id == app.id,
                LoanDocumentModel.filename == doc_id,
            )
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return LoanDocument.model_validate(row) if row is not None else None
