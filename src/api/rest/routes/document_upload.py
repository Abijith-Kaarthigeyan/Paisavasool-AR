from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile

from src.api.rest.dependencies import get_document_upload_service
from src.core.exceptions.business_exceptions import ValidationException
from src.core.security.dependencies import require_roles
from src.core.services.document_upload_service import DocumentUploadService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.document_upload import (
    DocumentUploadConfirmRequest,
    DocumentUploadIngestResponse,
    DocumentUploadSessionResponse,
)

MAX_UPLOAD_SIZE_BYTES = 50 * 1024 * 1024

router = APIRouter(prefix="/document-upload", tags=["Unified Document Upload"])


@router.post(
    "",
    response_model=DocumentUploadIngestResponse,
    summary="Upload PDF or ZIP for classification",
)
async def upload_documents(
    file: UploadFile = File(...),
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_ASSOCIATE])),
    document_upload_service: DocumentUploadService = Depends(
        get_document_upload_service
    ),
):
    """Ingests a PDF or ZIP archive, extracts text, and classifies each document."""
    if not file.filename:
        raise ValidationException("File name is required.")

    lower_name = file.filename.lower()
    if not (lower_name.endswith(".pdf") or lower_name.endswith(".zip")):
        raise ValidationException("Only PDF and ZIP files are supported.")

    file_bytes = await file.read()
    if len(file_bytes) > MAX_UPLOAD_SIZE_BYTES:
        raise ValidationException("File size exceeds the 50MB limit.")

    return await document_upload_service.ingest(
        file_name=file.filename,
        file_bytes=file_bytes,
        uploaded_by=current_user.sub,
    )


@router.get(
    "/sessions/{session_id}",
    response_model=DocumentUploadSessionResponse,
    summary="Get document upload session status",
)
async def get_document_upload_session(
    session_id: UUID,
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_ASSOCIATE])),
    document_upload_service: DocumentUploadService = Depends(
        get_document_upload_service
    ),
):
    """Returns per-file classification and routing status for a session."""
    return await document_upload_service.get_session_status(session_id)


@router.post(
    "/sessions/{session_id}/confirm",
    response_model=DocumentUploadSessionResponse,
    summary="Confirm ambiguous classifications and route documents",
)
async def confirm_document_upload_session(
    session_id: UUID,
    body: DocumentUploadConfirmRequest,
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_ASSOCIATE])),
    document_upload_service: DocumentUploadService = Depends(
        get_document_upload_service
    ),
):
    """Applies user overrides for low-confidence files and routes to invoice/payment pipelines."""
    return await document_upload_service.confirm_routing(
        session_id=session_id,
        confirmations=body.confirmations,
    )
