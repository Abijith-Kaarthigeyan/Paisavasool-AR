from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile

from src.api.rest.dependencies import get_payment_upload_service
from src.core.exceptions.business_exceptions import (
    PaymentUploadNotFoundException,
    ValidationException,
)
from src.core.security.dependencies import require_roles
from src.core.services.payment_upload_service import PaymentUploadService
from src.schemas.auth import RoleName, TokenPayload
from src.schemas.payment_upload import (
    PaymentUploadCreateResponse,
    PaymentUploadResponse,
    PaymentUploadStatusResponse,
)

router = APIRouter(prefix="/payment-upload", tags=["Payment Ingestion Gateway"])


@router.post(
    "",
    response_model=PaymentUploadCreateResponse,
    summary="Upload a single payment document PDF",
)
async def upload_payment(
    file: UploadFile = File(...),
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    payment_upload_service: PaymentUploadService = Depends(get_payment_upload_service),
):
    """Ingests a payment receipt or confirmation PDF.

    Extracts text, creates a tracking record, and triggers the Payment Matching Workflow.

    Args:
        file: The uploaded PDF file.
        current_user: The authenticated token payload.
        payment_upload_service: Injected PaymentUploadService instance.

    Returns:
        PaymentUploadCreateResponse with status and upload record ID.

    Raises:
        ValidationException: If a non-PDF file is supplied.
    """
    if not file.filename.lower().endswith(".pdf"):
        raise ValidationException("Only PDF files are supported.")

    pdf_bytes = await file.read()

    payment_upload = await payment_upload_service.process_payment_upload(
        file_name=file.filename,
        pdf_bytes=pdf_bytes,
        uploaded_by=current_user.sub,
    )

    return PaymentUploadCreateResponse(
        upload_id=payment_upload.id,
        status=payment_upload.status,
        message="Payment uploaded successfully. Matching workflow started.",
    )


@router.get(
    "/{id}",
    response_model=PaymentUploadResponse,
    summary="Retrieve payment upload metadata by ID",
)
async def get_payment_upload(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    payment_upload_service: PaymentUploadService = Depends(get_payment_upload_service),
):
    """Queries the detailed metadata of a specific payment upload record.

    Args:
        id: The UUID of the payment upload.
        current_user: The authenticated token payload.
        payment_upload_service: Injected PaymentUploadService instance.

    Returns:
        PaymentUploadResponse containing record fields.

    Raises:
        PaymentUploadNotFoundException: If the record doesn't exist or is deleted.
    """
    payment_upload = await payment_upload_service.payment_upload_repository.get_by_id(
        id
    )
    if not payment_upload:
        raise PaymentUploadNotFoundException(f"Payment upload with ID {id} not found.")

    return PaymentUploadResponse.model_validate(payment_upload)


@router.get(
    "",
    response_model=list[PaymentUploadResponse],
    summary="List all payment uploads",
)
async def list_payment_uploads(
    limit: int = 100,
    offset: int = 0,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    payment_upload_service: PaymentUploadService = Depends(get_payment_upload_service),
):
    """Lists recent payment upload metadata records.

    Args:
        limit: Max number of records to return.
        offset: Record retrieval offset index.
        current_user: The authenticated token payload.
        payment_upload_service: Injected PaymentUploadService instance.

    Returns:
        A list of PaymentUploadResponse objects.
    """
    uploads = await payment_upload_service.payment_upload_repository.list_all(
        limit=limit,
        offset=offset,
    )
    return [PaymentUploadResponse.model_validate(u) for u in uploads]


@router.get(
    "/{id}/status",
    response_model=PaymentUploadStatusResponse,
    summary="Get the processing status of a payment upload",
)
async def get_payment_upload_status(
    id: UUID,
    current_user: TokenPayload = Depends(
        require_roles(
            [RoleName.ADMIN, RoleName.FINANCE_MANAGER, RoleName.FINANCE_ASSOCIATE]
        )
    ),
    payment_upload_service: PaymentUploadService = Depends(get_payment_upload_service),
):
    """Retrieves only the processing status and error message (if any) of a payment upload.

    Args:
        id: The UUID of the payment upload.
        current_user: The authenticated token payload.
        payment_upload_service: Injected PaymentUploadService instance.

    Returns:
        PaymentUploadStatusResponse containing upload ID, status, and error message.

    Raises:
        PaymentUploadNotFoundException: If the record doesn't exist or is deleted.
    """
    payment_upload = await payment_upload_service.payment_upload_repository.get_by_id(
        id
    )
    if not payment_upload:
        raise PaymentUploadNotFoundException(f"Payment upload with ID {id} not found.")

    return PaymentUploadStatusResponse(
        upload_id=payment_upload.id,
        status=payment_upload.status,
        error_message=payment_upload.error_message,
    )
