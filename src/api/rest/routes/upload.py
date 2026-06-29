from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile

from src.api.rest.dependencies import get_batch_service
from src.core.exceptions.business_exceptions import (
    BatchNotFoundException,
    ValidationException,
)
from src.core.security.dependencies import require_roles
from src.core.services.batch_service import BatchService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.batch import BatchResponse
from src.schemas.invoice import InvoiceListResponse, InvoiceResponse

router = APIRouter(prefix="/invoice-upload", tags=["Invoice Upload Pipeline"])


@router.post("/pdf")
async def upload_pdf(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    batch_service: BatchService = Depends(get_batch_service),
):
    """Uploads a single invoice PDF and runs the extraction agent in the background."""
    if not file.filename.lower().endswith(".pdf"):
        raise ValidationException("Only PDF files are supported.")

    pdf_bytes = await file.read()
    files_data = [(file.filename, pdf_bytes)]

    batch_id = await batch_service.create_upload_batch(
        file_name=file.filename,
        files_data=files_data,
        uploaded_by=current_user.sub,
    )

    # Queue background task for LangGraph processing
    background_tasks.add_task(
        batch_service.process_batch_async,
        batch_id=batch_id,
        files_data=files_data,
        uploaded_by=current_user.sub,
    )

    return {
        "success": True,
        "message": "PDF uploaded successfully. Extraction started in background.",
        "batch_id": batch_id,
        "status": "UPLOADED",
    }


@router.post("/zip")
async def upload_zip(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    batch_service: BatchService = Depends(get_batch_service),
):
    """Uploads a ZIP archive containing multiple PDFs and runs extraction in parallel background tasks."""
    if not file.filename.lower().endswith(".zip"):
        raise ValidationException("Only ZIP files are supported.")

    zip_bytes = await file.read()
    try:
        files_data = BatchService.extract_zip_files(zip_bytes)
    except ValueError as e:
        raise ValidationException(str(e)) from e

    if not files_data:
        raise ValidationException("No PDF files found inside ZIP archive.")

    batch_id = await batch_service.create_upload_batch(
        file_name=file.filename,
        files_data=files_data,
        uploaded_by=current_user.sub,
    )

    # Queue background task for LangGraph processing
    background_tasks.add_task(
        batch_service.process_batch_async,
        batch_id=batch_id,
        files_data=files_data,
        uploaded_by=current_user.sub,
    )

    return {
        "success": True,
        "message": f"ZIP uploaded and extracted {len(files_data)} PDFs. Processing started.",
        "batch_id": batch_id,
        "status": "UPLOADED",
    }


@router.get("/batches/{id}/status", response_model=BatchResponse)
async def get_batch_status(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    batch_service: BatchService = Depends(get_batch_service),
):
    """Queries the status and metrics of a specific upload batch."""
    batch = await batch_service.batch_repository.get_by_id(id)
    if not batch:
        raise BatchNotFoundException(f"Batch with ID {id} not found.")
    return batch


@router.get("/batches/{id}/invoices", response_model=InvoiceListResponse)
async def get_batch_invoices(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    batch_service: BatchService = Depends(get_batch_service),
):
    """Lists all successfully imported invoices for a specific upload batch."""
    batch = await batch_service.batch_repository.get_by_id(id)
    if not batch:
        raise BatchNotFoundException(f"Batch with ID {id} not found.")
    invoices = await batch_service.batch_repository.get_batch_invoices(id)
    return InvoiceListResponse(
        invoices=[InvoiceResponse.model_validate(inv) for inv in invoices]
    )
