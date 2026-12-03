from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status

from container.dependencies import get_artifact_store, get_loan_port
from core.entities.lending import LoanApplication, LoanDocument
from core.interfaces.bank.i_bank_ports import ILoanPort
from core.interfaces.storage.i_artifact_store import IArtifactStore

router = APIRouter(prefix="/los/api/v1", tags=["los"])


@router.get("/applications", response_model=list[LoanApplication])
async def list_applications(
    loan_port: Annotated[ILoanPort, Depends(get_loan_port)],
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    branch: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[LoanApplication]:
    return await loan_port.list_applications(status=status_filter, branch=branch, limit=limit)


@router.get("/applications/{app_id}", response_model=LoanApplication)
async def get_application(
    app_id: str,
    loan_port: Annotated[ILoanPort, Depends(get_loan_port)],
) -> LoanApplication:
    app = await loan_port.get_application(app_id)
    if app is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Loan application '{app_id}' not found.",
        )
    return app


@router.get("/applications/{app_id}/documents", response_model=list[LoanDocument])
async def list_application_documents(
    app_id: str,
    loan_port: Annotated[ILoanPort, Depends(get_loan_port)],
) -> list[LoanDocument]:
    app = await loan_port.get_application(app_id)
    if app is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Loan application '{app_id}' not found.",
        )
    return await loan_port.list_documents(app_id)


@router.get("/applications/{app_id}/documents/{doc_id}/download")
async def download_application_document(
    app_id: str,
    doc_id: str,
    loan_port: Annotated[ILoanPort, Depends(get_loan_port)],
    artifact_store: Annotated[IArtifactStore, Depends(get_artifact_store)],
) -> Response:
    doc = await loan_port.get_document(app_id, doc_id)
    if doc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Document '{doc_id}' not found for application '{app_id}'.",
        )
    try:
        payload = await artifact_store.get_bytes(doc.s3_key)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Artifact '{doc.s3_key}' not found in storage.",
        ) from exc
    return Response(
        content=payload,
        media_type=doc.content_type,
        headers={"Content-Disposition": f'attachment; filename="{doc.filename}"'},
    )
