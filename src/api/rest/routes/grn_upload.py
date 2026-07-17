from uuid import UUID

from fastapi import APIRouter, BackgroundTasks, Depends, File, UploadFile

from src.api.rest.dependencies import get_grn_batch_service
from src.core.exceptions.business_exceptions import ValidationException
from src.core.security.dependencies import require_roles
from src.core.services.grn_batch_service import GrnBatchService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.batch import BatchResponse
from src.schemas.goods_receipt_note import (
    GoodsReceiptNoteListResponse,
    GoodsReceiptNoteResponse,
)

router = APIRouter(prefix="/grn-upload", tags=["GRN Upload Pipeline"])


@router.post("/pdf")
async def upload_pdf(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_ASSOCIATE])),
    batch_service: GrnBatchService = Depends(get_grn_batch_service),
):
    """Uploads a single GRN PDF and runs the extraction agent in the background."""
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise ValidationException("Only PDF files are supported.")

    pdf_bytes = await file.read()
    files_data = [(file.filename, pdf_bytes)]

    batch_id = await batch_service.create_upload_batch(
        file_name=file.filename,
        files_data=files_data,
        uploaded_by=current_user.sub,
    )

    background_tasks.add_task(
        batch_service.process_batch_async,
        batch_id=batch_id,
        files_data=files_data,
        uploaded_by=current_user.sub,
    )

    return {
        "success": True,
        "message": "GRN PDF uploaded successfully. Extraction started in background.",
        "batch_id": batch_id,
        "status": "UPLOADED",
    }


@router.post("/zip")
async def upload_zip(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_ASSOCIATE])),
    batch_service: GrnBatchService = Depends(get_grn_batch_service),
):
    """Uploads a ZIP archive containing GRN PDFs and runs extraction in the background."""
    if not file.filename or not file.filename.lower().endswith(".zip"):
        raise ValidationException("Only ZIP files are supported.")

    zip_bytes = await file.read()
    try:
        files_data = GrnBatchService.extract_zip_files(zip_bytes)
    except ValueError as e:
        raise ValidationException(str(e)) from e

    if not files_data:
        raise ValidationException("No PDF files found inside ZIP archive.")

    batch_id = await batch_service.create_upload_batch(
        file_name=file.filename,
        files_data=files_data,
        uploaded_by=current_user.sub,
    )

    background_tasks.add_task(
        batch_service.process_batch_async,
        batch_id=batch_id,
        files_data=files_data,
        uploaded_by=current_user.sub,
    )

    return {
        "success": True,
        "message": (
            f"ZIP uploaded and extracted {len(files_data)} GRN PDFs. "
            "Processing started."
        ),
        "batch_id": batch_id,
        "status": "UPLOADED",
    }


@router.get("/batches/{id}/status", response_model=BatchResponse)
async def get_batch_status(
    id: UUID,
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_ASSOCIATE])),
    batch_service: GrnBatchService = Depends(get_grn_batch_service),
):
    """Queries the status and metrics of a specific GRN upload batch."""
    return await batch_service.get_batch_by_id(id)


@router.get("/batches/{id}/grns", response_model=GoodsReceiptNoteListResponse)
async def get_batch_grns(
    id: UUID,
    current_user: TokenPayload = Depends(require_roles([RoleName.FINANCE_ASSOCIATE])),
    batch_service: GrnBatchService = Depends(get_grn_batch_service),
):
    """Lists all successfully imported GRNs for a specific upload batch."""
    grns = await batch_service.get_batch_grns(id)
    return GoodsReceiptNoteListResponse(
        goods_receipt_notes=[
            GoodsReceiptNoteResponse.model_validate(grn) for grn in grns
        ]
    )
